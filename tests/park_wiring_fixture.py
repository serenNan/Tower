"""生产装配链测试的公共装配：真台账/真文档/临时 sqlite + 假 herdr 与假消息传输。

只换外部边界（herdr 面板、消息发送、两个模块级 cache），不 patch resolve/eligible/capture/service。
单独一份是为了让各条反例文件都低于 300 行，装配逻辑只此一处。
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SD = ROOT / 'skills/central-hub/scripts'
sys.path.insert(0, str(SD))
sys.path.insert(0, str(ROOT))

import tower_plugins.parking.mirror_park_api as api
import tower_app.features.web.chat.mirror_sessions as sess
import tower_plugins.parking.park_service as park_service

PANE = 'w3J:p1'
REAL_SID = 'aaaaaaaa-1111-2222-3333-444444444444'
PARENT_SID = 'bbbbbbbb-1111-2222-3333-444444444444'
PARENT_PANE = 'w3J:p0'


def claude_row(text=None, model='claude-opus-5-5', effort='high', sid=REAL_SID, cwd='/repo'):
    return {'type': 'assistant', 'sessionId': sid, 'cwd': cwd, 'effort': effort,
            'isSidechain': False,
            'message': {'role': 'assistant', 'model': model,
                        'content': [{'type': 'text', 'text': text or '干完了'}]}}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for name in ('parking', 'jobs', 'projects', 'pi', 'codex'):
            (self.tmp / name).mkdir()
        self.projects = self.tmp / 'projects' / 'repo'
        self.projects.mkdir()
        self.ledger = self.tmp / 'tasks.json'
        self.ledger.write_text(json.dumps({
            'version': 1, 'next_id': 2, 'id_schema_version': 2, 'task_ids': {'work': 1},
            'released': [],
            'tasks': [{'id': 1, 'title': '货代规则修复（单票回填 bug）', 'space': 'w3J',
                       'hub': 'work', 'company': '乙方', 'cat': 'fix', 'pane': PANE,
                       'state': 'running'}]}), encoding='utf-8')
        self.db = self.tmp / 'msgs.sqlite3'
        con = sqlite3.connect(self.db)
        con.executescript('''
            CREATE TABLE agent_parents (child_session TEXT, parent_session TEXT);
            CREATE TABLE agent_pane_parents (child_pane TEXT, parent_anchor TEXT, invalid_reason TEXT);
        ''')
        con.execute('INSERT INTO agent_parents VALUES (?,?)', (REAL_SID, PARENT_SID))
        con.commit()
        con.close()
        self.transcript = self.projects / f'{REAL_SID}.jsonl'
        self.write_rows([claude_row()])
        self.agents = {PANE: 'claude', PARENT_PANE: 'claude'}
        self.labels = {}
        self.sids = {}
        self.herdr_calls = []
        self.prompts = []
        env = {'TOWER_PARKING_ROOT': str(self.tmp / 'parking'),
               'TOWER_PARKING_JOBS': str(self.tmp / 'jobs'),
               'TOWER_TASKS_FILE': str(self.ledger),
               'TOWER_AGENT_MESSAGES_DB': str(self.db),
               'TOWER_CLAUDE_PROJECTS': str(self.tmp / 'projects'),
               'TOWER_PI_SESSIONS': str(self.tmp / 'pi'),
               'TOWER_CODEX_SESSIONS': str(self.tmp / 'codex'),
               'TOWER_SESSION_META_FILE': str(self.tmp / 'session-meta.json'),  # 别读到别的测试给同名窗格起的名字
               'TOWER_PIN_CMD': ''}
        env.pop('HERDR_PANE_ID', None)
        for p in (mock.patch('tower_app.features.sessions.session_panes.prompt', side_effect=lambda pane, text: self.prompts.append((pane, text))),
                  mock.patch.dict(os.environ, env),
                  mock.patch.object(sess.pb, '_herdr', self.herdr),
                  mock.patch.object(sess, '_SESSION_CACHE', None),
                  mock.patch('tower_app.features.web.chat.mirror_parent._CACHE', {})):
            p.start()
            self.addCleanup(p.stop)
        self.sent = []
        park_service.TRANSPORT = self.transport
        self.addCleanup(setattr, park_service, 'TRANSPORT', None)

    # ---- 外部边界（herdr / 消息发送） ----
    def transport(self, payload):
        self.sent.append(payload)
        return {'status': 'submitted'}

    def herdr(self, *args):
        self.herdr_calls.append(args)
        if args[:2] == ('pane', 'list'):
            panes = []
            for pane_id, agent in self.agents.items():
                sid = self.sids.get(pane_id) or (PARENT_SID if pane_id == PARENT_PANE else REAL_SID)
                panes.append({'pane_id': pane_id, 'agent': agent, 'cwd': '/repo',
                              'label': self.labels.get(pane_id, ''),
                              'workspace_id': 'w3J', 'terminal_id': 't' + pane_id,
                              'tab_id': 'tab' + pane_id, 'agent_status': 'idle',
                              'agent_session': {'value': sid}})
            return json.dumps({'result': {'panes': panes}})
        if args[:2] == ('workspace', 'list'):
            return json.dumps({'result': {'workspaces': [
                {'workspace_id': 'w3J', 'number': 1, 'label': '货代'}]}})
        return json.dumps({'result': {}})

    # ---- helpers ----
    def write_rows(self, rows):
        self.transcript.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n',
                                   encoding='utf-8')

    def jobs(self):
        return sorted((self.tmp / 'jobs').glob('*.json'))

    def post(self, **extra):
        h = mock.Mock()
        api.post_park(h, PANE, {'confirm': True, **extra})
        code, body = h.reply.call_args[0][0], h.reply.call_args[0][1]
        return code, body

    def pane_row(self):
        return next(p for _, ps_ in sess.sessions() for p in ps_ if p['id'] == PANE)
