"""主审 P1 的红测：路径/台账 CAS 顺序/CLI 边界/回执身份/并发恢复。

这些测试先在旧实现上跑红，再改实现转绿。断言只针对行为，不针对实现细节。
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SD = ROOT / 'skills/central-hub/scripts'
sys.path.insert(0, str(SD))
sys.path.insert(0, str(ROOT))

import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'


def meta(parent='sess-0', cwd='/repo'):
    return {
        'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00', 'stage': 'check',
        'generation': GEN,
        'task': {'id': 7, 'hub': 'work', 'space': 'w3J', 'title': '货代规则修复',
                 'company': '乙方', 'cat': 'fix'},
        'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude', 'model': 'opus',
                   'effort': 'medium', 'role': '未配置', 'cwd': cwd, 'transcript': '/tmp/r.jsonl',
                   'parent_session': parent},
        'evidence': {'captured_at': '2026-11-13T09:59:00'},
    }


class Env(unittest.TestCase):
    """所有存档/作业/台账都落显式临时根，不碰 main 真实数据，也不改 HOME。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in
                     ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'TOWER_TASKS_FILE',
                      'HERDR_PANE_ID', 'HERDR_BIN_PATH', 'TOWER_PIN_CMD')}
        os.environ['TOWER_PARKING_ROOT'] = str(self.tmp / 'parking')
        os.environ['TOWER_PARKING_JOBS'] = str(self.tmp / 'jobs')
        self.ledger = self.tmp / 'tasks.json'
        os.environ['TOWER_TASKS_FILE'] = str(self.ledger)
        # 空串关掉后台置顶刷新：那条链会跑真 herdr 做 sync，把临时台账里的新号判成 pane gone
        os.environ['TOWER_PIN_CMD'] = ''
        os.environ.pop('HERDR_PANE_ID', None)
        os.environ['HERDR_BIN_PATH'] = str(self.tmp / 'herdr')
        self.write_ledger([{'id': 7, 'title': '货代规则修复', 'hub': 'work', 'space': 'w3J',
                            'state': 'running', 'pane': 'w3J:p1', 'session': 'sess-1',
                            'cwd': '/repo', 'runtime': 'claude', 'model': 'opus',
                            'effort': 'medium', 'company': '乙方', 'cat': 'fix'}])
        self.fake_herdr(self.tmp / 'herdr', panes={'w3J:p9': 'sess-new'})
        ps.write(meta(cwd=str(self.tmp)), '## 目标\n读文档\n')
        self.doc = ps.record_dir(PARK_ID) / ps.DOC_NAME

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def fake_herdr(self, path, panes):
        """真可执行的假 herdr：脚本侧照常 subprocess 调它，只回 JSON，不碰真实会话。"""
        listing = json.dumps([{'pane_id': p, 'agent': 'claude', 'cwd': str(self.tmp),
                               'agent_session': {'value': s}, 'terminal_id': 't-' + p}
                              for p, s in panes.items()])
        path.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = pane ] && [ "$2" = list ]; then\n'
            f"  printf '%s' '{json.dumps({'result': {'panes': json.loads(listing)}})}'\n"
            '  exit 0\nfi\n'
            'if [ "$1" = pane ] && [ "$2" = close ]; then printf \'{"result":{}}\' ; exit 0 ; fi\n'
            'echo "假 herdr 只认 pane list/close" >&2; exit 3\n', encoding='utf-8')
        path.chmod(0o755)

    def write_ledger(self, tasks, released=None):
        self.ledger.write_text(json.dumps({
            'next_id': max([8] + [t['id'] + 1 for t in tasks]), 'task_ids': {'work': 60},
            'id_schema_version': 2, 'tasks': tasks, 'released': released or []}),
            encoding='utf-8')

    def sha(self):
        return hashlib.sha256(self.doc.read_bytes()).hexdigest()

    def ledger_json(self):
        return json.loads(self.ledger.read_text(encoding='utf-8'))


