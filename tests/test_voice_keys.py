"""通用动作：按键、滚动、点菜单栏、点列表和搜索结果。全用假窗口和假工具，不碰真电脑。"""
import json
import subprocess
import unittest
from pathlib import Path

from tests.test_voice_mac import LARK
from tests.test_voice_press import Hands, button
from tower_plugins.voice.talk import mac
from tower_plugins.voice.talk.mac import keyed, orders, screen

PAGE = dict(role='AXWebArea', label='search-command-bar')


def item(name, at=(0, 100), role='AXRow', actions=(), **more):
    return dict(role=role, label=name, actions=list(actions), enabled=True, frame=dict(x=at[0], y=at[1], w=260, h=32), **more)


class SliderTest(Hands):
    def test_slider_requires_confirmation_and_readback(self):
        from tower_plugins.voice.talk import voice_confirm
        self.inside = [item('进度', role='AXSlider', value='10', placeholder='')]
        command = '调滑块 「进度」 30 在 微信'
        self.assertIn('先解锁', self.say(command, locked=True)['spoken'])
        self.assertIn('确认', self.say(command)['spoken'])
        self.assertFalse(self.done)
        self.assertTrue(mac.confirmed(voice_confirm.current(), lambda: True)['ok'])
        self.assertEqual(self.done, [('set_value', 82, 2, '进度', '30')])
        self.say(command)
        self.inside[0]['value'] = '20'
        self.assertFalse(mac.confirmed(voice_confirm.current(), lambda: True)['ok'])
        self.assertFalse(self.done)

    def test_slider_refuses_ambiguous_or_truncated(self):
        self.inside = [item('进度', role='AXSlider', value='10')]*2
        command = '调滑块 「进度」 30 在 微信'
        self.assertIn('没认准', self.say(command)['spoken'])
        self.inside.pop()
        self.more['truncated'] = True
        self.assertIn('没认准', self.say(command)['spoken'])
        self.assertFalse(self.done)

class Actions(Hands):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.fail_tool = ''
        self.keep_search_bg = False

    def run_(self, args, **more):
        if Path(args[0]).name == 'cua-driver' and args[2] in ('press_key', 'hotkey', 'scroll', 'invoke_menu'):
            name, ask = args[2], json.loads(args[3])
            self.calls.append((name, ask))
            if name == self.fail_tool:
                return subprocess.CompletedProcess(args, 1, '', 'refused')
            if name == 'press_key' and ask.get('key') == 'escape':
                if ask.get('delivery_mode') == 'foreground' or not self.keep_search_bg:
                    self.inside = [button('搜索（⌘＋K）')]
            return subprocess.CompletedProcess(args, 0, json.dumps(dict(effect='unverifiable')), '')
        return super().run_(args, **more)


class OrdersTest(Actions):
    def test_parses_general_actions(self):
        cases = {
            '按键 退出': ('key', 'escape', None),
            '按键 退出 在 飞书': ('key', 'escape', 'Lark'),
            '按键 回车 在 微信': ('key', 'return', 'WeChat'),
            '按键 撤销': ('key', 'undo', None),
            '按键 全选 在 微信': ('key', 'select_all', 'WeChat'),
            '按键 空格': ('key', 'space', None),
            '滚动 向下': ('scroll', 'down', None),
            '滚动 上翻 在 微信': ('scroll', 'page_up', 'WeChat'),
            '滚动 向左': ('scroll', 'left', None),
            '菜单 「文件 > 新建」在 微信': ('menu', ['文件', '新建'], 'WeChat'),
            '菜单 「编辑 → 撤销」': ('menu', ['编辑', '撤销'], None),
            '菜单 「视图 > 缩放 > 放大」在 微信': ('menu', ['视图', '缩放', '放大'], 'WeChat'),
        }
        for text, want in cases.items():
            step, = orders.read(text)
            got = (step['do'], step.get('key') or step.get('way') or step.get('path'), step['app'] and Path(step['app'].path).stem)
            self.assertEqual(got, want, text)

    def test_rejects_bad_or_unsafe_orders(self):
        bad = (
            '按键 删除',
            '按键 q',
            '按键 ',
            '滚动 斜着',
            '滚动 ',
            '菜单 「文件」',
            '菜单 「 > 新建」',
            '菜单 文件 > 新建',
            '按键 退出 在 没有的软件',
        )
        for text in bad:
            with self.assertRaises(orders.Unclear, msg=text):
                orders.read(text)

    def test_inherits_opened_app_and_blocks_when_locked(self):
        opened, pressed = orders.read('打开 飞书；按键 退出')
        self.assertEqual(pressed['app'], opened['app'])
        for text in ('按键 退出', '滚动 向下', '菜单 「文件 > 新建」'):
            self.assertIn('先解锁', self.say(text, locked=True)['spoken'])
        self.assertEqual(self.calls, [])


