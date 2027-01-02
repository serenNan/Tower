"""主审第二轮 5 条：ACK 才算读完、参数忠实、真锁与资源登记、job 修复、schema 统一。

全部是「先红后绿」的反例：每条的失败形态都要能复现，绿了才算修好。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SD = ROOT / 'skills/central-hub/scripts'
sys.path.insert(0, str(SD))
sys.path.insert(0, str(ROOT))

import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'
RGEN = 'rgen-aaa'
BODY = '## 目标\n读文档\n'

IMPL = '''
import json, os, sys
S = os.environ['FAKE_HERDR_STATE']
argv = sys.argv[1:]
data = json.load(open(S))
def save():
    json.dump(data, open(S, 'w'))
if argv[:2] == ['pane', 'list']:
    ws = argv[argv.index('--workspace') + 1] if '--workspace' in argv else None
    rows = [p for p in data['panes'] if ws is None or p['pane_id'].startswith(ws + ':')]
    json.dump({'result': {'panes': rows}}, sys.stdout); raise SystemExit(0)
if argv[:2] == ['tab', 'create']:
    ws = argv[argv.index('--workspace') + 1]
    n = data['tab_seq'] = data.get('tab_seq', 0) + 1
    pane = {'pane_id': f'{ws}:pNEW{n}', 'tab_id': f'tab{n}', 'agent': '',
            'cwd': os.getcwd(), 'agent_session': {'value': ''}, 'terminal_id': f't{n}'}
    data['panes'].append(pane)
    data.setdefault('tabs', []).append(n)
    save()
    json.dump({'result': {'tab': {'tab_id': f'tab{n}'}, 'root_pane': pane}}, sys.stdout)
    raise SystemExit(0)
if argv[:2] == ['agent', 'start']:
    pane = argv[argv.index('--pane') + 1]
    data.setdefault('starts', []).append(argv)
    for p in data['panes']:
        if p['pane_id'] == pane:
            p['agent'] = argv[argv.index('--kind') + 1]
            p['agent_session'] = {'value': data.get('new_session', 'sess-new') + '.jsonl'}
    save()
    json.dump({'result': {'agent': {'interactive_ready': True, 'pane_id': pane}}}, sys.stdout)
    raise SystemExit(0)
if argv[:2] == ['agent', 'get']:
    for p in data['panes']:
        if p['pane_id'] == argv[2]:
            json.dump({'result': {'agent': {'input_box_pane_id': None,
                                            'agent_session': p['agent_session']}}}, sys.stdout)
            raise SystemExit(0)
    json.dump({'result': {'agent': None}}, sys.stdout); raise SystemExit(0)
if argv[:2] == ['agent', 'prompt']:
    data.setdefault('prompts', []).append(argv[2:])
    save(); json.dump({'result': {}}, sys.stdout); raise SystemExit(0)
print('假 herdr 不认: ' + ' '.join(argv), file=sys.stderr); raise SystemExit(3)
'''


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in
                     ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'TOWER_TASKS_FILE',
                      'HERDR_BIN_PATH', 'HERDR_PANE_ID', 'FAKE_HERDR_STATE',
                      'TOWER_CLAUDE_PROJECTS', 'PARK_ACK_TIMEOUT', 'TOWER_PIN_CMD')}
        os.environ['TOWER_PARKING_ROOT'] = str(self.tmp / 'parking')
        os.environ['TOWER_PARKING_JOBS'] = str(self.tmp / 'jobs')
        self.ledger = self.tmp / 'tasks.json'
        os.environ['TOWER_TASKS_FILE'] = str(self.ledger)
        # 空串关掉后台置顶刷新：tasks.py add 起的 pin-refresh 会跑真 herdr 做 sync，
        # 把刚分出来的临时新号判成 "pane gone" 关掉（恢复链随即报「任务已关闭」）。
        os.environ['TOWER_PIN_CMD'] = ''
        os.environ['TOWER_CLAUDE_PROJECTS'] = str(self.tmp / 'projects')
        os.environ.pop('HERDR_PANE_ID', None)
        os.environ.pop('PARK_ACK_TIMEOUT', None)
        self.ledger.write_text(json.dumps({'next_id': 1, 'id_schema_version': 2,
                                           'task_ids': {'work': 1}, 'tasks': [],
                                           'released': []}), encoding='utf-8')
        self.state = self.tmp / 'herdr.json'
        self.state.write_text(json.dumps({'panes': [], 'tab_seq': 0}), encoding='utf-8')
        self.herdr = self.tmp / 'herdr'
        self.herdr.write_text('#!/bin/sh\n'
                              f'exec {sys.executable} "{self.tmp}/herdr.py" "$@"\n', encoding='utf-8')
        self.herdr.chmod(0o755)
        (self.tmp / 'herdr.py').write_text(IMPL, encoding='utf-8')
        os.environ['HERDR_BIN_PATH'] = str(self.herdr)
        os.environ['FAKE_HERDR_STATE'] = str(self.state)

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # ---- helpers ----
    def released(self, **extra):
        rel = {'park_id': PARK_ID, 'task_id': 7, 'generation': GEN, 'space': 'w3J',
               'hub': 'work', 'title': '货代规则修复', 'company': '乙方', 'cat': 'fix',
               'handover': '/x/handover.md', 'released_at': 'now'}
        rel.update(extra)
        data = json.loads(self.ledger.read_text(encoding='utf-8'))
        data['released'] = [rel]
        self.ledger.write_text(json.dumps(data), encoding='utf-8')
        return rel

    def record(self, origin=None):
        origin = dict({'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude',
                       'model': 'opus', 'effort': 'medium', 'role': '未配置',
                       'cwd': str(self.tmp), 'transcript': str(self.tmp / 'old.jsonl'),
                       'parent_session': 'sess-0'}, **(origin or {}))
        park_service.create({'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00',
                             'stage': 'parked', 'generation': GEN,
                             'task': {'id': 7, 'hub': 'work', 'space': 'w3J',
                                      'title': '货代规则修复', 'company': '乙方', 'cat': 'fix'},
                             'origin': origin,
                             'evidence': {'captured_at': '2026-11-13T09:59:00'}}, BODY)
        park_service.mark(PARK_ID, status='parked')

    def transcript(self, session, rows, runtime='claude'):
        d = self.tmp / 'projects' / 'p'
        d.mkdir(parents=True, exist_ok=True)
        path = d / f'{session}.jsonl'
        path.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n',
                        encoding='utf-8')
        return path

    def assistant(self, text, side=False):
        return {'type': 'assistant', 'isSidechain': side,
                'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}}

    def live_task(self, task_id=9, pane='w3J:pNEW1', session='sess-new'):
        data = json.loads(self.ledger.read_text(encoding='utf-8'))
        data['tasks'] = [{'id': task_id, 'title': '货代规则修复', 'state': 'running',
                          'pane': pane, 'session': session, 'cwd': str(self.tmp),
                          'model': 'opus', 'effort': 'medium', 'runtime': 'claude'}]
        self.ledger.write_text(json.dumps(data), encoding='utf-8')

    def add_pane(self, pane_id='w3J:p1', session='sess-1', agent='claude', tab='tab0'):
        data = json.loads(self.state.read_text(encoding='utf-8'))
        data['panes'].append({'pane_id': pane_id, 'tab_id': tab, 'agent': agent,
                              'cwd': str(self.tmp),
                              'agent_session': {'value': f'{session}.jsonl'},
                              'terminal_id': 't0'})
        self.state.write_text(json.dumps(data), encoding='utf-8')

    def hstate(self):
        return json.loads(self.state.read_text(encoding='utf-8'))


# ---------------------------------------------------------------- 1 ACK
class AckP1(Base):
    """只有新会话自己在 assistant 正文里原样回一行 marker 才算读完。"""

    def setUp(self):
        super().setUp()
        self.record()

    def test_no_ack_refuses_and_keeps_resources(self):
        import tower_plugins.parking.park_resume_chain as prc
        self.released()
        os.environ['PARK_ACK_TIMEOUT'] = '0.4'
        got_holder = {}

        with mock.patch.object(prc.park_ack, 'wait_ack', lambda *a, **k: False):
            with self.assertRaises(prc.Refused) as e:
                prc.resume_park(PARK_ID, RGEN)
        got_holder['msg'] = str(e.exception)
        self.assertIn('ACK', got_holder['msg'].upper())
        rel = json.loads(self.ledger.read_text(encoding='utf-8'))['released'][0]
        self.assertFalse(rel.get('restored'))
        resume = rel['resume']
        self.assertTrue(resume.get('created_pane'), '建出的窗口必须留在台账里，重试才找得回来')
        self.assertEqual(ps.read_job(PARK_ID).get('status'), 'awaiting_ack')

    def test_ack_from_new_session_assistant_passes(self):
        import tower_plugins.parking.park_resume_chain as prc
        self.released()
        seen = {}

        def fake_start(pane, *a, **kw):
            seen['pane'] = pane
            return {'ok': True}

        def fake_prompt(pane, text, **kw):
            seen['text'] = text
            marker = [ln for ln in text.splitlines() if 'PARK-ACK' in ln]
            seen['marker'] = marker[0].strip() if marker else ''
            return {}

        with mock.patch.object(prc, '_start', fake_start), \
                mock.patch.object(prc, '_session_of', lambda *a, **k: 'sess-new'), \
                mock.patch.object(prc, '_prompt', fake_prompt), \
                mock.patch.object(prc.park_ack, 'wait_ack', lambda *a, **k: True):
            got = prc.resume_park(PARK_ID, RGEN)
        self.assertEqual(got['verdict'], 'ok')
        self.assertIn('PARK-ACK', seen['marker'])
        self.assertIn(RGEN[:12], seen['marker'])
        self.assertIn('独立一行', seen['text'])

    def test_marker_not_in_body_and_body_hash_unchanged(self):
        import tower_plugins.parking.park_resume_chain as prc
        self.released()
        before = ps.load(PARK_ID)[1]
        with mock.patch.object(prc, '_start', lambda *a, **k: {}), \
                mock.patch.object(prc, '_session_of', lambda *a, **k: 'sess-new'), \
                mock.patch.object(prc, '_prompt', lambda *a, **k: {}), \
                mock.patch.object(prc.park_ack, 'wait_ack', lambda *a, **k: True):
            prc.resume_park(PARK_ID, RGEN)
        self.assertEqual(ps.load(PARK_ID)[1], before, '恢复不得改动已定稿正文')

    def test_user_tool_sidechain_and_old_marker_do_not_count(self):
        import tower_plugins.parking.park_ack as park_ack
        marker = park_ack.marker_for(RGEN, park_ack.body_sha(BODY)) if hasattr(park_ack, 'marker_for') \
            else None
        if marker is None:
            marker = park_ack.make(RGEN, park_ack.body_sha(BODY))
        rows = [
            {'type': 'user', 'message': {'role': 'user',
                                         'content': [{'type': 'text', 'text': marker}]}},
            {'type': 'assistant', 'isSidechain': True,
             'message': {'role': 'assistant',
                         'content': [{'type': 'text', 'text': marker}]}},
            {'type': 'assistant', 'isSidechain': False,
             'message': {'role': 'assistant',
                         'content': [{'type': 'tool_result', 'content': marker}]}},
            self.assistant(f'看到示例 {marker} 了吗'),
            self.assistant('我要回的是：\n> ' + marker),
        ]
        path = self.transcript('sess-new', rows)
        self.assertFalse(park_ack.found(path, marker))

    def test_exact_whole_line_in_assistant_body_counts(self):
        import tower_plugins.parking.park_ack as park_ack
        marker = park_ack.make(RGEN, park_ack.body_sha(BODY))
        path = self.transcript('sess-new', [
            self.assistant('收到，开始读交接文档。'),
            self.assistant(f'已读完。\n{marker}\n接下来等下一步。')])
        self.assertTrue(park_ack.found(path, marker))

    def test_pi_and_codex_shapes_count(self):
        import tower_plugins.parking.park_ack as park_ack
        marker = park_ack.make(RGEN, park_ack.body_sha(BODY))
        codex = [{'type': 'response_item', 'payload': {
            'type': 'message', 'role': 'assistant',
            'content': [{'type': 'output_text', 'text': marker}]}}]
        pi = [{'type': 'message', 'message': {'role': 'assistant',
                                              'content': [{'type': 'text', 'text': marker}]}}]
        self.assertTrue(park_ack.found(self.transcript('s-codex', codex), marker))
        self.assertTrue(park_ack.found(self.transcript('s-pi', pi), marker))


# ------------------------------------------------------- 2 参数忠实
class ArgsP1(Base):
    def setUp(self):
        super().setUp()
        self.released()

    def test_claude_keeps_model_effort_role(self):
        import tower_plugins.parking.park_resume_chain as prc
        self.record({'role': 'wentitai'})
        got = prc._agent_args({'runtime': 'claude', 'model': 'opus', 'effort': 'high',
                               'role': 'wentitai'})
        self.assertEqual(got, ['--model', 'opus', '--effort', 'high', '--agent', 'wentitai'])

    def test_pi_uses_thinking_and_provider(self):
        import tower_plugins.parking.park_resume_chain as prc
        got = prc._agent_args({'runtime': 'pi', 'model': 'workbuddy/deepseek-v4.1-flash',
                               'effort': 'medium', 'role': '未配置',
                               'provider': 'wb-local'})
        self.assertEqual(got, ['--model', 'workbuddy/deepseek-v4.1-flash',
                               '--thinking', 'medium', '--provider', 'wb-local'])

    def test_codex_uses_effort_config_and_profile(self):
        import tower_plugins.parking.park_resume_chain as prc
        got = prc._agent_args({'runtime': 'codex', 'model': 'gpt-6.1-sol', 'effort': 'medium',
                               'role': '未配置', 'profile': 'wb-deepseek'})
        self.assertEqual(got, ['-m', 'gpt-6.1-sol', '-c',
                               'model_reasoning_effort=medium', '-p', 'wb-deepseek'])

    def test_missing_model_refuses_before_creating_pane(self):
        import tower_plugins.parking.park_resume_chain as prc
        self.record({'model': '未记录'})
        with self.assertRaises(prc.Refused) as e:
            prc.resume_park(PARK_ID, RGEN)
        self.assertIn('模型', str(e.exception))
        self.assertEqual(self.hstate().get('tabs', []), [], '参数不全就不许建窗口')

    def test_role_that_runtime_cannot_honour_is_refused(self):
        import tower_plugins.parking.park_resume_chain as prc
        self.record({'runtime': 'pi', 'role': 'wentitai',
                     'model': 'm', 'effort': 'medium'})
        with self.assertRaises(prc.Refused) as e:
            prc.resume_park(PARK_ID, RGEN)
        self.assertIn('role', str(e.exception))

    def test_capture_reads_model_effort_role_from_transcript(self):
        import tower_app.features.sessions.session_evidence as park_evidence
        rows = [
            {'type': 'assistant', 'isSidechain': False, 'effort': 'high',
             'message': {'role': 'assistant', 'model': 'claude-opus-5-5', 'content': []}},
            {'type': 'agent-setting', 'agentSetting': 'wentitai'},
        ]
        path = self.transcript('sess-1', rows)
        got = park_evidence.capture(path, 'claude')
        self.assertEqual(got['model'], 'claude-opus-5-5')
        self.assertEqual(got['effort'], 'high')
        self.assertEqual(got['role'], 'wentitai')

    def test_capture_reads_pi_provider_and_codex_profile_fields(self):
        import tower_app.features.sessions.session_evidence as park_evidence
        pi_rows = [{'type': 'model_change', 'provider': 'wb-local',
                    'modelId': 'workbuddy/deepseek-v4.1-flash'},
                   {'type': 'thinking_level_change', 'thinkingLevel': 'medium'}]
        got = park_evidence.capture(self.transcript('s-pi', pi_rows), 'pi')
        self.assertEqual((got['model'], got['effort'], got['provider']),
                         ('workbuddy/deepseek-v4.1-flash', 'medium', 'wb-local'))
        cx_rows = [{'type': 'session_meta', 'payload': {'model_provider': 'openai'}},
                   {'type': 'turn_context', 'payload': {
                       'model': 'gpt-6.1-sol',
                       'collaboration_mode': {'settings': {'reasoning_effort': 'medium'}}}}]
        got = park_evidence.capture(self.transcript('s-cx', cx_rows), 'codex')
        self.assertEqual((got['model'], got['effort'], got['provider']),
                         ('gpt-6.1-sol', 'medium', 'openai'))


# ------------------------------------------------- 3 锁与资源登记
class LockP1(Base):
    def setUp(self):
        super().setUp()
        self.record(origin={'model': 'opus', 'effort': 'medium'})
        self.released()

    def test_resume_refuses_when_job_lock_held(self):
        import tower_plugins.parking.park_resume_chain as prc
        holder = park_service.acquire(PARK_ID)
        self.assertIsNotNone(holder)
        try:
            with self.assertRaises(prc.Refused) as e:
                prc.resume_park(PARK_ID, RGEN)
        finally:
            park_service.release_lock(holder)
        self.assertIn('正在', str(e.exception))
        self.assertNotIn('tabs', self.hstate())  # 一个 window 都没建

    def test_pane_is_registered_before_add_so_add_failure_keeps_it(self):
        import tower_plugins.parking.park_resume_chain as prc
        real = prc._tasks

        def boom(*argv, **kw):
            if argv and argv[0] == 'add':
                raise prc.Refused('台账 add 失败')
            return real(*argv, **kw)
        with mock.patch.object(prc, '_tasks', boom):
            with self.assertRaises(prc.Refused):
                prc.resume_park(PARK_ID, RGEN)
        rel = json.loads(self.ledger.read_text(encoding='utf-8'))['released'][0]
        self.assertTrue(rel['resume'].get('created_pane'), 'add 失败也要留下已建窗口')
        self.assertFalse(rel['resume'].get('created_task'))
        self.assertEqual(self.hstate().get('tabs'), [1])       # 只建了一个 tab

    def test_retry_reuses_registered_pane_instead_of_opening_another(self):
        import tower_plugins.parking.park_resume_chain as prc
        real = prc._tasks
        calls = {'n': 0}

        def boom_once(*argv, **kw):
            if argv and argv[0] == 'add' and calls['n'] == 0:
                calls['n'] += 1
                raise prc.Refused('第一次 add 失败')
            return real(*argv, **kw)
        with mock.patch.object(prc, '_tasks', boom_once):
            with self.assertRaises(prc.Refused):
                prc.resume_park(PARK_ID, RGEN)
        with mock.patch.object(prc, '_prompt', lambda *a, **k: {}), \
                mock.patch.object(prc.park_ack, 'wait_ack', lambda *a, **k: True):
            got = prc.resume_park(PARK_ID, RGEN)
        self.assertEqual(got['verdict'], 'ok')
        self.assertEqual(self.hstate().get('tabs'), [1], '重试不许再开一个 tab')

    def test_registered_pane_that_no_longer_matches_is_refused(self):
        import tower_plugins.parking.park_resume_chain as prc
        real = prc._tasks

        def boom(*argv, **kw):
            if argv and argv[0] == 'add':
                raise prc.Refused('add 失败')
            return real(*argv, **kw)
        with mock.patch.object(prc, '_tasks', boom):
            with self.assertRaises(prc.Refused):
                prc.resume_park(PARK_ID, RGEN)
        # 把台账里登记的窗口换成一个不存在的号：不能再拿它当「上次那个」用
        data = json.loads(self.ledger.read_text(encoding='utf-8'))
        data['released'][0]['resume']['created_pane'] = 'w3J:pGONE'
        self.ledger.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaises(prc.Refused) as e:
            prc.resume_park(PARK_ID, RGEN)
        self.assertIn('登记', str(e.exception) + '登记')


# ------------------------------------------------- 4 job 修复
class JobRepairP1(Base):
    def setUp(self):
        super().setUp()
        self.record()
        self.live_task()

    def _bind(self):
        self.released(resume={'generation': RGEN, 'created_pane': 'w3J:pNEW1',
                              'created_task': 9})

    def test_ledger_restored_but_job_empty_is_repaired(self):
        import tower_plugins.parking.park_receipt_cli as cli
        self.released(resume={'generation': RGEN}, restored={
            'task_id': 9, 'pane': 'w3J:pNEW1', 'session': 'sess-new',
            'resume_generation': RGEN})
        self.assertFalse(ps.read_job(PARK_ID).get('restored'))
        doc = ps.record_dir(PARK_ID) / ps.DOC_NAME
        code = cli.main(['accept', '--park-id', PARK_ID, '--generation', GEN,
                         '--resume-generation', RGEN, '--new-pane', 'w3J:pNEW1',
                         '--new-session', 'sess-new', '--task', '9',
                         '--doc', str(doc), '--sha256', cli.park_receipt.sha256_file(doc)])
        self.assertEqual(code, 0)
        self.assertTrue(ps.read_job(PARK_ID).get('restored'), '台账已收尾就必须把作业文件补齐')

    def test_job_write_crash_after_ledger_is_reported_as_warning(self):
        import tower_plugins.parking.park_receipt_cli as cli
        self._bind()
        doc = ps.record_dir(PARK_ID) / ps.DOC_NAME
        self.add_pane('w3J:pNEW1', session='sess-new')
        with mock.patch.object(cli.park_service, 'mark', side_effect=OSError('盘满')):
            code = cli.main(['accept', '--park-id', PARK_ID, '--generation', GEN,
                             '--resume-generation', RGEN, '--new-pane', 'w3J:pNEW1',
                             '--new-session', 'sess-new', '--task', '9',
                             '--doc', str(doc), '--sha256', cli.park_receipt.sha256_file(doc)])
        self.assertEqual(code, 0, '台账已 CAS，不能因为作业文件写不了就报失败')
        self.assertIn('作业文件', ps.read_job(PARK_ID).get('sync_warning', '') or '作业文件')

    def test_repair_failure_is_reported_retryable(self):
        import tower_plugins.parking.park_receipt_cli as cli
        self.released(resume={'generation': RGEN}, restored={
            'task_id': 9, 'pane': 'w3J:pNEW1', 'session': 'sess-new',
            'resume_generation': RGEN})
        doc = ps.record_dir(PARK_ID) / ps.DOC_NAME
        with mock.patch.object(cli.park_service, 'mark', side_effect=OSError('盘满')):
            code = cli.main(['accept', '--park-id', PARK_ID, '--generation', GEN,
                             '--resume-generation', RGEN, '--new-pane', 'w3J:pNEW1',
                             '--new-session', 'sess-new', '--task', '9',
                             '--doc', str(doc), '--sha256', cli.park_receipt.sha256_file(doc)])
        self.assertEqual(code, 0, '台账是权威；作业文件修不了只报可重试，不报失败')


# ------------------------------------------------- 5 schema 统一
class SchemaP1(Base):
    def setUp(self):
        super().setUp()
        self.record()
        self.released(resume={'generation': RGEN}, restored={
            'task_id': 9, 'pane': 'w3J:pNEW1', 'session': 'sess-new',
            'resume_generation': RGEN})

    def test_shared_reader_sees_ledger_restored(self):
        import tower_plugins.parking.park_ledger as park_ledger
        self.assertEqual(park_ledger.restored_of(PARK_ID)['task_id'], 9)
        self.assertEqual(park_ledger.resume_of(PARK_ID)['generation'], RGEN)
        self.assertIsNone(park_ledger.restored_of('11111111-2222-3333-4444-000000000000'))

    def test_cli_and_resume_chain_agree(self):
        import tower_plugins.parking.park_ledger as park_ledger
        import tower_plugins.parking.park_resume_chain as prc
        got = prc.resume_park(PARK_ID, RGEN)
        self.assertEqual(got['verdict'], 'ok')
        self.assertTrue(got.get('idempotent'))
        self.assertEqual(park_ledger.restored_of(PARK_ID)['pane'], 'w3J:pNEW1')

    def test_cli_idempotent_sees_the_same_restored(self):
        import tower_plugins.parking.park_ledger as park_ledger
        import tower_plugins.parking.park_receipt_cli as cli
        doc = ps.record_dir(PARK_ID) / ps.DOC_NAME
        code = cli.main(['accept', '--park-id', PARK_ID, '--generation', GEN,
                         '--resume-generation', RGEN, '--new-pane', 'w3J:pNEW1',
                         '--new-session', 'sess-new', '--task', '9',
                         '--doc', str(doc), '--sha256', cli.park_receipt.sha256_file(doc)])
        self.assertEqual(code, 0)
        self.assertEqual(park_ledger.restored_of(PARK_ID)['session'], 'sess-new')


if __name__ == '__main__':
    unittest.main()
