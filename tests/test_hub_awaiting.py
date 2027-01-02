"""hub_awaiting.py 的单测：走 subprocess 真跑，并联动 tg_lint.py --list 做端到端排版校验。"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/hub_awaiting.py"
LINT = REPO / "skills/central-hub/scripts/tg_lint.py"
FIXTURE = REPO / "tests/fixtures/tasks.sample.json"


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args],
                           capture_output=True, text=True, check=False)


sys.path.insert(0, str(SCRIPT.parent))
import hub_awaiting  # noqa: E402  旧名字导入得到的就是插件里那份


def lint(text):
    """跑 tg_lint --list，返回 (是否 PASS 或仅有 dup 一条, 原始 stdout)。
    dup 规则依赖会话累积的 .local/tg-last.txt，与本脚本排版正确性无关，排除后再判定。"""
    r = subprocess.run([sys.executable, str(LINT), "--list"],
                        input=text, capture_output=True, text=True)
    fails = [ln for ln in r.stdout.splitlines() if ln.startswith("FAIL:") and "dup —" not in ln]
    return not fails, r.stdout


def blocks_of(text):
    """按分块格式的双空行切分，取出块头形如 `<emoji> *\\#<id> ...*` 的块（排除 CTA / --- 分隔行）。"""
    return [c for c in text.split("\n\n") if re.match(r"^\S+ \*\\#", c)]


def block_for(text, task_id):
    return next(c for c in blocks_of(text) if re.match(rf"^\S+ \*\\#{task_id} ", c))


class TestNoAwaiting(unittest.TestCase):
    def test_zero_items(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.json"
            p.write_text(json.dumps({"next_id": 1, "tasks": []}), encoding="utf-8")
            out = run("--file", str(p))
            self.assertEqual(out.returncode, 0)
            self.assertEqual(out.stdout, f"*没有等你的*\n\n👉 回「编号 \\+ 字」，如「3 A」\n")


class TestFixture(unittest.TestCase):
    def test_three_blocks(self):
        out = run("--file", str(FIXTURE))
        self.assertEqual(out.returncode, 0)
        self.assertEqual(len(blocks_of(out.stdout)), 3)
        self.assertIn("*\\#1 ", out.stdout)
        self.assertIn("*\\#3 ", out.stdout)
        self.assertIn("*\\#7 ", out.stdout)
        self.assertTrue(out.stdout.startswith("🔴 *\\#1 "))

    def test_special_chars_escaped(self):
        out = run("--file", str(FIXTURE))
        self.assertIn(r"v2\.1", out.stdout)
        self.assertIn(r"\(庚方\)", out.stdout)
        self.assertIn(r"\- 回填", out.stdout)

    def test_full_fields_exact_block(self):
        out = run("--file", str(FIXTURE))
        expected = ("🟢 *\\#3 天方报关单核对*\n"
                    "`在做` 核对报关单口岸字段\n"
                    "`等你定` 口岸选哪个\n"
                    "*建议 选宁波，风险最低 → 回「口岸代码」*")
        self.assertEqual(block_for(out.stdout, 3), expected)

    def test_missing_brief_omits_brief_line(self):
        out = run("--file", str(FIXTURE))
        block = block_for(out.stdout, 7)
        self.assertNotIn("`在做`", block)
        self.assertIn("*建议 按上次排班顺延一周 → 回「确认时间」*", block)

    def test_missing_advice_degrades_to_ask_only(self):
        out = run("--file", str(FIXTURE))
        block = block_for(out.stdout, 1)
        self.assertNotIn("建议", block)
        self.assertIn("*回「对/不对」*", block)

    def test_end_to_end_lint(self):
        out = run("--file", str(FIXTURE))
        ok, raw = lint(out.stdout)
        self.assertTrue(ok, raw)


class TestPagination(unittest.TestCase):
    def test_five_items_paginate_into_two_pages_each_with_cta(self):
        tasks = [{"id": i, "title": f"任务{i}", "state": "awaiting",
                  "awaiting": "等啥", "ask": "回啥"} for i in range(1, 6)]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.json"
            p.write_text(json.dumps({"next_id": 6, "tasks": tasks}), encoding="utf-8")
            out = run("--file", str(p))
            self.assertEqual(out.returncode, 0)
            self.assertEqual(out.stdout.count("\n\n---\n\n"), 1)
            first, second = out.stdout.split("\n\n---\n\n")
            self.assertEqual(len(blocks_of(first)), 4)
            self.assertEqual(len(blocks_of(second)), 1)
            for part in (first, second):
                self.assertIn("👉", part)
                ok, raw = lint(part)
                self.assertTrue(ok, raw)


class TestEscaping(unittest.TestCase):
    """可见区(排除 `>` 引用块行、行内 code span、成对合法标记 `*..*`/`_.._`)里的
    MarkdownV2 保留字必须都已被 `\\` 转义——今天的线上 400 就是 CTA 里裸 `+` 漏转义。"""
    RESERVED = set(r"_*[]()~`>#+-=|{}.!")

    def unescaped_reserved_chars(self, text):
        bad = []
        for ln in text.split("\n"):
            if ln.startswith(">"):
                continue
            ln = re.sub(r"`[^`]*`", "", ln)
            ln = re.sub(r"\*[^*]+\*", "", ln)
            ln = re.sub(r"_[^_]+_", "", ln)
            i = 0
            while i < len(ln):
                if ln[i] == "\\":
                    i += 2
                    continue
                if ln[i] in self.RESERVED:
                    bad.append(ln[i])
                i += 1
        return bad

    def test_cta_and_fixture_output_fully_escaped(self):
        out = run("--file", str(FIXTURE))
        self.assertEqual(self.unescaped_reserved_chars(out.stdout), [])

    def test_zero_items_output_fully_escaped(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.json"
            p.write_text(json.dumps({"next_id": 1, "tasks": []}), encoding="utf-8")
            out = run("--file", str(p))
            self.assertEqual(self.unescaped_reserved_chars(out.stdout), [])


class TestMissingFile(unittest.TestCase):
    def test_missing_file_errors(self):
        out = run("--file", "/no/such/tasks.json")
        self.assertEqual(out.returncode, 2)
        self.assertTrue(out.stderr.strip())


def _render_one(**task_kw):
    """单任务临时台账，跑脚本拿渲染结果的 stdout。"""
    task = {"id": 1, "title": "T", "state": "awaiting", "awaiting": "定啥", "ask": "回啥", **task_kw}
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "t.json"
        p.write_text(json.dumps({"next_id": 2, "tasks": [task]}), encoding="utf-8")
        return run("--file", str(p)).stdout


class TestKindEmoji(unittest.TestCase):
    """kind 决定块首 emoji：code/decide/commit/defer → 🔴/🟡/🟢/⚪；
    缺省或不认识的值一律落 decide 的 🟡。"""

    def test_four_kinds_map_to_correct_emoji(self):
        for kind, emoji in (("code", "🔴"), ("decide", "🟡"), ("commit", "🟢"), ("defer", "⚪")):
            out = _render_one(kind=kind)
            self.assertTrue(out.startswith(f"{emoji} *\\#1 "), (kind, out))

    def test_missing_kind_defaults_to_yellow(self):
        self.assertTrue(_render_one().startswith("🟡 *\\#1 "))

    def test_unknown_kind_value_defaults_to_yellow(self):
        self.assertTrue(_render_one(kind="不认识的值").startswith("🟡 *\\#1 "))


class TestFieldFormatting(unittest.TestCase):
    """字段名是灰底 code span 且不带冒号；第三行（建议/回）整行被 `*` 包裹。"""

    def test_field_labels_are_code_spans_without_colon(self):
        block = block_for(run("--file", str(FIXTURE)).stdout, 3)
        self.assertIn("`在做` 核对报关单口岸字段", block)
        self.assertIn("`等你定` 口岸选哪个", block)
        self.assertNotIn("在做：", block)
        self.assertNotIn("等你定：", block)

    def test_third_line_wrapped_in_bold(self):
        block = block_for(run("--file", str(FIXTURE)).stdout, 3)
        third_line = block.split("\n")[3]
        self.assertTrue(third_line.startswith("*") and third_line.endswith("*"), third_line)
        self.assertIn("建议 ", third_line)
        self.assertNotIn("建议：", third_line)


class TestFieldEscaping(unittest.TestCase):
    """brief/advice/awaiting/title 各含 MarkdownV2 保留字时都必须经 md2() 转义。
    第 0 步取证已证实这条链路本来就是对的，这里补测试钉死行为，防回归。"""

    SPECIAL = "a-b.c(d)e#f"
    ESCAPED = r"a\-b\.c\(d\)e\#f"

    def test_brief_escaped(self):
        out = _render_one(brief=self.SPECIAL, advice="", ask="")
        self.assertIn(f"`在做` {self.ESCAPED}", out)

    def test_advice_escaped(self):
        out = _render_one(brief="", advice=self.SPECIAL, ask="")
        self.assertIn(self.ESCAPED, out)

    def test_awaiting_escaped(self):
        out = _render_one(brief="", advice="", ask="", awaiting=self.SPECIAL)
        self.assertIn(f"`等你定` {self.ESCAPED}", out)

    def test_title_escaped(self):
        out = _render_one(title=self.SPECIAL, brief="", advice="", ask="")
        self.assertIn(self.ESCAPED, out)


class TestAskContract(unittest.TestCase):
    """ask 只存裸字，脚本负责套「回「」」；已带壳的旧数据（以「回」开头）原样透传，不重套。"""

    def test_bare_ask_gets_wrapped(self):
        out = _render_one(ask="1 修", advice="")
        self.assertIn("*回「1 修」*", out)

    def test_already_wrapped_ask_not_double_wrapped(self):
        out = _render_one(ask="回「1 修」", advice="")
        self.assertIn("*回「1 修」*", out)
        self.assertNotIn("回「回「1 修」」", out)

    def test_ask_starting_with_hui_not_rewrapped(self):
        out = _render_one(ask="回 A 或 C", advice="")
        self.assertIn("*回 A 或 C*", out)
        self.assertNotIn("回「回 A 或 C」", out)

    def test_already_wrapped_ask_with_reserved_chars_gets_escaped(self):
        out = _render_one(ask="回「修 runner.py (v2)」", advice="")
        self.assertIn(r"runner\.py \(v2\)", out)
        self.assertNotIn("「回「", out)
        self.assertNotIn("」」", out)


class TestSyncsBeforeRead(unittest.TestCase):
    """对账时机：main() 读台账前先调 tasks.py sync（mock 掉 subprocess.run,不碰真实台账）。"""

    def test_main_calls_tasks_sync_before_reading(self):
        with mock.patch.object(hub_awaiting.subprocess, "run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess([], 0, "", "")
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "t.json"
                p.write_text(json.dumps({"next_id": 1, "tasks": []}), encoding="utf-8")
                hub_awaiting.main(["--file", str(p)])
        mock_run.assert_called_once()
        self.assertIn("sync", mock_run.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
