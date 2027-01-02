"""恢复时发交接提示必须确认真的提交了：文字进输入框但回车被吞，要补按 Enter，绝不重发正文。

真事故（12-10 14:49，park 8467b13f）：resume 把「你在接手一条停放的线…PARK-ACK …」打进新窗口后
没提交，字留在输入框，新会话没读交接、不回 ACK，作业卡在 awaiting_ack，只能人工按回车再 accept。
根因是这一步只调一次 herdr 提交、从不读回确认；而 open_line 的派发早就有「停在输入框补按 Enter」的兜底。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/central-hub/scripts'))
sys.path.insert(0, str(ROOT))

import tower_app.features.sessions.session_panes as panes
from tests.park_fake_herdr import FakeHerdrScript

TEXT = '你在接手一条停放的线（原 #1，现 #2）。\n先读 handover.md 这份交接。\nPARK-ACK rgen-x:abc:def'


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.tmp / 'herdr.json'
        (self.tmp / 'rec.jsonl').write_text('', encoding='utf-8')
        self.state.write_text(json.dumps({
            'panes': [{'pane_id': 'w3J:pNEW1', 'tab_id': 'tab1', 'agent': 'claude',
                       'agent_name': 'parking-abc123', 'cwd': str(self.tmp),
                       'agent_session': {'value': 'sess-new.jsonl'}, 'terminal_id': 't1'}],
            'transcript': str(self.tmp / 'rec.jsonl')}), encoding='utf-8')
        self.herdr = FakeHerdrScript(self.tmp / 'herdr', self.state)
        self.enterContext(_env(HERDR_BIN_PATH=str(self.herdr.path),
                               FAKE_HERDR_STATE=str(self.state)))
        # 轮询间隔是真等待：测试里掐掉，只验「补几次、有没有重发正文」这些真行为
        self.enterContext(mock.patch.object(panes.time, 'sleep'))

    def need(self, **kw):
        data = json.loads(self.state.read_text(encoding='utf-8'))
        data.update(kw)
        self.state.write_text(json.dumps(data), encoding='utf-8')

    def reads(self):
        return json.loads(self.state.read_text(encoding='utf-8'))


def _env(**kw):
    class _Ctx:
        def __enter__(self):
            self.old = {k: os.environ.get(k) for k in kw}
            os.environ.update(kw)
            return self

        def __exit__(self, *exc):
            for k, v in self.old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    return _Ctx()


class PromptSubmitTest(_Base):
    def test_submitted_on_first_try_sends_no_extra_enter(self):
        panes.prompt('w3J:pNEW1', TEXT)
        self.assertEqual(self.herdr.keys(), [])
        self.assertEqual(len(self.herdr.prompts()), 1)

    def test_enter_swallowed_once_gets_one_more_enter_not_resent_text(self):
        self.need(prompt_enters_needed=1)
        panes.prompt('w3J:pNEW1', TEXT)
        self.assertEqual([k[1:] for k in self.herdr.keys()], [['Enter']])
        self.assertEqual(len(self.herdr.prompts()), 1, '只补回车，正文绝不重发')
        self.assertEqual(self.reads()['agent_status'], 'working', '补回车后必须确认已提交')

    def test_enter_swallowed_beyond_limit_is_refused_with_pane_kept(self):
        self.need(prompt_enters_needed=9)
        with self.assertRaises(panes.Refused) as cm:
            panes.prompt('w3J:pNEW1', TEXT)
        self.assertIn('Enter', str(cm.exception))
        self.assertIn('没提交', str(cm.exception))
        self.assertEqual(len(self.herdr.prompts()), 1, '正文只发一次')
        self.assertLessEqual(len(self.herdr.keys()), 3, '补回车有上限，不无限重试')

    def test_folded_paste_placeholder_still_gets_enter(self):
        """多行交接提示在输入框里只显示粘贴占位（真事故就这种），不能当成「别人的字」而不救。"""
        self.need(prompt_enters_needed=1, folded=True)
        panes.prompt('w3J:pNEW1', TEXT)
        self.assertEqual([k[1:] for k in self.herdr.keys()], [['Enter']])
        self.assertEqual(len(self.herdr.prompts()), 1)
        self.assertEqual(self.reads()['agent_status'], 'working')

    def test_unreadable_screen_never_presses_keys(self):
        """读屏失败时宁可放弃、等人工，也绝不盲按回车。"""
        self.need(prompt_enters_needed=1, screen_fail=True)
        panes.prompt('w3J:pNEW1', TEXT)
        self.assertEqual(self.herdr.keys(), [])
        self.assertEqual(len(self.herdr.prompts()), 1)


class SessionLateTest(_Base):
    def test_session_id_appears_a_few_polls_later(self):
        self.need(session_delay=2)
        self.assertEqual(panes.session_of('w3J:pNEW1'), 'sess-new')

    def test_never_reported_session_still_refuses(self):
        self.need(session_delay=999)
        with self.assertRaises(panes.Refused) as cm:
            panes.session_of('w3J:pNEW1')
        self.assertIn('会话身份', str(cm.exception))


if __name__ == '__main__':
    unittest.main()
