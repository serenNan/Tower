"""关闭会话：目标解析与身份重核（普通线 / 任务线 / 身份不明一律拒绝）。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'skills/central-hub/scripts'))
import tower_app.features.sessions.closeout.mirror_close_target as ct  # noqa: E402

PANE = 'w3J:pC1'
SID = '01a23795-8699-7082-b9b2-752f6b8373b0'
TERM = 'term_6603625c6e2b4f3'
ROW = {'id': 41, 'state': 'running', 'title': '#A 写点东西', 'created': '2026-09-07T19:15',
       'space': 'w3J', 'pane': PANE, 'session': SID}


def pane(**kw):
    got = {'id': PANE, 'name': '#A 写点东西', 'sid': SID, 'terminal_id': TERM, 'agent': 'claude', 'status': '空闲'}
    got.update(kw)
    return got


class SessionIdentityTest(unittest.TestCase):
    """herdr 报的会话身份必须先归一再比：pi 报文件路径、agy 根本不报。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.enterContext(tmp)
        self.tmp = Path(tmp.name)

    def test_pi_path_normalized_to_uuid(self):
        got = ct._pane_session({'agent': 'pi', 'agent_session': {'value': f'/a/b/{SID}.jsonl'}})
        self.assertEqual(got, SID)

    def test_plain_uuid_untouched(self):
        self.assertEqual(ct._pane_session({'agent': 'claude', 'agent_session': {'value': SID}}), SID)

    def test_agy_uses_pane_map(self):
        pane_map = self.tmp / 'agy.json'
        pane_map.write_text(json.dumps({'panes': {PANE: SID}}), encoding='utf-8')
        with mock.patch.dict('os.environ', {'TOWER_AGY_PANES': str(pane_map)}):
            got = ct._pane_session({'agent': 'agy', 'agent_session': {}, 'pane_id': PANE})
        self.assertEqual(got, SID)

    def test_agy_without_mapping_reports_nothing(self):
        with mock.patch.dict('os.environ', {'TOWER_AGY_PANES': str(self.tmp / 'absent.json'),
                                            'TOWER_TASKS_FILE': str(self.tmp / 'no-tasks.json')}):
            self.assertEqual(ct._pane_session({'agent': 'agy', 'agent_session': {}, 'pane_id': PANE}), '')

    def test_string_agent_session_legacy(self):
        self.assertEqual(ct._pane_session({'agent': 'claude', 'agent_session': 'plain-sid'}), 'plain-sid')


class TargetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.enterContext(tmp)
        self.tmp = Path(tmp.name)

    def target(self, p=None, rows=()):
        return ct.target(PANE, pane=pane() if p is None else p, rows=list(rows))

    def test_ordinary_session_is_directly_closable(self):
        got = self.target(rows=[])
        self.assertTrue(got['ok'])
        self.assertEqual(got['kind'], 'ordinary')
        self.assertEqual(got['sid'], SID)
        self.assertIn('聊天记录', got['note'])

    def test_task_session_becomes_request(self):
        got = self.target(rows=[ROW])
        self.assertTrue(got['ok'])
        self.assertEqual(got['kind'], 'task')
        self.assertEqual((got['task_id'], got['created']), ('41', '2026-09-07T19:15'))
        self.assertIn('上级复核', got['note'])
        self.assertIn('#A 写点东西', got['note'])

    def test_closed_row_does_not_make_it_task(self):
        self.assertEqual(self.target(rows=[dict(ROW, state='closed')])['kind'], 'ordinary')

    def test_unreadable_ledger_refuses_instead_of_ordinary(self):
        import tower_app.features.web.home.mirror_docs_index as dix
        missing = self.tmp / 'absent.json'
        with mock.patch.object(dix, 'tasks_path', return_value=missing):
            with self.assertRaises(OSError):
                ct.ledger_rows()  # 读不到就该抛，不许静默成空列表
            got = ct.target(PANE, pane=pane())
        self.assertFalse(got['ok'])
        self.assertIn('台账读不到', got['reason'])
        self.assertEqual(got['kind'], '')

    def test_malformed_ledger_refuses(self):
        import tower_app.features.web.home.mirror_docs_index as dix
        bad = self.tmp / 'bad.json'
        for body in ('{oops', '[]', '{"tasks": "x"}', '{"tasks": [1]}'):
            bad.write_text(body, encoding='utf-8')
            with mock.patch.object(dix, 'tasks_path', return_value=bad):
                got = ct.target(PANE, pane=pane())
            self.assertFalse(got['ok'], body)
            self.assertIn('台账读不到', got['reason'])

    def test_ledger_exceptions_all_become_refusal(self):
        real = ct.ledger_rows
        for exc in (OSError('missing'), ValueError('bad json'), TypeError('bad shape'), KeyError('tasks')):
            ct.ledger_rows = lambda e=exc: (_ for _ in ()).throw(e)
            try:
                got = ct.target(PANE, pane=pane())  # 不注入 rows：必须真的去读台账
            finally:
                ct.ledger_rows = real
            self.assertFalse(got['ok'], exc)
            self.assertIn('台账读不到', got['reason'])

    def test_two_rows_on_same_pane_refuse(self):
        got = self.target(rows=[ROW, dict(ROW, id=42)])
        self.assertFalse(got['ok'])
        self.assertIn('身份不唯一', got['reason'])

    def test_missing_session_id_refuses(self):
        self.assertIn('会话 ID', self.target(p=pane(sid=''), rows=[])['reason'])

    def test_resident_hubs_refuse(self):
        for name in ('工作总管', '个人总管', '总管', '部署台'):
            got = self.target(p=pane(name=name), rows=[])
            self.assertFalse(got['ok'], name)
            self.assertIn('常驻', got['reason'])

    def test_resident_with_overlaid_title_refuses(self):
        self.assertFalse(self.target(p=pane(raw_name='工作总管'), rows=[])['ok'])

    def test_desktop_readonly_refuses(self):
        got = self.target(p=pane(source='desktop'), rows=[])
        self.assertFalse(got['ok'])
        self.assertIn('桌面', got['reason'])

    def test_unknown_pane_refuses(self):
        got = ct.target(PANE, pane={}, rows=[])
        self.assertFalse(got['ok'])
        self.assertIn('不在了', got['reason'])

    def test_task_row_without_created_refuses(self):
        got = self.target(rows=[dict(ROW, created='')])
        self.assertFalse(got['ok'])
        self.assertIn('身份不可复核', got['reason'])

    def test_anchor_pane_and_identity_conflicts(self):
        anchored = dict(ROW)
        anchored.pop('pane')
        anchored['anchor'] = {'pane': PANE, 'session': SID, 'terminal': TERM}
        self.assertEqual(self.target(rows=[anchored])['kind'], 'task')  # 只登记 anchor 也认
        for key, bad in (('session', 'x' * 36), ('session', 'other-sid'), ('terminal', 'term-other')):
            row = dict(ROW, anchor={key: bad})
            got = self.target(rows=[row])
            self.assertFalse(got['ok'], key)
            self.assertIn('不一致', got['reason'])

    def test_anchor_without_conflict_passes(self):
        self.assertEqual(self.target(rows=[dict(ROW, anchor={'terminal': TERM})])['kind'], 'task')

    def test_get_uses_live_snapshot_not_cached(self):
        calls = []
        real = ct._snapshot
        ct._snapshot = lambda: calls.append(1) or [('TEMP', [pane()])]
        try:
            with mock.patch.object(ct, 'ledger_rows', return_value=[]):  # 别读本机真实台账
                got = ct.target(PANE)
        finally:
            ct._snapshot = real
        self.assertTrue(got['ok'])
        self.assertEqual(len(calls), 1)


if __name__ == '__main__':
    unittest.main()
