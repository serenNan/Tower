"""显式 pane 图：TEMP 登记；不回填原先四个已 GONE 子项。"""
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.chat.mirror_parent as parent
import tower_app.features.web.home.mirror_list as mirror_list
from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tests.test_agent_messages_parent import FakeTransport
from tests.test_agent_pane_parents import pane


def shown(row, hub='work'):
    return dict(id=row['pane'], sid=row['session_id'], agent=row['runtime'], name=row['name'],
                status='空闲', color='#888', hub=hub,
                **{k: row[k] for k in ('terminal_id', 'workspace_id', 'tab_id')})


class PaneGraphTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / 'messages.sqlite3'
        self.enterContext(mock.patch.dict(os.environ, TOWER_AGENT_MESSAGES_DB=str(self.path)))
        self.store = Store(self.path)
        self.peers = [pane('p', 'parent', 'opencode'), pane('c'), pane('o', 'other', 'claude')]
        self.transport = FakeTransport(self.peers)
        parent.clear_cache()

    def svc(self, sid='parent'):
        return MessageService(sid, self.store, self.transport)

    def groups(self):
        return [('fixture', [shown(p) for p in self.peers])]

    def apply(self, groups=None):
        groups = groups or self.groups()
        return parent.link(lambda *args: set(), self.peers, groups)[0][1]

    def test_pending_child_and_sid_arrival_keep_pane_identity(self):
        self.svc().set_pane_parent('c')
        rows = self.apply()
        self.assertEqual(rows[1].get('owner'), 'p')
        self.assertEqual(rows[0]['subs'][0]['id'], 'c')
        self.assertIsNone(rows[0]['subs'][0]['sid'])
        self.peers[1]['session_id'] = 'later'
        self.assertEqual(self.apply()[1].get('owner'), 'p')
        self.assertEqual(self.store.parents(), [])

    def test_invalid_pane_edge_blocks_proof_and_does_not_resume(self):
        self.svc().set_pane_parent('c')
        self.peers[1]['terminal_id'] = 'replacement'
        groups = self.groups()
        groups[0][1][2]['codex'] = [dict(groups[0][1][1])]
        groups[0][1][1]['owner'] = 'o'
        rows = self.apply(groups)
        self.assertNotIn('owner', rows[1])
        self.assertTrue(rows[1].get('parent_invalid'))
        self.assertFalse(rows[2].get('codex'))
        self.peers[1]['terminal_id'] = 'term-c'
        self.assertNotIn('owner', self.apply()[1])

    def test_sid_priority_over_pane_and_proof(self):
        self.peers[1]['session_id'] = 'child'
        self.svc().set_pane_parent('c')
        self.svc('child').set_parent('other')
        parent.clear_cache()
        rows = self.apply()
        self.assertEqual(rows[1].get('owner'), 'o')
        self.assertFalse(rows[0].get('subs'))
        self.assertEqual(rows[2]['subs'][0]['sid'], 'child')

    def test_multilevel_hub_and_nesting(self):
        self.peers[1]['session_id'] = 'child'
        self.svc().set_pane_parent('c')
        self.peers.append(pane('g', None, 'claude'))
        self.svc('child').set_pane_parent('g')
        groups = self.groups(); groups[0][1][0]['hub'] = 'personal'
        parent.link(lambda *args: set(), self.peers, groups)
        parent.inherit_hubs(groups)
        self.assertEqual([p['hub'] for p in groups[0][1] if p['id'] in ('c', 'g')], ['personal']*2)
        ordered = mirror_list._nest([groups[0][1][0], groups[0][1][1], groups[0][1][3]])
        self.assertEqual([p['id'] for p in ordered], ['p', 'c', 'g'])

    def test_parent_exit_or_tab_move_blocks_fallback(self):
        self.svc().set_pane_parent('c')
        for key in ('tab_id', 'workspace_id', 'terminal_id'):
            with self.subTest(key=key):
                groups = self.groups(); groups[0][1][0][key] = 'changed'
                self.assertNotIn('owner', self.apply(groups)[1])


class NoProofTest(unittest.TestCase):
    def test_same_tab_without_proof_stays_independent(self):
        import tower_app.features.sessions.runtimes.mirror_codex as mirror_codex
        panes = [dict(pane_id='p', agent='claude', workspace_id='w', tab_id='t'),
                 dict(pane_id='c', agent='codex', workspace_id='w', tab_id='t')]
        groups = [('fixture', [dict(id='p', sid='p', agent='claude'), dict(id='c', sid=None, agent='codex')])]
        with mock.patch.object(mirror_codex, '_ownership', return_value=((None,), frozenset())):
            mirror_codex.attach(panes, groups)
        self.assertNotIn('owner', groups[0][1][1])
