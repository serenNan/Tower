"""com.tower.cloudflared-tunnel 的 plist 模板与安装/卸载脚本：只渲染+解析+sh -n，绝不真装、不 launchctl。"""
import subprocess
import unittest
from pathlib import Path

from tests.plist_render_helper import FAKE_HOME, FAKE_REPO, load_rendered

REPO = Path(__file__).resolve().parents[1]
PLIST = REPO / "skills/central-hub/templates/com.tower.cloudflared-tunnel.plist"
SCRIPTS = REPO / "skills/central-hub/scripts"


class TestPlist(unittest.TestCase):
    def setUp(self):
        self.d = load_rendered(PLIST)

    def test_label_and_keepalive(self):
        self.assertEqual(self.d["Label"], "com.tower.cloudflared-tunnel")
        self.assertTrue(self.d["KeepAlive"])
        self.assertTrue(self.d["RunAtLoad"])

    def test_runs_watch_entry_with_repo_path(self):
        args = self.d["ProgramArguments"]
        self.assertIn(f"{FAKE_REPO}/skills/central-hub/scripts/tunnel_watch.py", args)

    def test_path_has_homebrew_and_local_bin(self):
        p = self.d["EnvironmentVariables"]["PATH"]
        self.assertIn("/opt/homebrew/bin", p)
        self.assertIn(f"{FAKE_HOME}/.local/bin", p)

    def test_logs_under_repo_local(self):
        self.assertEqual(self.d["StandardOutPath"], f"{FAKE_REPO}/.local/cloudflared.log")

    def test_no_secrets_in_plist(self):
        self.assertNotIn("BARK", PLIST.read_text())
        self.assertNotIn("tunnel-token", PLIST.read_text())


class TestScripts(unittest.TestCase):
    def test_syntax_only(self):
        for n in ("install_tunnel_launchd.sh", "uninstall_tunnel_launchd.sh"):
            p = SCRIPTS / n
            self.assertTrue(p.exists(), n)
            self.assertEqual(subprocess.run(["sh", "-n", str(p)]).returncode, 0, n)

    def test_install_script_is_write_only_never_loads(self):
        s = (SCRIPTS / "install_tunnel_launchd.sh").read_text()
        for line in s.splitlines():
            t = line.strip()
            if "launchctl" in t:
                self.assertTrue(t.startswith(("#", "echo")), f"会真执行 launchctl: {t}")
        self.assertIn("tunnel-token", s)  # 生成令牌文件

    def test_uninstall_does_not_delete_token(self):
        s = (SCRIPTS / "uninstall_tunnel_launchd.sh").read_text()
        self.assertNotIn("rm -f \"$REPO/.local/tunnel-token", s)


if __name__ == "__main__":
    unittest.main()
