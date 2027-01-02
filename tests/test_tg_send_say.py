"""tg_send.sh / tg_say.sh：私聊号读 TELEGRAM_CHAT_ID（环境变量 > .local/tower.env），缺失时报错退出且不发请求。
假 curl / say 放 PATH 最前面，假 HOME 里放假 token；零真实请求。"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"


class TgSendSayBase(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.td = Path(td.name)
        home = self.td / "home"
        (home / ".claude/channels/telegram").mkdir(parents=True)
        (home / ".claude/channels/telegram/.env").write_text("TELEGRAM_BOT_TOKEN=fake\n", encoding="utf-8")
        bin_dir = self.td / "bin"
        bin_dir.mkdir()
        self.log = self.td / "calls.log"
        for name in ("curl", "say", "ffmpeg"):
            f = bin_dir / name
            f.write_text(f'#!/bin/sh\necho "{name} $*" >> "{self.log}"\n'
                         + ('echo \'{"ok":true}\'\n' if name == "curl" else ""), encoding="utf-8")
            f.chmod(0o755)
        self.env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}")
        self.env.pop("TELEGRAM_CHAT_ID", None)

    def run_script(self, *argv, **extra):
        return subprocess.run(["sh", *map(str, argv)], env=dict(self.env, **extra), capture_output=True, text=True)

    def calls(self):
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""


class TestTgSend(TgSendSayBase):
    def setUp(self):
        super().setUp()
        self.doc = self.td / "a.txt"
        self.doc.write_text("x", encoding="utf-8")

    def test_missing_chat_id_exits_2_without_request(self):
        r = self.run_script(SCRIPTS / "tg_send.sh", self.doc)
        self.assertEqual(r.returncode, 2)
        self.assertIn("TELEGRAM_CHAT_ID", r.stderr)
        self.assertEqual(self.calls(), "")

    def test_chat_id_from_env(self):
        r = self.run_script(SCRIPTS / "tg_send.sh", self.doc, "cap", TELEGRAM_CHAT_ID="424242")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("chat_id=424242", self.calls())

    def test_chat_id_from_tower_env_file(self):
        cfg = self.td / "tower.env"
        cfg.write_text("TELEGRAM_CHAT_ID=424243\n", encoding="utf-8")
        r = self.run_script(SCRIPTS / "tg_send.sh", self.doc, TOWER_LOCAL_ENV=str(cfg))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("chat_id=424243", self.calls())


class TestTgSay(TgSendSayBase):
    def test_missing_chat_id_exits_2_before_synthesis(self):
        r = self.run_script(SCRIPTS / "tg_say.sh", "你好")
        self.assertEqual(r.returncode, 2)
        self.assertIn("TELEGRAM_CHAT_ID", r.stderr)
        self.assertEqual(self.calls(), "")  # say/ffmpeg/curl 都没被调用

    def test_chat_id_from_env_reaches_curl(self):
        r = self.run_script(SCRIPTS / "tg_say.sh", "你好", TELEGRAM_CHAT_ID="424242")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("chat_id=424242", self.calls())


if __name__ == "__main__":
    unittest.main()
