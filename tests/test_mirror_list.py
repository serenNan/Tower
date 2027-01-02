"""侧栏状态点的分档判定，包含无台账及常驻会话。"""
import html
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_tiers as tiers
import tower_app.features.web.home.mirror_list as listing
from tests import _theme_fixtures as theme_fx
import tower_app.features.web.home.mirror_ui_linetag as linetag


class TestDots(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_TASKS_FILE": self.tmp + "/tasks.json",
            "TOWER_BOARD_STATUS_DIR": self.tmp,
            "TOWER_MIRROR_ROOTS": "{}",
        }))

    def check_state(self, status, aw, key, label):
        # 有编号没台账的、没编号的都一样；机器人在最上面单列，不走这里。
        for name in ("#9 无台账", "随手开的"):
            with self.subTest(name=name):
                Path(self.tmp, "sid.json").write_text(json.dumps({"awaiting": aw}))
                groups = [("Tower", [dict(id="w1:p9", sid="sid", name=name,
                                         status=status, color="#000", agent="claude")])]
                side = listing.side(groups, "w1:p9", ["w1:p9"])
                dot = re.search(r'<span class="dot"[^>]*>', side).group()
                self.assertIn(f'style="background:var(--{key})"', dot)
                self.assertIn('data-k="claude"', dot)
                self.assertNotIn(f'title="{label}"', dot)  # 侧栏点不写状态悬浮
                self.assertIn(f'aria-label="{label}"', dot)
                self.assertIn('role="img"', dot)
                self.assertNotIn('data-s=', dot)

    def test_dot_keeps_title_for_other_pages_by_default(self):
        for status, state, label in (("在跑", None, "在跑"), ("等确认", None, "等你点选"),
                                     ("做完", "you", "待你指示"), ("做完", "oth", "等别人"),
                                     ("做完", "idle", "空闲")):
            with self.subTest(label=label):
                markup = listing.dot(dict(agent="claude", status=status, color="#000"), state)
                self.assertIn(f'title="{label}" aria-label="{label}"', markup)

    def test_waiting_for_you_is_orange(self):
        self.check_state("做完", "用户批方案", "you", "待你指示")

    def test_running_is_green_even_with_previous_awaiting(self):
        self.check_state("在跑", "用户批旧方案", "run", "在跑")

    def test_waiting_for_others_is_blue(self):
        self.check_state("做完", "部署台合并", "oth", "等别人")

    def test_idle_is_gray(self):
        self.check_state("做完", "", "idle", "空闲")

    def test_blocked_is_red_before_any_tier(self):
        for tier in range(5):
            with self.subTest(tier=tier), mock.patch.object(tiers, "qtier", return_value=tier):
                self.check_state("等确认", "用户批方案；客户答复", "old", "等你点选")

    def test_blocked_clears_back_to_each_of_four_colors(self):
        self.check_state("等确认", "用户批方案", "old", "等你点选")
        for status, aw, key, label in (("做完", "用户批方案", "you", "待你指示"),
                                      ("在跑", "用户批旧方案", "run", "在跑"),
                                      ("做完", "客户答复", "oth", "等别人"),
                                      ("空闲", "", "idle", "空闲")):
            self.check_state(status, aw, key, label)

    def test_hub_review_without_dialog_waits_for_you(self):
        self.check_state("做完", "总管审 REVIEW abc1234", "you", "待你指示")

    def test_follows_shared_tier_adjustment(self):
        with mock.patch.object(tiers, "qtier", return_value=2):
            self.check_state("在跑", "", "oth", "等别人")


class TestSortKey(unittest.TestCase):
    def test_lettered_numbers(self):
        names = ["常驻台", "#B x", "#10 x", "#2B x", "#9 x", "#A x", "#2 x", "#2A x", "#3 x"]
        ps = [{"id": n, "name": n, "status": "空闲"} for n in names]
        got = [p["name"][:3].strip() for p in sorted(ps, key=listing._key)]
        self.assertEqual(got, ["#2", "#2A", "#2B", "#3", "#9", "#10", "#A", "#B", "常驻台"[:3]])


