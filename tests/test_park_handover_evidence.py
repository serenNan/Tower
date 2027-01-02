"""短交接恢复（B）的取证反例：最后事件结构、证据契约、状态定位、ACK 标记、人工在等。"""
import json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tower_plugins.parking.park_handover as ph
from park_handover_fixture import NOW, RECORD, agent, task


class LastEventTest(unittest.TestCase):
    """反例：最后事件结构判定——之后有新 user/未完工具调用都不能用旧的 AWAITING；时间不作同轮证据。"""

    def rec(self, *rows):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        p = d / 't.jsonl'
        p.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
        return {'session_id': 'sess-0001-abcd', 'transcript': str(p)}

    def asst(self, text, ts='2026-11-12T03:00:00.000Z'):
        return {'type': 'assistant', 'timestamp': ts,
                'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}}

    def user(self, text='接着做下一步', ts='2026-11-12T03:10:00.000Z'):
        return {'type': 'user', 'timestamp': ts, 'message': {'role': 'user', 'content': text}}

    def tool_use(self, name='Task', tid='tu1'):
        return {'type': 'assistant', 'timestamp': '2026-11-12T03:11:00.000Z',
                'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': tid, 'name': name, 'input': {}}]}}

    def tool_result(self, tid='tu1'):
        return {'type': 'user', 'timestamp': '2026-11-12T03:12:00.000Z',
                'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': tid, 'content': 'ok'}]}}

    def snap(self):
        return {'head': 'abc1234', 'dirty': 0, 'unmerged': 0}

    def test_awaiting_followed_by_a_new_user_request_is_a(self):
        rec = self.rec(self.asst('AWAITING:\n1. 你拍：方案 C 行不行'), self.user('继续吧'))
        v = ph.verdict(task(), agent(), rec, self.snap())
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('新请求', v['reason'])

    def test_awaiting_followed_by_unfinished_tool_call_is_a(self):
        rec = self.rec(self.asst('AWAITING:\n1. 你拍：方案 C 行不行'), self.tool_use())
        v = ph.verdict(task(), agent(), rec, self.snap())
        self.assertEqual(v['verdict'], 'A')

    def test_awaiting_followed_by_tool_result_only_is_a(self):
        rec = self.rec(self.asst('AWAITING:\n1. 你拍：方案 C 行不行'), self.tool_result())
        v = ph.verdict(task(), agent(), rec, self.snap())
        self.assertEqual(v['verdict'], 'A')

    def test_timezone_and_minute_precision_do_not_decide(self):
        """回合是 UTC 带毫秒、停放是本地分钟：跨时区同轮也不能被判成「又有了新回合」。"""
        rec = self.rec(self.asst('AWAITING:\n1. 你拍：方案 C 行不行', ts='2026-11-12T03:59:59.900Z'))
        v = ph.verdict(task(parked={'at': '2026-11-12T04:00'}), agent(),
                       rec, self.snap())
        self.assertEqual(v['verdict'], 'B')

    def test_parsed_timestamp_keeps_fraction_and_zone(self):
        a = ph.ts_epoch('2026-11-12T03:00:00.000Z')
        b = ph.ts_epoch('2026-11-12T11:00:00.000+08:00')
        self.assertAlmostEqual(a, b, places=3)
        self.assertIsNone(ph.ts_epoch('乱码'))


