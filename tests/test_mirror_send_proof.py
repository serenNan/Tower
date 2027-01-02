"""发出去的消息到底进没进会话：以会话记录为准，不靠页面上还留着那条气泡；看板重启也不忘。"""
import importlib
import json
import sys
import tempfile
import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))


class SendProofTest(unittest.TestCase):
    def setUp(self):
        store = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'send-receipts.json'
        self.enterContext(patch.dict('os.environ', {'TOWER_SEND_RECEIPTS': str(store)}))
        self.r = importlib.import_module('tower_app.features.web.chat.mirror_send_receipts')
        self.r.clear()
        self.addCleanup(self.r.clear)
        self.p = dict(id='w1:p2', sid='sid-test', terminal_id='term-1', agent='claude')
        self.api = Mock()
        self.api._messages.return_value = [('me', '', 'old', 'ts', [], None, {'id': 'old'})]
        self.api.send.return_value = (202, 'ok')

    def dispatch(self, rid='request-00000001', text='hello'):
        return self.r.dispatch(self.api, self.p, text, rid, self.r.identity(self.p))

    def transcript(self, *records, tail=''):
        """往会话记录末尾追加；第一次调用建文件。"""
        if not getattr(self, 'log', None):
            self.log = Path(self.enterContext(tempfile.TemporaryDirectory())) / 't.jsonl'
            self.api.transcript_path.return_value = str(self.log)
        with self.log.open('a', encoding='utf-8') as f:
            f.write(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records) + tail)

    def later(self, seconds=600):
        """过了一阵才回到这个会话：页面最近 30 条里早没有这条了。"""
        with patch.object(self.r.time, 'time', return_value=self.r.time.time() + seconds), patch.object(self.r, '_diagnose'):
            return self.r.augment(self.api, self.p, {'msgs': []}, diagnose=True)['send_receipts'][0]

    @staticmethod
    def stamp(ago=0):
        return (datetime.now(timezone.utc) - timedelta(seconds=ago)).isoformat().replace('+00:00', 'Z')

    def user(self, content, ago=0, **extra):
        return dict(type='user', message={'role': 'user', 'content': content}, timestamp=self.stamp(ago), **extra)

    def queue(self, operation, content='hello', ago=0, **extra):
        return dict(type='queue-operation', operation=operation, content=content, timestamp=self.stamp(ago), **extra)

    def test_message_scrolled_out_of_the_page_is_still_found_in_the_transcript(self):
        """发完就切走、会话又写了一大段：回来时页面上没有这条气泡，也不能再报「结果未确认」。"""
        for seconds in (600, 7200):  # 超过一小时才回来也一样
            for sent, content in (('hello', 'hello'), ('hello\n\n[附 1 个文件]\n/tmp/a.png',
                                                      [{'type': 'text', 'text': '[Image #3] hello\n[附 1 个文件]'}, {'type': 'image'}])):
                with self.subTest(seconds=seconds, content=content):
                    self.r.clear()
                    self.transcript(self.user('以前的'))
                    self.dispatch(text=sent)
                    self.transcript(self.user(content), *[self.user([{'type': 'tool_result', 'content': 'x'}])] * 50)
                    self.assertEqual(self.later(seconds)['diagnostic'], 'read')

    def test_only_a_real_user_message_after_this_send_counts(self):
        self.transcript(self.user('hello'))  # 发之前的同文
        self.dispatch()
        self.transcript(self.user('hello', isMeta=True), self.user('hello', isSidechain=True), self.user('hello 还有别的'),
                        self.user([{'type': 'tool_result', 'content': 'hello'}]), {'type': 'assistant', 'message': {'content': 'hello'}},
                        tail='{"type":"user","timestamp":"%s","message":{"content":"hel' % self.stamp())
        self.assertEqual(self.later()['diagnostic'], 'unknown')
        self.transcript(tail='lo"}}\n')  # 刚才那半行写完了
        self.assertEqual(self.later()['diagnostic'], 'read')

    def test_attachment_only_send_is_not_settled_by_tool_results(self):
        self.transcript()
        self.r.dispatch(self.api, self.p, '[附 1 个文件]\n/tmp/a.png', 'request-00000001', self.r.identity(self.p))
        self.transcript(self.user([{'type': 'tool_result', 'content': 'x'}]))
        self.assertEqual(self.later()['diagnostic'], 'unknown')

    def test_queued_message_read_hours_later_is_settled(self):
        self.transcript()
        self.dispatch()
        self.transcript(self.queue('enqueue'), self.queue('remove', reason='agent_stopped'))
        self.assertEqual(self.later(7200)['diagnostic'], 'unknown')  # 会话停了、没读到
        self.transcript(self.queue('enqueue'), self.queue('remove', reason='absorbed_mid_turn'))
        self.assertEqual(self.later(7200)['diagnostic'], 'read')

    def test_same_text_already_waiting_in_the_queue_does_not_vouch_for_this_send(self):
        """发之前就有一条同文在排队：它被读走只证明它自己。"""
        absorbed = dict(reason='absorbed_mid_turn')
        for how, gone in dict(读走=lambda: [self.queue('remove', **absorbed)], 会话停了=lambda: [self.queue('remove', reason='agent_stopped')],
                              轮到它=lambda: [self.queue('dequeue', ''), self.user('hello')]).items():
            for queued in (False, True):  # 新发的这条直接进了会话，或也排在它后面
                with self.subTest(how=how, queued=queued):
                    self.r.clear()
                    self.log = None
                    self.transcript(self.queue('enqueue', '更早的', ago=95), self.queue('enqueue', ago=90))
                    self.dispatch()
                    self.transcript(*[self.queue('enqueue')] * queued, self.queue('remove', '更早的', **absorbed), *gone())
                    self.assertEqual(self.later()['diagnostic'], 'queued' if queued else 'unknown')
                    self.transcript(self.queue('dequeue', '') if queued else self.user('hello'))  # 这回才是新发的那条
                    self.assertEqual(self.later()['diagnostic'], 'read')

    def test_same_text_just_dequeued_but_not_written_yet_does_not_vouch(self):
        """旧同文刚轮到、那条用户消息还没写进记录，这时发新的：随后写进来的是旧的。"""
        for written in (False, True):
            with self.subTest(written=written):
                self.r.clear()
                self.log = None
                self.transcript(self.queue('enqueue', ago=90), self.queue('dequeue', '', ago=1), *[self.user('hello', ago=1)] * written)
                self.dispatch()
                self.transcript(self.user('hello'))
                self.assertEqual(self.later()['diagnostic'], 'read' if written else 'unknown')

    def test_texts_differing_only_in_a_secret_are_different(self):
        self.transcript()
        self.dispatch(text='password=甲')
        self.transcript(self.user('password=乙'))
        self.assertEqual(self.later()['diagnostic'], 'unknown')

    def test_long_answers_are_not_read_again_every_refresh(self):
        self.transcript()
        self.dispatch()
        self.transcript(*[{'type': 'assistant', 'message': {'content': 'x'}}] * 20)
        self.later()
        self.assertEqual(self.r._records['request-00000001']['pos'], self.log.stat().st_size)

    def test_queue_pulled_back_to_the_input_box_no_longer_counts(self):
        self.transcript(self.queue('enqueue', ago=90))
        self.dispatch()
        self.transcript(self.queue('popAll'), self.user('hello'))
        self.assertEqual(self.later()['diagnostic'], 'read')

    def test_older_same_text_never_vouches_when_the_position_is_unreliable(self):
        self.transcript(self.user('hello', ago=3600), self.user('别的' * 200, ago=3500))
        for name in ('记录变短', '发送时还没有记录', '发送时取不到路径'):
            with self.subTest(name=name):
                self.r.clear()
                if name == '记录变短':
                    self.dispatch()
                    self.log.write_text(json.dumps(self.user('hello', ago=3600)) + '\n')
                else:
                    known = self.api.transcript_path.return_value
                    self.api.transcript_path.return_value = None
                    if name == '发送时取不到路径':
                        self.api.transcript_path.side_effect = OSError('herdr 没应答')
                    self.dispatch()
                    self.api.transcript_path.side_effect, self.api.transcript_path.return_value = None, known
                self.assertEqual(self.later()['diagnostic'], 'unknown')
                self.transcript(self.user('hello'))
                self.assertEqual(self.later()['diagnostic'], 'read' if name == '发送时还没有记录' else 'unknown')

    def test_queue_and_plain_message_share_one_strict_rule(self):
        """复审举的反例：排队那条路也得比全文、只认发出之后的。"""
        head = '同样的开头' * 60
        read = dict(reason='absorbed_mid_turn')
        for name, sent, records in (
                ('不同长文', head + '甲', [self.queue('enqueue', head + '乙', ago=-1), self.queue('remove', head + '乙', ago=-1, **read)]),
                ('发送前两秒的同文', 'hello', [self.queue('enqueue', ago=2), self.queue('remove', ago=-1, **read)])):
            with self.subTest(name=name):
                self.r.clear()
                self.log = None
                self.transcript(self.user('以前的', ago=9))
                self.dispatch(text=sent)
                self.transcript(*records)
                self.assertEqual(self.later()['diagnostic'], 'unknown')

    def test_old_queue_history_never_vouches_for_the_first_look(self):
        """发送时还没拿到记录、从头翻：旧的那次入队又读走，不能算这一条。"""
        self.api.transcript_path.return_value = None
        self.dispatch()
        self.transcript(self.queue('enqueue', ago=90), self.queue('remove', ago=80, reason='absorbed_mid_turn'))
        self.assertEqual(self.later()['diagnostic'], 'unknown')

    def test_waiting_message_pushed_far_back_by_screenshots_is_still_counted(self):
        self.transcript(self.queue('enqueue', ago=90), {'type': 'assistant', 'message': {'content': 'x' * (3 << 20)}})
        self.dispatch()
        self.transcript(self.queue('remove', reason='absorbed_mid_turn'))
        self.assertEqual(self.later()['diagnostic'], 'unknown')

    def test_two_pages_looking_at_once(self):
        """一个页面翻到一半，另一个先记了结果：不报错，也不拿旧结果盖掉「已读」。"""
        self.transcript(self.user('以前的'))
        self.dispatch()
        self.transcript(self.queue('enqueue'))
        real, row = self.r.proof.follow, self.r._records['request-00000001']
        for other in (dict(pos=None), dict(diagnostic='read')):
            with self.subTest(other=other):
                before = dict(row)

                def slow(*args):
                    row.update(other)
                    return real(*args)
                with patch.object(self.r.proof, 'follow', slow):
                    self.later()
                self.assertLessEqual(other.items(), row.items())
                row.update(before)

    def test_many_receipts_settled_together_are_written_once(self):
        self.transcript()
        for n in range(5):
            self.dispatch(f'request-0000000{n}', f'第 {n} 句')
        self.transcript(*[self.user(f'第 {n} 句') for n in range(5)])
        with patch.object(self.r.proof.safe_save, 'write') as write:
            self.later()
        self.assertEqual({r['diagnostic'] for r in self.r.snapshot(self.p)}, {'read'})
        self.assertEqual(write.call_count, 1)

    def test_first_message_of_a_new_session_is_found(self):
        self.api.transcript_path.return_value = None  # 还没有会话记录
        self.dispatch()
        self.transcript(self.user('hello'))
        self.assertEqual(self.later()['diagnostic'], 'read')

    def test_long_texts_and_files_are_compared_in_full(self):
        head, pdf = '同样的开头' * 60, '看下\n\n[附 1 个文件]\n/up/%s.pdf'
        for sent, other in ((head + '甲', head + '乙'), (pdf % 'a', pdf % 'b'), ('看下\n\n[附 2 个文件]\n/up/a.png\n/up/b.png', '[Image #1] 看下\n[附 1 个文件]'),
                            ('[附 1 个文件]\n/up/a.pdf', '[附 1 个文件]\n/up/b.pdf')):
            with self.subTest(sent=sent[-20:]):
                self.r.clear()
                self.log = None
                self.transcript()
                self.dispatch(text=sent)
                self.transcript(self.user(other))
                self.assertEqual(self.later()['diagnostic'], 'unknown')
                self.transcript(self.user(f'<pasted_content id="e7">\n{sent}\n</pasted_content id="e7">'))
                self.assertEqual(self.later()['diagnostic'], 'read')

    def picture(self, ago=0):
        return self.user([{'type': 'text', 'text': '[Image #1]\n[附 1 个文件]'}, {'type': 'image'}], ago)

    def test_picture_seen_right_after_sending_is_settled(self):
        """当天那条：图片 0.6 秒就进了会话，卡片却一直停在「结果未确认」。"""
        self.transcript()
        self.dispatch(text='[附 1 个文件]\n/up/a.png')
        self.transcript(self.picture())
        self.assertEqual(self.later()['diagnostic'], 'read')

    def test_picture_seen_much_later_is_not_taken_as_this_one(self):
        """会话记录里只剩 [Image #N]，看不出是哪张：隔久了的可能是别处贴的，不拿来作证。"""
        self.transcript()
        with patch.object(self.r.time, 'time', return_value=self.r.time.time() - 300):
            self.dispatch(text='[附 1 个文件]\n/up/a.png')
        self.transcript(self.picture())
        self.assertEqual(self.later()['diagnostic'], 'unknown')
        self.dispatch('request-00000002', '[附 1 个文件]\n/up/b.png')  # 几分钟后新发的一张进了队列，也不算旧的那张
        self.transcript(self.queue('enqueue', '[Image #1]\n[附 1 个文件]'), self.queue('dequeue'))
        self.later()
        self.assertEqual([r['diagnostic'] for r in self.r._records.values()], ['unknown', 'read'])

    def pictures(self, names, ago=0):
        """连着发几张图，编号接着往后排。"""
        with patch.object(self.r.time, 'time', return_value=self.r.time.time() - ago) if ago else nullcontext():
            for name in names:
                self.dispatch(f'request-{max((int(x[-8:]) for x in self.r._records), default=-1) + 1:08d}', f'[附 1 个文件]\n/up/{name}.png')

    def cards(self, wait=600, shown=()):
        """过了一阵页面拿到的 -> 每张图的卡片收不收；shown 是页面上看得见的空文字气泡。"""
        page = {'msgs': [{'html': f'<div class="me" data-id="{x}" data-send-key="{self.r.EMPTY_KEY}"></div>'} for x in shown]}
        with patch.object(self.r.time, 'time', return_value=self.r.time.time() + wait), patch.object(self.r, '_diagnose'):
            rows = self.r.augment(self.api, self.p, page, diagnose=True)['send_receipts']
        return [r['state'] == 'correlated' or r['diagnostic'] == 'read' and not r['ambiguous'] for r in rows]

    def test_new_picture_is_not_given_to_an_old_lost_one(self):
        """旧图没送到、几分钟后新图送到（页面上看得见）：只收新的那张。"""
        self.transcript()
        self.pictures('a', ago=300)
        self.pictures('b')
        self.transcript(self.picture())
        self.assertEqual([self.cards(wait, 'x') for wait in (1, 30, 600)], [[False, False], [False, True], [False, True]])

    def test_pictures_sent_together_are_settled_only_when_all_arrived(self):
        """连着发的几张分不清谁是谁：缺一张就都留着，到齐了一起收。排队的、直接写入的都一样，重启也一样。"""
        text = '[Image #1]\n[附 1 个文件]'
        ways = {'直接写入': lambda: [self.picture()], '排队出队': lambda: [self.queue('enqueue', text), self.queue('dequeue'), self.picture()],
                '中途读走': lambda: [self.queue('enqueue', text), self.queue('remove', text, reason='absorbed_mid_turn')]}
        for names in ('ab', 'abc'):
            for way, arrive in ways.items():
                with self.subTest(names=names, way=way):
                    self.r.clear()
                    self.transcript(self.user('以前的'))
                    self.pictures(names)
                    for n in range(1, len(names)):
                        self.transcript(*arrive())
                        self.assertEqual([self.cards(wait, 'xyz'[:n]) for wait in (1, 600)], [[False] * len(names)] * 2)
                        self.restart()
                    self.transcript(*arrive())
                    self.assertEqual(self.cards(), [True] * len(names))

    def test_clearing_one_picture_leaves_the_rest_to_the_user(self):
        """两张只到一张，用户清掉一张：不知道清的是不是没到的那张，另一张不自动收，清哪张、重启前后都一样。"""
        for cleared in (0, 1):
            with self.subTest(cleared=cleared):
                self.r.clear()
                self.transcript(self.user('以前的'))
                self.pictures('ab')
                self.transcript(self.picture())
                self.assertEqual(self.cards(1, 'x'), [False, False])
                self.assertEqual(self.r.dismiss(self.p, f'request-{cleared:08d}', self.r.identity(self.p))[0], 200)
                self.assertEqual([self.cards(wait, 'x') for wait in (1, 600)], [[False]] * 2)
                self.restart()
                self.assertEqual(self.cards(600, 'x'), [False])
                self.pictures('c', ago=-120)  # 之后另发的一张不受影响
                self.transcript(self.user([{'type': 'text', 'text': '[Image #2]\n[附 1 个文件]'}, {'type': 'image'}], ago=-125))
                self.assertEqual(self.cards(), [False, True])

    def test_expired_lost_picture_does_not_block_later_ones(self):
        """不翻记录的会话（Codex 等）只能看气泡：昨天没送到的那张过期了，今天这张照样认得出来。"""
        self.p['agent'] = 'codex'
        for ago, seen in ((3600, False), (self.r.TTL + 60, True)):
            self.r.clear()
            self.pictures('a', ago=ago)
            self.pictures('b')
            self.assertEqual(self.cards(1, 'x')[-1], seen)

    def test_repeated_or_unreadable_send_does_not_lend_its_picture_to_another(self):
        """A 连发两次、或发 A 时读不到会话：只送到一张时，页面上的气泡不能算到 B 头上。"""
        self.transcript()
        self.pictures('aab')
        self.transcript(self.picture())
        self.assertEqual([self.cards(wait, 'x')[2] for wait in (1, 600)], [False, False])
        self.r.clear()
        with patch.object(self.api, 'transcript_path', side_effect=OSError):
            self.pictures('a')
        self.pictures('b')
        self.transcript(self.picture())
        self.assertEqual([self.cards(wait, 'x') for wait in (1, 600)], [[False, False]] * 2)

    def test_same_picture_sent_twice_is_still_ambiguous(self):
        self.transcript()
        for n in '12':
            self.dispatch('request-0000000' + n, '[附 1 个文件]\n/up/a.png')
        self.assertEqual([r['ambiguous'] for r in self.r._records.values()], [True] * 2)

    def test_receipt_matched_in_another_window_is_settled_here_too(self):
        """手机上已经对上了，电脑这页没有那条气泡：也得能收掉。"""
        self.transcript()
        self.dispatch()
        self.transcript(self.user('hello'))
        self.r._records['request-00000001']['state'] = 'correlated'
        self.assertEqual(self.later()['diagnostic'], 'read')

    def test_same_text_again_after_the_first_was_read_is_not_ambiguous(self):
        self.transcript()
        self.dispatch()
        self.transcript(self.user('hello'))
        self.later()
        self.dispatch('request-00000002')
        self.assertFalse(self.r._records['request-00000002']['ambiguous'])

    def restart(self):
        self.r.clear()
        self.r._loaded = False

    def test_receipts_survive_a_restart_without_storing_the_text(self):
        self.transcript()
        self.r.dispatch(self.api, self.p, '机密原文', 'request-00000001', self.r.identity(self.p))
        self.assertNotIn('机密原文', self.r.proof.path().read_text())
        self.restart()
        self.transcript(self.user('机密原文'))
        self.assertEqual(self.later()['diagnostic'], 'read')
        self.api.send.reset_mock()
        code, *_ = self.r.dispatch(self.api, self.p, '机密原文', 'request-00000001', self.r.identity(self.p))
        self.assertEqual(code, 202)  # 重启后同一请求再来一次：照样不重复投递
        self.api.send.assert_not_called()

    def test_restart_in_the_middle_of_a_send_is_unknown(self):
        self.transcript()
        self.api.send.side_effect = SystemExit
        with self.assertRaises(SystemExit):
            self.dispatch()
        self.restart()
        self.assertEqual(self.r.snapshot(self.p)[0]['state'], 'unknown')

    def test_damaged_or_unwritable_store_never_blocks_sending(self):
        self.r.proof.path().write_text('{坏的')
        self.restart()
        with patch.object(self.r.proof.safe_save, 'write', side_effect=OSError(28, '磁盘满')):
            self.assertEqual(self.dispatch()[0], 202)
        self.assertEqual(self.r.snapshot(self.p)[0]['state'], 'delivered')

    def test_rows_missing_fields_are_dropped_and_good_ones_kept(self):
        self.transcript()
        self.dispatch()
        store = self.r.proof.path()
        good = json.loads(store.read_text())
        store.write_text(json.dumps([{'id': 'request-00000009', 'state': 'delivered'}, 'x', None, *[dict(good[0], id=f'request-0000001{n}', **bad) for n, bad in enumerate(
            (dict(at='昨天'), dict(claimed=[{}]), dict(match=3), dict(before=[1]), dict(line=None)))], *good]))
        self.restart()
        self.assertEqual([r['id'] for r in self.r.snapshot(self.p)], ['request-00000001'])
        self.assertEqual(self.dispatch('request-00000002')[0], 202)
        self.later()

    def test_proof_once_found_is_kept_across_a_restart(self):
        for records in ([self.user('hello')], [self.queue('enqueue'), self.queue('dequeue')]):
            with self.subTest(records=len(records)):
                self.r.clear()
                self.transcript()
                self.dispatch()
                self.transcript(*[dict(r, timestamp=self.stamp()) for r in records])
                self.later()
                self.restart()
                self.assertEqual(self.r.snapshot(self.p)[0]['diagnostic'], 'read')

    def test_dismissed_receipt_does_not_come_back_after_restart(self):
        self.transcript()
        self.dispatch()
        self.r.dismiss(self.p, 'request-00000001', self.r.identity(self.p))
        self.restart()
        self.assertEqual(self.r.snapshot(self.p), [])

    def test_preview_copy_never_touches_the_live_store(self):
        with patch.dict('os.environ', {'TOWER_PREVIEW': '1'}):
            self.dispatch()
        self.assertFalse(self.r.proof.path().exists())


if __name__ == '__main__':
    unittest.main()