class KeysTest(Actions):
    def test_sends_key_and_hotkey_in_background(self):
        self.assertEqual(self.say('按键 退出'), dict(ok=True, spoken='在微信里按了退出'))
        self.assertEqual(self.calls[0][0], 'press_key')
        self.assertEqual(self.calls[0][1]['key'], 'escape')
        self.assertNotIn('delivery_mode', self.calls[0][1])

        self.calls.clear()
        self.assertEqual(self.say('按键 撤销 在 微信'), dict(ok=True, spoken='在微信里按了撤销'))
        self.assertEqual(self.calls[0][0], 'hotkey')
        self.assertEqual(self.calls[0][1]['keys'], ['cmd', 'z'])

    def test_blocks_terminal_and_tower(self):
        self.windows.append(dict(pid=63, window_id=7, z_index=1, x=0, y=30, width=900, height=900))
        for text in ('按键 退出 在 Kaku', '按键 回车 在 Tower', '滚动 向下 在 Kaku', '菜单 「文件 > 新建」在 Tower'):
            self.assertFalse(self.say(text)['ok'], text)
        self.assertEqual(self.calls, [])

    def test_feishu_escape_escalates_when_search_popup_stays(self):
        self.inside = [PAGE, dict(role='AXTextArea', label='\u200b', value='\u200b', enabled=True, frame=dict(x=100, y=100, w=300, h=30))]
        self.keep_search_bg = True
        with unittest.mock.patch.object(keyed, 'OPENS_S', .01):
            got = self.say('按键 退出 在 飞书')
        self.assertEqual(got, dict(ok=True, spoken='在飞书里按了退出'))
        self.assertEqual([c[1].get('delivery_mode') for c in self.calls], [None, 'foreground'])


class ScrollAndMenuTest(Actions):
    def test_scrolls_lines_and_pages(self):
        self.assertEqual(self.say('滚动 向下'), dict(ok=True, spoken='在微信里向下滚了'))
        self.assertEqual(self.calls[0][0], 'scroll')
        self.assertEqual((self.calls[0][1]['direction'], self.calls[0][1]['by']), ('down', 'line'))

        self.calls.clear()
        self.assertEqual(self.say('滚动 上翻 在 微信'), dict(ok=True, spoken='在微信里向上翻了页'))
        self.assertEqual((self.calls[0][1]['direction'], self.calls[0][1]['by']), ('up', 'page'))

    def test_invokes_safe_menu(self):
        self.assertEqual(self.say('菜单 「文件 > 新建」在 微信'), dict(ok=True, spoken='在微信里点了文件里的新建'))
        self.assertEqual(self.calls[0][0], 'invoke_menu')
        self.assertEqual(self.calls[0][1]['path'], ['文件', '新建'])

    def test_risky_menu_asks_confirmation_then_runs_end_to_end(self):
        from tower_plugins.voice.talk import voice_confirm as pending, voice_dispatch as dispatch
        got = self.say('菜单 「文件 > 删除」在 微信')
        self.assertFalse(got['ok'])
        self.assertIn('确认吗', got['spoken'])
        self.assertEqual(self.calls, [])
        item = pending.current()
        self.assertIsNotNone(item)
        self.assertEqual(item['identity'][0], 'mac')
        code, done = dispatch.confirm(item['id'])
        self.assertEqual(code, 200)
        self.assertTrue(done['ok'])
        self.assertEqual(self.calls[0][0], 'invoke_menu')
        self.assertEqual(self.calls[0][1]['path'], ['文件', '删除'])

    def test_english_quit_menu_is_blocked_until_confirmed(self):
        for text in ('菜单 「WeChat > Quit WeChat」在 微信', '菜单 「Apple > Force Quit」在 微信'):
            got = self.say(text)
            self.assertFalse(got['ok'], text)
            self.assertIn('确认吗', got['spoken'], text)
        self.assertEqual(self.calls, [])

    def test_confirmed_menu_rejects_expired_or_missing_window(self):
        from tower_plugins.voice.talk import voice_confirm as pending
        self.say('菜单 「文件 > 删除」在 微信')
        item = pending.current()
        expired = dict(item, identity=[*item['identity'][:-1], item['identity'][-1]-300])
        self.assertIn('隔太久', mac.confirmed(expired, lambda: True)['spoken'])
        self.windows = [w for w in self.windows if w['pid'] != 82]
        self.assertIn('窗口不在了', mac.confirmed(item, lambda: True)['spoken'])
        self.assertEqual(self.calls, [])


