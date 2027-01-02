"""动电脑：读模型写的命令、认软件名、办成办不成怎么说。全程不碰真电脑。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/central-hub/scripts'))
from tower_plugins.voice.talk import mac
from tower_plugins.voice.talk import voice_dispatch as dispatch
from tower_plugins.voice.talk.mac import act, apps, close, orders

LISTED = '''/Applications/WeChat.app   kMDItemDisplayName = 微信.app
/Applications/wechatwebdevtools.app   kMDItemDisplayName = 微信开发者工具.app
/Applications/Lark.app   kMDItemDisplayName = 飞书.app
/Applications/Google Chrome.app   kMDItemDisplayName = Google Chrome.app
/Applications/Visual Studio Code.app   kMDItemDisplayName = Visual Studio Code.app
/Applications/QQMusic.app   kMDItemDisplayName = QQ音乐.app
/Applications/哔哩哔哩.app   kMDItemDisplayName = 哔哩哔哩.app
/System/Applications/Calendar.app   kMDItemDisplayName = 日历.app
/System/Applications/TV.app   kMDItemDisplayName = 视频.app
/System/Applications/System Settings.app   kMDItemDisplayName = 系统设置.app
/System/Applications/Mail.app   kMDItemDisplayName = 邮件.app
/System/Applications/Podcasts.app   kMDItemDisplayName = 播客.app
/Applications/Qwen.app   kMDItemDisplayName = 千问.app
/Users/x/none.app   kMDItemDisplayName = 无关.app
/Applications/Tower.app   kMDItemDisplayName = Tower.app
/Applications/Kaku.app   kMDItemDisplayName = Kaku.app
/Applications/supaterm.app   kMDItemDisplayName = supaterm.app
/Applications/Clash Verge.app   kMDItemDisplayName = Clash Verge.app
/Applications/Tailscale.app   kMDItemDisplayName = Tailscale.app
/Applications/UURemote.app   kMDItemDisplayName = UU远程.app
/Applications/CrossDesk.app   kMDItemDisplayName = CrossDesk.app
/Applications/CuaDriver.app   kMDItemDisplayName = CuaDriver.app
/Applications/企业微信.app   kMDItemDisplayName = 企业微信.app
/System/Applications/Utilities/Terminal.app   kMDItemDisplayName = 终端.app
/System/Library/CoreServices/Finder.app   kMDItemDisplayName = 访达.app
/Applications/企业微信.app/Contents/Library/LoginItems/Helper.app   kMDItemDisplayName = 企微助手.app
'''
CHAT, LARK, CHROME = '/Applications/WeChat.app', '/Applications/Lark.app', '/Applications/Google Chrome.app'
SCREEN = [0, 0, 1920, 1080, 0, 0, 1920, 1050]      # 整块屏、去掉菜单栏的可用区，左下角起算


class Fake(unittest.TestCase):
    """假电脑：记下跑了什么命令，按样子回话。"""
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, TOWER_VOICE_CONFIRM_DIR=str(root/'tokens'), TOWER_LOG_DIR=str(root)))
        self.root, self.ran, self.broken, self.stuck, self.kind, self.quit = root, [], {}, None, None, 'gone'
        self.ps = ''
        self.now = dict(front=94, web=CHROME, screens=[SCREEN], running=[[94, '/Applications/Tower.app'], [82, CHAT], [45, LARK]])
        self.windows = [dict(pid=94, window_id=1, z_index=9, x=0, y=30, width=1920, height=1050), dict(pid=82, window_id=2, z_index=5, x=700, y=50, width=1100, height=900),
                        dict(pid=82, window_id=3, z_index=None, x=0, y=0, width=280, height=380), dict(pid=45, window_id=4, z_index=4, x=29, y=67, width=1200, height=900)]
        self.volume, self.media, self.files = '45', dict(who='com.tencent.QQMusicMac', was=True, now=False), []
        self.enterContext(patch.object(act.subprocess, 'run', side_effect=self.run_))
        self.enterContext(patch.object(apps, '_known', (0, [])))
        self.enterContext(patch.object(apps, '_open', (-apps.OPEN_S, [])))
        self.napped = self.enterContext(patch.object(act.time, 'sleep'))

    def run_(self, args, **_):
        args = list(args)
        self.ran.append(args)
        name = Path(args[0]).name
        if self.broken.get(name) == 'slow':
            raise subprocess.TimeoutExpired(args, 4)
        if name in self.broken:
            return subprocess.CompletedProcess(args, 1, '', self.broken[name])
        out = ''
        if name == 'mdfind':
            out = LISTED if 'kMDItemDisplayName' in args else '\n'.join(self.files)
        elif name == 'mdls':
            out = self.kind or ('com.apple.application-bundle' if args[-1].endswith('.app') else 'public.folder' if os.path.isdir(args[-1]) else 'public.data')
        elif name == 'osascript' and act.LOOK in args:
            out = json.dumps(self.now)
        elif name == 'osascript' and apps.RUNNING in args:
            out = '|'.join(path for _, path in self.now['running'])+'\n'
        elif name == 'osascript' and act.MEDIA in args:
            out = json.dumps(self.media)
        elif name == 'ps':
            out = self.ps
        elif name == 'osascript' and close.QUIT in args:
            out = self.quit
        elif name == 'osascript' and act.HIDE in args:
            out = 'true'
        elif name == 'osascript' and getattr(act, 'REOPEN', None) in args:
            out = 'ok'
            if getattr(self, 'on_reopen', None):
                self.on_reopen()
        elif name == 'osascript':
            out = self.volume
        elif name == 'cua-driver' and 'list_windows' in args:
            out = json.dumps(dict(windows=[dict(pid=one['pid'], window_id=one['window_id'], z_index=one['z_index'], is_on_screen=one['z_index'] is not None, layer=0,
                                                bounds={key: one[key] for key in ('x', 'y', 'width', 'height')}) for one in self.windows]))
        elif name == 'cua-driver':
            out = json.dumps(dict(effect='confirmed'))
            if self.stuck:                       # 它没照着变：真变成什么样由 stuck 说
                next(one for one in self.windows if one['window_id'] == json.loads(args[-1])['window_id']).update(self.stuck)
                raise subprocess.TimeoutExpired(args, 1.5)
        return subprocess.CompletedProcess(args, 0, out, '')

    def say(self, text, locked=False):
        self.ran.clear()
        return mac.handle(text, locked, lambda: True)

    def did(self, name):
        """真动手的那几条命令，查看用的不算。"""
        return [args[1:] for args in self.ran if Path(args[0]).name == name and not {'list_windows', act.LOOK} & set(args)]


class Orders(Fake):
    """命令的写法照 rules/mac.md，一件没写对就一件都不办。"""
    def meant(self, text):
        return [(step['do'], *(Path(value.path).stem if isinstance(value, apps.App) else value for key, value in step.items() if key != 'do' and value is not None)) for step in orders.read(text)]

    def test_reads_every_kind(self):
        for text, want in {'打开 微信': ('open', 'WeChat'), '关闭 飞书': ('close', 'Lark'), '收起 微信': ('hide', 'WeChat'), '收起': ('hide',), '靠左 微信': ('place', 'WeChat', 'left'), '铺满': ('place', 'full'),
                           '网址 https://www.bilibili.com B站': ('site', 'https://www.bilibili.com', 'B站'), '网址 https://www.a.com/b': ('site', 'https://www.a.com/b', 'a.com'), '音量 30': ('volume', 30), '音量 大': ('volume', '+'),
                           '静音': ('volume', 'off'), '取消静音': ('volume', 'on'), '暂停': ('media', 'pause'), '下一首': ('media', 'next'), '找文件 桌面 乙方的报价单': ('find', '乙方的报价单', 'Desktop', False),
                           '找文件 全部 合同': ('find', '合同', False), '打开文件 下载 合同': ('find', '合同', 'Downloads', True), '打开找到的 2': ('found', '2')}.items():
            with self.subTest(text=text):
                self.assertEqual(self.meant(text), [want])

    def test_every_kind_in_the_rules_is_known(self):
        """文档里写了的，代码都得会办；没写的不算。"""
        rules = Path(orders.__file__).parents[1].joinpath('rules/mac.md').read_text(encoding='utf-8')
        for word in ['打开', '关闭', '收起', '网址', '音量', '找文件', '打开文件', '打开找到的', *orders.WHERE, *orders.MEDIA, '静音', '取消静音', '桌面', '下载', '文稿', '全部', '最新', '不开']:
            self.assertIn(word, rules)
        written = [line[2:].split('：')[0] for line in rules.split('## 点和填要看准')[0].splitlines() if line.startswith('- ')]
        self.assertGreater(len(written), 9)
        for one in '、'.join(written).split('、'):
            one = one.replace('软件名', '微信').replace('https://完整网址', 'https://a.com')
            with self.subTest(one=one):
                self.assertTrue(orders.read(one))

    def test_several_in_order(self):
        self.assertEqual(self.meant('关闭 微信；关闭 飞书；打开 日历'), [('close', 'WeChat'), ('close', 'Lark'), ('open', 'Calendar')])
        self.assertEqual(self.meant('打开 微信；靠左；靠右 飞书'), [('open', 'WeChat'), ('place', 'WeChat', 'left'), ('place', 'Lark', 'right')], '没写谁的窗口，就是刚打开的')

    def test_anything_else_is_not_an_order(self):
        for text in ('', '删除 微信', '打开', '关闭', '打开微信', '音量 300', '音量 很大', '网址 file:///etc/passwd', '网址 http://a.com', '网址 https://', '网址 javascript:alert(1)', '找文件 回收站 合同', '找文件 桌面', '关闭 微信；发送 你好', '打开 微信；'*13):
            with self.subTest(text=text), self.assertRaises(orders.Unclear):
                orders.read(text)

    def test_names(self):
        for said, want in {'微信': 'WeChat', 'VS Code': 'Visual Studio Code', 'visual studio code': 'Visual Studio Code', '谷歌': 'Google Chrome', 'B站': '哔哩哔哩', '开发者工具': 'wechatwebdevtools', '飞叔': 'Lark'}.items():
            self.assertEqual(Path(apps.find(said).path).stem, want, said)
        for said in ('', '无关', '微', '微信小程序', '企微助手'):
            self.assertIsNone(apps.find(said), said)
        self.assertEqual(self.say('关闭 钉钉'), dict(ok=False, spoken='电脑上没找到钉钉'))
        self.assertEqual(Path(apps.find('Studio').path).stem, 'Visual Studio Code')
        self.assertEqual(self.say('关闭 Studio'), dict(ok=False, spoken='电脑上没找到Studio'), '要关的名字得说全')
        self.assertEqual(self.did('osascript'), [])

    def test_what_is_open_now(self):
        self.assertEqual(apps.running(), ['Tower', '微信', '飞书'])
        self.ran.clear()
        apps.running()
        self.assertEqual(self.ran, [], '几秒内不重复看')


class Act(Fake):
    def test_open(self):
        self.assertEqual(self.say('打开 微信'), dict(ok=True, spoken='打开微信'))
        self.assertEqual(self.did('open'), [[CHAT]])
        self.broken['open'] = 'LSOpenURLsWithRole() failed'
        self.assertEqual(self.say('打开 微信'), dict(ok=False, spoken='微信没打开'))

    def test_slow_to_open(self):
        self.broken['open'] = 'slow'
        self.assertEqual(self.say('打开 微信'), dict(ok=False, spoken='微信还在打开，等一下'))

    def test_waits_for_the_window_of_what_it_just_opened(self):
        late = self.windows
        late[1]['z_index'] = 10
        self.windows = late[:1]
        self.napped.side_effect = lambda _: setattr(self, 'windows', late)
        self.assertEqual(self.say('打开 微信；靠左')['spoken'], '打开微信，微信放左边了')
        self.assertEqual(json.loads(self.did('cua-driver')[0][-1])['pid'], 82)

    def test_reopens_running_app_without_visible_window_and_avoids_redundant_look(self):
        late = list(self.windows)
        late[1] = dict(late[1], z_index=10)
        self.windows = late[:1]
        reopens = []
        self.on_reopen = lambda: (reopens.append(1), setattr(self, 'windows', late))
        self.assertEqual(self.say('打开 微信；靠左')['spoken'], '打开微信，微信放左边了')
        self.assertEqual(len(reopens), 1, '进程在跑却无窗口时应自动拉出主窗口一次')
        looks = [args for args in self.ran if Path(args[0]).name == 'osascript' and act.LOOK in args]
        self.assertEqual(len(looks), 1, '已拿到 pid 后等待窗口不重复跑 osascript _look')

    def test_reopen_failure_does_not_block_slow_window(self):
        late = list(self.windows)
        late[1] = dict(late[1], z_index=10)
        self.windows = late[:1]
        now_t = [100.0]

        def step(sec):
            now_t[0] += sec
            if now_t[0] >= 102.5:      # 模拟重型软件 2.5s 后才出主窗
                self.windows = late

        self.napped.side_effect = step
        real = self.run_

        def run_fail_reopen(args, **more):
            if Path(args[0]).name == 'osascript' and act.REOPEN in args:
                return subprocess.CompletedProcess(args, 1, '', 'not allowed')
            return real(args, **more)

        with patch.object(act.subprocess, 'run', side_effect=run_fail_reopen), patch.object(act.time, 'monotonic', side_effect=lambda: now_t[0]):
            self.assertEqual(self.say('打开 微信；靠左')['spoken'], '打开微信，微信放左边了')

    def test_window_of_the_site_it_just_opened(self):
        self.now['running'].append([60, CHROME])
        self.windows.append(dict(pid=60, window_id=5, z_index=12, x=10, y=40, width=900, height=700))
        self.assertEqual(self.say('网址 https://www.baidu.com 百度；靠左')['spoken'], '打开百度，浏览器放左边了')
        self.assertEqual(json.loads(self.did('cua-driver')[0][-1])['pid'], 60)

    def test_app_that_is_only_a_link(self):
        real = self.root/'Safari.app'
        real.mkdir()
        (self.root/'link.app').symlink_to(real)
        self.assertEqual(act._pid(apps.App('Safari', str(self.root/'link.app')), dict(running=[[7, ''], [8, str(real)]])), 8)

    def test_place(self):
        self.assertEqual(self.say('靠左')['spoken'], '放左边了')
        self.assertEqual(json.loads(self.did('cua-driver')[0][-1]), dict(pid=94, window_id=1, x=0, y=30, width=960, height=1050))
        self.now['front'], self.windows[1]['z_index'] = 82, 10
        self.assertEqual(self.say('靠右 微信')['spoken'], '微信放右边了')
        self.assertEqual(json.loads(self.did('cua-driver')[0][-1]), dict(pid=82, window_id=2, x=960, y=30, width=960, height=1050))
        self.assertEqual(self.did('open'), [], '没说打开就不换到前面')

    def test_says_when_the_window_is_covered(self):
        self.assertEqual(self.say('靠右 飞书')['spoken'], '飞书放右边了，被前面的窗口挡着')
        self.windows = self.windows[1:]
        self.windows[0].update(x=0, y=30, width=960, height=1050)
        self.assertEqual(self.say('靠右 飞书')['spoken'], '飞书放右边了')

    def test_place_on_the_second_screen(self):
        self.now.update(front=45, screens=[SCREEN, [1920, 80, 1440, 1000, 1920, 80, 1440, 970]])
        self.windows[-1].update(x=2000, y=100)
        self.say('铺满')
        self.assertEqual(json.loads(self.did('cua-driver')[0][-1]), dict(pid=45, window_id=4, x=1920, y=30, width=1440, height=970))
        self.now['screens'][1] = [1920, 80, 1440, 1000, 1920, 80, 1440, 1000]      # 副屏的菜单栏没报
        self.say('铺满')
        self.assertEqual(json.loads(self.did('cua-driver')[0][-1]), dict(pid=45, window_id=4, x=1920, y=30, width=1440, height=970))

    def test_no_window(self):
        self.assertEqual(self.say('靠左 日历'), dict(ok=False, spoken='日历没开着窗口'))
        self.assertEqual(self.did('cua-driver'), [])
        self.broken['cua-driver'] = 'daemon not running'
        self.assertEqual(self.say('靠左'), dict(ok=False, spoken='摆窗口的工具没开，没动成'))

    def test_window_that_will_not_take_the_size(self):
        self.stuck = dict(x=0, y=30, width=1000, height=1050)
        self.assertEqual(self.say('靠左')['spoken'], '放左边了', '差一点不算')
        self.stuck = dict(x=960, y=30, width=230, height=400)
        self.assertEqual(self.say('靠右')['spoken'], '放右边了，大小它不让改')
        self.stuck = dict(x=960)
        self.assertEqual(self.say('靠左'), dict(ok=False, spoken='这个窗口不让动'))
        self.stuck = dict(x=1100)
        self.assertEqual(self.say('靠左'), dict(ok=False, spoken='这个窗口动了，没到位'))

    def test_waits_while_the_tool_is_busy_with_the_last_window(self):
        self.stuck = {'x': 0}
        self.windows[0]['x'] = 0
        self.napped.side_effect = lambda _: self.windows[0].update(width=960)
        self.assertEqual(self.say('靠左')['spoken'], '放左边了')

    def test_tool_answers_something_else(self):
        for odd in ('{}', '[]', 'null', ''):
            with patch.object(act, 'run', side_effect=lambda name, *args, **_: json.dumps(self.now) if name == 'osascript' else odd):
                self.assertEqual(self.say('靠左'), dict(ok=False, spoken='摆窗口的工具没开，没动成'), odd)
        self.now['screens'] = []
        self.assertEqual(self.say('靠左'), dict(ok=False, spoken='电脑没接屏幕，摆不了窗口'))

    def test_bigger_stays_on_screen(self):
        self.say('放大')
        self.assertEqual(json.loads(self.did('cua-driver')[0][-1]), dict(pid=94, window_id=1, x=0, y=30, width=1920, height=1050))

    def test_hide(self):
        self.assertEqual(self.say('收起 微信')['spoken'], '微信收起来了')
        self.assertEqual(self.did('osascript')[0][-1], '82')
        self.assertEqual(self.say('收起 日历'), dict(ok=False, spoken='日历没开着'))

    def test_close(self):
        self.assertEqual(self.say('关闭 微信'), dict(ok=True, spoken='微信关了'))
        self.assertEqual(self.did('osascript')[0][-3:], [CHAT, os.path.realpath(CHAT), '微信'])
        self.quit = 'still'
        self.assertEqual(self.say('关闭 微信'), dict(ok=False, spoken='微信还没关上，可能在等你保存或确认，去电脑上看一眼'))
        self.quit = 'none'
        self.assertEqual(self.say('关闭 日历'), dict(ok=False, spoken='日历没开着'))
        self.broken['osascript'] = 'x'
        self.assertEqual(self.say('关闭 微信'), dict(ok=False, spoken='微信没关成'))

    def test_closes_several_at_once(self):
        self.assertEqual(self.say('关闭 微信；关闭 飞书；关闭 哔哩哔哩；关闭 微信'), dict(ok=True, spoken='微信、飞书、哔哩哔哩关了'))
        self.assertEqual(sorted(args[-1] for args in self.did('osascript')), ['哔哩哔哩', '微信', '飞书'], '说重了只关一次')
        real = self.run_
        act.subprocess.run.side_effect = lambda args, **more: (setattr(self, 'quit', 'none' if args[-1] == '飞书' else 'gone'), real(args, **more))[1]
        with patch.object(mac, 'ThreadPoolExecutor') as pool:      # 假电脑只有一份状态，挨个来
            pool.return_value.__enter__.return_value.map = map
            self.assertEqual(self.say('关闭 微信；关闭 飞书；关闭 哔哩哔哩；打开 日历'), dict(ok=False, spoken='微信、哔哩哔哩关了，飞书没开着，打开日历'), '一个没关成不耽误别的')

    def test_refuses_to_close_everything(self):
        """「全都关了」被听成照名单关一长串：一个都不关。"""
        with patch.object(mac.close, 'close') as shut:
            got = self.say('；'.join(['关闭 微信', '关闭 飞书']*3+['关闭 哔哩哔哩']))
            self.assertEqual(got, dict(ok=False, spoken='一次最多关6个，一个都没关，要关的分两次说'))
            shut.assert_not_called()
        self.assertEqual(len(orders.read('；'.join(['关闭 微信', '关闭 飞书']*3))), 6)

    def test_never_closes_what_everything_runs_on(self):
        for name, why in {'终端': '终端里跑着会话', '访达': '访达是系统自带的', 'Tower': '听不见你说话', 'Kaku': '跑着会话', 'supaterm': '跑着会话', 'Clash Verge': '断网', 'Tailscale': '连不上', 'UU远程': '连不上', 'CrossDesk': '连不上', 'CuaDriver': '摆窗口'}.items():
            got = self.say('关闭 '+name)
            self.assertFalse(got['ok'], name)
            self.assertIn(why, got['spoken'])
            self.assertEqual(self.did('osascript'), [], name)
        got = self.say('关闭 微信；关闭 终端')
        self.assertEqual((got['ok'], got['spoken'][:9]), (False, '微信关了，终端里跑'), '不能关的说明一声，别的照关')
        self.assertEqual([args[-1] for args in self.did('osascript')], ['微信'])

    def test_close_spares_the_browser_a_session_drives(self):
        binary = CHROME+'/Contents/MacOS/Google Chrome'
        self.ps = f'  45797 {binary}\n  501 {binary} http://localhost:3000 --remote-debugging-port=9222\n  502 {binary} Helper --type=renderer\n  503 /Applications/Google Chrome.app/Contents/MacOS/Tool.app/Contents/MacOS/Tool --user-data-dir=/x\n  77 /Applications/WeChat.app/Contents/MacOS/WeChat --user-data-dir=/y'
        self.assertEqual(self.say('关闭 谷歌')['spoken'], 'Google Chrome关了')
        self.assertEqual(self.did('osascript')[0][-2:], ['Google Chrome', '501'], '会话另开的那个不碰')
        self.quit = 'none'
        self.assertEqual(self.say('关闭 谷歌'), dict(ok=False, spoken='Google Chrome开着的那个是会话在用的，没关'))

    def test_volume(self):
        self.assertEqual(self.say('音量 30')['spoken'], '电脑音量45', '念读回来的，不念要调的')
        self.volume = 'off'
        self.assertEqual(self.say('静音')['spoken'], '电脑静音了')
        self.volume = 'none'
        self.assertEqual(self.say('音量 大'), dict(ok=False, spoken='现在用的音箱电脑调不了大小，要按显示器或音箱上的键'))

    def test_media(self):
        self.assertEqual(self.say('暂停')['spoken'], '停了')
        self.assertEqual(self.did('osascript')[0][-1], 'pause')
        self.media = dict(who='com.tencent.QQMusicMac', was=True, now=True)
        self.assertEqual(self.say('暂停'), dict(ok=False, spoken='发了暂停，它没停'))
        self.media = dict(who='com.tencent.QQMusicMac', was=False, now=False)
        self.assertEqual(self.say('暂停')['spoken'], '现在没在放')
        self.media = dict(who='', was=False, now=False)
        self.assertEqual(self.say('继续'), dict(ok=False, spoken='没有能接着放的，先打开音乐软件'))
        self.media = dict(who='com.tencent.QQMusicMac', was=True, now=True, changed=False)
        self.assertEqual(self.say('下一首'), dict(ok=False, spoken='发了换歌，没见它换'))
        self.media['changed'] = True
        self.assertEqual(self.say('下一首')['spoken'], '换下一首了')
        self.media = dict(who='com.serennan.towermirror', was=False, now=False, ours=True)
        self.assertEqual(self.say('下一首'), dict(ok=False, spoken='现在占着播放的是 Tower，动不了别的软件'))

    def test_several(self):
        self.assertEqual(self.say('打开 微信；暂停')['spoken'], '打开微信，停了')
        self.broken['open'] = 'no'
        self.assertEqual(self.say('打开 微信；暂停'), dict(ok=False, spoken='微信没打开'), '前一件没成，后面的不接着办')
        self.assertEqual(self.did('osascript'), [])

    def test_too_slow_leaves_the_rest(self):
        with patch.object(mac, 'LONG_S', -1):
            self.assertEqual(self.say('打开 微信；暂停'), dict(ok=False, spoken='电脑太慢，后面的先没办'))

    def test_not_ours_any_more(self):
        self.assertIsNone(mac.handle('打开 微信', False, lambda: False))
        self.assertEqual(self.did('open'), [])

    def test_locked_phone(self):
        for text in ('打开 微信', '找文件 桌面 报价单', '靠左 微信', '网址 https://www.baidu.com 百度', '关闭 微信', '打开找到的 1', '暂停；关闭 微信'):
            self.assertEqual(self.say(text, locked=True), dict(ok=False, spoken='手机锁着，先解锁再说一遍'), text)
        self.assertEqual(self.did('open'), [])
        self.assertEqual(self.say('暂停', locked=True)['spoken'], '停了')


class Files(Fake):
    def setUp(self):
        super().setUp()
        self.files = []
        for at, name in enumerate(('乙方报价单.xlsx', '报价单旧版.pdf', '报价单安装.pkg')):
            path = self.root/name
            path.write_text('x')
            os.utime(path, (1000-at, 1000-at))
            self.files.append(str(path))

    def test_finds_then_opens(self):
        self.files = self.files[:2]
        self.assertEqual(self.say('找文件 桌面 报价单')['spoken'], '找到2个：乙方报价单，还是报价单旧版，打开哪个？')
        self.assertEqual(self.ran[-1][-1], 'kMDItemFSName == "*报价单*"cd')
        self.assertIn(str(Path.home()/'Desktop'), self.ran[-1])
        self.assertEqual(self.did('open'), [])
        self.assertEqual(self.say('打开找到的 2')['spoken'], '打开报价单旧版')
        self.assertEqual(self.did('open'), [[self.files[1]]])
        self.assertEqual(self.say('打开找到的 2'), dict(ok=False, spoken='没有在等你选的文件'), '答过就算了')

    def test_words_may_be_apart_in_the_name(self):
        self.say('找文件 桌面 乙方的报价单')
        self.assertEqual(self.ran[-1][-1], 'kMDItemFSName == "*乙方*"cd && kMDItemFSName == "*报价单*"cd')

    def test_one_file(self):
        self.files = self.files[:1]
        self.assertEqual(self.say('找文件 桌面 报价单')['spoken'], '找到乙方报价单，要打开吗？')
        self.assertEqual(self.say('打开找到的 1')['spoken'], '打开乙方报价单')
        self.say('找文件 桌面 报价单')
        self.assertEqual(self.say('打开找到的 不开')['spoken'], '好，不开')
        self.assertFalse(self.say('打开找到的 1')['ok'])

    def test_answer_on_a_locked_phone_keeps(self):
        self.files = self.files[:1]
        self.say('找文件 桌面 报价单')
        self.assertEqual(self.say('打开找到的 1', locked=True), dict(ok=False, spoken='手机锁着，先解锁再说一遍'))
        self.assertEqual(self.say('打开找到的 1')['spoken'], '打开乙方报价单')

    def test_closing_the_front_forgets(self):
        self.files = self.files[:1]
        self.say('找文件 桌面 报价单')
        mac.pending.clear()
        self.assertEqual(mac.choices(), [])
        self.assertFalse(self.say('打开找到的 1')['ok'])

    def old(self, name):
        path = self.root/name
        if not path.exists():
            path.write_text('x')
        return str(path)

    def folder(self, name):
        path = self.root/name
        path.mkdir()
        self.files = [str(path)]
        return str(path)

    def test_folder_said_with_the_word_folder(self):
        path = self.folder('工作文件')
        real, self.files = self.files, []
        def only(args, **_):           # 照字面找「工作文件夹」没有，去掉「夹」才有
            self.files = real if '"*工作文件*"' in args[-1] else []
            return self.run_(args)
        act.subprocess.run.side_effect = only
        self.assertEqual(self.say('找文件 桌面 工作文件夹')['spoken'], '找到工作文件，要打开吗？')
        self.assertEqual(self.say('打开找到的 1')['spoken'], '打开工作文件')
        self.assertEqual(self.did('open'), [[path]])

    def test_opens_what_is_on_the_desktop_at_once(self):
        path = self.folder('工作文件')
        for text in ('打开文件 桌面 工作文件', '打开文件 桌面 工作文件夹'):
            self.assertEqual(self.say(text), dict(ok=True, spoken='打开工作文件'), text)
            self.assertEqual(self.did('open'), [[path]], text)
        self.files.append(str(self.root/'乙方报价单.xlsx'))
        self.assertEqual(self.say('打开文件 桌面 工作文件')['spoken'], '打开工作文件', '有一个名字一字不差，就是它')
        self.files = [str(self.root/'乙方报价单.xlsx'), str(self.root/'报价单旧版.pdf')]
        self.assertIn('打开哪个', self.say('打开文件 桌面 报价单')['spoken'])
        self.assertEqual(self.did('open'), [], '有好几个、都不是正好那个名字，先问')
        self.assertEqual(self.say('打开文件 桌面 报价单', locked=True)['spoken'], '手机锁着，先解锁再说一遍')

    def test_newest_means_newest(self):
        exact = self.folder('报价单')
        os.utime(exact, (1, 1))
        self.files = [self.old(name) for name in ('乙方报价单.xlsx', '报价单旧版.pdf')]+[exact]
        for which, name in {'最新': '乙方报价单', '1': '报价单', '3': '报价单旧版'}.items():
            self.say('找文件 桌面 报价单')
            self.assertEqual(mac.choices(), ['报价单', '乙方报价单', '报价单旧版'])
            self.assertEqual(self.say('打开找到的 '+which)['spoken'], '打开'+name, which)
        self.say('找文件 桌面 报价单')
        self.assertEqual(self.say('打开找到的 9'), dict(ok=False, spoken='没有这一个'))

    def test_question_expires(self):
        self.files = self.files[:1]
        self.say('找文件 桌面 报价单')
        with patch.object(mac, 'ANSWER_S', -1):
            self.assertEqual(mac.choices(), [])
            self.assertFalse(self.say('打开找到的 1')['ok'])
        self.assertEqual(self.did('open'), [])

    def test_loose_match_asks_first(self):
        self.files = [self.old('离职工作交接.xlsx')]
        real = self.files
        act.subprocess.run.side_effect = lambda args, **_: (setattr(self, 'files', [] if '工作文件' in args[-1] else real), self.run_(args))[1]
        self.assertEqual(self.say('打开文件 桌面 工作文件')['spoken'], '找到离职工作交接，要打开吗？')
        self.assertEqual(self.did('open'), [])

    def test_a_link_to_a_program_is_not_a_document(self):
        program = self.root/'工具.command'
        program.write_text('x')
        (self.root/'说明.pdf').symlink_to(program)
        self.files = [str(self.root/'说明.pdf')]
        self.say('找文件 桌面 说明')
        self.assertFalse(self.say('打开找到的 1')['ok'])
        self.kind = 'com.apple.alias-file'                 # 访达里做的替身
        self.files = [self.old('手册.pdf')]
        self.say('找文件 桌面 手册')
        self.assertFalse(self.say('打开找到的 1')['ok'])
        self.assertEqual(self.did('open'), [])

    def test_a_program_folder_is_not_a_folder(self):
        self.folder('报价单工具.app')
        self.say('找文件 桌面 报价单')
        self.assertEqual(self.say('打开找到的 1'), dict(ok=False, spoken='这是程序或不认识的文件，不替你打开'))
        self.assertEqual(self.did('open'), [])

    def test_exact_name_goes_first(self):
        exact = self.folder('报价单')
        os.utime(exact, (1, 1))
        self.files = [str(self.root/name) for name in ('乙方报价单.xlsx', '报价单旧版.pdf', '报价单安装.pkg')]+[exact]
        self.assertEqual(self.say('找文件 桌面 报价单')['spoken'], '找到4个，最像的是报价单，要打开它吗？')
        self.assertEqual(self.say('打开找到的 1')['spoken'], '打开报价单')

    def test_many_and_none(self):
        self.files *= 3
        self.assertTrue(self.say('找文件 桌面 报价单')['spoken'].startswith('找到9个，最近的是乙方报价单，要打开它吗'))
        self.files = []
        self.assertEqual(self.say('找文件 桌面 报价单'), dict(ok=False, spoken='桌面上没找到报价单'))

    def test_not_allowed_to_look(self):
        apps.installed()
        self.broken['mdfind'] = 'slow'
        self.assertEqual(self.say('找文件 桌面 报价单'), dict(ok=False, spoken='电脑上弹了个框，问让不让看这个文件夹，点了允许再说一遍'))
        self.broken.clear()
        self.files = []
        with patch.object(act.os, 'listdir', side_effect=PermissionError):
            self.assertIn('系统没让看桌面', self.say('找文件 桌面 报价单')['spoken'])

    def test_looking_for_apps_stays_out_of_the_desktop(self):
        apps.installed()
        self.assertEqual([self.ran[0][at+1] for at, part in enumerate(self.ran[0]) if part == '-onlyin'], list(apps.FOLDERS))

    def test_programs_are_not_opened(self):
        self.files = self.files[2:]
        self.say('找文件 桌面 报价单')
        self.assertEqual(self.say('打开找到的 1'), dict(ok=False, spoken='这是程序或不认识的文件，不替你打开'))
        self.assertEqual(self.did('open'), [])

    def test_words_cannot_break_out(self):
        self.say('找文件 桌面 a"*||kMDItemFSName=="b')
        self.assertEqual(self.ran[-1][-1], 'kMDItemFSName == "*akMDItemFSNameb*"cd')


class Front(Fake):
    """当场没听懂、前台听懂了的：写成命令走同一套。"""
    def setUp(self):
        super().setUp()
        self.channel, self.seen = 'web', [('m0', '前一句')]
        self.enterContext(patch.object(dispatch.front, 'recorded_channel', side_effect=lambda: self.channel))
        self.enterContext(patch.object(dispatch, '_prompts', side_effect=lambda: self.seen))
        self.enterContext(patch.object(dispatch, '_everyone', return_value=[]))

    def hear(self, text, **where):
        dispatch.hear(text, **where)
        self.seen = [*self.seen, (f'm{len(self.seen)}', text)]

    def test_front_looks_before_it_acts(self):
        """看软件窗口：得是用户刚说的、没锁屏；看过之后窗口里的字不能带着它去开网址。"""
        with patch.object(mac, 'seen', return_value=dict(ok=True, words='按钮 发送')) as seen:
            self.assertFalse(dispatch.see_mac('微信')['ok'], '用户还没开口')
            self.hear('微信里那个按钮帮我点一下', locked=True)
            self.assertIn('锁着', dispatch.see_mac('微信')['spoken'])
            self.assertEqual(seen.call_count, 0)
            self.hear('微信里那个按钮帮我点一下', desk=True)
            self.assertTrue(dispatch.move_mac('网址 https://www.jd.com 京东')['ok'])
            self.assertTrue(dispatch.see_mac('')['ok'])
            self.assertTrue(dispatch.move_mac('网址 https://www.jd.com 京东')['ok'], '只看开着哪些软件，不算')
            self.assertTrue(dispatch.see_mac('微信')['ok'])
            self.assertFalse(dispatch.move_mac('网址 https://www.jd.com 京东')['ok'])
            self.hear('打开京东', desk=True)
            self.assertTrue(dispatch.move_mac('网址 https://www.jd.com 京东')['ok'])
            self.channel = 'phone'
            self.assertFalse(dispatch.see_mac('微信')['ok'])

    def test_front_moves_the_computer(self):
        self.assertFalse(dispatch.move_mac('打开 微信')['ok'], '用户还没开口')
        self.hear('我想看看微信有没有消息', desk=True)
        self.assertEqual(dispatch.move_mac('打开 微信；关闭 飞书'), dict(ok=True, spoken='打开微信，飞书关了'))
        self.assertEqual(dispatch.move_mac('清空 桌面'), dict(ok=False, spoken='这个在电脑上还做不了'))
        self.hear('我想看看微信有没有消息', locked=True)
        self.assertEqual(dispatch.move_mac('打开 微信')['spoken'], '手机锁着，先解锁再说一遍')
        self.channel = 'phone'
        self.hear('打开微信')
        self.assertIn('打电话', dispatch.move_mac('打开 微信')['spoken'])

    def test_front_asks_before_it_opens_a_file(self):
        path = self.root/'工作文件'
        path.mkdir()
        self.files = [str(path)]
        self.hear('那个工作文件在桌面上嘛你弄一下', desk=True)
        self.assertEqual(dispatch.move_mac('打开文件 桌面 工作文件')['spoken'], '找到工作文件，要打开吗？')
        self.assertEqual(dispatch.move_mac('打开找到的 1'), dict(ok=False, spoken='要他自己说打开哪个'), '自己找的，不能自己替他定')
        self.assertEqual(self.did('open'), [])
        self.hear('嗯打开它', desk=True)
        with patch.object(mac.time, 'time', return_value=mac.time.time()+1):
            self.assertEqual(dispatch.move_mac('打开找到的 1')['spoken'], '打开工作文件', '问过、他又开了口，才算')

    def test_seen_includes_dock_badge_even_when_window_unreadable(self):
        """微信不暴露控件树时也能返回程序坞未读红点；飞书同时带未读红点与控件；HANDS_OFF 软件不读红点。"""
        from subprocess import CompletedProcess
        wechat = mac.apps.App('微信', '/Applications/WeChat.app')
        lark = mac.apps.App('飞书', '/Applications/Lark.app')
        tower = mac.apps.App('Tower', '/Applications/Tower.app')
        dock_out = '微信\t\n飞书\t7\nTower\t2\n'
        with patch.object(mac.screen.subprocess, 'run', return_value=CompletedProcess([], 0, dock_out, '')):
            self.assertEqual(mac.screen.badge(wechat), '')
            self.assertEqual(mac.screen.badge(lark), '7')
            self.assertIsNone(mac.screen.badge(tower))
        with patch.object(mac.apps, 'find', side_effect=lambda n: wechat if n == '微信' else lark), \
                patch.object(mac.screen, 'badge', side_effect=lambda a: '' if a is wechat else '7'), \
                patch.object(mac.screen, 'listed', side_effect=[mac.act.Failed('微信不让别的程序看它里面有什么'), ('飞书', '页签 消息')]):
            got_w = mac.seen('微信')
            self.assertTrue(got_w['ok'])
            self.assertIn('未读红点：无', got_w['words'])
            got_l = mac.seen('飞书')
            self.assertTrue(got_l['ok'])
            self.assertEqual(got_l['words'], '未读红点：7条；页签 消息')


if __name__ == '__main__':
    unittest.main()
