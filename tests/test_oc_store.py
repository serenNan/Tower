"""oc_store 职责对应的回归测试；外部执行器均使用共享夹具。"""
import unittest
import json
from tests.oc_fakes import OcCase, CodexCase

class OcTest(OcCase):
    def test_readonly_dispatch_saves_answer_and_session(self):
        r = self.oc("s1", str(self.brief))
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.calls()[0]
        self.assertIn("plan", argv[argv.index("--agent") + 1])
        self.assertIn("找 x 在哪定义", argv[-1])
        self.assertIn("只读", argv[-1])
        self.assertIn("tokens 150", r.stdout)
        self.assertIn("结论在 a.py:3", r.stdout)
        self.assertNotIn("长长的过程", r.stdout)   # 屏幕只打 TL;DR
        self.assertNotIn("过程中的话", r.stdout)
        saved = (self.repo / ".local/handoff/oc-s1.md").read_text()
        self.assertIn("长长的过程", saved)
        self.assertNotIn("过程中的话", saved)      # 只落最后一条消息
        sessions = json.loads((self.repo / ".local/oc-sessions.json").read_text())
        self.assertEqual(sessions["s1"]["session"], "ses_fake1")
        self.assertNotIn("⚠", r.stdout)


    def test_ask_resumes_session_and_appends(self):
        self.oc("s1", str(self.brief))
        r = self.oc("s1", "--ask", "那 y 呢", FAKE_ANSWER="y 在 b.py:9")
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.calls()[1]
        self.assertEqual(argv[argv.index("--session") + 1], "ses_fake1")
        self.assertEqual(argv[-1], "那 y 呢")
        saved = (self.repo / ".local/handoff/oc-s1.md").read_text()
        self.assertIn("结论在 a.py:3", saved)
        self.assertIn("那 y 呢", saved)
        self.assertIn("y 在 b.py:9", saved)


    def test_ask_uses_live_pane_and_appends(self):
        self.oc("s1", str(self.brief), HERDR_ENV="1")
        r = self.oc("s1", "--ask", "那 y 呢", HERDR_ENV="1", FAKE_ANSWER="y 在 b.py:9")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = [json.loads(l) for l in self.herdr_log.read_text().splitlines()]
        self.assertEqual(calls[-2], ["agent", "get", "oc-s1"])
        self.assertEqual(calls[-1][:4], ["agent", "prompt", "oc-s1", "那 y 呢"])
        self.assertEqual(self.calls()[-1], ["export", "ses_fake1"])
        saved = (self.repo / ".local/handoff/oc-s1.md").read_text()
        self.assertIn("结论在 a.py:3", saved)
        self.assertIn("那 y 呢", saved)
        self.assertIn("y 在 b.py:9", saved)


    def test_empty_or_error_answer_does_not_overwrite(self):
        self.oc("s1", str(self.brief))
        out = self.repo / ".local/handoff/oc-s1.md"
        original = out.read_text()
        for env in ({"FAKE_ANSWER": ""}, {"FAKE_ERROR": "1"}, {"FAKE_RC": "2"}):
            with self.subTest(env=env):
                r = self.oc("s1", str(self.brief), **env)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(out.read_text(), original)




class CodexTest(CodexCase):
    def test_failed_completion_and_exec_preserve_answer(self):
        self.oc('s1', str(self.brief), HERDR_ENV='1')
        out = self.repo / '.local/handoff/oc-s1.md'
        original = out.read_text()
        for env in ({'FAKE_ERROR': '1'}, {'FAKE_ANSWER': ''}):
            with self.subTest(env=env):
                r = self.oc('s1', '--ask', 'q', HERDR_ENV='1', **env)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(out.read_text(), original)
        r = self.oc('s1', str(self.brief), FAKE_RC='2')
        self.assertEqual(r.returncode, 1)
        self.assertIn('⚠ codex', r.stdout)
        self.assertEqual(out.read_text(), original)


if __name__ == "__main__":
    unittest.main()
