"""管家、接单、公司进度、问题记录、飞书日报可选：开关关掉、目录整个删掉，看板都照常用。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feature_file import MINE, FeatureFile  # noqa: E402
from test_mirror_server import Base, srv  # noqa: E402

import tower_app.features.web.core.mirror_features as features  # noqa: E402
import tower_app.features.web.core.mirror_nav as nav  # noqa: E402
import tower_app.features.web.core.mirror_route_table as routes  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
PAGES = {'steward': '/steward', 'orders': '/orders', 'company': '/c', 'issues': '/issues', 'creator': '/creator'}
GONE = (*PAGES, 'feishu_daily', 'wb_login')


def owner(path):
    if path == '/company-notes':
        return 'company'
    return next((name for name, page in PAGES.items() if path == page or path.startswith(page + '/')), None)


class Switches(FeatureFile):
    def test_every_route_is_switchable(self):
        for table, optional in ((routes.GET_EXACT, routes.optional_get), (routes.POST_EXACT, routes.optional_post)):
            for path in table:
                if want := owner(path):
                    self.assertEqual(optional(path), want, path)

    def test_nav_drops_the_entries(self):
        self.set('{"steward": false, "orders": false, "company": false, "issues": false, "creator": false}')
        with mock.patch.object(nav.plugins, '_count', side_effect=AssertionError('关了还去数')):
            page = nav.tabs('/s')
        for path in PAGES.values():
            self.assertNotIn(f'<a href="{path}"', page)

    @unittest.skipIf('steward' not in nav.plugins.OWNER.values(), '没装管家')
    def test_hiding_the_page_keeps_steward_sessions_protected(self):
        from tower_plugins.handover import handover_owner, handover_runner
        from tower_plugins.steward.watch import bookkeeper
        self.set('{"steward": false}')
        self.enterContext(mock.patch.object(bookkeeper, 'binding_path', return_value=self.tmp / 'bookkeeper.sid'))
        with mock.patch.object(bookkeeper, 'owns_session', return_value=True), mock.patch.object(handover_runner, '_close_verified') as close:
            self.assertEqual(handover_owner.ask('handover.claim', 'w1:p1', 'abc', 'pi')['bookkeeper'], True)
            with self.assertRaisesRegex(handover_runner.Failed, '当前记账会话'):
                handover_runner._close('h1', {'runtime': 'pi', 'old_session': 'abc'})
        close.assert_not_called()


class BrokenOwner(FeatureFile):
    """该管会话的插件坏了，分不清归谁：停下，不当普通会话办。"""
    def test_a_broken_owner_stops_the_handover(self):
        from tower_plugins.handover import handover_owner
        from tower_app.plugin_api import Refused
        for name, text, stops in (('mine', '{"provides": {"handover.claim": "a:b"', True), ('other', '{"id": ', False)):
            (self.tmp / name).mkdir()
            (self.tmp / name / 'plugin.json').write_text(text)
            with self.subTest(name), mock.patch.object(nav.plugins, 'ALL', []), mock.patch.object(nav.plugins, 'BAD', {name: '坏了'}), \
                    mock.patch.object(handover_owner.tower_plugins, 'folders', return_value=[self.tmp]):
                if stops:
                    with self.assertRaisesRegex(Refused, name):
                        handover_owner.ask('handover.claim', 'w1:p1', 'abc', 'pi', default={})
                else:
                    self.assertEqual(handover_owner.ask('handover.claim', 'w1:p1', 'abc', 'pi', default={}), {})

    def test_an_old_job_without_owner_still_stops(self):
        from tower_plugins.handover import handover_owner
        from tower_app.plugin_api import Refused
        with mock.patch.object(nav.plugins, 'ALL', []), mock.patch.object(nav.plugins, 'BAD', {}), self.assertRaises(Refused):
            handover_owner.has('handover.close', {'steward': 'main'})


class Routes(Base):
    def test_switched_off_is_not_found(self):
        with mock.patch.object(features, 'disabled', return_value=frozenset(PAGES)):
            for path in (*PAGES.values(), '/steward/life', '/steward/watch/ledger-status', '/orders/m', '/c/m'):
                self.assertEqual(self.req('GET', path)[0], 404, path)
            self.assertEqual(self.req('GET', '/perf.json')[0], 200)


    def test_session_directory_names_every_session_once(self):
        """电脑端内置浏览器靠它认会话，跟管家装没装无关。"""
        groups = [('组', [dict(id='w1:p1', sid='abc', name='甲'), dict(id='w1:p2', sid='', name='乙')])]
        with mock.patch.object(srv.sess, 'sessions', return_value=groups), mock.patch.object(features, 'disabled', return_value=frozenset(PAGES)):
            code, body = self.req('GET', '/sessions/directory')[:2]
        self.assertEqual((code, json.loads(body)['view']['candidates']), (200, [{'pane': 'w1:p1', 'sid': 'abc', 'name': '甲', 'agent': ''}]))


class Removed(unittest.TestCase):
    def copy(self, *gone):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'repo'
        skip = shutil.ignore_patterns('__pycache__', *gone, 'node_modules')
        for name in ('tower_app', 'skills', 'tower_plugins'):
            shutil.copytree(REPO / name, root / name, ignore=skip)
        if MINE.is_dir():   # 自己装的那几个也带上，好一个个删着试
            shutil.copytree(MINE, root / '.local/plugins', ignore=skip)
        return root

    def run_in(self, root, code):
        done = subprocess.run([sys.executable, '-c', 'import sys;sys.path[:0]=[".","skills/central-hub/scripts"]\n' + textwrap.dedent(code)],
                              cwd=root, capture_output=True, text=True, timeout=90,
                              env={**os.environ, 'TOWER_PLUGINS_DIR': str(root / '.local/plugins')})
        self.assertEqual((done.returncode, done.stdout.strip()[-2:]), (0, 'ok'), done.stderr[-2500:])

    def test_board_works_without_any_of_them(self):
        self.board(*GONE)

    def test_board_works_without_each_one(self):
        for name in GONE:
            with self.subTest(name):
                self.board(name)

    def board(self, *gone):
        self.run_in(self.copy(*gone), f'GONE = {gone!r}' + '''
import http.client, os, threading
import mirror_server
from unittest import mock
from tower_app.features.web.core import mirror_features as features, mirror_plugins as plugins, mirror_nav as nav, mirror_ui_dock as dock
from tower_plugins.notify import bark_switch
PAGES = {'steward': '/steward', 'orders': '/orders', 'company': '/c', 'issues': '/issues', 'creator': '/creator'}
gone = {one for one in GONE if one in PAGES}
assert not set(GONE) & {one.id for one in plugins.ALL} and not plugins.BAD, plugins.BAD
assert 'orders' not in gone or 'orders' not in bark_switch.SHOWN
assert not gone & {*dock.DEFAULT, *dock.TABS} and len(dock.DEFAULT) == 4 and len(dock.TABS) == 3, (dock.DEFAULT, dock.TABS)
os.environ["TOWER_MIRROR_KEY_FILE"] = "key"
open("key", "w").write("k" * 48)
server = mirror_server.ThreadingHTTPServer(("127.0.0.1", 0), mirror_server.Handler)
host = "127.0.0.1:%d" % server.server_address[1]
server.hosts = {host}
threading.Thread(target=server.serve_forever, daemon=True).start()
def ask(method, path):
    link = http.client.HTTPConnection(host, timeout=30)
    link.request(method, path, body="{}" if method == "POST" else None, headers={"Origin": "http://" + host})
    return link.getresponse().status
missing = [PAGES[one] for one in gone if one in PAGES]
with mock.patch.object(mirror_server.sess.pb, "_herdr", lambda *a: None):
    page = nav.tabs("/s")
    assert not [one for one in missing if f'<a href="{one}"' in page]
    got = {one: ask("GET", one) for one in ("/s", "/docs", "/todo", "/quota", "/command", "/ledger", "/perf.json", *missing)}
    if "steward" in gone:
        got.update({one: ask(*one) for one in (("GET", "/steward/watch/ledger-status"), ("POST", "/steward/watch/ledger-inbox"), ("POST", "/steward/watch/inbox"), ("POST", "/steward/send"))})
wrong = {k: v for k, v in got.items() if v != (404 if k in missing or isinstance(k, tuple) else 200)}
assert not wrong, wrong
print("ok")
''')

    def test_the_rest_works_without_them(self):
        """会话交接、常驻重启、台账资料、语音派话：按普通会话办。"""
        self.run_in(self.copy(*GONE), '''
            import resident_restart, handover_cli, tower_app.features.web.chat.mirror_materials as mirror_materials
            from tower_plugins.voice.talk import voice_dispatch
            from tower_plugins.handover import handover_migrate, handover_owner, handover_runner
            from tower_app.plugin_api import Refused
            from tower_app.features.sessions.launch import mirror_open
            from tower_app.features.web.core import mirror_docs
            from tower_app.features.web.home import mirror_category
            assert handover_owner.ask("handover.claim", "w1:p1", "abc", "pi", default={}) == {}
            for step in (lambda job: handover_runner._close("h1", job), handover_migrate.steps_for, lambda job: handover_runner._agent_args(job, "pi")):
                try:
                    step({"owner": "管家", "runtime": "pi"})
                except Refused:
                    continue
                raise AssertionError("有人管的会话不能退回普通做法")
            handover_runner._close_verified = lambda hid, job: 'closed'
            assert handover_runner._close('h1', {'runtime': 'pi', 'old_session': 'abc'}) == 'closed'
            assert handover_migrate.steps_for({}) == handover_migrate.STEPS
            assert mirror_category.plugins.ask("session.aside", off=True) is None
            assert voice_dispatch._titles() == {}
            assert mirror_materials.company({"company": "示例"}) == {"name": "示例", "doc": None, "key": None, "folder": False}
            assert mirror_materials.company({}) is None
            assert "companies" not in mirror_docs.roots()
            assert mirror_open._folder("示例")[0] == 400
            assert resident_restart.desk_config("herdr-daily-desk") is None
            print("ok")
        ''')


if __name__ == '__main__':
    unittest.main()
