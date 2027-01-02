"""停放回执：ready（上级定稿交接文档）与 accept（恢复收尾）都必须绑真实身份/代次/文档哈希。"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tower_plugins.parking.park_receipt as rc
import tower_plugins.parking.park_store as ps

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'


def meta():
    return {
        'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00', 'stage': 'check',
        'generation': GEN,
        'task': {'id': 7, 'hub': 'work', 'space': 'w3J', 'company': '乙方', 'cat': 'fix',
                 'title': '货代规则修复', 'quadrant': 'q2'},
        'origin': {'pane': 'w3J:p1', 'terminal_id': 't1', 'workspace_id': 'w3J',
                   'session': 'sess-1', 'runtime': 'claude', 'model': 'opus', 'effort': 'medium',
                   'role': '未配置', 'cwd': '/repo/wt', 'branch': 'fix-x', 'worktree': '/repo/wt',
                   'parent_pane': 'w3J:p0', 'parent_session': 'sess-0',
                   'transcript': '/tmp/rec.jsonl'},
        'evidence': {'head': 'deadbeef', 'dirty': True, 'unmerged': 2,
                     'captured_at': '2026-11-13T09:59:00'},
    }


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / 'parking'
        # 三条路径必须一起绑到同一个临时根：只绑 ROOT 会让 ps.write_job 落到真仓库
        # .local/parking-jobs（写测试污染真实目录的真事故）。tasks 也一起绑，子进程继承得到。
        self._old = {k: os.environ.get(k) for k in
                     ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'TOWER_TASKS_FILE',
                      'TOWER_PIN_CMD')}
        os.environ['TOWER_PARKING_ROOT'] = str(self.root)
        os.environ['TOWER_PARKING_JOBS'] = str(Path(self._tmp.name) / 'jobs')
        os.environ['TOWER_TASKS_FILE'] = str(Path(self._tmp.name) / 'tasks.json')
        os.environ['TOWER_PIN_CMD'] = ''  # 子进程也得关掉后台置顶刷新（它会跑真 sync）
        ps.write(meta(), '## 目标\n草稿\n')
        self.doc = ps.record_dir(PARK_ID) / 'handover.md'
        from tests.park_self_fixture import submitted
        from unittest.mock import patch
        submitted(PARK_ID)
        caller = patch('tower_plugins.parking.park_auth.manager', side_effect=lambda meta, claimed='': 'sess-0' if claimed in ('', 'sess-0') else (_ for _ in ()).throw(ValueError('不是上级')))
        caller.start()
        self.addCleanup(caller.stop)

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    # ---------- ready ----------
    def test_ready_requires_real_parent_session(self):
        got = rc.ready(PARK_ID, GEN, 'doc', sha(self.doc), session='sess-else')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('上级', got['reason'])

    def test_ready_accepts_actual_parent_and_moves_stage(self):
        got = rc.ready(PARK_ID, GEN, 'doc', sha(self.doc), session='sess-0')
        self.assertEqual(got['verdict'], 'ok', got)
        m, _, _ = ps.load(PARK_ID)
        self.assertEqual(m['stage'], 'check')
        self.assertNotIn('doc', m)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['doc']['sha256'], sha(self.doc))  # 哈希记在作业文件，避免自指
        self.assertEqual(job['doc']['by'], 'sess-1')
        self.assertEqual(job['confirmation']['by'], 'sess-0')

    def test_ready_accepted_while_stage_is_verify(self):
        """编排层进 verify 之前就把阶段写成 verify：真实上级在此刻定稿也要能收。"""
        ps.set_stage(PARK_ID, 'verify')
        got = rc.ready(PARK_ID, GEN, 'doc', sha(self.doc), session='sess-0')
        self.assertEqual(got['verdict'], 'ok', got)

    def test_ready_refuses_after_verification_passed(self):
        ps.set_stage(PARK_ID, 'prepare')
        got = rc.ready(PARK_ID, GEN, 'doc', sha(self.doc), session='sess-0')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('阶段', got['reason'])

    def test_ready_rejects_stale_generation(self):
        got = rc.ready(PARK_ID, 'gen999999999', 'doc', sha(self.doc), session='sess-0')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('代次', got['reason'])

    def test_ready_rejects_hash_mismatch(self):
        got = rc.ready(PARK_ID, GEN, 'doc', 'f' * 64, session='sess-0')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('哈希', got['reason'])

    def test_ready_rejects_wrong_stage_order(self):
        got = rc.ready(PARK_ID, GEN, 'release', sha(self.doc), session='sess-0')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('阶段', got['reason'])

    def test_ready_is_idempotent_for_same_receipt(self):
        first = rc.ready(PARK_ID, GEN, 'doc', sha(self.doc), session='sess-0')
        before = self.doc.read_bytes()
        again = rc.ready(PARK_ID, GEN, 'doc', sha(self.doc), session='sess-0')
        self.assertEqual((first['verdict'], again['verdict']), ('ok', 'ok'))
        self.assertEqual(self.doc.read_bytes(), before)

    def test_ready_rejects_second_different_finalizer(self):
        rc.ready(PARK_ID, GEN, 'doc', sha(self.doc), session='sess-0')
        got = rc.ready(PARK_ID, GEN, 'doc', sha(self.doc), session='sess-1')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('上级', got['reason'])

    def test_ready_rejects_unknown_record(self):
        got = rc.ready('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee', GEN, 'doc', sha(self.doc),
                       session='sess-0')
        self.assertEqual(got['verdict'], 'refuse')

    # ---------- accept（恢复收尾） ----------
    def released(self):
        m = meta()
        m['stage'] = 'parked'
        m['doc'] = {'sha256': sha(self.doc), 'by': 'sess-0', 'at': '2026-11-13T11:00:00'}
        ps.write(m, '## 目标\n定稿\n')
        ps.write_job(PARK_ID, {'released': {'task_id': 7, 'generation': GEN},
                               'resume': {'generation': 'rgen-A'}, 'pane_exists': True})
        return ps.record_dir(PARK_ID) / 'handover.md'

    def test_accept_rejects_unbound_generation(self):
        doc = self.released()
        ps.write_job(PARK_ID, {'released': {'task_id': 7, 'generation': GEN}, 'pane_exists': True})
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-new', 9, str(doc), sha(doc))
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('代次', got['reason'])

    def test_accept_rejects_late_old_generation(self):
        doc = self.released()
        ps.write_job(PARK_ID, {'released': {'task_id': 7, 'generation': GEN},
                               'resume': {'generation': 'rgen-B',
                                          'superseded': ['rgen-A']}, 'pane_exists': True})
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-new', 9, str(doc), sha(doc))
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('代次', got['reason'])

    def test_accept_requires_live_new_pane(self):
        doc = self.released()
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-new', 9, str(doc), sha(doc),
                        pane_exists=lambda pane: False)
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('窗口', got['reason'])

    def test_accept_requires_pane_session_match(self):
        doc = self.released()
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-new', 9, str(doc), sha(doc),
                        pane_exists=lambda pane: True,
                        pane_session=lambda pane: 'sess-other')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('会话', got['reason'])

    def test_accept_rejects_doc_hash_mismatch(self):
        doc = self.released()
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-new', 9, str(doc), 'f' * 64,
                        pane_exists=lambda pane: True, pane_session=lambda pane: 'sess-new')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('哈希', got['reason'])

    def test_accept_rejects_old_pane_being_reused(self):
        """新窗口就是停放前的老窗口：那是没关窗 / 号被复用，不能算恢复成功。"""
        doc = self.released()
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p1', 'sess-new', 9, str(doc), sha(doc),
                        pane_exists=lambda pane: True, pane_session=lambda pane: 'sess-new')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('原窗口', got['reason'])

    def test_accept_passes_with_all_identities_bound(self):
        doc = self.released()
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-new', 9, str(doc), sha(doc),
                        pane_exists=lambda pane: True, pane_session=lambda pane: 'sess-new',
                        task_of=lambda tid: {'id': tid, 'pane': 'w3J:p9', 'state': 'running',
                                             'session': 'sess-new'})
        self.assertEqual(got['verdict'], 'ok', got)
        # 回执只回报核对通过，不写作业文件：台账 CAS 成功之前写这里就是假成功
        self.assertEqual(got['restored']['task_id'], 9)
        self.assertFalse(ps.read_job(PARK_ID).get('restored'))

    def test_accept_rejects_target_task_from_other_pane(self):
        doc = self.released()
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-new', 9, str(doc), sha(doc),
                        pane_exists=lambda pane: True, pane_session=lambda pane: 'sess-new',
                        task_of=lambda tid: {'id': tid, 'pane': 'w3J:p8', 'state': 'running',
                                             'session': 'sess-new'})
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('窗口', got['reason'])

    def test_accept_is_idempotent_and_never_touches_the_doc(self):
        doc = self.released()
        kw = dict(pane_exists=lambda pane: True, pane_session=lambda pane: 'sess-new',
                  task_of=lambda tid: {'id': tid, 'pane': 'w3J:p9', 'state': 'running',
                                       'session': 'sess-new'})
        self.assertEqual(rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-new', 9, str(doc),
                                   sha(doc), **kw)['verdict'], 'ok')
        before = doc.read_bytes()
        again = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p9', 'sess-new', 9, str(doc), sha(doc), **kw)
        self.assertEqual(again['verdict'], 'ok')
        self.assertEqual(doc.read_bytes(), before)
        self.assertFalse(ps.read_job(PARK_ID).get('restored'))

    def test_accept_refuses_binding_that_disagrees_with_ledger_after_success(self):
        """台账已收尾后换一套回执再来：作业文件里的首次绑定说了算，必须拒。"""
        doc = self.released()
        ps.write_job(PARK_ID, dict(ps.read_job(PARK_ID),
                                   restored={'task_id': 9, 'pane': 'w3J:p9',
                                             'session': 'sess-new',
                                             'resume_generation': 'rgen-A'}))
        got = rc.accept(PARK_ID, GEN, 'rgen-A', 'w3J:p7', 'sess-new', 9, str(doc), sha(doc),
                        pane_exists=lambda pane: True, pane_session=lambda pane: 'sess-new')
        self.assertEqual(got['verdict'], 'refuse')


if __name__ == '__main__':
    unittest.main()
