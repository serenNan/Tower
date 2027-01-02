"""一键开线 open_line：全 mock 的 herdr / tasks.py，不碰真 herdr、真台账。"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tower_plugins.hub.dispatch import open_line
from tower_plugins.hub.dispatch import open_line_brief as brief
from tower_plugins.hub.dispatch import open_line_herdr as hd
from tower_plugins.hub.dispatch import open_line_shell as sh

TEMPLATE = '仓库：{{REPO}}　任务名：{{NAME}}\n用 subagent 别自己读。\n'


def _ok(result=None):
    return 0, json.dumps({'result': result or {}}), ''


class FakeShell:
    """按 argv 分发的假 run()：记录调用；可调开关模拟各种失败。"""

    def __init__(self):
        self.calls, self.sessions = [], ['sess-1']
        self.title_ok, self.add_fail, self.prompt_fail, self.set_fail = True, False, False, False
        self.pane_label = self.tab_label = self.title = ''
        self.sleeps = 0
        self.agent_title = ''  # agent get 返回的 terminal_title_stripped
        self.ready = [True]  # agent get 返回的 interactive_ready 序列
        self.statuses = ['idle']  # agent get 返回的 agent_status 序列
        self.prompt_enters_needed = 0  # >0 时模拟派发后卡输入框，需补按 N 次 Enter 才提交
        self.prompt_text = ''  # 最近一次 agent prompt 发出的正文
        self.prompt_kind = 'claude'
        self._prompt_sent = False
        self.screen_override = None  # 指定时替代 _screen()，传 (rc, out, err) 可模拟 pane read 失败
        self.auto_working = True  # 派发且无需补 Enter 时自动切 working
        self.busy_reads = 0  # >0 时屏幕带「esc to interrupt」（agent 还在起 MCP/思考），每读一次减 1
        self.hooks_panel = ''  # 'dialog' / 'browser'：屏幕上方叠 Codex hooks 审核面板
        self.hooks_left = 1  # 还要发几轮正确的键才关掉面板（>1 模拟重试，够大模拟一直关不掉）
        self.hooks_keys = []  # 针对面板发出的键
        self.hooks_send_fail = False  # send-keys 返回非 0
        self.logs = []  # 拦下的日志行

    HOOKS = {
        'dialog': '\n'.join(['  Hooks need review', '  1 hook is new or changed.',
                             '› 1. Review hooks', '  2. Trust all and continue',
                             "  3. Continue without trusting (hooks won't run)", '',
                             '  enter confirm · esc skip']),
        'browser': '\n'.join(['⚠ 1 hook needs review before it can run.',
                              '› Stop   1   0   1',
                              '  t trust all · enter review · esc close']),
    }

    def tasks_calls(self, sub=None):
        return [c for c in self.calls if c[0] == 'python3' and (sub is None or c[2] == sub)]

    def herdr_calls(self, *prefix):
        return [c for c in self.calls if c[0] == 'herdr' and c[1:1 + len(prefix)] == list(prefix)]

    def _screen(self):
        stuck = self._prompt_sent and self.prompt_enters_needed > 0
        text = self.prompt_text if stuck else ''
        busy = '' if self.busy_reads <= 0 else '\n• Starting MCP servers (4/6): tower (1s • esc to interrupt)'
        if self.prompt_kind == 'codex':
            return f'› {text}\nGPT-6.1-Sol medium{busy}'
        if self.prompt_kind == 'agy':
            return f'──────────\n> {text}\n──────────\n? for shortcuts'
        if self.prompt_kind == 'opencode':
            return f'{text}\n' if stuck else 'Ready\n'
        body = f'❯ {text}\n\n' if stuck else '❯ \n'
        return f'──────────────\n{body}──────────────\n[Opus 5.5] | ready'

    def __call__(self, argv, timeout=60):
        self.calls.append(list(argv))
        if argv[0] == 'python3':
            if argv[2] == 'add':
                return (1, '', 'add 失败') if self.add_fail else (0, json.dumps({'id': 12}), '')
            return (1, '', 'set 失败') if self.set_fail and '--session' in argv else (0, '{}', '')
        cmd = ' '.join(argv[1:3])
        if cmd == 'tab create':
            return _ok({'root_pane': {'pane_id': 'w3J:pNEW'}, 'tab': {'tab_id': 'w3J:tNEW'}})
        if cmd == 'agent start':
            self._prompt_sent = False
            self.prompt_text = ''
            if '--kind' in argv:
                self.prompt_kind = argv[argv.index('--kind') + 1]
            return _ok()
        if cmd == 'agent get':
            value = self.sessions.pop(0) if len(self.sessions) > 1 else self.sessions[0]
            ready = self.ready.pop(0) if len(self.ready) > 1 else self.ready[0]
            status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            if self._prompt_sent and self.auto_working and self.prompt_enters_needed <= 0 and status == 'idle':
                status = 'working'
            return _ok({'agent': {'agent_session': {'value': value}, 'terminal_title_stripped': self.agent_title,
                                  'interactive_ready': ready, 'agent_status': status}})
        if cmd == 'pane rename':
            self.pane_label = argv[4]
        elif cmd == 'tab rename':
            self.tab_label = argv[4]
        elif cmd == 'pane send-text' and self.title_ok:
            self.title = argv[4].split(' ', 1)[1]
        elif cmd == 'pane send-keys' and self.hooks_panel:
            if self.hooks_send_fail:
                return 1, '', 'send-keys boom'
            self.hooks_keys.append(argv[4])
            need = ('2', 'Enter') if self.hooks_panel == 'dialog' else ('t', 'esc')
            if argv[4] == need[-1] and self.hooks_keys[-len(need):] == list(need):
                self.hooks_left -= 1
                if self.hooks_left <= 0:
                    self.hooks_panel = ''
        elif cmd == 'pane send-keys' and argv[4:] == ['Enter'] and self._prompt_sent and self.prompt_enters_needed > 0:
            self.prompt_enters_needed -= 1
        elif cmd == 'pane read':
            self.busy_reads = max(0, self.busy_reads - 1)
            if isinstance(self.screen_override, tuple):
                return self.screen_override
            if callable(self.screen_override):
                return 0, self.screen_override(self), ''
            screen = self._screen()
            if self.hooks_panel:  # 面板叠在会话画面上方
                screen = self.HOOKS[self.hooks_panel] + '\n' + screen
            return 0, screen, ''
        elif cmd == 'pane get':
            return _ok({'pane': {'label': self.pane_label, 'terminal_title_stripped': self.title}})
        elif cmd == 'tab get':
            return _ok({'tab': {'label': self.tab_label}})
        elif cmd == 'agent prompt':
            if self.prompt_fail:
                return 1, '', 'boom'
            self._prompt_sent = True
            self.prompt_text = argv[4]
        return _ok()

    def sleep(self, _):
        self.sleeps += 1


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / 'tpl.md').write_text(TEMPLATE, encoding='utf-8')
        (self.tmp / 'body.md').write_text('正文：做 X。\n', encoding='utf-8')
        self.fake = FakeShell()
        self.real_log_line = hd.log_line  # setUp 里被 mock 掉，个别用例要验真写盘
        for p in (mock.patch.object(sh, 'run', side_effect=lambda *a, **k: self.fake(*a, **k)),
                  mock.patch.object(sh, 'sleep', side_effect=lambda s: self.fake.sleep(s)),
                  mock.patch.object(hd, 'log_line', side_effect=lambda *a: self.fake.logs.append(a)),
                  mock.patch.object(hd, 'POLL_TRIES', 3),
                  mock.patch.object(hd, 'SESSION_EARLY_TRIES', 3),
                  mock.patch.object(hd, 'SESSION_LATE_TRIES', 4),
                  mock.patch.dict('os.environ', {'TOWER_REPO': '/repo'})):
            p.start()
            self.addCleanup(p.stop)

    def opts(self, **kw):
        base = dict(hub='personal', title='看板改版', problem='p', brief_file=str(self.tmp / 'body.md'),
                    cwd='/repo', kind='claude', model='opus', effort='medium', runtime='claude',
                    agent_name='board', template=str(self.tmp / 'tpl.md'), handoff_dir=str(self.tmp / 'ho'))
        base.update(kw)
        return open_line.Opts(**base)


class HappyPath(Base):
    def test_normal(self):
        res = open_line.open_line(self.opts())
        self.assertEqual((res['id'], res['pane'], res['tab'], res['agent'], res['session']),
                         ('12', 'w3J:pNEW', 'w3J:tNEW', 'board', 'sess-1'))
        order = [' '.join(c[1:3]) if c[0] == 'herdr' else 'tasks ' + c[2] for c in self.fake.calls]
        self.assertEqual(order[:3], ['tab create', 'agent start', 'agent get'])
        self.assertLess(order.index('tasks add'), order.index('pane rename'))  # 编号先于改名与任务书
        self.assertNotIn('pane close', order)
        text = Path(res['brief']).read_text(encoding='utf-8')
        self.assertIn('任务名：#12 看板改版', text)
        self.assertIn('仓库：/repo', text)
        self.assertTrue(text.endswith('正文：做 X。\n'))
        prompt = self.fake.herdr_calls('agent', 'prompt')[0]
        self.assertEqual(prompt[3], 'board')
        self.assertIn(res['brief'], prompt[4])
        add = self.fake.tasks_calls('add')[0]
        self.assertEqual(add[add.index('--session') + 1], 'sess-1')
        self.assertEqual(add[add.index('--pane') + 1], 'w3J:pNEW')
        self.assertEqual(add[add.index('--repo') + 1], '/repo')
        # 正常派发已进入 working，不再盲补多余 Enter（仅有改名那一次 Enter）
        self.assertEqual(len(self.fake.herdr_calls('pane', 'send-keys')), 1)
        self.assertEqual(res['warnings'], [])
        self.assertEqual(self.fake.tasks_calls('set'), [])  # 起 agent 时就有 session，不用补登

    def test_session_polled_until_present(self):
        self.fake.sessions = ['', '', 'sess-9']
        self.assertEqual(open_line.open_line(self.opts())['session'], 'sess-9')
        self.assertEqual(len(self.fake.herdr_calls('agent', 'get')), 3 + 3)  # 早取 3 次 + 改名/派发就绪与派发确认各 1 次
        self.assertEqual(self.fake.sleeps, 2 + 2)  # 早取 2 次 + 改名回车前 1 次 + 派发确认 1 次

    def test_codex_skips_in_session_rename(self):
        open_line.open_line(self.opts(kind='codex', runtime='codex', model='gpt-6.1-sol', effort='medium'))
        self.assertEqual(self.fake.herdr_calls('pane', 'send-text'), [])
        start = self.fake.herdr_calls('agent', 'start')[0]
        self.assertEqual(start[start.index('--') + 1:], ['-m', 'gpt-6.1-sol', '-c', 'model_reasoning_effort="medium"'])

    def test_pi_uses_name_command(self):
        open_line.open_line(self.opts(kind='pi', runtime='pi', model='m', effort='high'))
        self.assertTrue(self.fake.herdr_calls('pane', 'send-text')[0][4].startswith('/name #12 '))


class TerminalTitle(Base):
    def verify(self, kind, title):
        self.fake.title_ok = False  # 不让假 shell 按 send-text 回填标题，由用例指定
        self.fake.title = title
        hd.rename_and_verify('w3J:pNEW', 'w3J:tNEW', kind, '#E 标题')

    def test_pi_title_with_prefix_suffix_passes(self):
        self.verify('pi', 'π - #E 标题 - Tower')

    def test_claude_title_not_yet_renamed_or_empty_fails(self):
        for title in ('Claude Code', ''):
            with self.assertRaises(hd.StepError) as cm:
                self.verify('claude', title)
            self.assertIn('读回名字不一致', str(cm.exception))


class Rollback(Base):
    def fails(self):
        with self.assertRaises(open_line.OpenLineFailed) as cm:
            open_line.open_line(self.opts())
        return cm.exception

    def test_add_failure_closes_pane_only(self):
        self.fake.add_fail = True
        e = self.fails()
        self.assertIn('登台账', e.step)
        self.assertEqual(len(self.fake.herdr_calls('pane', 'close')), 1)
        self.assertEqual(self.fake.tasks_calls('set'), [])

    def test_rename_mismatch_rolls_back_pane_and_ledger(self):
        self.fake.title_ok = False
        e = self.fails()
        self.assertIn('改名', e.step)
        self.assertIn('读回名字不一致', str(e))
        closed = self.fake.tasks_calls('set')
        self.assertEqual(closed[0][2:], ['set', '12', '--state', 'closed'])
        self.assertEqual(len(self.fake.herdr_calls('pane', 'close')), 1)
        self.assertFalse((self.tmp / 'ho').exists())  # 任务书还没写

    def test_prompt_failure_removes_brief(self):
        self.fake.prompt_fail = True
        e = self.fails()
        self.assertIn('派发', e.step)
        self.assertEqual(list((self.tmp / 'ho').glob('*')), [])
        self.assertEqual(len(e.rolled_back), 3)


class SessionLate(Base):
    """agent_session 不一定及时出现：缺了只警告，不回滚。"""

    def order(self):
        return [' '.join(c[1:3]) if c[0] == 'herdr' else 'tasks ' + c[2] for c in self.fake.calls]

    def test_early_timeout_does_not_roll_back_and_omits_session_flag(self):
        self.fake.sessions = ['']
        res = open_line.open_line(self.opts())
        self.assertEqual(res['id'], '12')
        self.assertEqual(res['session'], '')
        self.assertIn('会话号未取到，台账 session 为空', res['warnings'])
        self.assertNotIn('pane close', self.order())
        self.assertNotIn('--session', self.fake.tasks_calls('add')[0])
        self.assertEqual(self.fake.tasks_calls('set'), [])  # 没取到就没得补登
        self.assertEqual(self.fake.sleeps, 2 + 2 + 3)  # 早 2 次 + 改名回车/派发确认 2 次 + 晚 3 次
        self.assertEqual(len(self.fake.herdr_calls('agent', 'get')), 3 + 3 + 4)  # 早 3 + 改名/派发就绪与确认 3 + 晚 4

    def test_backfill_session_after_dispatch(self):
        self.fake.sessions = ['', '', '', 'sess-late']
        res = open_line.open_line(self.opts())
        self.assertEqual((res['session'], res['warnings']), ('sess-late', []))
        self.assertNotIn('--session', self.fake.tasks_calls('add')[0])
        sets = self.fake.tasks_calls('set')
        self.assertEqual(sets[0][2:], ['set', '12', '--session', 'sess-late'])
        self.assertLess(self.order().index('agent prompt'), self.order().index('tasks set'))  # 派发之后才补
        self.assertNotIn('pane close', self.order())

    def test_backfill_set_failure_only_warns(self):
        self.fake.sessions = ['', '', '', 'sess-late']
        self.fake.set_fail = True
        res = open_line.open_line(self.opts())
        self.assertEqual(res['id'], '12')
        self.assertIn('补登台账失败', res['warnings'][0])
        self.assertNotIn('pane close', self.order())

    UUID = '01a1fca5-181c-7362-b73d-3090b1653b26'

    def open_with_title(self, title, **kw):
        self.fake.sessions, self.fake.agent_title = [''], title
        err = io.StringIO()
        with redirect_stderr(err):
            res = open_line.open_line(self.opts(**kw))
        return res, err.getvalue()

    def test_codex_session_from_terminal_title(self):
        res, err = self.open_with_title(f'Tower | main | {self.UUID}', kind='codex', runtime='codex')
        self.assertEqual((res['session'], res['warnings']), (self.UUID, []))
        self.assertIn('--session', self.fake.tasks_calls('add')[0])
        self.assertIn('会话号来自终端标题', err)
        self.assertNotIn(self.UUID, err)

    def test_codex_title_without_uuid_stays_empty(self):
        res, err = self.open_with_title('Tower | main', kind='codex', runtime='codex')
        self.assertEqual(res['session'], '')
        self.assertIn('会话号未取到，台账 session 为空', res['warnings'])
        self.assertEqual(err, '')

    def test_claude_and_pi_ignore_title_uuid(self):
        for kind in ('claude', 'pi'):
            with self.subTest(kind=kind):
                res, err = self.open_with_title(f'x | {self.UUID}', kind=kind, runtime=kind)
                self.assertEqual(res['session'], '')
                self.assertEqual(err, '')


class AgySessionFromBrain(Base):
    """agy：agent_session 为空时，派发后从 brain/<会话号>/…/transcript_full.jsonl 里按任务书路径认会话号。"""
    OLD = '11111111-1111-4111-8111-111111111111'
    NEW = '22222222-2222-4222-8222-222222222222'
    OTHER = '33333333-3333-4333-8333-333333333333'

    def brain_dir(self, sid, text, mtime=None):
        d = self.tmp / 'agyhome' / 'brain' / sid / '.system_generated' / 'logs'
        d.mkdir(parents=True)
        f = d / 'transcript_full.jsonl'
        f.write_text(text, encoding='utf-8')
        if mtime:
            os.utime(f, (mtime, mtime))

    def open_agy(self, **kw):
        self.fake.sessions = ['']
        err = io.StringIO()
        with mock.patch.dict(os.environ, {'TOWER_AGY_HOME': str(self.tmp / 'agyhome')}), redirect_stderr(err):
            res = open_line.open_line(self.opts(kind='agy', runtime='agy', model='m', effort='', **kw))
        return res, err.getvalue()

    def test_backfill_picks_newest_dir_containing_brief(self):
        brief_hint = str(self.tmp / 'ho')  # 任务书落在 handoff_dir 下，转录里含完整路径
        self.brain_dir(self.OLD, f'{{"text":"read {brief_hint}/x.md"}}', mtime=1)  # 开线前的旧目录
        self.brain_dir(self.OTHER, '{"text":"别的任务"}')  # 新但不含任务书
        real = open_line.brief.write_brief

        def write(*a, **kw):
            path = real(*a, **kw)
            self.brain_dir(self.NEW, f'{{"text":"请读 {path}"}}')
            return path
        with mock.patch.object(open_line.brief, 'write_brief', side_effect=write):
            res, err = self.open_agy()
        self.assertEqual((res['session'], res['warnings']), (self.NEW, []))
        self.assertIn('[open_line]', err)
        self.assertIn('会话号来自 agy 会话记录目录', err)
        self.assertEqual(self.fake.tasks_calls('set')[0][2:], ['set', '12', '--session', self.NEW])
        self.assertNotIn('--session', self.fake.tasks_calls('add')[0])  # 早取阶段不做兜底
        self.assertEqual(len(self.fake.herdr_calls('agent', 'get')), 3 + 2 + 1)  # 早取 3 + 派发就绪/确认 2 + 晚取第 1 次命中

    def test_no_match_only_warns(self):
        self.brain_dir(self.OTHER, '{"text":"别的任务"}')
        res, err = self.open_agy()
        self.assertEqual(res['session'], '')
        self.assertIn('会话号未取到，台账 session 为空', res['warnings'])
        self.assertEqual(self.fake.herdr_calls('pane', 'close'), [])
        self.assertEqual(err, '')

    def test_missing_brain_root_only_warns(self):
        res, _ = self.open_agy()
        self.assertEqual(res['session'], '')

    def test_other_kinds_ignore_brain(self):
        self.brain_dir(self.NEW, str(self.tmp / 'ho'))
        self.fake.sessions = ['']
        with mock.patch.dict(os.environ, {'TOWER_AGY_HOME': str(self.tmp / 'agyhome')}):
            res = open_line.open_line(self.opts())
        self.assertEqual(res['session'], '')


class Validation(Base):
    def test_template_without_subagent_fails_before_any_command(self):
        (self.tmp / 'tpl.md').write_text('仓库 {{REPO}} {{NAME}}\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'subagent'):
            open_line.open_line(self.opts())
        self.assertEqual(self.fake.calls, [])

    def test_rendered_head_without_subagent_raises(self):
        with self.assertRaises(sh.StepError):
            brief.write_brief('无关键字 {{NAME}}', '/repo', 'n', 'b', 's', 1, str(self.tmp))

    def test_work_hub_needs_cat_and_company(self):
        for kw in ({}, {'cat': 'fix'}, {'company': '乙方'}):
            with self.assertRaisesRegex(ValueError, '--cat'):
                open_line.open_line(self.opts(hub='work', **kw))
        self.assertEqual(self.fake.calls, [])
        open_line.open_line(self.opts(hub='work', cat='fix', company='乙方'))
        add = self.fake.tasks_calls('add')[0]
        self.assertEqual(add[add.index('--cat'):add.index('--cat') + 4], ['--cat', 'fix', '--company', '乙方'])

    def test_missing_brief_file(self):
        with self.assertRaisesRegex(ValueError, 'brief-file'):
            open_line.open_line(self.opts(brief_file=str(self.tmp / 'nope.md')))


class Cli(Base):
    def argv(self, *extra, hub='personal'):
        return ['--hub', hub, '--title', '看板改版', '--problem', 'p', '--brief-file', str(self.tmp / 'body.md'),
                '--template', str(self.tmp / 'tpl.md'), '--handoff-dir', str(self.tmp / 'ho'),
                '--agent-name', 'board', *extra]

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = open_line.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_dry_run_prints_steps_and_executes_nothing(self):
        rc, out, _ = self.run_main(self.argv('--dry-run'))
        self.assertEqual(rc, 0)
        self.assertEqual(self.fake.calls, [])
        for step in ('1 建 tab', '2 起 agent', '3 登台账', '4 改名并读回', '5 写任务书', '6 派发任务书'):
            self.assertIn(f'[{step}]', out)
        self.assertFalse((self.tmp / 'ho').exists())

    def test_success_prints_json(self):
        rc, out, _ = self.run_main(self.argv())
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)['id'], '12')

    def test_session_missing_exit_0_with_warnings(self):
        self.fake.sessions = ['']
        rc, out, _ = self.run_main(self.argv())
        self.assertEqual(rc, 0)
        self.assertIn('会话号未取到，台账 session 为空', json.loads(out)['warnings'])

    def test_failure_exit_1_and_reports_rollback(self):
        self.fake.add_fail = True
        rc, out, err = self.run_main(self.argv())
        self.assertEqual((rc, out), (1, ''))
        self.assertIn('3 登台账', err)
        self.assertIn('已回滚：关 pane w3J:pNEW', err)

    def test_validation_error_exit_2(self):
        rc, _, err = self.run_main(self.argv(hub='work'))
        self.assertEqual(rc, 2)
        self.assertIn('--cat', err)

    def test_defaults_from_roles_and_explicit_wins(self):
        def roles(hub):
            return {'lead': {'kind': 'codex', 'model': 'gpt-6.1-sol', 'effort': 'medium'},
                    'worker': {'kind': 'pi', 'model': 'ds-v4', 'effort': 'high'}}
        parse = open_line.build_parser().parse_args
        self.assertEqual(open_line.fill_defaults(parse(self.argv()), roles), ('codex', 'gpt-6.1-sol', 'medium', 'codex'))
        self.assertEqual(open_line.fill_defaults(parse(self.argv('--role', 'worker')), roles),
                         ('pi', 'ds-v4', 'high', 'pi'))
        self.assertEqual(open_line.fill_defaults(parse(self.argv('--model', 'x')), roles)[:3], ('codex', 'x', 'medium'))
        self.assertEqual(open_line.fill_defaults(parse(self.argv('--kind', 'claude')), roles),
                         ('claude', '', '', 'claude'))

    def test_personal_brief_injection_and_work_isolation(self):
        res_lead = open_line.open_line(self.opts(hub='personal', role='lead'))
        txt_lead = Path(res_lead['brief']).read_text(encoding='utf-8')
        self.assertIn('个人分类模式：组长只读出方案 + 执行者改码', txt_lead)
        self.assertIn('等用户在本会话拍板后', txt_lead)
        self.assertTrue(txt_lead.endswith('正文：做 X。\n'))

        res_worker = open_line.open_line(self.opts(hub='personal', role='worker', kind='pi', runtime='pi'))
        txt_worker = Path(res_worker['brief']).read_text(encoding='utf-8')
        self.assertIn('个人分类模式：简单活直派执行者', txt_worker)
        self.assertNotIn('组长只读出方案', txt_worker)

        res_work = open_line.open_line(self.opts(hub='work', cat='fix', company='乙方'))
        txt_work = Path(res_work['brief']).read_text(encoding='utf-8')
        self.assertNotIn('个人分类模式', txt_work)
        self.assertTrue(txt_work.endswith('\n\n正文：做 X。\n'))

    def test_work_hub_rejects_worker_role(self):
        rc, _, err = self.run_main(self.argv('--role', 'worker', '--cat', 'fix', '--company', '乙方', hub='work'))
        self.assertEqual(rc, 2)
        self.assertIn('--role lead', err)

    def test_slug(self):
        self.assertEqual(open_line.slugify('Board UI 改版!'), 'board-ui')
        self.assertTrue(open_line.slugify('纯中文').startswith('line-'))


class PromptDelivery(Base):
    """派发任务书前等 interactive_ready，发后读回确认；卡输入框补 Enter 不重发文本。"""

    def test_waits_for_interactive_ready_before_prompt(self):
        self.fake.ready = [False, False, True]
        res = open_line.open_line(self.opts(kind='codex', runtime='codex'))
        self.assertEqual(res['id'], '12')
        order = [' '.join(c[1:3]) for c in self.fake.calls if c[0] == 'herdr']
        prompt_idx = order.index('agent prompt')
        # 在派发前至少轮询过多次 agent get 直到 interactive_ready=True
        self.assertGreaterEqual(order[:prompt_idx].count('agent get'), 3)

    def test_not_ready_timeout_rolls_back(self):
        self.fake.ready = [False]
        with mock.patch.object(hd, 'READY_TRIES', 3):
            with self.assertRaises(open_line.OpenLineFailed) as cm:
                open_line.open_line(self.opts(kind='codex', runtime='codex'))
        self.assertIn('派发', cm.exception.step)
        self.assertIn('未就绪', str(cm.exception))
        self.assertEqual(self.fake.herdr_calls('agent', 'prompt'), [])
        self.assertEqual(len(self.fake.herdr_calls('pane', 'close')), 1)

    def test_blocked_timeout_rolls_back(self):
        self.fake.statuses = ['blocked']
        with mock.patch.object(hd, 'READY_TRIES', 2):
            with self.assertRaises(open_line.OpenLineFailed) as cm:
                open_line.open_line(self.opts(kind='codex', runtime='codex'))
        self.assertIn('blocked', str(cm.exception))
        self.assertEqual(self.fake.herdr_calls('agent', 'prompt'), [])

    def test_claude_stuck_in_input_box_retries_enter_without_resending_text(self):
        self.fake.prompt_enters_needed = 1
        res = open_line.open_line(self.opts())
        self.assertEqual(res['id'], '12')
        self.assertEqual(len(self.fake.herdr_calls('agent', 'prompt')), 1)  # 文本绝不重发
        # 1 次 /rename Enter + 1 次补按 Enter
        self.assertEqual(len(self.fake.herdr_calls('pane', 'send-keys')), 2)

    def test_codex_and_agy_stuck_in_input_box_retry_enter(self):
        for kind in ('codex', 'agy'):
            with self.subTest(kind=kind):
                self.fake = FakeShell()
                self.fake.prompt_enters_needed = 1
                res = open_line.open_line(self.opts(kind=kind, runtime=kind, model='m', effort=''))
                self.assertEqual(res['id'], '12')
                self.assertEqual(len(self.fake.herdr_calls('agent', 'prompt')), 1)
                self.assertEqual(len(self.fake.herdr_calls('pane', 'send-keys')), 1)

    def test_stuck_after_max_enters_fails_and_rolls_back(self):
        self.fake.prompt_enters_needed = 10
        with self.assertRaises(open_line.OpenLineFailed) as cm:
            open_line.open_line(self.opts())
        self.assertIn('派发', cm.exception.step)
        self.assertIn('仍停在输入框', str(cm.exception))
        self.assertEqual(len(self.fake.herdr_calls('agent', 'prompt')), 1)
        self.assertEqual(len(self.fake.herdr_calls('pane', 'close')), 1)
        self.assertEqual(list((self.tmp / 'ho').glob('*')), [])

    def test_busy_startup_does_not_press_enter_while_mcp_starts(self):
        # 号池冷启动：任务书已在输入框但 Codex 还在起 MCP（esc to interrupt），这期间绝不能抢按 Enter
        self.fake.prompt_enters_needed = 1
        self.fake.busy_reads = 3
        res = open_line.open_line(self.opts(kind='codex', runtime='codex', model='m', effort=''))
        self.assertEqual(res['id'], '12')
        self.assertEqual(self.fake.herdr_calls('agent', 'prompt') and len(self.fake.herdr_calls('agent', 'prompt')), 1)
        self.assertEqual(len(self.fake.herdr_calls('pane', 'send-keys')), 1)  # 忙时 0 次，busy 结束后才补 1 次
        self.assertEqual(self.fake.prompt_enters_needed, 0)

    def test_fallback_enter_when_visible_and_idle(self):
        self.fake.prompt_enters_needed = 1
        res = open_line.open_line(self.opts(kind='opencode', runtime='opencode', model='m', effort=''))
        self.assertEqual(res['id'], '12')
        self.assertEqual(len(self.fake.herdr_calls('agent', 'prompt')), 1)
        self.assertEqual(len(self.fake.herdr_calls('pane', 'send-keys')), 1)

    def test_rename_waits_for_ready_before_sending_slash_rename(self):
        self.fake.ready = [True, False, False, True]  # 第 1 次是 wait_session，改名时需等 2 轮才 ready
        res = open_line.open_line(self.opts())
        self.assertEqual(res['id'], '12')
        order = [' '.join(c[1:3]) for c in self.fake.calls if c[0] == 'herdr']
        rename_idx = order.index('pane send-text')
        self.assertGreaterEqual(order[:rename_idx].count('agent get'), 4)

    def test_codex_wrapped_prompt_stuck_retries_enter(self):
        self.fake.prompt_enters_needed = 1
        self.fake.screen_override = lambda f: (
            f'› {f.prompt_text[:25]}\n  {f.prompt_text[25:]}\nGPT-6.1-Sol medium'
            if f.prompt_enters_needed > 0 else '› \nGPT-6.1-Sol medium'
        )
        res = open_line.open_line(self.opts(kind='codex', runtime='codex', model='m', effort=''))
        self.assertEqual(res['id'], '12')
        self.assertEqual(len(self.fake.herdr_calls('agent', 'prompt')), 1)
        self.assertEqual(len(self.fake.herdr_calls('pane', 'send-keys')), 1)

    def test_wrapped_brief_path_retries_enter(self):
        self.fake.prompt_enters_needed = 1
        self.fake.screen_override = lambda f: (
            f'{f.prompt_text[:25]}\n{f.prompt_text[25:]}\n'
            if f.prompt_enters_needed > 0 else 'Ready\n'
        )
        res = open_line.open_line(self.opts(kind='opencode', runtime='opencode', model='m', effort=''))
        self.assertEqual(res['id'], '12')
        self.assertEqual(len(self.fake.herdr_calls('agent', 'prompt')), 1)
        self.assertEqual(len(self.fake.herdr_calls('pane', 'send-keys')), 1)

    def test_wait_ready_keeps_waiting_while_working(self):
        self.fake.statuses = ['idle', 'working', 'working', 'idle']  # wait_session + 2 次 working + ready
        res = open_line.open_line(self.opts(kind='codex', runtime='codex'))
        self.assertEqual(res['id'], '12')
        order = [' '.join(c[1:3]) for c in self.fake.calls if c[0] == 'herdr']
        self.assertGreaterEqual(order[:order.index('agent prompt')].count('agent get'), 4)

    def test_pane_read_failure_retries_once_without_blind_enter(self):
        self.fake.auto_working = False
        self.fake.screen_override = (1, '', 'pane gone')
        err = io.StringIO()
        with redirect_stderr(err):
            res = open_line.open_line(self.opts(kind='codex', runtime='codex'))
        self.assertEqual(res['id'], '12')
        self.assertEqual(len(self.fake.herdr_calls('pane', 'read')), 3)  # hooks 探测 1 + 派发读回 2
        self.assertEqual(self.fake.herdr_calls('pane', 'send-keys'), [])
        self.assertIn('herdr pane read 退出 1', err.getvalue())


class CodexHooksPanel(Base):
    """Codex 起会话时若 hooks.json 变过会停在 hooks 审核面板：自动信任并关面板，其余 kind 不碰。"""

    def open_codex(self, **kw):
        return open_line.open_line(self.opts(kind='codex', runtime='codex', model='m', effort='', **kw))

    def test_dialog_trusted_with_digit_and_enter(self):
        self.fake.hooks_panel = 'dialog'
        res = self.open_codex()
        self.assertEqual(res['id'], '12')
        self.assertEqual(self.fake.hooks_keys, ['2', 'Enter'])  # 数字键只高亮，需 Enter 确认
        self.assertEqual(len(self.fake.herdr_calls('agent', 'prompt')), 1)
        order = [' '.join(c[1:3]) for c in self.fake.calls if c[0] == 'herdr']
        self.assertLess(order.index('pane send-keys'), order.index('agent prompt'))  # 先清面板再派发

    def test_browser_page_trusted_with_t_and_esc(self):
        self.fake.hooks_panel = 'browser'
        self.assertEqual(self.open_codex()['id'], '12')
        self.assertEqual(self.fake.hooks_keys, ['t', 'esc'])

    def test_retries_until_panel_gone(self):
        self.fake.hooks_panel, self.fake.hooks_left = 'dialog', 2
        self.assertEqual(self.open_codex()['id'], '12')
        self.assertEqual(self.fake.hooks_keys, ['2', 'Enter', '2', 'Enter'])
        self.assertEqual(len(self.fake.herdr_calls('pane', 'read')), 2 + 1)  # 两轮读屏 + 派发读回确认

    def test_no_panel_does_nothing(self):
        self.assertEqual(self.open_codex()['id'], '12')
        self.assertEqual(self.fake.hooks_keys, [])
        self.assertEqual(len(self.fake.herdr_calls('pane', 'read')), 1)  # 只在派发前探一次

    def test_trusted_before_waiting_for_ready(self):
        # 面板存在时 herdr 仍报 idle/ready，但要先清面板再去等就绪，避免白等或吞掉派发
        self.fake.ready = [True, False, True]
        self.fake.hooks_panel = 'dialog'
        self.assertEqual(self.open_codex()['id'], '12')
        self.assertEqual(self.fake.hooks_keys, ['2', 'Enter'])

    def test_logs_every_key_press(self):
        self.fake.hooks_panel = 'dialog'
        self.open_codex()
        lines = [' '.join(map(str, row)) for row in self.fake.logs]
        self.assertEqual(len([x for x in lines if 'key=2' in x]), 1)
        self.assertEqual(len([x for x in lines if 'key=Enter' in x]), 1)
        self.assertIn('rc=0', lines[0])

    def test_log_line_writes_under_local(self):
        with mock.patch.dict(os.environ, {'TOWER_REPO': str(self.tmp)}):
            self.real_log_line('6 派发任务书', 'hooks 面板', 'dialog', 'key=2', 'rc=0')
        text = (self.tmp / '.local' / 'open_line.log').read_text(encoding='utf-8')
        self.assertIn('6 派发任务书 hooks 面板 dialog key=2 rc=0', text)

    def test_log_line_failure_does_not_break_opening(self):
        with mock.patch.dict(os.environ, {'TOWER_REPO': '/proc/nonexistent/' + 'x' * 3}), redirect_stderr(io.StringIO()):
            self.real_log_line('x')  # 写不了只提示，不抛
        self.fake.hooks_panel = 'dialog'
        self.assertEqual(self.open_codex()['id'], '12')

    def test_still_stuck_after_three_rounds_rolls_back(self):
        self.fake.hooks_panel, self.fake.hooks_left = 'dialog', 99
        from tower_plugins.ai_codex import hooks_review
        with mock.patch.object(hooks_review, 'HOOKS_SETTLE', 0):
            with self.assertRaises(open_line.OpenLineFailed) as cm:
                self.open_codex()
        self.assertIn('派发', cm.exception.step)
        self.assertIn('hooks 审核面板', str(cm.exception))
        self.assertEqual(len(self.fake.hooks_keys), 6)  # 3 轮 × 2 键
        self.assertEqual(self.fake.herdr_calls('agent', 'prompt'), [])
        self.assertEqual(len(self.fake.herdr_calls('pane', 'close')), 1)
        self.assertEqual(list((self.tmp / 'ho').glob('*')), [])

    def test_send_keys_failure_raises(self):
        self.fake.hooks_panel, self.fake.hooks_send_fail = 'dialog', True
        with self.assertRaises(open_line.OpenLineFailed) as cm:
            self.open_codex()
        self.assertIn('send-keys 退出 1', str(cm.exception))

    def test_other_kinds_never_touch_hooks_panel(self):
        self.fake.hooks_panel = 'dialog'
        for kind in ('claude', 'pi', 'agy'):
            with self.subTest(kind=kind):
                self.fake.hooks_keys = []
                hd.trust_hooks('w3J:pNEW', kind)
                self.assertEqual(self.fake.hooks_keys, [])
                self.assertEqual(self.fake.herdr_calls('pane', 'read'), [])  # 连读屏都不做

    def test_detection_ignores_similar_text_in_conversation(self):
        # 会话正文里出现同样字样不算面板（面板只在右上、且带关键提示）
        from tower_plugins.ai_codex import hooks_review
        self.assertIsNone(hooks_review.panel_kind('› 帮我看看 hooks need review 是什么意思'))
        self.assertEqual(hooks_review.panel_kind(self.fake.HOOKS['dialog']), 'dialog')
        self.assertEqual(hooks_review.panel_kind(self.fake.HOOKS['browser']), 'browser')


if __name__ == '__main__':
    unittest.main()
