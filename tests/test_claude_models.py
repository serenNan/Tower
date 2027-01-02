"""claude_models / mirror_model_catalog 单测：新版本不改代码自动出现、名称统一、单价与窗口、清单采集与兜底。"""
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import board_status as bs  # noqa: E402
import tower_app.features.sessions.claude_models as cm  # noqa: E402
import tower_app.features.web.chat.mirror_ctx as mirror_ctx  # noqa: E402
import tower_app.features.web.chat.mirror_model_catalog as cat  # noqa: E402
import tower_app.features.web.chat.mirror_model_switch as sw  # noqa: E402
import tower_app.features.web.chat.mirror_status_line as sline  # noqa: E402
from tests import claude_models_env as cenv  # noqa: E402


def labels():
    return [m["label"] for m in cm.menu()]


class TestMenu(unittest.TestCase):
    def test_newest_of_each_family(self):
        cenv.use(self)
        self.assertEqual(labels(), ["Opus 5.6", "Fable 5.2", "Sonnet 5.6", "Haiku 5.5"])
        self.assertEqual([m["arg"] for m in cm.menu()], ["claude-opus-5-6", "claude-fable-5-2", "claude-sonnet-5-6", "claude-haiku-5-5"])

    def test_future_versions_appear_without_code_change_or_restart(self):
        d = cenv.use(self, env={"ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5-6"})
        self.assertEqual(labels()[0], "Opus 5.6")
        cenv.write(d, [*cenv.NOW, "claude-opus-5-7", "claude-sonnet-6", "claude-saga-1"], {"ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5-6"})
        self.assertEqual(labels(), ["Opus 5.7", "Fable 5.2", "Sonnet 6", "Haiku 5.5", "Saga 1"])

    def test_two_digit_minor_is_newer(self):
        cenv.use(self, ["claude-opus-5-9", "claude-opus-5-10"])
        self.assertEqual(labels()[0], "Opus 5.10")

    def test_settings_alone_is_enough_and_keeps_own_spelling(self):
        cenv.use(self, ["claude-opus-5-6"], {"ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5-6[1m]", "ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-sonnet-5-6"})
        self.assertEqual([(m["label"], m["arg"]) for m in cm.menu()][:3],
                         [("Opus 5.6", "claude-opus-5-6[1m]"), ("Fable", "fable"), ("Sonnet 5.6", "claude-sonnet-5-6")])

    def test_nothing_readable_falls_back_to_aliases_without_version(self):
        d = cenv.use(self)
        for f in d.iterdir():
            f.unlink()
        self.assertEqual([(m["label"], m["arg"]) for m in cm.menu()], [("Opus", "opus"), ("Fable", "fable"), ("Sonnet", "sonnet"), ("Haiku", "haiku")])
        self.assertTrue(sw._same("Opus 5.6", "Opus"))

    def test_half_written_file_keeps_last_good(self):
        d = cenv.use(self)
        labels()
        (d / ".claude.json").write_text('{"additionalModel')
        self.assertEqual(labels()[0], "Opus 5.6")

    def test_odd_values_never_reach_the_terminal(self):
        cenv.use(self, ["claude-opus-5-6; rm -rf /", "claude-opus-5-9\n/exit", "claude-opus-5-9[x\n/exit]", "claude-opus-5-9\n", " claude-opus-5-9", "gpt-9", "claude-3-5-sonnet"], {"ANTHROPIC_MODEL": "glm-5-2"})
        self.assertEqual([m["arg"] for m in cm.menu()], ["opus", "fable", "sonnet", "haiku"])


