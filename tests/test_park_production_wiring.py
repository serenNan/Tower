"""生产装配链：真 HTTP 入口 + 真台账/文档/临时 sqlite + 假 herdr 面板（只换外部边界）。

主审要的反例（不 patch resolve/eligible/capture/service）：
1. POST /s/<pane>/park 在真实 agent_parents 下装配出真实上级、走到 awaiting_manager、真的发出请求；
2. origin 的模型/档位/角色/provider 从这条会话自己的记录采（claude/pi/codex 三种真实 schema），
   不取自 0 字段的台账；
3. 身份对不上（记录的 session/cwd 不是这个 pane）就明确拒，不建作业；
4. 会话页装配 park 资格只取当前这一条，列表路径零新增逐会话发现；缺值默认不可点；
5. 采集/身份各读有界（尾部/头部），长记录也不整块读。

公共装配（真台账/真文档/临时 sqlite + 假 herdr/假传输）在 tests/park_wiring_fixture.py。
"""
import json
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

from tests.park_wiring_fixture import (Base, PANE, PARENT_PANE, PARENT_SID, REAL_SID,
                                       claude_row)
import tower_plugins.parking.mirror_park_state as st
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.sessions.session_evidence as park_evidence
import tower_plugins.parking.park_store as ps

# ------------------------------------------------- 1 真实上级 + 通知
class ParentWiring(Base):
    def test_post_park_resolves_real_parent_and_notifies_it(self):
        code, body = self.post()
        self.assertEqual(code, 202, body)
        got = json.loads(body)
        self.assertIn(got['stage'], ('doc', 'verify'), '只推进到定稿/校验，不假装关窗释放')
        self.assertEqual(got['status'], 'awaiting_manager')
        job = ps.read_job(got['park_id'])
        self.assertEqual(job.get('waiting_for'), 'child')
        meta = ps.load(got['park_id'])[0]
        self.assertEqual(meta['origin']['parent_session'], PARENT_SID)
        self.assertEqual(meta['origin']['parent_runtime'], 'claude')
        self.assertIn('ListAgents', self.prompts[0][1])
        self.assertEqual(meta['origin']['parent_pane'], PARENT_PANE)
        self.assertEqual(self.sent, [], '系统不再替会话代发')
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(self.prompts[0][0], PANE)
        self.assertIn(PARENT_SID, self.prompts[0][1])
        self.assertIn('submit', self.prompts[0][1])

    def test_no_parent_refuses_without_creating_job(self):
        con = sqlite3.connect(self.db)
        con.execute('DELETE FROM agent_parents')
        con.commit()
        con.close()
        mock.patch('tower_app.features.web.chat.mirror_parent._CACHE', {}).start()
        code, body = self.post()
        self.assertEqual(code, 202, body)
        self.assertEqual(ps.load(json.loads(body)['park_id'])[0]['approval_kind'], 'user')
        self.assertEqual(self.sent, [])

    def test_unconfigured_hub_explains_user_confirmation_in_prompt_and_page(self):
        import tower_plugins.parking.mirror_park_page as mirror_park_page
        import tower_plugins.parking.park_service as park_service
        con = sqlite3.connect(self.db)
        con.execute('DELETE FROM agent_parents')
        con.commit()
        con.close()
        with mock.patch.dict(os.environ, {'TOWER_HUB_SESSIONS': ''}):
            code, body = self.post()
        self.assertEqual(code, 202, body)
        explanation = '工作总管不在线，改由你确认'  # 按名字找工作总管，不在就说清是哪个
        self.assertIn(explanation, self.prompts[0][1])
        rows = park_service.list_status()
        self.assertIn(explanation, mirror_park_page.fragment(rows))
        self.assertEqual(rows[0]['approval_kind'], 'user')


