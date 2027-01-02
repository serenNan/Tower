"""会话 cwd 解析必须认识 opencode 虚拟 tag：读该 session 自己的 directory，未知 sid 明确报错不兜底。"""
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.git_changes import mirror_git

from tower_plugins.git_changes import mirror_git_changes_api as api


SID = "ses_e554023f4ffeSZ0JrCJLIFf4L2"


class OpenCodeCwdTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="oc-cwd-")))
        self.cwd = root / "worktree"
        self.cwd.mkdir()
        data = root / "data"
        data.mkdir()
        self.db = data / "opencode.db"
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("CREATE TABLE session (id text PRIMARY KEY, project_id text, directory text NOT NULL)")
            c.execute("INSERT INTO session VALUES (?,?,?)", (SID, "p1", str(self.cwd)))
            c.commit()
        self.enterContext(mock.patch.dict("os.environ", {"TOWER_OPENCODE_DATA": str(data)}))

    def test_virtual_tag_resolves_session_directory(self):
        self.assertEqual(mirror_git._cwd(f"opencode:{SID}"), str(self.cwd))

    def test_api_uses_opencode_directory_for_pane(self):
        pane = {"id": "w3J:pB0", "agent": "opencode", "sid": SID, "cwd": "/elsewhere"}
        with mock.patch.object(api.sess, "sessions", return_value=[("T", [pane])]), \
             mock.patch.object(api, "transcript_path", return_value=f"opencode:{SID}"):
            self.assertEqual(api._cwd("w3J:pB0"), str(self.cwd))

    def test_unknown_sid_returns_none_not_fallback(self):
        self.assertIsNone(mirror_git._cwd("opencode:ses_unknown0000000000000000000"))
        pane = {"id": "w3J:pZ", "agent": "opencode", "sid": "ses_unknown0000000000000000000", "cwd": "/tmp"}
        with mock.patch.object(api.sess, "sessions", return_value=[("T", [pane])]), \
             mock.patch.object(api, "transcript_path", return_value="opencode:ses_unknown0000000000000000000"):
            self.assertIsNone(api._cwd("w3J:pZ"))

    def test_missing_db_returns_none(self):
        self.enterContext(mock.patch.dict("os.environ", {"TOWER_OPENCODE_DATA": str(Path(self.cwd) / "nope")}))
        self.assertIsNone(mirror_git._cwd(f"opencode:{SID}"))

    def test_existing_data_dir_without_db_is_not_created(self):
        """data 目录存在但 opencode.db 缺：只读连接不得创建空库文件。"""
        empty = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="oc-empty-")))
        db = empty / "opencode.db"
        self.assertFalse(db.exists())
        self.enterContext(mock.patch.dict("os.environ", {"TOWER_OPENCODE_DATA": str(empty)}))
        self.assertIsNone(mirror_git._cwd(f"opencode:{SID}"))
        self.assertFalse(db.exists(), "只读解析不能凭空创建 opencode.db")

    def test_directory_with_nul_or_relative_is_rejected(self):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("UPDATE session SET directory=? WHERE id=?", (str(self.cwd) + "\0junk", SID))
            c.commit()
        self.assertIsNone(mirror_git._cwd(f"opencode:{SID}"))
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("UPDATE session SET directory=? WHERE id=?", ("relative/dir", SID))
            c.commit()
        self.assertIsNone(mirror_git._cwd(f"opencode:{SID}"))

    def test_claude_jsonl_cwd_unchanged(self):
        path = self.cwd / "s.jsonl"
        path.write_text('{"type":"user","cwd":"%s"}\n' % self.cwd, encoding="utf-8")
        self.assertEqual(mirror_git._cwd(str(path)), str(self.cwd))


if __name__ == "__main__":
    unittest.main()
