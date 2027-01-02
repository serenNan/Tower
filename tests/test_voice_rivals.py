"""用户开了别的语音输入法：认得出是输入法在用麦克风，开会、录屏的不算；页面放开麦克风，用完自动接着听。"""
import json
import os
import plistlib
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_voice_mini_js import PHONE, VoiceMiniJs
from tower_plugins.voice.talk import voice_rivals as rivals
from tower_plugins.voice.ui import mirror_voice_routes as routes


class Rivals(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=str(self.root)))
        for name, value in dict(_libs=(None, None), _apps={}, _listed=-99.0, _seen=-99.0, _name='').items():
            self.enterContext(patch.object(rivals, name, value))
        self.enterContext(patch.object(rivals.sys, 'platform', 'darwin'))

    def app(self, where, **info):
        app = self.root/where
        (app/'Contents/MacOS').mkdir(parents=True)
        (app/'Contents/Info.plist').write_bytes(plistlib.dumps(info))
        return str(app/'Contents/MacOS/run')

    def test_which_apps_count(self):
        self.assertEqual(rivals.rival(self.app('Input Methods/甲输入法.app')), '甲输入法')
        self.assertEqual(rivals.rival(self.app('Input Methods/乙.app')+'/../Frameworks/帮手.app/Contents/MacOS/x'), '乙', '里面的帮手程序算它的')
        self.assertEqual(rivals.rival(self.app('Applications/丙.app', InputMethodConnectionName='x')), '丙')
        self.assertEqual(rivals.rival(self.app('Applications/Typeless.app')), 'Typeless')
        self.assertEqual(rivals.rival(self.app('Applications/会议.app')), '')
        for path in ('', '/usr/libexec/corespeechd', '/没有/这个.app/x'):
            self.assertEqual(rivals.rival(path), '')
        for name, broken in (('坏一', b'<?xml version="1.0"?><plist><dict>'), ('坏二', plistlib.dumps(['x'])), ('坏三', plistlib.dumps(3))):
            path = self.app(f'Applications/{name}.app')
            (Path(path).parents[1]/'Info.plist').write_bytes(broken)
            self.assertEqual(rivals.rival(path), '', name)
        with patch.dict(os.environ, TOWER_VOICE_RIVALS='会议, 别的'):
            self.assertEqual(rivals.rival(str(self.root/'Applications/会议.app/Contents/MacOS/run')), '会议')

    def test_only_the_one_with_the_mic_open(self):
        on, paths = set(), {11: '/Library/Input Methods/甲.app/Contents/MacOS/甲', 12: '/Applications/会议.app/Contents/MacOS/x'}
        def read(thing, what):
            return struct.pack('2I', 1, 2) if what == b'prs#' else struct.pack('I', thing+10) if what == b'ppid' else struct.pack('I', thing in on)
        with patch.object(rivals, '_read', side_effect=read), patch.object(rivals, '_path', side_effect=paths.get), patch.object(rivals, 'LOOK_S', 0):
            self.assertEqual(rivals.using(), '')
            on.add(2)
            self.assertEqual(rivals.using(), '', '开会占着麦克风不算')
            on.add(1)
            self.assertEqual(rivals.using(), '甲')
            on.clear()
            self.assertEqual(rivals.using(), '')

    def test_failing_to_look_never_mutes(self):
        with patch.object(rivals, '_look', side_effect=OSError):
            self.assertEqual(rivals.using(), '')
        with patch.object(rivals.sys, 'platform', 'linux'):
            self.assertEqual(rivals._look(), '')

    def test_waits_for_a_change(self):
        now = ['']
        with patch.object(rivals, 'using', side_effect=lambda: now[0]), patch.object(rivals, 'LOOK_S', .01):
            self.assertEqual(rivals.wait(False, .05), '', '一直没变：到点回来')
            threading.Timer(.05, lambda: now.__setitem__(0, '甲')).start()
            self.assertEqual(rivals.wait(False, 30), '甲')
            self.assertEqual(rivals.wait(False, 30), '甲', '已经变了：马上回来')

    def test_the_page_asks_by_the_state_route(self):
        got = []
        handler = SimpleNamespace(path='/voice/m?rival=1&wait=99', headers={}, reply=lambda code, data, *a, **k: got.append((code, json.loads(data))))
        with patch.object(rivals, 'wait', return_value='甲') as wait:
            self.assertTrue(routes.get(handler, '/voice/m', ''))
        wait.assert_called_once_with(True, 20)
        self.assertEqual(got, [(200, dict(rival='甲'))])


