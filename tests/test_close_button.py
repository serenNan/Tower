"""关闭会话的菜单项与确认层：两端都可见、靠 document 委托活着、回包按代次与当前会话丢弃。"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_chat_view as view  # noqa: E402
import tower_app.features.sessions.closeout.mirror_close_button as cl  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_app.features.web.core.mirror_ui_morebtn as mb  # noqa: E402

PANE = {"id": "w1:p1", "name": "#1 测试", "status": "空闲", "sid": "01a23795-8699-7082-b9b2-752f6b8373b0"}
DATA = {"msgs": [], "matdot": False, "hasdoc": True, "docbody": "x", "ring": {}, "git": None, "bgrun": [], "subs": [],
        "mat": "", "codex": ""}


def page(pane=PANE, tok="tok"):
    with mock.patch.object(view, "transcript_path", return_value=None), \
            mock.patch.object(view.mirror_list, "dot", return_value=""), \
            mock.patch.object(view.mirror_pins, "load", return_value=[]), \
            mock.patch("tower_plugins.git_changes.mirror_ui_git.badge", return_value=""), \
            mock.patch.object(view.mirror_ui_background, "render", return_value=""), \
            mock.patch.object(view.mirror_subagents, "block", return_value=""):
        return view.render(pane, tok, DATA)


class MenuItemTest(unittest.TestCase):
    def test_menu_item_carries_pane_only(self):
        html = cl.menu_item(PANE["id"])
        self.assertIn(f'data-close-more="{PANE["id"]}"', html)
        self.assertIn("关闭会话", html)
        self.assertIn('class="mi clmenu"', html)
        # 身份在点击时 GET 取，不写进 DOM（切会话后旧条目不会带着旧身份）
        for key in ("sid", "task_id", "created", "kind"):
            self.assertNotIn(f'data-{key}', html)

    def test_empty_pane_renders_nothing(self):
        self.assertEqual(cl.menu_item(""), "")

    def test_dialog_skeleton(self):
        html = cl.dialog()
        self.assertIn('id="cl-confirm"', html)
        self.assertIn(" hidden", html)  # 默认看不见
        self.assertIn("data-cl-error", html)
        self.assertIn('class="cl-cancel"', html)
        self.assertIn('class="cl-ok" disabled', html)  # 没取到身份前不能点

    def test_entry_never_hidden_by_narrow_rules(self):
        self.assertNotIn(".clmenu{display:none", cl.CSS)
        self.assertNotIn("@media", cl.CSS)  # 自身不带任何窄屏隐藏规则
        # 窄屏只藏次要原按钮，不藏菜单本身；弹层只限高滚动
        narrow = mb.CSS.split("@media (max-width:600px)")[1]
        self.assertNotIn("details.menu", narrow)
        self.assertNotIn(".pop{display:none", narrow)
        self.assertNotIn(".clmenu{display:none", narrow)


class ScriptTest(unittest.TestCase):
    def test_delegated_and_rebuild_safe(self):
        self.assertIn('document.addEventListener("click"', cl.JS)
        self.assertIn('closest("[data-close-more]")', cl.JS)
        # 不许在渲染时绑定节点：那样切会话换掉 .main 之后就失效
        self.assertNotIn("querySelector(\"[data-close-more]\").addEventListener", cl.JS)
        self.assertIn("window.__tnClose", cl.JS.replace("g.__tnClose", "window.__tnClose"))

    def test_generation_and_current_pane_guard(self):
        self.assertIn("function clAlive(", cl.JS)
        self.assertIn('document.getElementById("main")', cl.JS)
        self.assertIn("dataset.pid", cl.JS)
        # 关确认框/换会话都推进代次，旧回包不许更新新窗
        self.assertGreaterEqual(len(re.findall(r"gen\+\+", cl.JS)), 2)
        self.assertGreaterEqual(cl.JS.count("clAlive("), 4)

    def test_ordinary_success_returns_to_session_list(self):
        self.assertIn('location.href="/s"', cl.JS)
        self.assertNotIn('location.href="/"', cl.JS)

    def test_task_button_says_request(self):
        self.assertIn('"发起收尾"', cl.JS)

    def test_no_auto_retry(self):
        self.assertNotIn("setInterval", cl.JS)
        self.assertNotIn("retry", cl.JS.lower())


class PageTest(unittest.TestCase):
    def test_normal_session_has_entry_and_dialog(self):
        html = page()
        self.assertIn('data-close-more="w1:p1"', html)
        self.assertIn('id="cl-confirm"', html)
        # 放在「···」菜单里，不是顶栏独立图标
        menu = re.search(r'<details class="menu">.*?</details>', html, re.S)[0]
        self.assertIn("关闭会话", menu)

    def test_readonly_and_pending_have_no_entry(self):
        self.assertNotIn("data-close-more", page(tok=""))
        readonly = dict(PANE, readonly=True)
        self.assertNotIn("data-close-more", page(pane=readonly))
        pending = dict(PANE, sid="")
        self.assertNotIn("data-close-more", page(pane=pending))

    def test_packed_into_session_ui(self):
        self.assertIn(cl.CSS, ui.CSS)
        self.assertIn(cl.JS, ui.JS)


if __name__ == "__main__":
    unittest.main()


class RenderedPageScriptTest(unittest.TestCase):
    """真实最终页面：把每段内联 <script> 拆出来逐段 node --check。

    CLOSE_JS 是插进会话页已有那段脚本中间的（__EXT__），一旦自带 <script>/</script> 就会把整页脚本
    拆成半截，浏览器里表现为整页交互全挂——只看字符串拼接的测试看不出来，必须真的让 node 解析。
    """

    def page(self):
        import html as h
        import json as j
        import tower_app.features.web.chat.mirror_sessions as sess

        groups = [("s", [dict(id=PANE["id"], name="#1 测试", status="空闲", line="idle", line_label="空闲",
                              sid=PANE["sid"])])]
        with mock.patch.object(sess, "sessions", return_value=groups), \
                mock.patch.object(sess, "_enrich"), mock.patch.object(sess.mc, "warm"), \
                mock.patch.object(sess, "_chat", return_value=""), \
                mock.patch.object(sess.mirror_pins, "load", return_value=[]), \
                mock.patch.object(sess.mirror_settings, "inject", side_effect=lambda x: x):
            return sess.page(PANE["id"], "tok")

    @staticmethod
    def scripts(html):
        """只要真正的 JS 段：type="speculationrules" 之类是 JSON，node --check 不适用。"""
        return [src for attrs, src in re.findall(r"<script([^>]*)>(.*?)</script>", html, re.S)
                if "json" not in attrs and "speculationrules" not in attrs and "template" not in attrs]

    def test_close_code_sits_inside_one_script(self):
        html = self.page()
        segs = self.scripts(html)
        self.assertTrue(any("__tnClose" in s for s in segs))
        # 自带标签会在页面上留下空的 <script></script>，说明拼接被拆断
        self.assertNotIn("<script></script>", html)
        self.assertEqual(html.count("<script"), html.count("</script>"))

    def test_every_inline_script_parses(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("需要 node")
        segs = self.scripts(self.page())
        self.assertGreater(len(segs), 2)
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for i, src in enumerate(segs):
            if not src.strip():
                continue
            p = tmp / f"seg{i}.js"
            p.write_text(src, encoding="utf-8")
            got = subprocess.run([node, "--check", str(p)], capture_output=True, text=True)
            self.assertEqual(got.returncode, 0, f"第 {i} 段脚本语法错：{got.stderr[:400]}")


HARNESS = (Path(__file__).parent / "fixtures/close_harness.js").read_text(encoding="utf-8")
DETAIL = {"ok": True, "pane": "w1:p1", "kind": "ordinary", "sid": "01a23795-8699-7082-b9b2-752f6b8373b0",
          "task_id": "", "created": "", "title": "#1 测试", "tool": "Claude Code", "note": "结束这个会话"}


class ScriptRuntimeTest(unittest.TestCase):
    """用 node 真跑一遍 CLOSE_JS：确认前必须比对当前会话，两种结果的动作各归各位。"""

    def run_js(self, expr):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("需要 node")
        script = (HARNESS + f"\nconst DETAIL = {json.dumps(DETAIL)};\n" + cl.JS
                  + f"\n(async()=>{{const R=await (async()=>{{{expr}}})();console.log(JSON.stringify(R))}})();")
        p = Path(self.enterContext(tempfile.TemporaryDirectory())) / "run.js"
        p.write_text(script, encoding="utf-8")
        got = subprocess.run([node, str(p)], capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stderr[-1200:])
        return json.loads(got.stdout.strip().splitlines()[-1])

    def test_open_then_confirm_posts_the_loaded_identity(self):
        out = self.run_js("""
