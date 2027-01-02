"""常驻安装时选谁能打开看板：默认只开本机，重装沿用上次的选择。launchctl / scutil 全是假的，不碰真服务。"""
import os
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S = "skills/central-hub/scripts"


@unittest.skipUnless(shutil.which("plutil"), "仅 macOS")
class InstallOpenTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.home, self.repo = Path(td.name) / "home", Path(td.name) / "repo"
        for name in ("install_mirror_launchd.sh", "render_plist.py"):
            (self.repo / S).mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / S / name, self.repo / S / name)
        (self.repo / S / "mirror_server.py").write_text("")
        t = "skills/central-hub/templates"
        (self.repo / t).mkdir(parents=True)
        shutil.copy(ROOT / t / "com.tower.ipad-mirror.plist", self.repo / t)
        self.bin = Path(td.name) / "bin"
        self.bin.mkdir()
        self.state = Path(td.name) / "loaded"   # 有这个文件 = 服务在跑，内容是它加载时的 plist
        self.fail = Path(td.name) / "fail"      # 有这个文件 = 不许加载含 en1 的配置
        self.fake("scutil", "echo fake-mac")
        self.fake("networksetup", "printf 'Hardware Port: Ethernet\\nDevice: en0\\n\\nHardware Port: Wi-Fi\\nDevice: en1\\n'")
        self.fake("launchctl", f"""S='{self.state}'
case "$1" in
  print) [ -f "$S" ] ;;
  bootout) rm "$S" ;;
  bootstrap) [ ! -f "$S" ] || exit 5; if [ -f '{self.fail}' ] && grep -q en1 "$3"; then exit 5; fi; cp "$3" "$S" ;;
esac""")

    def fake(self, name, body):
        (self.bin / name).write_text(f"#!/bin/sh\n{body}\n")
        (self.bin / name).chmod(0o755)

    def install(self, *args):
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}", "TOWER_INSTALL_WAIT": "0"}
        return subprocess.run(["sh", str(self.repo / S / "install_mirror_launchd.sh"), *args], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)

    @property
    def plist(self):
        return self.home / "Library/LaunchAgents/com.tower.ipad-mirror.plist"

    def binds(self):
        """磁盘上的配置，顺带核对正在跑的就是这一份。"""
        self.assertEqual(self.plist.read_bytes(), self.state.read_bytes())
        self.assertEqual([p.name for p in self.plist.parent.iterdir()], [self.plist.name])
        args = plistlib.loads(self.plist.read_bytes())["ProgramArguments"]
        return [args[i + 1] for i, a in enumerate(args) if a == "--bind"]

    def test_default_is_this_mac_only(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.binds(), ["127.0.0.1"])
        self.assertNotIn("Wi-Fi", r.stdout)

    def test_each_choice_and_reinstall_keeps_it(self):
        for word, want in (("wifi", ["en1", "127.0.0.1"]), ("tailscale", ["tailscale", "127.0.0.1"]),
                           ("all", ["en1", "tailscale", "127.0.0.1"]), ("local", ["127.0.0.1"])):
            with self.subTest(word=word):
                self.assertEqual(self.install(word).returncode, 0)
                self.assertEqual(self.binds(), want)
                self.assertEqual(self.install().returncode, 0)  # 重装不写参数
                self.assertEqual(self.binds(), want)

    def test_unknown_choice_changes_nothing(self):
        r = self.install("everyone")
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.home / "Library").exists())

    def old(self, binds, fmt=plistlib.FMT_XML, **extra):
        args = ["python3", "x"] + [a for b in binds for a in ("--bind", b)]
        self.plist.parent.mkdir(parents=True, exist_ok=True)
        self.plist.write_bytes(plistlib.dumps({"Label": "com.tower.ipad-mirror", "ProgramArguments": args, **extra}, fmt=fmt))
        shutil.copy(self.plist, self.state)

    def test_running_old_install_keeps_its_interface_or_closes_when_told(self):
        for fmt in (plistlib.FMT_XML, plistlib.FMT_BINARY):
            with self.subTest(fmt=fmt):
                self.old(["en0", "tailscale", "127.0.0.1"], fmt)
                self.assertEqual(self.install().returncode, 0)
                self.assertEqual(self.binds(), ["en0", "tailscale", "127.0.0.1"])
                self.assertEqual(self.install("local").returncode, 0)
                self.assertEqual(self.binds(), ["127.0.0.1"])

    def test_choosing_wifi_never_reuses_an_old_wired_bind(self):
        for old in ("en0", "0.0.0.0"):
            with self.subTest(old=old):
                self.old([old, "127.0.0.1"])
                self.assertEqual(self.install("wifi").returncode, 0)
                self.assertEqual(self.binds(), ["en1", "127.0.0.1"])

    def test_running_without_config_is_refused_before_stopping(self):
        self.old(["127.0.0.1"])
        self.plist.unlink()
        self.assertEqual(self.install("local").returncode, 1)
        self.assertTrue(self.state.exists())
        self.assertEqual(list(self.plist.parent.iterdir()), [])

    def test_replace_or_stop_failure_leaves_old_service_running(self):
        self.old(["127.0.0.1"])
        for name, body in (("mv", "exit 1"), ("launchctl", '[ "$1" = print ]')):
            with self.subTest(name=name):
                keep = (self.bin / name).read_text() if (self.bin / name).exists() else None
                self.fake(name, body)
                self.assertEqual(self.install("wifi").returncode, 1)
                self.assertEqual(self.binds(), ["127.0.0.1"])
                (self.bin / name).write_text(keep) if keep else (self.bin / name).unlink()

    def test_same_word_outside_bind_is_not_a_choice(self):
        self.old(["127.0.0.1"], EnvironmentVariables={"X": "en0", "Y": "tailscale"})
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.binds(), ["127.0.0.1"])

    def test_failed_load_restores_old_config_and_service(self):
        self.old(["127.0.0.1"])
        before = self.plist.read_bytes()
        self.fail.touch()
        r = self.install("wifi")
        self.assertEqual(r.returncode, 1)
        self.assertIn("已恢复上次的配置和服务", r.stderr)
        self.assertEqual(self.binds(), ["127.0.0.1"])
        self.assertEqual(self.plist.read_bytes(), before)

    def test_unreadable_old_config_is_left_alone(self):
        self.old(["127.0.0.1"])
        self.plist.write_text("坏的")
        self.assertEqual(self.install("all").returncode, 1)
        self.assertEqual(self.plist.read_text(), "坏的")
        self.assertTrue(self.state.exists())

    def test_no_wifi_card(self):
        self.fake("networksetup", "printf 'Hardware Port: Ethernet\\nDevice: en0\\n'")
        self.assertEqual(self.install("wifi").returncode, 2)
        self.assertEqual(self.install("local").returncode, 0)

    def ask(self, answer):
        import pty
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}", "TOWER_INSTALL_WAIT": "0"}
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        p = subprocess.Popen(["sh", str(self.repo / S / "install_mirror_launchd.sh")], env=env, stdin=slave,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        os.write(master, answer)
        _, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 0, err)
        self.assertIn("谁能打开看板", err)
        return err

    def test_asks_in_a_terminal(self):
        self.assertIn("直接回车：只有这台电脑", self.ask(b"2\n"))
        self.assertEqual(self.binds(), ["en1", "127.0.0.1"])
        self.assertIn("加上 en1）", self.ask(b"\n"))
        self.assertEqual(self.binds(), ["en1", "127.0.0.1"])
        self.ask(b"1\n")
        self.assertEqual(self.binds(), ["127.0.0.1"])

    def test_enter_names_the_real_old_address(self):
        self.old(["0.0.0.0", "127.0.0.1"])
        self.assertIn("加上 0.0.0.0）", self.ask(b"\n"))
        self.assertEqual(self.binds(), ["0.0.0.0", "127.0.0.1"])


if __name__ == "__main__":
    unittest.main()
