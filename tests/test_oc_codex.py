"""oc_codex 职责对应的回归测试；外部执行器均使用共享夹具。"""
import unittest
import json
import os
import subprocess
import sys
import importlib.util
from unittest.mock import patch
from tests.oc_fakes import CodexCase, SCRIPT, FAKE_TURN

class CodexTest(CodexCase):
    def test_stalled_completed_log_returns_answer(self):
        for stream in ('stdout', 'stderr'):
            with self.subTest(stream=stream):
                r = self.oc('s1', str(self.brief), HERDR_ENV='1', FAKE_STALLED=stream)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('结论在 a.py:3', r.stdout)
                self.assertFalse(self.record()['pending'])
                self.assertEqual(self.record()['session'], 'codex-fake1')
                self.assertFalse(any(c[:2] == ['agent', 'wait'] for c in self.pane_calls()))


    def test_stalled_waits_for_log_completion(self):
        r = self.oc('s1', str(self.brief), HERDR_ENV='1', FAKE_STALLED='stderr',
                    FAKE_RUNNING='1', FAKE_FINISH_ON_WAIT='1', OC_TIMEOUT='0.8')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('结论在 a.py:3', r.stdout)
        waits = [c for c in self.pane_calls() if c[:2] == ['agent', 'wait']]
        self.assertTrue(waits)
        self.assertEqual(waits[0][:4], ['agent', 'wait', 'oc-s1', '--timeout'])
        self.assertGreater(int(waits[0][4]), 0)
        self.assertLess(int(waits[0][4]), 800)


    def test_stalled_timeout_archives_session_for_collect(self):
        r = self.oc('s1', str(self.brief), HERDR_ENV='1', FAKE_STALLED='stdout',
                    FAKE_RUNNING='1', FAKE_WAIT_ERROR='1', OC_TIMEOUT='0.4')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('还在跑，稍后 `oc s1 --collect`', r.stdout)
        self.assertNotIn('⚠', r.stdout)
        self.assertTrue(self.record()['pending'])
        self.assertEqual(self.record()['session'], 'codex-fake1')
        self.assertTrue(any(c[:2] == ['agent', 'wait'] for c in self.pane_calls()))
        self.assertEqual(sum(c[:2] == ['agent', 'prompt'] for c in self.pane_calls()), 1)
        self.finish()
        r = self.oc('s1', '--collect', HERDR_ENV='0')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('最后的回答', r.stdout)


    def test_stalled_idle_poll_interval_defaults_to_two_seconds_and_can_override(self):
        sys.path.insert(0, str(SCRIPT.parent))
        spec = importlib.util.spec_from_file_location('tower_app.features.sessions.runtimes.oc_codex', SCRIPT.parents[3] / 'tower_app/features/sessions/runtimes/oc_codex.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        stalled = subprocess.CompletedProcess([], 1,
            '{"error":{"code":"agent_prompt_stalled"}}', '')
        pending = ({'complete': False}, 0, '', True)
        for override, expected in ((None, 2), ('0.01', 0.01)):
            with self.subTest(override=override), patch.dict(os.environ, OC_TIMEOUT='3'):
                os.environ.pop('OC_POLL_INTERVAL', None)
                if override is not None:
                    os.environ['OC_POLL_INTERVAL'] = override
                with patch.object(module, 'execute', return_value=stalled), \
                     patch.object(module, 'collect_result', return_value=pending), \
                     patch.object(module.time, 'monotonic', side_effect=[0, 0, 0, 3]), \
                     patch.object(module.time, 'sleep') as sleep:
                    result = module.pane_prompt(self.repo,
                        {'engine': 'codex', 'herdr_agent': 'oc-s1'}, '任务')
                self.assertTrue(result[-1])
                sleep.assert_called_once_with(expected)


    def test_second_pane_splits_below_latest_live_pane(self):
        self.assertEqual(self.oc('s1', str(self.brief), HERDR_ENV='1').returncode, 0)
        r = self.oc('s2', str(self.brief), HERDR_ENV='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        splits = [c for c in self.pane_calls() if c[:2] == ['pane', 'split']]
        self.assertEqual(splits[-1], ['pane', 'split', '--pane', 'pane_fake', '--direction',
            'down', '--cwd', str(self.repo), '--no-focus'])


    def test_dead_panes_are_ignored_and_live_pane_get_is_fallback(self):
        self.seed_panes([('s2', 'p2', 2), ('s1', 'p1', 1), ('dead', 'gone', 3)])
        r = self.oc('fresh', str(self.brief), HERDR_ENV='1',
                    FAKE_DEAD_AGENTS='["oc-s1", "oc-s2", "oc-dead"]', FAKE_DEAD_PANES='["gone"]')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        split = next(c for c in self.pane_calls() if c[:2] == ['pane', 'split'])
        self.assertEqual(split[2:6], ['--pane', 'p2', '--direction', 'down'])
        self.assertIn(['pane', 'get', 'p2'], self.pane_calls())


    def test_no_live_panes_split_to_callers_right(self):
        self.seed_panes([('dead', 'gone', 1)])
        r = self.oc('s1', str(self.brief), HERDR_ENV='1',
                    FAKE_DEAD_AGENTS='["oc-dead"]', FAKE_DEAD_PANES='["gone"]')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        split = next(c for c in self.pane_calls() if c[:2] == ['pane', 'split'])
        self.assertEqual(split[2:6], ['--pane', 'caller', '--direction', 'right'])


    def test_three_panes_close_oldest_idle_before_split(self):
        self.seed_panes([('new', 'p3', 3), ('old', 'p1', 1), ('middle', 'p2', 2)])
        r = self.oc('s1', str(self.brief), HERDR_ENV='1', FAKE_STATUSES='{"oc-old":"running"}')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self.pane_calls()
        self.assertIn(['pane', 'close', 'p2'], calls)
        self.assertNotIn(['pane', 'close', 'p1'], calls)
        self.assertLess(calls.index(['pane', 'close', 'p2']), next(i for i, c in enumerate(calls) if c[:2] == ['pane', 'split']))
        records = json.loads((self.repo / '.local/oc-sessions.json').read_text())
        self.assertTrue(records['middle']['closed'])
        self.assertNotIn('pane', records['middle'])
        split = next(c for c in calls if c[:2] == ['pane', 'split'])
        self.assertEqual(split[2:6], ['--pane', 'p3', '--direction', 'down'])


    def test_three_busy_panes_are_preserved(self):
        self.seed_panes([('a', 'p1', 1), ('b', 'p2', 2), ('c', 'p3', 3)])
        r = self.oc('s1', str(self.brief), HERDR_ENV='1',
                    FAKE_STATUSES='{"oc-a":"running","oc-b":"running","oc-c":"running"}')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(any(c[:2] == ['pane', 'close'] for c in self.pane_calls()))
        self.assertTrue(any(c[:2] == ['pane', 'split'] for c in self.pane_calls()))


    def test_idle_detection_cannot_close_unfinished_codex_turns(self):
        self.seed_panes([('a', 'p1', 1), ('b', 'p2', 2), ('c', 'p3', 3)])
        store = self.repo / '.local/oc-sessions.json'
        records = json.loads(store.read_text())
        for record in records.values():
            record['pending'] = True
        store.write_text(json.dumps(records))
        r = self.oc('s1', str(self.brief), HERDR_ENV='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(any(c[:2] == ['pane', 'close'] for c in self.pane_calls()))


    def test_background_exec_and_resume(self):
        r = self.oc('s1', str(self.brief))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('tokens 150', r.stdout)
        args = self.calls()[0]
        self.assertEqual(args[:2], ['exec', '--json'])
        self.assertEqual(args[args.index('-C') + 1], str(self.repo))
        self.assertEqual(args[args.index('-m') + 1], 'gpt-6.1-sol')
        self.assertEqual(args[args.index('--sandbox') + 1], 'read-only')
        self.assertIn('model_reasoning_effort="medium"', args)
        self.assertIn(['-c', 'check_for_update_on_startup=false'], [args[i:i+2] for i in range(len(args)-1)])
        self.assertEqual(self.record()['session'], 'codex-fake1')
        r = self.oc('s1', '--ask', '那 y 呢', FAKE_ANSWER='y 在 b.py:9', OC_ENGINE='opencode')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.calls()[-1][-3:], ['resume', 'codex-fake1', '那 y 呢'])
        args = self.calls()[-1]
        self.assertIn(['-c', 'check_for_update_on_startup=false'], [args[i:i+2] for i in range(len(args)-1)])
        saved = (self.repo / '.local/handoff/oc-s1.md').read_text()
        self.assertIn('结论在 a.py:3', saved)
        self.assertIn('y 在 b.py:9', saved)
        self.assertFalse(self.herdr_log.exists())


    def test_pane_dispatch_and_collect(self):
        r = self.oc('s1', str(self.brief), HERDR_ENV='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self.pane_calls()
        self.assertEqual(calls[1], ['agent', 'start', 'oc-s1', '--kind', 'codex', '--pane',
            'pane_fake', '--timeout', '60000', '--', '-m', 'gpt-6.1-sol', '-c',
            'model_reasoning_effort="medium"', '-c', 'check_for_update_on_startup=false', '--sandbox', 'read-only'])
        self.assertEqual(calls[-1], ['agent', 'get', 'oc-s1'])
        self.assertIn('结论在 a.py:3', r.stdout)
        self.assertIn('tokens 150', r.stdout)
        self.assertNotIn('过程中的话', r.stdout)
        self.assertEqual(self.record()['pane'], 'pane_fake')
        self.assertFalse(self.log.exists())
        self.assertEqual(self.oc('s1', '--collect', HERDR_ENV='0').returncode, 0)


    def test_idle_without_completion_stays_pending_and_collect_finishes(self):
        r = self.oc('s1', str(self.brief), HERDR_ENV='1', FAKE_RUNNING='1', FAKE_TOUCH=str(self.repo / 'made.py'))
        self.assertIn('还在跑', r.stdout)
        self.assertTrue(self.record()['pending'])
        self.assertFalse((self.repo / '.local/handoff/oc-s1.md').exists())
        self.assertIn('还在跑', self.oc('s1', '--collect').stdout)
        self.finish()
        r = self.oc('s1', '--collect')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('最后的回答', r.stdout)
        self.assertIn('⚠⚠', r.stdout)
        self.assertFalse(self.record()['pending'])


    def test_ask_uses_original_pane_and_ignores_old_completion(self):
        self.assertEqual(self.oc('s1', str(self.brief), HERDR_ENV='1').returncode, 0)
        r = self.oc('s1', '--ask', '新问题', HERDR_ENV='1', FAKE_RUNNING='1')
        self.assertIn('还在跑', r.stdout)
        self.assertEqual(sum(c[:2] == ['pane', 'split'] for c in self.pane_calls()), 1)
        self.assertIn(['agent', 'prompt', 'oc-s1', '新问题', '--wait', '--timeout', '10000'], self.pane_calls())
        self.finish()
        r = self.oc('s1', '--collect')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        saved = (self.repo / '.local/handoff/oc-s1.md').read_text()
        self.assertIn('新问题', saved)
        self.assertIn('最后的回答', saved)
        r = self.oc('s1', '--ask', '再问', HERDR_ENV='1', FAKE_ANSWER='新答案')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('新答案', r.stdout)


    def test_missing_log_or_timeout_stays_pending(self):
        for env in ({'FAKE_NO_LOG': '1'}, {'FAKE_WAIT_TIMEOUT': '1', 'FAKE_RUNNING': '1'}):
            with self.subTest(env=env):
                r = self.oc('s1', str(self.brief), HERDR_ENV='1', **env)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('还在跑', r.stdout)


    def test_start_retries_once(self):
        r = self.oc('s1', str(self.brief), HERDR_ENV='1', FAKE_START_FAIL='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sum(c[:2] == ['agent', 'start'] for c in self.pane_calls()), 2)
        r = self.oc('other', str(self.brief), HERDR_ENV='1', FAKE_START_FAIL='1', FAKE_START_ALWAYS_FAIL='1')
        self.assertEqual(r.returncode, 1)
        self.assertEqual(sum(c[:2] == ['agent', 'start'] for c in self.pane_calls()), 4)
        self.assertIn('pane pane_fake2', r.stdout)
        self.assertIn('herdr agent: 1', r.stdout)


    def test_write_and_effort_overrides(self):
        wt = self.tmp / 'wt'
        subprocess.run(['git', '-C', str(self.repo), 'worktree', 'add', '-q', str(wt)], check=True, capture_output=True)
        for pane in ('0', '1'):
            for effort in ('high', 'low'):
                with self.subTest(pane=pane, effort=effort):
                    env = {} if effort == 'high' else {'OC_EFFORT': effort, 'OC_MODEL': 'custom-model'}
                    r = self.oc('w1', '--write', str(self.brief), cwd=wt, HERDR_ENV=pane, **env)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    args = next(c for c in reversed(self.pane_calls()) if c[:2] == ['agent', 'start']) if pane == '1' else self.calls()[-1]
                    self.assertIn(f'model_reasoning_effort="{effort}"', args)
                    self.assertIn(['-c', 'check_for_update_on_startup=false'], [args[i:i+2] for i in range(len(args)-1)])
                    self.assertEqual(args[args.index('--sandbox') + 1], 'workspace-write')
                    self.assertEqual(args[args.index('-m') + 1], 'custom-model' if env else 'gpt-6.1-sol')
        r = self.oc('s1', str(self.brief), OC_EFFORT='low')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('model_reasoning_effort="low"', self.calls()[-1])


    def test_dead_pane_resumes_in_background(self):
        self.oc('s1', str(self.brief), HERDR_ENV='1')
        r = self.oc('s1', '--ask', '追问', HERDR_ENV='1', FAKE_DEAD='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.calls()[-1][-3:], ['resume', 'codex-fake1', '追问'])


    def test_collect_ignores_partial_json_and_other_turn_completion(self):
        self.oc('s1', str(self.brief), HERDR_ENV='1', FAKE_RUNNING='1')
        with self.rollout.open('a') as f:
            f.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'task_complete',
                'turn_id': 'old-turn', 'last_agent_message': '旧答案'}}) + '\n')
            f.write('{"type":')
        self.assertIn('还在跑', self.oc('s1', '--collect').stdout)
        with self.rollout.open('a') as f:
            f.write('"event_msg","payload":{"type":"token_count","info":null}}\n')
        self.finish()
        r = self.oc('s1', '--collect')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('最后的回答', r.stdout)
        self.assertNotIn('旧答案', r.stdout)


    def test_home_fallback_and_missing_session_then_collect(self):
        self.env.pop('CODEX_HOME')
        self.env['FAKE_TURN'] = FAKE_TURN.replace("os.environ['CODEX_HOME']", "str(Path.home() / '.codex')")
        self.env['FAKE_DEAD'] = '1'
        r = self.oc('s1', str(self.brief), HERDR_ENV='1')
        self.assertEqual(r.returncode, 1)
        self.assertIsNone(self.record()['session'])
        r = self.oc('s1', '--collect', FAKE_DEAD='')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.record()['session'], 'codex-fake1')


    def test_background_timeout_and_failed_turn_save_session(self):
        r = self.oc('s1', str(self.brief), OC_TIMEOUT='3', FAKE_SLEEP='6')  # 机器忙时半秒还没起来
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.record()['session'], 'codex-fake1')
        r = self.oc('s1', '--ask', 'q', FAKE_ERROR='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('出错了', r.stdout)
        self.assertFalse((self.repo / '.local/handoff/oc-s1.md').exists())


if __name__ == "__main__":
    unittest.main()
