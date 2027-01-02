"""会话页 A 风格渲染：Telegram 消息、选择题回答、轮末用时、后台命令通知、工具摘要、来信跳转、上传不限大小。"""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.chat.mirror_sessions as ms  # noqa: E402
import tower_app.features.web.chat.mirror_tools_html as th  # noqa: E402
import tower_app.features.web.chat.mirror_ui_attach as mirror_ui_attach  # noqa: E402
import tower_app.features.web.chat.mirror_upload as mirror_upload  # noqa: E402
from tower_app.features.web.chat.mirror_transcript_parse import _parse  # noqa: E402


def line(**o):
    return json.dumps(o, ensure_ascii=False).encode()


def parse(*lines):
    return list(_parse(list(lines), tools=False))


def user(c, ts="2026-10-22T06:00:00.000Z", **kw):
    return line(type="user", message={"role": "user", "content": c}, timestamp=ts, **kw)


class TestNewEntries(unittest.TestCase):
    def test_telegram_channel_message_is_me(self):
        c = '<channel source="plugin:telegram:telegram" chat_id="1" message_id="2" user="u" ts="x">你好 TG</channel>'
        got = parse(user(c, isMeta=True))
        self.assertEqual([(r, w, t) for r, w, t, *_ in got], [("me", "Telegram", "你好 TG")])

    def test_choice_answer(self):
        c = [{"type": "tool_result", "tool_use_id": "t1",
              "content": 'Your questions have been answered: "发什么？"="做/不做". You can now continue with these answers in mind.'}]
        got = parse(user(c))
        self.assertEqual([(r, t) for r, _, t, *_ in got], [("ans", "发什么？ → 做/不做")])

    def test_turn_duration(self):
        got = parse(line(type="system", subtype="turn_duration", durationMs=74000, timestamp="2026-10-22T06:14:42.783Z"))
        self.assertEqual([(r, t) for r, _, t, *_ in got], [("done", "74")])

    def test_background_notification_both_shapes(self):
        start = line(type="assistant", timestamp="2026-10-22T06:00:00.000Z",
                     message={"role": "assistant", "content": [{"type": "tool_use", "id": "T1", "name": "Bash", "input": {"command": "pytest"}}]})
        n = ('<task-notification>\n<task-id>b1</task-id>\n<tool-use-id>T1</tool-use-id>\n<status>completed</status>\n'
             '<summary>Background command "跑测试" completed (exit code 0)</summary>\n</task-notification>')
        bad = n.replace("completed (exit code 0)", "failed with exit code 2").replace("<status>completed", "<status>failed")
        got = parse(start, user(n, ts="2026-10-22T06:02:03.000Z"),
                    line(type="attachment", attachment={"type": "queued_command", "prompt": bad}, timestamp="2026-10-22T06:03:00.000Z"))
        bg = [(r, w, t) for r, w, t, *_ in got if r == "bg"]
        self.assertEqual(bg, [("bg", "completed", "跑测试 · 退出码 0 · 用时 2 分 3 秒"), ("bg", "failed", "跑测试 · 退出码 2 · 用时 3 分 0 秒")])

    def test_agent_notification_still_dropped(self):
        n = '<task-notification><status>completed</status><summary>Agent "x" finished</summary></task-notification>'
        self.assertEqual(parse(user(n)), [])


