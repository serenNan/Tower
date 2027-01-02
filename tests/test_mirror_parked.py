"""停放页签与恢复接口：台账用临时文件，herdr 和 tasks.py 调用全 mock。"""
import json, os, subprocess, sys, tempfile, threading, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.home.mirror_list as mirror_list
import tower_app.features.sessions.launch.mirror_new_session as new
import tower_plugins.parking.mirror_parked as parked
import tower_app.features.web.home.mirror_ui_hub as hub_ui


def line(tid='A', **over):
    rec = {'at': '2026-11-08T10:00', 'waiting_on': '客户', 'waiting_for': '回传 <样单>', 'next_step': '重抽',
           'remind_after_days': 3, 'runtime': 'claude', 'session': 'sess-1', 'model': 'opus', 'effort': 'medium',
           'cwd': over.pop('cwd', '/'), 'worktree': '', 'old_pane': 'w1:p1'}
    rec.update(over.pop('parked', {}))
    return dict({'id': tid, 'title': '等客户 & 样单', 'state': 'parked', 'pane': '', 'space': 'w1',
                 'hub': 'personal', 'agent': 'personal-a-ds', 'parked': rec}, **over)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.d / 'tasks.json'
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_TASKS_FILE': str(self.path)}))
        self.cwd = os.path.realpath(self.d)

    def write(self, *tasks):
        self.path.write_text(json.dumps({'tasks': list(tasks)}), encoding='utf-8')


class RowsTest(Base):
    def test_lines_only_parked_oldest_first(self):
        self.write(line('B', parked={'at': '2026-11-09T10:00'}), line('A'),
                   {'id': 'C', 'state': 'running', 'pane': 'w1:p3'}, {'id': 'D', 'state': 'parked'})
        self.assertEqual([t['id'] for t in parked.lines()], ['A', 'B'])

    def test_unreadable_ledger_gives_no_lines(self):
        self.assertEqual(parked.lines(), [])
        self.path.write_text('not json')
        self.assertEqual(parked.rows(), '')

    def test_row_shows_who_what_days_and_resume_button_escaped(self):
        self.write(line())
        now = parked.time.mktime(parked.time.strptime('2026-11-11T12:00', '%Y-%m-%dT%H:%M'))
        h = parked.rows(now)
        self.assertIn('data-hub="parked"', h)
        self.assertIn('data-resume="A"', h)
        self.assertIn('#A 等客户 &amp; 样单', h)
        self.assertIn('等客户：回传 &lt;样单&gt;', h)
        self.assertIn('停 3 天', h)
        self.assertIn('下一步：重抽', h)
        self.assertNotIn('<样单>', h)

    def test_side_has_parked_tab_with_count_and_rows(self):
        self.write(line(), line('B'))
        with mock.patch.object(mirror_list.prio, 'build', return_value=[]):
            h = mirror_list.side([], None)
        self.assertIn('data-hub-tab="parked"', h)
        self.assertIn('data-hub-count="parked">2<', h)
        self.assertEqual(h.count('data-resume='), 2)

    def test_no_parked_lines_no_tab(self):
        self.write({'id': 'C', 'state': 'running', 'pane': 'w1:p3'})
        with mock.patch.object(mirror_list.prio, 'build', return_value=[]):
            self.assertNotIn('data-hub-tab="parked"', mirror_list.side([], None))

    def test_js_knows_parked_and_all_tab_hides_parked_rows(self):
        self.assertIn('"parked"', hub_ui.JS)
        self.assertIn('el.dataset.hub!=="parked"', hub_ui.JS)
        self.assertIn('/sessions/resume', hub_ui.JS)
        self.assertIn('X-Board-Token', hub_ui.JS)


class ArgsTest(unittest.TestCase):
    def test_claude_resume_never_passes_worktree_again(self):
        """新 pane 的 cwd 已选定，无需再传 --worktree，避免重新选择工作树。"""
        wt = dict(line()['parked'], worktree='relay', model='', effort='')
        self.assertEqual(parked.agent_args(wt), ['--resume', 'sess-1'])


