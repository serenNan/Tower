"""发送确认 key 口径：发送端的带附件行与气泡端的附件标记必须归一到同一把 key。"""
import importlib
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))


class MatchKeyTest(unittest.TestCase):
    def setUp(self):
        self.r = importlib.import_module('tower_app.features.web.chat.mirror_send_receipts')
        self.mask = importlib.import_module('tower_app.features.web.core.mirror_mask')
        self.r.clear()
        self.p = dict(id='w1:p2', sid='sid-test', terminal_id='term-1', agent='claude')
        self.api = Mock()
        self.api.transcript_path.return_value = 'fixture-path'
        self.api._messages.return_value = [('me', '', 'old', 'ts', [], None, {'id': 'old'})]
        self.api.send.return_value = (202, 'ok')

    def key(self, text):
        return self.r.match_key(text)

    def test_attachment_line_sent_side_matches_bubble_marker(self):
        sent = '那现在重新完善下规则的拆分,\n\n[附 1 个文件]\n/Users/x/uploads/181559-粘贴-181557.jpg'
        bubble = '[Image #6]那现在重新完善下规则的拆分,\n[附 1 个文件]'
        self.assertEqual(self.key(sent), self.key(bubble))

    def test_image_marker_prefix_ignored(self):
        self.assertEqual(self.key('[Image #6]你好'), self.key('你好'))

    def test_long_text_truncation_same_on_both_sides(self):
        body = 'x' * 400
        self.assertEqual(self.key(body + '\n\n[附 1 个文件]\n/tmp/a.png'), self.key('[Image #1]' + body))
        self.assertNotEqual(self.key('x' * 100 + 'a' + 'y' * 300), self.key('x' * 100 + 'b' + 'y' * 300))

    def test_bubble_and_reserve_use_same_key(self):
        sent = '带附件正文\n\n[附 1 个文件]\n/tmp/a.png'
        self.r.dispatch(self.api, self.p, sent, 'request-00000001', self.r.identity(self.p))
        row = self.r.snapshot(self.p)[0]
        bubble = '[Image #3]带附件正文\n[附 1 个文件]'
        self.assertEqual(row['key'], self.r.match_key(bubble))
        if row['before'] is not None:
            html = '<div class="b me" data-id="new" data-send-key="' + row['key'] + '"></div>'
            self.r.observe(self.p, {'msgs': [{'html': html}]})
            self.assertEqual(self.r.snapshot(self.p)[0]['state'], 'correlated')

    def test_attachment_literal_inside_body_is_kept(self):
        t = '解释一下[附 1 个文件]这个标记\n第二行正文\n\n[附 1 个文件]\n/a.png'
        self.assertEqual(self.r.ATTACH_TAIL.sub('', t), '解释一下[附 1 个文件]这个标记\n第二行正文\n')

    def test_trailing_attachment_literal_without_file_is_kept(self):
        self.assertEqual(self.r.ATTACH_TAIL.sub('', '结尾写着[附 2 个文件]'), '结尾写着[附 2 个文件]')

    def test_attachment_only_does_not_collapse_different_texts(self):
        a = '第一条\n\n[附 1 个文件]\n/tmp/a.png'
        b = '第二条\n\n[附 1 个文件]\n/tmp/b.png'
        self.assertNotEqual(self.key(a), self.key(b))


if __name__ == '__main__':
    unittest.main()
