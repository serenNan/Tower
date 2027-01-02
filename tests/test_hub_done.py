"""hub_done.py 的单测: 走 subprocess 真跑(它不在 tower_app 包内)。台账用本目录自建的
tests/fixtures/tasks.hub-done.json(只读引用 reports/*.md 样本，不依赖共享的 tasks.sample.json——
那份文件被另一个并行会话的测试持续改写，形状与本测试需要的不一致)。
状态判断/截断走 importlib 直接调函数；lint 通过性隔离 .local/tg-last.txt。"""
import atexit
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/hub/board/hub_done.py"
LINT = REPO / "skills/central-hub/scripts/tg_lint.py"
REPORTS = REPO / "tests/fixtures/reports"
FIXTURE_TASKS = REPO / "tests/fixtures/tasks.hub-done.json"


def _materialize_tasks():
    """夹具里 report 存仓库相对路径（不写本机绝对路径）；运行时按当前仓库根展开成临时台账。"""
    data = json.loads(FIXTURE_TASKS.read_text(encoding="utf-8"))
    for task in data["tasks"]:
        if task.get("report") and not os.path.isabs(task["report"]):
            task["report"] = str(REPO / task["report"])
    tmp = tempfile.TemporaryDirectory()
    atexit.register(tmp.cleanup)
    path = Path(tmp.name) / "tasks.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


TASKS_FILE = _materialize_tasks()
LAST_FILE = REPO / ".local" / "tg-last.txt"

sys.path.insert(0, str(SCRIPT.parent))

_spec = importlib.util.spec_from_file_location("hub_done", SCRIPT)
hub_done = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hub_done)


def run(task_id, tasks_file=TASKS_FILE, dry=True):
    env = dict(os.environ, TOWER_TASKS=str(tasks_file))
    # 子进程验证完整输出，sync单独mock测试，不能让样例触发真实herdr。
    runner = ("import sys; from unittest import mock; "
              "sys.path.insert(0, sys.argv[1]); import hub_done; "
              "sys.argv = sys.argv[1:]; "
              "mock.patch.object(hub_done, 'sync_before_read').start(); hub_done.main()")
    args = ["python3", "-c", runner, str(SCRIPT.parent), str(task_id), *(["--dry"] if dry else [])]
    return subprocess.run(args, capture_output=True, text=True, env=env, check=False)


def run_lint(text):
    return subprocess.run(["python3", str(LINT)], input=text, capture_output=True, text=True, check=False)


def body_of(stdout):
    """从完整输出里取正文段(首行标题和空行之后、下一个空行之前)。"""
    parts = stdout.split("\n\n")
    return parts[1] if len(parts) > 1 else ""


class TestCompleted(unittest.TestCase):
    def test_id1_headline_marks_done(self):
        r = run(1)
        self.assertEqual(r.returncode, 0, r.stderr)
        first = r.stdout.split("\n", 1)[0]
        self.assertTrue(first.startswith("*✅"), first)
        self.assertIn("\\#1", first)
        self.assertTrue(first.rstrip("*").endswith("完成"), first)


class TestPartial(unittest.TestCase):
    def test_id2_headline_marks_partial_and_asks_user(self):
        r = run(2)
        self.assertEqual(r.returncode, 0, r.stderr)
        first = r.stdout.split("\n", 1)[0]
        self.assertTrue(first.startswith("*🟡"), first)
        self.assertIn("要你定", r.stdout)


class TestFailed(unittest.TestCase):
    def test_id3_headline_marks_failed(self):
        r = run(3)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.split("\n", 1)[0].startswith("*❌"), r.stdout)


class TestNoTldrFallback(unittest.TestCase):
    def test_id4_falls_back_to_first_lines_without_crashing(self):
        r = run(4)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.strip())

    def test_id4_body_skips_markdown_headings(self):
        body = body_of(run(4).stdout)
        self.assertNotIn("#", body, body)
        self.assertFalse(body.lstrip().startswith("详情"), body)

    def test_extract_tldr_fallback_skips_heading_and_blank_lines(self):
        text = (REPORTS / "no-tldr.md").read_text(encoding="utf-8")
        lines = hub_done.extract_tldr(text)
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(l and not re.match(r"#{1,6}\s", l) for l in lines), lines)
        self.assertTrue(lines[0].startswith("天方部署验收清单"), lines)


