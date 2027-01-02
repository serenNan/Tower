"""标识解析回归：只列清单、唯一匹配、回查身份；不调用真实 herdr。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import tower_app.features.sessions.resident.resident_restart_identity as identity
import tower_app.features.sessions.resident.resident_restart_runtime as runtime


class ResolveTests(unittest.TestCase):
    """会换代的标识必须列清单唯一匹配；其余三台仍按精确名。"""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.system = runtime.System(Path(self.directory.name))

    def agent(self, name):
        return {"name": name, "agent": "claude", "pane_id": "w9:p8R",
                "agent_session": {"value": "sid-" + name}}

    def test_exact_name_hits_without_scanning_agent_list(self):
        self.system.call = Mock(return_value={"agent": self.agent("deploy-desk")})
        resolved = identity.resolve(self.system, "deploy-desk")
        self.assertEqual(resolved["name"], "deploy-desk")
        self.assertEqual([c.args[:2] for c in self.system.call.call_args_list],
                         [("agent", "get")])


    def test_unique_numeric_suffix_is_reverified_with_actual_name(self):
        actual = self.agent("herdr-module-subset-3")
        self.system.call = Mock(side_effect=[
            {"agents": [actual]}, {"agent": actual}])
        resolved = identity.resolve(self.system, "herdr-module-subset")
        self.assertEqual(resolved["name"], "herdr-module-subset-3")
        calls = [c.args for c in self.system.call.call_args_list]
        self.assertEqual(calls[0], ("agent", "list"))
        self.assertEqual(calls[1], ("agent", "get", "herdr-module-subset-3"))


    def test_zero_match_skips_and_reports_missing_names(self):
        agents = [{"agent": "claude", "pane_id": "w9:p1"},
                  {"name": "herdr-modulesync", "agent": "claude"}]
        self.system.call = Mock(return_value={"agents": agents})
        with self.assertRaisesRegex(ValueError, "未匹配.*1 个缺 name"):
            identity.resolve(self.system, "herdr-module-subset")
        self.assertEqual(self.system.call.call_count, 1)


    def test_multiple_matches_skip_and_name_every_candidate(self):
        agents = [self.agent("herdr-module-subset-3"), self.agent("herdr-module-subset-4")]
        self.system.call = Mock(return_value={"agents": agents})
        with self.assertRaisesRegex(ValueError,
                                    "命中多个（herdr-module-subset-3, herdr-module-subset-4）"):
            identity.resolve(self.system, "herdr-module-subset")
        self.assertEqual([c.args[:2] for c in self.system.call.call_args_list],
                         [("agent", "list")])


    def test_similar_names_and_other_kinds_never_match(self):
        for name, kind in (("herdr-module-subset-backup", "claude"),
                           ("herdr-module-subset-b", "claude"),
                           ("xherdr-module-subset-3", "claude"),
                           ("herdr-module-subset-3", "codex")):
            with self.subTest(name=name, kind=kind):
                self.system.call = Mock(return_value={
                    "agents": [{"name": name, "agent": kind}]})
                with self.assertRaisesRegex(ValueError, "未匹配"):
                    identity.resolve(self.system, "herdr-module-subset")


    def test_recheck_failure_never_falls_back_to_listed_data(self):
        not_found = runtime.HerdrError("herdr agent get 失败（1）", "agent_not_found")
        self.system.call = Mock(side_effect=[
            {"agents": [self.agent("herdr-module-subset-3")]}, not_found])
        with self.assertRaises(runtime.HerdrError):
            identity.resolve(self.system, "herdr-module-subset")
        self.assertEqual([c.args[:2] for c in self.system.call.call_args_list],
                         [("agent", "list"), ("agent", "get")])


    def test_bare_and_suffixed_names_together_are_ambiguous(self):
        not_found = runtime.HerdrError("herdr agent get 失败（1）", "agent_not_found")
        self.system.call = Mock(side_effect=[
            {"agents": [self.agent("herdr-module-subset"),
                        self.agent("herdr-module-subset-3")]}])
        with self.assertRaises(ValueError) as caught:
            identity.resolve(self.system, "herdr-module-subset")
        message = str(caught.exception)
        self.assertIn("herdr-module-subset", message)
        self.assertIn("herdr-module-subset-3", message)
        # 裸名存在也不能绕过歧义判定：不先 get 裸名，直接列清单。
        self.assertEqual([c.args[:2] for c in self.system.call.call_args_list],
                         [("agent", "list")])


    def test_bare_name_alone_is_resolved_after_listing(self):
        bare = self.agent("herdr-module-subset")
        self.system.call = Mock(side_effect=[
            {"agents": [bare]}, {"agent": bare}])
        self.assertEqual(identity.resolve(self.system, "herdr-module-subset"), bare)


    def test_daily_generation_rechecked_and_ambiguity_rejected(self):
        name = 'herdr-daily-desk'
        current = self.agent(name + '-5')
        self.system.call = Mock(side_effect=[{'agents': [current]}, {'agent': current}])
        self.assertEqual(identity.resolve(self.system, name), current)
        self.system.call = Mock(return_value={'agents': [current, self.agent(name)]})
        with self.assertRaisesRegex(ValueError, '命中多个'):
            identity.resolve(self.system, name)



if __name__ == "__main__":
    unittest.main()
