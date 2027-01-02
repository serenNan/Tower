"""待你指示列表：渲染、点击跳转脚本装配进会话页、整页脚本语法守卫、左栏不再插列表（改中间栏圆形按钮）。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_waitlist as wl  # noqa: E402
from tower_app.features.web.chat.mirror_sessions_ui import JS  # noqa: E402
from tests import jsguard  # noqa: E402

ROWS = [{"line": "old", "target": "w1:p2", "id": "w1:p1", "name": "#2 弹框", "min": None, "shell_min": None, "sum": "", "tag": "later", "hub": "work"},
        {"line": "you", "target": "w1:p3", "id": "w1:p3", "name": "#3 <x>", "min": 75, "shell_min": None, "sum": "做完了", "tag": "urgent", "hub": "personal", "tid": "3", "created": "2026-11-16T10:00:00"},
        {"line": "you", "target": "w1:p4", "id": "w1:p4", "name": "#4 y", "min": 12, "shell_min": None, "sum": "", "tag": "normal", "hub": "work"},
        {"line": "you", "target": "w1:p5", "id": "w1:p5", "name": "#5 z", "min": 2, "shell_min": None, "sum": "", "tag": "later", "hub": "work"}]


def setUpModule():
    """清单现在停用（wl.ON=False），代码还留着：这里在打开的状态下照常守着，停用的样子见 test_mirror_ui_bell_only。"""
    on = mock.patch.object(wl, "ON", True)
    on.start()
    unittest.addModuleCleanup(on.stop)


class TestRender(unittest.TestCase):
    def test_empty_renders_nothing(self):
        d = wl.data([])
        self.assertEqual({k: d[k] for k in ("waitlist", "wlcount", "wlidle", "wlhot")},
                         {"waitlist": "", "wlcount": "", "wlidle": False, "wlhot": False})
        self.assertEqual((d["items"], d["counts"]), ([], {"all": 0, "work": 0, "personal": 0}))  # 结构化字段照给空表

    def test_items_and_counts_follow_html(self):
        d = wl.data(ROWS)
        self.assertEqual([(i["urgency"], i["hub"]) for i in d["items"]],
                         [("urgent", "work"), ("urgent", "personal"), ("normal", "work"), ("later", "work")])  # 弹框归急、跟 HTML 分层一致
        self.assertEqual(d["counts"], {"all": 4, "work": 3, "personal": 1})  # 跟 wl-tabs 上的 <b> 同口径
        self.assertEqual(d["items"][2]["summary"], "已完成当前步骤")  # 摘要口径跟 HTML 行一致
        self.assertEqual(d["items"][0]["age"], "弹框待点")  # 弹框不按停了几分钟算
        self.assertEqual(d["items"][1]["age"], "1 小时")
        self.assertEqual((d["items"][1]["target"], d["items"][1]["title"], d["items"][1]["id"]), ("w1:p3", "#3 <x>", "3"))

    def test_rows_link_to_target_and_escape(self):
        h = wl.render(ROWS)
        self.assertIn('href="/s/w1%3Ap2" data-pid="w1:p2"', h)  # 弹框跳到弹框的那个 pane
        self.assertIn("#3 &lt;x&gt;", h)
        self.assertIn("1 小时", h)
        self.assertIn("已完成当前步骤", h)
        self.assertIn("已完成当前步骤", h)
        self.assertIn("权限框 / 选择题", h)
        self.assertEqual((wl.data(ROWS)["wlcount"], wl.data(ROWS)["wlhot"]), ("2", True))  # 有急的：红色只数急的（弹框算急）
        self.assertEqual((wl.data(ROWS[2:])["wlcount"], wl.data(ROWS[2:])["wlhot"], wl.data(ROWS[2:])["wlidle"]), ("1", False, False))  # 只有普通+稍后：黄色只数普通
        later = [dict(ROWS[3]), dict(ROWS[3], target="w1:p6")]
        self.assertEqual((wl.data(later)["wlcount"], wl.data(later)["wlidle"]), ("2", True))  # 只剩稍后：灰色显示稍后件数
        self.assertFalse(wl.data(ROWS)["wlidle"])
        self.assertTrue(wl.data(ROWS[1:2])["wlhot"])  # 只有一个急的也标红

    def test_tag_icons_hub_counts_and_layers(self):
        h = wl.render(ROWS)
        self.assertIn('class="wl-g urgent" title="急（点击改）"', h)  # 台账线：图标是按钮，带三元身份
        self.assertIn('data-id="3" data-pane="w1:p3" data-created="2026-11-16T10:00:00"', h)
        self.assertIn('class="wl-g normal" role="img" title="普通"', h)
        self.assertIn('data-wl-hub="work">工作 <b>3</b>', h)
        self.assertIn('data-wl-hub="personal">个人 <b>1</b>', h)
        layers = [h.index(f'<section class="wl-sec {k}">') for k in ("urgent", "normal", "later")]
        self.assertEqual(layers, sorted(layers))  # 急 -> 普通 -> 稍后
        self.assertIn("稍后 <b>1</b>", h)  # 标了稍后的弹框归急层
        self.assertGreater(h.index("#5 z"), layers[2])
        self.assertLess(h.index("#2 弹框"), layers[1])  # 弹框（标了稍后）放在急层
        self.assertNotIn('wl-sec normal', wl.render([ROWS[1]]))  # 空层不出
        self.assertIn('<div class="wl-r" data-hub="personal">', h)


def shortcut_events(js, recommended):
    start = js.index('document.addEventListener("keydown",function(e){if(e.key==="Escape")')
    listener = js[start:js.index('function wlMove', start)]
    script = r'''
const events=[], WL={hidden:true}, first={querySelector:selector=>selector==='a.wl-i'?'first':null};
let keydown, rows=[first], visible=true;
const document={activeElement:{tagName:'INPUT',blur:()=>events.push('blur')},
    addEventListener:(type,handler)=>keydown=handler};
const WLW={parentNode:{},dataset:{jumpName:'0'},classList:{contains:name=>name==='none'&&!visible},
    querySelector:selector=>recommended && selector==='.wrec a.wrn:not([hidden])'?'pick':null};
function wlRows(){return rows}
function wlOpen(on){WL.hidden=!on;events.push(on?'open':'close')}
function wlSel(row){events.push(row===first?'selected':'wrong')}
function wlRecGo(link){events.push('rec:'+link)}
function wlGo(link){events.push('go:'+link)}
function press(shiftKey){keydown({metaKey:true,code:'KeyU',shiftKey,preventDefault:()=>events.push('prevent')})}
''' + listener + r'''
visible=false;press(false);press(true);visible=true;
press(false);press(true);press(true);
recommended=false;rows=[];press(false);
console.log(JSON.stringify(events));
'''
    return json.loads(subprocess.check_output(['node', '-e', 'let recommended=' + json.dumps(recommended) + ';' + script]))


class TestScript(unittest.TestCase):
    def test_shortcuts_with_recommendation_name_hidden(self):
        self.assertEqual(shortcut_events(wl.JS, True), [
            'prevent', 'blur', 'rec:pick', 'prevent', 'blur', 'open', 'selected',
            'prevent', 'close', 'prevent', 'blur'])

    def test_click_handler_wired_into_session_page(self):
        js = jsguard.scripts(JS)[0]
        self.assertIn('closest("a.wl-i")', js)
        self.assertIn('go(a.getAttribute("href"),true,null)', js)
        self.assertIn("function wlFilter()", js)
        self.assertIn('fetch("/sessions/tag"', js)
        self.assertNotIn("__WLI__", js)
        self.assertIn('e.metaKey&&!e.altKey&&!e.ctrlKey&&!e.isComposing&&e.code==="KeyU"', js)
        for key in ('"ArrowDown"', '"ArrowUp"', '"Tab"', '"Enter"'):
            self.assertIn(key, js)  # 键盘上下选、Tab 切分类、Enter 进
        self.assertIn('<symbol id="wli-urgent"', js)  # 图标 sprite 只在脚本里出一次
        self.assertEqual([n for n in jsguard.undefined_calls(js) if n.startswith("wl")], [])
        self.assertIn('document.querySelector("#main .cw")', js)  # 按钮挂在中间会话栏

    def test_rows_reference_sprite_not_inline_paths(self):
        h = wl.render(ROWS)
        self.assertIn('<use href="#wli-urgent"/>', h)
        self.assertNotIn("<path", h)

    def test_session_page_js_syntax(self):
        for js in jsguard.scripts(JS):
            self.assertEqual(jsguard.check_syntax(js), "")


class TestPage(unittest.TestCase):
    def test_left_column_untouched(self):
        import tower_app.features.web.chat.mirror_sessions as ms
        from unittest import mock
        g = [("s", [dict(id="w1:p1", name="#1 x", status="做完", color="#000", agent="claude", sid=None, workspace_id="w", tab_id="t")])]
        with mock.patch.object(ms, "sessions", return_value=g), mock.patch.object(ms, "_enrich"), \
                mock.patch.object(ms, "_waitlist", return_value=wl.data(ROWS[1:2])):
            h = ms.page(None, "tok")
        self.assertNotIn('id="waitlist"', h[h.index("</header>"):h.index('id="sidelist"')])  # 列表不进左栏，由脚本挂到 .cw
        self.assertIn('<div id="sidelist"', h)  # 现带 data-panes 属性
        self.assertNotIn('id="wlb"', h)


def _row(line, name, tag="normal", hub="work", min_=None, tid="", sid="", target=None):
    return {"line": line, "target": target if target is not None else "w1:" + name, "id": "w1:" + name, "name": name,
            "min": min_, "shell_min": None, "sum": "", "tag": tag, "hub": hub, "tid": tid, "sid": sid, "created": ""}


class TestRecommend(unittest.TestCase):
    """聊天栏顶部的推荐会话单行入口：工作先于个人；同档按人工标签、弹框（真实阻塞）、等得久、稳定键；
    跳过当前会话（子会话按它自己的目标判断），只剩自己时不出名称、只留数字。"""

    def names(self, rows, cur=""):
        return [r["short"] for r in wl.recommend(rows, cur)]

    def test_work_before_personal_old_first_then_wait(self):
        rows = [_row("you", "#8 个人", hub="personal", min_=300),
                _row("you", "#5 工作等人", min_=90),
                _row("old", "#7 工作弹框", min_=1)]
        self.assertEqual(self.names(rows), ["#7 工作弹框", "#5 工作等人", "#8 个人"])

    def test_tid_is_not_an_awaiting_signal(self):
        """台账编号（tid）只说明挂在台账上，不代表明确等你动手：不拿它当「明确待处理」的排序依据。"""
        rows = [_row("you", "#3 台账线", min_=200, tid="3"), _row("you", "#4 无编号", min_=3)]
        self.assertEqual(self.names(rows), ["#3 台账线", "#4 无编号"])  # 只按等得久

    def test_manual_tag_decides_the_pick_not_the_base_order(self):
        """人工标签只叠在挑最佳上（前端同一口径现算）；底序里急不插队，等得久的仍在前。"""
        rows = [_row("you", "#2 普通等久", min_=500), _row("you", "#3 急", tag="urgent", min_=1, tid="3"),
                _row("you", "#4 稍后", tag="later", min_=400)]
        self.assertEqual(self.names(rows), ["#2 普通等久", "#4 稍后", "#3 急"])  # 底序只看等待时长
        self.assertEqual(wl.wrec_pick(wl.recommend(rows))["short"], "#3 急")  # 挑最佳时急在前

    def test_blocked_child_of_current_parent_still_reachable(self):
        """选中的是父会话（行 id=父）时，弹框卡住的子会话仍要能直达，只按它自己的 target 判断当前会话。"""
        rows = [_row("old", "#6 子会话弹框", target="w1:child")]
        self.assertEqual(self.names(rows, "w1:#6 子会话弹框"), ["#6 子会话弹框"])
        rows = [_row("you", "#7 当前", target="w1:#7 当前"), _row("you", "#8 别的", min_=1)]
        self.assertEqual(self.names(rows, "w1:#7 当前"), ["#8 别的"])

    def test_only_self_gives_no_name(self):
        rows = [_row("you", "#3 当前", target="w1:#3 当前")]
        self.assertEqual(wl.recommend(rows, "w1:#3 当前"), [])  # 只剩自己：不出无效名称
        h = wl.render_recommend(wl.recommend(rows, "w1:#3 当前"), "1", False)
        self.assertNotIn("wrn", h)
        self.assertIn('class="wrc"', h)
        self.assertIn(">1<", h)  # 只留数字，仍可点开原列表

    def test_short_name_and_number(self):
        r = wl.recommend([_row("old", "#6 地方 · 等你确认 再确认一次很久的标题")])[0]
        self.assertEqual(r["short"], "#6 地方")
        self.assertEqual(r["target"], "w1:#6 地方 · 等你确认 再确认一次很久的标题")

    def test_render_single_line_entry(self):
        recs = wl.recommend([_row("old", "#6 <b>"), _row("you", "#7 普通", min_=3)], "")
        h = wl.render_recommend(recs, "2", True)
        self.assertIn('#6 &lt;b&gt;', h)  # 名字里只留编号 + 首段，转义
        self.assertIn('href="/s/w1%3A%236%20%3Cb%3E"', h)  # 点名称直达那个会话
        self.assertIn('class="wdot"', h)  # 小红点跟 wlhot（有急的）保持一致
        self.assertIn('class="wrc" aria-label="待你指示：2 件，打开列表"', h)  # 点数字开原列表
        self.assertNotIn('class="wdot"', wl.render_recommend(recs, "1", False))
        self.assertEqual(wl.render_recommend([], "", False), "")  # 没有待你指示就整条不出
        self.assertEqual(wl.render_recommend([], "", True), "")

    def test_data_carries_entry_and_dot_matches_wlhot(self):
        rows = [_row("you", "#4 别的", min_=1), _row("you", "#3 当前", target="w1:#3 当前")]
        d = wl.data(rows, "w1:#3 当前")
        self.assertIn("#4 别的", d["wrec"])
        self.assertNotIn("#3 当前", d["wrec"])  # 当前会话不进推荐
        self.assertEqual(bool(d["wrec"].count("wdot")), d["wlhot"])  # 红点口径 = 原 wlhot
        self.assertEqual(wl.data([])["wrec"], "")


class TestEntryWiring(unittest.TestCase):
    """单行入口挂进聊天栏正常流：共享 CORE 只读 d.wrec 画行；点名称走 go()、点数字开原列表；全页版不挂这行。"""

    def test_core_renders_row_from_feed(self):
        js = wl.CORE
        self.assertIn('function wlRec(d)', js)
        self.assertIn('document.getElementById("wrec")', js)
        self.assertIn("if(box.dataset.h!==d.wrec)", js)  # 同一份就重画不重排

    def test_core_click_behaviour(self):
        js = wl.CORE
        self.assertIn('box.querySelector(".wrc")', js)  # 点数字开原列表（只绑这一行自己的节点，不挂 document 委托）
        self.assertIn("c.addEventListener", js)
        self.assertIn("e.stopPropagation()", js)
        self.assertIn('box.querySelectorAll("a.wrn")', js)  # 每个名称都直达：跳转仍走各页自己的 wlGo
        self.assertIn('typeof wlGo==="function"', js)

    def test_chat_page_mounts_row_inside_cw(self):
        js = jsguard.scripts(JS)[0]
        self.assertIn('id="wrec"', js)
        self.assertIn("cw.insertBefore(", js)  # 聊天栏正常流，第一个子节点，不绝对定位
        self.assertEqual([n for n in jsguard.undefined_calls(js) if n.startswith("wl")], [])
        self.assertEqual(jsguard.check_syntax(js), "")

    def test_chat_css_single_line_without_background(self):
        css = wl.WRAP_CSS
        self.assertIn(".wrec{", css)
        self.assertIn(".wl-w.wlw-rec{position:relative", css)  # 正常流（不绝对定位，不压正文）
        self.assertNotIn("background:var(--card)", css)  # 无底色
        self.assertIn(".wlw-rec>.wl-btn{display:none}", css)  # 会话页不再出圆钮
        self.assertIn("border:0", css)  # 数字是纯文字按钮
        self.assertIn(".wl-w{position:absolute;top:12px;right:14px", css)  # 讲解页圆钮那套绝对定位不动

    def test_number_button_reports_expanded(self):
        h = wl.render_recommend(wl.recommend([_row("a", name="#12 甲")]), "1")
        self.assertIn('aria-expanded="false"', h)  # 初始收起
        self.assertIn('c.setAttribute("aria-expanded",String(!WL.hidden))', wl.CORE)  # 重画时跟上当前开合
        self.assertIn('rc.setAttribute("aria-expanded",String(on))', wl.CORE)  # 开合时同步

    def test_touch_targets_are_large_enough(self):
        css = wl.WRAP_CSS
        self.assertIn("@media (pointer:coarse)", css)
        self.assertIn(".wrec{gap:16px;min-height:44px}", css)  # 正常流里实占 44px，不压正文
        self.assertIn(".wrn,.wrc{display:inline-flex;align-items:center;min-height:44px}", css)  # 两个目标都 >=44px
        self.assertIn(".wrc{min-width:44px", css)
        self.assertNotIn("margin:-", css)  # 不用负外边距把热区铺到正文上
        self.assertNotIn("margin:2px 14px 0 -", css)
        self.assertIn(".wl-w.wlw-rec.none{display:none}", css)  # 没有待你指示时整条不出
        self.assertIn(".wrec .wrn[hidden]{display:none!important}", css)  # 藏起来的名称压过三款共框/独立的 display

    def test_row_clears_doc_button(self):
        css = wl.WRAP_CSS
        self.assertIn("@media (min-width:900px) and (orientation:landscape){.wlw-rec{padding-left:58px}}", css)  # 让开左上讲解页圆钮




class TestHubPicks(unittest.TestCase):
    """服务端首帧的最佳候选（之后前端按同一口径现算）：同类里先比人工档位、同档按底序；
    候选已跳过当前会话，某类没有别的候选就只留数字（点按钮切回那个分类）。"""

    def test_same_hub_prefers_manual_tag(self):
        rows = [_row("you", "#5 工作普通", min_=90), _row("you", "#6 工作急", tag="urgent", min_=500),
                _row("you", "#8 个人", hub="personal", min_=1)]
        self.assertEqual(wl.wrec_pick(wl.recommend(rows), "work")["short"], "#6 工作急")  # 档位优先于等得久
        self.assertEqual(wl.wrec_pick(wl.recommend(rows), "personal")["short"], "#8 个人")  # 只比同类
        self.assertEqual(wl.wrec_pick(wl.recommend(rows))["short"], "#6 工作急")  # 全部：档位优先

    def test_current_session_is_skipped(self):
        rows = [_row("you", "#8 个人", hub="personal", min_=500), _row("you", "#5 工作", min_=90),
                _row("you", "#6 当前工作", min_=600, tag="urgent")]
        self.assertEqual(wl.wrec_pick(wl.recommend(rows, "w1:#6 当前工作"), "work")["short"], "#5 工作")
        self.assertEqual(wl.wrec_pick(wl.recommend(rows, "w1:#6 当前工作"), "personal")["short"], "#8 个人")

    def test_hub_without_other_candidate_has_no_name(self):
        rows = [_row("you", "#5 工作", min_=1), _row("you", "#9 个人", hub="personal", min_=2)]
        recs = wl.recommend(rows, "w1:#9 个人")
        self.assertIsNone(wl.wrec_pick(recs, "personal"))  # 个人只剩当前：该类不出名称
        h = wl.render_recommend(recs, "2", False)
        self.assertEqual(h.count('<a class="wrn"'), 1)  # 只有工作那个候选
        self.assertNotIn("w1:#9 个人", h)

    def test_blocked_still_first_within_same_tag(self):
        rows = [_row("old", "#7 弹框", tag="later", min_=1), _row("you", "#8 稍后", tag="later", min_=500)]
        self.assertEqual(wl.wrec_pick(wl.recommend(rows))["short"], "#7 弹框")  # 真实阻塞在底序里靠前

    def test_counts_and_legacy_fields_unchanged(self):
        rows = [dict(r) for r in ROWS]
        d = wl.data(rows, "")
        self.assertEqual((d["wlcount"], d["wlhot"], d["wlidle"]), ("2", True, False))
        self.assertEqual(d["counts"], {"all": 4, "work": 3, "personal": 1})
        self.assertEqual(set(d), {"waitlist", "wlcount", "wlidle", "wlhot", "items", "counts", "wrec"})  # feed 字段不变


class TestHubPicksScript(unittest.TestCase):
    def test_popup_tip_line_removed(self):
        h = wl.render(ROWS)
        self.assertNotIn("wl-tip", h)  # 弹层里那行说明整行撤掉
        self.assertNotIn("点行首图标改紧急程度", h)
        self.assertIn("#docslist) .wl-tip", wl.LIST_CSS)  # 讲解页还在用这份提示行，样式保留

    def test_shortcut_and_tag_button_untouched(self):
        h = wl.render(ROWS)
        self.assertIn('class="wl-g urgent" title="急（点击改）"', h)  # 改急按钮原样
        self.assertIn('data-wl-hub="work">工作', h)  # 筛选计数原样
        js = wl.CORE
        self.assertIn('e.code==="KeyU"', js)
        self.assertIn('e.key==="Tab"', js)
        self.assertIn("wlFilter()", js)

    def test_js_directs_only_when_active_hub_has_target(self):
        js = wl.CORE
        self.assertIn('a===pick?false:true', js)  # 只露当前最佳一个（其余 hidden，切分类立刻重算）
        self.assertIn("wlPicks()", js.split("function wlFilter()")[1])  # 点分类/Tab 后立刻跟着切
        self.assertIn('box.querySelectorAll("a.wrn").forEach', js)  # 每个名称都绑直达（SPA），不只第一个
        self.assertIn('wlRecGo(a)', js)
        self.assertIn("wlPicks()}", js.split("function wlRec(d)")[1])  # 刷新/feed 更新后重置回激活分类
        self.assertEqual([n for n in jsguard.undefined_calls(jsguard.scripts(JS)[0]) if n.startswith("wl")], [])
        self.assertEqual(jsguard.check_syntax(jsguard.scripts(JS)[0]), "")


class TestManualTagLivePick(unittest.TestCase):
    """「全部」时顶部直达按人工标签现算：同档内沿用后端给的底序（工作 -> 弹框 -> 等得久 -> 稳定键）。
    底序不含人工标签，前端只叠一层档位比较，所以改标签后不必等新 feed 就重挑。"""

    ROWS = [_row("you", "#5 工作普通", min_=90),
            _row("old", "#7 工作弹框", min_=1, tag="later"),
            _row("you", "#8 个人急", hub="personal", min_=300, tag="urgent")]

    def test_personal_urgent_beats_work_normal_and_blocked(self):
        self.assertGreater(wl.rec_key(self.ROWS[2]), wl.rec_key(self.ROWS[0]))  # 底序里工作仍在前
        self.assertLess(wl.tag_key(self.ROWS[2]), wl.tag_key(self.ROWS[0]))  # 档位里个人急在前
        best = wl.wrec_pick(wl.recommend(self.ROWS))
        self.assertEqual((best["name"], best["tag"], best["hub"]), ("#8 个人急", "urgent", "personal"))
        h = wl.render_recommend(wl.recommend(self.ROWS), "3", False)
        self.assertEqual(h.count('<a class="wrn"'), 3)  # 候选全都在
        self.assertEqual(h.count(" hidden"), 2)  # 只露最佳那一个
        shown = [a for a in h.split('<a class="wrn"')[1:] if " hidden" not in a.split(">")[0]]
        self.assertEqual(len(shown), 1)
        self.assertIn("#8 个人急", shown[0])

    def test_same_tier_keeps_first_not_name_order(self):
        """wrec_pick 拿到的已是底序（只剩展示字段）：同档不能按名字重排。"""
        rows = [_row("you", "#9 先", min_=900), _row("you", "#1 后", min_=1)]
        self.assertEqual(wl.wrec_pick(wl.recommend(rows))["short"], "#9 先")  # 等得久的在前，名字不参与二次排序

    def test_same_tier_keeps_base_order(self):
        rows = [_row("you", "#8 个人急", hub="personal", min_=300, tag="urgent"),
                _row("you", "#9 工作急", min_=200, tag="urgent")]
        self.assertEqual(wl.wrec_pick(wl.recommend(rows))["short"], "#9 工作急")  # 同为急：底序（工作优先）

    def test_base_key_has_no_manual_tag(self):
        same = dict(self.ROWS[0], tag="urgent")
        self.assertEqual(wl.rec_key(dict(self.ROWS[0], tag="later")), wl.rec_key(same))  # 底序忽略人工标签
        self.assertEqual(wl.rec_key(self.ROWS[2]), wl.rec_key(dict(self.ROWS[2], tag="later")))

    def test_blocked_does_not_self_promote_to_urgent(self):
        """弹框在底序里靠前（真实阻塞），但标签仍是人工标的那个，不自行升成急。"""
        blocked = _row("old", "#7 弹框", tag="later", min_=1)
        slow = _row("you", "#5 等久", tag="urgent", min_=900)
        self.assertEqual(wl.tag_key(blocked), wl.TAG_RANK["later"])  # 弹框不改标签
        self.assertEqual(wl.wrec_pick(wl.recommend([blocked, slow]))["name"], "#5 等久")  # 手动急优先于弹框


class TestWrecCandidates(unittest.TestCase):
    """wrec 里带全部候选（不含当前会话，沿用原行为），各带 hub/tag/pane：单行只露最佳一项，
    改标签后前端按同一口径重挑，不用等服务端 feed 跟上；失败则不动，后续 feed 收敛。"""

    ROWS = [_row("you", "#5 工作普通", min_=90), _row("you", "#6 工作急", min_=500, tag="urgent"),
            _row("you", "#8 个人", hub="personal", min_=300), _row("you", "#3 当前", target="w1:#3 当前", min_=600)]

    def test_all_candidates_rendered_with_tag_and_pane(self):
        h = wl.render_recommend(wl.recommend(self.ROWS, "w1:#3 当前"), "4", False)
        self.assertEqual(h.count('<a class="wrn"'), 3)  # 当前会话照旧不进候选
        self.assertIn('data-tag="urgent" data-pane="w1:#6 工作急"', h)
        self.assertIn('data-hub="personal"', h)
        self.assertNotIn("#3 当前", h)

    def test_number_button_and_aria_untouched(self):
        h = wl.render_recommend(wl.recommend(self.ROWS), "4", False)
        self.assertIn('class="wrc" aria-label="待你指示：4 件，打开列表"', h)
        self.assertIn('aria-expanded="false"', h)
        self.assertIn('data-hub="work"', h)

    def test_hub_filter_picks_own_class(self):
        recs = wl.recommend(self.ROWS)
        self.assertEqual(wl.wrec_pick(recs, "personal")["name"], "#8 个人")
        self.assertEqual(wl.wrec_pick(recs)["name"], "#6 工作急")  # 全部：档位优先


class TestPickScript(unittest.TestCase):
    """JS 侧每次重挑：先比人工档位（wlOver 里刚改的优先于 data-tag），同档按 DOM 序（后端底序）；
    只露一个名字。改标签成功当场重挑，不等服务端 feed。"""

    def test_picker_compares_tag_then_dom_order(self):
        js = wl.CORE
        self.assertIn("function wlPicks(", js)
        self.assertIn("function wlOverTag(", js)
        self.assertIn("wlOverTag(a.dataset.tag", js)  # 刚改的档位优先于 data-tag
        self.assertIn("a===pick?false:true", js)  # 只露最佳那一个

    def test_tag_change_repicks_without_resetting_override(self):
        js = wl.CORE
        moved = js.split("function wlSetTag(", 1)[1].split("function ", 1)[0]
        self.assertIn("wlOver[g.dataset.pane]={tag:tag", moved)  # 成功后才记 override
        self.assertIn("wlMove(g,tag);wlFilter()", moved)  # 挪层 + 筛选里带 wlPicks
        self.assertNotIn("wlApply()", moved)  # 不能把刚存的标签当后端已确认清掉
        self.assertIn("wlPicks()", js.split("function wlFilter()", 1)[1].split("function ", 1)[0])

    def test_failure_keeps_row_and_override_untouched(self):
        js = wl.CORE
        catch = js.split(".catch(function(err)", 1)[1].split("function ", 1)[0]
        self.assertNotIn("wlMove", catch)  # 保存失败：行不挪、档位不改
        self.assertNotIn("wlOver[", catch)  # 也不记 override，后续 feed 自然收敛
        self.assertIn("保存失败", catch)  # 照旧给提示

    def test_unchanged_shortcuts_and_number(self):
        js = wl.CORE
        self.assertIn('e.code==="KeyU"', js)
        self.assertIn('e.key==="Tab"', js)
        self.assertIn("wlOpen(WL.hidden)", js)  # 数字仍开列表
        self.assertEqual([n for n in jsguard.undefined_calls(jsguard.scripts(JS)[0]) if n.startswith("wl")], [])
        self.assertEqual(jsguard.check_syntax(jsguard.scripts(JS)[0]), "")


class TestPickBehaviour(unittest.TestCase):
    """用 node 跑真实 CORE 里的 wlPicks / wlOverTag：覆盖「原非首人选升急」到「降级回退」到「feed 未到仍稳」。"""

    def run_pick(self, defs, hub="all", over=None, now=1000):
        js = wl.CORE
        funs = js[js.index("function wlOverTag"):js.index("function wlRecGo")]
        script = ((Path(__file__).parent / "fixtures/wl_pick_harness.js").read_text(encoding="utf-8")
                  + "\n" + funs + "\n"
                  + f"wlHub={json.dumps(hub)};NOW={now};"
                  + "wlOver=" + json.dumps(over or {}) + ";"
                  + "rows(" + json.dumps(defs) + ");wlPicks();"
                  + "console.log(JSON.stringify(WLW._a.map(function(a){return [a.dataset.pane,a.hidden]})))")
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as f:
            f.write(script)
            f.flush()
            r = subprocess.run(["node", f.name], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        return json.loads(r.stdout)

    DEFS = [["work", "normal", "p1"], ["work", "normal", "p2"], ["personal", "normal", "p3"]]

    def shown(self, out):
        return [p for p, hidden in out if not hidden]

    def test_first_by_base_order_without_tags(self):
        self.assertEqual(self.shown(self.run_pick(self.DEFS)), ["p1"])

    def test_non_first_becomes_urgent_and_is_picked_at_once(self):
        over = {"p2": {"tag": "urgent", "until": 2000}}
        self.assertEqual(self.shown(self.run_pick(self.DEFS, over=over)), ["p2"])

    def test_personal_urgent_beats_work_normal_in_all(self):
        over = {"p3": {"tag": "urgent", "until": 2000}}
        self.assertEqual(self.shown(self.run_pick(self.DEFS, over=over)), ["p3"])

    def test_stale_feed_still_uses_override(self):
        """服务端 feed 还没跟上（data-tag 仍是 normal）：override 未过期就继续按新标签选。"""
        self.assertEqual(self.shown(self.run_pick(self.DEFS, over={"p2": {"tag": "urgent", "until": 1500}}, now=1200)), ["p2"])

    def test_downgrade_falls_back(self):
        over = {"p2": {"tag": "later", "until": 2000}}
        self.assertEqual(self.shown(self.run_pick(self.DEFS, over=over)), ["p1"])
        self.assertEqual(self.shown(self.run_pick(self.DEFS, over={"p1": {"tag": "later", "until": 2000}})), ["p2"])

    def test_expired_override_ignored(self):
        self.assertEqual(self.shown(self.run_pick(self.DEFS, over={"p2": {"tag": "urgent", "until": 900}}, now=1000)), ["p1"])

    def test_hub_filter_keeps_only_own_class(self):
        out = self.run_pick(self.DEFS, hub="personal")
        self.assertEqual(self.shown(out), ["p3"])

    def test_no_target_list_keeps_all_hidden(self):
        self.assertEqual(self.shown(self.run_pick([])), [])


if __name__ == "__main__":
    unittest.main()
