"""插件框架：说明校验、登记、开关、出错只停自己；放进一个文件夹就能用，拿光了照常运行。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from tests.feature_file import MINE, has, here
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feature_file import FeatureFile  # noqa: E402
from test_mirror_server import Base, srv  # noqa: E402,F401

import tower_app.features.web.core.mirror_features as features  # noqa: E402
import tower_app.features.web.core.mirror_plugins as plugins  # noqa: E402
import tower_app.features.web.core.mirror_route_table as routes  # noqa: E402
from tower_app.features.web.core import mirror_plugins_list as ui  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
RUN = plugins.run
HELLO = REPO / 'docs/plugin-example/hello'
GOOD = json.loads((HELLO / 'plugin.json').read_text(encoding='utf-8'))


class Manifest(unittest.TestCase):
    def test_example_is_valid(self):
        one = plugins.parse('hello', GOOD)
        self.assertEqual((one.name, one.nav['path'], one.routes['POST', '/hello/add']), ('示例', '/hello', plugins.Route('web:add')))
        self.assertIn(('GET', '/a1/x/new.jpg'), plugins.parse('a1', {'id': 'a1', 'name': '甲', 'api': 1, 'routes': {'GET /a1/x/new.jpg': 'web:a'}}).routes)
        self.assertEqual(plugins.parse('a1', {'id': 'a1', 'name': '甲', 'api': 1}).routes, {})
        aliased = plugins.parse('a1', {'id': 'a1', 'name': '甲', 'api': 1, 'notify': {'a1': ['甲', '有事', 'old_a']}})
        self.assertEqual((aliased.notify, aliased.notify_alias), ({'a1': ('甲', '有事')}, {'a1': 'old_a'}))

    def test_wrong_ones_say_why(self):
        nav = GOOD['nav']
        for change, why in (({'id': 'other'}, '同名'), ({'api': 2}, '版本'), ({'name': ''}, 'name'), ({'name': '<b>'}, 'name'), ({'surprise': 1}, 'surprise'),
                            ({'requires': ['hello']}, 'requires'), ({'requires': 'x'}, 'requires'), ({'provides': {'x': 'web:a'}}, 'provides'), ({'provides': {'a.b': 'x'}}, '文件:函数'), ({'routes': {'GET /hello/../s': 'web:page'}}, '地址'),
                            ({'routes': {'PUT /hello': 'web:page'}}, '地址'), ({'routes': {'GET /hello': 'os.system'}}, '文件:函数'),
                            ({'routes': {'GET /hello': 'web:page', 'POST /hello/a': {'call': 'web:a', 'max': True}}}, 'max'), ({'routes': []}, 'routes'),
                            ({'routes': {'GET /*': 'web:a'}}, '地址'), ({'routes': {'GET /hello/..jpg': 'web:a'}}, '地址'), ({'routes': {'GET /hello/a.jpg/b': 'web:a'}}, '地址'), ({'routes': {'GET /hello/*/a': 'web:a'}}, '地址'), ({'routes': {'GET /hello': {'call': 'web:page', 'raw': True, 'device': True}}}, 'device'),
                            ({'routes': {'GET /hello/*': {'call': 'web:page', 'raw': True, 'open': True}}}, '写全'),
                            ({'routes': {'GET /hello': {'call': 'web:page', 'open': True}}}, 'open'), ({'routes': {'GET /hello': {'call': 'web:page', 'raw': 1}}}, 'raw'), ({'routes': {'GET /hello': {'call': 'web:page', 'raw': True, 'preview': 'HOME'}}}, 'preview'),
                            ({'routes': {'GET /hello': {'call': 'web:page', 'x': 1}}}, '不认识'), ({'nav': {**nav, 'pages': ['/hello/none']}}, 'nav.pages'), ({'nav': {**nav, 'usual': ['x']}}, 'nav.usual'),
                            ({'nav': {**nav, 'embed': 'no'}}, 'nav.embed'),
                            ({'nav': {**nav, 'path': '/hello/add'}}, 'nav.path'), ({'icon': 'M0"/><script>'}, 'icon'), ({'icon': 'no-such-icon'}, 'icon'), ({'icon': ['mic']}, 'icon'), ({'category': '别的'}, 'category'), ({'nav': {**nav, 'words': 'a"b'}}, 'words'),
                            ({'badge': {'call': 'web:count'}}, 'unit'), ({'badge': {'call': 'web:count', 'style': 'bad'}}, 'style'), ({'nav': {}}, 'badge'), ({'notify': {'tg': ['a', 'b']}}, 'notify'), ({'permissions': 'x'}, 'permissions'),
                            ({'start': 'x'}, 'start'), ({'nav': {**nav, 'path': ['/hello']}}, 'nav.path'), ({'nav': {**nav, 'path': {}}}, 'nav.path'),
                            ({'notify': {'hello_"><img>': ['a', 'b']}}, 'notify'),
                            ({'notify': {'hello': ['a', 'b', 'tg']}}, '旧键'),
                            ({'notify': {'hello': ['a', 'b', 'hello']}}, '旧键')):
            with self.subTest(change), self.assertRaisesRegex(plugins.Bad, re.escape(why)):
                plugins.parse('hello', {**GOOD, **change})
        for name in ('quota' if 'quota' in features.PARTS else next(iter(features.PARTS), 'tg'), 'tg', 'tunnel', 'Hello', '../x'):
            with self.subTest(name), self.assertRaises(plugins.Bad):
                plugins.parse(name, {**GOOD, 'id': name})


class Scan(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.own, self.ours = self.tmp / 'own', self.tmp / 'ours'

    def put(self, folder, name, text=None, **change):
        (folder / name).mkdir(parents=True)
        (folder / name / '__init__.py').touch()
        (folder / name / 'plugin.json').write_text(text if text is not None else json.dumps({'id': name, 'name': name, 'api': 1, **change}))

    def scan(self):
        good, bad = plugins.scan([self.own, self.ours])
        return {one.id: one for one in good}, bad

    def test_no_folder_is_fine(self):
        self.assertEqual(self.scan(), ({}, {}))

    def test_broken_or_clashing_ones_stop_alone(self):
        self.put(self.own, 'broken', '{')
        self.put(self.own, 'clash', routes={'GET /s/x': 'web:a'})
        self.put(self.own, 'first', routes={'GET /same': 'web:a'})
        self.put(self.own, 'second', routes={'GET /same/b': 'web:a'})
        (self.own / 'notes').mkdir()
        with mock.patch.object(plugins.fail_log, 'note'):
            good, bad = self.scan()
        self.assertEqual((set(good), set(bad)), ({'first'}, {'broken', 'clash', 'second'}))
        self.assertIn('first', bad['second'])

    def test_own_copy_wins_even_when_broken(self):
        self.put(self.own, 'a1', version='2')
        self.put(self.ours, 'a1', version='1')
        self.put(self.own, 'b1', '{')
        self.put(self.ours, 'b1')
        with mock.patch.object(plugins.fail_log, 'note'):
            good, bad = self.scan()
        self.assertEqual((good['a1'].version, good['a1'].own, 'b1' in good, 'b1' in bad), ('2', True, False, True))

    def test_no_shape_of_manifest_can_stop_the_board(self):
        for i, text in enumerate(('[]', '3', 'null', '{"id": []}', json.dumps({**GOOD, 'id': 'x5', 'routes': {'GET /x5': []}}), json.dumps({**GOOD, 'id': 'x6', 'permissions': [{}]}), '[' * 5000)):
            self.put(self.own, f'x{i}', text)
        with mock.patch.object(plugins.fail_log, 'note'), mock.patch.object(plugins, '_words', side_effect=RuntimeError):
            self.put(self.own, 'surprise')
            good, bad = self.scan()
        self.assertEqual((good, len(bad)), ({}, 8))

    def test_without_init_it_is_refused(self):
        """没有 __init__.py 时 Python 会错拿到同名的自带插件：说明是自己的、代码却是别人的。"""
        self.put(self.own, 'a1')
        self.put(self.ours, 'a1')
        (self.own / 'a1/__init__.py').unlink()
        good, bad = self.scan()
        self.assertEqual((good, list(bad)), ({}, ['a1']))
        self.assertIn('__init__.py', bad['a1'])

    def test_linked_folder_works(self):
        self.put(self.tmp / 'far', 'a1')
        self.own.mkdir()
        (self.own / 'a1').symlink_to(self.tmp / 'far/a1')
        self.assertIn('a1', self.scan()[0])


    def test_order_and_missing_ones(self):
        self.put(self.own, 'a1', requires=['b1'])
        self.put(self.own, 'b1', requires=['c1'])
        self.put(self.own, 'c1')
        self.put(self.own, 'd1', requires=['nope'])
        self.put(self.own, 'e1', requires=['f1'])
        self.put(self.own, 'f1', requires=['e1'])
        good, bad = self.scan()
        self.assertEqual((list(good), set(bad)), (['c1', 'b1', 'a1'], {'d1', 'e1', 'f1'}))
        self.assertIn('nope', bad['d1'])

    def test_prefix_route_and_dot_badge(self):
        one = plugins.parse('p1', {'id': 'p1', 'name': '甲', 'api': 1,
                                   'nav': {'path': '/p1'},
                                   'badge': {'call': 'web:dot', 'style': 'dot'},
                                   'routes': {'GET /p1': 'web:page', 'GET /p1/files/*': 'web:file'}})
        self.assertEqual(one.badge, {'call': 'web:dot', 'style': 'dot'})
        with mock.patch.object(plugins, 'ROUTES', {('GET', '/p1'): (one, plugins.Route('web:page'))}), \
                mock.patch.object(plugins, 'PREFIXES', (('GET', '/p1/files/', one, 'web:file', plugins.MAX_BODY),)):
            self.assertIsNotNone(plugins.route('GET', '/p1/files/a/b.png'))
            for bad in ('/p1/files/', '/p1/files/../secret', '/p1/files/%2e%2e/x', '/p1/files/a\\b', '/p1/files/a\x00b'):
                self.assertIsNone(plugins.route('GET', bad), bad)
        with mock.patch.object(plugins, 'ALL', [one]), mock.patch.object(plugins, 'on', return_value=True), \
                mock.patch.object(plugins, 'run', return_value=(1, 1)):
            self.assertEqual(plugins.badges(), {'p1': {'dot': True, 'hot': True}})
        with mock.patch.object(plugins, 'ALL', [one]), mock.patch.object(plugins, 'on', return_value=False):
            self.assertEqual(plugins.badges(), {'p1': {'dot': False, 'hot': False}})

    def test_every_address_of_a_plugin_is_checked(self):
        self.put(self.own, 'a1', routes={'GET /a1': 'web:a', 'GET /pins': 'web:a'})
        self.assertIn('/pins', self.scan()[1]['a1'])
        self.put(self.own, 'a2', routes={'GET /a2': 'web:a', 'GET /pins/*': 'web:a'})
        self.assertIn('/pins', self.scan()[1]['a2'])


class Rules(unittest.TestCase):
    def test_every_core_address_is_taken(self):
        heads = {path.split('/')[1] for path in (*routes.GET_EXACT, *routes.POST_EXACT) if path not in plugins.OWNER} - {''}
        self.assertEqual(heads - plugins.TAKEN, set(), '新的核心地址写进 mirror_plugins.TAKEN，免得被插件占走')

    def test_core_notify_kinds_are_taken(self):
        from tower_plugins.notify import bark_switch
        self.assertEqual({bark_switch.ALL, *bark_switch.KINDS} - set(plugins.NOTIFY), plugins.KINDS)

    def test_notify_kinds_and_banners_stay_consistent(self):
        from tower_plugins.notify import bark_switch
        from tower_app.features.web.core import mirror_nav
        self.assertTrue(plugins.KINDS <= {bark_switch.ALL, *bark_switch.KINDS})
        with mock.patch.object(plugins, 'ask_all', return_value=[('demo', [{'text': '告警'}])]):
            data = mirror_nav.nav_data()
        self.assertEqual(data['banners'], {'demo': [{'text': '告警'}]})
        self.assertIsInstance(data['badges'], dict)

    ENTRIES = {'tower_app/features/web/share/guard/hook.py': 'share', 'tower_app/features/web/share/guard/install.py': 'share',
               'tower_app/features/web/share/visitor_cli.py': 'share',
               'tower_app/agent_message_cli.py': 'messages',
               'tower_app/agent_message_mcp.py': 'messages',
               'skills/central-hub/scripts/agent_message_bridge.py': 'messages',
               'skills/central-hub/scripts/agent_message_notify_send.py': 'messages',
               'tower_app/features/coordination/voice/voice_dispatch.py': 'voice',
               'tower_app/features/coordination/voice/voice_testbox.py': 'voice',
               'tower_app/features/coordination/voice/voice_review.py': 'voice',
               'tower_app/tasks.py': 'hub',
               'skills/central-hub/scripts/dispatch_roles.py': 'hub',
               'skills/central-hub/scripts/open_line.py': 'hub',
               'skills/central-hub/scripts/close_line.py': 'hub',
               'skills/central-hub/scripts/close_line_adapter.py': 'hub',
               'skills/central-hub/scripts/merge_small.py': 'hub',
               'skills/central-hub/scripts/hub_awaiting.py': 'hub',
               'skills/central-hub/scripts/hub_board.py': 'hub',
               'skills/central-hub/scripts/hub_ctx_guard.py': 'hub',
               'skills/central-hub/scripts/hub_done.py': 'hub',
               'skills/central-hub/scripts/resident_restart.py': 'hub',
               'tower_app/features/coordination/direct_lane.py': 'hub',
               'tower_app/features/coordination/spawn_child.py': 'hub',
               'tower_app/remote_test/__init__.py': 'remote_test',
               'tower_app/remote_test/__main__.py': 'remote_test',
               'skills/central-hub/scripts/remote_test_grant.py': 'remote_test',
               'skills/central-hub/scripts/ios_reinstall.py': 'ios_build',
               'tower_app/desktop_monitor/cli.py': 'desktop_monitor',
               'skills/central-hub/scripts/auto_park.py': 'parking',
               'skills/central-hub/scripts/park_start.py': 'parking',
               'skills/central-hub/scripts/park_receipt_cli.py': 'parking',
               'skills/central-hub/scripts/handover_cli.py': 'handover',
               'tower_app/features/biz/quota/mirror_line_cost.py': 'quota',
               'tower_app/features/coordination/wechat/cli.py': 'wechat',
               'tower_app/features/coordination/feishu/cli.py': 'feishu_chat',
               'skills/central-hub/scripts/annot.py': 'docs',
               'skills/central-hub/scripts/tg_bark.py': 'notify',
               'skills/central-hub/scripts/tower_remind.py': 'remind',
               'skills/central-hub/scripts/tg_lint.py': 'telegram',
               'skills/central-hub/scripts/tg_reply_guard.py': 'telegram',
               'skills/central-hub/scripts/tg_to_hub.py': 'telegram',
               'skills/central-hub/scripts/tg_topic_ctx.py': 'telegram',
               'skills/central-hub/scripts/tg_topic_push.py': 'telegram',
               'skills/central-hub/scripts/tg_topic_route.py': 'telegram',
               'skills/central-hub/scripts/tunnel_watch.py': 'remote_link',
               'tower_app/features/web/core/mirror_tailscale_watch.py': 'remote_link',
               'tower_app/goal_mcp.py': 'task_list',
               'tower_app/todo_mcp.py': 'live_progress',
               'tower_app/features/sessions/todo/draft_run.py': 'live_progress',
               'skills/central-hub/scripts/todo_nudge.py': 'live_progress'}   # 插件自己的命令行入口、旧路径转接：按固定路径被调用，跟插件一起删

    def test_core_never_names_a_plugin(self):
        names = [file.parent.name for folder in (REPO / 'tower_plugins', MINE) for file in folder.glob('*/plugin.json')]   # 自己装的也算
        files = [*(REPO / 'tower_app').rglob('*.py'), *(REPO / 'skills').rglob('*.py')]
        bad = [f'{path.relative_to(REPO)} -> {name}' for path in files for text in [path.read_text(encoding='utf-8')] for name in names
               if self.ENTRIES.get(str(path.relative_to(REPO))) != name and (f'tower_plugins.{name}' in text or f'tower_plugins import {name}' in text)]
        self.assertEqual(bad, [])


class Switch(FeatureFile):
    def setUp(self):
        super().setUp()
        self.one = plugins.parse('hello', {**GOOD, 'start': 'web:go', 'stop': 'web:halt'})
        self.enterContext(mock.patch.object(plugins, 'ALL', [self.one]))
        self.enterContext(mock.patch.object(plugins, '_trouble', {}))
        self.enterContext(mock.patch.object(plugins, '_live', True))
        self.enterContext(mock.patch('builtins.print'))

    def test_turning_off_and_on(self):
        self.set('{"creator": false}')
        with mock.patch.object(plugins, 'run', return_value=3) as run:
            self.assertEqual(plugins.badges(), {'hello': 3})
            run.reset_mock()
            self.assertEqual(plugins.post({'id': 'hello', 'on': False})[0], 200)
            self.assertEqual((json.loads(self.file.read_text()), plugins.badges()), ({'creator': False, 'hello': False}, {'hello': 0}))
            plugins.post({'id': 'hello', 'on': True})
            self.assertEqual([call.args[1] for call in run.call_args_list], ['web:halt', 'web:go'])
        self.assertEqual(json.loads(self.file.read_text()), {'creator': False})

    def test_bad_requests_change_nothing(self):
        for data in (None, [], {'id': 'hello'}, {'id': 'hello', 'on': 1}, {'id': 'creator', 'on': False}, {'id': ['hello'], 'on': True}):
            self.assertEqual(plugins.post(data)[0], 400, data)
        self.assertFalse(self.file.exists())
        self.set('{broken')
        with mock.patch.object(plugins.fail_log, 'note'):
            self.assertEqual(plugins.post({'id': 'hello', 'on': False})[0], 500)
        self.assertEqual(self.file.read_text(), '{broken', '坏文件不覆盖')

    def test_failing_plugin_is_noted_not_spread(self):
        with mock.patch.object(plugins.fail_log, 'note'), mock.patch.object(plugins.importlib, 'import_module', side_effect=RuntimeError('坏了')):
            self.assertEqual(plugins.badges(), {'hello': 0})
            plugins.start()
        self.assertEqual(json.loads(plugins.listing('t'))['trouble'], {'hello': 'RuntimeError：坏了'})

    def test_panel_lists_good_and_bad(self):
        with mock.patch.object(plugins, 'BAD', {'x"y': '<坏>'}):
            page = ui.body()
        self.assertIn('<li class="plg" data-id="hello"', page)
        self.assertIn('没装上', page)
        self.assertIn('&lt;坏&gt;', page)
        self.assertNotIn('<坏>', page)
        self.assertNotIn('x"y', page, '文件夹名也要转义')

    def test_page_says_who_stops_too(self):
        rows = [plugins.parse(name, {'id': name, 'name': name.upper(), 'api': 1, 'requires': needs}) for name, needs in (('c1', []), ('b1', ['c1']), ('a1', ['b1']))]
        with mock.patch.object(plugins, 'ALL', rows):
            self.assertEqual([one.id for one in plugins.dependents('c1')], ['b1', 'a1'])
            page = ui.body()
        c1, a1 = (page.split(f'<li class="plg" data-id="{name}"')[1].split('<li class="plg"')[0] for name in ('c1', 'a1'))
        self.assertIn('data-go="a1"', c1.split('关掉它，这些也会停')[1])
        self.assertIn('data-go="b1"', a1.split('要和它们一起用')[1])
        self.assertNotIn('关掉它，这些也会停', a1)

    def test_broken_settings_panel_only_loses_its_button(self):
        one = plugins.parse('p1', {'id': 'p1', 'name': 'P', 'api': 1, 'provides': {'settings.panel': 'web:it'}})
        with mock.patch.object(plugins, 'ALL', [one]), mock.patch.object(ui.fail_log, 'note') as note:
            with mock.patch.object(plugins, 'run', side_effect=RuntimeError('坏了')):
                self.assertNotIn('data-set', ui.body())
            note.assert_called_once()
            for cat in (5, ['x'], None):
                with mock.patch.object(plugins, 'run', return_value={'cat': cat}):
                    self.assertNotIn('data-set', ui.body())
            with mock.patch.object(plugins, 'run', return_value={'cat': 'voice', 'html': ''}):
                self.assertIn('data-set="voice"', ui.body())
            self.set('{"p1": false}')
            with mock.patch.object(plugins, 'run') as run:
                self.assertNotIn('data-set', ui.body())
            run.assert_not_called()


class Together(FeatureFile):
    """c1 <- b1 <- a1：关底下的先问，一起关；开上面的一起开。"""

    def setUp(self):
        super().setUp()
        rows = [plugins.parse(name, {'id': name, 'name': name.upper(), 'api': 1, 'start': 'web:go', 'stop': 'web:halt', 'requires': needs, 'provides': {f'{name[0]}.it': 'web:it'}})
                for name, needs in (('c1', []), ('b1', ['c1']), ('a1', ['b1']), ('z1', []))]
        for name, value in (('ALL', rows), ('_trouble', {}), ('_live', True)):
            self.enterContext(mock.patch.object(plugins, name, value))
        self.enterContext(mock.patch('builtins.print'))
        self.run_ = self.enterContext(mock.patch.object(plugins, 'run', return_value='给'))

    def calls(self):
        got = [(call.args[0].id, call.args[1]) for call in self.run_.call_args_list]
        self.run_.reset_mock()
        return got

    def test_off_asks_first_then_stops_from_the_top(self):
        self.assertEqual(plugins.post({'id': 'c1', 'on': False}), (409, '{"also": ["B1", "A1"]}'))
        self.assertFalse(self.file.exists())
        self.assertEqual(plugins.post({'id': 'c1', 'on': False, 'all': True})[0], 200)
        self.assertEqual(self.calls(), [('a1', 'web:halt'), ('b1', 'web:halt'), ('c1', 'web:halt')])
        self.assertEqual(json.loads(self.file.read_text()), {'a1': False, 'b1': False, 'c1': False})
        self.assertEqual(plugins.post({'id': 'a1', 'on': True})[0], 200)
        self.assertEqual(self.calls(), [('c1', 'web:go'), ('b1', 'web:go'), ('a1', 'web:go')])
        self.assertEqual(json.loads(self.file.read_text()), {})
        self.assertEqual(plugins.post({'id': 'a1', 'on': False})[0], 200)

    def test_core_asks_only_the_ones_in_use(self):
        self.assertEqual((plugins.ask('a.it', 1), plugins.ask('no.body', default=7)), ('给', 7))
        self.assertEqual(plugins.ask_all('a.it', 1), [('a1', '给')])
        self.assertEqual(plugins.ask_all('no.body'), [])
        self.set('{"c1": false}')   # 手改文件只关了底下的
        self.calls()
        self.assertEqual((plugins.ask('a.it', default=0), plugins.ask('z.it'), plugins.ask('a.it', off=True)), (0, '给', '给'))   # off：关掉的也问，保护用
        self.assertEqual((plugins.ask_all('a.it'), plugins.ask_all('z.it')), ([], [('z1', '给')]))
        self.run_.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            plugins.ask('z.it')
        self.assertEqual((plugins.ask_all('z.it'), plugins.ask('z.it', default=5, safe=True)), ([], 5))   # 摆设坏了不拖累页面

    def test_active_key_tracks_enabled_plugins(self):
        self.assertEqual(plugins.active_key(), ('c1', 'b1', 'a1', 'z1'))
        self.set('{"c1": false}')
        self.assertEqual(plugins.active_key(), ('z1',))
        self.set('{}')
        self.assertEqual(plugins.active_key(), ('c1', 'b1', 'a1', 'z1'))

    def test_built_in_entries_keep_their_usual_places(self):
        """公司在讲解页前面；常用位默认是机器人、讲解页、管家、问题记录，没装的由额度、待办、指挥补上。"""
        from tower_app.features.web.core import mirror_nav, mirror_ui_dock as dock
        order = [path for path, *_ in mirror_nav.TABS]
        if has("company"):
            self.assertLess(order.index("/c"), order.index("/docs"))
        self.assertEqual(dock.DEFAULT, here(("docs", "steward", "issues", "quota", "todo", "command"))[:4])
        self.assertEqual(dock.TABS, here(("docs", "steward", "quota", "todo"))[:3])

    def test_only_declared_subpages_reload_after_restart(self):
        self.assertIn("/docs/r", plugins.RELOAD_PAGES)
        self.assertNotIn("/steward/watch", plugins.RELOAD_PAGES)  # 配对页自己刷新会丢掉正显示的配对信息

    def test_place_resolves_after_across_plugins(self):
        a = plugins.parse('a1', {'id': 'a1', 'name': 'A', 'api': 1, 'nav': {'path': '/a1', 'after': '/b1'}, 'routes': {'GET /a1': 'web:a'}})
        b = plugins.parse('b1', {'id': 'b1', 'name': 'B', 'api': 1, 'nav': {'path': '/b1', 'after': '/x'}, 'routes': {'GET /b1': 'web:b'}})
        with mock.patch.object(plugins, 'ALL', [a, b]):
            got = plugins.place(('/x', '/y'), lambda one: one.nav['path'], key=lambda p: p)
        self.assertEqual(got, ('/x', '/b1', '/a1', '/y'))


class Events(FeatureFile):
    """事件口 tell(事件名, 数据)：开着且登记了 events.<事件名> 的依次收到，单个出错不连累别的和调用方，命令行和 Python 3.9 下可用。"""

    def setUp(self):
        super().setUp()
        self.a = plugins.parse('e1', {'id': 'e1', 'name': '甲', 'api': 1, 'provides': {'events.session_done': 'ev:on_done'}})
        self.b = plugins.parse('e2', {'id': 'e2', 'name': '乙', 'api': 1, 'provides': {'events.session_done': 'ev:on_done', 'events.remind_due': 'ev:on_due'}})
        self.c = plugins.parse('e3', {'id': 'e3', 'name': '丙', 'api': 1, 'requires': ['e1'], 'provides': {'events.session_done': 'ev:on_done'}})
        self.enterContext(mock.patch.object(plugins, 'ALL', [self.a, self.b, self.c]))
        self.enterContext(mock.patch.object(plugins, '_trouble', {}))
        self.enterContext(mock.patch.object(plugins, '_live', False))

    def test_tell_delivers_to_enabled_subscribers_in_order_with_isolated_dict(self):
        seen = []

        def fake_run(plugin, call, payload):
            seen.append((plugin.id, call, dict(payload)))
            payload['mutated_by'] = plugin.id

        with mock.patch.object(plugins, 'run', side_effect=fake_run):
            count = plugins.tell('session_done', {'pane': 'p1'})
        self.assertEqual(count, 3)
        self.assertEqual(seen, [
            ('e1', 'ev:on_done', {'pane': 'p1'}),
            ('e2', 'ev:on_done', {'pane': 'p1'}),
            ('e3', 'ev:on_done', {'pane': 'p1'}),
        ])
        self.set('{"e1": false}')
        seen.clear()
        with mock.patch.object(plugins, 'run', side_effect=fake_run):
            count = plugins.tell('session_done', {'pane': 'p2'})
        self.assertEqual(count, 1)
        self.assertEqual([row[0] for row in seen], ['e2'])

    def test_tell_no_subscriber_or_bad_event_is_noop(self):
        with mock.patch.object(plugins, 'run') as run_:
            self.assertEqual(plugins.tell('nobody_listens', {'x': 1}), 0)
            self.assertEqual(plugins.tell('', {'x': 1}), 0)
            self.assertEqual(plugins.tell(None, {'x': 1}), 0)
        run_.assert_not_called()

    def test_tell_error_or_refused_never_stops_others_or_caller(self):
        seen = []

        def fake_run(plugin, call, payload):
            if plugin.id == 'e1':
                plugins.note(plugin, RuntimeError('boom'))
                raise RuntimeError('boom')
            if plugin.id == 'e2':
                raise plugins.Refused('muted')
            seen.append((plugin.id, payload))

        with mock.patch.object(plugins.fail_log, 'note') as noted, \
                mock.patch.object(plugins, 'run', side_effect=fake_run):
            count = plugins.tell('session_done', {'pane': 'p3'})
        self.assertIs(count, False)  # 有人出错：告诉调用方没全送到
        self.assertEqual(seen, [('e3', {'pane': 'p3'})])
        self.assertIn('e1', plugins._trouble)
        self.assertNotIn('e2', plugins._trouble)
        noted.assert_called_once()

    def test_tell_works_in_cli_and_python39_without_server(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        plug = tmp / 'plugins' / 'evdemo'
        plug.mkdir(parents=True)
        (plug / '__init__.py').touch()
        (plug / 'plugin.json').write_text(json.dumps({
            'id': 'evdemo', 'name': '演示', 'api': 1,
            'provides': {'events.notify': 'ev:on_notify'},
        }), encoding='utf-8')
        out = tmp / 'got.json'
        (plug / 'ev.py').write_text(
            'import json, pathlib\n'
            'def on_notify(data):\n'
            f'    pathlib.Path({str(out)!r}).write_text(json.dumps(data), encoding="utf-8")\n',
            encoding='utf-8',
        )
        env = {k: v for k, v in os.environ.items() if k not in ('TOWER_PLUGINS_DIR', 'TOWER_FEATURES_FILE')}
        env['TOWER_PLUGINS_DIR'] = str(tmp / 'plugins')
        (tmp / 'features.json').write_text('{"notify": false}')  # 自带的通知插件会真推手机，这里只看演示插件
        env['TOWER_FEATURES_FILE'] = str(tmp / 'features.json')
        code = 'import tower_app.features.web.core.mirror_plugins as p; print(p.tell("notify", {"title": "t", "body": "b"}))'
        for py in (sys.executable, '/usr/bin/python3'):
            if not Path(py).exists():
                continue
            if out.exists():
                out.unlink()
            res = subprocess.run([py, '-c', code], cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, f'{py}: {res.stderr}')
            self.assertEqual(res.stdout.strip(), '1', f'{py}: {res.stdout}')
            self.assertEqual(json.loads(out.read_text(encoding='utf-8')), {'title': 't', 'body': 'b'})


class Raw(Base):
    """插件自己读请求、自己回；写了 open 的不走登录，但主机名、开关、预览仍由核心把着。"""

    def setUp(self):
        super().setUp()
        one = plugins.parse('zed', {'id': 'zed', 'name': '泽', 'api': 1, 'routes': {
            'GET /zed': {'call': 'web:page', 'raw': True}, 'GET /zed/open': {'call': 'web:page', 'raw': True, 'open': True},
            'POST /zed/open': {'call': 'web:page', 'raw': True, 'open': True}, 'POST /zed/lock': {'call': 'web:page', 'raw': True, 'preview': 'TOWER_ZED_FILE'}}})
        rows = {where: (one, route) for where, route in one.routes.items()}
        self.on = True
        self.enterContext(mock.patch.object(plugins, 'on', side_effect=lambda _: self.on))
        self.enterContext(mock.patch.dict(plugins.ROUTES, rows))
        self.enterContext(mock.patch.dict(plugins.OPEN, {where: row for where, row in rows.items() if row[1].open}))
        self.enterContext(mock.patch.dict(routes.GET_EXACT, {'/zed': '_g_plugin'}))
        self.run_ = self.enterContext(mock.patch.object(plugins, 'run', side_effect=lambda plugin, call, handler, path, more: handler.reply(200, 'raw ' + path, 'text/plain')))

    def test_open_addresses(self):
        with mock.patch.object(srv.tunnel_auth, 'gate', return_value=False):
            self.assertEqual([self.req(way, path)[0] for way, path in (('GET', '/zed/open'), ('POST', '/zed/open'), ('GET', '/zed'), ('GET', '/zed/open?x=1'))], [200, 200, 404, 404])
            self.on = False
            self.assertEqual([self.req(way, '/zed/open')[0] for way in ('GET', 'POST')], [404, 404])
        self.on = True
        self.run_.reset_mock()
        with mock.patch.dict(os.environ, {'TOWER_PREVIEW': '1'}):
            self.assertEqual([self.req(way, '/zed/open')[0] for way in ('GET', 'POST')], [403, 403])
            self.assertFalse(srv.mirror_preview.post_allowed('/zed/lock'))
            with mock.patch.dict(os.environ, {'TOWER_ZED_FILE': '/tmp/x'}):
                self.assertTrue(srv.mirror_preview.post_allowed('/zed/lock'))
        self.run_.assert_not_called()

    def test_refusing_or_hanging_up_is_not_a_fault(self):
        self.assertEqual(self.req('GET', '/zed')[0], 200)
        one = plugins.parse('zed', {'id': 'zed', 'name': '泽', 'api': 1})
        for error in (plugins.Refused('不行'), BrokenPipeError()):
            self.run_.side_effect = None
            with mock.patch('importlib.import_module', side_effect=error), mock.patch.object(plugins, '_trouble', {}) as trouble, self.assertRaises(type(error)):
                RUN(one, 'web:page')
            self.assertEqual(trouble, {})


class Real(unittest.TestCase):
    """整个仓库拷一份真跑。"""

    def board(self, code, *names, keep=False):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'repo'
        base_skip = shutil.ignore_patterns('__pycache__', 'node_modules')
        skip = shutil.ignore_patterns('__pycache__', 'node_modules', *(() if keep else [one.name for one in (REPO / 'tower_plugins').iterdir() if one.is_dir()]))
        for name in ('tower_app', 'skills', 'tower_plugins'):
            shutil.copytree(REPO / name, root / name, ignore=skip if name == 'tower_plugins' else base_skip)
        for name, change in names:
            shutil.copytree(HELLO, root / '.local/plugins' / name)
            if change:
                change(root / '.local/plugins' / name)
        env = {key: value for key, value in os.environ.items() if key not in ('TOWER_PLUGINS_DIR', 'TOWER_FEATURES_FILE')} | {'TOWER_MIRROR_KEY_FILE': 'key'}
        done = subprocess.run([sys.executable, '-c', 'import sys;sys.path[:0]=[".","skills/central-hub/scripts"]\n' + SERVE + textwrap.dedent(code)], cwd=root, env=env,
                              capture_output=True, text=True, timeout=90)
        self.assertEqual((done.returncode, done.stdout.strip()[-2:]), (0, 'ok'), done.stderr[-2500:])

    def test_core_runs_with_no_plugin_at_all(self):
        self.board('''
            assert (plugins.ALL, plugins.BAD) == ([], {})
            for path in ("/s", "/nav.json", "/plugins/m"):
                assert ask("GET", path)[0] == 200, path
            assert ask("GET", "/perf.json")[0] == ask("GET", "/todo")[0] == 404
            assert json.loads(ask("GET", "/plugins/m")[1])["html"] == ""
            print("ok")''')

    def test_dropping_in_a_folder_is_enough(self):
        self.board('''
            home = ask("GET", "/s")[1]
            assert '<a href="/hello"' in home and '<li class="plg" data-id="hello"' in json.loads(ask("GET", "/plugins/m")[1])["html"]
            code, page = ask("GET", "/hello")
            assert code == 200 and "点了" in page and 'aria-current=page aria-label="示例"' in page
            assert ask("POST", "/hello/add")[0] == 403
            token = json.loads(ask("GET", "/plugins/m")[1])["token"]
            assert json.loads(ask("POST", "/hello/add", token)[1]) == {"count": 1}
            assert json.loads(ask("GET", "/nav.json")[1])["badges"]["hello"] == 1
            assert ask("GET", "/hello?embed=1")[0] == 200
            assert ask("POST", "/plugins", token, {"id": "hello", "on": False})[0] == 200
            assert ask("GET", "/hello")[0] == ask("POST", "/hello/add", token)[0] == 404
            assert '<a href="/hello"' not in ask("GET", "/s")[1]
            assert ask("POST", "/plugins", token, {"id": "hello", "on": True})[0] == 200
            assert ask("GET", "/hello")[0] == 200
            print("ok")''', ('hello', None))

    def test_own_copy_of_a_bundled_plugin_runs_its_own_code(self):
        def change(folder):
            text = (folder / 'plugin.json').read_text().replace('hello', folder.name)
            (folder / 'plugin.json').write_text(text)
            (folder / 'web.py').write_text((folder / 'web.py').read_text().replace('点了', '我自己的'))
        name = next(one.id for one in plugins.ALL if not one.own and one.nav)
        self.board(f'assert "我自己的" in ask("GET", "/{name}")[1]\nprint("ok")', (name, change), keep=True)

    def test_crashing_code_only_breaks_its_own_page(self):
        self.board('''
            assert ask("GET", "/s")[0] == ask("GET", "/nav.json")[0] == 200
            code, text = ask("GET", "/hello")
            assert code == 500 and "其他功能不受影响" in text
            assert "SyntaxError" in json.loads(ask("GET", "/plugins/m")[1])["trouble"]["hello"]
            print("ok")''', ('hello', lambda folder: (folder / 'web.py').write_text('def (')))


SERVE = '''
import http.client, json, threading
from unittest import mock
open("key", "w").write("k" * 48)
import mirror_server
from tower_app.features.web.core import mirror_features as features, mirror_nav as nav, mirror_plugins as plugins
mock.patch.object(mirror_server.sess.pb, "_herdr", lambda *a: None).start()
server = mirror_server.ThreadingHTTPServer(("127.0.0.1", 0), mirror_server.Handler)
host = "127.0.0.1:%d" % server.server_address[1]
server.hosts = {host}
threading.Thread(target=server.serve_forever, daemon=True).start()
def ask(method, path, token="", data=None):
    link = http.client.HTTPConnection(host, timeout=30)
    link.request(method, path, body=json.dumps(data or {}) if method == "POST" else None, headers={"Origin": "http://" + host, "X-Board-Token": token})
    got = link.getresponse()
    return got.status, got.read().decode()
'''


if __name__ == '__main__':
    unittest.main()
