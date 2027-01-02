"""mirror_tools_api：transcript 路径为空（会话还没落盘）时 /todo、/diff 回 409，不抛 TypeError 变 500。"""
import json
import unittest
from unittest import mock

from tests.test_mirror_sessions import ms  # noqa: F401  初始化 scripts 导入路径
import tower_app.features.web.chat.mirror_tools_api as api


class TestNoTranscript(unittest.TestCase):
    def test_todo_and_diff_return_409_when_transcript_path_is_none(self):
        pane = {"id": "w1:p1", "sid": "abc", "agent": "claude"}
        with mock.patch.object(api, "transcript_path", return_value=None):
            for kind, n in (("todo", None), ("diff", None), ("diff", 0)):
                code, body, ctype = api.get(pane, kind, n)
                self.assertEqual(code, 409, kind)
                self.assertIn("error", json.loads(body))
                self.assertEqual(ctype, api.JSON)


if __name__ == "__main__":
    unittest.main()
