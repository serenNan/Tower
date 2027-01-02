import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.machine import mirror_perf_parse as parse_mod
from tower_plugins.machine import mirror_perf_procs as procs_mod

G = 1024 ** 3
M = 1024 ** 2


class TestMirrorPerfProcs(unittest.TestCase):
    def test_parse_booted_simulators(self):
        raw = json.dumps({
            'devices': {
                'com.apple.CoreSimulator.SimRuntime.iOS-18-2': [
                    {'udid': 'U1', 'name': 'iPhone 16 Pro', 'state': 'Booted'},
                    {'udid': 'U2', 'name': 'iPhone 15', 'state': 'Shutdown'},
                ],
                'com.apple.CoreSimulator.SimRuntime.iOS-17-5': [
                    {'udid': 'U3', 'name': 'iPhone 16', 'state': 'Booted'},
                ],
            }
        })
        sims = procs_mod.parse_booted_simulators(raw)
        self.assertEqual([s['name'] for s in sims], ['iPhone 16 Pro', 'iPhone 16'])
        self.assertEqual(procs_mod.parse_booted_simulators('bad json'), [])

    def test_is_protected_rules(self):
        my_uid = 501
        self.assertTrue(procs_mod.is_protected(1, '/sbin/launchd', '/sbin/launchd', 0, my_uid))
        self.assertTrue(procs_mod.is_protected(426, '/System/Library/PrivateFrameworks/SkyLight.framework/WindowServer', '', 88, my_uid))
        self.assertTrue(procs_mod.is_protected(100, '/Users/u/.local/bin/claude', 'claude --model sonnet', my_uid, my_uid))
        self.assertTrue(procs_mod.is_protected(101, '/usr/local/bin/codex', 'codex -m o3', my_uid, my_uid))
        self.assertTrue(procs_mod.is_protected(102, 'agy', 'agy', my_uid, my_uid))
        self.assertTrue(procs_mod.is_protected(103, '/opt/homebrew/bin/herdr', 'herdr', my_uid, my_uid))
        self.assertTrue(procs_mod.is_protected(104, '/Users/u/Applications/Tower.app/Contents/MacOS/Tower', '', my_uid, my_uid))
        self.assertTrue(procs_mod.is_protected(105, '/opt/homebrew/bin/python3', 'python3 mirror_server.py', my_uid, my_uid))
        self.assertTrue(procs_mod.is_protected(106, '/bin/zsh', '-zsh', my_uid, my_uid))
        # 普通脚本与编译任务不被保护
        self.assertFalse(procs_mod.is_protected(200, '/opt/homebrew/bin/python3', 'python3 /tmp/diag.py', my_uid, my_uid))
        self.assertFalse(procs_mod.is_protected(201, '/usr/bin/swift-frontend', 'swift-frontend -c Foo.swift', my_uid, my_uid))
        self.assertFalse(procs_mod.is_protected(202, '/bin/zsh', 'zsh -c "pytest -n 4"', my_uid, my_uid))

    def test_parse_negative_uid_nobody_is_protected(self):
        rows = parse_mod.parse_ps('49525 -2 4096 80.0 0:12.34 /usr/libexec/dhcp6d\n')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['uid'], -2)
        self.assertEqual(rows[0]['comm'], '/usr/libexec/dhcp6d')
        self.assertTrue(procs_mod.is_protected(rows[0]['pid'], rows[0]['comm'], rows[0]['comm'], rows[0]['uid'], 501))

    def test_analyze_groups_apps_sessions_and_scripts(self):
        my_uid = 501
        uuid = '11111111-2222-3333-4444-555555555555'
        procs = [
            {'pid': 10, 'uid': 88, 'rss': 120 * M, 'cpu': 35.0, 'time': 100.0, 'name': 'WindowServer', 'comm': '/System/Library/PrivateFrameworks/WindowServer'},
            {'pid': 20, 'uid': my_uid, 'rss': 200 * M, 'cpu': 2.0, 'time': 50.0, 'name': 'claude', 'comm': '/Users/u/.local/bin/claude'},
            {'pid': 21, 'uid': my_uid, 'rss': 80 * M, 'cpu': 78.5, 'time': 90.0, 'name': 'node', 'comm': '/opt/homebrew/bin/node'},
            {'pid': 30, 'uid': my_uid, 'rss': 1800 * M, 'cpu': 12.0, 'time': 40.0, 'name': 'python3', 'comm': '/opt/homebrew/bin/python3'},
            {'pid': 40, 'uid': my_uid, 'rss': 600 * M, 'cpu': 4.0, 'time': 20.0, 'name': 'OrbStack Helper', 'comm': '/Applications/OrbStack.app/Contents/Frameworks/OrbStack Helper.app/Contents/MacOS/OrbStack Helper'},
            {'pid': 50, 'uid': my_uid, 'rss': 900 * M, 'cpu': 1.0, 'time': 10.0, 'name': 'launchd_sim', 'comm': '/Library/Developer/CoreSimulator/launchd_sim'},
        ]
        args = {
            20: f'/Users/u/.local/bin/claude /private/tmp/claude-501/proj/{uuid}/run',
            21: 'node /private/tmp/perf-diag/diag.mjs',
            30: 'python3 -m pytest -n 4 /Users/u/Projects/Tower/.claude/worktrees/my-feat/tests',
            40: '/Applications/OrbStack.app/Contents/Frameworks/OrbStack Helper.app/Contents/MacOS/OrbStack Helper',
            50: 'launchd_sim /Users/u/Library/Developer/CoreSimulator/Devices/U1/data/var/run/launchd_bootstrap.plist',
        }
        tree = {10: (1, 0), 20: (1, 0), 21: (20, 0), 30: (1, 0), 40: (1, 0), 50: (1, 0)}
        memory = {p['pid']: p['rss'] for p in procs}
        labels = {uuid: '#D 会话列表自动排序'}
        sims = [{'udid': 'U1', 'name': 'iPhone 16 Pro', 'runtime': 'iOS 18 2'}]

        res = procs_mod.analyze(procs, args, tree, memory, labels, sims, my_uid=my_uid)
        self.assertEqual(res['simulators']['count'], 1)
        self.assertEqual(res['simulators']['devices'], ['iPhone 16 Pro'])

        rows = {entry['id']: entry for entry in res['entries']}
        node = rows['proc:21']
        self.assertIn('diag.mjs', node['detail'])
        self.assertEqual(node['owner'], '#D 会话列表自动排序')
        self.assertTrue(node['session'])
        self.assertEqual(node['action'], {'action': 'proc_stop', 'pid': 21, 'expected_comm': 'node', 'started': 0})
        self.assertFalse(rows['proc:30']['session'])
        self.assertEqual(res['sessions'], {'count': 1, 'memory': 280 * M})

        orb = rows['app:/Applications/OrbStack.app']
        self.assertEqual(orb['action'], {'action': 'app_restart', 'bundle': '/Applications/OrbStack.app'})
        self.assertEqual(orb['secondary_action'], {'action': 'app_quit', 'bundle': '/Applications/OrbStack.app'})
        self.assertEqual(rows['simulators']['action'], {'action': 'simulators_shutdown'})
        self.assertEqual((rows['prot:claude']['kind'], rows['prot:claude']['action']), ('protected', None))

    def _entries(self, rows):
        procs = [{'pid': i, 'uid': 501, 'rss': G, 'cpu': 80.0, 'time': 1.0, 'name': n, 'comm': c}
                 for i, (n, c, _) in enumerate(rows, 10)]
        args = {i: a for i, (_, _, a) in enumerate(rows, 10)}
        tree = {p['pid']: (1, 0) for p in procs}
        return procs_mod.analyze(procs, args, tree, {}, {}, [], my_uid=501)

    def test_script_names_survive_spaces_and_shell_leftovers(self):
        detail = lambda cmd: procs_mod._script_detail('node', cmd)
        self.assertEqual(detail('node /Users/me/Library/Application Support/x/plugin.js --a'), '脚本 plugin.js')
        self.assertEqual(detail('Python /Users/me/Library/Application Support/Tower/remote-test/versions/2.2.3/launch.py'), 'Tower 测试助手')
        self.assertEqual(procs_mod._owner_label(9, {9: (1, 0)}, {9: 'zsh -c cd /p/.claude/worktrees/ihi-wording; python3 a.py'}, {}), '工作区 ihi-wording')

    def test_resident_services_and_session_terminals_are_protected(self):
        rows = [
            ('cloudflared', '/opt/homebrew/bin/cloudflared', '/opt/homebrew/bin/cloudflared tunnel --config /r/.local/cloudflared-named.yml run'),
            ('Python', '/opt/homebrew/bin/Python', 'Python /r/scripts/tunnel_watch.py'),
            ('Python', '/opt/homebrew/bin/Python', 'Python /r/scripts/mirror_server.py --port 8792'),
            ('python', '/r/.venv/bin/python', 'python -u /r/phone-bridge/tg_bridge.py'),
            ('cua-driver', '/Users/u/.local/bin/cua-driver', 'cua-driver mcp'),
            ('ghostty', '/Applications/Ghostty.app/Contents/MacOS/ghostty', '/Applications/Ghostty.app/Contents/MacOS/ghostty'),
        ]
        entries = self._entries(rows)['entries']
        self.assertEqual({e['kind'] for e in entries}, {'protected'})
        self.assertEqual([e for e in entries if e['action']], [])

    def test_daily_chrome_can_restart_others_only_close(self):
        chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
        rows = [('Google Chrome', chrome, chrome), ('Google Chrome', chrome, chrome + ' --remote-debugging-port=9333')]
        got = [(e['action']['action'], (e.get('secondary_action') or {}).get('action')) for e in self._entries(rows)['entries']]
        self.assertEqual(got, [('chrome_restart', 'chrome_close'), ('chrome_close', None)])

    def test_nested_sessions_count_once_and_daemon_is_not_a_session(self):
        procs = [{'pid': pid, 'uid': 501, 'rss': M, 'cpu': 0.0, 'time': 1.0, 'name': name, 'comm': '/b/' + name}
                 for pid, name in ((10, 'claude'), (11, 'zsh'), (12, 'codex'), (13, 'codex'))]
        tree = {10: (1, 0), 11: (10, 0), 12: (11, 0), 13: (1, 0)}
        for order in (procs, procs[::-1]):
            got = procs_mod.analyze(order, {13: 'codex app-server daemon'}, tree, dict.fromkeys(tree, M), {}, [], my_uid=501)
            self.assertEqual(got['sessions'], {'count': 1, 'memory': 4 * M})


if __name__ == '__main__':
    unittest.main()
