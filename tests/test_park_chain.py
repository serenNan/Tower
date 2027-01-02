"""停放整链（隔离）：真文件 + 真台账 + 假 herdr/假消息，跑完 park→prepare→close→release 与
resume→accept→restored，全程不碰任何真实会话。

关窗与消息投递都换成本测试的假实现：herdr 的 pane list/close 由 fake_herdr 提供，
上级消息只记录、不投递；恢复侧的新 pane 也由 fake_herdr 报告「已存在」。
"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SD = ROOT / 'skills/central-hub/scripts'
sys.path.insert(0, str(SD))
sys.path.insert(0, str(ROOT))

import tower_plugins.hub.closeout.close_line_steps as close_line_steps
import tower_plugins.parking.park_receipt as park_receipt
import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps
from tower_app import tasks as ledger
from tower_plugins.hub.ledger import tasks_park

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'
RGEN = 'rgen00000001'


class FakeHerdr:
    """假 herdr：只有我们声明存在的 pane 才算在；close 后立刻消失。"""

    def __init__(self, panes=()):
        self.panes = set(panes)
        self.closed = []

    def __call__(self, argv):
        argv = [a for a in argv if not a.startswith('/')]  # 调用方带 herdr 绝对路径
        if argv[:2] == ['pane', 'list']:
            return json.dumps({'result': {'panes': [{'pane_id': p} for p in sorted(self.panes)]}})
        if argv[:2] == ['pane', 'close']:
            self.closed.append(argv[2])
            self.panes.discard(argv[2])
            return json.dumps({'result': {}})
        raise AssertionError(f'未预期的 herdr 调用: {argv}')


class ChainTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in
                     ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'TOWER_TASKS_FILE', 'HERDR_PANE_ID',
                      'TOWER_PIN_CMD', 'TOWER_SESSION_META_FILE')}
        os.environ['TOWER_SESSION_META_FILE'] = str(self.root / 'session-meta.json')  # 登记任务会写显示名，别留给后面的测试
        os.environ['TOWER_PARKING_ROOT'] = str(self.root / 'parking')
        os.environ['TOWER_PARKING_JOBS'] = str(self.root / 'jobs')
        self.tasks_file = self.root / 'tasks.json'
        self.tasks_file.write_text(json.dumps({'next_id': 1, 'tasks': [], 'id_schema_version': 2}),
                                   encoding='utf-8')
        os.environ['TOWER_TASKS_FILE'] = str(self.tasks_file)
        os.environ['TOWER_PIN_CMD'] = ''   # 别让后台置顶刷新跑真 sync 关掉临时台账里的号
        os.environ['HERDR_PANE_ID'] = 'w3J:pSELF'
        self.msg = []
        self.herdr = FakeHerdr({'w3J:p1'})

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    # ---------- 小工具 ----------
    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = ledger.main(list(argv))
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
        # 成功时只认 stdout（stderr 可能有 ResourceWarning 噪声），失败时把 stderr 一起带出来
        return code, out.getvalue() if not code else out.getvalue() + err.getvalue()

    def add(self, pane='w3J:p1'):
        code, out = self.cli('add', '--title', '货代规则修复', '--space', 'w3J', '--pane', pane,
                             '--hub', 'work', '--cat', 'fix', '--company', '乙方')
        self.assertEqual(code, 0, out)
        return json.loads(out)['id']

    def data(self):
        return json.loads(self.tasks_file.read_text(encoding='utf-8'))

    def doc(self):
        return ps.record_dir(PARK_ID) / 'handover.md'

    def sha(self):
        return hashlib.sha256(self.doc().read_bytes()).hexdigest()

    def record(self, task_id):
        return {'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00', 'stage': 'check',
                'generation': GEN,
                'task': {'id': task_id, 'hub': 'work', 'space': 'w3J', 'title': '货代规则修复',
                         'company': '乙方', 'cat': 'fix'},
                'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude',
                           'model': 'opus', 'effort': 'medium', 'role': '未配置', 'cwd': '/repo/wt',
                           'branch': 'fix-x', 'worktree': '/repo/wt', 'terminal_id': 't1',
                           'workspace_id': 'w3J', 'tab_id': 'tab1', 'parent_pane': 'w3J:p0',
                           'parent_session': 'sess-0', 'transcript': '/tmp/rec.jsonl'},
                'evidence': {'captured_at': '2026-11-13T09:59:00'}}

    def steps(self):
        """六个动作真接台账/herdr（关窗用假 herdr），只有 doc 换成「上级已定稿」。"""
        def check(pid):
            return {'ok': True}

        def doc(pid):
            # 真实上级亲自定稿：改写正文（元信息块原样保留），再登记「等上级回执」
            meta, _body, _path = ps.load(pid)
            ps.write(meta, '## 目标\n读文档（上级定稿版）\n')
            park_service.mark(pid, status='awaiting_manager', waiting_for='manager',
                              reason='等真实上级定稿')
            self.msg.append({'to': 'sess-0', 'park_id': pid})
            return {'ok': True}

        def verify(pid):
            meta = ps.load(pid)[0]
            from tests.park_self_fixture import submitted
            submitted(pid)
            with patch('tower_plugins.parking.park_auth.current', return_value={'pane': 'w3J:p0', 'session': 'sess-0'}):
                got = park_receipt.ready(pid, GEN, 'doc', self.sha(), session='sess-0')
            if got.get('verdict') != 'ok':
                raise park_service.StepFailed(got.get('reason', '回执不符'))
            return got

        def prepare(pid):
            tid = ps.load(pid)[0]['task']['id']
            code, out = self.cli('park-prepare', str(tid), '--park-id', pid, '--generation', GEN,
                                 '--expect-pane', 'w3J:p1', '--expect-session', 'sess-1')
            if code:
                raise park_service.StepFailed(out)
            park_service.mark(pid, prepared=True)  # 与真实 prepare_step 一致
            return {'ok': True}

        def close(pid):
            live = next(t for t in self.data()['tasks'] if t.get('parked'))
            anchor = (live['parked'].get('anchor') or {})  # prepare 把 pane 挪进 anchor，关的是那个窗口
            with patch.object(close_line_steps, 'command', self.herdr):
                close_line_steps.close_pane({'pane': anchor.get('pane')})
            if 'w3J:p1' in self.herdr.panes:
                raise park_service.StepFailed('窗口没确认关闭')
            return {'ok': True}

        def release(pid):
            tid = ps.load(pid)[0]['task']['id']
            code, out = self.cli('park-release', str(tid), '--park-id', pid, '--generation', GEN,
                                 '--handover', str(self.doc()))
            if code:
                raise park_service.StepFailed(out)
            return {'ok': True}

        return {'check': check, 'doc': doc, 'verify': verify, 'prepare': prepare,
                'close': close, 'release': release}

    # ---------- 正向整链 ----------
    def test_chain_parks_then_restores(self):
        tid = self.add()
        park_service.create(self.record(tid), '## 目标\n读文档\n')
        got = park_service.run(PARK_ID, self.steps())
        self.assertEqual(got['status'], 'parked', got)
        self.assertEqual(self.herdr.closed, ['w3J:p1'])
        self.assertEqual(self.data()['tasks'], [])  # 释放：活动台账里没有了
        rel = self.data()['released'][0]
        self.assertEqual((rel['park_id'], rel['task_id']), (PARK_ID, tid))
        self.assertTrue(self.doc().exists())  # 文档长期保留
        self.assertEqual(self.msg[0]['to'], 'sess-0')

        # 恢复：先绑代次，再起新 pane/新号，最后 accept 收尾
        code, out = self.cli('park-resume-claim', '--park-id', PARK_ID, '--generation', GEN,
                             '--resume-generation', RGEN)
        self.assertEqual(code, 0, out)
        new_id = self.add(pane='w3J:p9')
        self.assertEqual(new_id, tid)  # free_id 分回刚空出的号，正向情况
        self.herdr.panes.add('w3J:p9')
        # 权威绑定在台账：accept 按台账里的 resume.generation 核（CLI 里由 _ledger_resume 读同一份）
        ledger_resume = self.data()['released'][0]['resume']['generation']
        got = park_receipt.accept(PARK_ID, GEN, RGEN, 'w3J:p9', 'sess-new', new_id,
                                  str(self.doc()), self.sha(),
                                  pane_exists=lambda p: p in self.herdr.panes,
                                  pane_session=lambda p: 'sess-new',
                                  task_of=lambda n: next(t for t in self.data()['tasks']
                                                         if t['id'] == n),
                                  ledger_resume=ledger_resume)
        self.assertEqual(got['verdict'], 'ok', got)
        code, out = self.cli('park-resolved', '--park-id', PARK_ID, '--resume-generation', RGEN,
                             '--new-pane', 'w3J:p9', '--new-session', 'sess-new', '--task', str(new_id))
        self.assertEqual(code, 0, out)
        rel = self.data()['released'][0]
        self.assertEqual(rel['restored']['task_id'], new_id)
        self.assertEqual(rel['restored']['resume_generation'], RGEN)
        self.assertEqual(len(self.data()['tasks']), 1)  # 恢复的线是活动线

    # ---------- 失败分支：任何一步失败都不许越过 ----------
    def test_close_not_verified_keeps_number_and_doc(self):
        tid = self.add()
        park_service.create(self.record(tid), '## 目标\nx\n')
        steps = self.steps()
        steps['close'] = lambda pid: (_ for _ in ()).throw(park_service.StepFailed('窗口没确认关闭'))
        got = park_service.run(PARK_ID, steps)
        self.assertEqual(got['status'], 'awaiting_close')
        live = [t for t in self.data()['tasks'] if t['id'] == tid]
        self.assertEqual(len(live), 1)
        self.assertEqual(live[0]['state'], 'parked')  # 号还占着
        self.assertTrue(self.doc().exists())
        self.assertEqual(self.data().get('released', []), [])

    def test_verify_refuses_when_manager_not_the_real_parent(self):
        tid = self.add()
        park_service.create(self.record(tid), '## 目标\nx\n')
        steps = self.steps()
        steps['verify'] = lambda pid: (_ for _ in ()).throw(
            park_service.StepFailed('文档定稿回执不是真实上级'))
        got = park_service.run(PARK_ID, steps)
        self.assertEqual(got['status'], 'failed')
        self.assertEqual(self.data()['tasks'][0]['state'], 'running')  # prepare 都没跑过
        self.assertEqual(self.herdr.closed, [])

    def test_restart_does_not_rerun_half_done_chain(self):
        tid = self.add()
        park_service.create(self.record(tid), '## 目标\nx\n')
        steps = self.steps()
        steps['close'] = lambda pid: (_ for _ in ()).throw(park_service.StepFailed('窗口没确认关闭'))
        park_service.run(PARK_ID, steps)
        # 模拟进程正在跑 close 时被杀：此刻作业还在 running（awaiting_close 是等待态，见下一条用例）
        park_service.mark(PARK_ID, status='running', stage='close_verified')
        self.assertEqual(park_service.recover(), 1)  # 重启：跑到一半的要收口
        self.herdr.closed.clear()
        again = park_service.run(PARK_ID, self.steps())
        # 窗口没关的作业重启后落到 failed（可删除、可重新停放），不再是没人能动它的 interrupted
        self.assertEqual(again['status'], 'failed')
        self.assertEqual(self.herdr.closed, [])  # 不重跑、不重复关窗
        # 出口 1：保号已撤销（台账能把 pane 还回去），所以页面能删
        job = ps.read_job(PARK_ID)
        self.assertEqual(job.get('status'), 'failed')
        self.assertFalse(job.get('prepared'))
        self.assertIn('保号已撤销', job['reason'])
        import tower_plugins.parking.park_delete as park_delete
        self.assertIsNone(park_delete.deletable(job))
        held = [t for t in self.data()['tasks'] if t['id'] == tid][0]
        self.assertEqual(held['state'], 'running')  # park-unprepare 真的撤了：不再停在 parked
        self.assertNotIn('parked', held)
        self.assertEqual(held['pane'], 'w3J:p1')  # 窗口也还回去了
        # 出口 2：同号可以重新登记停放（tasks_release 不再以「已在停放」拒）
        code, out = self.cli('park-prepare', str(tid), '--park-id', GEN, '--generation', GEN, '--expect-pane', 'w3J:p1')
        self.assertEqual(code, 0, out)
        self.assertEqual([t for t in self.data()['tasks'] if t['id'] == tid][0]['state'], 'parked')

    def test_restart_leaves_awaiting_close_alone(self):
        """awaiting_close 是等上级/用户点「重新确认关闭」的持久等待态，不靠后台线程：
        重启后必须原样留着（保号也在），撤保号标 failed 会把已经走到 close 的进度丢掉。"""
        tid = self.add()
        park_service.create(self.record(tid), '## 目标\nx\n')
        steps = self.steps()
        steps['close'] = lambda pid: (_ for _ in ()).throw(park_service.StepFailed('窗口没确认关闭'))
        self.assertEqual(park_service.run(PARK_ID, steps)['status'], 'awaiting_close')
        before = ps.read_job(PARK_ID)
        self.assertEqual(park_service.recover(), 0)
        after = ps.read_job(PARK_ID)
        self.assertEqual(after, before)  # 一个字节都不动
        self.assertEqual(after['status'], 'awaiting_close')
        self.assertTrue(after['prepared'])
        self.assertEqual([t for t in self.data()['tasks'] if t['id'] == tid][0]['state'], 'parked')


if __name__ == '__main__':
    unittest.main()
