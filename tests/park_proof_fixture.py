"""正常关窗停放取证测试的共用夹具：假 live pane、假记录、采证据的入口。"""
import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tower_plugins.parking.park_proof as pp
from park_handover_fixture import task

AWAITING = 'AWAITING:\n1. 你拍：方案 C 行不行'
SNAP = {'head': 'abc1234', 'dirty': 0, 'unmerged': 0}


def asst(text=AWAITING):
    return {'type': 'assistant', 'timestamp': '2026-11-12T03:00:00.000Z',
            'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}}


def launch(tid='tu1', text='Async agent launched successfully. (internal metadata)'):
    return {'type': 'user', 'message': {'role': 'user',
                                        'content': [{'type': 'tool_result', 'tool_use_id': tid, 'content': text}]}}


def done(tid='tu1', bg='tu1'):
    return {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': (
        '<task-notification>\n<task-id>' + bg + '</task-id>\n<tool-use-id>' + tid +
        '</tool-use-id>\n<status>completed</status></task-notification>')}]}}


class Base(unittest.TestCase):
    PANE = {'pane_id': 'w1:p1', 'workspace_id': 'w1', 'terminal_id': 'term_abc', 'cwd': '/repo/wt',
            'agent': 'claude', 'agent_session': {'value': 'sess-0001-abcd'}, 'agent_status': 'idle'}

    def setUp(self):
        self.d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.d / 'sess-0001-abcd.jsonl'
        self.write_log(asst())
        self.record = {'session_id': 'sess-0001-abcd', 'transcript': str(self.log)}
        self.parked = {'session': 'sess-0001-abcd', 'runtime': 'claude', 'cwd': '/repo/wt',
                       'old_pane': 'w1:p1', 'terminal': 'term_abc'}

    def write_log(self, *rows):
        self.log.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')

    def live(self, herdr=None, **over):
        """临时换掉采集时的 live 实况；herdr=False 表示 herdr 不可用。"""
        self.live_state = None if herdr is False else over
        self.addCleanup(setattr, self, 'live_state', {})
        return contextlib.nullcontext()

    def collect(self, **over):
        """采一份证据。self.live_state 是 herdr 实况（None＝采集时 herdr 不可用）。"""
        parked = dict(self.parked, **over)
        state = getattr(self, 'live_state', {})
        panes = None if state is None else [dict(self.PANE, **(state or {}))]
        with mock.patch.object(pp, 'pane_live', return_value=(panes, '' if panes else 'herdr 不可用')), \
                mock.patch.object(pp, 'record_for', return_value=self.record):
            return pp.collect(parked, snap=SNAP, status='idle', now=1_800_000_000.0)

    def task(self, proof=None, **parked):
        p = dict(self.parked, at='2026-11-12T04:00')
        p.update({'proof': proof} if proof is not None else {})
        p.update(parked)
        if p.get('close') == 'closed' and 'closed_at' not in parked:
            p['closed_at'] = '2026-11-12T04:01'  # 关窗回执本身也是证据的一部分
        return task(parked=p)
