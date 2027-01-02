"""tg_lint.py 新增 escape 规则的单测：可见区未转义的 MarkdownV2 保留字必须 FAIL。
不碰 test_tg_lint.py（既有样例不许改），本文件只测新规则本身。走 subprocess 真跑脚本。
"""
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/tg_lint.py"
AWAITING = REPO / "skills/central-hub/scripts/hub_awaiting.py"
FIXTURE = REPO / "tests/fixtures/tasks.sample.json"

HEAD = "✅ *完成了*"
CTA = "\n\n👉 不用你管，继续跑"


def run(text, *args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=text,
                           capture_output=True, text=True, check=False)


class TestBareReservedFails(unittest.TestCase):
    def test_bare_plus_fails(self):
        r = run(f"{HEAD}\n\n加了+功能。{CTA}")
        self.assertIn("FAIL: escape", r.stdout)

    def test_bare_dot_fails(self):
        r = run(f"{HEAD}\n\n版本 v2.1 已上线{CTA}")
        self.assertIn("FAIL: escape", r.stdout)

    def test_bare_paren_fails(self):
        r = run(f"{HEAD}\n\n范围是(测试)环境{CTA}")
        self.assertIn("FAIL: escape", r.stdout)


class TestEscapedReservedPasses(unittest.TestCase):
    def test_escaped_plus_ok(self):
        r = run(f"{HEAD}\n\n加了\\+功能。{CTA}")
        self.assertNotIn("escape", r.stdout)

    def test_escaped_dot_ok(self):
        r = run(f"{HEAD}\n\n版本 v2\\.1 已上线{CTA}")
        self.assertNotIn("escape", r.stdout)

    def test_escaped_paren_ok(self):
        r = run(f"{HEAD}\n\n范围是\\(测试\\)环境{CTA}")
        self.assertNotIn("escape", r.stdout)


class TestLegitMarkersNotFlagged(unittest.TestCase):
    def test_bold_asterisk_not_flagged(self):
        r = run(f"{HEAD}\n\n一切正常。{CTA}")
        self.assertNotIn("escape", r.stdout)

    def test_dot_inside_code_span_not_flagged(self):
        r = run(f"{HEAD}\n\n版本号 `a.b` 已更新{CTA}")
        self.assertNotIn("escape", r.stdout)

    def test_bare_reserved_inside_quote_block_not_flagged(self):
        text = f"{HEAD}\n\n一切正常。{CTA}\n\n> commit abc.def(ghi)+jkl"
        r = run(text)
        self.assertNotIn("escape", r.stdout)


class TestRealHubAwaitingOutput(unittest.TestCase):
    def test_hub_awaiting_output_not_flagged(self):
        out = subprocess.run([sys.executable, str(AWAITING), "--file", str(FIXTURE)],
                              capture_output=True, text=True, check=False)
        r = run(out.stdout, "--status")
        self.assertNotIn("escape", r.stdout)


if __name__ == "__main__":
    unittest.main()
