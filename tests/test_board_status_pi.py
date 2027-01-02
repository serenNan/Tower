"""pi 一轮结束入口：从会话文件取最后一条助手文本写看板，再交给完成通知；不碰真实 ~/.pi。"""
import io
import json
import os
import sys
from unittest import mock

from tests.test_board_status import Base, SD, bs

SID = "01a1c996-c815-76e8-bd3d-c392beb376cd"


def line(role, content):
    return json.dumps({"type": "message", "message": {"role": role, "content": content}}, ensure_ascii=False)


class TestPi(Base):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(sys, "path", [str(SD), *sys.path])
        patch.start()
        self.addCleanup(patch.stop)
        import tower_app.features.web.home.board_status_turn as board_status_turn
        self.run_notify = mock.patch.object(board_status_turn.subprocess, "run").start()
        self.addCleanup(mock.patch.stopall)
        self.file = self.root / "session.jsonl"

    def settle(self, sid=SID):
        payload = {"session_id": sid, "session_file": str(self.file), "cwd": "/proj"}
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload))):
            self.assertEqual(bs.main(["--from-pi"]), 0)
        path = self.sd / f"{sid}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def test_last_assistant_text_reaches_board_and_notifier(self):
        self.file.write_text("\n".join([
            line("user", [{"type": "text", "text": "干活"}]),
            line("assistant", [{"type": "text", "text": "旧回复"}]),
            line("assistant", [{"type": "thinking", "thinking": "想"},
                               {"type": "text", "text": "干完了\nAWAITING: 批方案"}]),
            line("toolResult", [{"type": "text", "text": "工具输出"}]),
        ]))
        st = self.settle()
        self.assertEqual((st["session_id"], st["backend"], st["cwd"]), (SID, "pi", "/proj"))
        self.assertIn("批方案", st["awaiting"])
        sent = json.loads(self.run_notify.call_args.kwargs["input"])
        self.assertEqual(sent["session_id"], SID)
        self.assertIn("干完了", sent["text"])
        self.assertEqual(sent["transcript_path"], str(self.file))

    def test_no_text_or_bad_id_writes_nothing(self):
        self.file.write_text(line("user", [{"type": "text", "text": "干活"}]))
        self.assertIsNone(self.settle())
        self.file.write_text(line("assistant", [{"type": "text", "text": "结果"}]))
        self.assertIsNone(self.settle(sid="../../etc/passwd"))
        self.run_notify.assert_not_called()