class PathP1(Env):
    """P1-1：CLI 里的 tasks.py 路径与 skill 里的路径都必须指当前代码根，指不到真文件就是红的。"""

    def test_cli_tasks_path_points_at_real_file(self):
        import tower_plugins.parking.park_receipt_cli as cli
        path = cli._tasks_py()
        self.assertTrue(Path(path).is_file(), f'{path} 不是真文件')
        self.assertEqual(Path(path), ROOT / 'tower_app' / 'tasks.py')

    def test_cli_task_of_uses_real_get_subcommand(self):
        """tasks.py get 是真子命令；查不存在的号返回非零，不能当成「任务存在」。"""
        import tower_plugins.parking.park_receipt_cli as cli
        self.assertIsNone(cli._task_of(999))
        got = cli._task_of(7)
        self.assertEqual(got.get('id'), 7)

    def test_cli_importable_from_foreign_cwd_without_core_syspath(self):
        """在别的项目 cwd 下跑也不能 ModuleNotFoundError：不许靠 sys.path 塞 core 绕过。"""
        script = SD / 'park_receipt_cli.py'
        out = subprocess.run([sys.executable, str(script), '--help'],
                             capture_output=True, text=True, cwd=str(self.tmp))
        self.assertEqual(out.returncode, 0, out.stderr[-800:])

    def test_skill_commands_point_at_existing_files(self):
        text = (ROOT / 'skills/session-parking/SKILL.md').read_text(encoding='utf-8')
        self.assertNotIn('tower_app/../tasks.py', text)
        self.assertIn('tower_app/tasks.py', text)
        for line in text.splitlines():
            if 'tasks.py' not in line or not line.strip().startswith(('python3', 'park_receipt')):
                continue
            token = line.split()[1] if line.split()[0] == 'python3' else line.split()[0]
            if 'tasks.py' in token and 'skills' not in token:
                self.assertTrue((ROOT / token).is_file(), f'skill 里的路径不存在: {token}')


class LedgerCasP1(Env):
    """P1-2：accept 必须台账 CAS 成功后才算收尾；台账非零不得留 restored，重试补提交。"""

    LIVE9 = {'id': 9, 'title': '恢复出来的线', 'hub': 'work', 'space': 'w3J',
             'state': 'running', 'pane': 'w3J:p9', 'session': 'sess-new', 'cwd': '/repo',
             'model': 'opus', 'effort': 'medium'}

    def _claim(self):
        self.write_ledger([dict(self.LIVE9, cwd=str(self.tmp))], released=[
            {'park_id': PARK_ID, 'task_id': 7, 'generation': GEN, 'space': 'w3J',
             'hub': 'work', 'title': '货代规则修复', 'company': '乙方', 'cat': 'fix',
             'resume': {'generation': 'rgen-A'}}])
        ps.write_job(PARK_ID, {'resume': {'generation': 'rgen-A'}, 'stage': 'parked',
                               'status': 'parked'})

    def accept(self):
        import tower_plugins.parking.park_receipt_cli as cli
        return cli.main(['accept', '--park-id', PARK_ID, '--generation', GEN,
                         '--resume-generation', 'rgen-A', '--new-pane', 'w3J:p9',
                         '--new-session', 'sess-new', '--task', '9',
                         '--doc', str(self.doc), '--sha256', self.sha()])

    def test_accept_fails_and_keeps_no_restored_when_ledger_returns_nonzero(self):
        import tower_plugins.parking.park_receipt_cli as cli  # noqa: F401
        self._claim()
        good = self.ledger.read_text(encoding='utf-8')
        self.ledger.write_text('{坏掉的台账', encoding='utf-8')  # 真子进程必然非零
        try:
            code = self.accept()
        finally:
            self.ledger.write_text(good, encoding='utf-8')
        self.assertEqual(code, 1, '台账失败却回成功 = 假成功')
        self.assertFalse(ps.read_job(PARK_ID).get('restored'), '台账失败却写了 restored = 假成功')
        self.assertFalse(self.ledger_json()['released'][0].get('restored'))

    def test_accept_retry_after_ledger_failure_writes_exactly_one_restored(self):
        """第一次台账失败 → 不留 restored；第二次台账成功 → 恰好一份 restored。"""
        self._claim()
        good = self.ledger.read_text(encoding='utf-8')
        self.ledger.write_text('{坏掉的台账', encoding='utf-8')
        self.assertEqual(self.accept(), 1)
        self.assertFalse(ps.read_job(PARK_ID).get('restored'))
        self.ledger.write_text(good, encoding='utf-8')
        self.assertEqual(self.accept(), 0)
        data = self.ledger_json()
        rec = next(r for r in data['released'] if r['park_id'] == PARK_ID)
        self.assertEqual(rec['restored']['pane'], 'w3J:p9')
        self.assertEqual(rec['restored']['resume_generation'], 'rgen-A')
        self.assertEqual(ps.read_job(PARK_ID)['restored']['pane'], 'w3J:p9')
        # 重跑幂等：不再新增会话/号，也不重复收尾
        self.assertEqual(self.accept(), 0)
        recs = [r for r in self.ledger_json()['released'] if r['park_id'] == PARK_ID]
        self.assertEqual(len(recs), 1)
        self.assertEqual(len(self.ledger_json()['tasks']), 1)


