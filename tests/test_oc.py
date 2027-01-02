"""oc 职责对应的回归测试；外部执行器均使用共享夹具。"""
import unittest
import json
from tests.oc_fakes import OcCase, CodexCase

class OcTest(OcCase):
    def test_ask_unknown_slug_fails(self):
        r = self.oc("nope", "--ask", "q")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.log.exists())


    def test_missing_brief(self):
        self.assertNotEqual(self.oc("s1", str(self.tmp / "nofile")).returncode, 0)
        self.assertNotEqual(self.oc("s1").returncode, 0)


    def test_slug_normalized_and_truncated(self):
        slug = "UP.Per / 非法" + "X" * 40
        r = self.oc(slug, str(self.brief), HERDR_ENV="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = [json.loads(l) for l in self.herdr_log.read_text().splitlines()]
        name = calls[1][2]
        self.assertRegex(name, r"^[a-z][a-z0-9_-]{0,31}$")
        self.assertEqual(len(name), 32)
        self.assertTrue(name.startswith("oc-up-per"))
        self.assertTrue((self.repo / f".local/handoff/{name}.md").exists())


    def test_background_never_calls_herdr(self):
        self.assertEqual(self.oc("s1", str(self.brief), HERDR_ENV="0").returncode, 0)
        self.assertFalse(self.herdr_log.exists())


    def test_pane_prompt_error_is_not_timeout(self):
        r = self.oc("s1", str(self.brief), HERDR_ENV="1", FAKE_PROMPT_ERROR="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("还在跑", r.stdout)




class CodexTest(CodexCase):
    def test_redispatch_same_slug_closes_old_pane_before_opening_new(self):
        r = self.oc('s1', str(self.brief), HERDR_ENV='1', FAKE_RUNNING='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        offset = len(self.pane_calls())
        r = self.oc('s1', str(self.brief), HERDR_ENV='1', FAKE_STATUSES='{"oc-s1":"running"}')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self.pane_calls()[offset:]
        self.assertIn(['pane', 'close', 'pane_fake'], calls)
        split_index = next(i for i, c in enumerate(calls) if c[:2] == ['pane', 'split'])
        self.assertLess(calls.index(['pane', 'close', 'pane_fake']), split_index)
        self.assertEqual(calls[split_index][2:6], ['--pane', 'caller', '--direction', 'right'])
        self.assertEqual(self.record()['pane'], 'pane_fake2')
        self.assertFalse(self.record().get('closed', False))


    def test_close_removes_handles_preserves_answer_and_session(self):
        self.oc('s1', str(self.brief), HERDR_ENV='1')
        out = self.repo / '.local/handoff/oc-s1.md'
        original = out.read_text()
        r = self.oc('s1', '--close', HERDR_ENV='0')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(r.stdout.splitlines()), 1)
        self.assertIn(['pane', 'close', 'pane_fake'], self.pane_calls())
        self.assertNotIn('pane', self.record())
        self.assertNotIn('herdr_agent', self.record())
        self.assertEqual(self.record()['session'], 'codex-fake1')
        self.assertEqual(out.read_text(), original)
        count = len(self.pane_calls())
        self.assertEqual(self.oc('s1', '--close').returncode, 0)
        self.assertEqual(len(self.pane_calls()), count)


    def test_close_dead_or_unknown_slug_is_noop(self):
        self.seed_panes([('s1', 'gone', 1)])
        r = self.oc('s1', '--close', FAKE_DEAD='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn('pane', self.record())
        self.assertFalse(any(c[:2] == ['pane', 'close'] for c in self.pane_calls()))
        self.assertEqual(self.oc('unknown', '--close').returncode, 0)


    def test_close_failure_keeps_handles(self):
        self.seed_panes([('s1', 'p1', 1)])
        r = self.oc('s1', '--close', FAKE_CLOSE_ERROR='1')
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.record()['pane'], 'p1')


if __name__ == "__main__":
    unittest.main()
