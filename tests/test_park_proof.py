"""正常关窗停放的取证（proof）：停放当刻落台账，关窗后只比证据，缺一项一律 A。"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tower_plugins.parking.park_handover as ph
import tower_plugins.parking.park_proof as pp
import tower_plugins.parking.park_record as rec
from park_proof_fixture import AWAITING, SNAP, Base, asst, done, launch
from park_handover_fixture import RECORD, task, turn
from tower_app import tasks
from tower_plugins.hub.ledger import tasks_park

class CollectTest(Base):
    """第 1/3 条反例：采集必须核对 live 身份并记下漏项，不能把时间差当成子任务已结束。"""


    def test_proof_carries_identity_anchor_and_stream_fingerprint(self):
        proof = self.collect()
        self.assertEqual(proof['collected'], '')
        self.assertEqual(proof['anchor'], {'pane': 'w1:p1', 'cwd': '/repo/wt', 'runtime': 'claude',
                                           'session': 'sess-0001-abcd', 'terminal': 'term_abc'})
        self.assertEqual(proof['transcript']['path'], str(self.log))
        self.assertEqual(proof['transcript']['session'], 'sess-0001-abcd')
        self.assertEqual(proof['transcript']['size'], self.log.stat().st_size)
        self.assertRegex(proof['transcript']['sha256'], r'^[0-9a-f]{64}$')
        self.assertEqual(proof['git'], SNAP)
        self.assertEqual(proof['missing'], [])

    def test_unreadable_transcript_leaves_no_proof(self):
        self.log.unlink()
        proof = self.collect()
        self.assertNotEqual(proof['collected'], '')
        self.assertIn('transcript', proof['missing'])
        self.assertIsNone(proof['transcript'])

    def test_oversized_transcript_is_no_evidence_not_zero(self):
        self.write_log(asst())
        with self.log.open('a', encoding='utf-8') as f:
            f.write('x' * (pp.SCAN_LIMIT + 1))
        proof = self.collect()
        self.assertIn('async', proof['missing'])
        self.assertIsNone(proof['async'])

    def test_transcript_changing_during_scan_voids_the_proof(self):
        self.write_log(asst(), launch())
        real = pp.fingerprint(self.log)
        with mock.patch.object(pp.rec, 'final_turn', return_value=('x', 1.0, '')):
            pass
        # 扫描途中文件被追加：指纹前后不一致就不能当证据
        orig = pp.lifecycle

        def racy(path, limit=pp.SCAN_LIMIT):
            got = orig(path, limit=limit)
            with open(path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(asst('又动了')) + '\n')
            return got
        with mock.patch.object(pp, 'lifecycle', side_effect=racy):
            proof = self.collect()
        self.assertIn('transcript', proof['missing'])
        self.assertNotEqual(real, pp.fingerprint(self.log))

    def test_lifecycle_scan_pairs_launch_with_notification(self):
        self.write_log(asst(), launch(), launch('tu2', 'Command running in background with ID: b3'))
        got = pp.lifecycle(self.log)
        self.assertEqual(got, ({'tu1', 'b3'}, set()))  # 正文写了后台 id 就用它，没写才用工具调用 id
        self.write_log(asst(), launch(), done())
        self.assertEqual(pp.lifecycle(self.log), ({'tu1'}, {'tu1'}))

    def test_lifecycle_pairs_background_id_with_task_id_notification(self):
        """真实形状：启动的是后台 id，通知同时带 <task-id> 和 <tool-use-id>，两者不同也要配上。"""
        self.write_log(asst(), launch('toolu_01', 'Command running in background with ID: b3vd4'), done('toolu_01', 'b3vd4'))
        self.assertEqual(pp.lifecycle(self.log), ({'b3vd4'}, {'b3vd4', 'toolu_01'}))
        self.assertFalse(pp.rec.async_running(self.record), '后台已结束就不能再判「还有在跑的后台任务」')

    def test_lifecycle_over_limit_is_none(self):
        self.write_log(asst())
        with mock.patch.object(pp, 'SCAN_LIMIT', 10):
            self.assertIsNone(pp.lifecycle(self.log))


class ClosedPaneVerdictTest(Base):
    """第 2 条反例：窗口已关时只认 proof；齐全且未变才 B，变化或缺失一律 A。"""


    def verdict(self, t, record=None, snap=SNAP):
        return ph.verdict(t, {}, record or self.record, snap)

    def test_pane_closed_with_intact_proof_gives_b(self):
        proof = self.collect()
        v = self.verdict(self.task(proof=proof, close='closed'))
        self.assertEqual((v['verdict'], '在等你拍' in v['reason']), ('B', True))

    def test_unresolvable_record_after_close_falls_back_to_proof_path(self):
        """关窗后 board-status 没了、记录地址反查不到：用 proof 记的路径，内容指纹已核过。"""
        proof = self.collect()
        v = ph.verdict(self.task(proof=proof, close='closed'), {}, {}, SNAP)
        self.assertEqual(v['verdict'], 'B')

    def test_legacy_parked_without_proof_stays_a(self):
        v = self.verdict(self.task())
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('没留证据', v['reason'])
        self.assertNotIn('idle', v['reason'])

    def test_transcript_grown_after_park_is_a(self):
        proof = self.collect()
        with self.log.open('a', encoding='utf-8') as f:
            f.write(json.dumps(asst('停放后又走过一轮')) + '\n')
        v = self.verdict(self.task(proof=proof, close='closed'))
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('变化', v['reason'])

    def test_swapped_transcript_path_is_a(self):
        proof = self.collect()
        other = turn(self.d / 'other.jsonl', AWAITING)
        v = self.verdict(self.task(proof=proof, close='closed'), {'session_id': 'sess-0001-abcd',
                                                                  'transcript': other})
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('记录', v['reason'])

    def test_session_must_match_proof(self):
        """传到判据里的记录必须属于 proof 记的那个会话；换了会话的记录一律 A。"""
        proof = self.collect()
        v = self.verdict(self.task(proof=proof, close='closed'),
                         {'session_id': 'sess-9999-zzzz', 'transcript': str(self.log)})
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('记录', v['reason'])

    def test_unconfirmed_or_failed_close_never_b(self):
        proof = self.collect()
        for park in ({'close': 'failed'}, {'close': ''}):
            with self.subTest(park=park):
                v = self.verdict(self.task(proof=proof, **park))
                self.assertEqual(v['verdict'], 'A')
                self.assertIn('关闭', v['reason'])

    def test_git_snapshot_mismatch_is_a(self):
        proof = self.collect()
        for snap in ({}, dict(SNAP, dirty=1), dict(SNAP, unmerged=2), dict(SNAP, head='deadbee')):
            with self.subTest(snap=snap):
                self.assertEqual(self.verdict(self.task(proof=proof, close='closed'), snap=snap)['verdict'], 'A')

    def test_running_background_task_in_proof_is_a(self):
        self.write_log(asst('起个后台'), launch(), asst())
        proof = self.collect()
        v = self.verdict(self.task(proof=proof, close='closed'))
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('后台', v['reason'])

    def test_proof_after_awaiting_with_new_request_is_a(self):
        self.write_log(asst())
        proof = self.collect()
        with self.log.open('a', encoding='utf-8') as f:
            f.write(json.dumps({'type': 'user', 'message': {'role': 'user', 'content': '继续'}}) + '\n')
        v = self.verdict(self.task(proof=proof, close='closed'))
        self.assertEqual(v['verdict'], 'A')

    def test_missing_async_evidence_in_proof_is_a(self):
        proof = dict(self.collect(), async_=None)
        proof.pop('async', None)
        v = self.verdict(self.task(proof=proof, close='closed'))
        self.assertEqual(v['verdict'], 'A')

    def test_live_pane_path_keeps_working_without_proof(self):
        """复用现有 live-B：窗口还在时仍走原来的 live 判据，不需要 proof。"""
        from park_handover_fixture import agent
        self.assertEqual(ph.verdict(task(), agent(), RECORD, SNAP)['verdict'], 'B')


class CollectLiveIdentityTest(Base):
    """主审反例：status 是入参、anchor 只是从 parked 复制 —— 都不能证明是那一个 live 会话。"""


    def test_anchor_comes_from_live_pane_and_carries_terminal(self):
        with self.live():
            proof = self.collect()
        self.assertEqual(proof['collected'], '')
        self.assertEqual(proof['anchor'], {'pane': 'w1:p1', 'cwd': '/repo/wt', 'runtime': 'claude',
                                           'session': 'sess-0001-abcd', 'terminal': 'term_abc'})
        self.assertEqual(proof['status'], 'idle')

    def test_live_session_or_cwd_mismatch_is_never_collected(self):
        """live 里的会话/cwd 与台账不是同一份 -> 缺锚点，之后一律 A。"""
        for over in ({'agent_session': {'value': 'sess-other'}}, {'cwd': '/repo/other'},
                     {'pane_id': 'w1:p9'}, {'agent': 'codex'}, {'terminal_id': ''}):
            with self.subTest(over=over):
                with self.live(**over):
                    proof = self.collect()
                self.assertNotEqual(proof['collected'], '')
                self.assertIn('anchor', proof['missing'])

    def test_status_must_come_from_live_not_the_caller(self):
        """入参说 idle、live 说 working：不能拿入参当证据。"""
        with self.live(agent_status='working'):
            proof = self.collect()
        self.assertEqual(proof['status'], 'working')
        self.assertIn('status', proof['missing'])

    def test_unavailable_herdr_is_no_evidence(self):
        with self.live(herdr=False):
            proof = self.collect()
        self.assertIn('anchor', proof['missing'])
        self.assertNotEqual(proof['collected'], '')


class ProofSchemaTest(Base):
    """主审反例：proof 字段缺失不是默认有效——gate 要完整 schema。"""


    def proof(self, **over):
        got = self.collect()
        got.update(over)
        return got

    def verdict(self, proof):
        return ph.verdict(self.task(proof=proof, close='closed'), {}, self.record, SNAP)

    def test_intact_proof_is_b(self):
        self.assertEqual(self.verdict(self.proof())['verdict'], 'B')

    def test_each_required_field_missing_or_blank_is_a(self):
        for over in ({'missing': None}, {'collected': None}, {'final_turn_sha': ''},
                     {'final_turn_sha': 'not-a-sha'}, {'anchor': {}}, {'anchor': {'pane': 'w1:p1'}},
                     {'transcript': None}, {'status': ''}, {'git': {}}, {'at': ''}):
            with self.subTest(over=over):
                v = self.verdict(self.proof(**over))
                self.assertEqual(v['verdict'], 'A', over)

    def test_proof_anchor_terminal_missing_is_a(self):
        proof = self.proof()
        proof['anchor'].pop('terminal')
        self.assertEqual(self.verdict(proof)['verdict'], 'A')

    def test_close_evidence_must_be_complete(self):
        """关窗回执要带 closed_at 与当时核到的工作区列表依据，否则证据不完整。"""
        proof = self.proof()
        t = self.task(proof=proof, close='closed')
        t['parked'].pop('closed_at', None)
        self.assertEqual(ph.verdict(t, {}, self.record, SNAP)['verdict'], 'A')


if __name__ == '__main__':
    unittest.main()
