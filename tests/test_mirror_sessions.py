"""mirror_sessions 单测：herdr 与会话记录全 mock，不碰真 herdr。"""
import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.chat.mirror_msgcache as mc  # noqa: E402
import tower_app.features.web.chat.mirror_sessions as ms  # noqa: E402

PANES = {"result": {"panes": [
    {"pane_id": "w2:p1", "workspace_id": "w2", "label": "乙", "agent_status": "done", "agent_session": {"value": "s2"}, "agent": "claude"},
    {"pane_id": "w1:p1", "workspace_id": "w1", "label": "甲", "agent_status": "working", "agent_session": {"value": "s1"}, "agent": "claude"},
    {"pane_id": "w1:p2", "workspace_id": "w1", "terminal_title_stripped": "标题", "agent_status": "idle", "agent_session": {"value": "s3"}},
    {"pane_id": "w1:p3", "workspace_id": "w1", "agent_status": "unknown", "agent_session": {"value": "s4"}},
    {"pane_id": "w1:p4", "workspace_id": "w1", "label": "无会话", "agent_status": "idle"},
    {"pane_id": "w1:p5", "workspace_id": "w1", "label": "codex 执行", "agent_status": "idle", "agent_session": {"value": "s5"}, "agent": "codex"}]}}
SPACES = {"result": {"workspaces": [{"workspace_id": "w1", "label": "一号", "number": 1}, {"workspace_id": "w2", "label": "二号", "number": 2}]}}


def fake_herdr(*a):
    return json.dumps(PANES if a[0] == "pane" else SPACES)


def line(**o):
    return json.dumps(o, ensure_ascii=False) + "\n"


def user(c, **kw):
    return line(type="user", message={"role": "user", "content": c}, timestamp="t", **kw)


def ai(blocks):
    return line(type="assistant", message={"role": "assistant", "content": blocks}, timestamp="t")


