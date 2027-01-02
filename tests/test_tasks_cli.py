"""CLI入口与命令上下文的兼容约束。"""
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
from tests.test_tasks import TasksTestCase
from tower_app import tasks


class TasksCliTest(TasksTestCase):
    def test_command_module_uses_public_api_patch_points(self):
        commands = importlib.import_module('tower_plugins.hub.ledger.tasks_commands')
        args = tasks.build_parser().parse_args(['get', 'G'])
        task = {'id': 'G', 'hub': 'personal'}
        with patch.object(tasks, '_with_lock', return_value={'tasks': [task]}) as locked:
            self.assertIs(commands.cmd_get(tasks, args), task)
            locked.assert_called_once()

    def test_module_and_direct_entrypoints(self):
        for entry in (['-m', 'tower_app.tasks'], [str(Path(tasks.__file__))]):
            env = dict(os.environ, TOWER_PIN_CMD='', TOWER_TG_CHAT='')
            result = subprocess.run([sys.executable, *entry, 'list'], env=env,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), [])


class AddProblemTest(TasksTestCase):
    """开线一条命令就能写任务说明；不带 --problem 时旧输出不变，brief 仍是进度字段。"""

    def _add(self, *extra):
        args = tasks.build_parser().parse_args(['add', '--title', 't', *extra])
        with patch.object(tasks, '_topic_action', return_value=None), \
                patch.object(tasks, '_refresh_pin', return_value=None):
            return tasks.cmd_add(args)

    def test_add_saves_problem(self):
        task = self._add('--problem', '做什么：加台账页；完成标准：可查；范围：预览')
        self.assertEqual(task['problem'], '做什么：加台账页；完成标准：可查；范围：预览')
        self.assertEqual(task['brief'], '')

    def test_add_without_problem_defaults_empty(self):
        task = self._add()
        self.assertEqual(task['problem'], '')
        self.assertEqual(task['brief'], '')

    def test_brief_still_separate_field(self):
        task = self._add('--problem', '任务说明')
        self.assertEqual((task['problem'], task['brief']), ('任务说明', ''))
        args = tasks.build_parser().parse_args(['set', str(task['id']), '--brief', '进展'])
        task = tasks.cmd_set(args)
        self.assertEqual((task['problem'], task['brief']), ('任务说明', '进展'))
        with open(self.tasks_file, encoding='utf-8') as stream:
            saved = json.load(stream)['tasks'][0]
        self.assertEqual((saved['problem'], saved['brief']), ('任务说明', '进展'))