class TestNest(unittest.TestCase):
    def test_owned_codex_follows_owner_indented(self):
        ps = [dict(id=i, name=n, status="空闲", **kw) for i, n, kw in
              [("a", "#2 x", {}), ("c", "Codex 助手", {"owner": "a"}), ("b", "#3 x", {})]]
        flat = [p["id"] for _, rows in listing.arrange([("s", ps)]) for p in rows]
        self.assertEqual(flat, ["a", "c", "b"])
        self.assertEqual(listing.arrange([("s", [ps[1]])])[0][1][0]["id"], "c")  # owner 不在就保持原位

    def test_pinned_owner_pulls_unpinned_child_under_it(self):
        ps = [dict(id=i, name=n, status="空闲", **kw) for i, n, kw in
              [("a", "#2 x", {}), ("c", "Codex 助手", {"owner": "a"}), ("b", "#3 x", {})]]
        groups = listing.arrange([("s", ps)], ["a"])
        self.assertEqual([p["id"] for p in groups[0][1]], ["a", "c"])
        self.assertEqual([p["id"] for p in groups[1][1]], ["b"])
        rows = listing._rows([("s", ps)], "", ["a"], {p["id"]: "idle" for p in ps})
        self.assertEqual(rows.count("pr sub"), 0)  # 子会话不占左栏行，只在父行记数

    def rows(self, selected=""):
        ps = [dict(id=i, name=n, status="空闲", **kw) for i, n, kw in
              [("a", "#J 规则文档精简", {}), ("c", "#J DS 执行", {"owner": "a"}),
               ("d", "#J DS 审核", {"owner": "a"}), ("b", "#3 x", {})]]
        return listing._rows([("s", ps)], selected, (), {p["id"]: "idle" for p in ps})

    def test_share_picker_binds_parent_and_child_to_live_identity(self):
        import tower_app.features.web.chat.mirror_send_receipts as receipt
        parent = dict(id='a', sid='first', name='同名', status='空闲')
        child = dict(id='b', sid='second', name='同名', status='空闲', owner='a')
        markup = listing._rows([('s', [parent, child])], '', (), {'a': 'idle', 'b': 'idle'})
        for pane in [parent, child]:
            self.assertIn(f'data-share-key="{receipt.identity(pane)}"', markup)
        self.assertNotIn('data-share-key', self.rows())

    def test_children_fold_into_parent_icons_and_remain_searchable(self):
        rows = self.rows()
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["b", "a"])  # 按 _key 排：#3 在 #J 前
        self.assertEqual(rows.count('class="dot"'), 4)  # 父/同级图标 + 2 个子图标
        self.assertNotIn('class="kc"', rows)
        self.assertNotIn('class="dot kid"', rows)
        self.assertIn("#J DS 执行", html.unescape(re.search(r'data-search="([^"]*)"', rows.split('data-pid="a"')[0].rsplit('<div class="pr', 1)[1]).group(1)))  # 搜子会话名能搜到父行

    def test_selected_child_stays_folded_and_highlights_icon(self):
        rows = self.rows("d")
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["b", "a"])
        self.assertEqual(rows.count("pr sub"), 0)
        self.assertEqual(rows.count("subsel"), 1)
        self.assertNotIn('class="sel"', rows)
        self.assertIn('<span class="subw subsel" data-sub="d" data-sub-name="#J DS 审核" aria-current="true"><span class="dot" data-k="generic" style="background:var(--idle)" role="img" title="#J DS 审核 · 未知运行时"', rows)

    def test_icons_cover_all_descendants(self):
        ps = [dict(id=i, name=n, status="空闲", **kw) for i, n, kw in
              [("a", "#J 组长", {}), ("c", "#J DS 执行", {"owner": "a"}),
               ("e", "#J DS 执行 · 审核", {"owner": "c"}), ("b", "#3 x", {})]]
        rows = listing._rows([("s", ps)], "", (), {p["id"]: "idle" for p in ps})
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["b", "a"])
        self.assertEqual(rows.count('class="dot"'), 4)
        self.assertNotIn('class="kc"', rows)

    def test_selected_child_keeps_parent_icon_without_extra_row(self):
        rows = self.rows("d")
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["b", "a"])
        self.assertEqual(rows.count('class="dot"'), 4)  # 父/同级图标 + 2 个父行子图标
        self.assertIn('class="subw subsel" data-sub="d" data-sub-name="#J DS 审核" aria-current="true"', rows)
        self.assertNotIn('class="kc"', rows)

    def test_pinned_child_folds_into_pinned_parent(self):
        ps = [dict(id=i, name=n, status="空闲", **kw) for i, n, kw in
              [("a", "#2 x", {}), ("c", "Codex 助手", {"owner": "a"}), ("b", "#3 x", {})]]
        rows = listing._rows([("s", ps)], "", ["a"], {p["id"]: "idle" for p in ps})
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["a", "b"])
        self.assertEqual(rows.count('class="dot"'), 3)  # 父 + 子 + 独立行
        self.assertNotIn('class="kc"', rows)

    def kid_rows(self, states, selected="", blocked=()):
        """父行 a 带三个折叠子会话 c/d/e；states 指定每条的看板分档，blocked 里的设成等确认。"""
        ps = [dict(id=i, name=n, status="等确认" if i in blocked else "做完", **kw) for i, n, kw in
              [("a", "#J 组长", {}), ("c", "#J DS 执行", {"owner": "a"}),
               ("d", "#J DS 审核", {"owner": "a"}), ("e", "#J 文案", {"owner": "a"})]]
        return listing._rows([("s", ps)], selected, (), {k: states.get(k, "idle") for k in "acde"})

    def test_folded_child_waiting_for_you_marks_parent_row(self):
        rows = self.kid_rows({"d": "you"})
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["a"])
        self.assertIn('style="background:var(--you)"', rows)
        self.assertNotIn('class="dot kid"', rows)

    def test_panes_lists_every_live_session_including_folded_children(self):
        ps = [dict(id=i, name=n, status="空闲", **kw) for i, n, kw in
              [("a", "#J 组长", {}), ("c", "#J DS 执行", {"owner": "a"}), ("e", "#J DS 执行 · 审核", {"owner": "c"})]]
        groups = [("s", ps), ("t", [dict(id="z", name="#K", status="空闲")])]
        rows = listing._rows(groups, "", (), {p["id"]: "idle" for _, g in groups for p in g})
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["a", "z"])  # 折叠的子/孙会话没有行
        self.assertEqual(listing.panes(groups), ["a", "c", "e", "z"])      # 但都算活会话，不能被清标签
        self.assertEqual(listing.panes([]), [])

    def test_child_wait_priority_user_then_blocked_then_running(self):
        cases = (({"d": "you", "e": "run"}, (), "you", "待你指示"),
                 ({"d": "run", "e": "you"}, ("e",), "old", "等你点选"),
                 ({"d": "oth", "e": "run"}, (), "run", "在跑"))
        for states, blocked, key, label in cases:
            with self.subTest(states=states, blocked=blocked):
                row = self.kid_rows(states, blocked=blocked)
                self.assertIn(f'style="background:var(--{key})"', row)
                self.assertNotIn('class="dot kid"', row)

    def test_no_waiting_child_leaves_parent_row_unchanged(self):
        rows = self.kid_rows({"d": "idle", "e": "oth"})
        self.assertNotIn("kid", rows)
        self.assertEqual(rows.count('class="dot"'), 4)  # 父 + 3 子
        self.assertNotIn('class="dot kid"', rows)
        self.assertNotIn('class="kc"', rows)

    def test_selected_child_state_still_summed_on_parent(self):
        rows = self.kid_rows({"d": "you"}, selected="d")
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["a"])
        self.assertIn('style="background:var(--you)"', rows)
        self.assertNotIn('class="dot kid"', rows)
        self.assertEqual(rows.count("subsel"), 1)

    def test_grandchild_wait_rolls_up_to_ancestor(self):
        ps = [dict(id=i, name=n, status="等确认" if i == "e" else "空闲", **kw) for i, n, kw in
              [("a", "#J 组长", {}), ("c", "#J DS 执行", {"owner": "a"}),
               ("e", "#J DS 执行 · 审核", {"owner": "c"})]]
        rows = listing._rows([("s", ps)], "", (), {k: "idle" for k in "ace"})
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["a"])
        self.assertIn('style="background:var(--old)"', rows)

    def test_child_pinned_apart_from_parent_keeps_its_own_row(self):
        ps = [dict(id=i, name=n, status="空闲", **kw) for i, n, kw in
              [("a", "#2 x", {}), ("c", "Codex 助手", {"owner": "a"}), ("b", "#3 x", {})]]
        rows = listing._rows([("s", ps)], "", ["c"], {p["id"]: "idle" for p in ps})
        self.assertEqual(re.findall(r'data-pid="(\w+)"', rows), ["c", "a", "b"])  # 置顶区在前，父行留在全部会话区
        self.assertEqual(rows.count('class="kc"'), 0)


