"""tg_lint.py 的单测: 走 subprocess 真跑脚本(它不在 tower_app 包内)，覆盖七条规则、
可见区切分、--status 放宽、stdin/文件两种输入、tg-last.txt 缺失不报错。"""
import os
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/tg_lint.py"
LAST = REPO / ".local" / "tg-last.txt"

# 满足全部七条规则的基线消息：各规则的「PASS 用例」共用它。
PASS_MSG = "✅ *完成了*\n\n功能已上线，一切正常。\n\n👉 不用你管，继续跑"


def run(text, *args):
    import subprocess
    return subprocess.run(["python3", str(SCRIPT), *args], input=text,
                           capture_output=True, text=True, check=False)


def run_file(path, *args):
    import subprocess
    return subprocess.run(["python3", str(SCRIPT), str(path), *args],
                           capture_output=True, text=True, check=False)


class DupIsolated(unittest.TestCase):
    """碰 tg-last.txt 的用例都继承这个: 先备份/清空，跑完复原，不污染真实去重状态。"""

    def setUp(self):
        self.backup = LAST.read_text(encoding="utf-8") if LAST.exists() else None
        if LAST.exists():
            LAST.unlink()

    def tearDown(self):
        if self.backup is None:
            if LAST.exists(): LAST.unlink()
        else:
            LAST.write_text(self.backup, encoding="utf-8")


class TestBaseline(DupIsolated):
    def test_compliant_message_passes(self):
        r = run(PASS_MSG)
        self.assertEqual(r.stdout.strip(), "PASS")
        self.assertEqual(r.returncode, 0)


class TestLinesRule(DupIsolated):
    def test_fail_over_six_visible_lines(self):
        text = "✅ *完成了*\n\nA\nB\nC\nD\nE\n\n👉 不用你管，继续跑"
        r = run(text)
        self.assertIn("FAIL: lines", r.stdout)
        self.assertEqual(r.returncode, 1)

    def test_pass_within_six(self):
        self.assertEqual(run(PASS_MSG).returncode, 0)


class TestDigitsRule(DupIsolated):
    def test_fail_over_three_digit_groups(self):
        text = "✅ *完成了*\n\n进度 12，剩余 34，耗时 56，重试 78。\n\n👉 不用你管，继续跑"
        r = run(text)
        self.assertIn("FAIL: digits", r.stdout)

    def test_pass_within_three(self):
        self.assertEqual(run(PASS_MSG).returncode, 0)


class TestBoldRule(DupIsolated):
    def test_fail_over_two_bold_spans(self):
        text = "*完成了* *还好* *继续*\n\n👉 不用你管，继续跑"
        r = run(text)
        self.assertIn("FAIL: bold", r.stdout)

    def test_pass_within_two(self):
        self.assertEqual(run(PASS_MSG).returncode, 0)


class TestCtaRule(DupIsolated):
    def test_fail_missing_arrow(self):
        text = "✅ *完成了*\n\n功能已上线，一切正常。"
        r = run(text)
        self.assertIn("FAIL: cta", r.stdout)

    def test_pass_with_arrow(self):
        self.assertEqual(run(PASS_MSG).returncode, 0)


class TestTechidsRule(DupIsolated):
    def test_fail_absolute_path_in_visible_region(self):
        text = "✅ *完成了*\n\n改的是 /Users/you/app.py 那个文件。\n\n👉 不用你管，继续跑"
        r = run(text)
        self.assertIn("FAIL: techids", r.stdout)

    def test_fail_sha_even_inside_inline_code(self):
        text = "✅ *完成了*\n\n合到了 `5eb674d8` 这个 commit。\n\n👉 不用你管，继续跑"
        r = run(text)
        self.assertIn("FAIL: techids", r.stdout)

    def test_pass_without_techids(self):
        self.assertEqual(run(PASS_MSG).returncode, 0)


class TestHeadlineRule(DupIsolated):
    def test_fail_too_long(self):
        text = "✅ *这是一句超过十五个字的很长很长的结论文本*\n\n内容。\n\n👉 不用你管"
        r = run(text)
        self.assertIn("FAIL: headline", r.stdout)

    def test_fail_backtick_in_first_line(self):
        text = "✅ *完成 `了`*\n\n内容。\n\n👉 不用你管"
        r = run(text)
        self.assertIn("FAIL: headline", r.stdout)

    def test_pass_short_and_clean(self):
        self.assertEqual(run(PASS_MSG).returncode, 0)