class TestLongTldr(unittest.TestCase):
    def test_extract_tldr_caps_at_twelve_lines(self):
        text = (REPORTS / "long-tldr.md").read_text(encoding="utf-8")
        lines = hub_done.extract_tldr(text)
        self.assertEqual(len(lines), 12)
        self.assertTrue(any("第 12 行" in l for l in lines))
        self.assertFalse(any("第 13 行" in l for l in lines))

    def test_id5_long_tldr_runs_end_to_end(self):
        r = run(5)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.strip())


class TestNoResidueInBody(unittest.TestCase):
    """正文不许出「整句丢数字后留下的空洞量词」病句：不许出现「空格+量词/单位」这种挖空痕迹。"""
    # 只抓「量词前的空格不是紧跟数字/行内 code 收尾反引号」的挖空痕迹；
    # "3 个"、"`3` 个"（数字包了 code）都是正常内容，不算残句
    _RESIDUE_RX = re.compile(r"(?<![\d`])[ 　](个|票|张|件|条|处|项|次|号|台|份|端口|行)")

    def _assert_no_residue(self, task_id):
        body = body_of(run(task_id).stdout)
        m = self._RESIDUE_RX.search(body)
        self.assertIsNone(m, f"id={task_id} 正文疑似残句: {body!r}")

    def test_id1_body_has_no_residue(self):
        self._assert_no_residue(1)

    def test_id2_body_has_no_residue(self):
        self._assert_no_residue(2)

    def test_id3_body_has_no_residue(self):
        self._assert_no_residue(3)


class TestCommandFragmentsDiscarded(unittest.TestCase):
    """行内 code 脱壳留字后，命令行片段(python3 -m .../docker ... -d 这类)整句丢弃，不是挖空。
    短标识符(needs_human=1/review_notes/ONEYZZ6QKX000001)必须继续保留，不许被一起误杀。"""

    def test_id2_body_has_no_command_fragment(self):
        body = body_of(run(2).stdout)
        self.assertNotIn("unittest", body, body)
        self.assertNotIn("discover", body, body)

    def test_id2_body_is_not_fallback_after_dropping_command_sentence(self):
        body = body_of(run(2).stdout)
        self.assertNotEqual(body, hub_done.FALLBACK, body)

    def test_id4_body_has_no_docker_command_fragment(self):
        body = body_of(run(4).stdout)
        self.assertNotIn("docker", body, body)

    def test_id6_still_keeps_short_identifier_needs_human(self):
        # 正文/CTA 里的 _ 会按 MarkdownV2 转义成 needs\_human，这里用正则兼容转义与否
        out = run(6).stdout
        self.assertRegex(out, r"needs\\?_human", out)

    def test_has_techid_keeps_short_identifiers(self):
        for token in ("needs_human=1", "review_notes", "ONEYZZ6QKX000001", "demo-docs-tools"):
            self.assertFalse(hub_done.has_techid(token), token)

    def test_has_techid_flags_command_fragments(self):
        for cmd in ("python3 -m unittest discover -s tests -t .", "docker compose up -d",
                    "git status --short"):
            self.assertTrue(hub_done.has_techid(cmd), cmd)


