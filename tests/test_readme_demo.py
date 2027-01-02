"""README 的链接都指得到，截图用的演示看板只吐编造的数据。"""
import json
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.tools import readme_demo as demo

ROOT = Path(__file__).resolve().parents[1]
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]


class ReadmeLinks(unittest.TestCase):
    def test_every_local_link_and_picture_exists(self):
        missing = []
        for page in DOCS:
            text = page.read_text(encoding="utf-8")
            for link in re.findall(r'\]\(([^)\s]+)\)|(?:src|srcset)="([^"]+)"', text):
                target = (link[0] or link[1]).split("#")[0]
                if target and "://" not in target and not (page.parent / target).exists():
                    missing.append(f"{page.name}: {target}")
        self.assertEqual(missing, [])


class DemoData(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo, self.home = Path(tmp.name) / "Tower", Path(tmp.name) / "home"
        self.repo.mkdir()
        self.home.mkdir()
        demo.seed(self.repo, self.home)

    def ask(self, *args):
        return subprocess.run([str(self.home / ".local/bin/herdr"), *args], capture_output=True, text=True)

    def test_stub_answers_only_with_demo_sessions(self):
        panes = json.loads(self.ask("pane", "list").stdout)["result"]["panes"]
        self.assertEqual([p["label"] for p in panes], [line[2] for line in demo.LINES])
        self.assertTrue(all(p["cwd"].startswith(str(self.home)) for p in panes))

    def test_stub_refuses_to_act(self):
        for args in (("agent", "prompt", "wA:p1", "x"), ("pane", "close", "wA:p1"), ("pane", "send-keys", "wA:p1", "esc")):
            self.assertEqual(self.ask(*args).returncode, 1, args)

    def test_each_claude_session_has_a_conversation(self):
        for key, _, _, _, _, _, _ in demo.LINES:
            self.assertTrue((self.home / ".claude/projects/demo" / f"{demo.sid(key)}.jsonl").stat().st_size, key)


@unittest.skipUnless(Path("/usr/bin/sandbox-exec").exists(), "只有 macOS 有系统沙盒")
class DemoSandbox(unittest.TestCase):
    def run_in(self, base, code):
        return subprocess.run(["/usr/bin/sandbox-exec", "-p", demo.sandbox(base), sys.executable, "-c", code],
                              capture_output=True, text=True, cwd="/")

    def test_cannot_reach_other_local_services_or_the_real_home(self):
        with tempfile.TemporaryDirectory() as tmp, socket.create_server(("127.0.0.1", 0)) as other:
            base, port = Path(tmp).resolve(), other.getsockname()[1]
            connect = f"import socket; socket.create_connection(('127.0.0.1', {port}), 2)"
            subprocess.run([sys.executable, "-c", connect], check=True)      # 不进沙盒连得上，下面连不上才算数
            self.assertIn("PermissionError", self.run_in(base, connect).stderr)
            self.assertIn("PermissionError", self.run_in(base, f"import os; os.listdir({str(Path.home())!r})").stderr)
            self.assertEqual(self.run_in(base, f"open({str(base / 'x')!r}, 'w').write('x')").returncode, 0)


class DemoFolder(unittest.TestCase):
    def test_refuses_a_folder_that_already_has_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "x").write_text("x", encoding="utf-8")
            out = subprocess.run([sys.executable, str(ROOT / "tests/tools/readme_demo.py"), tmp], capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("空的", out.stderr)


if __name__ == "__main__":
    unittest.main()
