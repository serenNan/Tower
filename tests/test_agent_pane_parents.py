"""pane 登记服务契约：所有身份/SQLite 写入均为 TEMP fixture。"""
import itertools
import json
import tempfile
import unittest
from pathlib import Path

from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tests.test_agent_messages_parent import FakeTransport


def pane(pid, sid=None, runtime='codex'):
    return dict(pane=pid, session_id=sid, runtime=runtime, name=pid, status='idle',
                terminal_id='term-' + pid, workspace_id='w', tab_id='t')


class PaneParentServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(self.tmp) / 'messages.sqlite3')
        self.rows = [pane('p', 'parent', 'claude'), pane('c'), pane('o', 'other'), pane('g', 'leader')]
        self.transport = FakeTransport(self.rows)

    def svc(self, sid='parent'):
        return MessageService(sid, self.store, self.transport)

    def test_nine_runtimes_and_pending_identity(self):
        for parent, child in itertools.product(('claude', 'codex', 'opencode'), repeat=2):
            with self.subTest(parent=parent, child=child):
                self.rows[0]['runtime'], self.rows[1]['runtime'] = parent, child
                # 每组合独立 TEMP 数据库，不转移已绑定SID的runtime。
                self.store = Store(Path(self.tmp) / (parent+'-'+child+'.sqlite3'))
                row = self.svc().set_pane_parent('c')
                self.assertEqual((row['child_pane'], row['parent_session']), ('c', 'parent'))
                self.assertEqual(len(self.store.pane_parents()), 1)

    def test_bound_caller_and_read_clear_permissions(self):
        self.svc().set_pane_parent('c')
        for action in ('get_pane_parent', 'clear_pane_parent'):
            with self.subTest(action=action), self.assertRaises(PermissionError):
                getattr(self.svc('other'), action)('c')
        for sid in (None, 'unknown'):
            with self.subTest(sid=sid), self.assertRaises(PermissionError):
                self.svc(sid).set_pane_parent('c')
        with self.assertRaises(ValueError):
            self.svc().set_pane_parent('missing')
        with self.assertRaises(ValueError):
            self.svc().set_pane_parent('c', 'missing')
        self.assertTrue(self.svc().clear_pane_parent('c'))

    def test_explicit_ancestor_can_register_but_peer_cannot(self):
        self.svc().set_parent('leader')
        self.svc('leader').set_pane_parent('c', 'parent')
        with self.assertRaises(PermissionError):
            self.svc('other').set_pane_parent('c', 'parent')
        self.assertIsNotNone(self.svc('leader').get_pane_parent('c'))

    def test_idempotency_conflict_and_cross_source_cycle(self):
        self.rows[1]['session_id'] = 'child'
        first = self.svc().set_pane_parent('c')
        self.assertEqual(first, self.svc().set_pane_parent('c'))
        with self.assertRaises(ValueError):
            self.svc('other').set_pane_parent('c')
        with self.assertRaises(ValueError):
            self.svc().set_parent('child')
        self.assertEqual(len(self.store.pane_parents()), 1)

    def test_lifecycle_invalid_persists_and_pending_sid_does_not_upgrade(self):
        self.svc().set_pane_parent('c')
        self.rows[1]['session_id'] = 'later'
        got = self.svc().get_pane_parent('c')
        self.assertFalse(got['invalid_reason'])
        self.assertEqual(json.loads(got['child_anchor'])['session_id'], 'later')
        self.assertEqual(self.store.parents(), [])
        self.assertEqual(self.svc().set_pane_parent('c')['child_pane'], 'c')
        self.rows[1]['terminal_id'] = 'replacement'
        self.assertTrue(self.svc().get_pane_parent('c')['invalid_reason'])
        self.rows[1]['terminal_id'] = 'term-c'
        self.assertTrue(self.svc().get_pane_parent('c')['invalid_reason'])
        with self.assertRaises(ValueError):
            self.svc().set_pane_parent('c')
        self.svc().clear_pane_parent('c')
        self.assertFalse(self.svc().set_pane_parent('c')['invalid_reason'])

    def test_parent_exit_tab_move_and_anchor_requirements(self):
        for key, value in (('tab_id', 'other'), ('terminal_id', ''), ('workspace_id', 'x')):
            with self.subTest(key=key), self.assertRaises(ValueError):
                saved = self.rows[1][key]
                try:
                    self.rows[1][key] = value
                    self.svc().set_pane_parent('c')
                finally:
                    self.rows[1][key] = saved
        self.svc().set_pane_parent('c')
        self.rows[0]['session_id'] = 'restarted'
        # 原登记者仍在线且不是已绑定旧父SID时，不能继续操作。
        with self.assertRaises(PermissionError):
            self.svc().get_pane_parent('c')
        self.assertTrue(self.store.pane_parents()[0]['invalid_reason'])

    def test_discovery_is_minimal_and_includes_pending(self):
        self.rows[1].update(cwd='/private/raw', transcript='secret')
        rows = self.svc().list_panes()
        child = next(r for r in rows if r['pane'] == 'c')
        self.assertIsNone(child['session_id'])
        self.assertNotIn('cwd', child)
        self.assertNotIn('transcript', child)
        self.assertEqual(child['terminal_id'], 'term-c')

    def test_former_ancestor_registrar_can_clear_but_not_read(self):
        self.svc().set_parent('leader')
        self.svc('leader').set_pane_parent('c', 'parent')
        self.assertIsNotNone(self.svc('leader').get_pane_parent('c'))
        self.svc().clear_parent()
        self.svc().set_parent('other')
        with self.assertRaises(PermissionError):
            self.svc('leader').get_pane_parent('c')
        self.assertIsNotNone(self.svc().get_pane_parent('c'))
        self.assertIsNotNone(self.svc('other').get_pane_parent('c'))
        self.assertTrue(self.svc('leader').clear_pane_parent('c'))
