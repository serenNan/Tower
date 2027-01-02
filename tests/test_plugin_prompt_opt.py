"""test_plugin_prompt_opt.py — 指令润色插件（自动三层文档 + 项目背景 + 统一小模型 + 一键撤销）单测。"""
import http.client
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "skills/central-hub/scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

from tower_plugins.prompt_opt import context, handoff, heard, hooks, llm, rules, web
from tower_plugins.sidechat import llm as sidechat_llm


class FakeHandler:
    def __init__(self, body):
        self._body = body
        self.reply_args = None

    def _json(self, limit):
        return self._body

    def reply(self, code, body, ctype):
        self.reply_args = (code, json.loads(body), ctype)
        return self.reply_args


class TestRules(unittest.TestCase):
    def test_builtin_default_loads_without_local_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_DIR": str(Path(tmp) / "missing")}):
                text, sources = rules.load({"repo_name": "DemoApp"})
        self.assertIn("通用指令润色规则", text)
        self.assertEqual(sources, ["通用规则"])

    def test_layered_docs_match_category_and_project_case_insensitive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "global.md").write_text("个人习惯：保持简明", encoding="utf-8")
            (root / "work.md").write_text("工作分类：明确回滚点", encoding="utf-8")
            (root / "personal.md").write_text("个人分类：不该命中", encoding="utf-8")
            (root / "projects").mkdir()
            (root / "projects" / "demoapp.md").write_text("DemoApp 是示例业务系统", encoding="utf-8")
            (root / "projects" / "alpha-corp.md").write_text("AlphaCorp 术语表", encoding="utf-8")
            with mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_DIR": str(root)}):
                text, sources = rules.load({
                    "cat": "work",
                    "repo_name": "DemoApp",
                    "company": "Alpha-Corp",
                })
        self.assertIn("个人习惯：保持简明", text)
        self.assertIn("工作分类：明确回滚点", text)
        self.assertNotIn("个人分类：不该命中", text)
        self.assertIn("DemoApp 是示例业务系统", text)
        self.assertIn("AlphaCorp 术语表", text)
        self.assertEqual(
            sources,
            ["通用规则", "个人通用规则", "工作分类规则", "项目规则(demoapp)", "项目规则(alpha-corp)"],
        )

    def test_company_names_follow_local_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "companies.md"
            ledger.write_text("# 说明 | 不算公司\n甲木 | 黄 | 等客户\n通用 | 绿 | 其他\n没有竖线的行\n甲木 | 绿 | 重复\n乙水 |\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_DIR": str(root / "prompt-opt")}):
                text, sources = rules.load({"cat": "personal"})
                self.assertEqual(rules.company_names(), ["甲木", "乙水"])
                ledger.write_text(ledger.read_text(encoding="utf-8") + "丙火 | 绿 |\n", encoding="utf-8")
                again, _ = rules.load({})
                ledger.unlink()
                without, no_sources = rules.load({})
        self.assertIn("甲木、乙水。", text)
        self.assertIn("整个词照留", text)
        self.assertEqual(sources, ["通用规则", "对接公司名单"])
        self.assertIn("甲木、乙水、丙火。", again)
        self.assertNotIn("{names}", text + without)
        self.assertEqual(no_sources, ["通用规则"])

    def test_company_ledger_odd_formats_and_long_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "companies.md"
            with mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_DIR": str(root / "prompt-opt")}):
                ledger.write_text("\ufeff# 说明 | 不算公司\n甲木｜黄｜等客户\n" + "长" * 21 + " | 绿\n", encoding="utf-8")
                self.assertEqual(rules.company_names(), ["甲木"])
                ledger.write_text("".join(f"{i:02d}" + "号" * 18 + " | 绿\n" for i in range(90)), encoding="utf-8")
                names = rules.company_names()
                text, _ = rules.load({})
        self.assertEqual(len(names), rules.MAX_COMPANIES)
        self.assertIn(names[-1], text)
        self.assertIn(rules.COMPANY_RULES.read_text(encoding="utf-8").strip().splitlines()[-1], text)

    def test_path_traversal_candidates_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "secret.md").write_text("TOP_SECRET", encoding="utf-8")
            (root / "projects").mkdir()
            with mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_DIR": str(root)}):
                text, sources = rules.load({
                    "repo_name": "../secret",
                    "company": "../../etc/passwd",
                    "group": "sub/dir",
                })
        self.assertNotIn("TOP_SECRET", text)
        self.assertEqual(sources, ["通用规则"])


