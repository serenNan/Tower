"""看对话页交互：/s/<pane>/m JSON、折叠、下拉、滚动锁定、CSP。复用 test_mirror_server 的假服务。"""
import json
import re
import unittest

from unittest import mock

from tests import test_mirror_server as T
import tower_app.features.web.chat.mirror_sessions as ms
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_app.features.web.home.mirror_list as listing
import tower_app.features.web.core.ui_theme as ui_theme


class TestUI(T.TestSessionsPage):
    def setUp(self):
        super().setUp()
        self.f = next(self.tmp.rglob("s1.jsonl"))

    def add(self, text, ts="t2"):
        with open(self.f, "a") as fh:
            fh.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}, "timestamp": ts}) + "\n")

    def test_subagents_reuse_runtime_dot_and_scroll_without_avatar_chrome(self):
        self.assertIn('--old:#e02e2a', ui_theme.TOKENS)
        self.assertIn('--old:#ff6b6b', ui_theme.TOKENS)
        self.assertIn('.dot[data-k="codex"]{', ui.CSS)
        self.assertIn('.side .subagents>.dot{width:16px;height:16px;margin-left:-3px}', ui.CSS)
        self.assertIn('.side .subagents{display:flex;align-items:center;flex:0 1 auto;min-width:0;min-height:16px;overflow-x:auto', ui.CSS)
        self.assertIn('data-k="generic"', ui.CSS)
        self.assertNotIn('.side .subagent::before', ui.CSS)
        self.assertNotIn('.side .subagent::after', ui.CSS)

    def feed(self):
        code, body, _ = self.req("GET", "/s/w1%3Ap1/m")
        self.assertEqual(code, 200)
        return json.loads(body)

    def test_new_session_component_only_on_full_page(self):
        for route in ("/s", "/s/w1%3Ap1"):
            code, page, _ = self.req("GET", route)
            self.assertEqual(code, 200)
            self.assertEqual(page.count('id="ns-open"'), 1)
            self.assertEqual(page.count('id="ns-modal"'), 1)
            self.assertIn('.ns-overlay{', page)
            self.assertNotIn('id="q"', page)  # 找会话用 ⌘P，列表上不再放搜索框
            self.assertLess(page.index('id="ns-open"'), page.index('id="sidelist"'))
        _, page, _ = self.req("GET", "/s/w1%3Ap1?embed=1")
        self.assertNotIn('id="ns-open"', page)
        self.assertNotIn('id="ns-modal"', page)
        self.assertNotIn('.ns-overlay{', page)

    def test_subw_icons_fixed_16_icon_16_gap_neg3_and_selected_tint_without_frame(self):
        css = ui.CSS
        wrapper = re.search(r"\.side \.subagents>\.subw\{([^}]*)\}", css).group(1)
        first = re.search(r"\.side \.subagents>\.subw:first-child\{([^}]*)\}", css).group(1)
        icon = re.search(r"\.side \.subagents>\.subw>\.dot\{([^}]*)\}", css).group(1)
        sel = re.search(r"\.side \.subagents>\.subw\.subsel\{([^}]*)\}", css).group(1)
        self.assertIn("flex:none", wrapper)
        self.assertIn("width:16px", wrapper)
        self.assertIn("height:16px", wrapper)
        self.assertIn("margin-left:-3px", wrapper)
        self.assertIn("border-radius:5px", wrapper)
        self.assertNotIn("margin-left:4px", wrapper)
        self.assertIn("margin-left:0", first)
        self.assertIn("width:16px", icon)
        self.assertIn("height:16px", icon)
        self.assertIn("margin:0", icon)
        self.assertIn("background:color-mix(in srgb,var(--acc) 22%,transparent)", sel)
        self.assertNotIn("box-shadow", sel)
        self.assertNotIn("border", sel)
        self.assertNotIn("background", icon)
        self.assertNotIn("background", wrapper)
        media = "".join(re.findall(r"@media[^{]*\{[^}]*\}", css))
        self.assertNotIn(".subagents>.subw", media)
        self.assertNotIn(".subw.subsel", media)

    def test_subagent_rows_align_parent_on_title_and_use_smaller_icons(self):
        self.assertIn('.side a:has(.row-bottom)>.dot[data-k]{align-self:flex-start;', ui.CSS)
        self.assertIn('.side .subagents>.dot{width:16px;height:16px;margin-left:-3px}', ui.CSS)
        self.assertIn('.side a .row-bottom{justify-content:flex-start;gap:5px;flex-wrap:nowrap;overflow:hidden}', ui.CSS)
        self.assertIn('.side a .row-no{font-weight:700}', ui.CSS)  # 只加粗：字号、颜色都跟标题一样，列表里颜色已经够多
        self.assertIn('.side a .row-bottom{min-height:max(16px,1.2em);line-height:max(16px,1.2em)}.side a .sm.row-bottom:empty{display:flex}', ui.CSS)  # 带 .sm 才压得过后面的 .sm:empty 隐藏
        self.assertIn('.side a .sm:empty{display:none}', ui.CSS)
        self.assertNotIn('.row-bottom .ct{margin-right:0;margin-left:auto}', ui.CSS)

    def test_doc_cards_only_for_enabled_ai_bubbles(self):
        root = self.tmp / ".local" / "handoff"
        root.mkdir(parents=True)
        doc = root / "x.html"
        doc.write_text("<h1>讲解</h1>")
        with mock.patch.dict("os.environ", {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(root)})}):
            for role, enabled, expected in (("ai", True, True), ("ai", False, False), ("me", True, False)):
                markup = ms._bubble(role, "", f"讲解页 {doc}", pane="p1", docs=enabled)[1]
                self.assertEqual('class="doclink"' in markup, expected)
            for agent in ("opencode", "codex", "agy", "claude", "pi"):
                pane = {"id": "p1", "agent": agent}
                markup = ms._bubbles([("ai", "", f"讲解页 `{doc}`", "t", [])], pane)[0][1]
                self.assertIn('class="doclink"', markup, agent)

    def test_feed_shape_and_stable_id(self):
        a, b = self.feed(), self.feed()
        self.assertEqual(a, b)
        self.assertEqual([m["id"] for m in a["msgs"]], [m["id"] for m in b["msgs"]])
        self.assertEqual(len(a["msgs"]), 2)
        self.assertEqual((a["status"], a["color"]), ("在跑", "var(--run)"))
        self.assertEqual(a["sessions"][0]["id"], "w1:p1")
        self.assertIn(f'data-id="{a["msgs"][0]["id"]}"', a["msgs"][0]["html"])
        self.assertEqual(len(a["msgs"][0]["id"]), 12)

    def test_feed_append(self):
        n = len(self.feed()["msgs"])
        self.add("新的一条")
        d = self.feed()
        self.assertEqual(len(d["msgs"]), n + 1)
        self.assertIn("新的一条", d["msgs"][-1]["html"])

    def test_new_ai_reply_has_highlights_on_page_and_feed(self):
        self.add("**结论**已完成。要你拍：继续吗？")
        markup = self.feed()["msgs"][-1]["html"]
        self.assertIn('<p class="chat-sec-ask"><strong>结论</strong>已完成。要你拍：继续吗？</p>', markup)
        self.assertNotIn('class="ask-hl"', markup)
        code, body, _ = self.req("GET", "/s/w1%3Ap1")
        self.assertEqual(code, 200)
        self.assertIn(markup, body)
        self.assertIn('.b.ai>.in>p:first-child{', body)
        self.assertIn('.b.ai>.in strong{', body)

    def test_waiting_decisions_are_attached_only_by_session_javascript(self):
        self.add("AWAITING: 1. 确认方案 2. 确认时间")
        markup = self.feed()["msgs"][-1]["html"]
        self.assertIn('class="awaiting-items"', markup)
        self.assertNotIn('awbtn-controls', markup)
        code, body, _ = self.req("GET", "/s/w1%3Ap1")
        self.assertEqual(code, 200)
        self.assertIn('function awRefresh()', body)
        self.assertIn('function sendText(v,it)', body)

    def test_chat_waiting_groups_on_page_and_new_feed(self):
        self.add("AWAITING: 1. 你回方案 2. 等 Codex 跑测试 3. 你定时间")
        markup = self.feed()["msgs"][-1]["html"]
        self.assertIn('<div class="aw-others"><b>在等别人</b>', markup)
        self.assertIn('<li>2. 等 Codex 跑测试</li>', markup)
        self.assertIn('>3. 你定时间</li>', markup)
        code, body, _ = self.req("GET", "/s/w1%3Ap1")
        self.assertEqual(code, 200)
        self.assertIn(markup, body)
        self.assertIn('border-left-color:var(--oth)', body)

    def test_feed_errors(self):
        for p in ("/s/w9%3Ap9/m", "/s/..%2f/m", "/s/a/b/m"):
            self.assertEqual(self.req("GET", p)[0], 404, p)

    def test_page_features(self):
        self.add("长" * 700)
        self.add("行\n" * 15, ts="t3")
        _, body, hdr = self.req("GET", "/s/w1%3Ap1")
        self.assertNotIn("http-equiv", body)
        self.assertIn("overscroll-behavior", body)
        # 会话切换按钮和抽屉不用 select；设置配色、新建弹窗允许使用。
        switch = body.split('id="sw"', 1)[1].split('</button>', 1)[0]
        drawer = body.split('<div class="side"', 1)[1].split('<div class="main"', 1)[0]
        self.assertNotIn("<select", switch + drawer)
        self.assertIn('id="sw"', body)
        self.assertIn('id="scrim"', body)
        self.assertIn('rel="manifest"', body)
        self.assertEqual(re.sub(r'<script.*?</script>', '', body, flags=re.S).count('" data-id="'), 4)
        self.assertEqual(body.count(" fold\" data-id"), 0)  # 长的都是助手回复，不折叠
        self.assertEqual(body.count("展开全文</button>"), 0)

    def test_csp(self):
        for path in ("/s/w1%3Ap1", "/s/w1%3Ap1/m"):
            self.assertIn("connect-src 'self'", self.req("GET", path)[2].getheader("Content-Security-Policy"))
        self.assertIn("connect-src 'none'", self.req("GET", "/f/tower/a.png")[2].getheader("Content-Security-Policy"))

    def test_feed_has_appr_and_lists(self):
        d = self.feed()
        self.assertIsNone(d["appr"])  # 在跑，不是等确认
        # 首屏与轮询同 status_line 结构；pane list 无 terminal_id/scroll 时四项未知
        self.assertEqual(set(d["status_line"]), {"model", "effort", "five", "seven", "source", "runtime"})
        self.assertEqual(d["status_line"]["source"], "unknown")
        self.assertEqual([d["status_line"][k] for k in ("model", "effort", "five", "seven")],
                         [None, None, None, None])         # runtime 只加展示身份，核心字段与 source 不放松
        self.assertIn('data-pid="w1:p1"', d["side"])
        self.assertNotIn("opts", d)

    def test_longpoll_refreshes_dot_when_only_awaiting_changes(self):
        pane = dict(id="w1:p1", sid="s1", name="#3 部署", status="做完", color="#2f6fdb", agent="codex")
        status = self.tmp / "status"
        status.mkdir()
        self.enterContext(mock.patch.dict("os.environ", {"TOWER_BOARD_STATUS_DIR": str(status)}))
        self.enterContext(mock.patch.object(ms, "sessions", return_value=[("Tower", [pane])]))
        self.enterContext(T.Clock().patch(ms.mirror_wait))
        tokens = []
        for aw, key, label in (("用户批方案", "you", "待你指示"), ("部署台合并", "oth", "等别人"), ("", "idle", "空闲")):
            (status / "s1.json").write_text(json.dumps({"awaiting": aw}))
            ms.mirror_wait._c[:] = [0.0, None, ""]
            path = "/s/w1%3Ap1/m" + ("?wait=5&since=" + tokens[-1] if tokens else "")
            code, body, _ = self.req("GET", path)
            self.assertEqual(code, 200)
            data = json.loads(body)
            self.assertIn(f'style="background:var(--{key})"', data["side"])
            self.assertNotIn('data-s=', data["side"])
            self.assertIn('data-k="codex"', data["side"])
            self.assertIn(f'aria-label="{label}"', data["side"])
            tokens.append(data["tok"])
        self.assertEqual(len(set(tokens)), 3)

    def test_pending_choice_dots_and_longpoll_fall_back(self):
        pane = dict(id="w1:p1", sid="s1", name="#9 点选", status="等确认", color="#e5484d", agent="claude")
        self.enterContext(mock.patch.object(ms, "sessions", return_value=[("Tower", [pane])]))
        self.enterContext(mock.patch.object(ms.appr, "card", side_effect=lambda p:
            {"q": "选择方案", "opts": [[1, "继续"]]} if p["status"] == "等确认" else None))
        self.enterContext(T.Clock().patch(ms.mirror_wait))
        tokens = []
        for status, color, want, label in (("等确认", "#e5484d", "var(--old)", "等你点选"),
                                           ("在跑", "#1f9d55", "#1f9d55", "在跑")):
            pane.update(status=status, color=color)
            ms.mirror_wait._c[:] = [0.0, None, ""]
            path = "/s/w1%3Ap1/m" + ("?wait=5&since=" + tokens[-1] if tokens else "")
            code, body, _ = self.req("GET", path)
            self.assertEqual(code, 200)
            d = json.loads(body)
            self.assertEqual((d["color"], d["dot_label"]), (want, label))
            self.assertEqual(bool(d["appr"]), status == "等确认")
            self.assertEqual('aria-label="等你点选"' in d["side"], status == "等确认")
            tokens.append(d["tok"])
            _, page, _ = self.req("GET", "/s/w1%3Ap1")
            # 左栏、标题、手机顶栏三个状态点；初次打开和轮询一致。
            dots = re.findall(r'<span class="dot"[^>]*>', page)
            self.assertEqual(len(dots), 3)
            for index, dot in enumerate(dots):
                expected = "var(--run)" if status == "在跑" and index == 1 else want
                self.assertIn(f'style="background:{expected}"', dot)
                self.assertIn('data-k="claude"', dot)
                self.assertNotIn('data-s=', dot)
                self.assertIn(f'aria-label="{label}"', dot)
                if index == 2:  # 桌面聊天标题照旧带悬浮状态
                    self.assertIn(f'title="{label}"', dot)
                else:  # 手机顶栏与侧栏行都不带状态悬浮
                    self.assertNotIn(f'title="{label}"', dot)
        self.assertNotEqual(*tokens)

    def test_me_bubble_carries_raw_for_optimistic_swap(self):
        h = ms._bubble("me", "", "你好\n  世界 <b>", "t")[1]
        self.assertIn('data-raw="你好 世界 &lt;b&gt;"', h)
        self.assertNotIn("data-raw", ms._bubble("ai", "", "x", "t")[1])

    def test_code_copy_button_hit_layer_above_pre(self):
        """复制按钮要盖在 pre 这块矩形之上：pre 铺满整个代码块，按钮在它下面时点击落到 pre，
        委托 closest(".cp") 拿不到，点了完全没反应。"""
        css = ui.CSS
        cp = re.search(r"\.cp\{([^}]*)\}", css).group(1)
        pre = re.search(r"\.cb pre\{([^}]*)\}", css).group(1)
        layer = lambda block: int(re.search(r"z-index:(-?\d+)", block).group(1))
        self.assertGreater(layer(cp), layer(pre))
        self.assertIn("position:absolute", cp)

    def test_bubble_fold_only_long(self):
        self.assertNotIn("fold", ms._bubble("me", "", "短", "t")[1])
        self.assertIn(" fold", ms._bubble("me", "", "x" * 601, "t")[1])
        self.assertNotIn("fold", ms._bubble("ai", "", "x" * 601, "t")[1])  # 助手回复从不折叠
        self.assertEqual(ms._bubble("ai", "", "x", "t")[0], ms._bubble("ai", "", "x", "t")[0])
        self.assertNotEqual(ms._bubble("ai", "", "x", "t")[0], ms._bubble("me", "", "x", "t")[0])

    def test_mount_sticks_to_bottom_after_card_shows_up(self):
        """挂载里卡片刚由藏变露会顶高可视区：挂载完补一次贴底；上翻看历史（不贴底）就不贴。"""
        js = ui.JS.replace("__EXT__", "")
        self.assertIn('var bottomed=c&&gap()<=80;mounts.forEach(function(f){f()});if(bottomed){down(false);sync()}poll()', js)




