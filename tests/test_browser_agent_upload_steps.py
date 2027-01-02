"""upload 的文件范围和 steps 连做：校验全在发给 Mac 之前完成。"""
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tests.agent_message_fakes import FakeTransport
from tower_app import agent_message_cli as cli
from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tower_app.tower_mcp import create_server
from tower_plugins.browser import agent, steps


REF = 'a1b2c3:1'
NEXT = 'a1b2c3:2'


class Base(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp'))).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=self.home))
        self.service = MessageService('s-codex', Store(self.home / 'db'), FakeTransport())
        self.server = create_server(self.service, lambda: None, lambda: None)
        self.enterContext(patch.object(agent, 'host_pane_id', return_value='test:cx'))

    def make(self, name, body='x'):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(body, dict):  # 表格、Word：压缩包里的文件
            with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as pack:
                for inside, text in body.items():
                    pack.writestr(inside, text)
        else:
            path.write_bytes(body if isinstance(body, bytes) else body.encode())
        return str(path)

    def exchange(self, *replies):
        """假的 Mac 端：按顺序回话，回完一直说成功。"""
        queue = list(replies)

        def answer(payload):
            return dict(queue.pop(0)) if queue else {'ok': True}

        return patch.object(agent, 'exchange', side_effect=answer)


class UploadTest(Base):
    def test_sends_real_paths(self):
        first, second = self.make('单证/提单.pdf'), self.make('单证/箱单.xlsx')
        link = self.home / '快捷.pdf'
        link.symlink_to(first)
        with self.exchange() as exchange:
            asyncio.run(self.server.call_tool('browser_control', dict(action='upload', ref=REF, files=[str(link), second])))
        exchange.assert_called_once_with(dict(pane='test:cx', sid='s-codex', action='upload', ref=REF, text='', files=[first, second]))

    def test_refuses_hidden_library_and_credentials(self):
        names = ['.ssh/config', '.hidden', 'a/.b/c.txt', 'Library/Keychains/login', 'library/cookies.txt', 'k/server.pem',
                 'k/server.KEY', 'k/cert.p12', 'k/cert.pfx', 'k/a.keychain', 'k/a.keychain-db', 'k/pass.kdbx', 'k/id_rsa',
                 'k/id_ed25519.pub', 'k/prod.env', 'k/credentials.json', 'k/client_secret_1.json', 'k/tenant-accounts.json',
                 'k/Tenant-Accounts 备份.JSON', 'k/Chrome Passwords.csv', 'k/Google 密码.csv', 'k/客户账号.xlsx', 'k/api_token.txt',
                 'k/tower-service-account.json', 'k/公司账号密码.docx', 'k/logins password.rtf', 'k/各网站密码.numbers']
        telling = {'k/data.json': '[{"account": "a", "password": "x"}]', 'k/export.csv': 'name,url,username,password,note\n',
                   'k/a.txt': '-----BEGIN RSA ' + 'PRIVATE KEY-----', 'k/说明.md': '登录用\n密码：123', 'k/gcp.json': '{"private_key" : "x"}',
                   'k/网站.csv': '网站,用户名,密码\r\n', 'k/sites.csv': 'url,username,password\nhttps://a.cn,b,c\n', 'k/app.conf': 'user = a\npassword = b',
                   'k/国标.csv': '网站,登录密码\n'.encode('gbk'), 'k/宽字.tsv': '网站\t密码\n'.encode('utf-16'),
                   'k/网站.xlsx': {'xl/sharedStrings.xml': '<sst><si><t>网站</t></si><si><t>邮箱密码</t></si></sst>'},
                   'k/导出.xlsx': {'xl/worksheets/sheet1.xml': '<c t="inlineStr"><is><t>Password</t></is></c>'},
                   'k/交接.docx': {'word/document.xml': '<w:t>密码：123</w:t>'}, 'k/改过名.xls': {'xl/sharedStrings.xml': '<t>邮箱密码</t>'},
                   # 老表格一格挨一格，前面夹着三个字节的长度，字不落在双数位置；老 Word 两个字节一个字；富文本是转义码。
                   'k/老表格.xls': b'\xd0\xcf\x11\xe0\x02\x00\x01' + '网站'.encode('utf-16-le') + b'\x02\x00\x01' + '密码'.encode('utf-16-le') + b'\x03\x00\x01',
                   'k/老文档.doc': b'\xd0\xcf\x11\xe0' + bytes(2048) + '口令 123'.encode('utf-16-le'), 'k/老英文.doc': b'\xd0\xcf\x11\xe0' + bytes(2048) + b'Password 123',
                   'k/富文本.rtf': rb"{\rtf1\ansicpg936 \f1 \'c3\'dc\'c2\'eb\f0 : 123}", 'k/富文本二.rtf': rb'{\rtf1 \u23494?\u30721? 123}',
                   'k/清单.numbers': 'x'}
        with patch.object(agent, 'exchange') as exchange:
            for name in [*names, *telling]:
                path = self.make(name, telling.get(name, 'x'))
                link = self.home / 'innocent.txt'
                link.unlink(missing_ok=True)
                link.symlink_to(path)
                for given in (path, str(link)):
                    with self.subTest(name=name, given=given), self.assertRaisesRegex(ValueError, '不传'):
                        agent.request(self.service, 'upload', REF, files=[given])
            exchange.assert_not_called()

    def test_ordinary_papers_pass(self):
        files = [self.make(name, body) for name, body in {
            '对账单.xlsx': 'x', '订舱.json': '{"bl": "1"}', '箱单.csv': '箱号,件数\n', '密码重置说明.pdf': '密码：', '备注.txt': '已放行',
            '报关单.xlsx': {'xl/sharedStrings.xml': '<sst><si><t>品名</t></si><si><t>件数</t></si></sst>'}, '空.docx': {'x': ''},
            '国标.csv': '箱号,件数\n'.encode('gbk'), '通知.docx': {'word/document.xml': '<w:t>忘了密码的请联系客服重设</w:t>'},
            '箱单.xls': b'\xd0\xcf\x11\xe0\x02\x00\x01' + '件数'.encode('utf-16-le'), '网页导出.xls': '<table><td>箱号</td></table>',
            '提单.doc': b'\xd0\xcf\x11\xe0' + '品名：衣服'.encode('utf-16-le'), '函.rtf': rb"{\rtf1 \'c6\'b7\'c3\'fb \u20214?\u25968?}"}.items()]
        for some in (files[:10], files[10:]):  # 一次最多 10 个
            with self.exchange() as exchange:
                agent.request(self.service, 'upload', REF, files=some)
            self.assertEqual(exchange.call_args.args[0]['files'], some)

    def test_refuses_what_is_not_a_plain_file_list(self):
        good = self.make('a.txt')
        fifo = str(self.home / 'pipe')
        os.mkfifo(fifo)
        closed = self.make('关着的.txt')
        os.chmod(closed, 0)
        cases = [None, [], [good] * 11, ['a.txt'], [str(self.home)], [str(self.home / 'none')], [fifo], [''], [1], good, [closed]]
        with patch.object(agent, 'exchange') as exchange:
            for files in cases:
                with self.subTest(files=files), self.assertRaises(ValueError):
                    agent.request(self.service, 'upload', REF, files=files)
            with self.assertRaises(ValueError):
                agent.request(self.service, 'upload', files=[good])
            with self.assertRaisesRegex(ValueError, '不接受文件'):
                agent.request(self.service, 'click', REF, files=[good])
            exchange.assert_not_called()

    def test_outlasts_the_page_budget(self):
        self.assertGreaterEqual(agent.timeout('upload'), 23)
        self.assertGreaterEqual(agent.timeout('select'), 22)


class StepsTest(Base):
    def run_steps(self, plan, *replies):
        with self.exchange(*replies) as exchange:
            result = agent.request(self.service, 'steps', steps=plan)
        return result, [call.args[0] for call in exchange.call_args_list]

    def test_runs_in_order_and_returns_short_results(self):
        plan = [dict(action='fill', ref=REF, text='甲'), dict(action='click', ref=NEXT), dict(action='snapshot')]
        page = dict(ok=True, items=[dict(ref='b1b2c3:1')], url='https://example.org/')
        result, sent = self.run_steps(plan, dict(ok=True, value='甲' * 600, items=['不要']),
                                      dict(ok=True, appeared=['已保存']), page)
        self.assertEqual([(row['action'], row['ref'], row['text']) for row in sent],
                         [('fill', REF, '甲'), ('click', NEXT, ''), ('snapshot', '', '')])
        self.assertEqual({row['sid'] for row in sent}, {'s-codex'})
        self.assertEqual((result['ok'], result['done'], result['left'], result['last']), (True, 3, 0, page))
        self.assertEqual(result['results'][0], dict(action='fill', ok=True, value='甲' * 200))
        self.assertEqual(result['results'][1], dict(action='click', ok=True, appeared=['已保存']))
        self.assertNotIn('error', result)

    def test_stops_at_the_first_failure(self):
        plan = [dict(action='fill', ref=REF, text='甲'), dict(action='click', ref=NEXT), dict(action='click', ref=REF)]
        result, sent = self.run_steps(plan, dict(ok=True), dict(ok=False, error='控件已禁用'))
        self.assertEqual(len(sent), 2)
        self.assertEqual((result['ok'], result['done'], result['left']), (False, 1, 1))
        self.assertEqual(result['error'], '第 2 步（click）：控件已禁用')

    def test_a_lost_reply_counts_as_that_step_failing(self):
        plan = [dict(action='click', ref=REF), dict(action='click', ref=NEXT)]
        with patch.object(agent, 'exchange', side_effect=[{'ok': True}, RuntimeError('未确认操作结果')]):
            result = agent.request(self.service, 'steps', steps=plan)
        self.assertEqual((result['done'], result['left'], result['error']), (1, 0, '第 2 步（click）：未确认操作结果'))

    def test_stops_when_the_page_moved_and_refs_are_left(self):
        for later in (dict(action='fill', ref=NEXT, text='x'), dict(action='click', x=1.0, y=1.0), dict(action='press', text='Enter')):
            with self.subTest(later=later):
                result, sent = self.run_steps([dict(action='click', ref=REF), dict(action='wait', text='完成'), later],
                                              dict(ok=True, navigated=True))
                self.assertEqual((len(sent), result['done'], result['left']), (1, 1, 2))
                self.assertIn('页面已跳转', result['error'])
        result, sent = self.run_steps([dict(action='click', ref=REF), dict(action='wait', text='完成')], dict(ok=True, navigated=True))
        self.assertEqual((len(sent), result['ok']), (2, True))

    def test_stops_before_acting_on_something_unconfirmed(self):
        for first, reply, words in (
                (dict(action='fill', ref=REF, text='12.5'), dict(ok=True, value='12', matched=False), '改成了「12」'),
                (dict(action='select', ref=REF, text='上海'), dict(ok=True, value='', clicked='上海'), '没看到框里变成它')):
            with self.subTest(first=first):
                result, sent = self.run_steps([first, dict(action='click', ref=NEXT)], reply)
                self.assertEqual((len(sent), result['ok'], result['done'], result['left']), (1, False, 1, 1))
                self.assertIn(words, result['error'])
                # 接着填别的不碍事：填完再停，会话一次核对就行。
                result, sent = self.run_steps([first, dict(action='fill', ref=NEXT, text='x'), dict(action='press', text='Enter')], reply)
                self.assertEqual((len(sent), result['ok'], result['done'], result['left']), (2, False, 2, 1))
                self.assertIn(words, result['error'])
                result, sent = self.run_steps([dict(action='click', ref=NEXT), first], dict(ok=True), reply)
                self.assertEqual((len(sent), result['ok'], result['left']), (2, True, 0))
        result, sent = self.run_steps([dict(action='select', ref=REF, text='上海'), dict(action='click', ref=NEXT)],
                                      dict(ok=True, selected='上海', clicked='上海'))
        self.assertEqual((len(sent), result['ok']), (2, True))

    def test_stops_between_steps_when_time_runs_out(self):
        clock = iter([0.0, 0.0, 20.0, 41.0])
        with patch.object(steps.time, 'monotonic', lambda: next(clock)):
            result, sent = self.run_steps([dict(action='click', ref=REF)] * 4)
        self.assertEqual((len(sent), result['ok'], result['done'], result['left']), (2, False, 2, 2))
        self.assertIn('时间', result['error'])

    def test_one_bad_step_means_nothing_runs(self):
        fine = dict(action='fill', ref=REF, text='甲')
        cases = [[fine], [fine] * 21, 'fill', [fine, 'click'], [fine, {}], [fine, dict(action='eval')],
                 [fine, dict(action='click')], [fine, dict(action='click', ref=REF, pane='test:c1')],
                 [fine, dict(action='steps', steps=[fine, fine])], [fine, dict(action='click', ref=REF, steps=[])],
                 [fine, dict(action='upload', ref=REF, files=['relative'])],
                 [fine, dict(action='navigate', url='file:///etc/hosts')]]
        cases += [[dict(action=name), fine] for name in ('snapshot', 'back', 'forward', 'reload', 'release', 'company')]
        cases += [[dict(action='fill_click', ref=REF, text='a', next_ref=NEXT), fine], [dict(action='tab', text='2'), fine],
                  [dict(action='navigate', url='https://example.org/'), fine],
                  [dict(action='new_tab', url='https://example.org/'), fine]]
        with patch.object(agent, 'exchange') as exchange:
            for plan in cases:
                with self.subTest(plan=plan), self.assertRaises(ValueError):
                    agent.request(self.service, 'steps', steps=plan)
            for args in [dict(action='click', ref=REF, steps=[fine, fine]), dict(action='steps', ref=REF, steps=[fine, fine]),
                         dict(action='steps', text='x', steps=[fine, fine]), dict(action='steps')]:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    agent.request(self.service, **args)
            exchange.assert_not_called()

    def test_tool_and_command_line_take_steps_and_files(self):
        path = self.make('a.pdf')
        plan = [dict(action='upload', ref=REF, files=[path]), dict(action='click', ref=NEXT)]
        with self.exchange() as exchange:
            response = asyncio.run(self.server.call_tool('browser_control', dict(action='steps', steps=plan)))
        self.assertEqual((json.loads(response[0].text)['done'], exchange.call_count), (2, 2))
        for argv, count in ((['steps', '--steps', json.dumps(plan)], 2), (['upload', '--ref', REF, '--file', path, '--file', path], 1)):
            with self.subTest(argv=argv), self.exchange() as exchange, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(['browser', *argv], service=self.service), 0)
                self.assertEqual(exchange.call_count, count)
        self.assertEqual(exchange.call_args.args[0]['files'], [path, path])
        with patch.object(agent, 'exchange') as exchange, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(['browser', 'steps', '--steps', '{'], service=self.service), 2)
            exchange.assert_not_called()

    def test_tool_description_states_the_limits(self):
        tool = next(item for item in asyncio.run(self.server.list_tools()) if item.name == 'browser_control')
        for words in ('upload', 'steps', '只传用户让传的文件', '提交、支付、删除不放进 steps'):
            self.assertIn(words, tool.description)


if __name__ == '__main__':
    unittest.main()