class ReceiptP1(Env):
    """P1-5：ready 的 --doc 必须是该 uuid 的唯一文档；accept 要新会话真绑定。"""

    def test_ready_refuses_doc_path_that_is_not_the_record_doc(self):
        import tower_plugins.parking.park_receipt as rc
        other = self.tmp / 'other.md'
        other.write_text(self.doc.read_text(encoding='utf-8'), encoding='utf-8')
        got = rc.ready(PARK_ID, GEN, 'doc', rc.sha256_file(other), session='sess-0',
                       doc=str(other))
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('文档', got['reason'])

    def test_ready_accepts_the_record_doc_path(self):
        from tests.park_self_fixture import submitted
        submitted(PARK_ID)
        caller = mock.patch('tower_plugins.parking.park_auth.current', return_value={'pane': 'w3J:p0', 'session': 'sess-0'})
        caller.start()
        self.addCleanup(caller.stop)
        import tower_plugins.parking.park_receipt as rc
        got = rc.ready(PARK_ID, GEN, 'doc', rc.sha256_file(self.doc), session='sess-0',
                       doc=str(self.doc))
        self.assertEqual(got['verdict'], 'ok', got)

    def test_accept_refuses_new_session_that_is_not_the_actual_caller(self):
        """上级只填 --new-session 代认不行：必须是新窗口里实际绑定的会话。"""
        import tower_plugins.parking.park_receipt as rc
        self._finalize(rc)
        self._claim_ledger()
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-claimed', 9, str(self.doc),
                        rc.sha256_file(self.doc), pane_exists=lambda p: True,
                        pane_session=lambda p: 'sess-real', task_of=lambda n: {
                            'id': 9, 'pane': 'w3J:p9', 'state': 'running', 'session': 'sess-real'},
                        ledger_resume='rgen-A')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('会话', got['reason'])

    def _finalize(self, rc):
        rc.ready(PARK_ID, GEN, 'doc', rc.sha256_file(self.doc), session='sess-0', doc=str(self.doc))

    def _claim_ledger(self):
        self.write_ledger([], released=[{'park_id': PARK_ID, 'task_id': 7, 'generation': GEN,
                                         'space': 'w3J', 'hub': 'work', 'title': '货代规则修复',
                                         'resume': {'generation': 'rgen-A'}}])


class NotifyP1(Env):
    """P1-4：给上级的真消息必须带「ready 之后你在非源窗口自动 continue」，命令可直接粘。"""

    def _route(self):
        import tower_plugins.parking.park_route as park_route
        return park_route

    def test_request_args_carry_executable_ready_and_continue(self):
        import shlex
        import tower_plugins.parking.park_route as park_route
        got = park_route.request_args(PARK_ID, GEN, 'sess-0', real='sess-0', parent='sess-0',
                                      doc=str(self.doc))
        self.assertEqual(got['verdict'], 'ok', got)
        text = got['text']
        self.assertIn('continue', text)
        self.assertIn('--park-id ' + PARK_ID, text)
        self.assertRegex(text, '非源窗口|别的窗口|本窗口外')
        for line in got['commands']:
            argv = shlex.split(line)
            self.assertIn('park_receipt_cli.py', line)
            self.assertTrue(any(Path(a).is_file() for a in argv[:3] if a.startswith('/')),
                            f'脚本路径不存在: {line}')
        self.assertIn('ready', got['commands'][0])
        self.assertIn('continue', got['commands'][1])

    def test_commands_survive_paths_with_spaces(self):
        import shlex
        import tower_plugins.parking.park_route as park_route
        doc = self.tmp / 'my dir' / "o'brien.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text('x', encoding='utf-8')
        got = park_route.request_args(PARK_ID, GEN, 'sess-0', real='sess-0', parent='sess-0',
                                      doc=str(doc))
        ready = shlex.split(got['commands'][0])
        self.assertIn(str(doc), ready)

    def test_notify_parent_old_transport_is_offline(self):
        import tower_plugins.parking.park_service as park_service
        sent = []
        parent = park_service.notify_parent(PARK_ID, transport=lambda payload: sent.append(payload), doc=str(self.doc))
        self.assertEqual(parent, 'sess-0')
        self.assertEqual(sent, [])
        self.assertNotIn('confirmation', ps.read_job(PARK_ID))


class ConcurrencyP1(Env):
    """P1-6：G1 在途时不能因为 G2 重试再开一个新 pane / 再占一个号。"""

    def test_second_claim_while_g1_has_created_pane_is_refused(self):
        import tower_plugins.parking.park_resume_chain as prc
        self.write_ledger([], released=[{'park_id': PARK_ID, 'task_id': 7, 'generation': GEN,
                                         'space': 'w3J', 'hub': 'work', 'title': '货代规则修复',
                                         'resume': {'generation': 'rgen-A',
                                                    'created_pane': 'w3J:p9',
                                                    'created_task': 9}}])
        with self.assertRaises(prc.Refused) as e:
            prc.resume_park(PARK_ID, 'rgen-B')
        self.assertIn('在途', str(e.exception))


if __name__ == '__main__':
    unittest.main()
