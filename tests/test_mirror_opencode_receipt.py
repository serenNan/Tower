"""OpenCode 首条消息验收：只写临时 SQLite，不连接真实会话。"""
import json, os, sqlite3, sys, tempfile, unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.ai_opencode.receipt as receipt


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.cwd = os.path.realpath(self.tmp)
        self.db = Path(self.tmp) / 'opencode.db'
        self.record = dict(pane='w1:p2', name='tower-test', cwd=self.cwd, started_ms=1000)
        self.agent = dict(pane_id='w1:p2', name='tower-test', agent='opencode',
                          agent_session={'value': 'ses_new'})
        self.run = mock.Mock(side_effect=lambda *args, **kwargs: {'agent': self.agent})
        self.enterContext(mock.patch.object(receipt, 'database', return_value=self.db))
        with closing(sqlite3.connect(self.db)) as c:
            c.executescript('CREATE TABLE session(id TEXT,parent_id TEXT,directory TEXT,time_created INTEGER);'
                            'CREATE TABLE message(id TEXT,session_id TEXT,time_created INTEGER,data TEXT);'
                            'CREATE TABLE part(id TEXT,message_id TEXT,session_id TEXT,time_created INTEGER,data TEXT);')
            c.execute('INSERT INTO session VALUES(?,?,?,?)', ('ses_new', None, self.cwd, 1000))
            c.execute('INSERT INTO message VALUES(?,?,?,?)', ('msg_first', 'ses_new', 1001, '{"role":"user"}'))
            c.execute('INSERT INTO part VALUES(?,?,?,?,?)', ('prt_first', 'msg_first', 'ses_new', 1002,
                                                           json.dumps({'type': 'text', 'text': '--原文\nsecond\n'})))
            c.commit()

    def accepted(self, text='--原文\nsecond\n'):
        return receipt.accepted(self.record, text, self.run)

    def change(self, sql, values=()):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute(sql, values)
            c.commit()

    def test_exact_fresh_root_message_and_identity_are_required(self):
        self.assertEqual(self.accepted(), 'ses_new')
        self.assertIsNone(self.accepted('--原文\nsecond'))
        self.run.assert_called_with('agent', 'get', 'w1:p2', timeout=2)

    def test_no_assistant_completion_is_required(self):
        self.assertEqual(self.accepted(), 'ses_new')
        with closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM message').fetchone()[0], 1)

    def test_old_child_wrong_directory_and_future_user_are_rejected(self):
        for sql, values in (
            ('UPDATE session SET time_created=999', ()),
            ('UPDATE session SET parent_id=?', ('ses_parent',)),
            ('UPDATE session SET directory=?', ('/',)),
            ('UPDATE message SET time_created=999', ()),
        ):
            with self.subTest(sql=sql):
                with closing(sqlite3.connect(self.db)) as c:
                    c.execute('SAVEPOINT fixture')
                    c.execute(sql, values)
                    c.commit()
                self.assertIsNone(self.accepted())
                self.change('UPDATE session SET time_created=1000,parent_id=NULL,directory=?', (self.cwd,))
                self.change('UPDATE message SET time_created=1001')

    def test_wrong_pane_runtime_name_and_sid_are_rejected(self):
        for key, value in (('pane_id', 'w1:p1'), ('name', 'another'), ('agent', 'codex'),
                           ('agent_session', {'value': 'ses_other'}), ('agent_session', None)):
            with self.subTest(key=key):
                original = self.agent[key]
                self.agent[key] = value
                self.assertIsNone(self.accepted())
                self.agent[key] = original

    def test_later_matching_user_does_not_hide_wrong_first_message(self):
        self.change('UPDATE part SET data=?', (json.dumps({'type':'text','text':'wrong'}),))
        self.change('INSERT INTO message VALUES(?,?,?,?)', ('msg_second', 'ses_new', 1003, '{"role":"user"}'))
        self.change('INSERT INTO part VALUES(?,?,?,?,?)', ('prt_second', 'msg_second', 'ses_new', 1004,
                                                       json.dumps({'type':'text','text':'--原文\nsecond\n'})))
        self.assertIsNone(self.accepted())

    def test_empty_first_user_cannot_be_replaced_by_later_matching_user(self):
        self.change('DELETE FROM part')
        self.change('INSERT INTO message VALUES(?,?,?,?)', ('msg_second', 'ses_new', 1003, '{"role":"user"}'))
        self.change('INSERT INTO part VALUES(?,?,?,?,?)', ('prt_second', 'msg_second', 'ses_new', 1004,
                                                       json.dumps({'type':'text','text':'--原文\nsecond\n'})))
        self.assertIsNone(self.accepted())

    def test_parts_are_ordered_and_ignored_parts_excluded(self):
        self.change('DELETE FROM part')
        for pid, at, data in (
            ('prt_b', 1004, {'type':'text','text':'second'}),
            ('prt_ignore', 1003, {'type':'text','text':'skip','ignored':True}),
            ('prt_a', 1002, {'type':'text','text':'first'}),
            ('prt_synthetic', 1001, {'type':'text','text':'skip','synthetic':True}),
        ):
            self.change('INSERT INTO part VALUES(?,?,?,?,?)', (pid, 'msg_first', 'ses_new', at,json.dumps(data)))
        self.assertEqual(self.accepted('first\nsecond'), 'ses_new')

    def test_missing_corrupt_schema_and_invalid_json_fail_closed(self):
        for kind in ('message', 'part'):
            self.change('UPDATE '+kind+' SET data=?', ('invalid',))
            self.assertIsNone(self.accepted())
            self.change('UPDATE message SET data=?', ('{"role":"user"}',))
            self.change('UPDATE part SET data=?', (json.dumps({'type':'text','text':'--原文\nsecond\n'}),))
        with mock.patch.object(receipt, 'database', return_value=Path(self.tmp) / 'missing.db'):
            self.assertIsNone(self.accepted())
            self.assertFalse((Path(self.tmp) / 'missing.db').exists())
        self.db.write_bytes(b'not sqlite')
        self.assertIsNone(self.accepted())

    def test_queries_do_not_modify_source_database(self):
        before = self.db.read_bytes()
        self.assertEqual(self.accepted(), 'ses_new')
        self.assertEqual(self.db.read_bytes(), before)
        self.run.side_effect = RuntimeError('unavailable')
        self.assertIsNone(self.accepted())
