"""关闭会话：确认执行（普通只关当前 pane、任务线只发固定指令、去重与并发、结果未知如实报）。"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.sessions.closeout.mirror_close_target as ct  # noqa: E402
from tests.park_fake_herdr import FakeHerdrScript  # noqa: E402

PANE = 'w3J:pC1'
OTHER = 'w3J:pC2'
SID = '01a23795-8699-7082-b9b2-752f6b8373b0'
TERM = 'term_6603625c6e2b4f3'
ROW = {'id': 41, 'state': 'running', 'title': '#A 写点东西', 'created': '2026-09-07T19:15',
       'space': 'w3J', 'pane': PANE, 'session': SID}
DETAIL = {'kind': 'ordinary', 'pane': PANE, 'sid': SID, 'task_id': '', 'created': ''}
TASK_DETAIL = dict(DETAIL, kind='task', task_id='41', created='2026-09-07T19:15')


def pane(**kw):
    got = {'id': PANE, 'name': '#A 写点东西', 'sid': SID, 'terminal_id': TERM, 'agent': 'claude', 'status': '空闲'}
    got.update(kw)
    return got


class CloseTest(unittest.TestCase):
    def setUp(self):
        ct.reset()
        tmp = tempfile.TemporaryDirectory()
        self.enterContext(tmp)
        self.tmp = Path(tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {'HERDR_PANE_ID': 'w3J:pSELF'}, clear=False))
        self.state = self.tmp / 'herdr.json'
        self.write_state([
            {'pane_id': PANE, 'tab_id': 't1', 'agent': 'claude', 'cwd': str(self.tmp),
             'agent_session': {'value': SID}, 'terminal_id': TERM},
            {'pane_id': OTHER, 'tab_id': 't2', 'agent': 'claude', 'cwd': str(self.tmp),
             'agent_session': {'value': 'other-sid'}, 'terminal_id': 'term-other'}])
        self.herdr = FakeHerdrScript(self.tmp / 'herdr', self.state)
        self.enterContext(mock.patch.dict(os.environ, {'HERDR_BIN_PATH': str(self.herdr.path),
                                                       'FAKE_HERDR_STATE': str(self.state)}, clear=False))
        self.enterContext(mock.patch.object(ct, '_snapshot', side_effect=lambda: [('TEMP', self.panes())]))
        self.rows = []
        self.enterContext(mock.patch.object(ct, 'ledger_rows', side_effect=lambda: list(self.rows)))
        self.sent = []

    def write_state(self, panes):
        self.state.write_text(json.dumps({'panes': panes}), encoding='utf-8')

    def panes(self):
        # 名字必须像普通会话：空名/长得像总管都会被常驻判据挡下
        return [dict(p, id=p['pane_id'], name='普通会话', sid=ct._pane_session(p),
                     terminal_id=p.get('terminal_id')) for p in self.herdr.panes()]

    def body(self, kind='ordinary'):
        """按 GET 会返回的身份原样拼 POST body（前端就是这么带回来的）。"""
        cur = ct.target(PANE)
        return {k: cur[k] for k in ct.BODY_KEYS}

    def send(self, code=202, body=None):
        def fake(pane_id, text, files=()):
            self.sent.append((pane_id, text))
            return code, (body if body is not None else {})
        return mock.patch('tower_app.features.web.chat.mirror_sessions.send', side_effect=fake)

    def test_close_ordinary_pane_only(self):
        with self.send():
            code, got = ct.execute(PANE, dict(DETAIL))
        self.assertEqual((code, got['closed']), (200, True))
        self.assertTrue(got['ok'])
        left = {p['pane_id'] for p in self.herdr.panes()}
        self.assertNotIn(PANE, left)
        self.assertIn(OTHER, left)  # 别的 pane 一个都不许动
        self.assertEqual(self.sent, [])  # 普通线不发指令

    def test_history_file_untouched(self):
        hist = self.tmp / 'session.jsonl'
        hist.write_text('{"a":1}\n', encoding='utf-8')
        with self.send():
            ct.execute(PANE, dict(DETAIL))
        self.assertEqual(hist.read_text(encoding='utf-8'), '{"a":1}\n')

    def test_refuse_closing_own_pane(self):
        self.write_state([{'pane_id': 'w3J:pSELF', 'agent': 'claude', 'cwd': str(self.tmp),
                           'agent_session': {'value': 'self-sid'}, 'terminal_id': 't'}])
        cur = ct.target('w3J:pSELF', pane=pane(id='w3J:pSELF', name='随便', sid='self-sid'), rows=[])
        self.assertTrue(cur['ok'])
        code, got = ct.execute('w3J:pSELF', {'kind': 'ordinary', 'pane': 'w3J:pSELF', 'sid': 'self-sid',
                                            'task_id': '', 'created': ''})
        self.assertEqual(code, 502)
        self.assertIn('承载当前页面', got['reason'])
        self.assertTrue(any(p['pane_id'] == 'w3J:pSELF' for p in self.herdr.panes()))

    def test_pane_still_there_is_failure(self):
        with self.send(), mock.patch.object(ct, '_herdr_list', side_effect=lambda p: [{'pane_id': PANE}]), \
                mock.patch.object(ct.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            code, got = ct.execute(PANE, dict(DETAIL))
        self.assertEqual(code, 502)
        self.assertFalse(got['ok'])

    def test_pane_reused_between_get_and_close_refused(self):
        self.write_state([{'pane_id': PANE, 'agent': 'claude', 'cwd': str(self.tmp),
                           'agent_session': {'value': 'someone-else'}, 'terminal_id': 'term-new'}])
        with self.send(), mock.patch.object(ct, '_snapshot', side_effect=lambda: [('TEMP', [pane()])]):
            code, got = ct.execute(PANE, dict(DETAIL))
        self.assertEqual(code, 502)
        self.assertIn('已变', got['reason'])
        self.assertIn(PANE, {p['pane_id'] for p in self.herdr.panes()})  # 没被关掉

    def test_already_gone_is_refused_honestly(self):
        self.write_state([p for p in self.herdr.panes() if p['pane_id'] != PANE])
        with self.send() as fake:
            code, got = ct.execute(PANE, dict(DETAIL))
        self.assertEqual(code, 409)
        self.assertFalse(got['ok'])
        self.assertIn('已经关闭', got['reason'])  # 不冒充「刚关成功」
        self.assertEqual(fake.call_count, 0)

    def test_task_session_sends_fixed_text_only(self):
        self.rows = [ROW]
        with self.send() as fake:
            code, got = ct.execute(PANE, dict(TASK_DETAIL))
        self.assertEqual((code, got['sent']), (202, True))
        self.assertEqual(fake.call_args[0], (PANE, ct.CLOSE_TEXT))
        self.assertIn(PANE, {p['pane_id'] for p in self.herdr.panes()})  # 任务线绝不直关

    def test_task_send_failure_reported(self):
        self.rows = [ROW]
        with self.send(code=409, body={'reason': '目标会话在跑，不能插入'}):
            code, got = ct.execute(PANE, dict(TASK_DETAIL))
        self.assertEqual(code, 502)
        self.assertFalse(got['ok'])
        self.assertIn('在跑', got['reason'])

    def test_task_send_exception_is_unconfirmed_and_not_retried(self):
        self.rows = [ROW]
        with mock.patch('tower_app.features.web.chat.mirror_sessions.send', side_effect=TimeoutError('read timeout')):
            code, got = ct.execute(PANE, dict(TASK_DETAIL))
        self.assertEqual(code, 502)
        self.assertIn('未确认', got['reason'])
        with self.send() as fake:
            code2, got2 = ct.execute(PANE, dict(TASK_DETAIL))
        self.assertEqual(code2, 409)
        self.assertIn('未确认', got2['reason'])
        self.assertEqual(fake.call_count, 0)  # 结果未知不许自动/手动重发

    def test_task_send_5xx_is_unconfirmed(self):
        self.rows = [ROW]
        with self.send(code=504, body={'reason': 'timeout'}):
            code, got = ct.execute(PANE, dict(TASK_DETAIL))
        self.assertEqual(code, 502)
        self.assertIn('未确认', got['reason'])
        self.assertEqual(ct._claim(ct._key(ct.target(PANE))), ct.UNCONFIRMED)

    def test_identity_must_match_exactly(self):
        bodies = [dict(DETAIL, sid='0' * 36), dict(DETAIL, task_id='42'), dict(DETAIL, created='2020-01-01'),
                  dict(DETAIL, kind='task'), dict(DETAIL, pane=OTHER)]
        for body in bodies:
            with self.send() as fake:
                code, got = ct.execute(PANE, body)
            self.assertEqual(code, 409, body)
            self.assertEqual(fake.call_count, 0, body)
        self.assertIn(PANE, {p['pane_id'] for p in self.herdr.panes()})  # 一次都没关

    def test_missing_body_fields(self):
        for body in ({}, {'pane': PANE}, dict(DETAIL, created=None), dict(DETAIL, sid=123)):
            code, _ = ct.execute(PANE, body if 'created' in body else body)
            self.assertIn(code, (400, 409), body)

    def test_kind_flip_between_get_and_post_refused(self):
        self.rows = [ROW]
        with self.send() as fake:  # 前端还是普通线详情，台账却已经有记录
            code, got = ct.execute(PANE, dict(DETAIL))
        self.assertEqual(code, 409)
        self.assertEqual(fake.call_count, 0)
        self.assertIn(PANE, {p['pane_id'] for p in self.herdr.panes()})

    def test_repeat_after_success_refused(self):
        with self.send():
            self.assertEqual(ct.execute(PANE, dict(DETAIL))[0], 200)
        with self.send() as fake:
            code, got = ct.execute(PANE, dict(DETAIL))
        self.assertEqual(code, 409)
        self.assertIn('已经关闭', got['reason'])
        self.assertEqual(fake.call_count, 0)

    def test_repeat_task_request_refused_by_identity(self):
        self.rows = [ROW]
        with self.send():
            self.assertEqual(ct.execute(PANE, dict(TASK_DETAIL))[0], 202)
        with self.send() as fake:
            code, got = ct.execute(PANE, dict(TASK_DETAIL))
        self.assertEqual(code, 409)
        self.assertIn('已发起', got['reason'])
        self.assertEqual(fake.call_count, 0)

    def test_concurrent_confirm_only_one_action(self):
        self.rows = [ROW]
        codes, barrier = [], threading.Barrier(6)

        def worker():
            barrier.wait()
            codes.append(ct.execute(PANE, dict(TASK_DETAIL))[0])

        with self.send() as fake:
            threads = [threading.Thread(target=worker) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            count = fake.call_count
        self.assertEqual(sorted(codes), [202] + [409] * 5)  # 同锁占位：只放进去一个
        self.assertEqual(count, 1)

    def test_pi_reports_transcript_path_and_still_matches(self):
        """pi 的 agent_session.value 是会话文件路径，页面 sid 是 UUID：归一后必须相等，否则会拒掉所有 pi。"""
        self.write_state([{'pane_id': PANE, 'agent': 'pi', 'cwd': str(self.tmp),
                           'agent_session': {'value': f'/Users/x/projects/{SID}.jsonl'},
                           'terminal_id': TERM}])
        self.enterContext(mock.patch.object(ct, '_snapshot', side_effect=lambda: [('TEMP', self.panes())]))
        with self.send():
            code, got = ct.execute(PANE, self.body())
        self.assertEqual((code, got['closed']), (200, True))

    def test_agy_without_sid_uses_terminal(self):
        """agy 的 herdr 不报会话号：靠终端号复核，终端的报法变了才拒。"""
        self.write_state([{'pane_id': PANE, 'agent': 'agy', 'cwd': str(self.tmp),
                           'agent_session': {}, 'terminal_id': TERM}])
        # agy 的会话号由它自己生成，落在这张映射表里；页面与 herdr 都不报，归一时从这里取
        pane_map = self.tmp / 'agy.json'
        pane_map.write_text(json.dumps({'panes': {PANE: SID}}), encoding='utf-8')
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_AGY_PANES': str(pane_map)}))
        self.enterContext(mock.patch.object(ct, '_snapshot', side_effect=lambda: [('TEMP', self.panes())]))
        with self.send():
            code, got = ct.execute(PANE, self.body())
        self.assertEqual((code, got['closed']), (200, True))

    def test_no_usable_identity_refused(self):
        """两个字段都比不了就是复核不了：不能因为 SID 缺就盲放。"""
        self.write_state([{'pane_id': PANE, 'agent': 'agy', 'cwd': str(self.tmp),
                           'agent_session': {}, 'terminal_id': ''}])
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_AGY_PANES': str(self.tmp / 'absent.json')}))
        with self.send() as fake:
            code, got = ct.execute(PANE, dict(DETAIL))
        self.assertIn(code, (409, 502))
        self.assertFalse(got['ok'])
        self.assertEqual(fake.call_count, 0)
        self.assertIn(PANE, {p['pane_id'] for p in self.herdr.panes()})  # 没关

    def test_identity_recheck_needs_at_least_one_field(self):
        with self.assertRaises(ValueError) as got:
            ct._identity_now([{'pane_id': PANE}], SID, '')  # 这次两边都没报终端，也没报会话号
        self.assertIn('复核不了', str(got.exception))

    def test_identity_recheck_ignores_fields_not_reported(self):
        ct._identity_now([{'pane_id': PANE, 'terminal_id': TERM}], SID, TERM)  # 只报终端：终端对得上即可
        with self.assertRaises(ValueError):
            ct._identity_now([{'pane_id': PANE, 'terminal_id': 'term-new'}], SID, TERM)

    def test_inflight_seen_before_action(self):
        key = ct._key(ct.target(PANE, pane=pane(), rows=[]))
        self.assertIsNone(ct._claim(key))
        self.assertEqual(ct._claim(key), ct.INFLIGHT)
        ct._clear(key)
        self.assertIsNone(ct._claim(key))

    def test_expired_state_is_forgotten(self):
        key = (PANE, SID, 'ordinary', '', '')
        ct._mark(key, ct.DONE)
        ct._STATE[key] = (ct.DONE, ct.time.monotonic() - ct.DONE_TTL - 1)
        self.assertIsNone(ct._claim(key))


if __name__ == '__main__':
    unittest.main()
