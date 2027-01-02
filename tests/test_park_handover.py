"""短交接恢复（B）的资格判据、建议门槛、短交接内容与快照取证。"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tower_plugins.parking.park_handover as ph
from park_handover_fixture import NOW, RECORD, agent, task, turn


class VerdictTest(unittest.TestCase):
    def snap(self, **over):
        return dict({'head': 'abc1234', 'dirty': 0, 'unmerged': 0}, **over)

    def test_only_real_user_awaiting_makes_b(self):
        self.assertEqual(ph.verdict(task(), agent(), RECORD, self.snap())['verdict'], 'B')

    def test_auto_park_machine_mark_is_not_waiting(self):
        t = task(parked={'waiting_for': '3 天没动静，自动停放'})
        self.assertEqual(ph.verdict(t, agent(), RECORD, self.snap())['verdict'], 'A')

    def test_running_or_unknown_or_approval_popup_resumes_a(self):
        for status in ('working', 'unknown', 'blocked', 'idle-approved'):
            with self.subTest(status=status):
                self.assertEqual(ph.verdict(task(), {'status': status}, RECORD, self.snap())['verdict'], 'A')

    def test_subtasks_dirty_unmerged_or_missing_evidence_all_resume_a(self):
        cases = [(task(), agent(subtasks=1), RECORD, self.snap()),
                 (task(), agent(), RECORD, self.snap(dirty=2)),
                 (task(), agent(), RECORD, self.snap(unmerged=1)),
                 (task(), agent(), RECORD, {})]
        for t, ev, record, snap in cases:
            with self.subTest(ev=ev, snap=snap):
                self.assertEqual(ph.verdict(t, ev, record, snap)['verdict'], 'A')

    def test_no_awaiting_or_only_waiting_others_resumes_a(self):
        other = task(parked={'waiting_on': '其他', 'waiting_for': '客户回复'})
        self.assertEqual(ph.verdict(other, agent(), {'session_id': 'sess-0001-abcd'}, self.snap())['verdict'], 'A')
        rec = dict(RECORD, transcript=turn(Path(self.enterContext(tempfile.TemporaryDirectory())) / 't.jsonl',
                                          'AWAITING:\n1. 等 Codex 跑完测试'))
        self.assertEqual(ph.verdict(other, agent(), rec, self.snap())['verdict'], 'A')

    def test_manual_park_registered_waiting_is_b(self):
        """已批的人工等拍路径：没有 AWAITING，台账登记在等用户/客户也算。"""
        rec = dict(RECORD, transcript=turn(Path(self.enterContext(tempfile.TemporaryDirectory())) / 't.jsonl',
                                          '这轮我先停在这，等你确认下一步'))
        self.assertEqual(ph.verdict(task(), agent(), rec, self.snap())['verdict'], 'B')

    def test_manual_park_with_a_newer_user_request_is_a(self):
        """停放后原会话又被叫起来做过事：靠结构判定（AWAITING 之后有新请求），不靠时间差。"""
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        p = d / 't.jsonl'
        p.write_text(json.dumps({'type': 'assistant', 'message': {'role': 'assistant',
                                                                'content': [{'type': 'text', 'text': '等你确认下一步'}]}}) + '\n'
                     + json.dumps({'type': 'user', 'message': {'role': 'user', 'content': '继续'}}) + '\n',
                     encoding='utf-8')
        v = ph.verdict(task(), agent(), {'session_id': 'sess-0001-abcd', 'transcript': str(p)}, self.snap())
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('新请求', v['reason'])

    def test_reason_is_a_sentence_with_evidence(self):
        v = ph.verdict(task(), agent('working'), RECORD, self.snap())
        self.assertIn('working', v['reason'])


class HintTest(unittest.TestCase):
    def test_short_park_and_small_request_only_hint(self):
        h = ph.hints(task(parked={'at': '2026-11-12T11:50'}), 12_000, NOW)
        self.assertEqual(len(h), 2)
        self.assertTrue(all('只提示' in x for x in h))

    def test_long_park_and_big_request_hint_nothing(self):
        self.assertEqual(ph.hints(task(parked={'at': '2026-11-11T12:00'}), 400_000, NOW), [])

    def test_hints_never_change_verdict_or_default(self):
        self.assertEqual(ph.verdict(task(parked={'at': '2026-11-12T11:50'}), agent(), RECORD,
                                     {'head': 'abc1234', 'dirty': 0, 'unmerged': 0})['verdict'], 'B')


class BuildTest(unittest.TestCase):
    def test_every_line_has_a_source_and_missing_facts_say_untraced(self):
        text = ph.build(task(), RECORD, {'head': 'abc1234', 'dirty': 0, 'unmerged': 0}, '[会话记录] 上一轮结论', NOW)
        body = [x for x in text.splitlines() if x.startswith('- ')]
        self.assertTrue(body)
        for row in body:
            self.assertRegex(row, r'^- \[(台账|会话记录|会话记录:AWAITING|git|未取证|原会话|截断)\]')
        self.assertIn('未取证', text)
        self.assertIn('abc1234', text)

    def test_history_approval_is_not_an_authorization(self):
        rec = {'session_id': 'sess-0001-abcd',
               'transcript': turn(Path(self.enterContext(tempfile.TemporaryDirectory())) / 't.jsonl',
                                  'AWAITING:\n1. 你说部：已合 abc1234')}
        text = ph.build(task(), rec, {}, '', NOW)
        self.assertIn('不能当成本轮已批准的合/部授权', text)

    def test_handover_is_capped_at_eight_kb(self):
        rec = {'session_id': 'sess-0001-abcd',
               'transcript': turn(Path(self.enterContext(tempfile.TemporaryDirectory())) / 't.jsonl',
                                  'AWAITING:\n' + '\n'.join(f'{i}. 你拍：' + 'x' * 4000 for i in range(1, 8)))}
        text = ph.build(task(), rec, {}, 'y' * 4000, NOW)
        self.assertLessEqual(len(text.encode('utf-8')), 8192)
        self.assertIn('8KB', text)

    def test_writes_handover_file_under_local_handoff(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with mock.patch.dict(os.environ, {'TOWER_HANDOVER_DIR': str(d)}):
            path = ph.write(task(), '# 交接\n')
        self.assertEqual(path.read_text(encoding='utf-8'), '# 交接\n')
        self.assertEqual(path.name, 'park-A.md')


class SnapshotTest(unittest.TestCase):
    def run(self, *args, **kw):
        return super().run(*args, **kw)

    def test_snapshot_reads_head_dirty_and_unmerged(self):
        def fake(cmd, **kw):
            out = {'rev-parse': 'abc1234\n', 'status': ' M a.py\n?? b.py\n', 'log': 'deadbee x\n'}[cmd[3]]
            return subprocess.CompletedProcess(cmd, 0, out, '')
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertEqual(ph.git_snapshot(str(d), run=fake), {'head': 'abc1234', 'dirty': 2, 'unmerged': 1})

    def test_git_failure_or_missing_dir_gives_no_evidence(self):
        def boom(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 128, '', 'fatal')
        self.assertEqual(ph.git_snapshot('/tmp', run=boom), {})
        self.assertEqual(ph.git_snapshot('/no/such/dir', run=boom), {})

    def test_last_tokens_sums_cache_and_input(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        p = d / 't.jsonl'
        p.write_text(json.dumps({'message': {'usage': {'input_tokens': 10, 'cache_read_input_tokens': 90_000,
                                                      'cache_creation_input_tokens': 20_000}}}) + '\n')
        self.assertEqual(ph.last_tokens({'transcript': str(p)}), 110_010)
        self.assertIsNone(ph.last_tokens({'transcript': str(d / 'none.jsonl')}))

    def test_status_only_reads_the_parked_session(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (d / 'sess-0001-abcd.json').write_text(json.dumps({'awaiting_items': ['x']}))
        with mock.patch.object(ph.board_status, 'status_dir', return_value=d):
            self.assertEqual(ph.status({'session': 'sess-0001-abcd'}), {'awaiting_items': ['x']})
            self.assertEqual(ph.status({'session': '../../etc/passwd'}), {})


class EvidenceTest(unittest.TestCase):
    """反例：资格证据必须是同一套可信来源，旧/新会话记录不能混用，失败一律判 A。"""

    def test_git_failure_is_not_treated_as_clean_or_merged(self):
        for broken in ('status', 'log'):
            with self.subTest(broken=broken):
                def fake(cmd, **kw):
                    if cmd[3] == broken:
                        return subprocess.CompletedProcess(cmd, 128, '', 'fatal')
                    return subprocess.CompletedProcess(cmd, 0, 'abc1234\n', '')
                d = Path(self.enterContext(tempfile.TemporaryDirectory()))
                self.assertEqual(ph.git_snapshot(str(d), run=fake), {})

    def test_empty_head_is_no_evidence(self):
        def fake(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, '', '')
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertEqual(ph.git_snapshot(str(d), run=fake), {})

    def test_snapshot_change_in_either_direction_withdraws_b(self):
        state = {'rev-parse': 'abc1234\n', 'status': '', 'log': ''}

        def fake(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, state[cmd[3]], '')

        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        first = ph.git_snapshot(str(d), run=fake)
        for patch in ({'status': ' M a.py\n'}, {'log': 'deadbee x\n'}, {'rev-parse': 'abc9999\n'}, {'status': None}):
            with self.subTest(patch=patch):
                state.update(patch)
                second = ph.git_snapshot(str(d), run=lambda cmd, **kw: subprocess.CompletedProcess(
                    cmd, 0 if state[cmd[3]] is not None else 128, state[cmd[3]] or '', ''))
                self.assertNotEqual(second, first)

    def test_record_must_match_parked_session(self):
        t = task()
        record = dict(RECORD, session_id='sess-9999-zzzz', awaiting_items=['1. 你拍：方案 C'])
        v = ph.verdict(t, agent(), record, {'head': 'abc1234', 'dirty': 0, 'unmerged': 0})
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('会话', v['reason'])

    def test_matching_session_with_waiting_turn_is_b(self):
        v = ph.verdict(task(), agent(), RECORD, {'head': 'abc1234', 'dirty': 0, 'unmerged': 0})
        self.assertEqual(v['verdict'], 'B')

    def test_missing_agent_state_is_not_idle(self):
        record = dict(RECORD)
        for state in ({}, None, {'status': ''}, {'status': 'unknown'}):
            with self.subTest(state=state):
                v = ph.verdict(task(), state, record, {'head': 'abc1234', 'dirty': 0, 'unmerged': 0})
                self.assertEqual(v['verdict'], 'A')

    def test_subtasks_or_approval_popup_blocks_b(self):
        record = dict(RECORD)
        snap = {'head': 'abc1234', 'dirty': 0, 'unmerged': 0}
        for ev in (agent(subtasks=2), agent(approval=True), agent(approval=None), agent(subtasks=None)):
            with self.subTest(ev=ev):
                self.assertEqual(ph.verdict(task(), ev, record, snap)['verdict'], 'A')

    def test_acked_needs_assistant_final_reply_not_tool_output(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log = d / 'n.jsonl'
        marker = '#A 等客户 · 短交接'
        # 工具结果里出现标题、用户输入里出现标题，都不算
        log.write_text(json.dumps({'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'content': marker}]}}) + '\n'
                       + json.dumps({'type': 'user', 'message': {'role': 'user', 'content': marker}}) + '\n', encoding='utf-8')
        self.assertFalse(ph.acked(marker, str(log)))
        with log.open('a', encoding='utf-8') as f:
            f.write(json.dumps({'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': marker}]}}) + '\n')
        self.assertTrue(ph.acked(marker, str(log)))

    def test_acked_ignores_background_subagent_reply(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log = d / 'n.jsonl'
        marker = '#A 等客户 · 短交接'
        log.write_text(json.dumps({'type': 'assistant', 'isSidechain': True,
                                   'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': marker}]}}) + '\n',
                       encoding='utf-8')
        self.assertFalse(ph.acked(marker, str(log)))

    def test_wait_gives_up_without_hanging(self):
        # 等待参数的真源在 park_brief（park_handover 只是转发），补丁要打在真正读它的模块上
        with mock.patch.object(ph.park_brief, 'ACK_WAIT', 0.05), mock.patch.object(ph.park_brief, 'ACK_STEP', 0.01):
            self.assertFalse(ph.wait_acked('nope', '/tmp/none.jsonl'))