class TestSideRowLayout(unittest.TestCase):
    def test_only_muted_rows_are_marked(self):
        from unittest.mock import patch
        from tower_plugins.notify import mirror_bark_store as store
        root = dict(self.BASE, **self.IDENT, line_task=True)
        child = dict(root, id='w1:p2', nested=True)
        off, line_off = '电脑桌面通知已关', '组长已关电脑桌面通知，整条线不提醒'
        for muted, titles in (([], []), (['w1:p2'], [off]), (['w1:p1'], [off, line_off])):
            with self.subTest(muted=muted), patch.object(store, 'muted', return_value=muted):
                text = listing._rows([('test', [root, child])], None, (), {'w1:p1': 'idle', 'w1:p2': 'idle'})
                self.assertEqual(re.findall(r'notify-mark" role="img" title="([^"]+)"', text), titles)
                self.assertEqual(text.count('data-notify-root="w1:p1"'), 1)   # 只有子会话行要记组长
                if muted == ['w1:p1']:
                    self.assertLess(text.index(off), text.index('ct ut urgent'))

    BASE = {"id": "w1:p1", "name": "#4 午方水产接入", "status": "做完", "color": "#000",
            "space": "货代整体完善", "sum": "最近一条摘要", "cat": "company", "hub": "work"}

    def row(self, selected=False, **kw):
        p = dict(self.BASE, **kw)
        return listing._row(p, p["id"] if selected else None, (), {p["id"]: "idle"})

    def test_number_leads_title_and_second_row_stays(self):
        for code in ('#4', '#15A', '#C', '#AB'):
            with self.subTest(code=code):
                text = self.row(name=code + '  接入', cat='general')
                self.assertIn(f'<span class="nm"><b class="row-no">{code}</b> 接入</span>', text)
                self.assertIn('<span class="sm row-bottom">', text)  # 带编号的一直留副行，行高不随标记跳
                self.assertNotIn('row-id', text)  # 已装的手机 App 见到 row-id 会把编号拼两遍

    def test_notice_alone_needs_second_row(self):
        text = self.row(name='部署台', cat='', parent_invalid=True)
        self.assertIn('<span class="sm row-bottom">', text)
        self.assertIn('<small>归属失效</small>', text)

    def test_line_cost_not_in_side_list(self):  # 启动时长/金额只在台账页看，左栏行不再带小字
        lc = {"age": 25 * 3600, "line_age": 30 * 3600, "cost": 34.4, "by_agent": {"claude": 34.4}, "unpriced": [],
              "at": 0, "start": None}
        text = self.row(line_cost=lc, line_task=True)
        self.assertNotIn('class="lc', text)
        self.assertNotIn("≈$", text)

    def test_work_categories_keep_number_without_badges(self):
        for cat in ('company', 'fix'):
            with self.subTest(cat=cat):
                text = self.row(cat=cat)
                bottom = text.split('row-bottom"', 1)[1]
                self.assertNotIn('row-no', bottom)
                self.assertNotIn('class="ct ', bottom)
                self.assertNotIn('class="subagents"', text)

    def test_children_lead_second_row_and_marks_follow(self):
        kid = dict(id="c", name="子会话", agent="codex", status="在跑")
        for cat in ('company', 'fix', 'general'):
            with self.subTest(cat=cat):
                p = dict(self.BASE, cat=cat, line_tag='urgent', parent_invalid=True)
                text = listing._row(p, None, (), {"w1:p1": "idle", "c": "run"}, kid_agents=[kid],
                                    list_marks={p['id']: ['<i class="ct ut shared" role="img" title="分享中" aria-label="分享中"></i>']})
                self.assertIn('class="row-top"', text)
                self.assertIn('row-bottom', text)
                bottom = text.split('row-bottom"', 1)[1]
                parts = ['class="subagents"', 'ct ut shared', '<small>归属失效', 'ct ut urgent']
                positions = [bottom.index(part) for part in parts if part]
                self.assertEqual(positions, sorted(positions))
                self.assertNotIn('class="kc"', text)

    def test_category_alone_does_not_create_extra_row(self):
        self.assertNotIn('row-bottom', self.row(name='问题单修复', cat='fix'))

    IDENT = {"line_tag": "urgent", "line_ident": ["7", "2026-11-16T10:00:00"], "line_root": "w1:p1"}

    def test_urgency_label_shown_for_urgent_and_later_only(self):
        for tag, text in (("urgent", "急"), ("later", "稍后")):
            with self.subTest(tag=tag):
                bottom = self.row(**dict(self.IDENT, line_tag=tag)).split('row-bottom"', 1)[1]
                self.assertIn(f'<i class="ct ut {tag}" role="img" title="{text}" aria-label="{text}"><svg', bottom)
                self.assertNotIn(f'>{text}</i>', bottom)  # 只出图标，不出文字
        for kw in ({"line_tag": "normal"}, {}):
            with self.subTest(kw=kw):
                self.assertNotIn('class="ct ut urgent"', self.row(**kw))
                self.assertNotIn('class="ct ut later"', self.row(**kw))
                self.assertIn("row-no", self.row(cat="general", **kw))

    def test_urgent_flame_lights_only_when_waiting_for_you(self):
        you = dict(self.IDENT, line="you")
        for kw, lit in ((you, True), (dict(you, status="等确认"), True), (dict(you, status="在跑"), False),
                        (dict(you, own_bg=True), False), (dict(you, line="idle"), False),
                        (dict(you, line_root="w1:p9"), False)):  # 子会话停了不算等你
            with self.subTest(kw=kw):
                text = self.row(**kw)
                self.assertEqual(" data-you" in text.split("<a", 1)[1].split(">", 1)[0], lit)
                self.assertIn('<i class="ct ut urgent"', text)  # 标记一直在，自动排序和右键菜单照旧
        css = linetag.LT_CSS
        self.assertIn(".side .ct.ut.urgent{color:var(--faint)}", css)
        self.assertIn(".side a[data-you] .ct.ut.urgent{color:var(--old)}", css)

    def test_skins_do_not_relight_flame_when_not_waiting(self):
        """皮肤选择器优先级更高，漏带 data-you 就会把灰火苗又染红。"""
        lit = [sel.strip() for sels, body in re.findall(r"([^{}]+)\{([^{}]*)\}", theme_fx.all_skins_css()) if "--old" in body
               for sel in sels.split(",") if ".urgent" in sel and ".side" in sel]
        self.assertTrue(lit)
        self.assertEqual([sel for sel in lit if "a[data-you]" not in sel], [])

    def test_urgency_label_is_rightmost_after_number(self):
        text = self.row(cat="fix", **self.IDENT)
        self.assertLess(text.index('row-no'), text.index('row-bottom'))
        self.assertLess(text.index('row-bottom'), text.index('<i class="ct ut urgent"'))
        personal = self.row(cat="general", hub="personal", **self.IDENT)  # 个人线无 cat 标签也出第二行
        self.assertIn('row-bottom', personal)
        self.assertTrue(personal.split('<i class="ct ut urgent"', 1)[1].split('</i>', 1)[1].lstrip().startswith('</span>'))

    def test_menu_attrs_only_with_line_ident(self):
        text = self.row(**self.IDENT)
        for attr in ('data-tag="urgent"', 'data-id="7"', 'data-created="2026-11-16T10:00:00"', 'data-lpane="w1:p1"'):
            self.assertIn(attr, text)
        for kw, expect_tag in (({"line_tag": "urgent"}, "urgent"), ({"line_ident": ["", ""]}, "normal"), ({"line_ident": ["", ""], "line_tag": "later"}, "later")):
            with self.subTest(kw=kw):
                plain = self.row(**kw)
                self.assertIn(f'data-tag="{expect_tag}"', plain)
                self.assertIn('data-lpane="w1:p1"', plain)
                for attr in ("data-id=", "data-created="):
                    self.assertNotIn(attr, plain)

    def test_no_ago_in_row_or_kid_icons(self):
        text = self.row(ago="5 分钟前")
        self.assertNotIn("5 分钟前", text)
        self.assertNotIn("<small>", text)  # 常规状态「做完」不再出小字
        kid = dict(id="c", name="子会话", agent="codex", status="在跑", ago="9 分钟前")
        icons = listing._row(self.BASE, None, (), {"w1:p1": "idle", "c": "idle"}, kid_agents=[kid])
        self.assertNotIn("9 分钟前", icons)
        self.assertIn("在跑", icons)

    def test_empty_status_leaves_no_empty_small(self):
        self.assertNotIn("<small>", self.row(status="", cat="general"))
        self.assertNotIn("<small></small>", self.row(status="", cat="fix"))
        self.assertIn("<small>会话 ID 未就绪</small>", self.row(identity_pending=True, ago="1 分钟前"))

    def test_second_row_no_longer_shows_space_or_summary(self):
        second = self.row().split('class="sm row-bottom"', 1)[1].split('</a>', 1)[0]
        self.assertNotIn("货代整体完善", second)
        self.assertNotIn("最近一条摘要", second)

    def test_plain_names_stay_single_line(self):
        for name in ('工作总管', '部署台', '#4', '#4无空格', '#4AB 事项', '#4   '):
            with self.subTest(name=name):
                text = self.row(name=name, cat='general')
                self.assertIn(f'<span class="nm">{name}</span>', text)
                self.assertNotIn('row-bottom', text)

    def test_subagent_icons_use_each_runtime_and_keep_all_codex_children(self):
        kids = [dict(name=f"codex {i}", agent="codex", id=f"c{i}", status="在跑") for i in range(3)]
        text = listing._row(self.BASE, None, (), {"w1:p1": "idle", **{k["id"]: "run" for k in kids}}, kid_agents=kids)
        self.assertEqual(text.count('class="dot"'), 4)  # 父图标 + 3 个 Codex 子图标
        self.assertEqual(text.count('data-k="codex"'), 3)
        self.assertIn('class="subagents"', text)

    def test_three_codex_fold_through_rows_without_count_or_summary_dot(self):
        parent = dict(self.BASE, id="parent", cat="general")
        kids = [dict(id=f"c{i}", name=f"Codex {i}", owner="parent", agent="codex",
                     status="在跑", cat="general") for i in range(3)]
        rows = listing._rows([("s", [parent, *kids])], "", (),
                             {"parent": "idle", "c0": "run", "c1": "idle", "c2": "you"})
        self.assertEqual(rows.count('data-k="codex"'), 3)
        self.assertNotIn('class="kc"', rows)
        self.assertNotIn('class="dot kid"', rows)
        self.assertIn('data-search=', rows)
        self.assertIn("Codex 2", html.unescape(re.search(r'data-search="([^"]*)"', rows).group(1)))

    def test_unknown_runtime_has_generic_icon_and_safe_title(self):
        kid = dict(name='x "<tag>', agent='madeup" onclick="alert(1)', id="bad", status="做完")
        text = listing._row(self.BASE, None, (), {"w1:p1": "idle", "bad": "idle"}, kid_agents=[kid])
        self.assertIn('data-k="generic"', text)
        self.assertIn('madeup&quot; onclick=&quot;alert(1)', text)
        self.assertNotIn('data-k="madeup"', text)
        self.assertNotIn(' onclick="', text)

    def test_subagent_icons_show_mixed_runtimes_and_individual_states_escaped(self):
        kids = [dict(name='A "<x>', agent="claude", id="a", status="在跑"),
                dict(name="B", agent="pi", id="b", status="做完"),
                dict(name="C", agent="opencode", id="c", status="等确认")]
        states = {"w1:p1": "idle", "a": "run", "b": "idle", "c": "idle"}
        text = listing._row(self.BASE, None, (), states, kid_agents=kids)
        self.assertIn('data-k="claude" style="background:var(--run)"', text)
        self.assertIn('data-k="pi" style="background:var(--idle)"', text)
        self.assertIn('data-k="opencode" style="background:var(--old)"', text)
        self.assertIn('aria-label="A &quot;&lt;x&gt; · claude · 在跑"', text)
        self.assertIn('aria-label="C · opencode · 等你点选"', text)
        self.assertNotIn('title="C · opencode · 等你点选"', text)  # 子图标不带状态悬浮提示

    def test_child_icon_keeps_identity_title_but_no_status(self):
        kid = dict(name="B", agent="pi", id="b", status="做完")
        text = listing._row(self.BASE, None, (), {"w1:p1": "idle", "b": "idle"}, kid_agents=[kid])
        dot = re.search(r'class="dot" data-k="pi"[^>]*>', text).group()
        self.assertIn('title="B · pi"', dot)
        self.assertIn('aria-label="B · pi · 做完"', dot)

    def test_shell_only_line_is_blue_and_icons_match(self):
        # 只剩后台指令：整线与小图标都用蓝（--oth）「后台运行中」；没持有指令的执行者仍灰
        bgset = dict(line="run", line_label="后台运行中", line_root="parent", line_bg="shell", color="var(--oth)")
        parent = dict(self.BASE, id="parent", cat="general", **bgset)
        kids = [dict(id=f"e{i}", name=f"exec-{i}", owner="parent", agent="claude", status="做完", cat="general", **bgset, **own)
                for i, own in enumerate(({"own_bg": True}, {}))]
        with mock.patch.object(listing.prio, "build", return_value=[]):
            side = listing.side([("s", [parent, *kids])], "", ())
        self.assertIn('style="background:var(--idle)" role="img" aria-label="空闲"', side)  # 父行只看自己：没持有指令就灰
        icons = re.findall(r'class="dot" data-k="claude" style="background:var\(--(\w+)\)"[^>]*title="exec-(\d) · claude"[^>]*aria-label="exec-\d · claude · ([^"]*)"', side)
        self.assertEqual([(k, i) for k, i, _ in icons], [("oth", "0"), ("idle", "1")])
        self.assertEqual([l for *_, l in icons], ["后台运行中", "做完"])
        self.assertEqual(listing.kid_dot(["back"]).count("var(--oth)"), 1)
        kid = listing.kid_dot(["run"])
        self.assertNotIn("title=", kid)
        self.assertIn('aria-label="子会话：在跑"', kid)
        builtin = listing.builtin_icons([{"model": "sonnet", "desc": "审 diff"}])
        self.assertIn('title="内置 subagent · sonnet · 审 diff"', builtin)
        self.assertIn('aria-label="内置 subagent · sonnet · 审 diff · 在跑"', builtin)

    def test_row_text_follows_own_status_except_running(self):
        # 行右侧小字不写常规状态：只剩「在跑」不再写小字，后台运行中照旧；行点按本人状态上色，行链接不再带悬浮状态
        for label, extra, status in (("后台运行中", {"line_bg": "shell", "color": "var(--oth)", "own_bg": True}, "做完"),
                                     ("在跑", {}, "在跑")):
            p = dict(self.BASE, id="L", status=status, line="run", line_label=label, line_root="L", **extra)
            text = listing._row(p, None, (), {"L": "run"})
            self.assertNotIn(f'title="{label}"', text)
            self.assertNotIn("<small>做完</small>", text)
            self.assertNotIn("<small>", text)  # 常规状态（在跑/后台运行中）不出小字
            self.assertIn(f'aria-label="{label}"', text)  # 本人状态照上读屏名

    def test_running_row_drops_small_label_but_keeps_other_small_labels(self):
        for kw in ({"line_label": "在跑", "line": "run", "line_root": "L", "status": "在跑"}, {"status": "在跑"}):
            with self.subTest(kw=kw):
                text = listing._row(dict(self.BASE, **kw), None, (), {"w1:p1": "run"})
                self.assertNotIn("<small>", text)
                self.assertIn('aria-label="在跑"', text)
        kept = (("会话 ID 未就绪", {"identity_pending": True}),
                ("归属失效", {"parent_invalid": True}))  # 只留异常，常规状态不再出小字
        for label, kw in kept:
            with self.subTest(label=label):
                self.assertIn(f"<small>{label}</small>", listing._row(dict(self.BASE, **kw), None, (), {"w1:p1": "run"}))

    def test_hover_titles_of_row_and_dot_drop_status_keep_other_hints(self):
        text = listing._row(self.BASE, None, ("w1:p1",), {"w1:p1": "idle"})
        link = re.search(r'<a[^>]*data-pid="w1:p1"[^>]*>', text).group()
        self.assertNotIn("title=", link)
        dot = re.search(r'<span class="dot"[^>]*>', text).group()
        self.assertNotIn('title=', dot)
        self.assertIn('aria-label="空闲"', dot)
        for hint in ('title="拖动调整置顶顺序"', 'aria-label="取消置顶"'):  # 非状态提示照旧
            self.assertIn(hint, text)
        self.assertIn('title="1 个子会话，在会话页输入框下方查看"',
                      listing._row(dict(self.BASE, **{"cat": "general"}), None, (), {"w1:p1": "idle"}, kids=("x",)))

    def test_executor_icons_use_own_status_not_line_state(self):
        # 整条线在跑（有一个执行者在跑），做完的执行者图标仍是灰；线状态被写进每个成员的 states，不能拿来给执行者上色
        parent = dict(self.BASE, id="parent", cat="general", line="run", line_label="在跑", line_root="parent")
        kids = [dict(id=f"e{i}", name=f"exec-{i}", owner="parent", agent="claude", status=st, cat="general",
                     line="run", line_label="在跑", line_root="parent") for i, st in enumerate(("做完", "做完", "在跑"))]
        groups = [("s", [parent, *kids])]
        with mock.patch.object(listing.prio, "build", return_value=[]):
            side = listing.side(groups, "", ())
        icons = re.findall(r'class="dot" data-k="claude" style="background:var\(--(\w+)\)"[^>]*title="exec-(\d)', side)
        self.assertEqual(sorted(icons, key=lambda x: x[1]), [("idle", "0"), ("idle", "1"), ("run", "2")])

    def test_parent_without_hidden_children_keeps_existing_layout(self):
        self.assertNotIn("subagents", self.row())

    def test_title_and_search_attribute_are_escaped(self):
        text = self.row(name='#4 <b>"接入"&', space="货代<A>", sum='摘要"&')
        self.assertIn('<b class="row-no">#4</b> &lt;b&gt;&quot;接入&quot;&amp;</span>', text)
        raw = re.search(r'data-search="([^"]*)"', text)
        self.assertIsNotNone(raw)
        self.assertEqual(html.unescape(raw.group(1)), '#4 <b>"接入"& · 货代<A> · 摘要"&')
        self.assertNotIn("<b>", text)

    def test_search_attribute_keeps_hidden_space_and_summary_only(self):
        raw = re.search(r'data-search="([^"]*)"', self.row()).group(1)
        self.assertEqual(html.unescape(raw), "#4 午方水产接入 · 货代整体完善 · 最近一条摘要")
        plain = re.search(r'data-search="([^"]*)"', self.row(name="工作总管")).group(1)
        self.assertEqual(html.unescape(plain), "货代整体完善 · 最近一条摘要")

    def test_selected_time_and_pin_markup_unchanged(self):
        text = self.row(selected=True)
        self.assertIn('class="sel"', text)
        self.assertNotIn("<small>", text)  # 常规状态不出小字，选中态照旧
        self.assertIn('aria-label="空闲"', text)
        self.assertIn('class="pin"', text)
        self.assertIn('data-pid="w1:p1"', text)