class TestNoRoutineStatusText(T.Base):
    """列表与手机顶部只用颜色和读屏名表达常规状态；异常原因照旧可见（trim-session-status-text）。"""

    ROUTINE = ("待你指示", "后台运行中", "在跑", "空闲", "做完", "等别人", "等你点选")

    def setUp(self):
        super().setUp()
        self.pane = dict(id="w1:p1", sid=None, name="#3 部署", status="空闲", color="#8b8d98", agent="claude")
        for patcher in (mock.patch.object(ms, "sessions", side_effect=lambda *a, **k: [("Tower", [self.pane])]),
                        mock.patch.object(ms.mc, "warm"),
                        mock.patch.object(ms, "_msgs", return_value=(None, [], None)),
                        mock.patch.object(ms, "_enrich")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.enterContext(T.Clock().patch(ms.mirror_wait))

    def line(self, label, color="var(--run)"):
        status = "在跑" if label == "在跑" else "空闲"
        self.pane.update(line="run", line_label=label, line_root="w1:p1", line_bg="", color=color, status=status)

    def switch_top(self, body):
        return body.split('<button type="button" class="sw" id="sw"', 1)[1].split("</button>", 1)[0]

    def row(self, body):
        return re.search(r'<a[^>]*data-pid="w1:p1"[^>]*>.*?</a>', body, re.S).group()

    def assert_clean(self, markup, label, what):
        for word in self.ROUTINE:
            self.assertNotIn(f">{word}<", markup, what)
            self.assertNotIn(f' title="{word}"', markup, what)
        dot = re.search(r'<span class="dot"[^>]*>', markup).group()
        self.assertIn(f'aria-label="{label}"', dot, what)
        self.assertNotIn("title=", dot, what)

    def own(self, label):
        """列表行点按本人状态：本人空闲就写空闲，不背整条线的线文案。"""
        return "在跑" if self.pane["status"] == "在跑" else "空闲"

    def test_open_page_drops_routine_status_in_row_and_mobile_top(self):
        for label, color in (("在跑", "var(--run)"), ("后台运行中", "var(--oth)"),
                             ("待你指示", "var(--you)"), ("等别人", "var(--oth)"), ("空闲", "var(--idle)")):
            with self.subTest(label=label):
                self.line(label, color)
                _, page, _ = self.req("GET", "/s/w1%3Ap1")
                top = self.switch_top(page)
                self.assert_clean(top, label, f"手机顶部 {label}")
                self.assertNotIn('id="swst"', top)
                self.assertIn("部署", top)
                row = self.row(page)
                self.assert_clean(row, self.own(label), f"列表行 {label}")
                self.assertNotIn("<small>", row)

    def test_switch_first_packet_and_poll_lists_clean(self):
        for label in ("在跑", "待你指示", "等别人", "空闲"):
            with self.subTest(label=label):
                self.line(label)
                code, body, _ = self.req("GET", "/s/w1%3Ap1?part=main")
                self.assertEqual(code, 200)
                data = json.loads(body)
                self.assert_clean(data["sw"], label, f"切换首包 {label}")
                self.assert_clean(self.row(data["side"]), self.own(label), f"切换首包列表 {label}")
                code, body, _ = self.req("GET", "/s/w1%3Ap1/m?wait=5")
                self.assertEqual(code, 200)
                self.assert_clean(self.row(json.loads(body)["side"]), self.own(label), f"轮询列表 {label}")

    def test_poll_keeps_desktop_title_and_stops_filling_mobile_status(self):
        hook = ui.JS.split('hooks.push(function(d){', 1)[1].split("rwHistoryRev", 1)[0]
        self.assertNotIn("swst", hook)
        self.assertIn("st.textContent=lb", hook)
        self.assertIn('#sw .dot', hook)
        self.assertIn("aria-label", hook)

    def test_abnormal_reasons_stay_visible(self):
        base = dict(id="w1:p1", name="#4 x", status="空闲", color="#000")
        for extra, word in (({"stuck": "等了 40 分钟没动静"}, "卡住"),
                            ({"identity_pending": True}, "会话 ID 未就绪"),
                            ({"parent_invalid": True}, "归属失效")):
            with self.subTest(word=word):
                self.assertIn(word, listing._row({**base, **extra}, None, (), {"w1:p1": "idle"}))

    def test_pending_session_top_shows_reason_without_routine_status(self):
        self.pane.update(sid=None, status="空闲", agent="codex", identity_pending=True,
                         terminal_id="t", workspace_id="w", tab_id="t")
        with mock.patch.object(ms, "_msgs", side_effect=AssertionError("不应读 transcript")):
            code, body, _ = self.req("GET", "/s/w1%3Ap1?part=main")
        self.assertEqual(code, 200)
        top = json.loads(body)["sw"]
        self.assertIn("会话 ID 未就绪", top)
        for word in self.ROUTINE:
            self.assertNotIn(f">{word}<", top)


if __name__ == "__main__":
    unittest.main()