class ListItemsTest(Actions):
    def test_lists_and_clicks_rows(self):
        self.inside = [item('项目讨论群', (0, 100), role='AXRow'), item('林小北', (0, 140), role='AXCell')]
        seen = mac.seen('微信')
        self.assertTrue(seen['ok'])
        self.assertIn('条目 林小北', seen['words'])
        self.verdict = '打开聊天｜1｜不问'
        self.assertEqual(self.say('点 「林小北」在 微信'), dict(ok=True, spoken='在微信里点了林小北'))
        self.assertEqual(self.done, [('click', 82, 2, '林小北')])

    def test_clicks_search_popup_static_items_but_hides_normal_body_text_even_with_dialog(self):
        # 普通页面里即使有 AXDialog 弹层，底层 AXStaticText 正文也绝不暴露
        self.inside = [
            button('返回'),
            dict(role='AXWindow', subrole='AXDialog', label='提示', enabled=True, frame=dict(x=10, y=10, w=200, h=100)),
            dict(role='AXStaticText', label='机密合同正文内容', actions=[], enabled=True, frame=dict(x=10, y=100, w=200, h=20)),
        ]
        seen = mac.seen('微信')
        self.assertNotIn('机密合同正文内容', seen['words'])

        # 飞书搜索弹窗里的条目可见且可点
        self.inside = [
            PAGE,
            dict(role='AXTextArea', label='\u200b', value='\u200b', enabled=True, frame=dict(x=100, y=60, w=300, h=30)),
            dict(role='AXStaticText', label='林小北', actions=['AXShowMenu'], enabled=True, frame=dict(x=100, y=150, w=200, h=24)),
            dict(role='AXStaticText', label='\u200b', actions=[], enabled=True, frame=dict(x=100, y=60, w=10, h=10)),
        ]
        seen = mac.seen('飞书')
        self.assertTrue(seen['ok'])
        self.assertIn('条目 林小北', seen['words'])
        self.verdict = '打开林小北｜1｜不问'
        self.assertEqual(self.say('点 「林小北」在 飞书'), dict(ok=True, spoken='在飞书里点了林小北'))
        self.assertEqual(self.done, [('click', 45, 4, '林小北')])


class FixesTest(Actions):
    def test_stop_record_order_and_locked(self):
        step, = orders.read('停止录屏')
        self.assertEqual(step['do'], 'stop_record')
        self.assertIn('先解锁', self.say('停止录屏', locked=True)['spoken'])
        self.assertEqual(self.calls, [])

    def test_stop_record_sends_sigint_and_handles_missing_or_error(self):
        import signal
        from unittest.mock import patch
        from tower_plugins.voice.talk.mac import keys
        killed, alive = [], [True]
        def kill_(pid, sig):
            killed.append((pid, sig))
            alive[0] = False
        with patch.object(keys, '_record_pids', side_effect=lambda: [999] if alive[0] else []), patch.object(keys, 'STOP_WAIT_S', .01), patch('os.kill', side_effect=kill_):
            got = self.say('停止录屏')
        self.assertEqual(got, dict(ok=True, spoken='已停止录屏'))
        self.assertEqual(killed, [(999, signal.SIGINT)])
        self.assertEqual(self.calls, [], '不依赖被策略禁用的 hotkey')

        # 没检测到 screencapture 进程时如实告知
        with patch.object(keys, '_record_pids', return_value=[]), patch.object(keys.record_ui, '_pid', return_value=None):
            got = self.say('停止录屏')
        self.assertFalse(got['ok'])
        self.assertIn('没检测到', got['spoken'])

        # SIGINT 失败或进程仍未退出时绝不谎报成功
        with patch.object(keys, '_record_pids', return_value=[999]), patch.object(keys, 'STOP_WAIT_S', .01), patch('os.kill', side_effect=PermissionError('denied')):
            got = self.say('停止录屏')
        self.assertFalse(got['ok'])
        self.assertIn('没停下来', got['spoken'])

    def test_exact_safe_link_skips_model_pick(self):
        self.inside = [
            button('钓上来一条给200元挑战', (0, 200), role='AXLink'),
            button('全屏', (0, 230), role='AXButton'),
            button('发送', (0, 260), role='AXLink'),
            button('退出登录', (0, 290), role='AXLink'),
            button('Log out', (0, 320), role='AXLink'),
            button('立即续费会员', (0, 350), role='AXLink'),
        ]
        got = self.say('点 「钓上来一条给200元挑战」')
        self.assertEqual(got, dict(ok=True, spoken='在微信里点了钓上来一条给200元挑战'))
        self.assertEqual(self.asked, [], '唯一精确命中的安全链接不再浪费一秒问模型')

        got2 = self.say('点 「全屏」')
        self.assertEqual(got2, dict(ok=True, spoken='在微信里点了全屏'))
        self.assertEqual(self.asked, [], 'SAFE_FAST 导航按钮走快路径')

        # 截断页面不走快路径
        self.more = dict(truncated=True)
        self.verdict = '看视频｜1｜不问'
        self.say('点 「钓上来一条给200元挑战」')
        self.assertTrue(self.asked, 'view.cut=True 时必须走模型把关')
        self.more = {}

        # 高风险/模糊链接绝不走快路径，必须经过模型或先问拦截
        for label in ('发送', '退出登录', 'Log out', '立即续费会员'):
            self.verdict = '危险｜1｜问'
            risky = self.say(f'点 「{label}」')
            self.assertFalse(risky['ok'], label)
            self.assertIn('确认吗', risky['spoken'], label)

    def test_tower_settings_page_mapping(self):
        from tower_plugins.voice.talk import voice_pages as pages
        self.assertEqual(pages.find('Tower 设置'), '/s#settings')
        self.assertEqual(pages.find('设置'), '/s#settings')


if __name__ == '__main__':
    unittest.main()