class TestOwnStatusInList(unittest.TestCase):
    """会话列表父子图标和状态文案各看本人：子忙父闲灰、父等你橙、父忙子闲也独立；标题与看板/通知仍走整线。"""

    def setUp(self):
        import tower_app.features.web.home.line_status as ls
        self.ls = ls
        ls.reset()
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_TASKS_FILE": self.tmp + "/tasks.json",
            "TOWER_BOARD_STATUS_DIR": self.tmp,
            "TOWER_MIRROR_ROOTS": "{}",
            "TOWER_SESSION_SEEN": self.tmp + "/seen.json",
        }))

    def pane(self, pid, status="空闲", name=None, owner=None):
        return dict(id=pid, name=name or pid, status=status, owner=owner, workspace_id="w1", tab_id="t1",
                    sid=pid, color="#000", agent="claude")

    def render(self, panes, tasks, now=0, selected=""):
        g = [("s", panes)]
        self.ls.annotate(g, tasks, now=now, bg=lambda p: {})
        with mock.patch.object(listing.prio, "build", return_value=[]):
            return listing.side(g, selected, ()), g

    def rowdot(self, side, pid):
        row = re.search(rf'<a[^>]*data-pid="{pid}"[^>]*>.*?</a>', side, re.S).group()
        return re.search(r'<span class="dot"[^>]*>', row).group()

    def test_busy_child_leaves_idle_parent_gray(self):
        side, g = self.render([self.pane("L", "做完", "#1 x"), self.pane("C", "在跑", "c", owner="L")], {"L": {}}, now=0)
        self.assertEqual(g[0][1][0]["line"], "run")  # 整条线仍算在跑（看板/通知/标题协议不变）
        self.assertIn('background:var(--idle)', self.rowdot(side, "L"))
        self.assertIn('aria-label="空闲"', self.rowdot(side, "L"))

    def test_child_icon_shows_child_own_running(self):
        side, _ = self.render([self.pane("L", "做完", "#1 x"), self.pane("C", "在跑", "c", owner="L")], {"L": {}}, now=0)
        self.assertIn('data-k="claude" style="background:var(--run)"', side)

    def test_parent_waiting_for_you_stays_orange_while_child_idle(self):
        panes = [self.pane("L", "做完", "#1 x"), self.pane("C", "空闲", "c", owner="L")]
        _, g = self.render(panes, {"L": {}}, now=0)
        side, g = self.render(panes, {"L": {}}, now=self.ls.HANDOFF + 1)
        self.assertEqual(g[0][1][0]["line"], "you")
        self.assertIn('background:var(--you)', self.rowdot(side, "L"))
        self.assertIn('aria-label="待你指示"', self.rowdot(side, "L"))

    def test_busy_parent_stays_green_while_child_idle(self):
        side, _ = self.render([self.pane("L", "在跑", "#1 x"), self.pane("C", "空闲", "c", owner="L")], {"L": {}}, now=0)
        self.assertIn('background:var(--run)', self.rowdot(side, "L"))
        self.assertIn('aria-label="在跑"', self.rowdot(side, "L"))

    def test_no_line_keeps_original_indicator_and_list_dot(self):
        # 没算过整线状态（无 line 字段）时不能死循环，indicator 原逻辑不变，列表点用同一结果
        cases = ((dict(status="等确认", color="#e5484d"), None, ("var(--old)", "等你点选")),
                 (dict(status="做完", color="#2f6fdb"), "idle", ("var(--idle)", "空闲")),
                 (dict(status="做完", color="#2f6fdb"), "you", ("var(--you)", "待你指示")),
                 (dict(status="在跑", color="#1f9d55"), None, ("#1f9d55", "在跑")))
        for base, state, want in cases:
            with self.subTest(status=base["status"], state=state):
                p = dict(agent="claude", name="x", **base)
                self.assertEqual(listing.indicator(p, state), want)
                mark = listing.dot(p, state, show_title=False, own=True)
                self.assertIn(f'style="background:{want[0]}"', mark)
                self.assertIn(f'aria-label="{want[1]}"', mark)
                self.assertNotIn("title=", mark)

    def test_listed_row_uses_own_status_too(self):
        # 行点只看本人状态：挂在在跑父线下但自己空闲的子会话行显灰，忙碌父行显绿
        busy, idle = self.pane("L", "在跑", "#1 x"), self.pane("C", "空闲", "c", owner="L")
        g = [("s", [busy, idle])]
        self.ls.annotate(g, {"L": {}}, now=0, bg=lambda p: {})
        c_row = listing._row(g[0][1][1], None, (), {"C": "run"})
        self.assertIn('background:var(--idle)', c_row)
        self.assertIn('aria-label="空闲"', c_row)
        side, _ = self.render([self.pane("L", "在跑", "#1 x"), self.pane("C", "空闲", "c", owner="L")], {"L": {}}, now=0)
        self.assertIn('background:var(--run)', self.rowdot(side, "L"))


