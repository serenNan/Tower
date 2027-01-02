"""B（短交接新开）的接口测试：只有用户当次确认才走，事务失败一律不动台账。"""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tower_app.features.sessions.launch.mirror_new_session as new
import tower_plugins.parking.mirror_parked as parked
import tower_plugins.parking.park_resume as pr
from test_mirror_parked import Base, ResumeTest, line  # noqa: F401  夹具复用

MARK = '#A 等客户 & 样单 · 短交接 abc123'  # 本次运行的唯一交接标记（每次运行随机后缀）


class ModeBTest(ResumeTest):
    """B（短交接新开）：只有用户当次确认才走，事务失败一律不动台账。"""

    def setUp(self):
        super().setUp()
        self.hand = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_HANDOVER_DIR': str(self.hand)}))
        # 新会话记录里出现本次唯一的交接标记才算「确认读到」；标记固定成已知值，判定本身走真实代码
        self.enterContext(mock.patch.object(parked.ph, 'new_marker', return_value=MARK))
        self.log = self.hand / 'new-session.jsonl'
        self.enterContext(mock.patch.object(pr, 'transcript_of', return_value=str(self.log)))
        # 单测不真等：ACK 轮询上限和步长都压到 0，判定逻辑本身仍走真实代码
        # 等待参数的真源在 park_brief（park_handover 只转发），补丁打在真正读它的模块上
        self.enterContext(mock.patch.object(parked.ph.park_brief, 'ACK_WAIT', 0.0))
        self.enterContext(mock.patch.object(parked.ph.park_brief, 'ACK_STEP', 0.0))

    def test_pi_a_keeps_session_path_and_pi_b_is_refused(self):
        """第 5 条反例（已按 P2-4 收窄）：pi 的 A 仍记会话文件路径；B 只对 Claude 开放，pi 走 B 直接拒绝。"""
        self.stub()  # 证据链造好也不放行 pi：B_RUNTIMES 只有 claude
        sid_path = self.d / '2026_x-abc-123.jsonl'
        sid_path.write_text(json.dumps({'type': 'assistant', 'message': {
            'role': 'assistant', 'content': [{'type': 'text', 'text': MARK}]}}) + '\n', encoding='utf-8')
        self.write(line(cwd=self.cwd, parked={'runtime': 'pi'}))
        with mock.patch.object(pr, 'transcript_of', return_value=str(sid_path)):
            code, body = self.resume()  # 默认 A
        self.assertEqual(code, 201, body)
        self.assertEqual(self.other()[0][2:], ['unpark', 'A', '--pane', 'w1:p2', '--session', str(sid_path)])
        code, body = self.resume(mode='b', confirm=True)
        self.assertEqual((code, body['error']), (422, '这个运行时（pi）取不到新会话身份，换会话会丢上下文，请用原会话恢复'))

    def stub(self, record=None, snap=None, read=True, after=None, turn='AWAITING:\n1. 你拍：方案 C 行不行'):
        # 复述证据：新会话记录里出现交接首行标题（标题由 build 生成，含编号和标题原文）
        reply = [{'type': 'assistant', 'message': {'role': 'assistant',
                                                  'content': [{'type': 'text', 'text': MARK}]}}]
        self.log.write_text(''.join(json.dumps(r) + '\n' for r in reply) if read else '', encoding='utf-8')
        # 资格证据来自原会话记录里最后一个真实回合，不看 board-status 的 awaiting 字段
        self.old = self.hand / 'old.jsonl'
        rows = [{'type': 'assistant', 'timestamp': '2026-11-08T09:00:00Z',
                 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': turn}]}}] if turn else []
        self.old.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        rec = record if record is not None else {'session_id': 'sess-1', 'transcript': str(self.old)}
        self.enterContext(mock.patch.object(parked.ph, 'record_for', return_value=rec))
        self.enterContext(mock.patch.object(parked.ph, 'last_tokens', return_value=200_000))
        self.enterContext(mock.patch.object(parked.ph, 'tail', return_value=''))
        snap = snap if snap is not None else {'head': 'abc1234', 'dirty': 0, 'unmerged': 0}
        self.enterContext(mock.patch.object(parked.ph, 'cached_snapshot', return_value=snap))
        self.enterContext(mock.patch.object(parked.ph, 'git_snapshot', return_value=after or snap))

    def test_记录在读完交接后又变了就放弃换会话(self):
        """B 的交接是照原记录某一轮写的：新会话读过之后原记录又长了，交接已过期，台账不动。"""
        self.stub()
        self.write(line(cwd=self.cwd))
        real = pr.ph.wait_acked

        def ack_then_write(*a, **kw):  # 读到交接的同一时刻，原会话又写了一轮
            ok = real(*a, **kw)
            self.old.write_text(self.old.read_text(encoding='utf-8') + json.dumps({
                'type': 'assistant', 'message': {'role': 'assistant',
                                                 'content': [{'type': 'text', 'text': '又干了一轮'}]}}) + '\n',
                                encoding='utf-8')
            return ok
        with mock.patch.object(pr.ph, 'wait_acked', side_effect=ack_then_write):
            code, body = parked.resume({'id': 'A', 'mode': 'b', 'confirm': True})
        self.assertEqual(code, 502, body)  # 新 pane 已开：台账不动、提示可改回原会话
        self.assertIn('过期', json.loads(body)['error'])
        self.assertFalse([c for c in self.other() if c[2:3] == ['unpark']])

    def test_未确认时不起会话不写交接台账不动(self):
        self.stub()
        self.write(line(cwd=self.cwd))
        before = self.path.read_text()
        code, body = parked.hint({'id': 'A'})
        self.assertEqual((code, json.loads(body)['verdict']), (200, 'B'))
        self.assertEqual(self.herdr('tab', 'create'), [])
        self.assertEqual(self.herdr('agent', 'start'), [])
        self.assertEqual(self.other(), [])
        self.assertFalse((self.hand / 'park-A.md').exists())
        self.assertEqual(self.path.read_text(), before)

    def test_确认后先落交接再起会话最后写台账(self):
        self.stub()
        self.write(line(cwd=self.cwd))
        code, body = parked.resume({'id': 'A', 'mode': 'b', 'confirm': True})
        body = json.loads(body)
        self.assertEqual(code, 201, body)
        self.assertTrue((self.hand / 'park-A.md').is_file())
        start = self.herdr('agent', 'start')[0]
        self.assertEqual(start[3:8], ['personal-a-ds', '--kind', 'claude', '--pane', self.panes[-1]['pane_id']])
        self.assertNotIn('--resume', start)  # B 是新会话，不续接原会话
        self.assertEqual(start[start.index('--') + 1:], ['--model', 'opus', '--effort', 'medium'])
        prompt = self.herdr('agent', 'prompt')[0]
        self.assertIn(str(self.hand / 'park-A.md'), ' '.join(prompt))
        self.assertIn('短交接', ' '.join(prompt))
        self.assertEqual(self.other()[0][2], 'unpark')

    def test_快照变了就放弃切换并保原记录(self):
        self.stub(snap={'head': 'abc1234', 'dirty': 0, 'unmerged': 0},
                  after={'head': 'abc9999', 'dirty': 2, 'unmerged': 0})
        self.write(line(cwd=self.cwd))
        code, body = parked.resume({'id': 'A', 'mode': 'b', 'confirm': True})
        body = json.loads(body)
        self.assertEqual(code, 409, body)
        self.assertTrue((self.hand / 'park-A.md').is_file())
        self.assertEqual(self.other(), [])
        self.assertIn('原会话', body['error'])

    def test_hint_post_carries_csrf_route_and_does_not_touch_ledger(self):
        # 确认入口：POST /sessions/hint 只读；POST /sessions/resume 带 confirm 才动
        self.stub()
        self.write(line(cwd=self.cwd))
        before = self.path.read_text()
        handler = mock.Mock()
        handler._json.return_value = {'id': 'A'}
        self.assertTrue(parked.post_hint(handler, '/sessions/hint'))
        code, body = handler.reply.call_args[0][:2]
        self.assertEqual((code, json.loads(body)['verdict']), (200, 'B'))
        self.assertEqual(self.path.read_text(), before)
        self.assertEqual(self.herdr('agent', 'start'), [])
        self.assertEqual(parked.resume({'id': 'A', 'mode': 'b'})[0], 400)

    def test_codex_has_no_b_path_and_falls_back_to_a(self):
        # 当前明确限制：Codex 无 agent_session，B 直接拒绝并提示用原会话
        self.stub()
        self.write(line(cwd=self.cwd, parked={'runtime': 'codex'}))
        self.assertEqual(json.loads(parked.hint({'id': 'A'})[1])['verdict'], 'A')
        code, body = parked.resume({'id': 'A', 'mode': 'b', 'confirm': True})
        body = json.loads(body)
        self.assertEqual(code, 422, body)
        self.assertIn('原会话', body['error'])
        self.assertEqual(self.herdr('agent', 'start'), [])

    def test_资格不够时不接受b并提示用a(self):
        # 会话还在跑：不算在等你；登记在等「其他」且最后一轮没有 AWAITING 也不算
        for status, over in (('working', {}), ('idle', {'parked': {'waiting_on': '其他'}})):
            with self.subTest(status=status, over=over):
                self.stub(turn='AWAITING:\n1. 等 Codex 跑完测试')
                self.enterContext(mock.patch.object(
                    pr, 'evidence', wraps=pr.evidence))
                self.write(line(cwd=self.cwd, **over))
                self.enterContext(mock.patch.object(
                    new, '_run', side_effect=self._agent_status(status)))
                code, body = parked.resume({'id': 'A', 'mode': 'b', 'confirm': True})
                body = json.loads(body)
                self.assertEqual(code, 409, body)
                self.assertIn('原会话', body['error'])
                self.assertEqual(self.herdr('agent', 'start'), [])
                parked._RECENT.clear()

    def _agent_status(self, status):
        """让 agent get 报出指定状态；其余命令仍走真实 mock，ns._run 的解析照旧。"""
        real = self.cli

        def run(*args, **kw):
            r = real(['herdr', *args], **kw)
            data = json.loads(r.stdout or '{}')
            if list(args[:2]) == ['agent', 'get']:
                data['result']['agent']['agent_status'] = status
            return data.get('result') or {}

        return run


if __name__ == '__main__':
    unittest.main()