clH.main.dataset.pid = "w1:p1";
clH.clickCloseMore("w1:p1");
await clH.reply(200, Object.assign({}, DETAIL));
const loaded = {label: clH.parts[".cl-ok"].textContent, disabled: clH.parts[".cl-ok"].disabled,
                what: clH.parts[".cl-what"].textContent, hidden: clH.box.hidden};
clH.clickConfirm();
await clH.reply(200, {ok: true, kind: "ordinary", closed: true, note: "已关闭"});
return {loaded, post: clH.calls[1] && {url: clH.calls[1].url, method: clH.calls[1].method,
        body: JSON.parse(clH.calls[1].body)}, err: clH.parts["[data-cl-error]"].textContent};
""")
        self.assertFalse(out["loaded"]["hidden"])
        self.assertEqual(out["loaded"]["label"], "确认关闭")
        self.assertEqual(out["loaded"]["what"], "#1 测试 · Claude Code")
        # pane 里的冒号按停放/接管的既有写法 encode，路由的 URL_RE 认 %3A
        self.assertEqual(out["post"]["url"], "/s/w1%3Ap1/close")
        self.assertEqual(out["post"]["method"], "POST")
        self.assertEqual(out["post"]["body"], {"kind": "ordinary", "pane": "w1:p1", "sid": DETAIL["sid"],
                                               "task_id": "", "created": ""})
        self.assertIn("已关闭", out["err"])

    def test_switched_session_sends_nothing(self):
        """SPA 切到别的会话后点确认：一个请求都不发，确认框自己关掉。"""
        out = self.run_js("""
