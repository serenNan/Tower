"""oc_opencode 职责对应的回归测试；外部执行器均使用共享夹具。"""
import unittest
import json
from tests.oc_fakes import OcCase

class OcTest(OcCase):
    def test_attach_env_passed(self):
        self.oc("s1", str(self.brief), OC_ATTACH="http://127.0.0.1:4096")
        argv = self.calls()[0]
        self.assertEqual(argv[argv.index("--attach") + 1], "http://127.0.0.1:4096")


    def test_opencode_failure_warns(self):
        r = self.oc("s1", str(self.brief), FAKE_RC="2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("⚠ opencode", r.stdout)


    def test_pane_dispatch_and_export(self):
        self.env.pop("OC_TIMEOUT")
        r = self.oc("s1", str(self.brief), "--dir", str(self.repo), cwd=self.tmp,
                    HERDR_ENV="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = [json.loads(l) for l in self.herdr_log.read_text().splitlines()]
        self.assertEqual(calls[0], ["pane", "split", "--pane", "caller", "--direction", "right",
                                   "--cwd", str(self.repo), "--no-focus"])
        self.assertEqual(calls[1], ["agent", "start", "oc-s1", "--kind", "opencode", "--pane",
                                   "pane_fake", "--timeout", "60000", "--", "-m", "openai/gpt-6.1-sol", "--agent", "plan"])
        self.assertEqual(calls[2][:3], ["agent", "prompt", "oc-s1"])
        self.assertIn("只读", calls[2][3])
        self.assertIn(self.brief.read_text(), calls[2][3])
        self.assertEqual(calls[2][-3:], ["--wait", "--timeout", "540000"])
        self.assertEqual(self.calls(), [["session", "list", "--format", "json"], ["export", "ses_fake1"]])
        record = json.loads((self.repo / ".local/oc-sessions.json").read_text())["s1"]
        self.assertEqual(record["pane"], "pane_fake")
        self.assertEqual(record["herdr_agent"], "oc-s1")
        self.assertEqual(record["session"], "ses_fake1")
        self.assertIn("结论在 a.py:3", r.stdout)
        saved = (self.repo / ".local/handoff/oc-s1.md").read_text()
        self.assertIn("第二个文本片段", saved)
        self.assertNotIn("旧回答", saved)
        self.assertNotIn("用户的话", saved)
        self.assertNotIn("工具内容", saved)
        self.assertNotIn("长长的过程", r.stdout)


    def test_pane_timeout_then_collect_checks_original_fingerprint(self):
        for no_session in ("", "1"):
            with self.subTest(no_session=no_session):
                slug = "late" if no_session else "s1"
                r = self.oc(slug, str(self.brief), HERDR_ENV="1", FAKE_WAIT_TIMEOUT="1",
                            FAKE_NO_SESSION=no_session, FAKE_TOUCH=str(self.repo / f"{slug}.txt"))
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(f"还在跑，稍后 `oc {slug} --collect`", r.stdout)
                self.assertNotIn("⚠⚠", r.stdout)
                self.assertFalse((self.repo / f".local/handoff/oc-{slug}.md").exists())
                self.assertEqual(self.calls()[-1], ["session", "list", "--format", "json"])
                r = self.oc(slug, "--collect", HERDR_ENV="1")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("⚠⚠", r.stdout)
                self.assertIn("结论在 a.py:3", r.stdout)


    def test_dead_agent_falls_back_to_background(self):
        self.oc("s1", str(self.brief), HERDR_ENV="1")
        r = self.oc("s1", "--ask", "q", HERDR_ENV="1", FAKE_DEAD="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.calls()[-1]
        self.assertEqual(argv[0], "run")
        self.assertEqual(argv[argv.index("--session") + 1], "ses_fake1")


    def test_background_timeout_saves_session_and_checks_fingerprint(self):
        r = self.oc("s1", str(self.brief), OC_TIMEOUT="1", FAKE_SLEEP="1",
                    FAKE_TOUCH=str(self.repo / "new.txt"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("⚠⚠", r.stdout)
        record = json.loads((self.repo / ".local/oc-sessions.json").read_text())["s1"]
        self.assertEqual(record["session"], "ses_fake1")


    def test_collect_export_error_preserves_file(self):
        self.oc("s1", str(self.brief), HERDR_ENV="1")
        out = self.repo / ".local/handoff/oc-s1.md"
        original = out.read_text()
        for env in ({"FAKE_EXPORT_RC": "1"}, {"FAKE_ANSWER": ""}, {"FAKE_EXPORT_ERROR": "出错了"}):
            with self.subTest(env=env):
                r = self.oc("s1", "--collect", **env)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(out.read_text(), original)


    def test_export_uses_file_for_large_session(self):
        self.assertEqual(self.oc('s1', str(self.brief), HERDR_ENV='1').returncode, 0)
        answer = '## TL;DR\n大会话\n\n## 详情\n' + 'x' * 500000
        r = self.oc('s1', '--collect', FAKE_LARGE='1', FAKE_REQUIRE_FILE='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(answer, (self.repo / '.local/handoff/oc-s1.md').read_text())


    def test_opencode_effort(self):
        for effort in ('medium', 'low'):
            env = {} if effort == 'medium' else {'OC_EFFORT': effort}
            self.assertEqual(self.oc('s1', str(self.brief), **env).returncode, 0)
            args = self.calls()[-1]
            self.assertEqual(args[args.index('--variant') + 1], effort)


if __name__ == "__main__":
    unittest.main()