class TestMessages(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f = Path(t.name) / "a.jsonl"

    def test_filter(self):
        self.f.write_text("".join([
            user("你好"),
            user([{"type": "text", "text": "块文字"}]),
            user([{"type": "tool_result", "content": "输出"}]),
            ai([{"type": "thinking", "thinking": "想"}, {"type": "text", "text": "回答"}, {"type": "tool_use", "name": "Bash"}]),
            user("<system-reminder>x</system-reminder>真问题"),
            user("<system-reminder>只有提醒</system-reminder>"),
            user("<task-notification>n</task-notification>"),
            user('<cross-session-message from-name="总管" x="1">干活</cross-session-message>'),
            "{坏行\n",
            user("元", isMeta=True),
            user("旁支", isSidechain=True),
        ]))
        got = ms.messages(str(self.f))
        self.assertEqual([(r, n, t) for r, n, t, _ in got],
                         [("me", "", "你好"), ("me", "", "块文字"), ("ai", "", "回答"), ("me", "", "真问题"), ("peer", "总管", "干活")])
        self.assertEqual(len(ms.messages(str(self.f), limit=2)), 2)
        self.assertEqual(ms.messages(str(self.f), limit=2)[-1][2], "干活")

    def test_parse_cache_hits_and_invalidates(self):
        self.f.write_text(user("一"))
        with mock.patch.object(ms, "_messages_raw", wraps=ms._messages_raw) as raw:
            a = ms._messages(str(self.f))
            self.assertIs(ms._messages(str(self.f)), a)  # 文件没变：命中缓存，不重新解析
            self.assertEqual(raw.call_count, 1)
            ms._messages(str(self.f), limit=5)  # limit 不同是另一份缓存
            self.assertEqual(raw.call_count, 2)
            self.f.write_text(user("一") + user("二"))  # 大小变了：失效
            self.assertEqual([m[2] for m in ms._messages(str(self.f))], ["一", "二"])
            self.assertEqual(raw.call_count, 3)
            self.f.write_text(user("一") + user("三"))  # 大小相同、mtime 变：也失效
            os.utime(self.f, ns=(1, self.f.stat().st_mtime_ns + 5_000_000))
            self.assertEqual([m[2] for m in ms._messages(str(self.f))], ["一", "三"])
        self.assertIsNone(ms._messages(str(self.f) + ".nope"))

    def test_public_narration_uses_signature_kind_not_display_mode(self):
        # Claude 2.1.310 的签名 envelope：protobuf field 2 -> 1 -> 8。
        def signature(kind):
            inner = b"\x42" + bytes([len(kind)]) + kind
            return base64.b64encode(b"\x12" + bytes([len(inner) + 2])
                                    + b"\x0a" + bytes([len(inner)]) + inner).decode()

        def block(kind, text="公开进度"):
            return {"type": "thinking", "thinking": text, "signature": signature(kind)}

        self.f.write_text(line(type="assistant", thinkingDisplay="updates", message={
            "role": "assistant", "content": [block(b"narration"), block(b"thinking", "内部"),
                {"type": "text", "text": "完成"}, block(b"summary", "摘要"), block(b"narration", " ")]}))
        self.assertEqual([(m[0], m[2]) for m in ms.messages(str(self.f))],
                         [("ai", "公开进度"), ("ai", "完成")])

    def test_narration_rejects_missing_malformed_and_oversized_signatures(self):
        from tower_app.features.web.core.mirror_transcript import _texts
        signatures = [None, {}, "!bad", "A" * 20000]
        # 不能靠 narration 子串；非法 wire、截断长度、超长 varint 均不展示。
        raw = [b"narration", b"\x12\x0d\x0a\x0b\x42\x09narration\x0f",
               b"\x12\xff\xff", b"\x80" * 11, b"\x00", b"\x0f"]
        signatures += [base64.b64encode(x).decode() for x in raw]
        for sig in signatures:
            with self.subTest(signature=sig if not isinstance(sig, str) or len(sig) < 100 else "oversized"):
                b = {"type": "thinking", "thinking": "内部", "signature": sig}
                self.assertEqual(_texts("assistant", [b]), [])
                self.assertEqual(_texts("user", [b]), [])

    def test_narration_envelope_validates_unknown_fields_and_duplicate_kind(self):
        from tower_app.features.web.core.mirror_transcript import _texts
        narration, ordinary = b"\x42\x09narration", b"\x42\x08thinking"
        def text_for(inner, tail=b""):
            envelope = b"\x0a" + bytes([len(inner)]) + inner
            sig = base64.b64encode(b"\x12" + bytes([len(envelope)]) + envelope + tail).decode()
            return _texts("assistant", [{"type": "thinking", "thinking": "公开进度", "signature": sig}])

        # 未知但合法的 varint/fixed64/fixed32/bytes 字段可跳过；同字段取最后值。
        unknown = b"\x08\x80\x01\x19" + b"0" * 8 + b"\x25" + b"0" * 4 + b"\x2a\x01x"
        self.assertEqual(text_for(unknown + ordinary + narration), ["公开进度"])
        self.assertEqual(text_for(narration + ordinary), [])
        for bad in (b"\x0f", b"\x0a\xff", b"\x09x", b"\x08" + b"\xff" * 10):
            with self.subTest(tail=bad):
                self.assertEqual(text_for(narration, bad), [])
                self.assertEqual(text_for(narration + bad), [])

    def test_transcript_path_cache_drops_deleted_file(self):
        from tower_app.features.web.core.mirror_transcript import transcript_path
        base = self.f.parent / "proj"
        (base / "a").mkdir(parents=True)
        (base / "b").mkdir()
        with mock.patch.dict(os.environ, {"TOWER_CLAUDE_PROJECTS": str(base)}):
            pane = {"sid": "abc", "agent": "claude"}
            self.assertIsNone(transcript_path(pane))
            (base / "a" / "abc.jsonl").write_text("x")
            self.assertEqual(transcript_path(pane), str(base / "a" / "abc.jsonl"))
            (base / "a" / "abc.jsonl").unlink()  # 记住的文件没了：重新找，不返回旧路径
            (base / "b" / "abc.jsonl").write_text("x")
            self.assertEqual(transcript_path(pane), str(base / "b" / "abc.jsonl"))

    def test_warm_loads_others_once_per_gap(self):
        fs = {}
        for n in ("a", "b", "c"):
            fs[n] = self.f.with_name(n + ".jsonl")
            fs[n].write_text(user(n))
        groups = [("g", [{"id": n} for n in fs])]
        done = []
        with mock.patch.object(mc.time, "sleep"), mock.patch.object(mc, "_WARM", [0.0]):
            import threading
            mc.warm(groups, "a", lambda p: str(fs[p["id"]]), done.append)
            for t in threading.enumerate():
                if t is not threading.current_thread() and t.daemon:
                    t.join(2)
            self.assertEqual(sorted(os.path.basename(x) for x in done), ["b.jsonl", "c.jsonl"])  # 选中的那条不预热
            mc.warm(groups, "a", lambda p: str(fs[p["id"]]), done.append)  # gap 内再调：不起新一轮
            self.assertEqual(len(done), 2)

    def test_parse_cache_bounded(self):
        with mock.patch.object(mc, "_MC_N", 2):
            fs = []
            for i in range(4):
                f = self.f.with_name(f"c{i}.jsonl")
                f.write_text(user(str(i)))
                fs.append(f)
                ms._messages(str(f))
            self.assertLessEqual(len(mc._MC), 2)

    def test_big_file_tail_only(self):
        self.f.write_text(user("开头") + "".join(user("填充" * 50) for _ in range(15000)) + user("末尾一") + user("末尾二"))
        self.assertGreater(self.f.stat().st_size, ms.TAIL)
        got = ms.messages(str(self.f), limit=3)
        self.assertEqual([m[2] for m in got][-2:], ["末尾一", "末尾二"])
        with mock.patch.object(ms, "TAIL_MAX", ms.TAIL):  # 封顶时只读尾部
            self.assertNotIn("开头", [m[2] for m in ms.messages(str(self.f), limit=100000)])
        self.assertEqual(ms.messages(str(self.f), limit=100000)[0][2], "开头")  # 不够就往前多读，直到文件头

    def test_real_claude_shapes(self):
        """真实记录里的两种形态：isMeta 包着的跨会话消息、轮中途插话的 queued_command；中断提示丢掉、连续重复只留一条。"""
        q = '<cross-session-message from="uds:x" from-name="语音前台">用户原话</cross-session-message>'
        self.f.write_text("".join([
            user("Another Claude session sent a message:\n" + q, isMeta=True),
            line(type="attachment", attachment={"type": "queued_command", "prompt": "中途插话"}, timestamp="t"),
            line(type="attachment", attachment={"type": "queued_command", "prompt": q}, timestamp="t"),
            line(type="queue-operation", operation="enqueue", content="中途插话"),
            user("[Request interrupted by user]"),
            ai([{"type": "text", "text": "好"}]), ai([{"type": "text", "text": "好"}]),
        ]))
        self.assertEqual([(r, n, t) for r, n, t, _ in ms.messages(str(self.f))],
                         [("peer", "语音前台", "用户原话"), ("me", "", "中途插话"), ("peer", "语音前台", "用户原话"), ("ai", "", "好")])

    def test_queued_command_with_image(self):
        """中途插话带图时 prompt 是块列表：文字照出，图片按普通用户消息同样算进图片数。"""
        self.f.write_text(line(type="attachment", timestamp="t", attachment={"type": "queued_command", "prompt": [
            {"type": "text", "text": "看这张"},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}]}))
        got = ms.messages(str(self.f))
        self.assertEqual([(r, t) for r, _, t, _ in got], [("me", "看这张")])
        self.assertEqual(ms._messages_raw(str(self.f))[0][4], [("image/png", "QUJD")])

    def test_missing_file(self):
        self.assertIsNone(ms.messages("/nonexistent/x.jsonl"))

    def test_codex_format(self):
        self.f.write_text(
            line(type="response_item", payload={"type": "message", "role": "user", "content": [{"type": "input_text", "text": "# AGENTS.md instructions\nx"}]})
            + line(type="response_item", payload={"type": "message", "role": "user", "content": [{"type": "input_text", "text": "问"}]})
            + line(type="response_item", payload={"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "答"}]}))
        self.assertEqual([(m[0], m[2]) for m in ms.messages(str(self.f))], [("me", "问"), ("ai", "答")])


class TestSessions(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(ms, "_SESSION_CACHE", None))

    def test_group_name_status(self):
        with mock.patch.object(ms.pb, "_herdr", fake_herdr):
            g = ms.sessions()
        self.assertEqual([s for s, _ in g], ["一号", "二号"])
        p = g[0][1]
        self.assertEqual([x["name"] for x in p], ["甲", "标题", "w1:p3", "codex 执行"])
        self.assertEqual([x["status"] for x in p], ["在跑", "空闲", "空闲", "空闲"])
        self.assertEqual(g[1][1][0]["status"], "做完")
        self.assertNotIn("w1:p4", [x["id"] for _, ps in g for x in ps])
        self.assertIn("w1:p5", [x["id"] for _, ps in g for x in ps])  # 独立 Codex 也可见

    def test_herdr_down(self):
        with mock.patch.object(ms.pb, "_herdr", lambda *a: None):
            self.assertIsNone(ms.sessions())

    def test_transcript_path(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "proj").mkdir()
            (Path(d) / "proj" / "s1.jsonl").write_text("")
            with mock.patch.dict(os.environ, {"TOWER_CLAUDE_PROJECTS": d}):
                self.assertTrue(ms.transcript_path({"sid": "s1", "agent": "claude"}).endswith("proj/s1.jsonl"))
                self.assertIsNone(ms.transcript_path({"sid": "nope", "agent": "claude"}))


if __name__ == "__main__":
    unittest.main()


class TestDocUrl(unittest.TestCase):
    def test_doc_to_chat(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        a, b = Path(t.name) / "a", Path(t.name) / "b"
        for r in (a, b):
            (r / ".local" / "handoff").mkdir(parents=True)
            (r / ".local/handoff/#5 方案.html").write_text("<title>#5 方案</title>")
        tasks = Path(t.name) / "tasks.json"
        tasks.write_text(json.dumps({"tasks": [
            {"id": 5, "pane": "w1:p5", "repo": str(a) + "/.claude/worktrees/x", "state": "open"},
            {"id": 6, "pane": "w1:p6", "repo": str(a), "state": "closed"}]}))
        with mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": str(tasks)}):
            self.assertEqual(ms.chat_url(str(a / ".local/handoff/#5 方案.html")), "/s/w1%3Ap5")  # worktree 回主仓库
            self.assertIsNone(ms.chat_url(str(b / ".local/handoff/#5 方案.html")))  # 别的仓库同号不算
            self.assertIsNone(ms.chat_url(str(a / ".local/handoff/#6 方案.html")))  # 线已关
            self.assertIsNone(ms.chat_url(str(a / ".local/handoff/#5 不存在.html")))
            self.assertIsNone(ms.chat_url(str(a / ".local/handoff/无编号.html")))

    def test_mac_open_buttons_in_menu(self):
        """菜单里原来那两项「Mac 上打开本页 / Mac 上打开会话」已被删除，只留顶栏跳到 Mac 终端的图标：
        这里保住删除后的语义，别让旧项复活。"""
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        tasks = Path(t.name) / "tasks.json"
        tasks.write_text(json.dumps({"tasks": [{"id": 3, "pane": "w1:p1", "state": "open"}]}))
        pane = {"id": "w1:p1", "name": "甲", "status": "在跑", "sid": "s1"}  # 有 sid 才出顶栏那枚 Mac 图标
        f = Path(t.name) / "a.jsonl"
        f.write_text(user("问"))
        with mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": str(tasks)}), \
                mock.patch.object(ms, "_msgs", return_value=(str(f), [("x", "<p>问</p>")], None)):
            h = ms._chat(pane, "TOK")
            self.assertIn('data-body="{&quot;pane&quot;: &quot;w1:p1&quot;}"', h)  # 顶栏「跳到 Mac 终端里的这个会话」还在
            self.assertIn("跳到 Mac 终端里的这个会话", h)
            menu = h.split('<details class="menu">')[1].split("</details>")[0]
            self.assertNotIn("Mac 上打开本页", menu)  # 用户截图点名删掉的两项
            self.assertNotIn("Mac 上打开会话", menu)
            self.assertNotIn('class="mi macbtn"', menu)  # 菜单里不再有「在 Mac 打开」按钮（代理项的终端选择器不算）
            self.assertNotIn('"web"', menu)  # 菜单里没有「本页网页版」这一项
            self.assertNotIn("&quot;web&quot;", h)  # 整页不再有 web 型 data-body
            self.assertIn('class="mi pinbtn"', menu)  # 置顶还在：删的是两项，不是把菜单清空
            self.assertNotIn("macbtn", ms._chat(pane))  # 没 token 不出遥控按钮


class MessagesNonePathTests(unittest.TestCase):
    def test_missing_transcript_path_reads_as_none_not_typeerror(self):
        """会话还没落盘 transcript（路径是 None）：按「读不到」返回 None，不抛 TypeError。"""
        for path in (None, ""):
            self.assertIsNone(ms._messages(path, 80))
            self.assertIsNone(ms.messages(path, 80))