class TestContext(unittest.TestCase):
    def _turns(self, rows):
        with mock.patch.object(context.sess, "transcript_path", return_value="/fake/t.jsonl"), mock.patch.object(context.sess, "messages", return_value=rows):
            return context._recent_turns({"id": "w1:p9"})

    def test_recent_turns_keep_newest_when_full(self):
        text = self._turns([("ai", n, f"第{n}条" + "字" * 440) for n in range(1, 7)])
        self.assertIn("第6条", text)
        self.assertNotIn("第1条", text)
        self.assertLess(text.index("第5条"), text.index("第6条"))
        self.assertLessEqual(len(text), context.MAX_TURNS_CHARS)

    def test_long_reply_keeps_its_ending(self):
        text = self._turns([("ai", 1, "结论在前" + "字" * 900 + "你拍：引用按钮放左还是右")])
        self.assertIn("结论在前", text)
        self.assertIn("引用按钮放左还是右", text)
        self.assertEqual(self._turns([]), "")

    def test_collect_resolves_worktree_and_leaves_out_repo_docs(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "SampleProj"
            wt = repo / ".local" / "worktrees" / "feat-demo"
            wt.mkdir(parents=True)
            (repo / "AGENTS.md").write_text("# SampleProj\nPython + 原生 JS 应用", encoding="utf-8")
            pane = {
                "id": "w1:p9",
                "cwd": str(wt),
                "agent": "claude",
                "cat": "personal",
                "hub": "个人总管",
                "company": "SampleProj",
                "name": "#1 示例会话",
            }
            with (
                mock.patch.object(context.sess, "sessions", return_value=[("SampleProj", [pane])]),
                mock.patch.object(context.sess, "transcript_path", return_value="/fake/t.jsonl"),
                mock.patch.object(
                    context.sess,
                    "messages",
                    return_value=[("me", 1, "刚才那个按钮有点挤"), ("ai", 2, "输入框右侧按钮间距 2px")],
                ),
            ):
                got = context.collect("w1:p9")
        self.assertEqual(got["meta"]["repo_name"], "SampleProj")
        self.assertNotIn("Python + 原生 JS 应用", got["context_text"])
        self.assertEqual(got["meta"]["sessions"], ["#1 示例会话"])
        self.assertIn("刚才那个按钮有点挤", got["context_text"])
        self.assertEqual(got["sources"], ["项目名(SampleProj)", "近期对话"])

    def test_collect_missing_pane_is_empty(self):
        with mock.patch.object(context.sess, "sessions", return_value=[]):
            got = context.collect("w1:missing")
        self.assertEqual(got, {"meta": {}, "context_text": "", "sources": []})


@unittest.skipIf(heard._sounds() is None, "系统不带汉字转拼音")
class TestHeardHints(unittest.TestCase):
    def test_lists_words_that_sound_like_names_in_dialogue(self):
        self.assertEqual(heard.near("那个音乐按钮点了没反应", "[助手] 出现「引用」按钮"), [("音乐", "引用")])
        self.assertEqual(heard.near("跟健康管教说一声", "", ["健康管家", "#2 English"]), [("健康管教", "健康管家")])
        self.assertEqual(heard.near("毕业轮文写到哪了", "", ["毕业论文"]), [("毕业轮文", "毕业论文")])

    def test_says_nothing_when_name_is_already_there_or_far(self):
        self.assertEqual(heard.near("引用按钮点了没反应", "「引用」按钮"), [])
        self.assertEqual(heard.near("今天天气怎么样", "「引用」按钮", ["健康管家"]), [])
        self.assertEqual(heard.near("成员名单发我", "", ["诚远"]), [])      # 两个字的会话名太容易撞，不列
        self.assertEqual(heard.near("跟记账管家说一声", "", ["记账管家", "健康管家"]), [])      # 说的就是名单里的另一个

    def test_hints_never_order_a_swap(self):
        """「音乐」和「引用」只能提醒，换不换看句子；「应用」是常用词，本身就对，连提醒都不给。"""
        self.assertIn("读音对照：（没有）", heard.section("应用打不开了", "「引用」按钮"))
        text = heard.section("音乐打不开了", "「引用」按钮")
        self.assertIn("读音对照：「音乐」读音像「引用」", text)
        self.assertNotIn("必须", text)
        self.assertNotIn("{", text)

    def test_hints_capped_and_survive_missing_voice_plugin(self):
        many = "".join(f"「{a}{b}」" for a in "银音阴因引" for b in "乐月越阅")
        self.assertEqual(len(heard.near("那个饮用", many)), heard.MAX_HINTS)
        with mock.patch.object(heard, "_sounds", return_value=None):
            self.assertEqual(heard.near("音乐", "「引用」"), [])
            self.assertIn("语音听写来的", heard.section("音乐按钮", "「引用」按钮"))


class TestVoiceOnly(unittest.TestCase):
    def _rules(self, **kw):
        ctx = {"meta": {"pane": "w1:p1", "sessions": ["#3 健康管家", "#3 健康管家"]}, "context_text": "[助手] 「引用」按钮", "sources": []}
        with (
            mock.patch.object(context, "collect", return_value=ctx),
            mock.patch.object(rules, "load", return_value=("通用", ["通用规则"])),
            mock.patch.object(llm, "optimize", return_value=("改好", "m", "off")) as opt,
        ):
            got = hooks.optimize("w1:p1", "那个音乐按钮点了没反应", **kw)
        return opt.call_args.kwargs["rules_text"], got["sources"]

    def test_forwarded_voice_gets_correction_section_and_typed_does_not(self):
        text, sources = self._rules()
        self.assertTrue(text.startswith("通用\n\n这句是语音听写来的"))
        self.assertIn("会话名：健康管家\n", text)
        self.assertNotIn("{sessions}", text)
        self.assertEqual(sources, ["通用规则", "语音纠错"])
        self.assertEqual(self._rules(voice=False), ("通用", ["通用规则"]))

    def test_swapped_session_name_falls_back_to_original(self):
        sessions = ["#2 记账管家", "#3 健康管家"]
        for said, out, bad in (("跟记账管家说今天不练了", "跟健康管家说，今天不练了。", True), ("跟记账管家说今天不练了", "跟记账管家说，今天不练了。", False),
                               ("跟健康管家不对记账管家说一声", "跟记账管家说一声。", False), ("跟健康管教说一声", "跟健康管家说一声。", False)):
            ctx = {"meta": {"pane": "w1:p1", "sessions": sessions}, "context_text": "", "sources": []}
            with (self.subTest(out=out), mock.patch.object(context, "collect", return_value=ctx), mock.patch.object(rules, "load", return_value=("通用", [])),
                  mock.patch.object(llm, "optimize", return_value=(out, "m", "off")), mock.patch.object(llm, "_log") as log):
                self.assertEqual(hooks.optimize("w1:p1", said) is None, bad)
                self.assertEqual(log.called, bad)
                self.assertNotIn(said, str(log.call_args))

    def test_leaving_the_page_is_typed_not_voice(self):
        job = {"id": "r" * 12, "pane": "w1:p1", "draft": "草稿", "template": handoff.MARK, "files": [], "identity": "i"}
        with mock.patch.object(handoff.hooks, "optimize", return_value=None) as opt, mock.patch.object(handoff, "_find", side_effect=RuntimeError), mock.patch.object(llm, "_log"):
            handoff.run(job)
        self.assertIs(opt.call_args.kwargs["voice"], False)


class TestPolishExam(unittest.TestCase):
    """考题本身要能用；真考要问模型，跑 tests/tools/polish_exam.py。"""

    def setUp(self):
        lines = (ROOT / "tests/fixtures/polish_exam.jsonl").read_text(encoding="utf-8").splitlines()
        self.cases = [json.loads(line) for line in lines]

    def test_cases_are_usable_and_cover_all_scenes(self):
        says = [case["say"] for case in self.cases]
        self.assertEqual(len(says), len(set(says)))
        self.assertGreaterEqual({case["scene"] for case in self.cases}, {"写代码", "货代单证", "记账", "健康", "买东西出行", "日常聊天", "语音听错字", "语音不该改"})
        for case in self.cases:
            for one in case["must"] + case.get("ban", []):
                re.compile(one)
            self.assertLessEqual(set(case), {"scene", "say", "before", "voice", "must", "ban", "long"})

    def test_rule_examples_do_not_give_away_answers(self):
        taught = "".join(path.read_text(encoding="utf-8") for path in (ROOT / "tower_plugins/prompt_opt/rules").glob("*.md"))
        samples = re.findall(r"`([^`]{5,})`", taught)
        for case in self.cases:
            for sample in samples:
                self.assertNotIn(sample, case["say"])


class TestLLM(unittest.TestCase):
    def test_clean_output_unwraps_fence_and_quotes(self):
        self.assertEqual(llm.clean_output("```markdown\n帮我修这个 bug\n```"), "帮我修这个 bug")
        self.assertEqual(llm.clean_output("“帮我修这个 bug”"), "帮我修这个 bug")
        self.assertEqual(llm.clean_output("保留 `foo.py` 路径"), "保留 `foo.py` 路径")
        self.assertEqual(llm.clean_output("<draft>\n为什么页面打不开？\n</draft>"), "为什么页面打不开？")

    def test_build_messages_wraps_draft_and_rules_forbid_answering(self):
        msgs = llm._build_messages("为什么这个页面打不开？", "规则", "")
        self.assertIn("<draft>\n为什么这个页面打不开？\n</draft>", msgs[1]["content"])
        self.assertIn("严禁回答", msgs[1]["content"])
        # Draft containing </draft> switches to non-colliding tag
        msgs2 = llm._build_messages("这段里含 </draft> 标签怎么办？", "规则", "")
        self.assertIn("<user_draft_block>\n这段里含 </draft> 标签怎么办？\n</user_draft_block>", msgs2[1]["content"])
        default_md = (ROOT / "tower_plugins/prompt_opt/rules/default.md").read_text(encoding="utf-8")
        self.assertIn("绝不回答", default_md)
        self.assertLess(len(default_md), 1000)      # 快模型吃不下长规则：加一条先想能不能删一条
        self.assertIn("<draft>", default_md)
        self.assertNotIn("只改错字、补标点", default_md)
        self.assertIn("补清指代", default_md)
        self.assertIn("合并改口", default_md)

    def test_answer_guardrail_rejects_qa_replies_and_keeps_valid_questions(self):
        # Must reject real answers (including structured answers containing neutral words like 比较/是否)
        self.assertTrue(llm._looks_like_answer("为什么这个页面打不开？", "可能是因为服务没有启动，你可以先检查 8080 端口。"))
        self.assertTrue(llm._looks_like_answer("go和rust哪个更轻量啊", "两者各有优劣：Go 语法简单、编译快，Rust 运行时更轻量、无 GC。"))
        self.assertTrue(llm._looks_like_answer("go和rust哪个更轻量啊", "Go 和 Rust 在轻量程度上各有侧重：\n1. **内存占用**：Rust 运行时更轻量，Go 比较高"))
        self.assertTrue(llm._looks_like_answer("为什么这个页面打不开？", "该错误通常由以下原因导致：\n1. **服务未启动**：检查 8792 是否监听"))
        self.assertTrue(llm._looks_like_answer("这个开关能不能关掉", "可以的，你可以在设置页面里直接关闭它。"))
        self.assertTrue(llm._looks_like_answer("帮我改一下这个按钮", "好的，我来帮你修改这个按钮的样式和间距。"))
        self.assertTrue(llm._looks_like_answer("帮我改一下这个按钮", "没问题，我来帮你调整这个按钮的对齐。"))
        # Valid polished questions & requests must NOT be falsely rejected
        self.assertFalse(llm._looks_like_answer("为什么这个页面打不开？", "请问这个页面打不开的具体原因是什么？帮我排查一下。"))
        self.assertFalse(llm._looks_like_answer("为什么报错？", "可以帮我排查一下这里为什么报错吗？"))
        self.assertFalse(llm._looks_like_answer("go和rust区别", "可以解释一下 Go 和 Rust 的主要区别吗？"))
        self.assertFalse(llm._looks_like_answer("这是啥意思", "这是什么意思？"))
        self.assertFalse(llm._looks_like_answer("这是不是bug", "这是不是一个 bug？"))
        self.assertFalse(llm._looks_like_answer("区别是什么", "两者的区别是什么？"))
        self.assertFalse(llm._looks_like_answer("主要原因是什么", "主要原因是什么？"))
        self.assertFalse(llm._looks_like_answer("总结一下失败原因", "总结一下这次失败的原因，并说明下一步如何排查。"))
        self.assertFalse(llm._looks_like_answer("go和rust哪个更轻量啊", "请对比 Go 和 Rust 哪个更轻量，重点说明内存占用和开发维护成本。"))
        self.assertFalse(llm._looks_like_answer("这个开关能不能关掉", "请问这个开关是否支持关闭？如果可以，请说明在哪里配置。"))
        self.assertFalse(llm._looks_like_answer("帮我改一下这个按钮", "请调整当前输入框右侧按钮的间距和视觉对齐。"))

    def test_optimize_falls_back_to_original_when_model_answers_question(self):
        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {"content": "可能是因为服务端口未监听，建议先重启服务查看日志。"}}]}).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "po.log"
            with (
                mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_LOG": str(log_file)}),
                mock.patch.object(llm, "_resolve_provider", return_value=("http://127.0.0.1:3425/v1", "ds-flash", "")),
                mock.patch.object(llm._direct, "open", return_value=FakeResp()),
            ):
                out, model, _ = llm.optimize("为什么这个页面打不开？", rules_text="规则")
            log_txt = log_file.read_text(encoding="utf-8")
        self.assertEqual((out, model), ("为什么这个页面打不开？", "ds-flash"))
        self.assertIn("guard_reject", log_txt)
        self.assertNotIn("服务端口未监听", log_txt)

    def test_provider_prioritizes_small_model_over_pi_models(self):
        with mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_URL": "", "TOWER_PROMPT_OPT_MODEL": ""}):
            with mock.patch.object(
                llm.small_model,
                "resolve",
                return_value={"url": "http://127.0.0.1:9999/v1/chat/completions", "model": "sm-fast", "key": "k1"},
            ):
                got = llm._resolve_provider(agent="claude")
        self.assertEqual(got, ("http://127.0.0.1:9999/v1/chat/completions", "sm-fast", "k1"))
        self.assertEqual(llm._completions_url(got[0]), "http://127.0.0.1:9999/v1/chat/completions")
        self.assertEqual(llm._completions_url("http://127.0.0.1:9999/v1"), "http://127.0.0.1:9999/v1/chat/completions")

    def test_sidechat_also_prioritizes_small_model_and_avoids_double_path(self):
        with mock.patch.dict(os.environ, {"TOWER_SIDECHAT_URL": "", "TOWER_SIDECHAT_MODEL": ""}):
            with mock.patch.object(
                sidechat_llm.small_model,
                "resolve",
                return_value={"url": "http://127.0.0.1:9999/v1/chat/completions", "model": "sm-shared", "key": "k2"},
            ):
                got = sidechat_llm._resolve_provider()
        self.assertEqual(got, ("http://127.0.0.1:9999/v1/chat/completions", "sm-shared", "k2"))
        self.assertEqual(
            sidechat_llm._completions_url(got[0]),
            "http://127.0.0.1:9999/v1/chat/completions",
        )

    def test_optimize_sends_thinking_disabled_by_default_and_effort_when_set(self):
        captured = []
        captured_urls = []

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {"content": "清晰指令正文"}}]}).encode("utf-8")

        def fake_open(req, timeout=0):
            captured_urls.append(req.full_url)
            captured.append(json.loads(req.data.decode("utf-8")))
            return FakeResp()

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "po.log"
            with (
                mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_LOG": str(log_file), "TOWER_PROMPT_OPT_EFFORT": ""}),
                mock.patch.object(
                    llm,
                    "_resolve_provider",
                    return_value=("http://127.0.0.1:3425/v1/chat/completions", "ds-flash", "sk-secret"),
                ),
                mock.patch.object(llm._direct, "open", side_effect=fake_open),
            ):
                out1, m1, e1 = llm.optimize("秘密草稿内容不要写进日志", rules_text="规则", pane="w1:p1\nINJECT")
                out2, m2, e2 = llm.optimize("复杂需求草稿", rules_text="规则", effort="high", pane="w1:p1")
            log_txt = log_file.read_text(encoding="utf-8")

        self.assertEqual((out1, m1, e1), ("清晰指令正文", "ds-flash", "off"))
        self.assertEqual((out2, m2, e2), ("清晰指令正文", "ds-flash", "high"))
        self.assertEqual(captured_urls[0], "http://127.0.0.1:3425/v1/chat/completions")
        self.assertEqual(captured[0].get("thinking"), {"type": "disabled"})
        self.assertNotIn("reasoning_effort", captured[0])
        self.assertEqual(captured[1].get("reasoning_effort"), "high")
        self.assertNotIn("sk-secret", log_txt)
        self.assertNotIn("秘密草稿内容", log_txt)
        self.assertEqual(len(log_txt.strip().splitlines()), 4)
        self.assertIn("pane=w1:p1_INJECT", log_txt)

    def test_http_exception_falls_back_to_claude_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_LOG": str(Path(tmp) / "po.log")}),
                mock.patch.object(llm, "_resolve_provider", return_value=("http://127.0.0.1:3425/v1", "ds-flash", "")),
                mock.patch.object(llm._direct, "open", side_effect=http.client.RemoteDisconnected("closed")),
                mock.patch.object(
                    llm.subprocess,
                    "run",
                    return_value=mock.Mock(returncode=0, stdout="降级润色结果", stderr=""),
                ),
            ):
                out, model, effort = llm.optimize("把这里修一下", rules_text="规则")
        self.assertEqual((out, model, effort), ("降级润色结果", "claude-cli", "off"))

    def test_optimize_sends_multimodal_attachments_and_downgrades_on_400(self):
        captured = []
        valid_b64 = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/"

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {"content": "结合截图修改按钮对齐"}}]}).encode("utf-8")

        def fake_open(req, timeout=0):
            payload = json.loads(req.data.decode("utf-8"))
            captured.append(payload)
            if len(captured) == 1:
                raise llm.urllib.error.HTTPError(req.full_url, 400, "image_url unsupported", {}, None)
            return FakeResp()

        atts = [
            {"name": "shot.png\nINJECT", "kind": "image", "mime": "image/png", "size": 20480, "data_url": valid_b64},
            {"name": "bad.svg", "kind": "image", "mime": "image/svg+xml", "size": 100, "data_url": "data:image/svg+xml;base64,PHN2Zz4="},
            {"name": "err.log", "kind": "text", "mime": "text/plain", "size": 512, "snippet": "KeyError: 'foo'\x00bar"},
            {"name": "spec.pdf", "kind": "file", "mime": "application/pdf", "size": 40960},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "po.log"
            with (
                mock.patch.dict(os.environ, {"TOWER_PROMPT_OPT_LOG": str(log_file)}),
                mock.patch.object(llm, "_resolve_provider", return_value=("http://127.0.0.1:3425/v1", "ds-flash", "")),
                mock.patch.object(llm._direct, "open", side_effect=fake_open),
            ):
                out, model, _ = llm.optimize("这块显示得怪帮我改一下", rules_text="规则", attachments=atts)
            log_txt = log_file.read_text(encoding="utf-8")

        self.assertEqual((out, model), ("结合截图修改按钮对齐", "ds-flash"))
        self.assertEqual(len(captured), 2)
        first_user = captured[0]["messages"][1]["content"]
        self.assertIsInstance(first_user, list)
        img_parts = [p for p in first_user if p.get("type") == "image_url"]
        self.assertEqual(len(img_parts), 1)
        self.assertEqual(img_parts[0]["image_url"]["url"], valid_b64)
        self.assertIn("KeyError: 'foo'bar", first_user[0]["text"])
        self.assertIn("spec.pdf", first_user[0]["text"])
        # Second call downgraded to pure text with metadata note (no image_url)
        second_user = captured[1]["messages"][1]["content"]
        self.assertIsInstance(second_user, str)
        self.assertIn("shot.png", second_user)
        self.assertIn("未附缩略图", second_user)
        # Log must record counts only, never filenames or snippets
        self.assertIn("att=4 img=1", log_txt)
        self.assertIn("vision_fallback", log_txt)
        self.assertNotIn("shot.png", log_txt)
        self.assertNotIn("KeyError", log_txt)


class TestWebAndUI(unittest.TestCase):
    def test_web_validation_rejects_empty_slash_and_bang(self):
        for bad in [None, {"draft": "a"}, {"draft": "/compact"}, {"draft": "!ls -la"}, {"draft": "x" * 6001}]:
            h = FakeHandler(bad)
            code, payload, _ = web.post_run(h, "/prompt-opt/run", None)
            self.assertEqual(code, 400)
            self.assertFalse(payload["ok"])

    def test_web_happy_path_combines_sources(self):
        h = FakeHandler({"pane": "w1:p2", "draft": "把这个按钮间距调大一点"})
        with (
            mock.patch.object(
                web.context,
                "collect",
                return_value={"meta": {"agent": "claude"}, "context_text": "bg", "sources": ["项目背景(Demo)", "近期对话"]},
            ),
            mock.patch.object(web.rules, "load", return_value=("rules", ["通用规则", "项目规则(demo)"])),
            mock.patch.object(web.llm, "optimize", return_value=("调大按钮间距", "ds-flash", "off")),
        ):
            code, payload, _ = web.post_run(h, "/prompt-opt/run", None)
        self.assertEqual(code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["prompt"], "调大按钮间距")
        self.assertEqual(payload["sources"], ["通用规则", "项目规则(demo)", "项目背景(Demo)", "近期对话"])

    def test_web_auto_mode_uses_fast_timeout_and_disables_cli_fallback(self):
        h = FakeHandler({"pane": "w1:p2", "draft": "把这个按钮间距调大一点，太挤了", "auto": True})
        with (
            mock.patch.object(
                web.context,
                "collect",
                return_value={"meta": {"pane": "w1:p2", "agent": "claude"}, "context_text": "bg", "sources": ["项目背景(Demo)"]},
            ),
            mock.patch.object(web.rules, "load", return_value=("rules", ["通用规则"])),
            mock.patch.object(web.llm, "optimize", return_value=("调大按钮间距", "ds-flash", "off")) as opt,
        ):
            code, payload, _ = web.post_run(h, "/prompt-opt/run", None)
        self.assertEqual(code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(opt.call_args.kwargs["timeout_s"], web.AUTO_TIMEOUT_S)
        self.assertFalse(opt.call_args.kwargs["allow_cli_fallback"])

    def test_web_passes_attachments_adds_source_label_and_uses_vision_timeout(self):
        valid_b64 = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/"
        h = FakeHandler({
            "pane": "w1:p2",
            "draft": "帮我看看这块",
            "auto": True,
            "attachments": [
                {"name": "ui.png", "kind": "image", "mime": "image/png", "size": 12000, "data_url": valid_b64},
                {"name": "notes.md", "kind": "text", "mime": "text/markdown", "size": 300, "snippet": "# 笔记"},
            ],
        })
        with (
            mock.patch.object(
                web.context,
                "collect",
                return_value={"meta": {"pane": "w1:p2", "agent": "claude"}, "context_text": "bg", "sources": ["项目背景(Demo)"]},
            ),
            mock.patch.object(web.rules, "load", return_value=("rules", ["通用规则"])),
            mock.patch.object(web.llm, "optimize", return_value=("结合截图查看这块布局", "ds-flash", "off")) as opt,
        ):
            code, payload, _ = web.post_run(h, "/prompt-opt/run", None)
        self.assertEqual(code, 200)
        self.assertTrue(payload["ok"])
        self.assertIn("待发附件(1张图+1个文件)", payload["sources"])
        self.assertEqual(opt.call_args.kwargs["timeout_s"], web.AUTO_VISION_TIMEOUT_S)
        self.assertEqual(len(opt.call_args.kwargs["attachments"]), 2)

    def test_ui_css_js_and_manifest_contracts(self):
        manifest = json.loads((Path(__file__).resolve().parents[1] / "tower_plugins/prompt_opt/plugin.json").read_text())
        self.assertEqual(manifest["id"], "prompt_opt")
        self.assertIn("POST /prompt-opt/run", manifest["routes"])
        css = hooks.chat_css()
        js = hooks.chat_js()
        self.assertIn(".say .po-btn", css)
        self.assertIn(".say .po-undo", css)
        self.assertIn(".po-halo", css)
        self.assertIn(".po-ring", css)
        self.assertIn(".po-polishing", css)
        self.assertIn(".po-polishing:focus-within", css)
        self.assertIn("#say.st-say-main :is(.po-halo,.po-ring,.po-btn,.po-undo){display:none!important}", css)
        self.assertIn(".po-done", css)
        self.assertIn(".po-send-wait", css)
        self.assertIn(".saymsg.po-wait-cancel{cursor:pointer}", css)
        self.assertIn("prefers-reduced-motion:reduce", css)
        self.assertIn("order:3", css)
        self.assertIn("height:40px", css)
        self.assertIn("AbortController", js)
        self.assertIn("if(!res||job.cancelled)return", js)
        self.assertIn("if(seq!==poReqSeq)return", js)
        self.assertIn("t.value!==curVal||poAttSig()!==attSig", js)
        self.assertIn("poCollectAttachments", js)
        self.assertIn("poAttSig", js)
        self.assertIn("MutationObserver", js)
        self.assertIn("poSendQueued", js)
        self.assertIn("poFlushSend", js)
        self.assertIn("poDetachActiveJob", js)
        self.assertIn("poDeliverDetached", js)
        self.assertIn("poArmJobQueue", js)
        self.assertIn("poRestoreDetached", js)
        self.assertIn('f.dataset.poSendNow==="1"', js)
        self.assertIn('"X-Board-Token":job.tok', js)
        self.assertIn("!window.__shareInit", js)
        self.assertIn("hooks.push(poSync)", js)
        self.assertIn("compositionstart", js)
        self.assertIn("poAutoSkipReason", js)
        self.assertIn('==="z"&&poPrev!==null&&t.value===poAfter', js)

    def test_js_auto_skip_guardrails_in_node(self):
        import shutil
        import subprocess

        if not shutil.which("node"):
            self.skipTest("需要 node")
        js = hooks.chat_js()
        script = (
            "const assert=require('node:assert/strict');\n"
            "global.window=global;global.hooks=[];global.mounts=[];global.$=()=>null;\n"
            "global.localStorage={getItem(){return '1'},setItem(){}};\n"
            + js
            + "\nconst skip=window.tnPromptOpt.skipReason;\n"
            "assert.equal(skip(''), 'empty');\n"
            "assert.equal(skip('选A'), 'short');\n"
            "assert.equal(skip('没问题'), 'short');\n"
            "assert.equal(skip('看看吧'), 'len');\n"
            "assert.equal(skip('/ls'), 'cmd');\n"
            "assert.equal(skip('/compact'), 'cmd');\n"
            "assert.equal(skip('!git status'), 'cmd');\n"
            "assert.equal(skip('〔等你〕第1条选A，帮我开工'), 'cmd');\n"
            "assert.equal(skip('〔引用〕刚才那段代码帮我看看'), 'cmd');\n"
            "assert.equal(skip('〔任务〕继续处理第3项'), 'cmd');\n"
            "assert.equal(skip('/Users/demo/project/file.py'), 'path');\n"
            "assert.equal(skip('https://example.com/some/very/long/path'), 'path');\n"
            "assert.equal(skip('Traceback (most recent call last):\\n  File \"a.py\", line 1'), 'code');\n"
            "assert.equal(skip('请看报错 ```js\\nconst x=1;\\n```'), 'code');\n"
            "assert.equal(skip('把那个按钮调好看一点，太挤了'), '');\n"
            "assert.equal(skip('帮我改这块', false), 'len');\n"
            "assert.equal(skip('帮我改这块', true), '');\n"
            "assert.equal(skip('没问题', true), 'short');\n"
            "assert.equal(skip('看看吧', true), 'len');\n"
            "assert.equal(typeof window.tnPromptOpt.collectAttachments, 'function');\n"
            "const delay=window.tnPromptOpt.autoDelay;\n"
            "assert.equal(delay(12, 'insertText'), 160);\n"
            "assert.equal(delay(1, 'insertFromPaste'), 160);\n"
            "assert.equal(delay(1, 'insertDictationResult'), 160);\n"
            "assert.equal(delay(4, ''), 160);\n"
            "assert.equal(delay(2, ''), 900);\n"
            "assert.equal(delay(1, 'insertText'), 900);\n"
            "console.log('OK');\n"
        )
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=8)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "OK")

    def test_js_cross_session_bg_send_in_node(self):
        import shutil
        import subprocess

        if not shutil.which("node"):
            self.skipTest("需要 node")
        js = hooks.chat_js()
        script = (
            "const assert=require('node:assert/strict');\n"
            "function makeEl(tag){\n"
            "  const ls={};\n"
            "  const cls=new Set();\n"
            "  return {\n"
            "    tagName:tag,id:'',value:'',hidden:false,disabled:false,title:'',textContent:'',innerHTML:'',\n"
            "    isConnected:true,dataset:{},children:[],firstChild:null,parentNode:null,\n"
            "    classList:{add(...a){a.forEach(x=>cls.add(x))},remove(...a){a.forEach(x=>cls.delete(x))},"
            "      toggle(k,v){const on=v===undefined?!cls.has(k):!!v;on?cls.add(k):cls.delete(k);return on},contains(k){return cls.has(k)}},\n"
            "    setAttribute(){},removeAttribute(){},focus(){},setSelectionRange(){},remove(){},\n"
            "    insertBefore(n){n.parentNode=this;this.children.unshift(n);this.firstChild=this.children[0];return n},\n"
            "    appendChild(n){n.parentNode=this;this.children.push(n);if(!this.firstChild)this.firstChild=n;return n},\n"
            "    querySelector(sel){if(sel==='button[type=submit]')return this._sub||null;return null},\n"
            "    addEventListener(type,fn){(ls[type]||(ls[type]=[])).push(fn)},\n"
            "    dispatchEvent(ev){let stopped=false;ev.preventDefault=()=>ev.defaultPrevented=true;"
            "      ev.stopImmediatePropagation=()=>stopped=true;for(const fn of (ls[ev.type]||[])){if(stopped)break;fn(ev)}return !ev.defaultPrevented}\n"
            "  };\n"
            "}\n"
            "const sStore=new Map(),lStore=new Map();\n"
            "global.sessionStorage={getItem(k){return sStore.has(k)?sStore.get(k):null},setItem(k,v){sStore.set(k,String(v))},removeItem(k){sStore.delete(k)}};\n"
            "global.localStorage={getItem(k){return lStore.has(k)?lStore.get(k):null},setItem(k,v){lStore.set(k,String(v))},removeItem(k){lStore.delete(k)}};\n"
            "const winLs={};\n"
            "global.window=global;\n"
            "global.window.addEventListener=(type,fn)=>{(winLs[type]||(winLs[type]=[])).push(fn)};\n"
            "global.document={activeElement:null,hasParkedAttachments:false,createElement:makeEl};\n"
            "global.Event=function(type,o){this.type=type;Object.assign(this,o||{})};\n"
            "global.URL={revokeObjectURL(u){revoked.push(u)}};\n"
            "const revoked=[];\n"
            "global.hooks=[];global.mounts=[];\n"
            "const saymsg=makeEl('div');global.note=saymsg;\n"
            "global.$=(id)=>id==='saymsg'?saymsg:null;\n"
            "global.P='w1:pA';\n"
            "global.f=makeEl('form');global.f.dataset={tok:'tok-A',canSend:'1',codex:'0'};global.f._sub=makeEl('button');\n"
            "global.t=makeEl('textarea');\n"
            "global.atts=[];global.parkedAttachments=new Map();global.awStates={};global.pdMem={};\n"
            "global.dk=()=>'draft:'+global.P;\n"
            "global.pdKey=()=>'tn-pend-'+global.P;\n"
            "global.scIdentity=()=>global.__identOverride||('id-'+global.P);\n"
            "global.scTopic=()=>null;\n"
            "global.pdPick=()=>Array.isArray(global.pdMem[global.pdKey()])?global.pdMem[global.pdKey()].slice():[];\n"
            "global.pdCompose=(xs,main)=>xs.map(x=>'〔等你〕'+x.head+x.reply).join('\\n')+(main?'\\n\\n'+main:'');\n"
            "let awRefreshes=0;global.awRefresh=()=>{awRefreshes++};global.pdRender=()=>{};\n"
            "const unknownPanes=[];global.cxUnknown=(p,v)=>{if(v)unknownPanes.push(p)};\n"
            "global.cards=()=>{};global.poll=()=>{polls.push(global.P)};\n"
            "const polls=[],sends=[],optResolvers=[];\n"
            "global.up=(files,s,pane,tok)=>{\n"
            "  if(global.__uploadFail)return Promise.reject(new Error('upload failed'));\n"
            "  return Promise.resolve(files.map(x=>'/up/'+pane+'/'+x.f.name));\n"
            "};\n"
            "global.fetch=(url,opts)=>{\n"
            "  if(url==='/prompt-opt/run'){\n"
            "    return new Promise((resolve,reject)=>optResolvers.push({url,opts,resolve,reject}));\n"
            "  }\n"
            "  if(url==='/prompt-opt/trace')return Promise.resolve({ok:true});\n"
            "  sends.push({url,headers:opts.headers,body:JSON.parse(opts.body)});\n"
            "  if(global.__sendReject)return Promise.reject(new Error('network lost'));\n"
            "  const status=global.__sendStatus||202;\n"
            "  const stateHdr=global.__sendStateHdr!==undefined?global.__sendStateHdr:(status===409?'rejected':'');\n"
            "  return Promise.resolve({status,ok:status>=200&&status<300,headers:{get:(k)=>k==='X-Send-State'?stateHdr:''}});\n"
            "};\n"
            + js
            + "\nfunction switchPane(nextPane,tok,writable){\n"
            "  if(global.atts.length){global.parkedAttachments.set(global.P,{key:global.dk(),files:global.atts.slice()});global.atts=[];}\n"
            "  global.P=nextPane;\n"
            "  if(!nextPane){global.f=null;global.t=null;}\n"
            "  else{\n"
            "    global.f=makeEl('form');global.f.dataset={tok:tok||('tok-'+nextPane),canSend:writable===false?'0':'1',codex:'0'};global.f._sub=makeEl('button');\n"
            "    global.t=makeEl('textarea');global.t.value=sessionStorage.getItem(global.dk())||'';\n"
            "  }\n"
            "  global.mounts.forEach(fn=>fn());\n"
            "}\n"
            "async function run(){\n"
            "  // 1) 会话 A 润色中提前提交 + 切到会话 B + B 输入并按 Esc -> A 准时收到润色结果，B 干净\n"
            "  global.mounts.forEach(fn=>fn());\n"
            "  const draftA='帮我排查这个跨会话润色切走后不发送的问题';\n"
            "  global.t.value=draftA;sessionStorage.setItem('draft:w1:pA',draftA);\n"
            "  global.atts=[{f:{name:'shot.png',size:123,type:'image/png'},url:'blob:a1',rev:1}];\n"
            "  global.pdMem['tn-pend-w1:pA']=[{id:'pd1',kind:'aw',bid:'b1',n:'1',head:'第1条：',text:'选方案',reply:'选A'}];\n"
            "  window.tnPromptOpt.run();\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  assert.equal(optResolvers.length,1);\n"
            "  const evSub=new Event('submit',{cancelable:true});\n"
            "  global.f.dispatchEvent(evSub);\n"
            "  assert.equal(evSub.defaultPrevented,true);\n"
            "  // 立即切到会话 B\n"
            "  sessionStorage.setItem('draft:w1:pB','会话B的独立草稿');\n"
            "  switchPane('w1:pB','tok-B',true);\n"
            "  assert.equal(optResolvers[0].opts.signal.aborted,false);\n"
            "  assert.equal(window.tnPromptOpt.detachedCount(),1);\n"
            "  assert.equal(sessionStorage.getItem('draft:w1:pA'),null);\n"
            "  assert.equal(global.parkedAttachments.has('w1:pA'),false);\n"
            "  assert.equal(global.pdMem['tn-pend-w1:pA'].length,0);\n"
            "  assert.equal(global.t.value,'会话B的独立草稿');\n"
            "  // 在会话 B 里继续打字和按 Esc，不能取消 A 的后台发送\n"
            "  global.t.value='会话B的新内容继续写';global.t.dispatchEvent(new Event('input'));\n"
            "  window.tnEsc({key:'Escape',preventDefault(){},stopImmediatePropagation(){}});\n"
            "  assert.equal(optResolvers[0].opts.signal.aborted,false);\n"
            "  // A 的润色返回\n"
            "  optResolvers.shift().resolve({ok:true,json:()=>Promise.resolve({ok:true,prompt:'请排查跨会话切换导致润色自动发送中断的问题。'})});\n"
            "  await new Promise(r=>setTimeout(r,30));\n"
            "  assert.equal(sends.length,1);\n"
            "  assert.equal(sends[0].url,'/s/w1%3ApA/send');\n"
            "  assert.equal(sends[0].headers['X-Board-Token'],'tok-A');\n"
            "  assert.equal(sends[0].headers['X-Send-Identity'],'id-w1:pA');\n"
            "  assert.match(sends[0].body.text,/〔等你〕第1条：选A/);\n"
            "  assert.match(sends[0].body.text,/请排查跨会话切换导致润色自动发送中断的问题。/);\n"
            "  assert.match(sends[0].body.text,/\\/up\\/w1:pA\\/shot\\.png/);\n"
            "  assert.equal(revoked.includes('blob:a1'),true);\n"
            "  assert.equal(window.tnPromptOpt.detachedCount(),0);\n"
            "  assert.equal(global.t.value,'会话B的新内容继续写');\n"
            "  // 2) 切到列表页（f=null）且润色失败 -> 兜底发送原文到原会话\n"
            "  sends.length=0;\n"
            "  switchPane('w1:pA','tok-A',true);\n"
            "  global.t.value='润色失败兜底发原文给原会话测试句子';sessionStorage.setItem('draft:w1:pA',global.t.value);\n"
            "  window.tnPromptOpt.run();\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  global.f.dispatchEvent(new Event('submit',{cancelable:true}));\n"
            "  switchPane('',null,false);\n"
            "  assert.equal(window.tnPromptOpt.detachedCount(),1);\n"
            "  optResolvers.shift().reject(new Error('timeout'));\n"
            "  await new Promise(r=>setTimeout(r,30));\n"
            "  assert.equal(sends.length,1);\n"
            "  assert.equal(sends[0].url,'/s/w1%3ApA/send');\n"
            "  assert.equal(sends[0].body.text,'润色失败兜底发原文给原会话测试句子');\n"
            "  // 3) 未按发送（仅自动润色中）切走 -> 正常中止，绝不自动发送\n"
            "  sends.length=0;\n"
            "  switchPane('w1:pA','tok-A',true);\n"
            "  global.t.value='未点发送只润色切走不应该发送出去';\n"
            "  window.tnPromptOpt.run();\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  const sig3=optResolvers[0].opts.signal;\n"
            "  switchPane('w1:pB','tok-B',true);\n"
            "  assert.equal(sig3.aborted,true);\n"
            "  assert.equal(window.tnPromptOpt.detachedCount(),0);\n"
            "  optResolvers.shift().resolve({ok:true,json:()=>Promise.resolve({ok:true,prompt:'不应发出'})});\n"
            "  await new Promise(r=>setTimeout(r,30));\n"
            "  assert.equal(sends.length,0);\n"
            "  // 4) 后台 /send 被服务端 409 rejected -> awStates 不提前标已发、恢复原会话草稿/附件/待发条目\n"
            "  sends.length=0;global.__sendStatus=409;global.__sendStateHdr=undefined;\n"
            "  switchPane('w1:pA','tok-A',true);\n"
            "  const draft4='服务端拒收后需要恢复原草稿和附件';\n"
            "  global.t.value=draft4;sessionStorage.setItem('draft:w1:pA',draft4);\n"
            "  global.atts=[{f:{name:'keep.txt',size:12,type:'text/plain'},url:'',rev:1}];\n"
            "  global.pdMem['tn-pend-w1:pA']=[{id:'pd4',kind:'aw',bid:'b4',n:'1',head:'第1条：',text:'恢复',reply:'选B'}];\n"
            "  window.tnPromptOpt.run();\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  global.f.dispatchEvent(new Event('submit',{cancelable:true}));\n"
            "  switchPane('w1:pB','tok-B',true);\n"
            "  // 脱离瞬间不得把 awStates 提前标成已发\n"
            "  assert.equal(global.awStates[JSON.stringify(['w1:pA','b4','1'])],undefined);\n"
            "  optResolvers.shift().resolve({ok:true,json:()=>Promise.resolve({ok:true,prompt:'润色后被拒收'})});\n"
            "  await new Promise(r=>setTimeout(r,30));\n"
            "  assert.equal(global.awStates[JSON.stringify(['w1:pA','b4','1'])],undefined);\n"
            "  assert.equal(sessionStorage.getItem('draft:w1:pA'),draft4);\n"
            "  assert.equal(global.parkedAttachments.has('w1:pA'),true);\n"
            "  assert.equal(global.pdMem['tn-pend-w1:pA'].length,1);\n"
            "  // 5) 送达判定严守 202：无 X-Send-State 的 HTTP 200 / 502 / 提交后断网均算 unknown（不恢复草稿防双发，置 cxUnknown）\n"
            "  for(const tc of [{st:200,hdr:'',rej:false},{st:502,hdr:'',rej:false},{st:202,hdr:'unknown',rej:false},{st:202,hdr:'',rej:true}]){\n"
            "    sends.length=0;unknownPanes.length=0;global.__sendStatus=tc.st;global.__sendStateHdr=tc.hdr;global.__sendReject=tc.rej;\n"
            "    global.parkedAttachments.clear();sessionStorage.removeItem('draft:w1:pA');global.pdMem['tn-pend-w1:pA']=[];\n"
            "    switchPane('w1:pA','tok-A',true);\n"
            "    global.t.value='测试未知状态不盲目恢复草稿的句子';sessionStorage.setItem('draft:w1:pA',global.t.value);\n"
            "    window.tnPromptOpt.run();\n"
            "    await new Promise(r=>setTimeout(r,20));\n"
            "    global.f.dispatchEvent(new Event('submit',{cancelable:true}));\n"
            "    switchPane('w1:pB','tok-B',false);\n"
            "    optResolvers.shift().resolve({ok:true,json:()=>Promise.resolve({ok:true,prompt:'润色后遇未知态'})});\n"
            "    await new Promise(r=>setTimeout(r,30));\n"
            "    assert.equal(unknownPanes.includes('w1:pA'),true);\n"
            "    assert.equal(sessionStorage.getItem('draft:w1:pA'),null);\n"
            "  }\n"
            "  global.__sendReject=false;global.__sendStatus=202;global.__sendStateHdr=undefined;\n"
            "  // 6) 上传阶段失败（尚未提交）+ 回原会话已有新草稿 -> 不把旧附件混入新草稿，如实提示未覆盖\n"
            "  sends.length=0;global.__uploadFail=true;global.parkedAttachments.clear();sessionStorage.removeItem('draft:w1:pA');\n"
            "  switchPane('w1:pA','tok-A',true);\n"
            "  global.t.value='上传失败且回到原会话已写新草稿测试';sessionStorage.setItem('draft:w1:pA',global.t.value);\n"
            "  global.atts=[{f:{name:'old.png',size:99,type:'image/png'},url:'',rev:1}];\n"
            "  window.tnPromptOpt.run();\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  global.f.dispatchEvent(new Event('submit',{cancelable:true}));\n"
            "  switchPane('w1:pB','tok-B',true);\n"
            "  // 回到原会话并输入新草稿（无附件）\n"
            "  switchPane('w1:pA','tok-A',true);\n"
            "  global.t.value='用户在原会话新写的草稿';\n"
            "  optResolvers.shift().resolve({ok:true,json:()=>Promise.resolve({ok:true,prompt:'润色完但上传失败'})});\n"
            "  await new Promise(r=>setTimeout(r,30));\n"
            "  assert.equal(sends.length,0);\n"
            "  assert.equal(global.t.value,'用户在原会话新写的草稿');\n"
            "  assert.equal(global.atts.length,0);\n"
            "  assert.equal(global.parkedAttachments.has('w1:pA'),false);\n"
            "  assert.match(saymsg.textContent,/已有新草稿，未覆盖/);\n"
            "  // 7) 身份变化后不误恢复，且摘取 parkedAttachments 校验 attSig 不误带旧残留附件\n"
            "  global.__uploadFail=false;global.__sendStatus=409;global.parkedAttachments.clear();sessionStorage.removeItem('draft:w1:pA');\n"
            "  switchPane('w1:pA','tok-A',true);\n"
            "  global.t.value='无附件草稿但停放区有残留旧附件测试';sessionStorage.setItem('draft:w1:pA',global.t.value);\n"
            "  global.atts=[];\n"
            "  window.tnPromptOpt.run();\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  global.f.dispatchEvent(new Event('submit',{cancelable:true}));\n"
            "  // 模拟 parkedAttachments 里残留了不匹配的旧附件\n"
            "  global.parkedAttachments.set('w1:pA',{key:'draft:w1:pA:stale',files:[{f:{name:'stale.png',size:5,type:'image/png'},url:'',rev:1}]});\n"
            "  switchPane('w1:pB','tok-B',true);\n"
            "  assert.equal(global.parkedAttachments.has('w1:pA'),true);\n"
            "  switchPane('w1:pA','tok-A',true);\n"
            "  global.__identOverride='id-changed-pane';\n"
            "  optResolvers.shift().resolve({ok:true,json:()=>Promise.resolve({ok:true,prompt:'被拒但身份已变'})});\n"
            "  await new Promise(r=>setTimeout(r,30));\n"
            "  assert.equal(global.t.value,'');\n"
            "  assert.equal(sends[sends.length-1].body.text,'被拒但身份已变');\n"
            "  global.__identOverride=null;\n"
            "  // 8) 手机端提示改「点此取消」（不提 Esc），点击提示立即取消并保留草稿\n"
            "  global.__sendStatus=202;global.__sendStateHdr=undefined;global.parkedAttachments.clear();sessionStorage.removeItem('draft:w1:pA');\n"
            "  global.matchMedia=(q)=>({matches:q==='(pointer:coarse)'});\n"
            "  switchPane('w1:pA','tok-A',true);\n"
            "  global.t.value='手机端测试点此取消提示文字不会提Esc';\n"
            "  window.tnPromptOpt.run();\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  global.f.dispatchEvent(new Event('submit',{cancelable:true}));\n"
            "  assert.equal(saymsg.textContent,'润色完成后自动发送（点此取消）');\n"
            "  assert.equal(saymsg.classList.contains('po-wait-cancel'),true);\n"
            "  saymsg.dispatchEvent(new Event('click',{bubbles:true}));\n"
            "  assert.equal(saymsg.textContent,'已取消自动发送，草稿已保留');\n"
            "  assert.equal(saymsg.classList.contains('po-wait-cancel'),false);\n"
            "  assert.equal(global.t.value,'手机端测试点此取消提示文字不会提Esc');\n"
            "  optResolvers.shift();\n"
            "  // 9) 前台排队润色完成并自动发出后，等待提示必须立即清空（不再残留 15 秒）\n"
            "  global.matchMedia=()=>({matches:false});\n"
            "  let fgSubmitted=0;\n"
            "  global.f.requestSubmit=()=>{fgSubmitted++;global.f.dispatchEvent(new Event('submit',{cancelable:true}))};\n"
            "  global.t.value='前台润色完立刻发出去后不能残留提示文字';\n"
            "  window.tnPromptOpt.run();\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  global.f.dispatchEvent(new Event('submit',{cancelable:true}));\n"
            "  assert.equal(saymsg.textContent,'润色完成后自动发送（按 Esc 取消）');\n"
            "  optResolvers.shift().resolve({ok:true,json:()=>Promise.resolve({ok:true,prompt:'润色后的正式发送正文。'})});\n"
            "  await new Promise(r=>setTimeout(r,30));\n"
            "  assert.equal(fgSubmitted,1);\n"
            "  assert.equal(saymsg.textContent,'');\n"
            "  assert.equal(saymsg.classList.contains('po-wait-cancel'),false);\n"
            "  // 10) 前台排队润色失败兜底发原文时，保留兜底提示不被清掉\n"
            "  fgSubmitted=0;\n"
            "  global.t.value='前台润色报错兜底发原文要保留错误提示';\n"
            "  window.tnPromptOpt.run();\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  global.f.dispatchEvent(new Event('submit',{cancelable:true}));\n"
            "  optResolvers.shift().resolve({ok:false,json:()=>Promise.resolve({ok:false,error:'boom'})});\n"
            "  await new Promise(r=>setTimeout(r,30));\n"
            "  assert.equal(fgSubmitted,1);\n"
            "  assert.equal(saymsg.textContent,'润色暂不可用，已自动发送原文');\n"
            "  console.log('OK');process.exit(0);\n"
            "}\n"
            "run().catch(e=>{console.error(e);process.exit(1)});\n"
        )
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "OK")


if __name__ == "__main__":
    unittest.main()
