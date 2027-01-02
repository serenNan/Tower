import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import select
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

from tests.agent_message_fakes import FakeTransport
from tower_app import agent_message_cli as cli
from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tower_app.tower_mcp import create_server
from tower_plugins.browser import agent


REF = 'a1b2c3:1'


class BrowserAgentTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp')))
        self.enterContext(patch.object(Path, 'home', return_value=self.home))
        self.transport = FakeTransport()
        self.service = MessageService('s-codex', Store(self.home / 'db'), self.transport)
        self.server = create_server(self.service, lambda: None, lambda: None)
        self.enterContext(patch.object(agent, 'host_pane_id', return_value='test:cx'))

    def test_rejects_wrong_host_duplicate_and_missing_identity(self):
        rows = self.transport.snapshot()
        for replacement in [None, [], rows + [rows[1]], rows + [dict(rows[1], session_id='other')],
                            [dict(rows[1], pane='test:other')]]:
            with self.subTest(rows=replacement), patch.object(self.transport, 'roster', return_value=replacement), \
                    patch.object(agent, 'exchange') as exchange:
                with self.assertRaises(PermissionError):
                    agent.request(self.service, 'snapshot')
                exchange.assert_not_called()

    def test_every_step_uses_the_quick_roster(self):
        """全量发现要扫所有会话的记录，几秒一次；每步操作都付不起。"""
        rows = self.transport.snapshot()
        service = MessageService(None, Store(self.home / 'quick'), self.transport, self.fail)
        with patch.object(self.transport, 'roster', return_value=rows), patch.object(self.transport, 'snapshot') as slow, \
                patch.object(agent, 'exchange', return_value={'ok': True}) as exchange:
            agent.request(service, 'snapshot')
            self.assertEqual(exchange.call_args.args[0]['sid'], 's-codex')
            # /clear、/resume 之后同一个 pane 换了会话号，跟着名单走。
            rows[1]['session_id'] = 's-later'
            agent.request(service, 'snapshot')
            self.assertEqual(exchange.call_args.args[0]['sid'], 's-later')
            slow.assert_not_called()
            # 显式指定过会话号的，对不上就拒绝。
            with self.assertRaises(PermissionError):
                agent.request(self.service, 'snapshot')

    def test_command_line_rejects_a_session_that_is_not_this_pane(self):
        for name, code in (('s-codex', 0), ('s-claude', 2)):
            err = io.StringIO()
            with self.subTest(name=name), patch.object(agent, 'exchange', return_value={'ok': True}), \
                    patch('tower_plugins.messages.transport.Transport', return_value=self.transport), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(['--db', str(self.home / name), '--session', name, 'browser', 'snapshot']), code, err.getvalue())

    def test_no_identity_override_or_arbitrary_script(self):
        tool = next(item for item in asyncio.run(self.server.list_tools()) if item.name == 'browser_control')
        self.assertEqual(set(tool.inputSchema['properties']), {'action', 'ref', 'text', 'next_ref', 'url', 'x', 'y', 'files', 'steps'})
        for args in [('eval', '', ''), ('click', '', ''), ('snapshot', 'old', ''), ('snapshot', '', 'x' * 201),
                     ('fill', REF, 'x' * 2001), ('fill', REF, ''), ('fill', REF + '0000', 'x'), ('clear', REF, 'x'),
                     ('select', REF, ''), ('press', '', ''), ('press', '', '全选'), ('wait', '', ''),
                     ('tab', '', '第二个'), ('tab', '', '0'), ('company', '', 'x' * 101), ('screenshot', REF, '')]:
            with self.assertRaises(ValueError):
                agent.request(self.service, *args)

    def test_navigation_only_accepts_scoped_arguments(self):
        target = 'https://priceai.cc/guide?q=Gemini'
        for action in ('navigate', 'new_tab', 'back', 'forward'):
            args = {'action': action}
            if action in ('navigate', 'new_tab'):
                args['url'] = target
            with patch.object(agent, 'exchange', return_value={'ok': True}) as exchange:
                asyncio.run(self.server.call_tool('browser_control', args))
                exchange.assert_called_once_with(dict(pane='test:cx', sid='s-codex', ref='', text='', **args))
        with patch.object(agent, 'exchange') as exchange:
            for url in ('', None, 'priceai.cc', 'file:///etc/hosts', 'javascript:alert(1)', 'data:text/html,x',
                        'https://user:pass@example.org/', 'https://example.org\\@host/', 'https://example.org\n/',
                        'https://localhost/', 'http://127.0.0.1:8792/', 'http://[::1]/', 'http://2130706433/',
                        'http://0x7f.1/', 'https://example.org:99999/', 'https://example.org/' + 'x' * 4096):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    agent.request(self.service, 'navigate', url=url)
            for action in ('snapshot', 'fill', 'release', 'back', 'forward'):
                with self.assertRaises(ValueError):
                    agent.request(self.service, action, url=target)
            for field in ('ref', 'text', 'next_ref'):
                with self.assertRaises(ValueError):
                    agent.request(self.service, 'new_tab', url=target, **{field: 'bad'})
            exchange.assert_not_called()

    def test_new_actions_forward_only_their_own_arguments(self):
        cases = [dict(action='snapshot', text='包装'), dict(action='screenshot'), dict(action='click', ref=REF),
                 dict(action='click', x=12.5, y=40.0), dict(action='hover', x=1.0, y=2.0), dict(action='clear', ref=REF),
                 dict(action='select', ref=REF, text='纸箱'), dict(action='press', text='Shift+Tab'),
                 dict(action='press', ref=REF, text='Enter'), dict(action='scroll', y=400.0),
                 dict(action='scroll', ref=REF, x=-50.0), dict(action='wait', text='保存成功'),
                 dict(action='wait_gone', text='加载中'), dict(action='tabs'), dict(action='tab', text='2'),
                 dict(action='reload'), dict(action='company'), dict(action='company', text='示例公司')]
        for args in cases:
            with self.subTest(args=args), patch.object(agent, 'exchange', return_value={'ok': True}) as exchange:
                asyncio.run(self.server.call_tool('browser_control', args))
                exchange.assert_called_once_with({'pane': 'test:cx', 'sid': 's-codex', 'ref': '', 'text': '', **args})

    def test_coordinates_are_checked_before_exchange(self):
        with patch.object(agent, 'exchange') as exchange:
            for args in [dict(action='click', x=1.0), dict(action='click', ref=REF, x=1.0, y=1.0),
                         dict(action='click', x=-1.0, y=1.0), dict(action='click', x=float('nan'), y=1.0),
                         dict(action='click', x=True, y=1.0), dict(action='scroll'), dict(action='scroll', x=0.0, y=0.0),
                         dict(action='scroll', y=99999.0), dict(action='fill', ref=REF, text='a', x=1.0, y=1.0)]:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    agent.request(self.service, **args)
            exchange.assert_not_called()

    def test_login_points_at_boxes_and_never_carries_a_value(self):
        """会话只指出框在哪；账号密码由 Mac 端自己取，不从这里过。"""
        other = 'a1b2c3:2'
        for args in [dict(action='login', ref=REF), dict(action='login', ref=REF, next_ref=other)]:
            with self.subTest(args=args), patch.object(agent, 'exchange', return_value={'ok': True}) as exchange:
                asyncio.run(self.server.call_tool('browser_control', args))
                exchange.assert_called_once_with({'pane': 'test:cx', 'sid': 's-codex', 'ref': '', 'text': '', **args})
        with patch.object(agent, 'exchange') as exchange:
            for args in [dict(), dict(ref='账号'), dict(ref=REF, next_ref=REF), dict(ref=REF, next_ref='b1b2c3:2'), dict(next_ref=other),
                         dict(ref=REF, text='private'), dict(ref=REF, url='https://example.org/'), dict(ref=REF, x=1.0, y=1.0)]:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    agent.request(self.service, 'login', **args)
            exchange.assert_not_called()

    def test_an_older_app_is_named_as_the_reason(self):
        """说明先更新、App 还没重装时，说清是 App 旧，别让会话以为没有这个功能。"""
        for error, shown in (('不支持该操作', '请用户重装 Tower'), ('控件已变化', '控件已变化')):
            with self.subTest(error=error), patch.object(agent, 'exchange', return_value={'ok': False, 'error': error}):
                self.assertIn(shown, agent.request(self.service, 'login', ref=REF)['error'])

    def test_wait_outlasts_the_page_budget(self):
        for action, least in [('wait', 20), ('select', 15), ('navigate', 20), ('snapshot', 8), ('login', 23)]:
            self.assertGreaterEqual(agent.timeout(action), least)

    def test_command_line_uses_same_identity_and_checks(self):
        def run(*argv):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(['browser', *argv], service=self.service)
            return code, out.getvalue(), err.getvalue()

        with patch.object(agent, 'exchange', return_value={'ok': True, 'items': []}) as exchange:
            code, out, _ = run('fill', '--ref', REF, '--text', '-12.5')
            self.assertEqual((code, json.loads(out)), (0, {'ok': True, 'items': []}))
            exchange.assert_called_once_with(dict(pane='test:cx', sid='s-codex', action='fill', ref=REF, text='-12.5'))
        with patch.object(agent, 'exchange', return_value={'ok': False, 'error': '控件已变化'}):
            self.assertEqual(run('click', '--ref', REF)[0], 1)
        with patch.object(agent, 'exchange') as exchange:
            self.assertEqual(run('fill', '--ref', REF)[0], 2)
            with self.assertRaises(SystemExit):
                run('snapshot', '--pane', 'test:c1')
            exchange.assert_not_called()
        with patch.object(agent, 'exchange', side_effect=RuntimeError('未确认操作结果')):
            code, _, err = run('snapshot')
            self.assertEqual(code, 2)
            self.assertIn('未确认操作结果', err)

    def test_fill_click_returns_snapshot_in_one_exchange(self):
        args = dict(action='fill_click', ref='a' * 32 + ':1', text='搜索', next_ref='a' * 32 + ':2')
        result = dict(ok=True, items=[dict(ref='b' * 32 + ':1')])
        with patch.object(agent, 'exchange', return_value=result) as exchange:
            response = asyncio.run(self.server.call_tool('browser_control', args))
            self.assertEqual(json.loads(response[0].text), result)
            exchange.assert_called_once_with(dict(pane='test:cx', sid='s-codex', **args))

    def test_fill_click_rejects_invalid_pairs_before_exchange(self):
        first, second = 'a' * 32 + ':1', 'a' * 32 + ':2'
        with patch.object(agent, 'exchange') as exchange:
            for args in [('fill_click', first, 'x', target) for target in
                         ('', first, 'b' * 32 + ':2', 'old', None, 'a' * 32 + ':0', 'a' * 32 + ':10000')] + [
                    ('fill_click', '', 'x', second), ('fill_click', first, '', second),
                    ('fill_click', first, 'x' * 2001, second), ('fill', first, 'x', second),
                    ('click', first, '', second), ('snapshot', '', '', second), ('release', '', '', second)]:
                with self.subTest(action=args[0], target=args[-1]), self.assertRaises(ValueError):
                    agent.request(self.service, *args)
            exchange.assert_not_called()

    def test_real_local_roundtrip(self):
        directory = self.home / '.tower-browser'
        directory.mkdir(mode=0o700)
        path = directory / f'{agent.key("test:cx", "s-codex")}.{os.getpid()}.test'
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        listener.bind(str(path))
        listener.listen(1)
        listener.settimeout(3)
        seen = []

        def respond():
            with listener.accept()[0] as client:
                seen.append(json.loads(client.makefile('rb').readline()))
                client.sendall(b'{"ok":true}\n')

        worker = threading.Thread(target=respond, daemon=True)
        worker.start()
        self.assertEqual(agent.request(self.service, 'snapshot'), {'ok': True})
        worker.join(4)
        self.assertEqual(seen, [dict(pane='test:cx', sid='s-codex', action='snapshot', ref='', text='')])
        directory.chmod(0o755)
        with self.assertRaises(PermissionError):
            agent.request(self.service, 'snapshot')

    def endpoint(self, name, listening=True, kind=None):
        directory = self.home / '.tower-browser'
        directory.mkdir(mode=0o700, exist_ok=True)
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        listener.bind(str(directory / f'{kind or agent.key("test:cx", "s-codex")}.{os.getpid()}.{name}'))
        if listening:
            listener.listen(1)
            listener.settimeout(3)
        return listener

    def serve(self, listener, answer):
        """假的 Mac Tower：接一次，回 answer(请求)；返回收到的请求。"""
        seen = []

        def respond():
            with listener, contextlib.suppress(TimeoutError), listener.accept()[0] as client:
                seen.append(json.loads(client.makefile('rb').readline()))
                client.sendall(answer(seen[0]))

        worker = threading.Thread(target=respond, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 4)
        return seen

    def test_no_grant_or_duplicate_grant_fails_closed(self):
        with self.assertRaisesRegex(PermissionError, '点开一次本会话'):
            agent.request(self.service, 'snapshot')
        self.endpoint('first')
        self.endpoint('second')
        with self.assertRaisesRegex(PermissionError, '只留一个'):
            agent.request(self.service, 'snapshot')

    def test_leftover_endpoints_do_not_count(self):
        """Tower 异常退出会留下没人接的通信口；进程号被别的程序用上时，不能把它当成第二个窗口。"""
        self.endpoint('leftover', listening=False)
        with self.assertRaisesRegex(PermissionError, '点开一次本会话'):
            agent.request(self.service, 'snapshot')
        self.serve(self.endpoint('live'), lambda _: b'{"ok":true}\n')
        self.assertEqual(agent.request(self.service, 'snapshot'), {'ok': True})

    def test_knocks_when_tower_has_not_joined_this_session(self):
        """没在 Mac 上点开过、刚 /clear 换了会话号：敲门请 Tower 核对名单，当场接上，不用用户去点开。"""
        def open_up(_):
            self.serve(self.endpoint('fresh'), lambda _: b'{"ok":true,"title":"x"}\n')
            return b'{"ok":true}\n'

        self.endpoint('gone', listening=False, kind='door')
        self.serve(self.endpoint('other', kind='door'), lambda _: b'{"ok":false,"error":""}\n')  # 另一个 Tower 不认识本会话
        seen = self.serve(self.endpoint('mine', kind='door'), open_up)
        self.assertEqual(agent.request(self.service, 'snapshot'), {'ok': True, 'title': 'x'})
        self.assertEqual([(row['pane'], row['sid'], row['action']) for row in seen], [('test:cx', 's-codex', 'knock')])

    def test_two_towers_do_not_both_join(self):
        """两个 Tower 都认得本会话：接上一个就停，不能两边都接上再报「只留一个」。"""
        def open_up(_):
            self.serve(self.endpoint(f'fresh{len(asked)}'), lambda _: b'{"ok":true}\n')
            return b'{"ok":true}\n'

        asked = [self.serve(self.endpoint(name, kind='door'), open_up) for name in 'ab']
        self.assertEqual(agent.request(self.service, 'snapshot'), {'ok': True})
        self.assertEqual(sum(map(len, asked)), 1)

    def test_doors_are_knocked_one_at_a_time(self):
        """App 接起来后只等一秒要听到话；几扇门一起连，前一扇答得慢，后面的就白敲了。"""
        doors = [self.endpoint(name, kind='door') for name in 'ab']
        self.addCleanup(next(iter(agent._clients('door', 1))).close)
        self.assertEqual(len(select.select(doors, [], [], 0)[0]), 1)

    def test_knock_refused_tells_why(self):
        for answer, words in (('{"ok":false,"error":"Mac 上的 Tower 锁着"}\n', '锁着'), ('{"ok":false,"error":""}\n', '点开一次本会话'),
                              ('', '点开一次本会话'), ('{"ok":true}\n', '点开一次本会话')):
            with self.subTest(answer=answer):
                self.serve(self.endpoint(f'door{len(answer)}', kind='door'), lambda _, answer=answer: answer.encode())
                with self.assertRaisesRegex(PermissionError, words):
                    agent.request(self.service, 'snapshot')

    def test_mcp_cannot_choose_another_pane(self):
        with patch.object(agent, 'exchange') as exchange:
            response = self.server.handle_message({'jsonrpc': '2.0', 'method': 'tools/call', 'id': 1,
                'params': {'name': 'browser_control', 'arguments': {'action': 'snapshot', 'pane': 'test:c1'}}})
            self.assertTrue('error' in response or response['result'].get('isError'))
            exchange.assert_not_called()