class OpenSourceTest(TasksTestCase):
    """开线来源：add 写实际开线方，客户提出另记 requested_by；set 只纠正不动别处。"""

    def _run(self, *argv):
        return tasks.build_parser().parse_args(list(argv))

    def _source_task(self, opened_by):
        args = self._run('add', '--title', 't', '--hub', 'personal',
                         '--opened-by', opened_by, '--requested-by', 'customer')
        with patch.object(tasks, '_topic_action', return_value=None), \
                patch.object(tasks, '_refresh_pin', return_value=None):
            return tasks.cmd_add(args)

    def _set_source(self, *options, opened_by='issue-desk'):
        task = self._source_task(opened_by)
        out = tasks.cmd_set(self._run('set', str(task['id']), *options))
        with open(self.tasks_file, encoding='utf-8') as stream:
            self.assertEqual(json.load(stream)['tasks'][0], out)
        return out

    def test_add_saves_opened_by_and_requested_by(self):
        args = self._run('add', '--title', 't', '--hub', 'work', '--cat', 'general', '--company', '通用',
                         '--opened-by', 'issue-desk', '--requested-by', 'customer')
        with patch.object(tasks, '_topic_action', return_value=None), \
                patch.object(tasks, '_refresh_pin', return_value=None):
            task = tasks.cmd_add(args)
        self.assertEqual((task['opened_by'], task['requested_by']), ('issue-desk', 'customer'))

    def test_add_without_source_stays_empty(self):
        args = self._run('add', '--title', 't', '--hub', 'personal')
        with patch.object(tasks, '_topic_action', return_value=None), \
                patch.object(tasks, '_refresh_pin', return_value=None):
            task = tasks.cmd_add(args)
        self.assertEqual((task['opened_by'], task['requested_by']), ('', ''))

    def test_add_tolerates_namespace_without_source(self):
        """旧调用方直接构造 Namespace（没有新属性）也不能 AttributeError。"""
        args = self._run('add', '--title', 't', '--hub', 'personal')
        delattr(args, 'opened_by')
        delattr(args, 'requested_by')
        with patch.object(tasks, '_topic_action', return_value=None), \
                patch.object(tasks, '_refresh_pin', return_value=None):
            task = tasks.cmd_add(args)
        self.assertEqual((task['opened_by'], task['requested_by']), ('', ''))

    def test_add_rejects_unknown_source(self):
        with self.assertRaises(SystemExit):
            with patch('sys.stderr'):
                self._run('add', '--title', 't', '--hub', 'personal', '--opened-by', 'bogus')

    def test_set_corrects_source_without_touching_other_fields(self):
        out = self._set_source('--opened-by', 'work-hub', opened_by='idea-hub')
        self.assertEqual((out['opened_by'], out['requested_by']), ('work-hub', 'customer'))

    def test_set_can_clear_source_back_to_unregistered(self):
        out = self._set_source('--opened-by', '', '--requested-by', '')
        self.assertEqual((out['opened_by'], out['requested_by']), ('', ''))

    def test_set_still_rejects_unknown_source(self):
        with self.assertRaises(SystemExit):
            with patch('sys.stderr'):
                self._run('set', 'G', '--opened-by', 'bogus')

    def test_set_leaves_source_alone_by_default(self):
        out = self._set_source('--brief', '进展')
        self.assertEqual((out['opened_by'], out['requested_by']), ('issue-desk', 'customer'))
        self.assertEqual(out['brief'], '进展')


class BuildParserSurfaceTest(TasksTestCase):
    """build_parser 的对外面：子命令清单与顺序、各命令的选项集合不变。"""
    COMMANDS = ['migrate-ids', 'rollback-ids', 'close-line-capabilities', 'close-line', 'add', 'set',
                'get', 'list', 'renumber', 'close', 'reopen', 'park', 'park-confirm', 'unpark',
                'handover-rebind', 'park-forget', 'park-unprepare', 'park-prepare', 'park-release', 'park-resume-claim',
                'park-resume-pane', 'park-resume-created', 'park-resolved', 'park-report', 'sync',
                'pin-refresh', 'topic-import']
    FIELDS = ['--title', '--hub', '--space', '--pane', '--agent', '--session', '--repo', '--report',
              '--topic', '--runtime', '--company', '--cat', '--opened-by', '--requested-by']

    def choices(self):
        return tasks.build_parser()._subparsers._group_actions[0].choices

    def options(self, name):
        return [o for a in self.choices()[name]._actions for o in a.option_strings if o != '-h' and o != '--help']

    def test_command_list_and_order(self):
        self.assertEqual(list(self.choices()), self.COMMANDS)

    def test_every_command_has_a_handler(self):
        for name in self.COMMANDS:
            self.assertIn('func', self.choices()[name]._defaults, name)

    def test_option_sets(self):
        self.assertEqual(self.options('add'), self.FIELDS + ['--problem', '--quadrant'])  # 含 --opened-by/--requested-by
        self.assertEqual(self.options('set'), self.FIELDS + [
            '--state', '--awaiting', '--ask', '--brief', '--advice', '--kind', '--problem', '--solved',
            '--quadrant', '--stage', '--flow'])
        self.assertEqual(self.options('reopen'), ['--pane', '--session', '--agent', '--runtime'])
        self.assertEqual(self.options('list'), ['--state', '--quadrant'])
        self.assertEqual(self.options('migrate-ids'), ['--manifest', '--expected-digest', '--backup', '--apply'])
        self.assertEqual(self.options('rollback-ids'), ['--backup', '--apply'])
        self.assertEqual(self.options('close-line'), [
            '--protocol', '--expected-pane', '--expected-created', '--manifest', '--data-root', '--actor'])
        self.assertEqual(self.options('topic-import'), ['--file'])
        for name in ('close', 'get', 'renumber', 'sync', 'pin-refresh', 'close-line-capabilities'):
            self.assertEqual(self.options(name), [], name)

    def test_parsed_values_and_defaults(self):
        parse = tasks.build_parser().parse_args
        got = parse(['add', '--title', 't', '--topic', '5', '--cat', 'fix'])
        self.assertEqual((got.cmd, got.title, got.topic, got.cat, got.quadrant, got.func), (
            'add', 't', 5, 'fix', 'q2', tasks.cmd_add))
        got = parse(['set', 'K', '--flow', next(iter(tasks.stages.FLOWS)), '--quadrant', 'q1'])
        self.assertEqual((got.id, got.quadrant, got.func), ('K', 'q1', tasks.cmd_set))
        got = parse(['reopen', 'K', '--pane', 'w:p1'])
        self.assertEqual((got.pane, got.runtime, got.session), ('w:p1', None, None))
        for argv in (['reopen', 'K'], ['add'], ['set', 'K', '--flow', 'nope'], ['list', '--quadrant', 'q9']):
            with self.assertRaises(SystemExit), patch('sys.stderr'):
                parse(argv)


