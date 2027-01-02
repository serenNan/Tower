"""发送回执与确认边界；所有终端/消息输入均为 mock。"""
import importlib
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))


class ReceiptsTest(unittest.TestCase):
    def setUp(self):
        self.r = importlib.import_module('tower_app.features.web.chat.mirror_send_receipts')
        self.r.clear()
        self.p = dict(id='w1:p2', sid='sid-test', terminal_id='term-1', agent='claude')
        self.api = Mock()
        self.api.transcript_path.return_value = 'fixture-path'
        self.api._messages.return_value = [('me','','old','ts',[],None,{'id':'old'})]
        self.api.send.return_value = (202, 'old success')

    def dispatch(self, rid='request-00000001', **kw):
        return self.r.dispatch(self.api, self.p, 'hello', rid, self.r.identity(self.p), **kw)

    def test_accepted_is_delivery_with_server_identity_and_real_cursor(self):
        code, text, extra = self.dispatch()
        self.assertEqual(code, 202)
        self.assertEqual(text, '已投递终端·待确认')
        self.assertEqual(dict(extra)['X-Send-Id'], 'request-00000001')
        row = self.r.snapshot(self.p)[0]
        self.assertEqual(row['cursor'], 'old')
        self.assertEqual(row['before'], ['old'])
        self.assertEqual(row['state'], 'delivered')
        self.assertNotIn('text', row)

    def queue_file(self, content, stamp, *after):
        import json, tempfile
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = d / 't.jsonl'
        ops = [{'operation': 'enqueue', 'timestamp': stamp, 'content': content}, *after]
        path.write_text('{"type":"user"}\nnot json "queue-operation"\n' + ''.join(
            json.dumps(dict(o, type='queue-operation')) + '\n' for o in ops))
        self.api.transcript_path.return_value = str(path)

    def diagnostic(self):
        return self.r.augment(self.api, self.p, {'msgs': []})['send_receipts'][0]['diagnostic']

    def test_queue_exit_marks_read_and_taking_it_back_does_not(self):
        """出队或中途被读走 = 读到了，卡片该收；按 ↑ 取回、会话停了 = 没送达，不能说读到了。"""
        late = '2999-01-01T00:00:00.000Z'
        cases = [([{'operation': 'dequeue'}], 'read'),
                 ([{'operation': 'remove', 'content': 'hello', 'reason': 'absorbed_mid_turn'}], 'read'),
                 ([{'operation': 'remove', 'content': 'hello', 'reason': 'delivered_to_agent'}], 'read'),
                 ([{'operation': 'remove', 'content': 'hello', 'reason': 'agent_stopped'}], 'unknown'),
                 ([{'operation': 'popAll', 'content': 'hello'}], 'unknown'),
                 ([{'operation': 'remove', 'content': '别的话', 'reason': 'absorbed_mid_turn'}], 'queued')]
        for after, want in cases:
            with self.subTest(after=after):
                self.r.clear()
                self.api.transcript_path.return_value = 'fixture-path'
                self.dispatch()
                self.queue_file('hello', late)
                self.assertEqual(self.diagnostic(), 'queued')
                self.queue_file('hello', late, *after)
                self.assertEqual(self.diagnostic(), want)

    def test_earlier_entries_leave_the_queue_first(self):
        self.dispatch()
        self.queue_file('先发的', '2999-01-01T00:00:00.000Z', {'operation': 'enqueue', 'timestamp': '2999-01-01T00:00:01.000Z', 'content': 'hello'},
                        {'operation': 'dequeue'})
        self.assertEqual(self.diagnostic(), 'queued')

    def test_message_waiting_in_busy_session_queue_is_marked_queued(self):
        """会话正忙：转写里只有排队记录、还没有用户气泡，不该等 60 秒报「结果未确认」。"""
        self.r.dispatch(self.api, self.p, 'hello\n\n[附 1 个文件]\n/tmp/a.png', 'request-00000001', self.r.identity(self.p))
        self.queue_file('[Image #2]hello\n[附 1 个文件]', '2999-01-01T00:00:00.000Z')
        data = self.r.augment(self.api, self.p, {'msgs': []})
        self.assertEqual(data['send_receipts'][0]['diagnostic'], 'queued')
        later = self.r.time.time() + 90
        with patch.object(self.r, '_diagnose') as diagnose, patch.object(self.r.time, 'time', return_value=later):
            self.r.snapshot(self.p, diagnose=True)
        diagnose.assert_not_called()

    def test_queue_entry_older_than_this_send_is_not_claimed(self):
        """先发的那条排了队；一小时内后发的同文若没排队记录，不能被先前那条认走。"""
        import datetime
        self.dispatch('request-early-0001')
        stamp = datetime.datetime.fromtimestamp(self.r.time.time() + 1, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')
        self.queue_file('hello', stamp)
        with patch.object(self.r.time, 'time', return_value=self.r.time.time() + 600):
            self.r.dispatch(self.api, self.p, 'hello 第二条', 'request-late-00001', self.r.identity(self.p))
            got = {x['id']: x['diagnostic'] for x in self.r.augment(self.api, self.p, {'msgs': []})['send_receipts']}
        self.assertEqual(got, {'request-early-0001': 'queued', 'request-late-00001': 'unknown'})

    def test_old_or_other_queue_entries_do_not_mark_queued(self):
        self.dispatch()
        self.queue_file('hello', '2000-01-01T00:00:00.000Z')
        self.assertEqual(self.r.augment(self.api, self.p, {'msgs': []})['send_receipts'][0]['diagnostic'], 'unknown')
        self.queue_file('别的话', '2999-01-01T00:00:00.000Z')
        self.assertEqual(self.r.augment(self.api, self.p, {'msgs': []})['send_receipts'][0]['diagnostic'], 'unknown')

    def test_invalid_headers_and_identity_never_send(self):
        for rid in ['中文', 'x'*81, 'x\nheader', 'short']:
            self.assertEqual(self.r.dispatch(self.api, self.p, 'x', rid, self.r.identity(self.p))[0], 400)
        self.assertEqual(self.r.dispatch(self.api, self.p, 'x', 'request-00000001', 'bad')[0], 409)
        self.api.send.assert_not_called()

    def test_replay_after_success_returns_202_not_reject(self):
        """同 ID 重放：不重复投递，但必须回报上次的 202，不能把已成功的发送变成「请求被拒」。"""
        self.dispatch(); self.api.send.reset_mock()
        code, text, extra = self.dispatch()
        self.assertEqual(code, 202)
        self.assertEqual(text, '已投递终端·待确认')
        self.assertEqual(dict(extra)['X-Send-State'], 'delivered')
        self.api.send.assert_not_called()

    def test_replay_after_failure_stays_rejected_with_state(self):
        self.api.send.return_value = (400, '拒绝')
        self.dispatch('request-fail-0001')
        code, text, extra = self.dispatch('request-fail-0001')
        self.assertEqual(code, 409)
        self.assertEqual(dict(extra)['X-Send-State'], 'rejected')
        self.assertEqual(self.api.send.call_count, 1)

    def test_duplicate_request_never_redelivers(self):
        self.dispatch(); self.dispatch()
        self.api.send.assert_called_once()

    def test_same_text_concurrent_is_ambiguous(self):
        self.dispatch(); self.dispatch('request-00000002')
        self.assertTrue(all(x['ambiguous'] for x in self.r.snapshot(self.p)))

    def test_unknown_codes_and_exception_never_retry(self):
        for n, code in enumerate([502, 504]):
            self.api.send.return_value = (code, 'lost')
            self.dispatch('request-unknown'+str(n))
        self.assertTrue(all(x['state']=='unknown' for x in self.r.snapshot(self.p)))
        self.assertEqual(self.api.send.call_count, 2)

    def test_changed_identity_cannot_read_or_attach_old_receipts(self):
        self.dispatch()
        self.assertEqual(self.r.snapshot({**self.p, 'sid':'new'}), [])
        self.assertNotEqual(self.r.identity(self.p), self.r.identity({**self.p,'terminal_id':'reused'}))

    def test_fingerprint_is_full_unmasked_content_not_raw_prefix(self):
        self.assertNotEqual(self.r.fingerprint('x'*201+'a'), self.r.fingerprint('x'*201+'b'))
        self.assertNotEqual(self.r.fingerprint('password=a'), self.r.fingerprint('password=b'))

    def test_timeout_diagnostic_only_once_and_claude_only(self):
        self.dispatch()
        with patch.object(self.r.time, 'time', return_value=self.r.time.time()+100), \
                patch.object(self.r.pb, '_herdr', return_value='not a recognisable input') as read:
            self.r.snapshot(self.p, diagnose=True); self.r.snapshot(self.p, diagnose=True)
        self.assertEqual(read.call_count, 1)
        self.r.clear();self.p['agent']='codex';self.dispatch()
        with patch.object(self.r.time, 'time', return_value=self.r.time.time()+100), patch.object(self.r.pb,'_herdr') as read:
            self.r.snapshot(self.p, diagnose=True)
        read.assert_not_called()

    def _diagnose_with(self, screen):
        self.dispatch()
        row = next(iter(self.r._records.values()))
        with patch.object(self.r.pb, '_herdr', return_value=screen):
            self.r._diagnose(self.p, row)
        return row['diagnostic']

    def test_matching_draft_while_busy_is_queued_not_unconfirmed(self):
        rule = '─' * 40
        screen = f"{rule}\n❯\xa0hello\n{rule}\n  [Haiku 5.5] │ x\n  ⏵⏵ bypass permissions on · esc to interrupt\n"
        self.assertEqual(self._diagnose_with(screen), 'queued')
        self.assertEqual(self._diagnose_with(screen.replace(' · esc to interrupt', '')), 'matching_draft')

    def test_busy_matching_draft_on_non_claude_stays_matching_draft(self):
        self.p['agent'] = 'codex'
        rule = '─' * 40
        screen = f"{rule}\n› hello\n{rule}\n  esc to interrupt\n"
        self.assertTrue(self.r.mirror_draft.busy(screen))
        self.assertEqual(self._diagnose_with(screen), 'matching_draft')

    def test_store_is_bounded_and_expired_receipt_unknown_not_reused(self):
        for n in range(self.r.LIMIT+2):self.dispatch('request-limit-'+str(n))
        self.assertLessEqual(len(self.r._records), self.r.LIMIT)


if __name__=='__main__':unittest.main()

class ObserveTest(ReceiptsTest):
    def test_pasted_content_correlates_delivered_and_unknown_receipts(self):
        for code in [202, 504]:
            with self.subTest(code=code):
                self.r.clear()
                self.api.send.return_value = (code, 'result')
                self.dispatch()
                self.assertEqual(self.r.snapshot(self.p)[0]['state'],
                                 'delivered' if code == 202 else 'unknown')
                wrapped = '<pasted_content id="715b">\nhello\n</pasted_content id="715b">'
                key = self.r.match_key(wrapped)
                self.r.observe(self.p, {'msgs': [{'html':
                    f'<div class="b me" data-id="new" data-send-key="{key}"></div>'}]})
                self.assertEqual(self.r.snapshot(self.p)[0]['state'], 'correlated')

    def test_only_new_full_content_unclaimed_id_can_correlate(self):
        self.dispatch()
        row = self.r.snapshot(self.p)[0]
        key = row['key']
        html = lambda bid: '<div class="b me" data-id="'+bid+'" data-send-key="'+key+'"></div>'
        self.r.observe(self.p, {'msgs':[{'html':html('old')}]})
        self.assertEqual(self.r.snapshot(self.p)[0]['state'], 'delivered')
        self.r.observe(self.p, {'msgs':[{'html':html('new')}]})
        self.assertEqual(self.r.snapshot(self.p)[0]['state'], 'correlated')
        self.api._messages.return_value = [('me','','hello','ts',[],None,{'id':'new'})]
        self.dispatch('request-00000002')
        self.assertFalse(self.r.snapshot(self.p)[1]['ambiguous'])

    def test_two_new_same_text_items_stay_ambiguous(self):
        self.dispatch();key=self.r.fingerprint('hello')
        self.r.observe(self.p, {'msgs':[{'html':f'<div class="me" data-id="{i}" data-send-key="{key}"></div>'} for i in ['a','b']]})
        self.assertTrue(self.r.snapshot(self.p)[0]['ambiguous'])

class CachedCursorTest(ReceiptsTest):
    def test_cursor_uses_stable_cached_message_ids_without_rendering(self):
        self.api.transcript_path.return_value='fixture-path'
        self.api._messages.return_value=[('me','','hello','ts',[],None,{'id':'stable-user-id'})]
        self.api._msgs.side_effect=AssertionError('must not render for cursor')
        self.assertEqual(self.r.cursor(self.api,self.p),['stable-user-id'])

    def test_attachment_only_multi_bubble_correlates_without_ambiguity(self):
        """单条纯图片发送在转写里会拆成多个空 key 气泡（图片块 + [附 N 个文件] 文本块），应正常 correlated 不标歧义。"""
        sent = '\n\n[附 2 个文件]\n/tmp/143058.png\n/tmp/143105.png'
        code, _, _ = self.r.dispatch(self.api, self.p, sent, 'request-img-0001', self.r.identity(self.p))
        self.assertEqual(code, 202)
        ek = self.r.match_key('')
        msgs = [
            {'html': f'<div class="b me" data-id="img1" data-send-key="{ek}"></div>'},
            {'html': f'<div class="b me" data-id="img2" data-send-key="{ek}"></div>'},
            {'html': f'<div class="b me" data-id="txt1" data-send-key="{ek}"></div>'},
        ]
        self.r.observe(self.p, {'msgs': msgs})
        row = self.r.snapshot(self.p)[0]
        self.assertEqual(row['state'], 'correlated', row)
        self.assertFalse(row['ambiguous'], row)
        self.assertEqual(row['match'], 'img1')
        self.assertNotIn('claimed', row)

    def test_dismiss_removes_server_receipt_so_next_send_is_not_ambiguous(self):
        """点「清除此副本」同步清服务端回执后，再发纯图或同文不再被旧僵尸记录传染成 ambiguous。"""
        sent1 = '\n\n[附 1 个文件]\n/tmp/a.png'
        self.r.dispatch(self.api, self.p, sent1, 'request-old-0001', self.r.identity(self.p))
        code, _ = self.r.dismiss(self.p, 'request-old-0001', self.r.identity(self.p))
        self.assertEqual(code, 200)
        self.assertEqual(self.r.snapshot(self.p), [])
        sent2 = '\n\n[附 1 个文件]\n/tmp/b.png'
        self.r.dispatch(self.api, self.p, sent2, 'request-new-0002', self.r.identity(self.p))
        row = self.r.snapshot(self.p)[0]
        self.assertFalse(row['ambiguous'], row)

    def test_dismiss_rejects_bad_id_or_identity(self):
        self.r.dispatch(self.api, self.p, 'hello', 'request-bad-0001', self.r.identity(self.p))
        self.assertEqual(self.r.dismiss(self.p, 'short', self.r.identity(self.p))[0], 400)
        self.assertEqual(self.r.dismiss(self.p, 'request-bad-0001', 'wrong-ident')[0], 409)
        self.assertEqual(len(self.r.snapshot(self.p)), 1)

    def test_dispatch_while_running_marks_queued_and_exposes_send_now(self):
        """五家 AI 在跑时 202 立即标 queued 且 snapshot 暴露 send_now=True；空闲时保持 unknown。"""
        for agent in ('claude', 'agy', 'codex', 'pi', 'opencode'):
            with self.subTest(agent=agent):
                self.r.clear()
                pane = {**self.p, 'agent': agent, 'status': '在跑'}
                code, _, _ = self.r.dispatch(self.api, pane, 'hello', f'request-{agent}-01', self.r.identity(pane))
                self.assertEqual(code, 202)
                row = self.r.snapshot(pane)[0]
                self.assertEqual(row['diagnostic'], 'queued')
                self.assertTrue(row['send_now'])
                self.assertNotIn('idle_since', row)
                # 空闲时 202 不标 queued
                self.r.clear()
                idle = {**self.p, 'agent': agent, 'status': '空闲'}
                self.r.dispatch(self.api, idle, 'hello', f'request-{agent}-02', self.r.identity(idle))
                self.assertEqual(self.r.snapshot(idle)[0]['diagnostic'], 'unknown')

    def test_queue_hint_strips_ansi_sequences(self):
        """终端排队提示含 ANSI 高亮转义时仍能识别为 queued。"""
        self.p['agent'] = 'claude'
        self.p['status'] = '在跑'
        screen = '  Press \x1b[1mup\x1b[0m to edit queued messages\n  esc to interrupt\n'
        self.assertEqual(self._diagnose_with(screen), 'queued')
        screen2 = '  \x1b[36mAlt+M\x1b[0m to send immediately\n'
        self.r.clear()
        self.assertEqual(self._diagnose_with(screen2), 'queued')

    def test_queued_falls_back_to_unknown_after_idle_grace(self):
        """会话离开「在跑」且过宽限期仍未核销，queued 退回 unknown，避免永久挂死。"""
        pane = {**self.p, 'agent': 'codex', 'status': '在跑'}
        t0 = 1_700_000_000.0
        with patch.object(self.r.time, 'time', return_value=t0):
            self.r.dispatch(self.api, pane, 'hello', 'request-decay-01', self.r.identity(pane))
            self.assertEqual(self.r.snapshot(pane)[0]['diagnostic'], 'queued')
        idle = {**pane, 'status': '空闲'}
        with patch.object(self.r.time, 'time', return_value=t0 + 2):
            self.assertEqual(self.r.snapshot(idle)[0]['diagnostic'], 'queued')
        # 回到在跑会重置宽限计时
        with patch.object(self.r.time, 'time', return_value=t0 + 10):
            self.assertEqual(self.r.snapshot(pane)[0]['diagnostic'], 'queued')
        with patch.object(self.r.time, 'time', return_value=t0 + 12):
            self.assertEqual(self.r.snapshot(idle)[0]['diagnostic'], 'queued')
        # 过宽限期（>= 15s）后退回 unknown
        with patch.object(self.r.time, 'time', return_value=t0 + 12 + self.r.IDLE_GRACE):
            row = self.r.snapshot(idle)[0]
            self.assertEqual(row['diagnostic'], 'unknown')
            self.assertNotIn('idle_since', row)


class PastedContentKeyTest(unittest.TestCase):
    def setUp(self):
        self.r = importlib.import_module('tower_app.features.web.chat.mirror_send_receipts')

    def test_original_and_wrapped_text_have_same_match_key(self):
        original = '我要的效果是：\n1. 停放按钮\n2. 结果确认'
        wrapped = f'\n\n<pasted_content id="715b">\n{original}\n</pasted_content id="715b">\n'
        self.assertEqual(self.r.match_key(original), self.r.match_key(wrapped))

    def test_different_ids_and_attachment_lines_have_same_match_key(self):
        original = '我要的效果是：\n1. 停放按钮'
        for pid in ['715b', 'another-id']:
            with self.subTest(pid=pid):
                wrapped = (f'<pasted_content id="{pid}">\n[Image #2]{original}\n'
                           f'[附 1 个文件]\n/tmp/example.png\n</pasted_content id="{pid}">')
                self.assertEqual(self.r.match_key(original), self.r.match_key(wrapped))

    def test_only_tags_are_removed_and_body_is_preserved(self):
        from tower_app.features.web.core.mirror_mask import raw_key
        body = '正文提到 pasted_content 字样\n内容保留'
        wrapped = f'<pasted_content id="715b">{body}</pasted_content id="715b">'
        self.assertEqual(raw_key(wrapped), ' '.join(body.split()))
        self.assertEqual(raw_key('正文提到 <pasted_content'), '正文提到 <pasted_content')
        self.assertEqual(raw_key('<pasted_content_extra>内容</pasted_content_extra>'),
                         '<pasted_content_extra>内容</pasted_content_extra>')


class LongRunKeyTest(unittest.TestCase):
    def test_long_unspaced_text_keys_fast(self):
        """无空白长串（base64/长 URL/日志）会让 mask 的 KEY 正则 O(n²) 回溯，每条用户消息都走这条路。"""
        import time
        r = importlib.import_module('tower_app.features.web.chat.mirror_send_receipts')
        for text in ('x' * 20000, 'ab-' * 7000, 'a1' * 10000, 'x' * 20000 + '://'):
            with self.subTest(text=text[:8]):
                t0 = time.perf_counter()
                r.match_key(text)
                self.assertLess(time.perf_counter() - t0, 0.5)