class TestSideHidesSteward(unittest.TestCase):
    """个人管家后台常驻会话（hub=aside）只从 /s 侧栏收起来，别处照旧。"""

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": self.tmp + "/tasks.json",
                                                      "TOWER_BOARD_STATUS_DIR": self.tmp, "TOWER_MIRROR_ROOTS": "{}"}))
        self.idle = {"status": "空闲", "color": "#000", "agent": "claude"}
        self.groups = [("w3J", [dict(id="w3J:p1", name="管家后台", hub="aside", **self.idle),
                                dict(id="w3J:p2", name="#7 个人任务", hub="personal", **self.idle)]),
                       ("w2M", [dict(id="w2M:p3", name="#3 工作", hub="work", **self.idle)])]

    def test_side_skips_steward_rows_and_counts(self):
        with mock.patch("tower_plugins.parking.mirror_parked.rows", return_value=""):
            side = listing.side(self.groups, "", ())
        self.assertNotIn("w3J%3Ap1", side)
        self.assertNotIn("管家后台", side)
        self.assertIn('data-hub-count="work">1<', side)  # 工作计数不含管家后台
        self.assertIn('data-hub-count="personal">1<', side)
        self.assertIn('data-hub-count="all">2<', side)  # 全部也不含
        self.assertIn("w3J%3Ap2", side)
        self.assertIn("w2M%3Ap3", side)

    def test_side_does_not_mutate_groups_and_panes_keeps_steward(self):
        with mock.patch("tower_plugins.parking.mirror_parked.rows", return_value=""):
            listing.side(self.groups, "", ())
        self.assertEqual([p["id"] for _, ps in self.groups for p in ps], ["w3J:p1", "w3J:p2", "w2M:p3"])
        self.assertIn("w3J:p1", listing.panes(self.groups))  # 直达 /s/<pane> 与 /steward 仍认得它

    def test_selected_or_pinned_steward_row_stays_hidden(self):
        with mock.patch("tower_plugins.parking.mirror_parked.rows", return_value=""):
            side = listing.side(self.groups, "w3J:p1", ["w3J:p1"])
        self.assertNotIn("w3J%3Ap1", side)
        self.assertNotIn("<h3>置顶</h3>", side)  # 置顶区不为它留空组


