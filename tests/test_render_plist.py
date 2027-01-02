"""plist 模板渲染：仓库里的 plist 只含 __HOME__/__REPO__ 占位符，渲染后无残留、能被 plutil 解析。"""
import importlib.util
import json
import plistlib
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/central-hub/scripts/render_plist.py"
TEMPLATE_DIRS = ("skills/central-hub/launchd", "skills/central-hub/templates")
spec = importlib.util.spec_from_file_location("render_plist", SCRIPT)
render_plist = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render_plist)

HOME, REPO = "/home/fake", "/home/fake/Projects/Tower"


def templates():
    return sorted(p for d in TEMPLATE_DIRS for p in (ROOT / d).glob("*.plist"))


@unittest.skipUnless(shutil.which("plutil"), "plutil 仅 macOS 可用")
class RenderPlistTests(unittest.TestCase):
    def test_templates_found(self):
        self.assertGreaterEqual(len(templates()), 8)  # 新增模板会让总数涨，这里只防「找不到/被误删」；每个模板的内容由下面逐个断言

    def test_templates_hold_placeholders_not_user_paths(self):
        for path in templates():
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("/Users/", text)
                self.assertTrue(re.search(r"__(HOME|REPO)__", text))

    def test_render_replaces_all_and_parses(self):
        for path in templates():
            with self.subTest(path=path.name):
                out = render_plist.render(path.read_text(encoding="utf-8"), HOME, REPO)
                self.assertNotRegex(out, r"__(HOME|REPO)__")
                # 用 plutil 而非 plistlib：auto-park 模板的注释里有 `--`（expat 不认、plutil 认，原样保留）
                conv = subprocess.run(["plutil", "-convert", "json", "-o", "-", "-"], input=out,
                                      capture_output=True, text=True)
                self.assertEqual(conv.returncode, 0, conv.stdout + conv.stderr)
                self.assertIn("Label", json.loads(conv.stdout))

    def test_repo_is_replaced_before_home(self):
        out = render_plist.render("<s>__REPO__/a</s><s>__HOME__/.local/bin</s>", "/h", "/h/Projects/Tower")
        self.assertEqual(out, "<s>/h/Projects/Tower/a</s><s>/h/.local/bin</s>")

    def test_mirror_template_listens_on_this_mac(self):
        """少了本机地址，Tower.app 和重启脚本都连不上；少了 Interactive，系统会压低它的优先级。"""
        template = ROOT / "skills/central-hub/templates/com.tower.ipad-mirror.plist"
        data = plistlib.loads(render_plist.render(template.read_text(encoding="utf-8"), HOME, REPO).encode("utf-8"))
        args = data["ProgramArguments"]
        self.assertEqual([args[i + 1] for i, a in enumerate(args) if a == "--bind"], ["127.0.0.1"])  # 默认只开本机
        more = plistlib.loads(render_plist.render(render_plist.open_to(template.read_text(encoding="utf-8"), ["en0", "tailscale"]), HOME, REPO).encode())["ProgramArguments"]
        self.assertEqual([more[i + 1] for i, a in enumerate(more) if a == "--bind"], ["en0", "tailscale", "127.0.0.1"])
        self.assertEqual(data["ProcessType"], "Interactive")
        self.assertEqual(data["EnvironmentVariables"]["MallocLargeCache"], "0")

    def test_paths_are_xml_escaped(self):
        home, repo = "/Users/a & b<c>", "/Users/a & b<c>/My Projects/Tower"
        template = ROOT / "skills/central-hub/templates/com.tower.ipad-mirror.plist"
        out = render_plist.render(template.read_text(encoding="utf-8"), home, repo)
        self.assertNotIn("a & b", out)
        self.assertIn("a &amp; b&lt;c&gt;/My Projects/Tower/skills", out)
        data = plistlib.loads(out.encode("utf-8"))  # 转义后能被解析，且还原出原路径
        self.assertEqual(data["ProgramArguments"][1], f"{repo}/skills/central-hub/scripts/mirror_server.py")
        self.assertEqual(data["EnvironmentVariables"]["PATH"].split(":")[0], f"{home}/.local/bin")
        self.assertEqual(data["EnvironmentVariables"]["MallocLargeCache"], "0")
        conv = subprocess.run(["plutil", "-lint", "-"], input=out, capture_output=True, text=True)
        self.assertEqual(conv.returncode, 0, conv.stdout + conv.stderr)

    def test_cli_writes_output_file(self):
        template = ROOT / "skills/central-hub/templates/com.tower.ipad-mirror.plist"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "x.plist"
            r = subprocess.run(["python3", str(SCRIPT), str(template), "-o", str(out),
                                "--home", HOME, "--repo", REPO], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = plistlib.loads(out.read_bytes())
            self.assertEqual(data["ProgramArguments"][1], f"{REPO}/skills/central-hub/scripts/mirror_server.py")
            self.assertEqual(data["EnvironmentVariables"]["PATH"].split(":")[0], f"{HOME}/.local/bin")

    def test_default_repo_is_main_repo_not_worktree(self):
        self.assertNotIn("/.claude/worktrees/", render_plist.default_repo())

    def test_install_scripts_render_instead_of_copy(self):
        for name in ("install_board_launchd.sh", "install_mirror_launchd.sh"):
            with self.subTest(script=name):
                text = (ROOT / "skills/central-hub/scripts" / name).read_text(encoding="utf-8")
                self.assertIn("render_plist.py", text)
                self.assertNotIn('cp "$PLIST_SRC"', text)


if __name__ == "__main__":
    unittest.main()
