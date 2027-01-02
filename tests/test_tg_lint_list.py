"""tg_lint.py `--list` 模式的单测：分块清单格式跳过 bold/digits/headline 长度检查，
lines 上限按块数缩放（5*块数+3），escape/cta 等规则照旧生效。不碰 test_tg_lint.py /
test_tg_lint_escape.py，走 subprocess 真跑脚本。
"""
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/tg_lint.py"
AWAITING = REPO / "skills/central-hub/scripts/hub_awaiting.py"
FIXTURE = REPO / "tests/fixtures/tasks.sample.json"
CTA = "👉 回「编号 \\+ 字」，如「3 A」"


def run(text, *args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=text,
                           capture_output=True, text=True, check=False)


def make_block(i, extra_lines=0):
    lines = [f"*\\#{i} 任务{i}*", "在做：核对内容", "等你定：怎么定", f"建议：选方案{i} → 回「方案{i}」"]
    lines += [f"多余内容第{n}行" for n in range(extra_lines)]
    return "\n".join(lines)


def make_message(n_blocks, extra_lines_per_block=0):
    blocks = [make_block(i, extra_lines_per_block) for i in range(1, n_blocks + 1)]
    return "\n\n".join(blocks) + "\n\n" + CTA


class TestBoldSkipped(unittest.TestCase):
    def test_many_bold_spans_not_flagged_in_list_mode(self):
        text = make_message(3)  # 3 个块头各一段粗体，天然 > 2
        self.assertIn("FAIL: bold", run(text).stdout)
        r = run(text, "--list")
        self.assertNotIn("bold", r.stdout)


class TestDigitsSkipped(unittest.TestCase):
    def test_many_digit_groups_not_flagged_in_list_mode(self):
        text = ("*\\#1 任务*\n进度 12，剩余 34，耗时 56，重试 78，端口 90\n\n" + CTA)
        self.assertIn("FAIL: digits", run(text).stdout)
        r = run(text, "--list")
        self.assertNotIn("digits", r.stdout)


class TestLinesScaledByBlockCount(unittest.TestCase):
    def test_four_normal_blocks_pass_lines(self):
        text = make_message(4)
        r = run(text, "--list")
        self.assertNotIn("FAIL: lines", r.stdout, r.stdout)

    def test_bodies_ballooning_far_beyond_block_budget_still_fails(self):
        # 块数不多，但每块塞了大量多余行——即使按 5*块数+3 缩放也兜不住，lines 仍须 FAIL
        text = make_message(3, extra_lines_per_block=10)
        r = run(text, "--list")
        self.assertIn("FAIL: lines", r.stdout, r.stdout)


class TestEscapeCtaStillEnforced(unittest.TestCase):
    def test_bare_reserved_char_still_fails_in_list_mode(self):
        text = "*\\#1 任务*\n加了+功能\n\n" + CTA
        r = run(text, "--list")
        self.assertIn("FAIL: escape", r.stdout, r.stdout)

    def test_missing_cta_still_fails_in_list_mode(self):
        text = make_block(1) + "\n\n" + make_block(2)  # 没有 👉
        r = run(text, "--list")
        self.assertIn("FAIL: cta", r.stdout, r.stdout)


class TestRealHubAwaitingOutput(unittest.TestCase):
    def test_hub_awaiting_output_passes_list_mode(self):
        out = subprocess.run([sys.executable, str(AWAITING), "--file", str(FIXTURE)],
                              capture_output=True, text=True, check=False)
        r = run(out.stdout, "--list")
        self.assertEqual(r.stdout.strip(), "PASS", r.stdout)


class TestPageSplitting(unittest.TestCase):
    """整份多页输出（页间独立一行 `---`）按页切开各自 lint，不再把裸 `-` 和跨页行数
    误判成一份的问题——真机报的「未转义保留字 - 共6处」正是这个假报。"""

    def test_two_normal_pages_pass(self):
        page1, page2 = make_message(2), make_message(2)
        text = page1 + "\n\n---\n\n" + page2
        r = run(text, "--list")
        self.assertEqual(r.stdout.strip(), "PASS", r.stdout)

    def test_one_page_over_budget_fails_with_section_number(self):
        good, bad = make_message(2), make_message(2, extra_lines_per_block=10)
        text = good + "\n\n---\n\n" + bad
        r = run(text, "--list")
        self.assertIn("FAIL: [第2段] lines", r.stdout, r.stdout)
        self.assertNotIn("[第1段]", r.stdout)

    def test_dash_separator_itself_not_flagged_as_escape(self):
        text = make_message(2) + "\n\n---\n\n" + make_message(2)
        r = run(text, "--list")
        self.assertNotIn("escape", r.stdout, r.stdout)

    def test_single_page_fail_message_format_unchanged(self):
        # 无 --- 分隔，单段输出的 FAIL 消息不带段号前缀，跟改动前一样
        text = "*\\#1 任务*\n加了+功能\n\n" + CTA
        r = run(text, "--list")
        self.assertIn("FAIL: escape", r.stdout, r.stdout)
        self.assertNotIn("[第", r.stdout)

    def test_five_awaiting_tasks_multi_page_output_passes_whole_blob(self):
        # ③ 的核心验收：≥5 个 awaiting 任务的整份多页输出直接喂 --list 必须 PASS
        import json
        import tempfile
        tasks = [{"id": i, "title": f"任务{i}", "state": "awaiting",
                  "awaiting": "等啥", "ask": "回啥"} for i in range(1, 6)]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.json"
            p.write_text(json.dumps({"next_id": 6, "tasks": tasks}), encoding="utf-8")
            out = subprocess.run([sys.executable, str(AWAITING), "--file", str(p)],
                                  capture_output=True, text=True, check=False)
        r = run(out.stdout, "--list")
        self.assertEqual(r.stdout.strip(), "PASS", r.stdout)


if __name__ == "__main__":
    unittest.main()