class TasksListLineCostTest(TasksTestCase):
    """tasks.py list 给在线的线加 session_age / cost_est（只读 line-cost.json），不改 tasks.json。"""

    def run_list(self, cache):
        import time
        now = time.time()
        tf = {'next_id': 5, 'id_schema_version': 2, 'tasks': [
            {'id': 3, 'state': 'running', 'created': '2026-11-15T10:00', 'title': 'a'},
            {'id': 4, 'state': 'closed', 'created': '2026-11-15T11:00', 'title': 'b'},
            {'id': 2, 'state': 'running', 'created': '2026-11-15T12:00', 'title': 'c'}]}
        with open(self.tasks_file, 'w') as f:
            json.dump(tf, f)
        before = open(self.tasks_file).read()
        lines = {f'{i}@{c}': {'sids': {'s': ag}, 'seen': now - 30, 'cost': cost, 'by_agent': {}, 'start': now - 27 * 3600}
                 for i, c, ag, cost in ((3, '2026-11-15T10:00', 'claude', 71.4), (4, '2026-11-15T11:00', 'claude', 5.0),
                                        (2, '2026-11-15T12:00', 'pi', None))}
        cp = os.path.join(self._tmpdir.name, 'lc.json')
        with open(cp, 'w') as f:
            json.dump({'at': now - 60, 'lines': lines} if cache else {}, f)
        env = dict(os.environ, TOWER_LINE_COST=cp, TOWER_LOG_DIR=self._tmpdir.name)
        r = subprocess.run([sys.executable, str(Path(tasks.__file__)), 'list'], env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(open(self.tasks_file).read(), before)  # 只读
        return {t['id']: t for t in json.loads(r.stdout)}

    def test_open_lines_get_age_and_cost(self):
        by = self.run_list(True)
        self.assertEqual((by[3]['session_age'], by[3]['cost_est']), ('27h', '≈$71'))
        self.assertEqual(by[2]['cost_est'], '未计价')
        self.assertNotIn('session_age', by[4])  # closed 不加

    def test_no_cache_omits_fields(self):
        by = self.run_list(False)
        self.assertNotIn('session_age', by[3])
        self.assertNotIn('cost_est', by[3])
