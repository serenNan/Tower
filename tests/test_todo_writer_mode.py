"""谁来写实时面板：默认 self；全局 env/tower.env；按会话覆盖（名单文件或环境变量）。"""
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_plugins.live_progress import todo_writer_mode as wm


class TestWriterMode(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = self.tmp / "tower.env"
        patcher = mock.patch.dict(os.environ, {"TOWER_LOCAL_ENV": str(self.env)})
        patcher.start()
        self.addCleanup(patcher.stop)
        for k in ("TOWER_TODO_WRITER", "TOWER_TODO_DS_SESSIONS", "TOWER_TODO_DS_MODEL", "TOWER_TODO_DS_URL"):
            os.environ.pop(k, None)

    def test_default_is_self(self):
        self.assertEqual(wm.writer_of("s1"), "self")
        self.assertEqual(wm.writer_of(None), "self")

    def test_global_from_env_file_and_env_wins(self):
        self.env.write_text("TOWER_TODO_WRITER=ds\n", encoding="utf-8")
        self.assertEqual(wm.writer_of("s1"), "ds")
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "self"}):
            self.assertEqual(wm.writer_of("s1"), "self")

    def test_garbage_value_means_self(self):
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "DeepSeek?"}):
            self.assertEqual(wm.writer_of("s1"), "self")
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": " DS "}):
            self.assertEqual(wm.writer_of("s1"), "ds")

    def test_per_session_override_file_and_env(self):
        (self.tmp / "todo-ds-sessions.txt").write_text("# 试跑\nabc\n\n  def  \n", encoding="utf-8")
        self.assertEqual([wm.writer_of(s) for s in ("abc", "def", "zzz")], ["ds", "ds", "self"])
        with mock.patch.dict(os.environ, {"TOWER_TODO_DS_SESSIONS": "zzz, yyy"}):
            self.assertEqual([wm.writer_of(s) for s in ("abc", "zzz", "yyy")], ["ds", "ds", "ds"])

    def test_model_and_url_defaults_and_override(self):
        self.assertEqual(wm.ds_model(), "auto/deepseek-v4.1-flash")
        self.assertEqual(wm.ds_url(), "http://127.0.0.1:3425/v1/chat/completions")
        self.env.write_text("TOWER_TODO_DS_MODEL=m1\nTOWER_TODO_DS_URL=http://x/y\n", encoding="utf-8")
        self.assertEqual((wm.ds_model(), wm.ds_url()), ("m1", "http://x/y"))


class NoPinnedAccountGroup(unittest.TestCase):
    # 语音等不起自动选路：限流时绕国际线，一句话要多等好几秒，所以特意只走国内快线
    FAST = {("tower_plugins/voice/talk/voice_polish.py", "MODELS"), ("tower_plugins/voice/talk/voice_front_ctl.py", "MODEL")}

    def test_no_code_is_pinned_to_the_domestic_accounts(self):
        """国内号全掉登录时，写死 workbuddy/ 的功能会一直 401；一律走 auto/ 自动选号。"""
        root = Path(__file__).resolve().parents[1]
        pinned = [f"{p.relative_to(root)}:{n}" for top in ("tower_app", "skills") for p in (root / top).rglob("*.py")
                  for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
                  if re.search(r"""=.*["'](?:wb-local/)?workbuddy/deepseek""", line)
                  and (str(p.relative_to(root)), line.split(" = ")[0]) not in self.FAST]
        self.assertEqual(pinned, [])

if __name__ == "__main__":
    unittest.main()