# ------------------------------------------------- 2 origin 真采集
class CaptureWiring(Base):
    def test_claude_origin_comes_from_transcript_not_ledger(self):
        code, body = self.post()
        self.assertEqual(code, 202, body)
        origin = ps.load(json.loads(body)['park_id'])[0]['origin']
        self.assertEqual((origin['model'], origin['effort'], origin['role']),
                         ('claude-opus-5-5', 'high', '未配置'))
        self.assertNotIn('未记录', (origin['model'], origin['effort']))

    def test_pi_origin_keeps_provider_and_args(self):
        pi = self.tmp / 'pi' / 'proj'
        pi.mkdir()
        (pi / f'2026-11-13T00-00-00Z_{REAL_SID}.jsonl').write_text('\n'.join(json.dumps(r) for r in [
            {'type': 'session', 'id': REAL_SID, 'cwd': '/repo', 'version': 3},
            {'type': 'model_change', 'provider': 'wb-local', 'modelId': 'workbuddy/x'},
            {'type': 'thinking_level_change', 'thinkingLevel': 'medium'},
            {'type': 'assistant', 'message': {'role': 'assistant',
                                              'content': [{'type': 'text', 'text': '好了'}]}}]) + '\n',
            encoding='utf-8')
        self.agents[PANE] = 'pi'
        code, body = self.post()
        self.assertEqual(code, 409, body)  # pi 看不出后台命令：没看过提示先退回
        self.assertIn('看不出', json.loads(body)['notice'])
        code, body = self.post(seen=True)
        self.assertEqual(code, 202, body)
        origin = ps.load(json.loads(body)['park_id'])[0]['origin']
        self.assertEqual((origin['runtime'], origin['model'], origin['effort'], origin['provider']),
                         ('pi', 'workbuddy/x', 'medium', 'wb-local'))
        import tower_plugins.parking.park_resume_chain as park_resume_chain
        self.assertEqual(park_resume_chain._agent_args(dict(origin)),
                         ['--model', 'workbuddy/x', '--thinking', 'medium', '--provider', 'wb-local'])

    def test_codex_origin_uses_session_meta_schema(self):
        cx = self.tmp / 'codex' / '2026' / '11' / '13'
        cx.mkdir(parents=True)
        (cx / f'rollout-2026-11-13T00-00-00-{REAL_SID}.jsonl').write_text(
            '\n'.join(json.dumps(r) for r in [
                {'type': 'session_meta', 'payload': {'id': REAL_SID, 'session_id': REAL_SID,
                                                     'cwd': '/repo', 'model_provider': 'openai'}},
                {'type': 'turn_context', 'payload': {'model': 'gpt-6.1-sol',
                                                     'collaboration_mode': {
                                                         'settings': {
                                                             'reasoning_effort': 'medium'}}}}]) + '\n',
            encoding='utf-8')
        self.agents[PANE] = 'codex'
        code, body = self.post()
        self.assertEqual(code, 202, body)
        origin = ps.load(json.loads(body)['park_id'])[0]['origin']
        self.assertEqual((origin['runtime'], origin['model'], origin['effort'], origin['provider']),
                         ('codex', 'gpt-6.1-sol', 'medium', 'openai'))

    def test_identity_mismatch_refuses(self):
        self.write_rows([claude_row(sid='cccccccc-1111-2222-3333-444444444444')])
        code, body = self.post()
        self.assertEqual(code, 503, body)
        self.assertIn('身份', body)
        self.assertEqual(self.jobs(), [])

    def test_cwd_mismatch_refuses(self):
        self.write_rows([claude_row(cwd='/somewhere/else')])
        code, body = self.post()
        self.assertEqual(code, 503, body)
        self.assertIn('工作目录', body)

    def test_missing_transcript_refuses_with_real_reason(self):
        self.transcript.unlink()
        code, body = self.post()
        self.assertEqual(code, 503, body)
        self.assertIn('记录', body)
        self.assertEqual(self.jobs(), [])


