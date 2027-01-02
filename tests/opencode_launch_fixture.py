"""新建 OpenCode 测试夹具，仅操作 TemporaryDirectory。"""
import json, os, sqlite3, subprocess, sys, tempfile
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.sessions.launch.mirror_new_session as new
import tower_plugins.ai_opencode.launch as launch


class LaunchFixture:
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.cwd = os.path.realpath(self.tmp)
        self.state = Path(self.tmp) / 'state'
        self.db = Path(self.tmp) / 'opencode.db'
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_OPENCODE_LAUNCH_STATE': str(self.state)}))
        self.enterContext(mock.patch('tower_plugins.ai_opencode.receipt.database', return_value=self.db))
        self.enterContext(mock.patch.object(launch, 'WAIT_SECONDS', 1.5))
        self.enterContext(mock.patch.object(launch, 'POLL_SECONDS', .001))
        self.enterContext(mock.patch.object(launch.time, 'time', return_value=100.0))
        self.calls, self.name = [], None
        self.sid, self.write_message, self.failure = 'ses_new', True, None
        self.panes = [{'pane_id':'w1:p1','tab_id':'w1:t1','workspace_id':'w1','cwd':self.cwd}]
        self.cli_mock = self.enterContext(mock.patch.object(new.subprocess, 'run', side_effect=self.cli))
        new._RECENT.clear()
        with closing(sqlite3.connect(self.db)) as c:
            c.executescript('CREATE TABLE session(id TEXT,parent_id TEXT,directory TEXT,time_created INTEGER);'
                            'CREATE TABLE message(id TEXT,session_id TEXT,time_created INTEGER,data TEXT);'
                            'CREATE TABLE part(id TEXT,message_id TEXT,session_id TEXT,time_created INTEGER,data TEXT);')

    def write(self, prompt):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute('INSERT INTO session VALUES(?,?,?,?)', ('ses_new', None, self.cwd, 100000))
            c.execute('INSERT INTO message VALUES(?,?,?,?)', ('msg_first','ses_new',100001,'{"role":"user"}'))
            c.execute('INSERT INTO part VALUES(?,?,?,?,?)', ('prt_first','msg_first','ses_new',100002,
                                                           json.dumps({'type':'text','text':prompt})))
            c.commit()

    def cli(self, args, **kwargs):
        self.calls.append(args)
        if args[1:3] == ['workspace', 'list']:
            result = {'workspaces':[{'workspace_id':'w1','label':'Tower'}]}
        elif args[1:3] == ['pane', 'list']:
            result = {'panes':self.panes}
        elif args[1:3] == ['tab', 'create']:
            number=len(self.panes)+1
            self.panes.append({'pane_id':f'w1:p{number}','tab_id':f'w1:t{number}','workspace_id':'w1','cwd':self.cwd})
            if self.failure == 'tab':
                raise subprocess.TimeoutExpired(args, kwargs['timeout'])
            result = {'tab':{'tab_id':self.panes[-1]['tab_id'],'workspace_id':'w1'},'root_pane':self.panes[-1]}
        elif args[1:3] == ['agent', 'start']:
            self.name = args[3]
            if self.write_message:
                prompt = next(a.split('=',1)[1] for a in args if a.startswith('--prompt='))
                self.write(prompt)
            if self.failure == 'start':
                raise subprocess.TimeoutExpired(args, kwargs['timeout'])
            result = {'agent':{'pane_id':'w1:p2','interactive_ready':True}}
        elif args[1:3] == ['agent', 'get']:
            result = {'agent':{'pane_id':self.panes[-1]['pane_id'],'name':self.name,'agent':'opencode',
                               'agent_session':{'value':self.sid}}}
        else:
            raise AssertionError('unexpected mutation '+str(args))
        return subprocess.CompletedProcess(args,0,json.dumps({'result':result}),'')

    def data(self, **kwargs):
        return dict(runtime='opencode',workspace='w1',cwd=self.cwd,name='',prompt='第一条消息',**kwargs)

    def response(self, data=None):
        status, body = new.create(data or self.data())
        return status,json.loads(body)

    def count(self, first, second):
        return sum(a[1:3]==[first,second] for a in self.calls)