class TestDupRule(DupIsolated):
    def test_missing_last_file_does_not_error(self):
        r = run(PASS_MSG)
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("dup", r.stdout)

    def test_similar_to_last_fails(self):
        LAST.write_text(PASS_MSG, encoding="utf-8")
        r = run(PASS_MSG)
        self.assertIn("FAIL: dup", r.stdout)


class TestVisibleRegionSplit(DupIsolated):
    def test_quote_block_excluded_from_digits_and_techids(self):
        text = ("✅ *完成了*\n\n功能已上线，一切正常。\n\n👉 不用你管，继续跑\n\n"
                "> commit 270000001abcdef 在 /Users/x 端口 :8080 共 999999 个")
        r = run(text)
        self.assertEqual(r.stdout.strip(), "PASS", r.stdout)

    def test_italic_context_line_excluded_from_line_count(self):
        text = PASS_MSG + "\n\n_上下文已用 24%_"
        r = run(text)
        self.assertEqual(r.stdout.strip(), "PASS", r.stdout)

    def test_italic_line_after_quote_block_does_not_add_blank_line(self):
        # 满 7 行结构 + 引用块 + ctx 斜体行：斜体行连同上方空行都不计(SKILL.md:88)
        text = ("🔴 *部署卡住，线上没事*\n\n三家都没换新版。\n新代码起不来，先别部。\n\n"
                "👉 *要你定：* 1 放行 / 2 兜底。回数字我去改。\n\n"
                "> `extract_eml.py` 读 `docs/` 里的配置，三家仍跑 `5eb674d8`\n\n"
                "_上下文已用 21%_")
        r = run(text)
        self.assertEqual(r.stdout.strip(), "PASS", r.stdout)

    def test_folded_quote_block_counts_as_one_line_content_unchecked(self):
        # **>...|| 折叠块含 sha/路径/端口/多个数字，只占 1 可见行且内容不进检查
        text = ("✅ *完成了*\n\nA\nB\n\n👉 不用你管，继续跑\n\n"
                "**>commit 270000001abcdef 在 /Users/x 端口 :8080 共 999999 个||")
        r = run(text)
        self.assertEqual(r.stdout.strip(), "PASS", r.stdout)

    def test_multiline_quote_block_counts_as_one_line(self):
        # 3 行 `>` 引用只占 1 可见行；若按 3 行算，总数会超限变 FAIL
        text = "✅ *完成了*\n\nA\nB\n\n👉 不用你管，继续跑\n\n> q1\n> q2\n> q3"
        r = run(text)
        self.assertEqual(r.stdout.strip(), "PASS", r.stdout)

    def test_blank_lines_count_toward_limit(self):
        # 首行/正文/落点间共 4 个空行，含空行计数下总数超限
        text = "✅ *完成了*\n\nA\n\nB\n\nC\n\n👉 不用你管，继续跑"
        r = run(text)
        self.assertIn("FAIL: lines", r.stdout)


class TestSevenLineStructure(DupIsolated):
    def test_seven_lines_with_quote_block_passes(self):
        # 首行/空/正文2行/空/👉/引用块 = 7 行，含空行、引用块占 1 行
        text = "✅ *完成了*\n\nA\nB\n\n👉 不用你管，继续跑\n\n> 明细"
        self.assertEqual(run(text).returncode, 0)

    def test_eight_lines_with_extra_body_line_fails(self):
        text = "✅ *完成了*\n\nA\nB\nC\n\n👉 不用你管，继续跑\n\n> 明细"
        r = run(text)
        self.assertIn("FAIL: lines — 可见行数 8 > 7", r.stdout)


class TestStatusMode(DupIsolated):
    def test_status_flag_relaxes_limit_to_eight(self):
        text = "📋 *状态清单*\n\n第一条\n第二条\n第三条\n第四条\n\n👉 不用你管，继续跑"
        self.assertIn("FAIL: lines", run(text).stdout)
        self.assertEqual(run(text, "--status").returncode, 0)


class TestInputModes(DupIsolated):
    def test_reads_from_stdin(self):
        self.assertEqual(run(PASS_MSG).stdout.strip(), "PASS")

    def test_reads_from_file_argument(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(PASS_MSG)
            path = f.name
        try:
            self.assertEqual(run_file(path).stdout.strip(), "PASS")
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