class ResumeTest(Base):
    def setUp(self):
        super().setUp()
        parked._RECENT.clear()
        self.calls, self.fail_cmd, self.unpark_rc = [], None, 0
        self.panes = [{'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1', 'cwd': self.cwd}]
        self.enterContext(mock.patch.object(new.subprocess, 'run', side_effect=self.cli))

    def cli(self, args, **kwargs):
        self.calls.append(list(args))
        if args[0] != 'herdr':
            return subprocess.CompletedProcess(args, self.unpark_rc, '{}', '写回失败' if self.unpark_rc else '')
        if args[1:3] == self.fail_cmd:
            return subprocess.CompletedProcess(args, 1, '', json.dumps({'error': {'code': 'boom'}}))
        if args[1:3] == ['pane', 'list']:
            result = {'panes': self.panes}
        elif args[1:3] == ['tab', 'create']:
            n = len(self.panes) + 1  # 每次都是新 pane，避免复用时误判成「无法确认唯一的新 pane」
            self.panes.append({'pane_id': f'w1:p{n}', 'tab_id': f'w1:t{n}', 'workspace_id': 'w1', 'cwd': self.cwd})
            result = {'tab': {'tab_id': f'w1:t{n}', 'workspace_id': 'w1'}, 'root_pane': self.panes[-1]}
        elif args[1:3] == ['agent', 'get']:
            pane = args[3] if len(args) > 3 else self.panes[-1]['pane_id']
            result = {'agent': {'pane_id': pane, 'agent_status': 'idle',
                                'agent_session': {'value': '/s/2026_abc-123.jsonl'}}}
        else:
            result = {'agent': {'interactive_ready': True, 'pane_id': self.panes[-1]['pane_id']}}
        return subprocess.CompletedProcess(args, 0, json.dumps({'result': result}), '')

    def herdr(self, *head):
        return [c for c in self.calls if c[0] == 'herdr' and c[1:3] == list(head)]

    def other(self):
        return [c for c in self.calls if c[0] != 'herdr']

    def resume(self, tid='A', **mode):
        code, body = parked.resume(dict({'id': tid}, **mode))
        return code, json.loads(body)

    def test_resume_starts_original_session_then_writes_ledger(self):
        self.write(line(cwd=self.cwd))
        code, body = self.resume()
        self.assertEqual((code, body['pane'], body['url']), (201, 'w1:p2', '/s/w1%3Ap2'))
        tab = self.herdr('tab', 'create')[0]
        self.assertEqual(tab[tab.index('--cwd') + 1], self.cwd)
        start = self.herdr('agent', 'start')[0]
        self.assertEqual(start[3:8], ['personal-a-ds', '--kind', 'claude', '--pane', 'w1:p2'])
        self.assertEqual(start[start.index('--') + 1:], ['--resume', 'sess-1', '--model', 'opus', '--effort', 'medium'])
        unpark = self.other()[0]
        self.assertEqual(unpark[2:], ['unpark', 'A', '--pane', 'w1:p2', '--session', 'abc-123'])
        self.assertTrue(unpark[1].endswith('tower_app/tasks.py'))

    def test_runtime_specific_resume_arguments(self):
        cases = {'codex': ['resume', 'sess-1', '-m', 'opus', '-c', 'model_reasoning_effort=medium'],
                 'pi': ['--session', 'sess-1', '--model', 'opus']}
        for runtime, want in cases.items():
            with self.subTest(runtime=runtime):
                self.assertEqual(parked.agent_args(dict(line()['parked'], runtime=runtime)), want)

    def test_option_like_or_odd_values_never_reach_the_command_line(self):
        rec = dict(line()['parked'], model='--dangerously-skip', effort='a b', worktree='-x')
        self.assertEqual(parked.agent_args(rec), ['--resume', 'sess-1'])
        self.write(line(cwd=self.cwd, parked={'session': '--help'}))
        self.assertEqual(self.resume()[0], 400)
        self.assertEqual(self.calls, [])

    def test_rejects_bad_request_unknown_line_and_missing_directory_without_touching_herdr(self):
        self.write(line('A', cwd=str(self.d / 'gone')), line('B', cwd=self.cwd, parked={'runtime': 'opencode'}),
                   line('C', cwd=self.cwd, space='bad space'))
        self.assertEqual(parked.resume({'id': 'A', 'x': 1})[0], 400)
        self.assertEqual(parked.resume(['A'])[0], 400)
        self.assertEqual(self.resume('Z')[0], 404)
        for tid in 'ABC':
            self.assertEqual(self.resume(tid)[0], 400, tid)
        self.assertEqual(self.calls, [])

    def test_agent_start_failure_leaves_ledger_alone(self):
        self.write(line(cwd=self.cwd))
        self.fail_cmd = ['agent', 'start']
        code, body = self.resume()
        self.assertEqual(code, 502)
        self.assertEqual(body['pane'], 'w1:p2')
        self.assertEqual(self.other(), [])

    def test_ledger_write_failure_is_reported_with_pane(self):
        self.write(line(cwd=self.cwd))
        self.unpark_rc = 1
        code, body = self.resume()
        self.assertEqual((code, body['pane']), (502, 'w1:p2'))
        self.assertIn('台账', body['error'])

    def test_repeat_click_reuses_result_and_starts_once(self):
        self.write(line(cwd=self.cwd))
        self.assertEqual(self.resume(), self.resume())
        self.assertEqual(len(self.herdr('agent', 'start')), 1)

    def test_concurrent_clicks_start_only_one_session(self):
        """P2-2 反例：ThreadingHTTPServer 下两个并发 POST 不能各起一个会话（会留孤儿 pane 与孤儿会话）。"""
        import threading
        self.write(line(cwd=self.cwd))
        started = threading.Event()
        real = self.cli

        def slow(args, **kwargs):
            if args[1:3] == ['agent', 'start']:
                started.set()
                time.sleep(0.15)  # 让另一个线程有机会挤进来
            return real(args, **kwargs)
        with mock.patch.object(new.subprocess, 'run', side_effect=slow):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.resume)
            started.wait(2)
            with ThreadPoolExecutor(max_workers=1) as pool2:  # 第一个还没结束就再点一次
                second = pool2.submit(self.resume).result()
            first = first.result()
        self.assertEqual(len(self.herdr('agent', 'start')), 1)  # 只许真起一次
        self.assertEqual(first, second)  # 后到的拿到在途拒绝，不是又起一个

    def test_failure_result_is_reused_not_restarted(self):
        """失败时新 pane 已保留：重复请求要复用那次失败结果，不能又开一个孤儿窗口。"""
        self.write(line(cwd=self.cwd))
        self.fail_cmd = ['agent', 'start']
        first = self.resume()
        second = self.resume()
        self.assertEqual(first, second)
        self.assertEqual(first[0], 502)
        self.assertEqual(len(self.herdr('agent', 'start')), 1)

    def test_taken_agent_name_falls_back_to_generated_name(self):
        self.write(line(cwd=self.cwd))
        real, seen = self.cli, []

        def cli(args, **kwargs):
            if args[1:3] == ['agent', 'start'] and not seen:
                seen.append(args[3])
                self.calls.append(list(args))
                return subprocess.CompletedProcess(args, 1, '', json.dumps({'error': {'code': 'agent_name_taken'}}))
            return real(args, **kwargs)
        with mock.patch.object(new.subprocess, 'run', side_effect=cli):
            code, _ = self.resume()
        starts = self.herdr('agent', 'start')
        self.assertEqual((code, len(starts), starts[0][3]), (201, 2, 'personal-a-ds'))
        self.assertTrue(starts[1][3].startswith('tower-'))


if __name__ == '__main__':
    unittest.main()