class TestNames(unittest.TestCase):
    def test_names(self):
        for raw, want in (("claude-opus-5-6", "Opus 5.6"), ("claude-opus-5-6[1m]", "Opus 5.6"), ("claude-opus-6", "Opus 6"),
                          ("claude-haiku-4-5-20251001", "Haiku 4.5"), ("Opus 5.6", ""), ("gpt-6-sol", ""), (None, "")):
            self.assertEqual(cm.name(raw), want, raw)

    def test_status_line_same_name_for_old_and_new_windows(self):
        """同一个模型：老窗口底栏是原始编号，新窗口是名字，网页上必须一样。"""
        tail = " │ demo-docs-tools git:(main*) │  │ ⏱️  1h\n  ◐  ██████████ 10% │ ⚡ ██████████ 13% (3h 20m) | 7d: 25% (3d 9h)"
        got = [sline._parser("claude")(f"  [{m}]{tail}".splitlines())["model"] for m in ("claude-opus-5-6", "Opus 5.6")]
        self.assertEqual(got, ["Opus 5.6", "Opus 5.6"])
        self.assertTrue(sw._own("claude").same("claude-opus-5-6", "Opus 5.6"))
        self.assertFalse(sw._same("claude-opus-5-5", "Opus 5.6"))

    def test_footer_with_background_shell_hint_is_still_read(self):
        """实测底栏：有后台 shell 时权限行末尾多一段「↓ to manage」，认不出就会退回旧回复里的模型名。"""
        got = sline._parser("claude")(["  [claude-sonnet-5-6] │ Tower git:(main*) +160 -1 │  │ ⏱️  692h 15m",
                                  "  ◐  ██████████ 18% │ ⚡ ██████████ 16% (3h 4m) | 7d: 26% (3d 9h)",
                                  "  ⏵⏵ bypass permissions on · 1 shell · ← 3 agents · ↓ to manage"])
        self.assertEqual(got["model"], "Sonnet 5.6")

    def test_window_for_later_generations(self):
        for m, want in (("claude-opus-5-6", 1_000_000), ("claude-sonnet-6", 1_000_000), ("claude-opus-10-1", 1_000_000),
                        ("claude-opus-4-8", 200_000), ("claude-haiku-5-5", 200_000)):
            self.assertEqual(mirror_ctx._model_window(m), want, m)


class TestPrice(unittest.TestCase):
    def test_new_model_priced_from_claude_cache(self):
        cenv.use(self)
        self.assertAlmostEqual(bs.cost_of("claude-opus-5-6", {"input_tokens": 1_000_000, "output_tokens": 1_000_000}), 24.0)
        self.assertIsNone(bs.cost_of("claude-opus-9", {"input_tokens": 1}))

    def test_long_prompt_tier(self):
        long_p = {"abovePromptTokens": 100_000, "inputTokens": 40, "outputTokens": 200, "promptCacheReadTokens": 2, "promptCacheWriteTokens": 50}
        cenv.use(self, costs={"claude-haiku-6": dict(cenv.RATE, longPrompt=long_p)})
        self.assertAlmostEqual(bs.cost_of("claude-haiku-6", {"input_tokens": 100_000}), 0.4)
        self.assertAlmostEqual(bs.cost_of("claude-haiku-6", {"input_tokens": 200_000}), 8.0)


CODEX = json.dumps({"models": [{"slug": "gpt-7-sol", "display_name": "GPT-7-Sol", "visibility": "list",
                                "supported_reasoning_levels": [{"effort": "low"}, {"effort": "ultra"}, {"effort": "bad one"}, "x"]},
                               {"slug": "gpt-hid", "display_name": "x", "visibility": "hide"},
                               {"slug": "a; rm", "display_name": "x", "visibility": "list"}]})
AGY = ("gemini-4-neon-high\tGemini Neon (High)\ngemini-4-neon-medium\tGemini Neon (Medium)\n"
       "gemini-pro-orchestrator\tOrchestrator (Carbon)\nclaude-opus-5-6-low\tClaude Opus 5.6 (Low)\n")


