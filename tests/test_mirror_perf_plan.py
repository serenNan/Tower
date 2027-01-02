"""机器状态一页式面板：谁进「建议处理」、谁只列出、谁归「不用管」（纯函数，数据全是造的）。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.machine import mirror_perf_plan as plan_mod
from tower_plugins.machine import mirror_perf_procs as procs_mod

G, M, DAY, NOW = 1024 ** 3, 1024 ** 2, 86400, 10_000_000
CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'


def app(name, inner=None):
    return f'/Applications/{name}.app/Contents/MacOS/{inner or name}'


class PlanTests(unittest.TestCase):
    def build(self, rows, alerts=(), sims=(), stuck=()):
        """rows: (pid, ppid, 名字, 可执行路径, 命令行, 内存, 开了几天[, cpu[, uid]])"""
        procs, args, tree, memory = [], {}, {1: (0, NOW - 54 * DAY)}, {}
        for pid, ppid, name, comm, cmd, mem, days, *more in rows:
            procs.append({'pid': pid, 'uid': more[1] if len(more) > 1 else 501, 'rss': 1, 'time': 1.0, 'name': name,
                          'comm': comm, 'cpu': more[0] if more else 0.0})
            args[pid], tree[pid], memory[pid] = cmd or comm, (ppid, NOW - days * DAY), mem
        found = procs_mod.analyze(procs, args, tree, memory, {}, list(sims), my_uid=501)
        return plan_mod.plan(found, list(alerts), tree, args, NOW, stuck)

    def names(self, rows, part='fix', **kw):
        return [r['name'] for r in self.build(rows, **kw)[part]]

    def group(self, got, name):
        return [row for row in got['programs'] if row['group'] == name]

    def test_big_and_long_running_app_is_suggested_with_effect_and_buttons(self):
        got = self.build([(10, 1, 'WeChat', app('WeChat'), '', 2 * G, 15)])['fix'][0]
        self.assertEqual((got['name'], got['memory'], got['started']), ('微信', 2 * G, NOW - 15 * DAY))
        self.assertIn('手机确认', got['note'])
        self.assertEqual(got['buttons'], [{'label': '重启', 'action': {'action': 'app_restart', 'bundle': '/Applications/WeChat.app'}}])

    def test_size_and_age_boundaries(self):
        limit = int(1.5 * G)
        for mem, days, want in ((limit, 3, ['Demo']), (limit - 1, 30, []), (9 * G, 2.9, [])):
            with self.subTest(mem=mem, days=days):
                self.assertEqual(self.names([(10, 1, 'Demo', app('Demo'), '', mem, days)]), want)

    def test_processes_not_yet_in_the_tree_wait_for_the_next_round(self):
        """刚起的还不知道归谁：会话新开的 Chrome 不能当普通应用给出「退出」（那会连日常 Chrome 一起关）。"""
        rows = [('Demo', app('Demo'), 9 * G), ('Google Chrome', CHROME, 2 * G), ('node', '/b/node', 2 * G)]
        procs = [{'pid': 10 + i, 'uid': 501, 'rss': 1, 'cpu': 50.0, 'name': name, 'comm': comm} for i, (name, comm, _) in enumerate(rows)]
        found = procs_mod.analyze(procs, {}, {}, {10 + i: mem for i, (*_, mem) in enumerate(rows)}, {}, [], my_uid=501)
        got = plan_mod.plan(found, [], {}, {}, NOW)
        self.assertEqual((got['fix'], got['programs']), ([], []))
        self.assertEqual(got['unplaced'], 13 * G)  # 归属没齐，历史这一条就不记分类
        self.assertEqual(self.build([(10, 1, 'Demo', app('Demo'), '', G, 1)])['unplaced'], 0)

    def test_app_also_running_inside_a_session_is_left_alone(self):
        rows = [(20, 5, 'claude', '/u/claude', 'claude', M, 1), (21, 20, 'Demo', app('Demo'), '', 100 * M, 1), (30, 1, 'Demo', app('Demo'), '', 2 * G, 9)]
        for order in (rows, rows[::-1]):
            got = self.build(order)
            self.assertEqual(got['fix'], [])
            self.assertEqual({(r['group'], r['name'], r['memory'], len(r['buttons'])) for r in got['programs']},
                             {('apps', 'Demo', 2 * G, 0), ('sessions', 'Demo', 100 * M, 0)})  # 各算各的，两行都不能关
            self.assertIn('会话也在用', self.group(got, 'apps')[0]['note'])

    def test_tower_total_keeps_its_own_part_when_a_session_runs_a_copy(self):
        rows = [(20, 5, 'claude', '/u/claude', 'claude', M, 1), (21, 20, 'Python', '/b/Python', 'Python /w/mirror_server.py', 100 * M, 1),
                (30, 1, 'Python', '/b/Python', 'Python /r/mirror_server.py', 400 * M, 9)]
        got = self.build(rows)
        self.assertEqual((got['totals']['tower'], got['totals']['sessions']), (400 * M, 101 * M))
        self.assertEqual([(r['name'], r['memory']) for r in self.group(got, 'tower')], [('Tower 后台', 400 * M)])

    def test_leftover_test_means_it_is_really_running_tests(self):
        for want, cmd in ((1, 'python3 -m pytest t'), (1, 'python3 -m unittest tests.test_x'), (0, 'python3 -m http.server -d /tmp/pytest-of-user/x'),
                          (0, 'python3 serve.py --title unittest')):
            got = self.build([(11, 1, 'python3', '/opt/homebrew/bin/python3', cmd, 90 * M, 2)])
            self.assertEqual(len(got['fix']), want, cmd)
            self.assertNotIn('测试', ''.join(row['name'] for row in got['programs'] if not want), cmd)

    def test_totals_cover_everything_once(self):
        rows = [(20, 5, 'claude', '/u/claude', 'claude', 3 * G, 1), (30, 1, 'Demo', app('Demo'), '', 2 * G, 1), (31, 1, 'Tiny', app('Tiny'), '', 50 * M, 1),
                (40, 1, 'WindowServer', '/System/Library/x/WindowServer', '', G, 1), (50, 1, 'Python', '/b/Python', 'Python /r/mirror_server.py', 400 * M, 9)]
        self.assertEqual(self.build(rows)['totals'], {'system': G, 'sessions': 3 * G, 'apps': 2 * G + 50 * M, 'tower': 400 * M})

    def test_totals_split_an_app_used_by_a_session_and_count_simulators_once(self):
        sim = '/Library/Developer/CoreSimulator/Volumes/iOS/x/SpringBoard'
        rows = [(20, 5, 'claude', '/u/claude', 'claude', G, 1), (21, 20, 'Demo', app('Demo'), '', 100 * M, 1), (30, 1, 'Demo', app('Demo'), '', 2 * G, 9),
                (60, 1, 'SpringBoard', sim, '', 300 * M, 1), (61, 20, 'SpringBoard', sim, '', 200 * M, 1)]
        want = {'system': 0, 'sessions': G + 300 * M, 'apps': 2 * G + 300 * M, 'tower': 0}
        for sims in ((), ({'name': 'iPhone'},)):  # 没有开机的设备、进程又少时，模拟器不单列，但占用不能漏
            got = self.build(rows, sims=sims)
            self.assertEqual(got['totals'], want)
            self.assertEqual(got['by_app'], {'Demo': 2 * G, '手机模拟器': 300 * M})  # 会话里的那份退不退出，外面这份都不变

    def test_apple_python_is_a_script_not_an_app(self):
        """整包退出会把用同一个解释器的别的脚本一起停掉。"""
        for root in ('/Applications/Xcode.app/Contents/Developer', '/Library/Developer/CommandLineTools'):
            comm = root + '/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python'
            rows = self.build([(11, 5, 'Python', comm, comm + ' a.py', 200 * M, 2)])['programs']
            self.assertEqual([b['action']['action'] for b in rows[0]['buttons']], ['proc_stop'])

    def test_lark_and_daily_chrome_use_their_own_lines_regardless_of_age(self):
        for name, comm, cmd, line in (('Feishu', app('Lark', 'Feishu'), '', 4 * G), ('Google Chrome', CHROME, CHROME, 8 * G)):
            with self.subTest(name=name):
                self.assertEqual(len(self.names([(10, 1, name, comm, cmd, line, 0.1)])), 1)
                self.assertEqual(self.names([(10, 1, name, comm, cmd, line - 1, 30)]), [])

    def test_input_method_is_suggested_early_and_only_restart(self):
        comm = '/Library/Input Methods/DoubaoIme.app/Contents/MacOS/DoubaoIme'
        got = self.build([(10, 1, 'DoubaoIme', comm, '', 500 * M, 0.5)])['fix'][0]
        self.assertEqual((got['name'], [b['label'] for b in got['buttons']]), ('豆包输入法', ['重启']))
        self.assertEqual(self.names([(10, 1, 'DoubaoIme', comm, '', 499 * M, 30)]), [])
        busy = self.build([(10, 1, 'DoubaoIme', comm, '', 499 * M, 30)])['programs'][0]
        self.assertEqual([b['label'] for b in busy['buttons']], ['重启'])  # 输入法退出了就没法打字

    def test_databases_in_orbstack_never_suggested_but_listed_with_warning(self):
        got = self.build([(10, 1, 'OrbStack', app('OrbStack'), '', 6 * G, 40)])
        self.assertEqual(got['fix'], [])
        self.assertIn('数据库', got['programs'][0]['note'])
        self.assertEqual(got['programs'][0]['buttons'], [])  # 重启、退出的都只是界面，点了也省不下来

    def test_abandoned_search_and_test_are_suggested(self):
        rows = [(10, 1, 'grep', 'grep', 'grep -rl TOKEN .', 140 * M, 20),
                (11, 1, 'python3', '/opt/homebrew/bin/python3', 'python3 -m pytest tests', 90 * M, 2)]
        got = self.build(rows)['fix']
        self.assertEqual([r['name'] for r in got], ['残留搜索命令', '残留测试'])
        self.assertEqual(got[0]['buttons'][0]['action'], {'action': 'proc_stop', 'pid': 10, 'expected_comm': 'grep', 'started': NOW - 20 * DAY})

    def test_not_abandoned_enough_or_possibly_in_use_is_not_suggested(self):
        cases = {'父进程还在': (10, 9, 'grep', 'grep', 'grep -r x .', 140 * M, 20),
                 '不到一天': (10, 1, 'grep', 'grep', 'grep -r x .', 140 * M, 0.9),
                 '太小': (10, 1, 'grep', 'grep', 'grep -r x .', 49 * M, 20),
                 '临时脚本可能有会话在用': (10, 1, 'node', '/opt/homebrew/bin/node', 'node /private/tmp/a/diag.mjs', 3 * G, 20),
                 '服务': (10, 1, 'node', '/opt/homebrew/bin/node', 'node /w/server.js', 3 * G, 20),
                 '自动化浏览器': (10, 1, 'Google Chrome', CHROME, CHROME + ' --remote-debugging-port=9333', 3 * G, 20)}
        for why, row in cases.items():
            with self.subTest(why):
                self.assertEqual(self.names([(9, 1, 'zsh', '/bin/zsh', '-zsh', 1, 30), row]), [])

    def test_unstoppable_leftover_moves_out_of_suggestions(self):
        row = (10, 1, 'grep', 'grep', 'grep -rl T .', 140 * M, 20)
        got = self.build([row], stuck={10})
        self.assertEqual(got['fix'], [])
        item = got['programs'][0]
        self.assertEqual((item['name'], item['memory'], item['buttons']), ('残留搜索命令', 140 * M, []))
        self.assertIn('重启电脑', item['note'])
        self.assertEqual(self.names([(*row, 3.0)], stuck={10}), ['残留搜索命令'])  # 还在用 CPU，说明没卡死

    def test_sessions_and_everything_they_started_stay_in_their_own_group(self):
        rows = [(20, 5, 'claude', '/u/.local/bin/claude', 'claude', G, 30), (21, 20, 'zsh', '/bin/zsh', 'zsh -c x', 10 * M, 30),
                (22, 21, 'python3', '/opt/homebrew/bin/python3', 'python3 -m pytest -n 8', 5 * G, 9),
                (23, 20, 'Google Chrome for Testing', '/p/ms-playwright/x/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing', '', 2 * G, 9),
                (24, 5, 'codex', '/opt/homebrew/bin/codex', 'codex -m x', G, 1)]
        got = self.build(rows)
        self.assertEqual((got['fix'], got['totals']['sessions']), ([], 9 * G + 10 * M))
        self.assertEqual([(r['group'], r['name'], r['memory'], r['buttons']) for r in got['programs']],
                         [('sessions', 'pytest 测试（-n 8）', 5 * G, []), ('sessions', '测试浏览器', 2 * G, []),
                          ('sessions', 'Claude 会话', G, []), ('sessions', 'Codex 会话', G, [])])

    def test_terminal_hosting_sessions_is_protected(self):
        for name in ('Ghostty', 'Terminal', 'iTerm'):
            with self.subTest(name):
                got = self.build([(10, 1, name, app(name), '', 3 * G, 50)])
                self.assertEqual((got['fix'], got['totals']['system']), ([], 3 * G))
                self.assertEqual([(r['group'], r['buttons']) for r in got['programs']], [('system', [])])

    def test_profile_chrome_is_named_and_not_mistaken_for_daily(self):
        cmd = CHROME + ' --user-data-dir=/Users/u/.local/share/app-profile/work'
        got = self.build([(10, 1, 'Google Chrome', CHROME, CHROME, 2 * G, 1), (11, 1, 'Google Chrome', CHROME, cmd, G, 1)])
        self.assertEqual([r['name'] for r in got['programs']], ['你的 Chrome', '独立资料夹 Chrome'])
        self.assertEqual([b['label'] for b in got['programs'][1]['buttons']], ['关掉'])

    def test_programs_sorted_floor_and_buttons(self):
        rows = [(10, 1, 'QQ', app('QQ'), '', 800 * M, 1), (11, 1, 'Code', app('Visual Studio Code', 'Code'), '', 1300 * M, 13),
                (12, 1, 'Tiny', app('Tiny'), '', 99 * M, 13), (13, 1, 'node', '/b/node', 'node /w/server.js', 600 * M, 3)]
        got = self.build(rows)['programs']
        self.assertEqual([r['name'] for r in got], ['VS Code', 'QQ', '脚本 server.js'])
        self.assertEqual([[b['label'] for b in r['buttons']] for r in got], [['重启', '退出'], ['重启', '退出'], ['停止']])

    def test_suggested_ones_are_listed_too_with_every_button(self):
        got = self.build([(10, 1, 'WeChat', app('WeChat'), '', 2 * G, 15), (11, 1, 'grep', 'grep', 'grep -r x .', 60 * M, 20)])
        self.assertEqual([(r['name'], [b['label'] for b in r['buttons']]) for r in got['programs']], [('微信', ['重启', '退出']), ('残留搜索命令', ['停止'])])
        self.assertEqual([[b['label'] for b in r['buttons']] for r in got['fix']], [['重启'], ['停止']])

    def test_same_names_without_buttons_are_merged_but_owners_stay_apart(self):
        rows = [(20, 5, 'claude', '/u/claude', 'claude', 200 * M, 9), (21, 5, 'claude', '/u/claude', 'claude', 300 * M, 1)]
        rows += [(30 + i, 20, 'node', '/b/node', f'node /w/worktrees/{name}/s.js', 60 * M, 1, 4.0) for i, name in enumerate(('A-x', 'A-x', 'B-y'))]
        rows += [(40, 1, 'mds', '/usr/libexec/mds', '', 80 * M, 5, 0.0, 0), (41, 1, 'mds_stores', '/usr/libexec/mds_stores', '', 90 * M, 5, 0.0, 0)]
        got = self.build(rows)
        self.assertEqual([(r['name'], r['memory'], r['note']) for r in self.group(got, 'sessions')],
                         [('Claude 会话', 500 * M, '2 个'), ('脚本 s.js', 120 * M, '归属 工作区 A-x · 2 个')])  # B-y 不到线，进末尾合计
        self.assertEqual([(r['name'], r['memory'], r['started']) for r in self.group(got, 'system')], [('聚焦搜索', 170 * M, None)])
        self.assertEqual(len({r['id'] for r in got['programs']}), len(got['programs']))

    def test_every_group_adds_up_to_its_total(self):
        sim = '/Library/Developer/CoreSimulator/Volumes/iOS/x/SpringBoard'
        rows = [(20, 5, 'claude', '/u/claude', 'claude', G, 1), (21, 20, 'Demo', app('Demo'), '', 300 * M, 1), (30, 1, 'Demo', app('Demo'), '', 2 * G, 9),
                (40, 1, 'WindowServer', '/System/Library/x/WindowServer', '', G, 1), (50, 1, 'Python', '/b/Python', 'Python /r/mirror_server.py', 400 * M, 9),
                (60, 1, 'SpringBoard', sim, '', 300 * M, 1), (61, 20, 'SpringBoard', sim, '', 200 * M, 1), (70, 1, 'node', '/b/node', 'node /w/a.js', 150 * M, 1)]
        for sims in ((), ({'name': 'iPhone'},)):
            got = self.build(rows, sims=sims)
            self.assertEqual({key: sum(r['memory'] for r in self.group(got, key)) for key in got['totals']}, got['totals'])

    def test_helpers_are_summed_into_their_app(self):
        rows = [(10, 1, 'WeChat', app('WeChat'), '', G, 5),
                (11, 10, 'Helper', '/Applications/WeChat.app/Contents/Frameworks/Helper.app/Contents/MacOS/Helper', '', G, 1)]
        got = self.build(rows)['fix']
        self.assertEqual([(r['memory'], r['started']) for r in got], [(2 * G, NOW - 5 * DAY)])

    def test_groups_split_tower_and_system_with_plain_names_and_reboot_note(self):
        rows = [(10, 1, 'smd', '/usr/libexec/smd', '', G, 31, 0.0, 0), (11, 1, 'authd', '/System/Library/x/authd', '', 3 * G, 54, 0.0, 0),
                (12, 1, 'Tower', '/Users/u/Applications/Tower.app/Contents/MacOS/Tower', '', 200 * M, 1),
                (13, 1, 'Python', '/opt/homebrew/bin/Python', 'Python /r/mirror_server.py --port 8792', 400 * M, 1)]
        got = self.build(rows)
        self.assertEqual((got['totals']['tower'], got['totals']['system']), (600 * M, 4 * G))
        self.assertEqual([r['name'] for r in self.group(got, 'system')], ['授权服务', '登录项服务'])
        self.assertEqual([r['name'] for r in self.group(got, 'tower')], ['Tower 后台', 'Tower 窗口'])
        self.assertIn('54 天', got['note'])
        self.assertEqual(self.build(rows[:1])['note'], '')

    def test_alerts_become_rows_with_their_own_buttons(self):
        alerts = [{'kind': 'ios_cert', 'level': 'critical', 'pid': 0, 'memory': 0, 'text': '手机 App 证书仅剩 1.5 天 · 建议立即续签'},
                  {'kind': 'finder', 'level': 'warning', 'pid': 7, 'memory': 3 * G, 'text': 'x'},
                  {'kind': 'fseventsd', 'level': 'warning', 'pid': 8, 'memory': 2 * G, 'text': 'x'},
                  {'kind': 'pytest_high_n', 'level': 'warning', 'pid': 9, 'memory': G, 'text': 'x'}]
        got = self.build([(10, 1, 'chronod', '/System/Library/x/chronod', '', G + 1, 3)], alerts=alerts)['fix']
        self.assertEqual([r['name'] for r in got], ['手机 App 证书', '访达', '文件监视服务', '小组件服务'])
        self.assertEqual([(r['buttons'][0].get('action') or {}).get('action') for r in got], ['ios_reinstall', 'finder', 'fseventsd', 'chronod'])
        self.assertIn('第一次要在电脑上输密码', got[2]['note'])
        self.assertIn('去电脑上输', got[2]['buttons'][0]['wait'])
        alerts[2]['authorized'] = True
        row = next(r for r in self.build([], alerts=alerts)['fix'] if r['id'] == 'fseventsd')
        self.assertEqual((row['note'], row['buttons']), ('重启后自动恢复', [{'label': '重启', 'action': {'action': 'fseventsd'}}]))

    def test_booted_simulator_is_suggested(self):
        got = self.build([(10, 1, 'launchd_sim', '/L/CoreSimulator/launchd_sim', '', G, 1)], sims=[{'name': 'iPhone 16'}])['fix'][0]
        self.assertEqual((got['name'], got['buttons'][0]['action']), ('手机模拟器 1 台', {'action': 'simulators_shutdown'}))

    def test_hot_ones_are_listed_even_when_small(self):
        rows = [(10, 1, 'WindowServer', '/System/x/WindowServer', '', M, 1, 40.0, 88), (11, 1, 'QQ', app('QQ'), '', M, 1, 12.0),
                (12, 1, 'Idle', app('Idle'), '', M, 1, 9.9), (13, 1, 'Python', '/b/Python', 'Python /r/mirror_server.py', M, 1, 30.0),
                (14, 1, 'claude', '/u/claude', 'claude', M, 1, 20.0)]
        self.assertEqual({(r['name'], r['cpu'], r['group']) for r in self.build(rows)['programs']},
                         {('屏幕显示', 40.0, 'system'), ('Tower 后台', 30.0, 'tower'), ('Claude 会话', 20.0, 'sessions'), ('QQ', 12.0, 'apps')})

    def test_cpu_is_split_with_the_memory_when_a_session_shares_the_app(self):
        rows = [(20, 5, 'claude', '/u/claude', 'claude', M, 1), (21, 20, 'Demo', app('Demo'), '', G, 1, 70.0), (30, 1, 'Demo', app('Demo'), '', G, 9, 5.0)]
        self.assertEqual({r['group']: r['cpu'] for r in self.build(rows)['programs']}, {'sessions': 70.0, 'apps': 5.0})

    def test_headline_says_state_and_what_to_do(self):
        cases = [((2, 4, [1, 2], False), '内存偏紧 · 建议先处理下面 2 项'), ((4, 4, [], False), '内存吃紧 · 没有该处理的，可以挑不用的退出'),
                 ((1, 4, [], False), '内存正常 · 没有要处理的'), ((1, 21, [], False), '内存正常，电脑正忙 · 没有要处理的'), ((None, 0, [], True), '采集停了，下面是旧数据')]
        for given, want in cases:
            self.assertEqual(plan_mod.headline(*given), want)


if __name__ == '__main__':
    unittest.main()