class TestOneytaRealFixtureBugs(unittest.TestCase):
    """脱敏自真实任务 #18(fix-oneyzz6qkx.md)的回归用例：行内 code 脱壳留字 + CTA 遍历取句 + 👉 触发词扩容。
    CTA 先占数字团预算(它是给用户看的行动项)，正文可能因此让出「缺口」那句——这是设计内的取舍，
    不强求「缺口」一定留在正文，只强求：若它真留下了，必须完整含 needs_human，不能挖成空洞。"""

    def test_body_has_no_bold_markers_left(self):
        body = body_of(run(6).stdout)
        self.assertNotIn("*", body, body)

    def test_body_has_no_code_stripping_residue(self):
        """老毛病回归检查：反引号脱壳只许去壳留字，不许把内容删空留下「——的」「（）」这类洞。"""
        body = body_of(run(6).stdout)
        self.assertNotIn("—— 的", body, body)
        self.assertNotIn("（）", body, body)

    def test_body_keeps_needs_human_intact_if_it_keeps_that_sentence(self):
        body = body_of(run(6).stdout)
        if "缺口" in body:
            self.assertRegex(body, r"needs\\?_human", body)

    def test_id6_cta_is_ask_not_dont_bother(self):
        out = run(6).stdout
        self.assertIn("要你定", out, out)
        self.assertNotIn("不用你动", out, out)

    def test_id6_cta_is_not_the_generic_fallback(self):
        """CTA 遍历所有命中触发词的句子取第一个能过预算的，不许一遇到预算不够就直接兜底。"""
        out = run(6).stdout
        self.assertNotIn("有一处需要你确认，见报告", out, out)

    def test_id2_cta_is_a_real_sentence_not_fallback(self):
        """id=2 第一个命中「待确认」的行数字团曾经超预算被跳过；数字改包 code 躲开预算后，
        它自己就是干净整句，现在直接命中——不再退到后面找「财务对账员」那句，也不是兜底句。"""
        out = run(2).stdout
        self.assertIn("要你定", out, out)
        self.assertNotIn("有一处需要你确认，见报告", out, out)
        self.assertIn("待确认", out, out)


class TestBodyIsRealContent(unittest.TestCase):
    """数字预算按「加进去后总团数 ≤3 就留」判定：id=1/id=2 必须有可留的真实句，不许退化成兜底句。"""

    def test_id1_body_is_not_fallback(self):
        body = body_of(run(1).stdout)
        self.assertNotEqual(body, hub_done.FALLBACK, body)

    def test_id2_body_is_not_fallback(self):
        body = body_of(run(2).stdout)
        self.assertNotEqual(body, hub_done.FALLBACK, body)


class TestHeadlineNeverMutatesTitle(unittest.TestCase):
    """标题原样保留，一个字不许改写/截断/剥数字：过 lint 就整句放首行，过不了就整体挪进引用块。"""
    CASES = [
        (1, "邮编 270000003 方案"),          # 太长 → 挪进引用块
        (7, "编号 12345 短标题"),             # 太长 → 挪进引用块
        (18, "庚方失败票 ONEYZZ6QKX"),        # 真实缺陷场景：单号 token 含内嵌数字
        (12, "很长很长很长的标题带数字 9876543210 结尾还有字"),
        (99, "短标题"),                       # 够短 → 留在首行(验证 A 分支)
    ]

    def test_title_appears_verbatim_in_headline_or_quote(self):
        for task_id, title in self.CASES:
            first, quote_title = hub_done.build_headline("✅", task_id, title, "完成")
            if quote_title is None:
                self.assertIn(title, first, first)
            else:
                self.assertEqual(quote_title, title)

    def test_no_digit_token_is_a_partial_fragment_of_title(self):
        for task_id, title in self.CASES:
            first, quote_title = hub_done.build_headline("✅", task_id, title, "完成")
            title_digits = set(re.findall(r"\d+", title))
            if quote_title is None:
                surface = first.split(f"\\#{task_id}", 1)[1]  # 去掉 id 编号本身的数字，只看标题部分
            else:
                surface = quote_title
            for d in re.findall(r"\d+", surface):
                self.assertIn(d, title_digits, f"title={title!r} 出现非完整数字 {d!r}: {surface!r}")

    def test_id1_full_zip_code_appears_intact_in_output(self):
        out = run(1).stdout
        self.assertIn("270000003", out, out)

    def test_id6_ticket_token_appears_intact_not_split(self):
        """真实缺陷用例：ONEYZZ6QKX 曾被数字团规则砍成「6 QKX」，等于报错单号。"""
        out = run(6).stdout
        self.assertIn("ONEYZZ6QKX", out, out)
        self.assertNotIn("6 QKX", out, out)


