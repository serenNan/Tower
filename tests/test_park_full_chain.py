"""整链（非全 mock）：真文件 + 真台账锁 + 真 CLI 参数解析，只有 herdr 是假的可执行脚本。

场景按主审要求：停放 → 关窗 → 释放 → 旧号被别的线拿走 → 总管建新窗口登记 → 新会话 accept → restored。
sparse 源行（只有实际用到的字段），台账用显式临时根，不碰 HOME、不碰 main 真实数据。
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SD = ROOT / 'skills/central-hub/scripts'
sys.path.insert(0, str(SD))
sys.path.insert(0, str(ROOT))

import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'
RGEN = 'rgen00000001'


from tests.park_fake_herdr import FakeHerdrScript


class FullChainTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in
                     ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'TOWER_TASKS_FILE',
                      'HERDR_PANE_ID', 'HERDR_BIN_PATH', 'FAKE_HERDR_STATE',
                      'TOWER_AGENT_MESSAGES_DB', 'TOWER_PIN_CMD', 'TOWER_CLAUDE_PROJECTS',
                      'TOWER_SESSION_META_FILE')}
        os.environ['TOWER_SESSION_META_FILE'] = str(self.tmp / 'session-meta.json')  # 登记任务会写显示名，别留给后面的测试
        os.environ['TOWER_PARKING_ROOT'] = str(self.tmp / 'parking')
        os.environ['TOWER_PARKING_JOBS'] = str(self.tmp / 'jobs')
        self.ledger = self.tmp / 'tasks.json'
        os.environ['TOWER_TASKS_FILE'] = str(self.ledger)
        os.environ.pop('HERDR_PANE_ID', None)
        self.state = self.tmp / 'herdr.json'
        self.state.write_text(json.dumps({'panes': [
            {'pane_id': 'w3J:p1', 'tab_id': 'tab0', 'agent': 'claude', 'cwd': str(self.tmp),
             'agent_session': {'value': 'sess-1.jsonl'}, 'terminal_id': 't0'}],
            'transcript': ''}), encoding='utf-8')
        state = json.loads(self.state.read_text())
        state['panes'].append({'pane_id': 'w3J:p0', 'agent': 'claude', 'cwd': str(self.tmp),
                               'agent_session': {'value': 'sess-0.jsonl'}})
        self.state.write_text(json.dumps(state))
        self.herdr = FakeHerdrScript(self.tmp / 'herdr', self.state)
        os.environ['HERDR_BIN_PATH'] = str(self.herdr.path)
        os.environ['FAKE_HERDR_STATE'] = str(self.state)
        os.environ['TOWER_PIN_CMD'] = ''   # 别让后台置顶刷新跑真 sync（会按真 herdr 判掉线）
        # 登记表库得真实存在：库不存在按「读不到」拒绝，等于谁都停不了
        os.environ['TOWER_AGENT_MESSAGES_DB'] = str(self.tmp / 'msg.sqlite3')
        from tower_plugins.messages.store import Store
        Store(os.environ['TOWER_AGENT_MESSAGES_DB'])
        projects = self.tmp / 'projects' / 'proj'
        projects.mkdir(parents=True)
        self.rec = self.tmp / 'rec.jsonl'
        self.rec.write_text('\n'.join(json.dumps(r) for r in [
            {'type': 'assistant', 'sessionId': 'sess-1', 'cwd': str(self.tmp), 'effort': 'medium',
             'isSidechain': False,
             'message': {'role': 'assistant', 'model': 'opus',
                         'content': [{'type': 'text', 'text': '干完了'}]}}]) + '\n',
            encoding='utf-8')
        self.transcript = projects / 'sess-new.jsonl'
        self.transcript.write_text('', encoding='utf-8')
        os.environ['TOWER_CLAUDE_PROJECTS'] = str(self.tmp / 'projects')
        state = json.loads(self.state.read_text(encoding='utf-8'))
        state['transcript'] = str(self.transcript)   # 假 herdr 回 ACK 时写进这里
        self.state.write_text(json.dumps(state), encoding='utf-8')
        self.ledger.write_text(json.dumps({'next_id': 1, 'id_schema_version': 2,
                                           'task_ids': {'work': 1}, 'tasks': [], 'released': []}),
                               encoding='utf-8')

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    # ---------- 真子进程 ----------
    def tasks(self, *argv):
        got = subprocess.run([sys.executable, str(ROOT / 'tower_app/tasks.py'), *argv],
                             capture_output=True, text=True, cwd=str(self.tmp))
        return got.returncode, got.stdout, got.stderr

    def cli(self):
        """真 CLI 进程（真 argparse、真子进程台账）：返回 (code, 解析后的 stdout)。"""
        def run(*argv):
            if argv[0] == 'ready':
                body = ps.job_path(PARK_ID).with_suffix('.body.md')
                body.write_text(ps.load(PARK_ID)[1])
                os.environ['HERDR_PANE_ID'] = 'w3J:p1'
                result = run('submit', '--park-id', PARK_ID, '--body-file', str(body))
                self.assertEqual(result[0], 0, result)
                os.environ['HERDR_PANE_ID'] = 'w3J:p0'
            got = subprocess.run([sys.executable, str(SD / 'park_receipt_cli.py'), *argv],
                                 capture_output=True, text=True, cwd=str(self.tmp))
            body = got.stdout
            try:
                data = json.loads(body)
            except ValueError:
                data = {'_raw': body, '_err': got.stderr}
            return got.returncode, data
        return run

    def data(self):
        return json.loads(self.ledger.read_text(encoding='utf-8'))

    def doc(self):
        return ps.record_dir(PARK_ID) / ps.DOC_NAME

    def sha(self):
        import hashlib
        return hashlib.sha256(self.doc().read_bytes()).hexdigest()

    def add(self, title='货代规则修复', pane='w3J:p1'):
        code, out, err = self.tasks('add', '--title', title, '--space', 'w3J', '--pane', pane,
                                    '--hub', 'work', '--cat', 'fix', '--company', '乙方',
                                    '--runtime', 'claude')
        self.assertEqual(code, 0, err)
        return json.loads(out)['id']

    def test_full_chain_number_reused_then_new_pane_restored(self):
        tid = self.add()
        record = {'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00', 'stage': 'check',
                  'generation': GEN,
                  'task': {'id': tid, 'hub': 'work', 'space': 'w3J', 'title': '货代规则修复',
                           'company': '乙方', 'cat': 'fix'},
                  'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude',
                             'model': 'opus', 'effort': 'medium', 'role': '未配置',
                             'cwd': str(self.tmp), 'terminal_id': 't0',
                             'parent_session': 'sess-0', 'transcript': str(self.rec)},
                  'evidence': {'captured_at': '2026-11-13T09:59:00'}}
        park_service.create(record, '## 目标\n读文档\n')

        # 1) 上级定稿 + ready（真 CLI 参数解析、真文件校验）
        run = self.cli()
        code, got = run('ready', '--park-id', PARK_ID, '--generation', GEN,
                        '--doc', str(self.doc()), '--sha256', self.sha(), '--session', 'sess-0')
        self.assertEqual(code, 0, got)
        self.assertEqual(ps.read_job(PARK_ID)['confirmation']['by'], 'sess-0')

        # 2) continue：真 CLI 跑完 校验→保号→关窗复核→释放编号
        code, got = run('continue', '--park-id', PARK_ID)
        self.assertEqual(code, 0, got)
        self.assertEqual(got['status'], 'parked')
        self.assertNotIn('w3J:p1', [p['pane_id'] for p in self.herdr.panes()])          # 原窗口真关了
        self.assertEqual(self.data()['tasks'], [])        # 活动台账里没有了
        rel = next(r for r in self.data()['released'] if r['park_id'] == PARK_ID)
        self.assertEqual(rel['task_id'], tid)
        self.assertTrue(self.doc().exists())              # 文档长期保留

        # 3) 旧号被别的线拿走（真 add，不是改 JSON）
        other = self.add('别人的新线', pane='w3J:p2')
        self.assertEqual(other, tid, '本测试假设 free_id 会分回刚空出的号')

        # 4) 总管恢复：真 CLI resume 建新 pane、分新号、起会话、accept、resolved
        code, got = run('resume', '--park-id', PARK_ID, '--resume-generation', RGEN)
        self.assertEqual(code, 0, got)
        self.assertEqual(got['verdict'], 'ok')
        self.assertNotEqual(got['task_id'], tid, '旧号已被占，必须给新号')
        self.assertEqual(got['session'], 'sess-new')
        live = self.data()['tasks']
        self.assertEqual(len(live), 2)                    # 别人的线 + 恢复出来的线
        rec = next(r for r in self.data()['released'] if r['park_id'] == PARK_ID)
        self.assertEqual(rec['restored']['pane'], got['pane'])
        self.assertEqual(rec['restored']['resume_generation'], RGEN)
        self.assertEqual(rec['resume']['created_pane'], got['pane'])   # 在途登记留痕
        self.assertEqual(ps.read_job(PARK_ID)['status'], 'restored')
        prompts = json.loads(self.state.read_text(encoding='utf-8'))['prompts']
        self.assertIn(str(self.doc()), prompts[0][-1])     # 新会话被要求先读交接文档

        # 5) 再发一次恢复：幂等，不再开窗口、不再占号
        before = len(json.loads(self.state.read_text(encoding='utf-8'))['panes'])
        code, got = run('resume', '--park-id', PARK_ID, '--resume-generation', RGEN)
        self.assertEqual(code, 0, got)
        self.assertEqual(len(json.loads(self.state.read_text(encoding='utf-8'))['panes']), before)
        self.assertEqual(len(self.data()['tasks']), 2)

    def test_resume_refuses_second_generation_while_first_in_flight(self):
        """G1 已经建出新窗口/新号但没 accept，G2 换新代次再来必须被拒。"""
        tid = self.add()
        park_service.create({'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00',
                             'stage': 'check', 'generation': GEN,
                             'task': {'id': tid, 'hub': 'work', 'space': 'w3J',
                                      'title': '货代规则修复', 'company': '乙方', 'cat': 'fix'},
                             'origin': {'pane': 'w3J:p1', 'session': 'sess-1',
                                        'runtime': 'claude', 'model': 'opus', 'effort': 'medium',
                                        'role': '未配置', 'cwd': str(self.tmp),
                                        'transcript': str(self.rec),
                                        'parent_session': 'sess-0'}}, '## 目标\n读文档\n')
        run = self.cli()
        run('ready', '--park-id', PARK_ID, '--generation', GEN, '--doc', str(self.doc()),
            '--sha256', self.sha(), '--session', 'sess-0')
        self.assertEqual(run('continue', '--park-id', PARK_ID)[0], 0)
        # 模拟 G1 建了窗口/号但没收尾
        self.assertEqual(self.tasks('park-resume-claim', '--park-id', PARK_ID, '--generation', GEN,
                                    '--resume-generation', 'rgen-G1')[0], 0)
        self.assertEqual(self.tasks('park-resume-created', '--park-id', PARK_ID,
                                    '--resume-generation', 'rgen-G1',
                                    '--new-pane', 'w3J:pX', '--task', '5')[0], 0)
        code, got = run('resume', '--park-id', PARK_ID, '--resume-generation', 'rgen-G2')
        self.assertEqual(code, 1, got)
        self.assertIn('在途', json.dumps(got, ensure_ascii=False))
        self.assertEqual(len(self.data()['tasks']), 0)  # 没有多开一条线

    def test_accept_via_cli_after_ledger_failure_is_retryable(self):
        """accept 子命令：台账写失败不算成功；写成功一次即收尾，重跑幂等。"""
        tid = self.add()
        park_service.create({'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00',
                             'stage': 'check', 'generation': GEN,
                             'task': {'id': tid, 'hub': 'work', 'space': 'w3J',
                                      'title': '货代规则修复', 'company': '乙方', 'cat': 'fix'},
                             'origin': {'pane': 'w3J:p1', 'session': 'sess-1',
                                        'runtime': 'claude', 'model': 'opus', 'effort': 'medium',
                                        'role': '未配置', 'cwd': str(self.tmp),
                                        'transcript': str(self.rec),
                                        'parent_session': 'sess-0'}}, '## 目标\n读文档\n')
        run = self.cli()
        run('ready', '--park-id', PARK_ID, '--generation', GEN, '--doc', str(self.doc()),
            '--sha256', self.sha(), '--session', 'sess-0')
        self.assertEqual(run('continue', '--park-id', PARK_ID)[0], 0)
        self.assertEqual(self.tasks('park-resume-claim', '--park-id', PARK_ID, '--generation', GEN,
                                    '--resume-generation', RGEN)[0], 0)
        new_id = self.add('恢复出来的线', pane='w3J:p9')
        state = json.loads(self.state.read_text(encoding='utf-8'))
        state['panes'].append({'pane_id': 'w3J:p9', 'tab_id': 'tab0', 'agent': 'claude',
                               'cwd': str(self.tmp),
                               'agent_session': {'value': 'sess-new.jsonl'},
                               'terminal_id': 't9'})
        self.state.write_text(json.dumps(state), encoding='utf-8')
        good = self.ledger.read_text(encoding='utf-8')
        self.ledger.write_text('{坏掉的台账', encoding='utf-8')
        code, got = run('accept', '--park-id', PARK_ID, '--generation', GEN,
                        '--resume-generation', RGEN, '--new-pane', 'w3J:p9',
                        '--new-session', 'sess-new', '--task', str(new_id),
                        '--doc', str(self.doc()), '--sha256', self.sha())
        self.assertEqual(code, 1, got)
        self.assertFalse(ps.read_job(PARK_ID).get('restored'))
        self.ledger.write_text(good, encoding='utf-8')
        code, got = run('accept', '--park-id', PARK_ID, '--generation', GEN,
                        '--resume-generation', RGEN, '--new-pane', 'w3J:p9',
                        '--new-session', 'sess-new', '--task', str(new_id),
                        '--doc', str(self.doc()), '--sha256', self.sha())
        self.assertEqual(code, 0, got)
        rec = next(r for r in self.data()['released'] if r['park_id'] == PARK_ID)
        self.assertEqual(rec['restored']['task_id'], new_id)


if __name__ == '__main__':
    unittest.main()
