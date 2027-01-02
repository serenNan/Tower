"""agy 交互完善第一批（1–5）单测：
1) mirror_activity.last_step 识别 agy 运行中动作与思考态；
2) mirror_status_line.parse_agy 兼容排队消息底栏；
3) mirror_send.send 对 agy 启用输入框草稿保护与补回车确认；
4) mirror_mode / mirror_input_api / mirror_key 支持 agy 权限模式读取与 Shift+Tab 切换；
5) mirror_agy_parse.TOOLS 补齐 manage_task / send_message / manage_subagents。
herdr 全部 mock。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_activity as ac  # noqa: E402
import tower_app.features.web.chat.mirror_input_api as api  # noqa: E402
import tower_app.features.web.chat.mirror_key as mk  # noqa: E402
import tower_app.features.web.chat.mirror_mode as mm  # noqa: E402
import tower_app.features.web.chat.mirror_send as send  # noqa: E402
import tower_app.features.web.chat.mirror_status_line as sl  # noqa: E402
import tower_app.features.sessions.ai as ai  # noqa: E402
from tower_plugins.ai_agy import bar  # noqa: E402


def agy_planner(tool_calls=None, content="", step=1):
    obj = {"step_index": step, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE"}
    if content:
        obj["content"] = content
    if tool_calls is not None:
        obj["tool_calls"] = tool_calls
    return json.dumps(obj, ensure_ascii=False)


def agy_generic(content="ok", step=2):
    return json.dumps({"step_index": step, "source": "MODEL", "type": "GENERIC", "status": "DONE", "content": content})


def agy_user(text="你好", step=0):
    return json.dumps({"step_index": step, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                       "status": "DONE", "content": f"<USER_REQUEST>\n{text}\n</USER_REQUEST>"})


class TestAgyActivity(unittest.TestCase):
    def test_agy_tools_and_args(self):
        cases = (
            ("run_command", {"CommandLine": "git status"}, ("正在执行命令", "git status")),
            ("read_file", {"Path": "/tmp/a.py"}, ("正在读文件", "/tmp/a.py")),
            ("edit_file", {"Path": "/tmp/b.py"}, ("正在编辑", "/tmp/b.py")),
            ("write_file", {"Path": "/tmp/c.py"}, ("正在编辑", "/tmp/c.py")),
            ("grep_search", {"Query": "needle"}, ("正在搜索", "needle")),
            ("search_web", {"query": "python unittest"}, ("正在搜索", "python unittest")),
            ("call_mcp_tool", {"ToolName": "task_read", "ServerName": "tower-task"}, ("正在调工具", "task_read")),
            ("invoke_subagent", {"Role": "Codebase Reviewer"}, ("正在派子任务", "Codebase Reviewer")),
            ("custom_xyz", {"foo": "bar"}, ("正在调用 custom_xyz", "")),
        )
        for name, args, want in cases:
            r = ac.last_step([agy_planner([{"name": name, "args": args}])])
            self.assertEqual((r["k"], r["v"]), want, name)

    def test_agy_uses_last_tool_call_and_masks(self):
        ln = agy_planner([
            {"name": "read_file", "args": {"Path": "/a"}},
            {"name": "run_command", "args": {"CommandLine": "curl -H 'Authorization: Bearer secretvalue123456'\necho ok"}},
        ])
        r = ac.last_step([ln])
        self.assertEqual(r["k"], "正在执行命令")
        self.assertNotIn("secretvalue123456", r["v"])
        self.assertNotIn("\n", r["v"])

    def test_agy_thinking_states_and_noise_skip(self):
        self.assertEqual(ac.last_step([agy_planner(content="正在整理")])["k"], "思考中…")
        self.assertEqual(ac.last_step([agy_planner(tool_calls="bad-not-list")])["k"], "思考中…")
        self.assertEqual(ac.last_step([agy_planner([{"name": "read_file", "args": {"Path": "a"}}]), agy_generic()])["k"], "思考中…")
        self.assertEqual(ac.last_step([agy_user("查一下")])["k"], "思考中…")
        sys_msg = json.dumps({"step_index": 3, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "content": "remind"})
        chk = json.dumps({"step_index": 4, "source": "MODEL", "type": "CHECKPOINT"})
        r = ac.last_step([agy_planner([{"name": "read_file", "args": {"Path": "a.py"}}]), sys_msg, chk, "坏行"])
        self.assertEqual((r["k"], r["v"]), ("正在读文件", "a.py"))


class TestAgyQueuedFooter(unittest.TestCase):
    def test_queued_footer_parsed(self):
        line = "  Press up to edit queued messages                                        auto · Gemini 4 Neon · medium"
        st = bar.status([line])
        self.assertEqual((st["model"], st["effort"], st["source"]), ("Gemini 4 Neon", "medium", "terminal"))

    def test_queued_footer_with_trailing_segment(self):
        line = "Press up to edit queued messages      plan · Claude Opus 5.5 · high · 1 background task"
        st = bar.status([line])
        self.assertEqual((st["model"], st["effort"]), ("Claude Opus 5.5", "high"))

    def test_still_rejects_non_footer(self):
        self.assertIsNone(bar.status(["● 正文提到 Press up to edit queued messages auto · Gemini 4 Neon · medium"]))
        self.assertIsNone(bar.status(["auto · Gemini 4 Neon · medium"]))


class TestAgySend(unittest.TestCase):
    RULE = "─" * 64
    EMPTY = f"{RULE}\n\x1b[2m>\x1b[0m \x1b[2mAuto mode: edits & safe commands auto-approved\x1b[0m\n{RULE}\n"
    TEXT = "帮我看下这条"
    DRAFT = f"{RULE}\n> {TEXT}\n{RULE}\n"
    PANE = {"id": "w3J:p14K", "name": "#C 测试", "agent": "agy", "status": "空闲"}

    def run_send(self, screens, text=TEXT):
        send.mirror_draft._undone.clear()
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(send.pb, "_herdr", side_effect=screens), \
                mock.patch.object(send.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=ok) as run:
            result = send.send(self.PANE, text)
        return result, [call.args[0][1:] for call in run.call_args_list]

    def test_agy_registered_and_parses_empty_placeholder(self):
        self.assertTrue(ai.can("agy", "input_text"))
        self.assertEqual(ai.fact("agy", "input_text")(self.EMPTY), "")
        self.assertEqual(ai.fact("agy", "input_text")(self.DRAFT), self.TEXT)

    def test_confirmed_submit_without_extra_enter(self):
        result, calls = self.run_send([self.EMPTY, self.EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]])

    def test_swallowed_enter_retried_and_confirmed(self):
        result, calls = self.run_send([self.EMPTY, self.DRAFT, self.EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"], ["pane", "send-keys"]])

    def test_still_in_box_after_retries_returns_504(self):
        result, calls = self.run_send([self.EMPTY] + [self.DRAFT] * 4)
        self.assertEqual(result[0], 504)
        self.assertIn("未确认", result[1])
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]] + [["pane", "send-keys"]] * 3)

    def test_real_herdr_gray_placeholder_sends_without_scrub_keys(self):
        ph = "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)"
        real = (
            f"\x1b[0m\x1b[38;5;8m{self.RULE}\x1b[0m\n"
            f"\x1b[0m\x1b[38;5;12m>\x1b[0m \x1b[0m\x1b[38;5;8m{ph}\x1b[0m\n"
            f"\x1b[0m\x1b[38;5;8m{self.RULE}\x1b[0m\n"
            "\x1b[0m\x1b[38;5;8m? for shortcuts                        auto · Gemini 4 Neon · medium\x1b[0m\n"
        )
        self.assertEqual(ai.fact("agy", "input_text")(real), "")
        result, calls = self.run_send([real] * 6)
        self.assertEqual(result[0], 202)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]])
        self.assertFalse(any(c[:2] == ["pane", "send-keys"] for c in calls))

    def test_true_stale_draft_still_blocks_with_409(self):
        stale = f"{self.RULE}\n> 留在框里的旧稿\n{self.RULE}\n"
        result, calls = self.run_send([stale] * 6)
        self.assertEqual(result[0], 409)
        self.assertTrue(any(c[:2] == ["pane", "send-keys"] for c in calls))
        self.assertFalse(any(c[:2] == ["agent", "prompt"] for c in calls))


class TestAgyModeAndKey(unittest.TestCase):
    def test_parse_agy_modes(self):
        cases = (
            ("? for shortcuts                                 default · Gemini 4 Neon · medium", ("default", "默认")),
            ("? for shortcuts                                    auto · Gemini 4 Neon · medium", ("auto", "自动模式")),
            ("esc to cancel                                      plan · Gemini 4 Neon · high", ("plan", "计划模式")),
            ("  Press up to edit queued messages     accept-edits · Claude Opus 5.5 · medium", ("accept-edits", "自动接受改动")),
            ("? for shortcuts                         accept edits · Gemini 4 Neon · low", ("accept edits", "自动接受改动")),
            ("? for shortcuts                              bypass · Gemini 4 Neon · medium", ("bypass", "跳过授权")),
            ("? for shortcuts                              custom · Gemini 4 Neon · medium", ("custom", "custom")),
        )
        for footer, want in cases:
            got = bar.mode(f"● 正文\n{footer}\n")
            self.assertEqual((got["mode"], got["label"]), want, footer)

    def test_parse_agy_rejects_missing_mode_or_non_footer(self):
        self.assertIsNone(bar.mode("esc to cancel · Claude Opus 5.5"))
        self.assertIsNone(bar.mode("● 正文\nauto · Gemini 4 Neon · medium\n"))
        self.assertIsNone(bar.mode(""))
        self.assertIsNone(bar.mode(None))

    def test_input_api_mode_for_agy(self):
        screen = "● 输出\n? for shortcuts      plan · Gemini 4 Neon · medium\n"
        with mock.patch.object(mm, "read_screen", return_value=screen):
            code, body, _ = api.get({"id": "w3J:p14K", "agent": "agy"}, "mode")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"mode": "plan", "label": "计划模式"})

    def test_key_allows_agy_shift_tab_esc_and_send_now_but_blocks_when_blocked(self):
        agy_pane = {"id": "w3J:p14K", "agent": "agy", "status": "空闲"}
        ok = mock.Mock(returncode=0)
        for keys in (["shift+tab"], ["esc"]):
            with mock.patch.object(mk.subprocess, "run", return_value=ok) as run:
                self.assertEqual(mk.send(agy_pane, keys)[0], 202, keys)
            self.assertEqual(run.call_args[0][0], ["herdr", "pane", "send-keys", "w3J:p14K", *keys])
        with mock.patch.object(mk.subprocess, "run", return_value=ok) as run:
            self.assertEqual(mk.send(dict(agy_pane, status="在跑"), ["send_now"])[0], 202)
        self.assertEqual(run.call_args[0][0], ["herdr", "pane", "send-keys", "w3J:p14K", "alt+m"])
        with mock.patch.object(mk.subprocess, "run") as run:
            self.assertEqual(mk.send(agy_pane, ["send_now"])[0], 409)
            self.assertEqual(mk.send(dict(agy_pane, status="等确认"), ["shift+tab"])[0], 409)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