class TestMissingReport(unittest.TestCase):
    def test_missing_report_file_errors_clearly(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing.md"
            tasks_file = Path(td) / "tasks.json"
            tasks_file.write_text(json.dumps({"next_id": 2, "tasks": [
                {"id": 1, "title": "缺报告任务", "report": str(missing), "state": "running"}
            ]}), encoding="utf-8")
            r = run(1, tasks_file=tasks_file)
            self.assertNotEqual(r.returncode, 0)
            self.assertTrue(r.stderr.strip())


class TestUnknownId(unittest.TestCase):
    def test_unknown_id_errors_clearly(self):
        r = run(999)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(r.stderr.strip())


class TestPassesLint(unittest.TestCase):
    """真跑 tg_lint.py 校验输出排版；隔离 tg-last.txt 避免撞真实去重状态。"""

    def setUp(self):
        self.backup = LAST_FILE.read_text(encoding="utf-8") if LAST_FILE.exists() else None
        if LAST_FILE.exists():
            LAST_FILE.unlink()

    def tearDown(self):
        if self.backup is None:
            if LAST_FILE.exists():
                LAST_FILE.unlink()
        else:
            LAST_FILE.write_text(self.backup, encoding="utf-8")

    def _assert_passes(self, task_id):
        out = run(task_id).stdout
        lint = run_lint(out)
        self.assertEqual(lint.stdout.strip(), "PASS", f"id={task_id}:\n{out}\n{lint.stdout}")
        self.assertEqual(lint.returncode, 0)

    def test_id1_output_passes_lint(self):
        self._assert_passes(1)

    def test_id2_output_passes_lint(self):
        self._assert_passes(2)

    def test_id3_output_passes_lint(self):
        self._assert_passes(3)

    def test_id6_output_passes_lint(self):
        self._assert_passes(6)

    def test_id7_output_passes_lint(self):
        self._assert_passes(7)


class TestManualAuditRealFixtureBugs(unittest.TestCase):
    """脱敏自真实任务 #21(manual-audit-skill.md)的回归用例：状态行不受12行截断影响 +
    正文取句优先级(首行主结论/结果词行优先) + CTA 必须是完整整句不许留半句。"""

    def test_status_line_found_beyond_the_twelve_line_cap(self):
        """manual-audit.md 的「状态: 完成」是第13行,已被 extract_tldr 的12行上限截掉，
        但 find_status 直接在 TL;DR 全文里找，不受这个截断影响。"""
        text = (REPORTS / "manual-audit.md").read_text(encoding="utf-8")
        self.assertEqual(hub_done.find_status(text), "完成")

    def test_id7_stderr_has_no_missing_status_warning(self):
        r = run(7)
        self.assertNotIn("未找到状态行", r.stderr, r.stderr)

    def test_id7_headline_marks_done_not_default_fallback_tone(self):
        first = run(7).stdout.split("\n", 1)[0]
        self.assertTrue(first.startswith("*✅"), first)

    def test_find_status_handles_full_width_and_extra_whitespace(self):
        text = "## TL;DR\n一句话。\n\n状态：  部分完成(缺 X)  \n\n## 详情\n"
        self.assertEqual(hub_done.find_status(text), "部分完成(缺 X)")

    def test_id7_cta_does_not_end_with_ellipsis_or_dangling_semicolon(self):
        cta_line = next(l for l in run(7).stdout.split("\n") if l.startswith("👉"))
        self.assertFalse(cta_line.endswith("…"), cta_line)
        self.assertFalse(cta_line.endswith("..."), cta_line)
        self.assertFalse(cta_line.rstrip().endswith("；"), cta_line)
        self.assertFalse(cta_line.rstrip().endswith("\\；"), cta_line)

    def test_id7_cta_is_not_the_generic_fallback(self):
        out = run(7).stdout
        self.assertNotIn("有一处需要你确认，见报告", out, out)

    def test_id7_body_is_not_fallback(self):
        body = body_of(run(7).stdout)
        self.assertNotEqual(body, hub_done.FALLBACK, body)

    def test_priority_moves_result_line_ahead_of_earlier_filler_lines(self):
        """合成用例(数字团全为0，budget 不构成干扰)：直接验证 build_message 的取句优先级——
        含结果词的行必须排到「原文顺序更靠前但无关」的填充句之前，不是照原文顺序取。"""
        tldr = ["主结论：项目已交付且全绿。", "无关填充句一。", "无关填充句二。", "测试结果：全绿。"]
        msg = hub_done.build_message(99, "合成标题", tldr, "完成", "/tmp/synthetic-x.md")
        body = msg.split("\n\n")[1]
        self.assertIn("主结论", body, body)
        self.assertIn("测试结果", body, body)
        self.assertNotIn("填充句", body, body)

    def test_id7_body_has_main_conclusion_and_error_warn_result(self):
        """调度台点名要的两句：数字包 code 躲开预算后，首行主结论 + ERROR/WARN 实跑结果都得留下。"""
        body = body_of(run(7).stdout)
        self.assertIn("已交付", body, body)
        self.assertIn("ERROR", body, body)
        self.assertIn("WARN", body, body)

    def test_id7_digits_in_body_and_cta_are_wrapped_in_inline_code(self):
        out = run(7).stdout
        self.assertIn("`7`", out, out)
        self.assertIn("`6`", out, out)

    def test_id6_ics2_stays_intact_not_split_into_code(self):
        """ICS2 是标识符,里面的 2 不该被单独包 code 切开——不能出现 ICS`2` 这种切碎形式。"""
        out = run(6).stdout
        self.assertIn("ICS2", out, out)
        self.assertNotIn("ICS`", out, out)

    def test_id6_needs_human_equals_one_stays_intact(self):
        """needs_human=1 是标识符,等号后的 1 不该被单独包 code 切开。"""
        out = run(6).stdout
        self.assertRegex(out, r"needs\\?_human\\?=1", out)
        self.assertNotIn("`1`", out, out)

    def test_wrap_boundary_examples(self):
        """直接测 escape_wrap 的边界判断：标识符内数字原样不切，独立数字团照包。"""
        self.assertEqual(hub_done.escape_wrap("ICS2 申报"), "ICS2 申报")
        self.assertEqual(hub_done.escape_wrap("needs_human=1"), "needs\\_human\\=1")
        self.assertEqual(hub_done.escape_wrap("ONEYZZ6QKX000001"), "ONEYZZ6QKX000001")
        self.assertEqual(hub_done.escape_wrap("RZ-LSH-01"), "RZ\\-LSH\\-01")
        self.assertEqual(hub_done.escape_wrap("共 3 个"), "共 `3` 个")
        self.assertEqual(hub_done.escape_wrap("ERROR 7"), "ERROR `7`")
        self.assertEqual(hub_done.escape_wrap("占比 72.7%"), "占比 `72.7%`")

    def test_wrap_number_with_unit_suffix_is_one_whole_code_span(self):
        """0.03s 这类「数字+单位字母」要整体进一个 code，不许切成 `0`\\.03s 这种丑形状。"""
        self.assertEqual(hub_done.escape_wrap("0.03s"), "`0.03s`")

    def test_wrap_never_splits_ticket_number_identifier(self):
        """加了单位后缀识别后，ONEYZZ6QKX000001 这类纯标识符仍不许被误切进 code。"""
        self.assertEqual(hub_done.escape_wrap("ONEYZZ6QKX000001"), "ONEYZZ6QKX000001")

    def test_headline_never_contains_backtick(self):
        """lint 规则 7 禁止首行出现反引号：数字包 code 这套只能用在正文/CTA，首行必须维持原逻辑。"""
        for task_id in (1, 2, 3, 4, 6, 7):
            first = run(task_id).stdout.split("\n", 1)[0]
            self.assertNotIn("`", first, first)


class TestSyncsBeforeRead(unittest.TestCase):
    """对账时机：main() 读台账前先调 tasks.py sync（mock 掉 subprocess.run,不碰真实台账）。"""

    def test_main_calls_tasks_sync_before_reading(self):
        with mock.patch.object(hub_done.subprocess, "run") as mock_run, \
             mock.patch.object(hub_done.sys, "argv", ["hub_done.py", "1", "--dry"]), \
             mock.patch.dict(os.environ, {"TOWER_TASKS": str(TASKS_FILE)}):
            mock_run.return_value = subprocess.CompletedProcess([], 0, "", "")
            hub_done.main()
        mock_run.assert_called_once()
        self.assertIn("sync", mock_run.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