class TestBubbles(unittest.TestCase):
    def test_done_row(self):
        _, h = ms._bubble("done", "", "74", "2026-10-22T06:14:42.783Z")
        self.assertIn('class="b done"', h)
        self.assertIn("用时 1 分 14 秒", h)
        self.assertIn("完成", h)

    def test_ans_and_bg_rows(self):
        self.assertIn('class="b ans"', ms._bubble("ans", "", "问 → 答", "t")[1])
        h = ms._bubble("bg", "failed", "跑测试 · 退出码 2", "t")[1]
        self.assertIn('class="b bg err"', h)
        self.assertIn("跑测试", h)

    def test_peer_has_jump_target(self):
        h = ms._bubble("peer", "#11 统计页", "x", "t")[1]
        self.assertIn('data-from="#11 统计页"', h)

    def test_telegram_label(self):
        self.assertIn("Telegram", ms._bubble("me", "Telegram", "hi", "2026-10-22T06:00:00.000Z")[1])

    def test_new_roles_do_not_leak_into_summaries(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        f = Path(d.name) / "a.jsonl"
        f.write_bytes(user("问") + b"\n" + line(type="system", subtype="turn_duration", durationMs=1000, timestamp="2026-10-22T06:14:42.783Z") + b"\n")
        self.assertEqual([m[0] for m in ms.messages(str(f))], ["me"])
        self.assertEqual(ms._last(str(f)), "问")


class TestToolSummary(unittest.TestCase):
    def t(self, kind, arg="x", **kw):
        return {"id": kind + arg, "kind": kind, "arg": arg, "status": "ok", **kw}

    def test_phrases(self):
        h = th.group([self.t("bash", str(i)) for i in range(6)] + [self.t("read", "/a/b.py")], "k", False, False)
        self.assertIn("跑了 6 条命令", h)
        self.assertIn("读了 1 个文件", h)

    def test_edit_shows_file_and_numbers(self):
        d = {"add": 12, "del": 3, "file": "/x/pins.py", "isNew": False, "hunks": []}
        h = th.group([self.t("edit", "/x/pins.py", diff=d)], "k", False, False)
        self.assertIn("改了 pins.py", h)
        self.assertIn("+12", h)

    def test_failure_counted(self):
        bad = {**self.t("bash", "y"), "status": "err"}
        h = th.group([self.t("bash", "x"), bad], "k", False, False)
        self.assertIn("1 条失败", h)


class TestUploadNoLimit(unittest.TestCase):
    def test_big_upload_accepted(self):
        n = 26 * 1024 * 1024
        code, body = mirror_upload.handle({"Content-Length": str(n), "X-Filename": "big.bin"}, io.BytesIO(b"x" * n), True)
        self.assertEqual(code, 200)
        self.assertEqual(Path(json.loads(body)["path"]).stat().st_size, n)

    def setUp(self):
        import os
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        os.environ["TOWER_UPLOAD_DIR"] = self.d.name
        self.addCleanup(os.environ.pop, "TOWER_UPLOAD_DIR")

    def files(self):
        return [p for p in Path(self.d.name).rglob("*") if p.is_file()]

    def test_read_error_midway_removes_partial_file(self):
        class Dying:
            def __init__(self):
                self.k = 0

            def read(self, n):
                self.k += 1
                if self.k > 1:
                    raise ConnectionResetError("连接断开")
                return b"x" * 4
        code, _ = mirror_upload.handle({"Content-Length": "10", "X-Filename": "a.bin"}, Dying(), True)
        self.assertEqual(code, 400)
        self.assertEqual(self.files(), [])

    def test_write_error_midway_removes_partial_file(self):
        import errno
        from unittest import mock
        real_open = open

        class Flaky:
            def __init__(self, f):
                self.f, self.k = f, 0

            def write(self, b):
                self.k += 1
                if self.k > 1:
                    raise OSError(errno.ENOSPC, "No space left on device")
                return self.f.write(b)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.f.close()
        with mock.patch.object(mirror_upload, "open", lambda p, m: Flaky(real_open(p, m)), create=True), mock.patch.object(mirror_upload, "CHUNK", 4):
            code, body = mirror_upload.handle({"Content-Length": "10", "X-Filename": "a.bin"}, io.BytesIO(b"x" * 10), True)
        self.assertEqual(code, 507)
        self.assertIn("磁盘空间不够", body)
        self.assertEqual(self.files(), [])

    def test_disk_nearly_full_rejected_without_reading(self):
        from collections import namedtuple
        from unittest import mock
        du = namedtuple("du", "total used free")

        class NoRead:
            def read(self, n):
                raise AssertionError("磁盘不够时不该读 body")
        with mock.patch.object(mirror_upload.shutil, "disk_usage", return_value=du(10 ** 12, 10 ** 12 - 3 * 2 ** 30, 3 * 2 ** 30)):
            code, body = mirror_upload.handle({"Content-Length": str(2 ** 30 + 1), "X-Filename": "big.bin"}, NoRead(), True)
        self.assertEqual((code, "磁盘空间不够" in body), (507, True))
        self.assertEqual(self.files(), [])

    def test_frontend_has_no_size_cap(self):
        self.assertNotIn("MAXB", mirror_ui_attach.ATT_JS)
        self.assertNotIn("25MB", mirror_ui_attach.ATT_JS)


class TestStyleModule(unittest.TestCase):
    def test_wired_in(self):
        self.assertIn("/*A*/", ms.CSS)
        self.assertIn("function turns()", ms.JS)
        self.assertIn("dz", ms.JS)

    def test_terminal_input_applies_on_phone_too(self):
        """终端式输入框（❯ + 分隔线 + 一行状态栏）不再只限桌面：规则在桌面媒体查询之外，药丸栏全端隐藏。"""
        import tower_app.features.web.chat.mirror_ui_a as mirror_ui_a
        base = mirror_ui_a.CSS.split("@media (min-width:900px)")[0]
        self.assertIn('.say::before{content:"❯"', base)
        self.assertIn(".gitbar,#chg{display:none!important}", base)
        self.assertIn(".stbar{display:block", base)
        self.assertIn("font:16px", base)  # 手机输入框字号不低于 16px，免得 iOS 聚焦时页面被放大

    def test_desktop_palette_overlay(self):
        """Claude 桌面端配色覆盖层：浅底 #faf9f5、深底 #262624、橙 #d97757，接在 A 样式之后。"""
        import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
        css = mirror_ui_cc.CSS
        for v in ("#faf9f5", "#262624", "#d97757", "#c6613f"):
            self.assertIn(v, css)
        self.assertIn("prefers-color-scheme:dark", css)
        self.assertGreater(ms.CSS.rindex(css[:40]), ms.CSS.index("/*A*/"))

    def test_running_line_and_light_rail(self):
        """运行中那行改成橙色 ✻ + 已跑几分钟；左栏当前项不再是黑块（深色是白块），改成卡片底 + 橙字。"""
        import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
        css = mirror_ui_cc.CSS
        self.assertIn('.act .spin::before{content:"✻"', css)
        self.assertIn(".tn a[aria-current]{background:var(--card)", css)
        self.assertIn(".eb .md{display:block", css)  # 改文件的小 diff 默认露出
        self.assertIn('.chat .b.me::before{content:"❯"', css)
        self.assertIn('e.className="at"', mirror_ui_cc.JS)
        self.assertIn("已 ", mirror_ui_cc.JS)
        self.assertIn(mirror_ui_cc.JS.strip()[:30], ms.JS)

    def test_input_size_follows_page_scale_on_desktop(self):
        """桌面输入框字号跟正文一起走（--fz），不再单独缩到 14px；状态栏也跟比例走。"""
        import tower_app.features.web.chat.mirror_ui_a as mirror_ui_a
        desk = mirror_ui_a.CSS.split("@media (min-width:900px)")[1]
        self.assertNotIn("14px", desk)
        self.assertIn("calc(var(--fz)", desk)
        self.assertIn(".stbar{display:block;margin:0 __COL__ calc(8px + env(safe-area-inset-bottom));font:calc(var(--fz)*.85)", mirror_ui_a.CSS)

    def test_inline_todo_list_styles(self):
        import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
        for want in (".td.completed{", ".td.in_progress{", ".tdl{"):
            self.assertIn(want, mirror_ui_cc.CSS)

    def test_phone_perf_dot_sits_in_status_row_not_blank_gap(self):
        """手机上不再单独摆性能圆点：状态行贴输入区、无状态行时输入框底留 8px 安全区，Git 行单行省略。"""
        import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
        css = mirror_ui_cc.CSS
        self.assertIn("@media(max-width:899px){html[data-tabs] body .say{margin-bottom:2px}", css)
        self.assertIn("html[data-tabs] body .say:not(:has(~:is(.stbar,.bgf,.sublist):not([hidden]))){margin-bottom:calc(8px + env(safe-area-inset-bottom))}", css)
        self.assertIn("html[data-tabs] body .stbar{display:flex;white-space:nowrap;overflow:hidden}", css)
        self.assertNotIn("padding-right:40px", css)
        self.assertNotIn("tn-perf-below", css)

    def test_safe_area_gap_only_under_last_status_row(self):
        """iPhone 底部安全区（约 34px）的空白只留在最后一个可见状态行下面，git 行和后台命令行之间不再夹一大块空白。"""
        import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
        css = mirror_ui_cc.CSS
        self.assertIn(".stbar,.bgf,.sublist{margin-bottom:2px}", css)
        for last in (".stbar:last-child", ".stbar:has(+ .bgf[hidden] + .sublist[hidden])", ".bgf:has(+ .sublist[hidden])", ".sublist:not([hidden])"):
            self.assertIn(last, css.split(".stbar,.bgf,.sublist{margin-bottom:2px}")[1].split("}")[0])
        self.assertIn("margin-bottom:calc(8px + env(safe-area-inset-bottom))", css.split(".stbar,.bgf,.sublist{margin-bottom:2px}")[1])

    def test_footer_counts_and_inline_subagent_list(self):
        """终端底部「N 个后台命令 · N 个子任务」+ 在跑子任务列表直接放在输入框下面，不再只有胶囊。"""
        import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
        self.assertIn("d.bgfoot", mirror_ui_cc.JS)
        self.assertNotIn("b.agents", mirror_ui_cc.JS)  # 终端的「← N agents」每个会话都一样，不是本会话的子任务数
        self.assertIn("d.subs.list", mirror_ui_cc.JS)
        self.assertIn(".sublist .dot::before{content:\"○\"}", mirror_ui_cc.CSS)
        self.assertIn(".sublist .dot.run::before{content:\"●\"}", mirror_ui_cc.CSS)  # 在跑实心、空闲空心

    def test_sublist_runtime_icon_not_blank(self):
        """子任务行有 runtime 时显示真图标（灰色），不再是空心的 ○。"""
        import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
        css = mirror_ui_cc.CSS
        self.assertIn(".sublist .dot[data-k]{width:16px;height:16px", css)
        self.assertIn(".sublist .dot[data-k]::before{content:none}", css)
        self.assertIn(".sublist .dot[data-k].run{color:var(--run)}", css)  # 在跑的真图标是绿的，不是灰的
        self.assertIn("mask-size:contain", css.split(".sublist .dot[data-k]{")[1].split("}")[0])
        self.assertIn("color:var(--faint)", css.split(".sublist .dot[data-k]")[1].split("}")[0])
        self.assertNotIn("__COL__", ms.CSS)

    def test_syntax_colors_and_tool_line_size(self):
        """diff 代码按语法着色（深浅两套）；工具行、改动块字号贴近正文。"""
        import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
        css = mirror_ui_cc.CSS
        self.assertEqual(css.count("--hk:"), 2)
        self.assertIn(".md .r b.hl-k{color:var(--hk)}", css)
        self.assertIn(".tsum{font-size:calc(var(--fz)*.93)}", css)
        self.assertIn(".md .r.p span,.md .r.m span{color:var(--fg)}", css)

    def test_background_note_has_no_emoji_gear(self):
        """后台命令完成那行不用 ⚙（手机上会画成彩色表情），改成终端的 ⎿。"""
        import tower_app.features.web.chat.mirror_ui_a as mirror_ui_a
        self.assertNotIn("⚙", mirror_ui_a.CSS)
        self.assertIn('.chat .b.bg::before{content:"⎿"', mirror_ui_a.CSS)

    def test_no_file_count_limit(self):
        """附件个数不设上限（大小上限早已去掉）。"""
        import tower_app.features.web.chat.mirror_ui_attach as mirror_ui_attach
        js = mirror_ui_attach.ATT_JS
        self.assertNotIn("MAXF", js)
        self.assertNotIn("超过", js)

    def test_changes_pill_hidden(self):
        """输入框上方的「改动 N 个文件 +A −D」药丸全端去掉；入口留给底下状态栏的 +N −M。"""
        import tower_app.features.web.chat.mirror_ui_a as mirror_ui_a
        self.assertIn("#chg{display:none!important}", mirror_ui_a.CSS)


if __name__ == "__main__":
    unittest.main()