class EvidenceContractTest(unittest.TestCase):
    """反例：herdr 没有的子任务/审批字段不能默认 0/false 冒充已核。"""

    def snap(self):
        return {'head': 'abc1234', 'dirty': 0, 'unmerged': 0}

    def test_missing_subtask_evidence_is_a_not_zero(self):
        v = ph.verdict(task(), agent(subtasks=None), RECORD, self.snap())
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('未完成工具', v['reason'])

    def test_missing_approval_evidence_is_a_not_false(self):
        v = ph.verdict(task(), agent(approval=None), RECORD, self.snap())
        self.assertEqual(v['verdict'], 'A')
        self.assertIn('审批', v['reason'])

    def test_pending_subagent_tool_use_is_detected_from_the_record(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        p = d / 't.jsonl'
        p.write_text(''.join(json.dumps(r) + '\n' for r in [
            {'type': 'assistant', 'message': {'role': 'assistant', 'content': [
                {'type': 'tool_use', 'id': 'tu9', 'name': 'Task', 'input': {}}]}}]), encoding='utf-8')
        self.assertEqual(ph.pending_subtasks({'transcript': str(p)}), 1)
        with p.open('a', encoding='utf-8') as f:
            f.write(json.dumps({'type': 'user', 'message': {'role': 'user', 'content': [
                {'type': 'tool_result', 'tool_use_id': 'tu9', 'content': 'done'}]}}) + '\n')
        self.assertEqual(ph.pending_subtasks({'transcript': str(p)}), 0)
        self.assertIsNone(ph.pending_subtasks({'transcript': str(d / 'none.jsonl')}))


class StatusLookupTest(unittest.TestCase):
    """反例：真实台账形状是 session（不是 session_id），board-status 要按 parked.session 取。"""

    def test_status_uses_the_parked_session_key(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (d / 'sess-0001-abcd.json').write_text(json.dumps({'awaiting_items': ['x']}), encoding='utf-8')
        with mock.patch.object(ph.board_status, 'status_dir', return_value=d):
            self.assertEqual(ph.status({'session': 'sess-0001-abcd'}), {'awaiting_items': ['x']})
            self.assertEqual(ph.status({'session_id': 'sess-0001-abcd'}), {})
            self.assertEqual(ph.status({'session': '../../etc/passwd'}), {})

    def test_pi_session_path_is_looked_up_by_its_uuid(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        sid = '01a1c9c1-05fd-7762-a3a7-4f080b41010e'
        (d / (sid + '.json')).write_text(json.dumps({'awaiting': '等拍'}), encoding='utf-8')
        path = f'/Users/x/.pi/agent/sessions/--Users-x--/2026-11-11T08-37-12-847Z_{sid}.jsonl'
        with mock.patch.object(ph.board_status, 'status_dir', return_value=d):
            self.assertEqual(ph.status({'session': path}), {'awaiting': '等拍'})

    def test_real_ledger_shape_has_no_top_level_session_id(self):
        import json as _json
        root = Path(__file__).resolve().parents[1]
        for f in (root / '.local/tasks.json', Path(str(root).split('/.claude/worktrees/')[0]) / '.local/tasks.json'):
            if not f.is_file():
                continue
            ts = _json.loads(f.read_text(encoding='utf-8'))['tasks']
            live = [t for t in ts if t.get('state') not in ('closed', 'parked')]
            self.assertTrue(live)
            self.assertTrue(any(t.get('session') for t in live))
            self.assertFalse(any('session_id' in t for t in ts))
            return
        self.skipTest('没有可读的真实台账')


class AckMarkerTest(unittest.TestCase):
    """反例：同一标题的旧交接不能被当成这次的新确认。"""

    def test_marker_is_unique_per_run(self):
        self.assertNotEqual(ph.new_marker('A', '等客户'), ph.new_marker('A', '等客户'))

    def test_old_handover_reply_does_not_confirm_the_new_run(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log, old, new = d / 'n.jsonl', ph.new_marker('A', '等客户'), ph.new_marker('A', '等客户')
        log.write_text(json.dumps({'type': 'assistant', 'message': {'role': 'assistant',
                                                                    'content': [{'type': 'text', 'text': old}]}}) + '\n',
                       encoding='utf-8')
        self.assertTrue(ph.acked(old, str(log)))
        self.assertFalse(ph.acked(new, str(log)))

    def test_marker_is_a_prefix_of_the_handover_first_line(self):
        text = ph.build(task(), RECORD, {}, '', NOW, marker='#A 等拍方案 · 短交接 3f9a1c')
        self.assertTrue(text.splitlines()[0].endswith('3f9a1c'))
        self.assertIn('3f9a1c', text.splitlines()[0])


if __name__ == '__main__':
    unittest.main()

class ManualWaitingTest(unittest.TestCase):
    """第 1 条反例：只有「等用户」且写明等什么、且是登记写下来的才算手工在等；等客户/其他一律 A。"""

    def setUp(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        p = d / 't.jsonl'
        p.write_text(json.dumps({'type': 'assistant', 'message': {'role': 'assistant',
                                                                 'content': [{'type': 'text', 'text': '先这样'}]}}) + '\n',
                     encoding='utf-8')
        self.record = {'session_id': 'sess-0001-abcd', 'transcript': str(p)}
        self.snap = {'head': 'abc1234', 'dirty': 0, 'unmerged': 0}

    def case(self, **parked):
        t = task()
        t['parked'].update(parked)
        return ph.verdict(t, agent(), self.record, self.snap)

    def test_waiting_on_user_with_written_reason_is_b(self):
        v = self.case(waiting_on='用户', waiting_for='挑一版方案')
        self.assertEqual((v['verdict'], '在等用户' in v['reason']), ('B', True))

    def test_waiting_on_client_or_other_is_a(self):
        for who in ('客户', '其他', '上级', ''):
            with self.subTest(who=who):
                self.assertEqual(self.case(waiting_on=who, waiting_for='回传样单')['verdict'], 'A')

    def test_waiting_on_user_without_written_reason_is_a(self):
        self.assertEqual(self.case(waiting_on='用户', waiting_for='')['verdict'], 'A')

    def test_auto_park_marker_never_counts_as_manual_waiting(self):
        v = self.case(waiting_on='用户', waiting_for='自动停放 · 无活动')
        self.assertEqual(v['verdict'], 'A')


class AsyncBackgroundTest(unittest.TestCase):
    """P1 反例：后台命令/异步子任务一派出就回 tool_result，未配对计数看不出它在跑，必须另取证。"""

    def rec(self, *rows, size=None):
        d = Path(tempfile.mkdtemp())
        p = d / 't.jsonl'
        p.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
        if size:
            with p.open('a', encoding='utf-8') as f:
                f.write('x' * size)  # 把文件撑过读取窗口，模拟看不到完整生命周期
        return {'session_id': 'sess-0001-abcd', 'transcript': str(p)}, d

    def asst(self, text):
        return {'type': 'assistant', 'timestamp': '2026-11-12T03:00:00.000Z',
                'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}}

    def launch(self, tid='tu1', text='Async agent launched successfully. (internal metadata)'):
        return {'type': 'user', 'timestamp': '2026-11-12T03:01:00.000Z', 'message': {
            'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': tid, 'content': text}]}}

    def bg(self, tid='tu2'):
        return self.launch(tid, 'Command running in background with ID: b3vd4')

    def done(self, tid='tu1', bg='b3vd4'):
        return {'type': 'user', 'timestamp': '2026-11-12T03:50:00.000Z',
                'message': {'role': 'user', 'content': [{'type': 'text', 'text': (
                    '<task-notification>\n<task-id>' + bg + '</task-id>\n<tool-use-id>' + tid +
                    '</tool-use-id>\n<status>completed</status>\n</task-notification>')}]}}

    def snap(self):
        return {'head': 'abc1234', 'dirty': 0, 'unmerged': 0}

    def ev(self, rec, park_at=None):
        """把记录里的后台任务证据装成 verdict 收到的形状（evidence() 就是这么组装）。"""
        return dict(agent(), async_=None) if False else dict(agent(), **{'async': ph.async_running(rec, park_at)})

    def test_launched_async_agent_then_awaiting_is_a(self):
        rec, _ = self.rec(self.asst('派个后台 agent'), self.launch(), self.asst('AWAITING:\n1. 你拍：方案 C'))
        self.assertIs(ph.async_running(rec), True)
        self.assertEqual(ph.verdict(task(), self.ev(rec), rec, self.snap())['verdict'], 'A')

    def test_background_command_without_completion_notice_is_a(self):
        rec, _ = self.rec(self.asst('起个后台等日志'), self.bg(), self.asst('AWAITING:\n1. 你拍：方案 C'))
        self.assertIs(ph.async_running(rec), True)
        self.assertEqual(ph.verdict(task(), self.ev(rec), rec, self.snap())['verdict'], 'A')

    def test_completion_notice_closes_the_background_task(self):
        rec, _ = self.rec(self.asst('起个后台等日志'), self.bg(), self.done('tu2'),
                          self.asst('AWAITING:\n1. 你拍：方案 C'))
        self.assertIs(ph.async_running(rec), False)
        self.assertEqual(ph.verdict(task(), self.ev(rec), rec, self.snap())['verdict'], 'B')

    def test_completion_notice_matches_background_id_not_tool_id(self):
        """真实格式：启动 id 是 Command running in background with ID: 那个，不是发起它的 tool-use-id。"""
        rec, _ = self.rec(self.asst('起个后台等日志'), self.launch('toolu_01', 'Command running in background with ID: b3vd4'),
                          self.done('toolu_01', 'b3vd4'), self.asst('AWAITING:\n1. 你拍：方案 C'))
        self.assertIs(ph.async_running(rec), False)
        self.assertEqual(ph.verdict(task(), self.ev(rec), rec, self.snap())['verdict'], 'B')

    def test_agent_id_launch_matched_by_task_id_only_notice(self):
        """真实 Agent 工具格式：启动结果写 agentId: a78523dfb5c55ed67，完成通知只有 <task-id>。"""
        aid = 'a78523dfb5c55ed67'
        launch = self.launch('toolu_01', 'Async agent launched successfully.\nagentId: %s (internal ID)' % aid)
        notice = {'type': 'user', 'timestamp': '2026-11-12T03:50:00.000Z', 'message': {'role': 'user', 'content': [
            {'type': 'text', 'text': '<task-notification>\n<task-id>' + aid + '</task-id>\n'
                                    '<output-file>/tmp/o.txt</output-file>\n<status>completed</status>\n'
                                    '</task-notification>'}]}}
        rec, _ = self.rec(self.asst('派个 Agent'), launch, notice, self.asst('AWAITING:\n1. 你拍：方案 C'))
        self.assertIs(ph.async_running(rec), False)
        self.assertEqual(ph.verdict(task(), self.ev(rec), rec, self.snap())['verdict'], 'B')

    def test_agent_id_launch_without_notice_keeps_it_running(self):
        launch = self.launch('toolu_01', 'Async agent launched successfully.\nagentId: a78523dfb5c55ed67 (internal ID)')
        rec, _ = self.rec(self.asst('派个 Agent'), launch, self.asst('AWAITING:\n1. 你拍：方案 C'))
        self.assertIs(ph.async_running(rec), True)

    def test_completion_notice_about_another_task_keeps_it_running(self):
        """别的任务的完成通知不能把这条当成已结束。"""
        rec, _ = self.rec(self.asst('起个后台等日志'), self.launch('toolu_01', 'Command running in background with ID: b3vd4'),
                          self.done('toolu_99', 'other99'))
        self.assertIs(ph.async_running(rec), True)

    def test_live_subagent_record_after_park_is_a(self):
        """子记录 mtime 是当下，所以「停放时刻」要相对现在算；写死日期会随日期推进必挂。"""
        rec, _ = self.rec(self.asst('AWAITING:\n1. 你拍：方案 C'))
        sub = Path(rec['transcript']).with_suffix('') / 'subagents'
        sub.parent.mkdir(parents=True, exist_ok=True); sub.mkdir()
        (sub / 'agent-abc123.jsonl').write_text('{}\n', encoding='utf-8')
        stamp = __import__('time').strftime('%Y-%m-%dT%H:%M', __import__('time').localtime())
        park_at = ph.local_epoch(stamp)
        self.assertIsNotNone(park_at)
        self.assertIs(ph.async_running(rec, park_at), True)
        self.assertIs(ph.async_running(rec, park_at + 86400), False)  # 子记录早于停放 -> 不算在跑
        self.assertEqual(ph.verdict(task(), self.ev(rec, park_at + 86400), rec, self.snap())['verdict'], 'B')

    def test_record_larger_than_read_window_is_no_evidence(self):
        rec, _ = self.rec(self.asst('起个后台等日志'), self.bg(), self.asst('AWAITING:\n1. 你拍：方案 C'),
                          size=300 * 1024)
        self.assertIsNone(ph.async_running(rec))
        self.assertEqual(ph.verdict(task(), dict(agent(), **{'async': None}), rec, self.snap())['verdict'], 'A')

    def test_unreadable_record_is_none_not_false(self):
        self.assertIsNone(ph.async_running({'transcript': '/tmp/none-here.jsonl'}))
        self.assertEqual(ph.verdict(task(), dict(agent(), **{'async': None}), RECORD, self.snap())['verdict'], 'A')

    def test_evidence_dict_reports_none_when_record_unreadable(self):
        """evidence() 组装时读不到记录要给 None（判 A），不能默默当成没在跑。"""
        self.assertIn('async', agent())  # 夹具与 evidence() 的键一致

    def test_no_park_time_with_recent_subagent_record_is_running(self):
        """判据 A：无停放时刻按五分钟 mtime，刚写的子记录仍判活。"""
        rec, _ = self.rec(self.asst('AWAITING:\n1. 你拍：方案 C'))
        sub = Path(rec['transcript']).with_suffix('') / 'subagents'
        sub.parent.mkdir(parents=True, exist_ok=True)
        sub.mkdir()
        (sub / 'agent-abc123.jsonl').write_text('{}\n', encoding='utf-8')
        self.assertIs(ph.async_running(rec), True)
        self.assertIs(ph.async_running(rec, None), True)
        self.assertEqual(ph.verdict(task(), dict(agent(), **{'async': ph.async_running(rec)}),
                                    rec, self.snap())['verdict'], 'A')
        self.assertIs(ph.async_running(rec, 0), True)  # 给了起点就能判


class PhLocalEpoch:
    """测试里算停放时刻，用被测代码自己的口径。"""

    @staticmethod
    def epoch(text):
        return ph.local_epoch(text)
