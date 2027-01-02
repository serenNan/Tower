"""新建会话后端：所有 herdr 调用 mock，只写临时运行态。"""
import json, os, re, sqlite3, subprocess, sys, tempfile, time, unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.sessions.launch.mirror_new_session as new

# herdr 真实规则：agent 名须 ^[a-z][a-z0-9_-]{0,31}$，否则 agent start 直接失败。
AGENT_NAME = re.compile(r'[a-z][a-z0-9_-]{0,31}')


class NewSessionTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(new.ai_state, 'installed', return_value=True))  # 不看跑测试的电脑装了什么
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd = os.path.realpath(self.tmp.name)
        self.state = Path(self.cwd) / 'launch-state'
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_OPENCODE_LAUNCH_STATE': str(self.state)}))
        self.db = Path(self.cwd) / 'opencode.db'
        self.enterContext(mock.patch('tower_plugins.ai_opencode.receipt.database', return_value=self.db))
        self.enterContext(mock.patch('tower_plugins.ai_opencode.launch.WAIT_SECONDS', 1.5))
        self.enterContext(mock.patch('tower_plugins.ai_opencode.launch.POLL_SECONDS', .001))
        new._RECENT.clear()
        self.calls = []
        self.sid, self.runtime, self.agent_name = 'ses_fixture', None, None
        self.panes = [{'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1', 'cwd': self.cwd}]
        self.run = self.enterContext(mock.patch.object(new.subprocess, 'run', side_effect=self.cli))

    def cli(self, args, **kwargs):
        self.calls.append(args)
        if args[1:3] == ['workspace', 'list']:
            result = {'workspaces': [{'workspace_id': 'w1', 'label': 'Tower'}]}
        elif args[1:3] == ['pane', 'list']:
            result = {'panes': self.panes}
        elif args[1:3] == ['tab', 'create']:
            self.panes.append({'pane_id': 'w1:p2', 'tab_id': 'w1:t2', 'workspace_id': 'w1', 'cwd': self.cwd})
            result = {'type': 'tab_created', 'tab': {'tab_id': 'w1:t2', 'workspace_id': 'w1'}, 'root_pane': self.panes[-1]}
        elif args[1:3] == ['agent', 'get']:
            result = {'agent': {'agent': self.runtime, 'name': self.agent_name, 'pane_id': 'w1:p2', 'agent_session': {'value': self.sid}}}
        else:
            if args[1:3] == ['agent', 'start']:
                if not AGENT_NAME.fullmatch(args[3]):
                    return subprocess.CompletedProcess(
                        args, 1, '', json.dumps({'error': {'code': 'invalid_agent_name'}}))
                self.runtime = args[args.index('--kind') + 1]
                self.agent_name = args[3]
                if self.runtime == 'opencode':
                    self.receipt(next(a.split('=',1)[1] for a in args if a.startswith('--prompt=')))
            result = {'type': 'agent_started', 'agent': {'interactive_ready': True, 'pane_id': 'w1:p2'}}
        return subprocess.CompletedProcess(args, 0, json.dumps({'result': result}), '')

    def receipt(self, prompt):
        with closing(sqlite3.connect(self.db)) as c:
            c.executescript('DROP TABLE IF EXISTS session; DROP TABLE IF EXISTS message; DROP TABLE IF EXISTS part;'
                            'CREATE TABLE session(id TEXT,parent_id TEXT,directory TEXT,time_created INTEGER);'
                            'CREATE TABLE message(id TEXT,session_id TEXT,time_created INTEGER,data TEXT);'
                            'CREATE TABLE part(id TEXT,message_id TEXT,session_id TEXT,time_created INTEGER,data TEXT);')
            created = int(time.time() * 1000)
            c.execute('INSERT INTO session VALUES(?,?,?,?)', ('ses_fixture', None, self.cwd, created))
            c.execute('INSERT INTO message VALUES(?,?,?,?)', ('msg_first', 'ses_fixture', created, '{"role":"user"}'))
            c.execute('INSERT INTO part VALUES(?,?,?,?,?)', ('prt_first', 'msg_first', 'ses_fixture', created,
                                                           json.dumps({'type':'text','text':prompt})))
            c.commit()

    def data(self, runtime='opencode', **overrides):
        data = dict(runtime=runtime, workspace='w1', cwd=self.cwd, name='',
                    prompt='第一条消息' if runtime == 'opencode' else '')
        return dict(data, **overrides)

    def response(self, data):
        code, body = new.create(data)
        return code, json.loads(body)

    def test_options_use_live_workspace_and_project(self):
        self.panes.extend([dict(self.panes[0]), {'pane_id': 'w1:p3', 'workspace_id': 'gone', 'cwd': self.cwd}])
        code, body = new.options()
        self.assertEqual(code, 200)
        value = json.loads(body)
        self.assertEqual([one['key'] for one in value['tools']], ['claude', 'codex', 'agy', 'opencode', 'pi'])
        self.assertEqual(value['locations'], [{'workspace': 'w1', 'cwd': self.cwd, 'label': 'Tower · ' + self.cwd, 'is_git': False}])

    def test_launch_all_runtimes_in_new_unfocused_tab(self):
        for runtime in ('claude', 'codex', 'opencode'):
            with self.subTest(runtime=runtime):
                self.panes = self.panes[:1]
                self.calls.clear()
                code, result = self.response(self.data(runtime))
                self.assertEqual(code, 201, result)
                self.assertEqual(result['pane'], 'w1:p2')
                self.assertEqual(result['url'], '/s/w1%3Ap2')
                create = next(a for a in self.calls if a[1:3] == ['tab', 'create'])
                start = next(a for a in self.calls if a[1:3] == ['agent', 'start'])
                self.assertIn('--no-focus', create)
                self.assertIn(runtime, start)
                self.assertEqual(start[start.index('--pane') + 1], 'w1:p2')
                if runtime == 'claude':
                    self.assertEqual(start[-3:], ['--', '--model', 'opus'])  # 不带档位：跟随全局默认
                if runtime == 'codex':
                    self.assertNotIn('--env', create)
                    self.assertEqual(start[-5:], ['--', '-m', 'gpt-6.1-sol', '-c', 'model_reasoning_effort=medium'])

    def test_new_runtime_agent_name_satisfies_herdr_rule(self):
        """Claude/Codex 新建的 agent 名要能被 herdr 接受，且每次不同。"""
        seen = []
        for runtime in ('claude', 'codex'):
            with self.subTest(runtime=runtime):
                self.panes = self.panes[:1]
                self.calls.clear()
                code, result = self.response(self.data(runtime))
                self.assertEqual(code, 201, result)
                start = next(a for a in self.calls if a[1:3] == ['agent', 'start'])
                self.assertRegex(start[3], r'^[a-z][a-z0-9_-]{0,31}$')
                seen.append(start[3])
        self.assertEqual(len(set(seen)), len(seen))

    def test_claude_and_codex_first_prompt_reaches_the_new_pane(self):
        for runtime in ('claude', 'codex'):
            with self.subTest(runtime=runtime):
                self.panes = self.panes[:1]
                self.calls.clear()
                code, result = self.response(self.data(runtime, prompt='第一条消息'))
                self.assertEqual(code, 201, result)
                self.assertEqual(result['url'], '/s/w1%3Ap2')
                prompts = [a for a in self.calls if a[1:3] == ['agent', 'prompt']]
                self.assertEqual(len(prompts), 1)
                self.assertEqual(prompts[0][3], 'w1:p2')
                self.assertEqual(prompts[0][-1], '第一条消息')

    def test_opencode_high_is_isolated_from_existing_state(self):
        old_state = Path(self.tmp.name) / 'existing'
        (old_state / 'opencode').mkdir(parents=True)
        remembered = old_state / 'opencode/model.json'
        remembered.write_text('{"variant":{"deepseek/deepseek-flash":"low"}}')
        data = self.data()
        with mock.patch.dict(os.environ, {'XDG_STATE_HOME': str(old_state)}):
            code, result = self.response(data)
        self.assertEqual(code, 201, result)
        create = next(a for a in self.calls if a[1:3] == ['tab', 'create'])
        injected = create[create.index('--env') + 1]
        isolated = self.state / 'default'
        self.assertEqual(injected, 'XDG_STATE_HOME=' + str(isolated))
        self.assertEqual(json.loads((isolated / 'opencode/model.json').read_text()),
                         {'variant': {'deepseek/deepseek-flash': 'high'}})
        self.assertEqual(isolated.stat().st_mode & 0o777, 0o700)
        self.assertIn('low', remembered.read_text())
        start = next(a for a in self.calls if a[1:3] == ['agent', 'start'])
        self.assertEqual(start[-4:], ['--', '--model', 'deepseek/deepseek-flash', '--prompt='+data['prompt']])
        self.assertNotIn('--variant', start)

    def test_short_repeat_returns_same_result_without_commands(self):
        data = self.data('codex')
        with mock.patch.object(new.time, 'monotonic', return_value=100):
            first = self.response(data)
        self.calls.clear()
        with mock.patch.object(new.time, 'monotonic', return_value=101):
            self.assertEqual(self.response(dict(data, name='另一个名字')), first)
        self.assertEqual(self.calls, [])
        self.panes = self.panes[:1]
        with mock.patch.object(new.time, 'monotonic', return_value=131):
            self.assertEqual(self.response(data)[0], 201)
        self.assertTrue(any(a[1:3] == ['tab', 'create'] for a in self.calls))

    def test_busy_request_does_not_create(self):
        with new._LOCK:
            self.assertEqual(self.response(self.data())[0], 409)
        self.assertEqual(self.calls, [])

    def test_invalid_request_rejected_without_commands(self):
        for data in (None, {}, dict(self.data(), runtime='bash'), dict(self.data(), request_id='not accepted'),
                     dict(self.data(), name='bad\nname'), dict(self.data(), extra='x')):
            self.assertEqual(self.response(data)[0], 400)
        self.assertEqual(self.calls, [])

    def test_unknown_location_cannot_create(self):
        for field, value in (('workspace', 'other'), ('cwd', '/')):
            self.assertEqual(self.response(dict(self.data(), **{field: value}))[0], 400)
        self.assertFalse(any(a[1:3] == ['tab', 'create'] for a in self.calls))

    def test_failed_agent_reports_created_pane_and_does_not_retry(self):
        real = self.cli
        def fail(args, **kwargs):
            if args[1:3] == ['agent', 'start']:
                self.calls.append(args)
                raise subprocess.TimeoutExpired(args, 45)
            return real(args, **kwargs)
        self.run.side_effect = fail
        data = self.data('codex')
        code, result = self.response(data)
        self.assertEqual(code, 502)
        self.assertEqual(result['pane'], 'w1:p2')
        self.assertEqual(self.response(data), (code, result))
        self.assertEqual(sum(a[1:3] == ['agent', 'start'] for a in self.calls), 1)

    def test_unknown_new_pane_never_starts_existing_pane(self):
        def no_tab(args, **kwargs):
            if args[1:3] == ['tab', 'create']:
                self.calls.append(args)
                return subprocess.CompletedProcess(args, 0, '{"result":{"tab":{"tab_id":"w1:t2","workspace_id":"w1"}}}', '')
            return self.cli(args, **kwargs)
        self.run.side_effect = no_tab
        code, result = self.response(self.data('codex'))
        self.assertEqual(code, 502)
        self.assertEqual(result['tab'], 'w1:t2')
        self.assertFalse(any(a[1:3] == ['agent', 'start'] for a in self.calls))

    def test_root_pane_is_used_without_an_extra_list(self):
        self.assertEqual(self.response(self.data('codex'))[0], 201)
        self.assertEqual(sum(a[1:3] == ['pane', 'list'] for a in self.calls), 1)

    def test_tab_timeout_does_not_claim_nothing_was_created(self):
        real = self.cli
        def fail(args, **kwargs):
            if args[1:3] == ['tab', 'create']:
                raise subprocess.TimeoutExpired(args, 15)
            return real(args, **kwargs)
        self.run.side_effect = fail
        code, result = self.response(self.data('codex'))
        self.assertEqual(code, 502)
        self.assertIn('创建结果尚未确认', result['error'])

    def test_unavailable_herdr_returns_service_error(self):
        self.run.side_effect = OSError('missing')
        self.assertEqual(new.options()[0], 503)
        self.assertEqual(self.response(self.data())[0], 503)

    def test_default_state_directory_is_reused(self):
        folder = self.state / 'default/opencode'
        folder.mkdir(parents=True)
        (folder / 'model.json').write_text('{"variant":{"deepseek/deepseek-flash":"default","other/model":"low"},"recent":["keep-model"]}')
        (folder / 'keep').write_text('keep')
        self.assertEqual(self.response(self.data())[0], 201)
        self.assertEqual(json.loads((folder / 'model.json').read_text())['variant']['deepseek/deepseek-flash'], 'high')
        self.assertEqual(json.loads((folder / 'model.json').read_text())['variant']['other/model'], 'low')
        self.assertEqual(json.loads((folder / 'model.json').read_text())['recent'], ['keep-model'])
        self.assertEqual((folder / 'keep').read_text(), 'keep')
        self.assertEqual(sorted(p.name for p in self.state.iterdir()), ['attempts', 'default'])

    def test_opencode_requires_first_prompt_and_rejects_nul(self):
        for text in ('', '  ', 'x' * 4001, 'one\0two'):
            self.assertEqual(self.response(self.data(prompt=text))[0], 400)
        self.assertEqual(self.calls, [])

    def test_missing_sid_keeps_pane_but_never_claims_delivery(self):
        self.sid = None
        data = self.data(prompt='--literal\nsecond line')
        code, result = self.response(data)
        self.assertEqual(code, 502)
        self.assertEqual(result['pane'], 'w1:p2')
        self.assertIn('未确认', result['error'])
        self.assertNotIn('url', result)
        self.assertNotIn('pending', result)
        self.assertNotIn('request_id', result)
        prompts = [a for a in self.calls if a[1:3] == ['agent', 'prompt']]
        self.assertEqual(prompts, [])
        self.assertFalse(hasattr(new, 'status'))

    def test_wrong_agent_name_does_not_get_url(self):
        real = self.cli
        def wrong_name(args, **kwargs):
            result = real(args, **kwargs)
            if args[1:3] == ['agent', 'get']:
                d = json.loads(result.stdout)
                d['result']['agent']['name'] = 'different-agent'
                result.stdout = json.dumps(d)
            return result
        self.run.side_effect = wrong_name
        code, result = self.response(self.data())
        self.assertEqual(code, 502)
        self.assertNotIn('url', result)

    def test_http_dispatch_helpers_only_accept_new_routes(self):
        handler = mock.Mock()
        handler._json.return_value = self.data('codex')
        self.assertTrue(new.get(handler, '/sessions/new/options'))
        self.assertEqual(handler.reply.call_args.args[0], 200)
        self.assertTrue(new.post(handler, '/sessions/new'))
        handler._json.assert_called_once_with(32768)
        self.assertEqual(handler.reply.call_args.args[0], 201)
        self.assertTrue(new.get(handler, '/sessions/new/status'))
        self.assertEqual(handler.reply.call_args.args[0], 404)

    def test_recent_cache_is_bounded(self):
        with mock.patch.object(new, '_LIMIT', 2):
            for runtime in ('claude', 'codex', 'opencode'):
                self.panes = self.panes[:1]
                self.assertEqual(self.response(self.data(runtime))[0], 201)
        self.assertLessEqual(len(new._RECENT), 2)