class RivalPage(VoiceMiniJs):
    BEFORE = '''let tellRival=null;const others=global.fetch,hangs=[];global.fetch=(url,opts={})=>url.startsWith('/voice/m?rival=')?(hangs.push(url),new Promise(done=>{tellRival=name=>done(ok({rival:name}))})):others(url,opts);
const say2=async name=>{tellRival(name);await flush()};'''

    def test_lets_go_and_comes_back(self):
        self.run_js('''
 assert.strictEqual(phase(),'listening');assert.ok(hangs[0].includes('rival=0&wait='));
 await say2('甲');assert.strictEqual(open,1,'麦克风不能关：一关就掐断输入法正录的那句');assert.strictEqual(phase(),'away');assert.ok(hangs.at(-1).includes('rival=1'));
 server.m.news={ids:['n1'],text:'论文完成了',links:[]};await refresh();assert.ok(!said.includes('论文完成了'),'他正听写，别出声');
 await say2('');assert.strictEqual(open,1);assert.strictEqual(phase(),'listening','用完自动接着听');
 await say2('甲');await tap();assert.strictEqual(open,1,'点圆球抢回来，不是静音');assert.strictEqual(phase(),'listening');
 await say2('');await say2('甲');assert.strictEqual(phase(),'away','下一回照样让');''')

    def test_nothing_else_lets_go_of_it_meanwhile(self):
        """改触发音量、十分钟没说话都不能这时关麦克风；用完了再换。"""
        self.run_js("""await say2('甲');store['tower.voice.gateAt']='60';window.dispatchEvent({type:'tower.voice.prefs'});await flush();assert.strictEqual(open,1);
 clock+=700000;await refresh();assert.strictEqual(open,1);assert.strictEqual(phase(),'away');await say2('');await flush();assert.strictEqual(open,1);""")

    def test_what_is_said_to_it_is_not_heard(self):
        """麦克风开着但一句不听；静音、关了就真放开。"""
        self.run_js("""const opened=()=>open;await say2('甲');run(0,1500);run(.1,1500);run(0,1500);await flush();
 assert.strictEqual(count('talk')+count('transcribe'),0,'说给输入法的不能收');assert.strictEqual(phase(),'away');assert.strictEqual(opened(),1);
 await say2('');assert.strictEqual(opened(),1,'接着用原来那支，不重开');await say();assert.strictEqual(count('talk'),1);
 await say2('甲');els.mute.onclick();await flush();assert.strictEqual(opened(),0,'静音要真关');""")

    def test_half_a_sentence_is_dropped(self):
        """抢在让开前听到的那一两个字，是说给别的输入法的：不发。"""
        self.run_js("""clock+=1000;run(0,300);run(.1,500);await flush();await say2('甲');assert.strictEqual(phase(),'away');await flush();
 assert.strictEqual(count('talk')+count('transcribe'),0);await say2('');assert.strictEqual(phase(),'listening');run(0,1500);await flush();assert.strictEqual(count('talk'),0);
 await say();assert.strictEqual(count('talk'),1,'让完照常听');""")

    def test_an_answer_that_comes_meanwhile_waits(self):
        """问完就去用输入法，答案这时才到：不念进他的听写，等多久都留着，用完念一次。"""
        self.run_js("""server.reply.spoken='论文在等你';await say();await say2('甲');await poll();assert.ok(!said.includes('论文在等你'));assert.strictEqual(phase(),'away');
 clock+=300000;await say2('');assert.deepStrictEqual(said.filter(one=>one==='论文在等你'),['论文在等你']);await say2('甲');await say2('');""")

    def test_muting_meanwhile_does_not_start_reading(self):
        self.run_js("""server.reply.spoken='论文在等你';await say();await say2('甲');await poll();const n=said.length;els.mute.onclick();await flush();
 await say2('甲');await say2('甲');assert.strictEqual(said.length,n,'它还在听写');assert.strictEqual(open,0);await say2('');assert.strictEqual(said.length,n+1);assert.strictEqual(open,0,'静音还是静音')""")

    def test_taking_back_or_switching_off_goes_on_reading(self):
        for back in ("await tap()", "store['tower.voice.giveWay']='0';window.dispatchEvent({type:'tower.voice.prefs'});await flush()"):
            with self.subTest(back):
                self.run_js("""server.reply.spoken='论文在等你';await say();await say2('甲');await poll();const n=said.length;BACK;assert.strictEqual(said.length,n+1);assert.strictEqual(phase(),'speaking');
 ended();await flush();await say2('');assert.strictEqual(said.length,n+1,'只念一次');assert.strictEqual(open,1);""".replace('BACK', back))

    def test_turning_the_page_meanwhile(self):
        """让着的时候换页、退回来：新页一打开就知道还在让，不先念半截；用完念一次。"""
        for move in ('await turn()', 'await leave();for(const fn of wins.pageshow||[])fn({persisted:true});await flush()'):
            with self.subTest(move):
                self.run_js("""server.reply.spoken='论文在等你';await say();await say2('甲');await poll();const n=said.length;MOVE;await refresh();
 assert.strictEqual(said.length,n,'还在听写，不念');assert.strictEqual(open,0);assert.ok(hangs.at(-1).includes('rival=1'));await say2('');await flush();
 assert.strictEqual(said.length,n+1);ended();await flush();await say2('甲');assert.strictEqual(phase(),'away','下一回照样让');await say2('');assert.strictEqual(said.length,n+1);""".replace('MOVE', move))

    def test_reading_switched_off_meanwhile(self):
        self.run_js("""server.reply.spoken='论文在等你';await say();await say2('甲');await poll();const n=said.length;els.auto.checked=false;await say2('');assert.strictEqual(said.length,n);await turn();await refresh();assert.strictEqual(said.length,n,'换了页也不翻旧话');""")

    def test_the_phone_app_never_lets_go(self):
        self.run_js("""assert.strictEqual(hangs.length,0);assert.strictEqual(phase(),'listening');""", phone=PHONE)

    def test_what_was_being_read_goes_on_afterwards(self):
        self.run_js('''server.reply.spoken='论文在等你';await say();await poll();assert.strictEqual(phase(),'speaking');const n=said.length;
 await say2('甲');assert.strictEqual(phase(),'away','正念着也停下，别念进他的听写里');assert.strictEqual(said.length,n);
 await say2('');assert.strictEqual(said.length,n+1);assert.ok('论文在等你'.endsWith(said.at(-1)));assert.strictEqual(phase(),'speaking');''')

    def test_switch_off_keeps_listening(self):
        self.run_js("""assert.strictEqual(hangs.length,0);assert.strictEqual(phase(),'listening');""", left="store['tower.voice.giveWay']='0';")

    def test_muted_page_does_not_keep_asking(self):
        self.run_js("""await tap();assert.strictEqual(phase(),'muted');await say2('');const n=hangs.length;await flush();assert.strictEqual(hangs.length,n);await tap();assert.strictEqual(hangs.length,n+1);""")

    def run_js(self, scene, phone='', **more):
        super().run_js(scene, before=phone+self.BEFORE, **more)


for name in [name for name in dir(VoiceMiniJs) if name.startswith('test_')]:      # 只借它的假页面，不重跑它的用例
    setattr(RivalPage, name, None)
del VoiceMiniJs

if __name__ == '__main__':
    unittest.main()
