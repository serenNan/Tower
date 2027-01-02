"""桌面 Codex 只读发现：不把历史、空白线程或失败查询冒充在跑会话。"""
import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.ai_codex.desktop as desktop

SID = '01a17113-8da2-7ad3-861e-48583aac7e56'
CHILD = '01a1711f-eb9e-7db0-b5d6-4cbe6245721c'


def thread(sid=SID, **kw):
    return dict(id=sid, name='我的 Codex', cwd='/tmp/Tower', source='vscode',
                path=f'/tmp/rollout-{sid}.jsonl', status={'type': 'active'}, **kw)


class DesktopTests(unittest.TestCase):
    def test_loaded_snapshot_only_and_blank_filtered(self):
        with mock.patch.object(desktop.rpc, 'loaded', return_value=[thread(), dict(id=CHILD, path=None)]):
            with mock.patch.object(desktop, '_CACHE', {}):
                got = desktop.discover()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]['id'], 'codex:' + SID)
        self.assertEqual(got[0]['status'], '在跑')
        self.assertTrue(got[0]['readonly'])
        self.assertEqual(got[0]['sid'], SID)

    def test_short_cache_and_returned_snapshot_isolated(self):
        with mock.patch.object(desktop.rpc, 'loaded', return_value=[thread()]) as read:
            with mock.patch.object(desktop, '_CACHE', {}), mock.patch.object(desktop.time, 'monotonic', return_value=10):
                a = desktop.discover()
                a[0]['name'] = 'changed'
                self.assertEqual(desktop.discover()[0]['name'], '我的 Codex')
                self.assertEqual(read.call_count, 1)
                with mock.patch.object(desktop.time, 'monotonic', return_value=20):
                    desktop.discover()
                self.assertEqual(read.call_count, 2)

    def test_failure_is_empty_and_never_reuses_stale_working(self):
        with mock.patch.object(desktop.rpc, 'loaded', side_effect=[[thread()], None]):
            with mock.patch.object(desktop, '_CACHE', {}), mock.patch.object(desktop.time, 'monotonic', return_value=10):
                self.assertEqual(len(desktop.discover()), 1)
                with mock.patch.object(desktop.time, 'monotonic', return_value=20):
                    self.assertEqual(desktop.discover(), [])

    def test_status_parent_and_source_are_retained(self):
        raw = thread(CHILD, parentThreadId=SID, agentNickname='Planck')
        raw['name'] = None
        raw['source'] = {'subAgent': {'thread_spawn': {'parent_thread_id': SID}}}
        raw['status'] = {'type': 'active', 'activeFlags': ['waitingOnApproval']}
        child = desktop.convert(raw)
        self.assertEqual(child['parent_thread_id'], SID)
        self.assertEqual(child['status'], '等确认')
        self.assertIn('Planck', child['name'])

    def test_malformed_flags_and_parent_fields_do_not_break_discovery(self):
        raw = thread(parentThreadId=['not-a-parent'])
        raw['status']['activeFlags'] = [{}]
        raw['source'] = {'subAgent': {'thread_spawn': ['broken']}}
        child = desktop.convert(raw)
        self.assertIsNone(child['parent_thread_id'])
        self.assertEqual(child['status'], '在跑')

    def test_merge_deduplicates_herdr_and_copies_parent_evidence(self):
        p = dict(pane_id='w1:p1', workspace_id='w1', agent='codex',
                 agent_session={'value': SID}, cwd='/tmp/Tower')
        panes = [p]
        groups = [('Tower', [dict(id='w1:p1', sid=SID, agent='codex', name='CLI')])]
        t = desktop.convert(thread(parentThreadId=CHILD))
        with mock.patch.object(desktop, 'discover', return_value=[t]):
            desktop.merge(panes, groups)
        self.assertEqual(len(panes), 1)
        self.assertEqual(len(groups[0][1]), 1)
        self.assertEqual(panes[0]['parent_thread_id'], CHILD)
        self.assertFalse(groups[0][1][0].get('readonly'))

    def test_merge_places_desktop_with_project_without_inventing_ownership(self):
        panes = [dict(pane_id='w1:p1', workspace_id='w1', cwd='/tmp/Tower', agent='claude')]
        groups = [('Tower', [dict(id='w1:p1', name='Claude', agent='claude')])]
        raw = copy.deepcopy(panes)
        with mock.patch.object(desktop, 'discover', return_value=[desktop.convert(thread())]):
            desktop.merge(panes, groups)
        self.assertEqual(groups[0][1][1]['id'], 'codex:' + SID)
        self.assertEqual(panes[1]['workspace_id'], 'w1')
        self.assertFalse(panes[1].get('parent_thread_id'))
        self.assertEqual(panes[0], raw[0])


    def _merge_with(self, origin, panes=None):
        d = desktop.convert(thread())
        d['originator'] = origin
        groups = [('Tower', [])]
        panes = panes or []
        with mock.patch.object(desktop, 'discover', return_value=[d]):
            desktop.merge(panes, groups)
        return panes, groups

    def test_terminal_thread_without_pane_is_hidden(self):
        panes, groups = self._merge_with('codex-tui')
        self.assertEqual(panes, [])
        self.assertEqual(groups[0][1], [])

    def test_terminal_thread_with_pane_is_kept(self):
        p = dict(pane_id='w1:p1', workspace_id='w1', agent='codex', agent_session={'value': SID}, cwd='/x')
        panes, _ = self._merge_with('codex-tui', [p])
        self.assertEqual(len(panes), 1)

    def test_app_thread_and_unknown_origin_are_shown(self):
        for o in ('Codex Desktop', None):
            panes, groups = self._merge_with(o)
            self.assertEqual(len(panes), 1, o)

    def test_children_of_hidden_terminal_thread_hidden_others_kept(self):
        a = desktop.convert(thread())
        a['originator'] = 'codex-tui'
        c = desktop.convert(thread(CHILD, parentThreadId=SID))
        c['originator'] = 'codex-tui'
        groups = [('Tower', [])]
        panes = []
        with mock.patch.object(desktop, 'discover', return_value=[a, c]):
            desktop.merge(panes, groups)
        self.assertEqual(panes, [])

    def test_origin_reads_first_line_once_and_does_not_cache_failure(self):
        import json, tempfile
        with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False) as f:
            f.write(json.dumps({'payload': {'originator': 'codex-tui'}}) + '\n')
        with mock.patch.object(desktop, '_ORIGIN', {}):
            self.assertEqual(desktop.origin(f.name), 'codex-tui')
            Path(f.name).unlink()
            self.assertEqual(desktop.origin(f.name), 'codex-tui')
            self.assertIsNone(desktop.origin('/nonexistent/x.jsonl'))
            self.assertNotIn('/nonexistent/x.jsonl', desktop._ORIGIN)


if __name__ == '__main__':
    unittest.main()