clH.main.dataset.pid = "w1:p1";
clH.clickCloseMore("w1:p1");
await clH.reply(200, Object.assign({}, DETAIL));
clH.main.dataset.pid = "w1:p2";  // 切走了
clH.clickConfirm();
return {n: clH.calls.length, hidden: clH.box.hidden};
""")
        self.assertEqual(out["n"], 1)  # 只有那次 GET
        self.assertTrue(out["hidden"])

    def test_stale_get_reply_ignored(self):
        out = self.run_js("""
clH.main.dataset.pid = "w1:p1";
clH.clickCloseMore("w1:p1");
clH.clickCancel();                 // 关掉确认框（代次 +1）
clH.main.dataset.pid = "w1:p2";
await clH.reply(200, Object.assign({}, DETAIL, {pane: "w1:p1"}));  // 旧回包晚到
return {disabled: clH.parts[".cl-ok"].disabled, what: clH.parts[".cl-what"].textContent};
""")
        self.assertTrue(out["disabled"])  # 没有被旧回包解禁
        self.assertNotIn("测试", out["what"])

    def test_ordinary_success_keeps_cancel_clickable_and_goes_to_list(self):
        out = self.run_js("""
clH.main.dataset.pid = "w1:p1";
clH.clickCloseMore("w1:p1");
await clH.reply(200, Object.assign({}, DETAIL));
clH.clickConfirm();
await clH.reply(200, {ok: true, kind: "ordinary", closed: true, note: "已关闭"});
const mid = {ok: clH.parts[".cl-ok"].disabled, cancel: clH.parts[".cl-cancel"].disabled, err: clH.parts["[data-cl-error]"].textContent};
clH.flushTimers();
return {mid, nav: clH.nav()};
""")
        self.assertTrue(out["mid"]["ok"])
        self.assertFalse(out["mid"]["cancel"])  # 手机上没有别的退路，取消/返回必须还能点
        self.assertIn("已关闭", out["mid"]["err"])
        self.assertEqual(out["nav"], "/s")  # 回会话列表，不是首页

    def test_task_result_locks_only_confirm(self):
        out = self.run_js("""
