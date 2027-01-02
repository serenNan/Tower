"""pane 列表证据：必须按工作区显式查，空/残缺/故障都不算已关闭。"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tower_plugins.parking.park_handover as ph
import tower_plugins.parking.park_proof as pp
import tower_plugins.parking.park_record as rec
from park_proof_fixture import AWAITING, SNAP, Base, asst, done, launch
from park_handover_fixture import RECORD, task, turn
from tower_app import tasks
from tower_plugins.hub.ledger import tasks_park

class PaneGoneTest(unittest.TestCase):
    """主审反例：pane list 必须显式指定 workspace 且结果完整可信；空/残缺/故障都不等于已关闭。"""

    def run_list(self, panes, rc=0, ws_rc=0, workspaces=('w1', 'w2')):
        def run(cmd, **kw):
            if cmd[1:3] == ['workspace', 'list']:
                if ws_rc:
                    return subprocess.CompletedProcess(cmd, ws_rc, '', 'boom')
                return subprocess.CompletedProcess(cmd, 0, json.dumps({'result': {'workspaces': [
                    {'workspace_id': w} for w in workspaces]}}), '')
            ws = cmd[cmd.index('--workspace') + 1] if '--workspace' in cmd else None
            if ws is not None and ws not in workspaces:
                return subprocess.CompletedProcess(cmd, 1, json.dumps(
                    {'error': {'code': 'workspace_not_found'}}), '')
            if rc:
                return subprocess.CompletedProcess(cmd, rc, '', 'boom')
            return subprocess.CompletedProcess(cmd, 0, json.dumps({'result': {'panes': panes}}), '')
        return mock.patch.object(pp.subprocess, 'run', side_effect=run)

    def test_lists_the_panes_workspace_explicitly(self):
        seen = []

        def run(cmd, **kw):
            seen.append(list(cmd))
            if cmd[1:3] == ['workspace', 'list']:
                return subprocess.CompletedProcess(cmd, 0, json.dumps(
                    {'result': {'workspaces': [{'workspace_id': 'w1'}]}}), '')
            return subprocess.CompletedProcess(cmd, 0, json.dumps(
                {'result': {'panes': [{'pane_id': 'w1:p2', 'workspace_id': 'w1'}]}}), '')
        with mock.patch.object(pp.subprocess, 'run', side_effect=run):
            gone, why = pp.pane_gone('w1:p1')
        self.assertTrue(gone, why)
        self.assertIn(['pane', 'list', '--workspace', 'w1'],
                      [c[1:] for c in seen if 'pane' in c])

    def test_pane_still_listed_is_not_gone(self):
        with self.run_list([{'pane_id': 'w1:p1', 'workspace_id': 'w1'}]):
            self.assertFalse(pp.pane_gone('w1:p1')[0])

    def test_empty_or_truncated_list_is_not_gone(self):
        for panes in ([], None, [{'workspace_id': 'w1'}], 'nope'):
            with self.subTest(panes=panes):
                with self.run_list(panes):
                    gone, why = pp.pane_gone('w1:p1')
                    self.assertFalse(gone)
                    self.assertIn('不能确认', why)

    def test_list_of_another_workspace_is_not_trusted(self):
        with self.run_list([{'pane_id': 'w2:p1', 'workspace_id': 'w2'}]):
            self.assertFalse(pp.pane_gone('w1:p1')[0])

    def test_herdr_failure_is_not_gone(self):
        with self.run_list([{'pane_id': 'w1:p2', 'workspace_id': 'w1'}], rc=1):
            gone, why = pp.pane_gone('w1:p1')
        self.assertFalse(gone)
        self.assertIn('herdr', why)

    def test_vanished_workspace_counts_as_gone_only_with_intact_workspace_list(self):
        with self.run_list([], workspaces=('w2',)):
            self.assertTrue(pp.pane_gone('w1:p1')[0])
        with self.run_list([], ws_rc=1, workspaces=('w2',)):
            self.assertFalse(pp.pane_gone('w1:p1')[0])


if __name__ == '__main__':
    unittest.main()
