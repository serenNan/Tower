"""停放作业：阶段机 + 并发锁 + 重启标 interrupted；每一步只做一件事，失败保号保文档可重试。"""
import json
import os
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tower_plugins.parking.park_service as svc
import tower_plugins.parking.park_store as ps
from tower_plugins.sleep import sleep_guard

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'
NOW = '2026-11-13T10:00:00'


def meta(stage='check'):
    return {
        'schema': 1, 'id': PARK_ID, 'created': NOW, 'stage': stage, 'generation': GEN,
        'task': {'id': 7, 'hub': 'work', 'space': 'w3J', 'company': '乙方', 'cat': 'fix',
                 'title': '货代规则修复', 'quadrant': 'q2'},
        'origin': {'pane': 'w3J:p1', 'terminal_id': 't1', 'workspace_id': 'w3J', 'session': 'sess-1',
                   'runtime': 'claude', 'model': 'opus', 'effort': 'medium', 'role': '未配置',
                   'cwd': '/repo/wt', 'branch': 'fix-x', 'worktree': '/repo/wt',
                   'parent_pane': 'w3J:p0', 'parent_session': 'sess-0',
                   'transcript': '/tmp/rec.jsonl'},
        'evidence': {'head': 'beef', 'dirty': False, 'unmerged': 0, 'captured_at': NOW},
    }


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / 'parking'
        self.jobs = Path(self._tmp.name) / 'jobs'
        self._old = {k: os.environ.get(k) for k in ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS')}
        os.environ['TOWER_PARKING_ROOT'] = str(self.root)
        os.environ['TOWER_PARKING_JOBS'] = str(self.jobs)
        ps.write(meta(), '## 目标\n读文档\n')
        self.calls = []

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def fake(self, **over):
        """一个全绿的执行器：每一步都成功，除非被覆盖。"""
        def step(name, ok=True, err=''):
            def fn(*a, **k):
                self.calls.append(name)
                if not ok:
                    raise svc.StepFailed(err)
                return {'ok': True}
            return fn
        impl = {k: step(k) for k in ('check', 'doc', 'verify', 'prepare', 'close', 'release')}
        for k, v in over.items():
            impl[k] = v if callable(v) else step(k, ok=False, err=str(v))
        return impl

    # ---------- 阶段顺序 ----------
    def test_full_run_walks_stages_in_order(self):
        got = svc.run(PARK_ID, self.fake(), now=lambda: NOW)
        self.assertEqual(got['status'], 'parked')
        self.assertEqual(self.calls, ['check', 'doc', 'verify', 'prepare', 'close', 'release'])
        self.assertEqual(ps.load(PARK_ID)[0]['stage'], 'parked')

    def test_release_never_runs_when_close_failed(self):
        got = svc.run(PARK_ID, self.fake(close='窗口没确认关闭'), now=lambda: NOW)
        self.assertEqual((got['status'], got['failed_at']), ('awaiting_close', 'close'))
        self.assertNotIn('release', self.calls)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['stage'], 'close_verified')
        self.assertEqual(job['status'], 'awaiting_close')
        self.assertIn('窗口', job['reason'])

    def test_number_and_doc_kept_when_release_fails(self):
        got = svc.run(PARK_ID, self.fake(release='台账写失败'), now=lambda: NOW)
        self.assertEqual((got['status'], got['failed_at']), ('closing', 'release'))
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['stage'], 'release')  # stage 是尝试到的阶段，failed_at 才是重试点
        self.assertEqual(job['failed_at'], 'release')
        self.assertIn('retry', job)
        self.assertEqual(job['retry']['from'], 'release')
        self.assertEqual(job['status'], 'closing')
        self.assertTrue((ps.record_dir(PARK_ID) / 'handover.md').exists())
        self.assertEqual(ps.load(PARK_ID)[0]['stage'], 'release')  # 文档里的阶段同步，不只是作业文件

    def test_retry_after_failure_continues_from_failed_step(self):
        svc.run(PARK_ID, self.fake(close='窗口没确认关闭'), now=lambda: NOW)
        self.calls.clear()
        got = svc.run(PARK_ID, self.fake(), now=lambda: NOW)
        self.assertEqual(got['status'], 'parked')
        self.assertEqual(self.calls, ['close', 'release'])  # 不重头再跑

    def test_completed_job_is_not_rerun(self):
        svc.run(PARK_ID, self.fake(), now=lambda: NOW)
        self.calls.clear()
        got = svc.run(PARK_ID, self.fake(), now=lambda: NOW)
        self.assertEqual(got['status'], 'parked')
        self.assertEqual(self.calls, [])

    def test_resume_after_manager_finalized_starts_from_verify(self):
        ps.write_job(PARK_ID, {'stage': 'doc', 'status': 'awaiting_manager', 'at': NOW,
                               'doc': {'sha256': 'a' * 64, 'by': 'sess-0'}})
        got = svc.run(PARK_ID, self.fake(), now=lambda: NOW)
        self.assertEqual(got['status'], 'parked')
        self.assertEqual(self.calls, ['verify', 'prepare', 'close', 'release'])  # doc 不再重跑

    # ---------- 并发 ----------
    def test_concurrent_same_park_id_is_refused_not_queued(self):
        holder = svc.acquire(PARK_ID)
        try:
            got = svc.run(PARK_ID, self.fake(), now=lambda: NOW)
            self.assertEqual(got['status'], 'busy')
            self.assertEqual(self.calls, [])
        finally:
            svc.release_lock(holder)

    def test_lock_is_per_park_id(self):
        holder = svc.acquire(PARK_ID)
        other = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        try:
            second = svc.acquire(other)
            svc.release_lock(second)
        finally:
            svc.release_lock(holder)

    def test_lock_path_not_the_ledger(self):
        self.assertFalse(str(svc.lock_path(PARK_ID)).endswith('tasks.json'))
        self.assertTrue(str(svc.lock_path(PARK_ID)).endswith(PARK_ID + '.lock'))

    # ---------- 重启 ----------
    def test_restart_abandons_half_done_job_and_never_reruns(self):
        ps.write_job(PARK_ID, {'stage': 'prepare', 'status': 'running', 'at': NOW})
        got = svc.recover(stage='prepare')
        self.assertEqual(got, 1)
        job = ps.read_job(PARK_ID)
        # 窗口没关的在途作业必须落到有出口的终态：页面能删、能重新停放；只标 interrupted 会永久卡死
        self.assertEqual(job['status'], 'failed')
        self.assertTrue(job['abandoned'])
        self.assertIn('进程重启', job['reason'])
        self.calls.clear()
        after = svc.run(PARK_ID, self.fake(), now=lambda: NOW)
        self.assertEqual(after['status'], 'failed')
        self.assertEqual(self.calls, [])

    def test_restart_keeps_finished_and_idle_jobs_alone(self):
        ps.write_job(PARK_ID, {'stage': 'parked', 'status': 'parked', 'at': NOW})
        self.assertEqual(svc.recover(stage='prepare'), 0)
        self.assertEqual(ps.read_job(PARK_ID)['status'], 'parked')

    # ---------- 状态给页面 ----------
    def test_list_status_never_leaks_nonce_or_hash(self):
        ps.write_job(PARK_ID, {'stage': 'doc', 'status': 'awaiting_manager', 'at': NOW,
                               'nonce': 'secret-nonce', 'doc': {'sha256': 'f' * 64}})
        rows = svc.list_status()
        self.assertEqual(len(rows), 1)
        blob = json.dumps(rows, ensure_ascii=False)
        self.assertNotIn('secret-nonce', blob)
        self.assertNotIn('f' * 64, blob)
        self.assertEqual(rows[0]['status'], 'awaiting_manager')
        self.assertEqual(rows[0]['park_id'], PARK_ID)

    def test_list_status_keeps_broken_record_as_one_row(self):
        broken = self.root / 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        broken.mkdir()
        (broken / 'handover.md').write_text('没有元信息\n', encoding='utf-8')
        rows = svc.list_status()
        bad = [r for r in rows if r.get('status') == 'broken']
        self.assertEqual(len(bad), 1)
        self.assertTrue(bad[0]['reason'])
        self.assertEqual(len([r for r in rows if r.get('park_id') == PARK_ID]), 1)

    def add_record(self, n, pane):
        m = meta()
        m['id'] = f'{n:08x}-2222-3333-4444-555555555555'
        m['origin'] = dict(m['origin'], pane=pane)
        ps.write(m, '正文')
        return m['id']

    def test_list_status_for_one_pane_leaves_other_records_alone(self):
        """每开一个会话都会问一次「它在停放吗」，不能把全部存档重新锁一遍、读一遍。"""
        for n in range(5):
            self.add_record(n, f'w3J:p9{n}')
        svc.list_status('w3J:p1')
        with patch.object(svc, 'acquire', wraps=svc.acquire) as locked, \
                patch.object(ps, 'load', wraps=ps.load) as loaded:
            rows = svc.list_status('w3J:p1')
        self.assertEqual([r['park_id'] for r in rows], [PARK_ID])
        self.assertEqual({c.args[0] for c in locked.call_args_list}, {PARK_ID})
        self.assertEqual({c.args[0] for c in loaded.call_args_list}, {PARK_ID})

    def test_list_status_for_one_pane_sees_new_changed_and_removed_records(self):
        self.assertEqual(svc.list_status('w3J:p5'), [])
        added = self.add_record(1, 'w3J:p5')
        self.assertEqual([r['park_id'] for r in svc.list_status('w3J:p5')], [added])
        self.add_record(1, 'w3J:p66')
        self.assertEqual(svc.list_status('w3J:p5'), [])
        self.assertEqual(len(svc.list_status('w3J:p66')), 1)
        (self.root / added / 'handover.md').unlink()
        self.assertEqual(svc.list_status('w3J:p66'), [])

    def test_list_status_for_one_pane_skips_broken_records(self):
        broken = self.root / 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        broken.mkdir()
        (broken / 'handover.md').write_text('没有元信息\n', encoding='utf-8')
        self.assertEqual([r['park_id'] for r in svc.list_status('w3J:p1')], [PARK_ID])

    def test_record_being_rewritten_is_not_missed(self):
        """正在写入时目录里会多一个临时文件，这一瞬间也得认出它属于哪个会话。"""
        (self.root / PARK_ID / 'handover.md.tmp').write_text('半截', encoding='utf-8')
        self.assertEqual([r['park_id'] for r in svc.list_status('w3J:p1')], [PARK_ID])

    def test_sleep_guard_blocks_real_parking_records(self):
        """不用假数据：真存档、锁被别的线程占着或正在写入，休眠守卫都要拦；别的会话不受影响。"""
        ps.write_job(PARK_ID, {'stage': 'doc', 'status': 'running', 'at': NOW})
        self.assertTrue(sleep_guard._is_parking({'id': 'w3J:p1'}))
        self.assertFalse(sleep_guard._is_parking({'id': 'w3J:p2'}))
        (self.root / PARK_ID / 'handover.md.tmp').write_text('半截', encoding='utf-8')
        with ThreadPoolExecutor(1) as other:
            token = other.submit(svc.acquire, PARK_ID).result()
            try:
                self.assertTrue(sleep_guard._is_parking({'id': 'w3J:p1'}))
            finally:
                other.submit(svc.release_lock, token).result()
        self.assertTrue(sleep_guard._is_parking({'id': 'w3J:p1'}))

    def test_busy_row_still_names_its_pane(self):
        """停放正在进行时锁被占着：这一行认不出是哪个会话，休眠守卫就会误放行。"""
        with ThreadPoolExecutor(1) as other:
            token = other.submit(svc.acquire, PARK_ID).result()
            try:
                rows = svc.list_status('w3J:p1')
            finally:
                other.submit(svc.release_lock, token).result()
        self.assertEqual([(r['status'], r['origin_pane']) for r in rows], [('busy', 'w3J:p1')])

    def test_eligible_refuses_with_reason_not_hidden(self):
        got = svc.eligible({'pane': 'w3J:p1', 'runtime': 'opencode', 'transcript': '/nope.jsonl'})
        self.assertFalse(got['eligible'])
        self.assertTrue(got['reason'])
        self.assertEqual(got['status'], 'unsupported')

    def test_corrupt_job_file_is_failed_not_rerun(self):
        ps.job_path(PARK_ID).parent.mkdir(parents=True, exist_ok=True)
        ps.job_path(PARK_ID).write_text('', encoding='utf-8')
        got = svc.run(PARK_ID, self.fake(), now=lambda: NOW)
        # 坏档读不出 prepared/closed：不能当没跑过重来，也不能只标 interrupted（删不掉没人推进）
        self.assertEqual(got['status'], 'failed')
        self.assertIn('损坏', got['reason'])
        self.assertEqual(self.calls, [])
        self.assertEqual(ps.read_job(PARK_ID)['status'], 'failed')
        self.assertEqual(svc.run(PARK_ID, self.fake(), now=lambda: NOW)['status'], 'failed')
        self.assertEqual(self.calls, [])

    def test_recover_abandons_corrupt_job_instead_of_leaving_it_stuck(self):
        ps.job_path(PARK_ID).parent.mkdir(parents=True, exist_ok=True)
        ps.job_path(PARK_ID).write_text('{', encoding='utf-8')
        self.assertEqual(svc.recover(), 1)
        self.assertEqual(ps.read_job(PARK_ID)['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
