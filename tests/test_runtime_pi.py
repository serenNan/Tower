"""pi 运行时接入：会话 id、会话文件定位与解析、图标、消息收发、台账。不碰真实 herdr 和 ~/.pi。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_agent_icons as mirror_agent_icons  # noqa: E402
import tower_app.features.web.home.mirror_session_discovery as discovery  # noqa: E402
import tower_app.features.web.core.mirror_transcript as mirror_transcript  # noqa: E402
from tower_app.features.web.chat.mirror_transcript_parse import _parse  # noqa: E402
from tower_app import tasks  # noqa: E402
from tower_app.agent_message_mcp import resolve_session  # noqa: E402
from tower_plugins.messages.store import Store  # noqa: E402
from tower_plugins.messages.service import MessageService  # noqa: E402
from tests.test_agent_messages import Transport  # noqa: E402

SID = "01a1c996-c815-76e8-bd3d-c392beb376cd"
PATH = f"/Users/x/.pi/agent/sessions/--tmp-proj--/2026-11-11T07-51-04-470Z_{SID}.jsonl"


def line(role, content, **extra):
    return json.dumps({"type": "message", "id": "m", "timestamp": "2026-11-11T07:51:05Z",
                       "message": {"role": role, "content": content, **extra}})


class TestPiRuntime(unittest.TestCase):
    def test_session_id_comes_from_reported_file_name(self):
        pane = {"agent": "pi", "agent_session": {"kind": "path", "value": PATH}}
        self.assertEqual(discovery.session_id(pane), SID)
        self.assertEqual(discovery.session_id({"agent": "codex", "agent_session": {"value": "abc"}}), "abc")
        self.assertIsNone(discovery.session_id({"agent": "pi"}))

    def test_transcript_is_found_under_pi_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "--tmp-proj--" / f"2026-11-11T07-51-04-470Z_{SID}.jsonl"
            file.parent.mkdir()
            file.write_text("")
            with patch.dict(os.environ, {"TOWER_PI_SESSIONS": tmp}):
                self.assertEqual(mirror_transcript._find({"agent": "pi", "sid": SID}), str(file))
                self.assertIsNone(mirror_transcript._find({"agent": "pi", "sid": "nope"}))

    def test_messages_parse_like_other_runtimes(self):
        got = _parse([
            json.dumps({"type": "session", "id": SID}),
            line("system", ""),
            line("user", [{"type": "text", "text": "修一下 bug"}]),
            line("assistant", [{"type": "thinking", "thinking": "先跑测试"},
                               {"type": "text", "text": "已定位"},
                               {"type": "toolCall", "id": "c1", "name": "bash", "arguments": {"command": "ls"}}]),
            line("toolResult", [{"type": "text", "text": "a.py"}], toolCallId="c1", toolName="bash"),
            line("assistant", [{"type": "text", "text": "修好了"}]),
        ])
        # 系统提示不进对话，工具结果不算用户说话；工具调用各自成工具行，pi 的小写名归到既有类别
        self.assertEqual([(m[0], m[2]) for m in got if m[0] != "tools"],
                         [("me", "修一下 bug"), ("ai", "已定位"), ("ai", "修好了")])
        self.assertEqual([(t["kind"], t["name"], t["arg"]) for m in got if m[0] == "tools" for t in m[1]],
                         [("bash", "Bash", "ls")])

    def test_icon_and_ledger_know_pi(self):
        self.assertEqual(mirror_agent_icons.icon("pi"), mirror_agent_icons.icon("opencode"))
        self.assertIn("pi", tasks.RUNTIMES)

    def test_pi_session_binds_by_pane_and_exchanges_messages(self):
        self.enterContext(patch.dict(os.environ, {"TOWER_MSG_LEGACY": "1"}))  # 验旧路径身份绑定
        transport = Transport()
        transport.rows.append({"session_id": SID, "name": "ds", "runtime": "pi", "pane": "p9", "status": "idle"})
        self.assertEqual(resolve_session(None, transport, "p9", parent_pid=0), SID)
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "m.sqlite3")
            pi, lead = (MessageService(s, store, transport) for s in (SID, "cl"))
            sent = lead.send_message("ds", "干活", "k1")
            self.assertEqual(sent["delivery"], "submitted")
            self.assertEqual(transport.sent[0][0]["runtime"], "pi")
            self.assertEqual(pi.reply_message(sent["id"], "干完了", "k2")["recipient"], "cl")


if __name__ == "__main__":
    unittest.main()