clH.main.dataset.pid = "w1:p1";
clH.clickCloseMore("w1:p1");
await clH.reply(200, Object.assign({}, DETAIL, {kind: "task", task_id: "41", created: "2026-09-07T19:15",
                                                note: "任务线：会发起收尾，由上级复核后关线"}));
const loaded = {label: clH.parts[".cl-ok"].textContent, note: clH.parts[".cl-note"].textContent};
clH.clickConfirm();
await clH.reply(202, {ok: true, kind: "task", sent: true, note: "已发起收尾，等上级复核后关线"});
clH.flushTimers();
return {loaded, ok: clH.parts[".cl-ok"].disabled, cancel: clH.parts[".cl-cancel"].disabled,
        err: clH.parts["[data-cl-error]"].textContent, nav: clH.nav()};
""")
        self.assertEqual(out["loaded"]["label"], "发起收尾")
        self.assertIn("上级复核", out["loaded"]["note"])
        self.assertTrue(out["ok"])
        self.assertFalse(out["cancel"])
        self.assertIn("已发起收尾", out["err"])
        self.assertEqual(out["nav"], "")  # 任务线不跳走

    def test_conflict_and_network_error_keep_cancel(self):
        out = self.run_js("""
clH.main.dataset.pid = "w1:p1";
clH.clickCloseMore("w1:p1");
await clH.reply(200, Object.assign({}, DETAIL));
clH.clickConfirm();
await clH.reply(409, {ok: false, reason: "会话或台账身份已变化，请重新点一次入口"});
const a = {ok: clH.parts[".cl-ok"].disabled, cancel: clH.parts[".cl-cancel"].disabled};
return {a, err: clH.parts["[data-cl-error]"].textContent};
""")
        self.assertTrue(out["a"]["ok"])
        self.assertFalse(out["a"]["cancel"])
        self.assertIn("重新点一次", out["err"])


class NarrowTouchTest(unittest.TestCase):
    """手机窄屏（≤820px 竖屏）：.head 自己 pointer-events:none，确认层是它的子节点，必须显式收回点击。"""

    def test_confirm_layer_takes_pointer_events_back(self):
        box = re.search(r"\.cl-cfm\{([^}]*)\}", cl.CSS)[1]
        self.assertIn("pointer-events:auto", box)
        self.assertIn("position:fixed", box)
        self.assertIn("inset:0", box)

    def test_confirms_above_park_layer(self):
        z = int(re.search(r"\.cl-cfm\{[^}]*z-index:(\d+)", cl.CSS)[1])
        self.assertGreater(z, 60)  # 停放/接管确认层是 60，关闭层要压在它上面

    def test_dialog_lives_under_head_which_is_click_through_when_narrow(self):
        """回归前提：窄屏 .head 设为 pointer-events:none（mirror_ui_ctl），所以这层必须自己收回点击。"""
        import tower_app.features.web.chat.mirror_ui_ctl as ctl
        narrow = ctl.CTL_CSS.split("@media (orientation:portrait),(max-width:820px)")[1]
        self.assertIn("pointer-events:none", narrow.split(".head{")[1].split("}")[0])
        html = page()
        head = html.split('<div class="head', 1)[1].split('<div class="cw">', 1)[0]
        self.assertIn('id="cl-confirm"', head)  # 确实挂在 .head 里，不是 body 直属

    def test_buttons_stay_tappable_sized(self):
        self.assertIn("min-height:36px", cl.CSS)  # 拇指点得到的确认/取消高度
        self.assertIn("max-height:calc(100dvh - 48px)", cl.CSS)  # 小屏竖屏不越界