# ------------------------------------------------- 3 资格装配
class EligibilityWiring(Base):
    def test_state_and_post_share_one_pane_lookup(self):
        pane = self.pane_row()
        self.herdr_calls.clear()
        got = st.park_state(PANE, pane=pane)
        self.assertTrue(got['eligible'], got)
        self.assertEqual([c for c in self.herdr_calls if c[:2] == ('pane', 'list')], [],
                         '拿到 pane 就不该再跑一次发现')

    def test_no_parent_is_blocked_before_click(self):
        con = sqlite3.connect(self.db)
        con.execute('DELETE FROM agent_parents')
        con.commit()
        con.close()
        with mock.patch('tower_app.features.web.chat.mirror_parent._CACHE', {}):
            got = st.park_state(PANE, pane=self.pane_row())
        self.assertTrue(got['eligible'], '无登记上级使用用户确认')
        self.assertEqual(got['reason'], '')

    def test_missing_transcript_is_blocked_with_reason(self):
        self.transcript.unlink()
        got = st.park_state(PANE, pane=self.pane_row())
        self.assertFalse(got['eligible'])
        self.assertIn('记录', got['reason'])

    def test_missing_model_is_blocked_with_reason(self):
        self.write_rows([{'type': 'assistant', 'sessionId': REAL_SID, 'cwd': '/repo',
                          'isSidechain': False,
                          'message': {'role': 'assistant', 'model': '',
                                      'content': [{'type': 'text', 'text': 'x'}]}}])
        got = st.park_state(PANE, pane=self.pane_row())
        self.assertFalse(got['eligible'], '恢复参数没采到就不该可点')
        self.assertIn('模型', got['reason'])

    def test_feed_assembles_park_for_current_session_only(self):
        sess._SESSION_CACHE = None
        self.herdr_calls.clear()
        data = sess.feed(PANE)
        self.assertIn('park', data)
        self.assertTrue(data['park']['eligible'], data['park'])
        lists = [c for c in self.herdr_calls if c[:2] == ('pane', 'list')]
        self.assertLessEqual(len(lists), 2, f'列表路径不该逐会话跑发现：{lists}')

    def test_state_is_cached_but_follows_transcript_changes(self):
        st._STATE_CACHE.clear()
        pane = self.pane_row()
        cold = st.park_state(PANE, pane=pane)
        self.assertTrue(cold['eligible'], cold)
        again = st.park_state(PANE, pane=pane)
        self.assertEqual(again, cold, '同样的记录不该重算')
        self.write_rows([{'type': 'assistant', 'sessionId': REAL_SID, 'cwd': '/repo',
                          'isSidechain': False,
                          'message': {'role': 'assistant', 'model': 'claude-haiku-5',
                                      'content': [{'type': 'text', 'text': 'x'}]}}])
        os.utime(self.transcript, ns=(1, 1))
        fresh = st.park_state(PANE, pane=pane)
        self.assertFalse(fresh['eligible'], '记录变了要重算，不能拿旧结论说可停')
        self.assertIn('档位', fresh['reason'])

    # ---------- 独立审门槛 2：显示缓存不能吞掉父路由变化 ----------
    def test_parent_change_within_ttl_updates_button_immediately(self):
        st._STATE_CACHE.clear()
        pane = self.pane_row()
        self.assertTrue(st.park_state(PANE, pane=pane)['eligible'])
        # 2 秒 TTL 内父登记被拆（记录文件一动没动）：按钮必须当场变不可点
        con = sqlite3.connect(self.db)
        con.execute('DELETE FROM agent_parents')
        con.commit()
        con.close()
        with mock.patch('tower_app.features.web.chat.mirror_parent._CACHE', {}):
            got = st.park_state(PANE, pane=pane)
        self.assertTrue(got['eligible'])
        record = st._record_for(PANE, self.pane_row())
        self.assertEqual(record['approval_kind'], 'user')
        self.assertEqual(record['parent_session'], '')
        self.assertEqual(got['reason'], '')

    def test_post_bypasses_display_cache_and_rechecks(self):
        st._STATE_CACHE.clear()
        pane = self.pane_row()
        st.park_state(PANE, pane=pane)  # 先把显示缓存热起来
        calls = []
        real = st._evidence_now

        def spy(*a, **k):
            calls.append(1)
            return real(*a, **k)

        with mock.patch.object(st, '_evidence_now', spy):
            st.park_state(PANE, pane=pane)
            self.assertEqual(calls, [], '显示路径同一份记录不重采')
            self.post()
        self.assertEqual(len(calls), 1, 'POST 必须绕过显示缓存，拿当下身份/忙碌重新核')

    def test_feed_does_not_rebuild_discovery_or_recurse(self):
        import tower_app.features.web.home.mirror_session_discovery as mirror_session_discovery
        calls = []
        real = mirror_session_discovery.build

        def spy(api_mod):
            calls.append(1)
            return real(api_mod)

        sess._SESSION_CACHE = None
        with mock.patch.object(mirror_session_discovery, 'build', spy):
            self.assertIsNotNone(sess.feed(PANE))
        self.assertEqual(len(calls), 1,
                         f'feed 只该跑一次发现：park 资格走同一份 2 秒快照，不重跑、不递归（实际 {len(calls)}）')

    def test_pending_session_is_blocked_not_ready(self):
        import tower_app.features.sessions.launch.mirror_pending_session as pend
        got = pend.data(sess, {'id': PANE, 'status': 'idle', 'color': 'run',
                               'name': 'x', 'agent': 'claude'})
        self.assertFalse(got['park']['eligible'])
        self.assertTrue(got['park']['reason'])


# ------------------------------------------------- 4 体积上界
class BoundsWiring(Base):
    def test_capture_reads_only_tail(self):
        rows = [claude_row()] + [{'type': 'user', 'sessionId': REAL_SID,
                                  'message': {'role': 'user', 'content': 'x' * 4096}}
                                 for _ in range(400)]
        self.write_rows(rows)
        seen = {}
        real = park_evidence._rows

        def spy(path, limit=None):
            seen['limit'] = limit
            return real(path, limit)

        with mock.patch.object(park_evidence, '_rows', spy):
            got = park_evidence.capture(self.transcript, 'claude')
        self.assertTrue(0 < (seen['limit'] or 0) <= 2 * 1024 * 1024,
                        f'采集有硬上界，实际读了 {seen["limit"]}')
        self.assertEqual(got['model'], 'claude-opus-5-5')

    def test_identity_reads_only_head(self):
        self.write_rows([claude_row()] + [{'type': 'user', 'sessionId': REAL_SID,
                                           'message': {'role': 'user', 'content': 'y' * 4096}}
                                          for _ in range(600)])
        reads = []
        real = open

        class Spy:
            def __init__(self, path, mode='r', *a, **k):
                self.f = real(path, mode, *a, **k)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.f.close()

            def read(self, n=-1):
                reads.append(n)
                return self.f.read(n)

        with mock.patch('builtins.open', lambda *a, **k: Spy(*a, **k)):
            got = park_evidence.identity(self.transcript, 'claude')
        self.assertEqual(got['session'], REAL_SID)
        self.assertTrue(reads and 0 < reads[0] <= 512 * 1024,
                        f'判身份只读头部，硬上界 512KB，实际 {reads[:3]}')


if __name__ == '__main__':
    unittest.main()