class TestCatalog(unittest.TestCase):
    def setUp(self):
        self.dir = cenv.use(self)
        p = mock.patch.object(cat, "_which", side_effect=lambda n: "/x/" + n)
        p.start()
        self.addCleanup(p.stop)

    def run_with(self, codex=(0, CODEX), agy=(0, AGY)):
        def run(cmd, **k):
            rc, out = codex if cmd[0].endswith("codex") else agy
            return subprocess.CompletedProcess(cmd, rc, out, "boom")
        with mock.patch.object(cat.subprocess, "run", side_effect=run):
            return cat.refresh()

    def test_collected_lists_replace_builtin(self):
        self.assertEqual(sw.models("codex"), sw._own("codex").MODELS)  # 还没采到过：内置兜底
        self.assertTrue(self.run_with())
        self.assertEqual(sw.models("codex"), ({"id": "gpt-7-sol", "label": "GPT-7-Sol", "arg": "gpt-7-sol"},))
        self.assertEqual(sw.models("agy"), ({"id": "gemini-4-neon", "label": "Gemini Neon", "arg": "gemini-4-neon-medium"},
                                            {"id": "claude-opus-5-6", "label": "Claude Opus 5.6", "arg": "claude-opus-5-6-low"}))

    def test_agy_levels_include_orchestrators_and_skip_old_files(self):
        self.assertEqual(cat.levels("agy"), ())
        self.run_with()
        self.assertEqual(cat.levels("agy"), (("gemini-4-neon", "Gemini Neon", ("medium", "high"), "medium"),
                                             ("gemini-pro-orchestrator", "Orchestrator (Carbon)", (), ""),
                                             ("claude-opus-5-6", "Claude Opus 5.6", ("low",), "low")))
        (self.dir / "catalog.json").write_text(json.dumps({"agy": [{"id": "g", "label": "G", "arg": "g-medium"}]}))  # 旧版文件没记档位
        self.assertEqual(cat.levels("agy"), ())
        self.assertEqual(sw.models("agy"), ({"id": "g", "label": "G", "arg": "g-medium"},))

    def test_codex_efforts_come_from_its_own_list(self):
        self.assertEqual(cat.efforts("codex"), {})
        self.run_with()
        self.assertEqual(cat.efforts("codex"), {"gpt-7-sol": ["low", "ultra"]})
        (self.dir / "catalog.json").write_text(json.dumps({"codex": [{"id": "g", "label": "G", "arg": "g"}]}))  # 旧版文件没记档位
        self.assertEqual(cat.efforts("codex"), {})

    def test_one_failure_keeps_its_last_result_and_is_logged(self):
        self.run_with()
        self.assertTrue(self.run_with(codex=(1, "")))
        self.assertEqual(sw.models("codex")[0]["id"], "gpt-7-sol")
        self.assertIn("exit=1", (self.dir / "catalog.log").read_text())
        self.assertFalse(self.run_with(codex=(0, "junk"), agy=(1, "")))
        self.assertEqual(sw.models("agy")[0]["label"], "Gemini Neon")

    def test_tampered_file_is_ignored(self):
        (self.dir / "catalog.json").write_text(json.dumps({"codex": [{"id": "x", "label": "x", "arg": "x\n/exit"}]}))
        self.assertEqual(sw.models("codex"), sw._own("codex").MODELS)


class LatestTest(unittest.TestCase):
    """新开、恢复、换会话都不带版本号启动，由 Claude Code 自己选最新版。"""

    def test_versioned_ids_become_family_alias(self):
        for old, want in (("claude-opus-5-5", "opus"), ("claude-opus-5-6", "opus"), ("claude-sonnet-5-5", "sonnet"),
                          ("claude-haiku-4-5-20251001", "haiku"), ("claude-opus-4-8[1m]", "opus[1m]")):
            self.assertEqual(cm.latest(old), want)

    def test_everything_else_is_untouched(self):
        for value in ("opus", "sonnet[1m]", "", None, "gpt-6.1-sol", "claude-nova-1", "claude-opus-5-6; rm"):
            self.assertEqual(cm.latest(value), value)

    def test_every_launch_path_uses_it(self):
        import tower_plugins.hub.dispatch.open_line_herdr as hd
        import tower_plugins.parking.park_resume as resume
        import tower_plugins.parking.park_resume_config as config
        want = ["--model", "opus", "--effort", "xhigh"]
        old = {"runtime": "claude", "model": "claude-opus-5-5", "effort": "xhigh"}
        self.assertEqual(hd.agent_args("claude", "claude-opus-5-6", "xhigh"), want)
        self.assertEqual(config._agent_args(old), want)
        self.assertEqual(resume.agent_args({**old, "session": "s1"}), ["--resume", "s1", *want])
        self.assertEqual(hd.agent_args("pi", "claude-opus-5-5", "high")[1], "claude-opus-5-5")  # 别的运行时不动


if __name__ == "__main__":
    unittest.main()