class TestSideHidesAllStewardSessions(unittest.TestCase):
    """三个管家后台会话（管家/记账/健康）全部只收在 /steward 里，/s 侧栏不留任何快捷入口。"""

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": self.tmp + "/tasks.json",
                                                       "TOWER_BOARD_STATUS_DIR": self.tmp, "TOWER_MIRROR_ROOTS": "{}",
                                                       "TOWER_STEWARD_FILE": self.tmp + "/steward.json"}))
        self.enterContext(mock.patch("tower_plugins.parking.mirror_parked.rows", return_value=""))
        self.idle = {"status": "空闲", "color": "#000", "agent": "pi"}

    def bind(self, main_sid="main-sid", bk_sid="bk-sid", hl_sid="health-sid", pane="w3J:p1"):
        Path(self.tmp, "steward.json").write_text(json.dumps({"agent": "pi", "pane": pane, "sid": main_sid}), encoding="utf-8")
        Path(self.tmp, "steward-bookkeeper.sid").write_text(bk_sid, encoding="utf-8")
        Path(self.tmp, "steward-health.sid").write_text(hl_sid, encoding="utf-8")

    def groups(self, sids=("main-sid", "bk-sid", "health-sid")):
        rows = [dict(id=f"w3J:p{i + 1}", sid=sid, name=f"管家后台{i + 1}", hub="aside", **self.idle)
                for i, sid in enumerate(sids)]
        return [("w3J", rows + [dict(id="w3J:p9", sid="other", name="#9 任务", hub="personal", **self.idle)]),
                ("w2M", [dict(id="w2M:p8", sid="w8", name="#8 工作", hub="work", **self.idle)])]

    def test_side_renders_no_quick_bar_and_no_steward_rows(self):
        self.bind()
        side = listing.side(self.groups(), "", ())
        self.assertNotIn("st-quick", side)
        self.assertNotIn("st-q", side)  # 侧栏不再有管家快捷胶囊样式/节点
        self.assertNotIn("w3J%3Ap1", side)
        self.assertNotIn("管家后台", side)
        self.assertIn('data-hub-count="work">1<', side)  # 工作/个人列表和计数都不含 3 个后台会话
        self.assertIn('data-hub-count="personal">1<', side)
        self.assertIn('data-hub-count="all">2<', side)
        self.assertNotIn('data-hub="aside"', side)
        self.assertNotIn("<h3>置顶</h3>", side)

    def test_no_quick_bar_whatever_session_is_selected(self):
        self.bind()
        for selected in ("", "w3J:p1", "w3J:p2", "w3J:p3"):
            side = listing.side(self.groups(), selected, ())
            self.assertNotIn("st-quick", side, selected)

    def test_unbound_files_still_render_no_quick_bar(self):
        Path(self.tmp, "steward.json").write_text(json.dumps({"agent": "pi", "pane": "", "sid": ""}), encoding="utf-8")
        side = listing.side(self.groups(), "", ())
        self.assertNotIn("st-quick", side)
        self.assertNotIn("管家后台", side)

    def test_side_hides_steward_rows_even_without_bindings(self):
        side = listing.side(self.groups(), "", ())  # 没绑定文件也照 hub 字段剔除
        self.assertNotIn("管家后台", side)
        self.assertNotIn("st-quick", side)

    def test_split_title_preserves_full_name_in_data_search(self):
        groups = [("货代", [dict(id="w2M:p4", sid="w4", name="#4 午方水产接入", hub="work", cat="onboard", **self.idle)])]
        side = listing.side(groups, "", ())
        self.assertIn('data-search="#4 午方水产接入 · 货代"', side)
        self.assertIn('<span class="nm"><b class="row-no">#4</b> 午方水产接入</span>', side)


if __name__ == "__main__":
    unittest.main()
