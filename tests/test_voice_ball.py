"""语音小球的样子和动法只有一份总表：网页样式、带给灵动岛的图和动法都从它来，别处不许另写。"""
import base64
import os
import json
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from tests.test_voice_web import routes  # noqa: F401  先把服务端导入路径准备好
from tower_plugins.voice.ui import mirror_voice_ball as ball
from tower_plugins.voice.ui import mirror_voice_box as box
from tower_plugins.voice.ui import mirror_voice_look as table
from tower_plugins.voice.ui.mirror_voice_audio_ui import JS as AUDIO_JS
from tower_plugins.voice.ui.mirror_voice_look import BALL, LOOKS

ROOT = Path(__file__).resolve().parents[1]
IOS = ROOT / 'ios/TowerMirror/Sources/Shared/Widget'
CELLS = table.cells()
STALE = '总表改了，App 自带的那份要重画：python3 -m tower_plugins.voice.ui.mirror_voice_ball'


class VoiceBall(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=self.folder))
        self.enterContext(patch.object(ball, '_look', None))

    def draw(self):
        """要一次图，等后台画完。"""
        ball.look()
        for one in threading.enumerate():
            if one is not threading.current_thread() and getattr(one, '_target', None) is ball._draw:
                one.join(5)

    def test_looks_are_the_ones_on_the_web(self):
        self.assertIn(BALL, ball.page(), '样子直接用网页那份，不另写')
        with patch.object(ball, 'BALL', BALL + '.ball{opacity:.5}'):
            self.assertIn('opacity:.5', ball.page(), '网页改了，画出来的跟着变')

    def test_every_state_has_exactly_one_look(self):
        web = [state for look in LOOKS.values() for state in look['on']]
        self.assertEqual(sorted(web), sorted(re.findall(r"(\w+):\['", AUDIO_JS.split('const LOOK={')[1].split('};')[0])), '网页的状态在总表里要不多不少')
        cases = re.search(r'enum Phase: String, Codable, CaseIterable \{\s*case (.+)', (IOS / 'VoiceActivity.swift').read_text())[1].split(', ')
        self.assertEqual(sorted(table.play()), sorted(cases), 'App 的状态也是，少一个它就整份不要')

    def test_web_moves_as_the_table_says(self):
        rest, moving = BALL.split('@media(prefers-reduced-motion:no-preference){')
        self.assertNotRegex(rest, r'animation|transform|\bscale\s*:', '减弱动态时不能动')
        rules = {part: name for parts, name in re.findall(r'^(\S.*?)\{[^}]*?animation:(ball-\w+)', moving, re.M) for part in parts.split(',')}
        self.assertEqual(rules, {
            '[data-phase=hearing] .ball': 'ball-float',
            '[data-phase=starting] .ball': 'ball-breathe', '[data-phase=recognizing] .ball': 'ball-breathe', '[data-phase=thinking] .ball': 'ball-breathe',
            '[data-phase=starting] .ball:before': 'ball-turn', '[data-phase=recognizing] .ball:before': 'ball-turn', '[data-phase=thinking] .ball:before': 'ball-turn',
            '[data-phase=speaking] .ball': 'ball-bounce', '[data-phase=speaking] .ball:before': 'ball-turn',
        }, '没活动时（含 listening/opening）静止；说话中轻浮、在想立体摇摆配流光、在说轻弹转')
        self.assertEqual(BALL.count('animation:'), 7)  # 5 处球体状态动画 + 休眠球轻浮 + Z 冒泡上升

    def test_one_row_changes_the_web_and_the_phone(self):
        """对调在想和在回答：只动总表，网页和带给手机的一起换。"""
        thinking, speaking = LOOKS['thinking'], LOOKS['speaking']
        keep = lambda look: {key: look[key] for key in ('on', 'app')}
        with patch.dict(LOOKS, thinking={**speaking, **keep(thinking)}, speaking={**thinking, **keep(speaking)}):
            self.assertIn('.ball{--peak:1.222;animation:ball-breathe', table.move(LOOKS['speaking']))
            self.assertRegex(table.paint(LOOKS['thinking']), r'^\[data-phase=thinking\] .ball[^{]*\{--tone-a:var\(--ball-3\)')
            play, order = table.play(), table.cells()
        self.assertEqual((play['thinking']['motion'], play['speaking']['motion'], 'light' in play['speaking']), ('turn', 'breathe', False))
        self.assertEqual([order[play['thinking'][key]] for key in ('cell', 'light')], [('thinking', 'tint'), ('thinking', 'shine')])

    def test_play_tells_the_phone_everything(self):
        for state, one in table.play().items():
            with self.subTest(state):
                self.assertLess(max(one['cell'], one.get('light', 0)), len(CELLS))
                self.assertEqual(set(one) - {'cell'}, {'motion', *dict(still=(), follow=('reach',), breathe=('seconds', 'reach'), turn=('seconds', 'light'))[one['motion']]})
        self.assertEqual({state: one['motion'] for state, one in table.play().items()},
                         dict(listening='follow', hearing='follow', thinking='breathe', speaking='turn', standby='still', muted='still', lost='still', over='still'))

    def test_nobody_else_draws_the_ball(self):
        """颜色、动法在别处再写一份，改总表时就会漏掉它。"""
        own = {'tower_plugins/voice/ui/mirror_voice_look.py', 'tower_plugins/voice/ui/mirror_voice_box.py', 'tower_plugins/voice/ui/mirror_voice_ball.py', 'tower_app/features/web/core/ui_theme.py'}
        lent = re.compile(r'var\(--ball-\d(?:,var\(--acc\))?\)')  # 指令润色的输入框流光借用公共主题里的这几个颜色；只许引用，自己写色值照样拦
        read = lambda path: lent.sub('', path.read_text()) if path == ROOT / 'tower_plugins/prompt_opt/ui_css.py' else path.read_text()
        found = [f'{path.relative_to(ROOT)}：{copy}' for folder in ('tower_app', 'tower_plugins', 'skills') for path in (ROOT / folder).rglob('*.py') if str(path.relative_to(ROOT)) not in own
                 for copy in self.copies(read(path))]
        self.assertEqual(self.copies(lent.sub('', 'a{color:var(--ball-2,#8a68ff)}')), ['--ball-2'])
        self.assertEqual(found, [], '样子和动法只写在总表里')

    def test_the_box_borrows_everything_from_the_table(self):
        """贴着球的框：颜色、哪种状态怎么动、快慢都从总表来，自己不写。"""
        source = (ROOT / 'tower_plugins/voice/ui/mirror_voice_box.py').read_text()
        self.assertEqual(re.findall(r'--ball-[\w-]+|#[0-9a-f]{6}|data-phase=\w+', source), [])
        for name, look in LOOKS.items():
            css = '\n'.join(box.spread(look) + box.sway(look))
            for state in look['on']:
                self.assertIn(f'[data-phase={state}]', css, name)
            self.assertEqual('38%' in css, look['tint'] == 1, f'{name}：暗的没有彩色光晕')
        self.assertEqual([rule.split('#bead')[1] for rule in box.sway(LOOKS['listening'])[:1]], ['{scale:none;animation:none}'], '在听时框本体不跟着球飘或缩放')
        self.assertEqual([rule.split('#bead')[1] for rule in box.sway(LOOKS['thinking'])], ['{animation:none}', ':before{animation:none}'], '在想只有球动')
        self.assertIn('{animation:none}', '\n'.join(box.sway(LOOKS['speaking'])), '在说时框本体不跳动')
        self.assertIn('animation-duration:10.5s', '\n'.join(box.sway({**LOOKS['speaking'], 'seconds': 3})), '改总表，框跟着变')
        self.assertIn('animation-duration:4.9s', '\n'.join(box.sway(LOOKS['speaking'])), '框比球大，慢慢流，不能像走马灯')
        self.assertEqual(box.sway(LOOKS['standby']), [], '待命时不动')
        self.assertNotIn('filter:', box.CSS, '框一直在动，模糊每一帧都要重算')

    def test_the_phone_only_follows_the_table(self):
        """App 里画球的地方不按状态名写格子、动法、快慢：写了，改总表就漏掉它，还得重装。"""
        states = re.compile(r'(?:\.|")(?:' + '|'.join(table.play()) + r')\b')
        own = r'every\([\d.]|\?\?\s*(?:[1-9]|0\.)|scaleEffect\(1\.'
        for path in (IOS / 'VoiceBallLook.swift', IOS.parents[1] / 'Widget/VoiceBall.swift'):
            code = re.sub(r'//.*', '', path.read_text())
            self.assertEqual(states.findall(code), [], path.name)
            self.assertNotRegex(code, own, f'{path.name}：转多快、胀多大由总表定')
        self.assertTrue(states.findall('case .thinking: ball') and states.findall('play["speaking"]'), '拦得住')

    @staticmethod
    def copies(text):
        """另写的颜色、动画，或给小球加的样子；只摆大小和位置的不算。"""
        return re.findall(r'--ball-[\w-]+|ball-(?:turn|breathe|float|bounce)', text) + [
            rule for rule in re.findall(r'(?:\.ball|#ball|#bead)(?![\w-])[^{}]*\{[^}]*\}', text)
            if re.search(r'[{;\s](?:background|filter|opacity|animation|transform|scale|rotate|box-shadow|--tone-[abc])[\w-]*:', rule)]

    def test_a_second_copy_is_caught(self):
        for bad in ('#orb{--halo:0 0 9px var(--ball-2)}', '[data-phase=thinking] .ball{animation:spin 1s}', '.ball:before{opacity:.4}', '.x .ball{--tone-a:#f0f}', '#ball{animation:spin 1s}', '#bead{filter:blur(1px)}',
                    '.ball,.x{opacity:.4}', '.ball::before{background:red}', '.ball{box-shadow:0 0 9px red}', '.ball{scale:1.2}'):
            self.assertTrue(self.copies(bad), bad)
        self.assertEqual(self.copies('#orb .ball{width:100%;height:100%}'), [])

    def test_every_color_is_defined(self):
        with patch.object(ball, 'BALL', BALL + '.ball{color:var(--done)}'):      # 网页以后用到别的主题色，也要带得上
            page = ball.page()
        self.assertNotIn('prefers-color-scheme:dark', page, '岛是黑的，固定用深色那套，不看这台电脑眼下是深是浅')
        self.assertEqual(set(re.findall(r'var\((--[\w-]+)\)', page)) - set(re.findall(r'(--[\w-]+):', page)), set(), '少一个，那层底色就整个没了')

    @unittest.skipIf(os.environ.get('TOWER_TEST_SKIP_HEAVY') == '1', '并行跑时不开真浏览器')
    def test_draws_every_state(self):
        """真画一次：每格都有球，各是各的样子，和自带那张同样的格局。"""
        if not shutil.which('node') or subprocess.run(['node', str(ball.SHELL)], capture_output=True).returncode:
            self.skipTest('没有缓存的无头浏览器')
        with patch.object(ball, 'BALL', BALL + '.ball:before{background-color:var(--done)}'):
            recolored = ball.render()
        looks = {}
        for name, data in (('现画的', ball.render()), ('换了别的主题色', recolored), ('自带的', base64.b64decode(json.loads(ball.BUNDLED.read_text())['image']))):
            looks[name] = self.look(data)
            with self.subTest(name):
                self.check(looks[name])
        drift = max(abs(a-b) for cell in CELLS for one, two in zip(looks['现画的'][cell], looks['自带的'][cell]) for a, b in zip(one, two))
        self.assertLess(drift, 3, STALE)

    def check(self, looks):
        alpha = {cell: [point[3] for point in points] for cell, points in looks.items()}
        for cell in CELLS:
            self.assertEqual(alpha[cell][2], 0, f'{cell} 的四角要透明')
            if cell[1] != 'shine':
                self.assertGreater(min(alpha[cell][:2]), 90, f'{cell} 的球是空的')
        self.assertLess(max(max(alpha[name, 'whole']) for name in ('muted', 'lost', 'off')), 200, '暗的几种要透出岛的黑底，不能垫上灰')
        light = alpha['speaking', 'shine']
        self.assertEqual((light[0] > 90, light[1] > 90, light[3]), (True, True, 0), '只有左上、右下两处亮光，不带球身')
        self.assertEqual([min(looks[cell][0][:3]) > 215 for cell in (('listening', 'whole'), ('thinking', 'whole'), ('speaking', 'tint'))], [True, True, False], '要转的那格不带高光')
        for cell in (('listening', 'whole'), ('thinking', 'whole')):
            rim = [sum(point[:3]) for point in looks[cell][4:-1]]
            self.assertEqual(rim, sorted(set(rim)), f'{cell} 的球边上有一道白线：该从边往里越来越亮')
        (r, g, _, _), (r2, g2, _, _) = looks['thinking', 'whole'][-1], looks['speaking', 'tint'][-1]
        self.assertEqual((r > g, g2 > r2), (True, True), '在想是粉的，在回答是青的')
        self.assertEqual(len({tuple(points) for points in looks.values()}), len(CELLS), '有两种状态长得一样')

    @staticmethod
    def look(data):
        """每格取几点的颜色：左上亮点、右下亮处、角上、正中，再从顶边往里逐点，最后是左下。"""
        width, height = struct.unpack('>II', data[16:24])
        body, at = b'', 8
        while at < len(data):
            size, kind = struct.unpack('>I4s', data[at:at+8])
            body += data[at+8:at+8+size] if kind == b'IDAT' else b''
            at += size + 12
        raw, rows, step = zlib.decompress(body), [], width * 4 + 1
        for y in range(height):
            how, row, up = raw[y*step], bytearray(raw[y*step+1:(y+1)*step]), rows[-1] if rows else bytes(step-1)
            for i in range(step-1):
                a, b, c = (row[i-4], up[i], up[i-4]) if i > 3 else (0, up[i], 0)
                row[i] = (row[i] + (0, a, b, (a+b)//2, min((abs(b-c), 0, a), (abs(a-c), 1, b), (abs(a+b-2*c), 2, c))[2])[how]) & 255
            rows.append(row)
        return {cell: [tuple(rows[y][(n*height+x)*4:(n*height+x)*4+4]) for x, y in ((27, 22), (55, 67), (1, 1), (42, 42), *((42, y) for y in (0, 1, 2, 3, 4, 5, 13)), (15, 62))] for n, cell in enumerate(CELLS)}

    def test_a_broken_browser_leaves_nothing(self):
        def run(args, **_):
            if args[0] == 'node':
                return subprocess.CompletedProcess(args, 0, json.dumps(dict(shell='x')), '')
            Path(next(one for one in args if one.startswith('--screenshot='))[13:]).write_bytes(b'half')
            return subprocess.CompletedProcess(args, code, '', '崩了')
        with patch.object(ball.subprocess, 'run', side_effect=run):
            code = 0
            self.assertEqual(ball.render(), b'half')
            code = 9
            self.assertRaisesRegex(RuntimeError, '崩了', ball.render)

    def test_the_app_brings_the_same_one(self):
        """刚装好、还没锁过屏的手机用 App 自带的，要和总表一样。"""
        own = json.loads(ball.BUNDLED.read_text())
        self.assertEqual(own['play'], table.play(), STALE)
        side = int(re.search(r'side = (\d+)', (IOS / 'VoiceBallLook.swift').read_text())[1])
        self.assertEqual((side, struct.unpack('>II', base64.b64decode(own['image'])[16:24])), (ball.SIZE * 3, (side * len(CELLS), side)), STALE)

    def test_draws_once_in_the_background(self):
        go = threading.Event()
        with patch.object(ball, 'render', side_effect=lambda: go.wait(5) and b'\0\1\2') as render:
            self.assertEqual((ball.look(), ball.look()), ({}, {}), '还没画好不让锁屏等着')
            go.set()
            self.draw()
            self.assertEqual((ball.look(), ball.look()), (dict(image='AAEC', play=table.play()),) * 2)
        render.assert_called_once_with()

    def test_a_failure_is_noted_and_not_repeated(self):
        for error in (RuntimeError('没出图\n第二行'), subprocess.TimeoutExpired('x', 1), FileNotFoundError('node')):
            with self.subTest(error=error), patch.object(ball, '_look', None), patch.object(ball, 'render', side_effect=error) as render:
                self.draw()
                self.assertEqual((ball.look(), ball.look()), ({}, {}))
                render.assert_called_once_with()
        notes = (Path(self.folder) / 'voice-assistant.log').read_text().splitlines()
        self.assertEqual(len(notes), 3)
        self.assertIn('灵动岛的光球没画成', notes[0])
