import http.client
import json
import os
import plistlib
import re
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from tests import voice_judge_fake
from tests.test_mirror_server import Base, KEY, srv
from tower_plugins.voice.talk import mac
from tower_plugins.voice.ui import mirror_voice_routes as routes


class VoiceWeb(Base):
    def setUp(self):
        super().setUp()
        # 不碰本机正在用的前台记录、待确认内容和电话桥
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, TOWER_VOICE_FRONT_STATE=folder+'/front.json',
                                     TOWER_VOICE_CONFIRM_DIR=folder+'/confirm', TOWER_VOICE_TESTBOX_DIR=folder,
                                     TOWER_VOICE_FOLLOW_DIR=folder+'/follow', TOWER_LOG_DIR=folder, TOWER_VOICE_HEAR_WINDOWS=''))      # 也别连真的 Windows
        self.personal = self.enterContext(patch.object(routes.dispatch, '_everyone', return_value=[]))
        self.enterContext(patch.object(routes.record.polish, 'ask', side_effect=OSError('测试里不连模型')))
        voice_judge_fake.install(self)
        self.enterContext(patch.object(mac.apps, 'installed', return_value=[]))
        self.enterContext(patch.object(mac.apps, 'running', return_value=[]))
        self.enterContext(patch.dict(routes.direct._asked, clear=True))
        self.prepare = self.enterContext(patch.object(routes.audio, 'prepare'))
        self.ball = self.enterContext(patch('tower_plugins.voice.ui.mirror_voice_ball.look', return_value=dict(image='AAEC', play={})))      # 不真开浏览器画

    def post(self, path, body, token=True, **headers):
        conn = http.client.HTTPConnection(self.host, timeout=5)
        conn.request('POST', '/voice/'+path, body.encode() if isinstance(body,str) else body, {'Content-Type':'application/json',
                     'Origin':'http://'+self.host, 'X-Board-Token':srv.csrf(KEY) if token else '', **headers})
        response = conn.getresponse()
        self.payload = response.read()
        self.mime = response.getheader('Content-Type')
        self.stand_in = response.getheader('X-Voice-Stand-In')
        conn.close()
        return response.status

    def test_page(self):
        code, body, response = self.req('GET', '/voice')
        self.assertEqual(code, 200)
        self.assertNotIn('id="mount"', body)
        self.assertIn('id="orb"', body)
        for chatter in ('你的个人会话', '也可以直接说', '说完停一下就发出去，不用点'):      # 状态看光球，不写成一段段的字
            self.assertNotIn(chatter, body)
        self.assertIn('window.__tnNav=', body.split('</head>')[0])
        self.assertIn("connect-src 'self'", response.getheader('Content-Security-Policy'))
        for part in ('document.hidden', '5000', 'X-Board-Token', '/voice/summary'):
            self.assertIn(part, body)

    def test_rules_can_be_read(self):
        code, body, _ = self.req('GET', '/voice/rules')
        rows = json.loads(body)['rules']
        self.assertEqual((code, rows[0]['name']), (200, 'README'))
        self.assertLessEqual({'aim', 'mac', 'pages', 'risk', 'reply', 'front'}, {row['name'] for row in rows})
        for row in rows:                                   # 每份开头两行：标题，和一句管什么
            self.assertTrue(row['title'] and row['about'] and row['html'], row['name'])
            self.assertNotIn('.md)', row['html'])

    def test_style_is_read_and_rewritten(self):
        from tower_plugins.voice.talk import cast
        code, body, _ = self.req('GET', '/voice/style')
        self.assertEqual((code, [row['voice'] for row in json.loads(body)['styles']]), (200, list(cast.CAST)))
        self.assertEqual(self.post('style', json.dumps(dict(voice='xiaohei', text='你是小黑。\n'))), 200)
        self.assertEqual(json.loads(self.payload)['text'], '你是小黑。')
        self.assertEqual(cast.persona('xiaohei'), '你是小黑。')
        self.assertEqual(self.post('style', json.dumps(dict(voice='xiaohei', text='字'*cast.LIMIT), ensure_ascii=True)), 200)
        for bad in (dict(voice='nobody', text='x'), dict(voice='../xiaohei', text='x'), dict(voice=['xiaohei'], text='x'), dict(voice='xiaohei'), dict(voice='xiaohei', text=None), dict(voice='xiaohei', text='x', more=1), dict(text='x')):
            self.assertEqual(self.post('style', json.dumps(bad)), 400, bad)
        self.assertEqual(self.post('style', json.dumps(dict(voice='xiaohei', text='长'*(cast.LIMIT+1)), ensure_ascii=False)), 400)
        self.assertIn(str(cast.LIMIT), json.loads(self.payload)['error'])
        self.assertEqual(cast.persona('xiaohei'), '字'*cast.LIMIT)
        with patch.object(cast.safe_save, 'write', side_effect=OSError('满了')):
            self.assertEqual(self.post('style', json.dumps(dict(voice='xiaohei', text='新的'))), 503)
        self.assertEqual(cast.persona('xiaohei'), '字'*cast.LIMIT)
        self.assertEqual(self.post('style', json.dumps(dict(voice='xiaohei', text='x')), token=False), 403)

    def test_confirmed_step_goes_back_to_front_and_test_carries_on(self):
        box, pending = routes.dispatch.testbox, routes.dispatch.pending
        box.submit('甲', '改表格', '1. 步', pane='w1:p2', session_id='s')
        pane = dict(pane_id='w1:p1', channel='web', agent_status='idle')
        self.personal.return_value = [dict(id='2', personal=False, busy=False, pane_id='w1:p2', title='甲', agent='claude', status='idle', awaiting='', last_line='')]
        for code, decided in ((200, True), (500, True), (OSError('断了'), True), (200, False)):
            pending.hear('测', None)
            box.begin('1', pending.turn())
            item = pending.create(turn=pending.turn(), identity=['mac', 'vision_edit'], name='浏览器', text='改字', prompt='要改吗')
            pending.told(item)
            with self.subTest(code=code, decided=decided), patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.front, 'touch'), \
                    patch.object(routes.front, 'sid', return_value='f'), patch.object(routes.dispatch, 'sid', return_value='f'), patch.object(routes.dispatch, '_prompts', return_value=[]), \
                    patch.object(routes.audio, 'latest_reply', return_value={}), patch.object(mac, 'confirmed', return_value=dict(ok=True, spoken='改成了')) as did, \
                    patch.object(routes.mirror_send, 'send', side_effect=[code if isinstance(code, OSError) else (code, '')]) as send:
                status, out = routes._web('talk', '确认' if decided else '取消', 'w1:p1')
            self.assertEqual((status, out['ok'], did.call_count), (200, True, int(decided)))
            if not decided:
                send.assert_not_called()
                continue
            self.assertEqual('handled' in out, code != 200)        # 没送进前台：照常把结果念给他
            if code == 200:
                self.assertIn('结果：改成了。接着测下一步', send.call_args.args[1])
                self.assertEqual(box.running(pending.turn())['id'], '1')      # 后面还有要确认的，照样接得上
            else:
                self.assertEqual(out['spoken'], '改成了。要接着测就说「继续测」')

    def test_button_confirm_tells_how_to_carry_on(self):
        box, pending = routes.dispatch.testbox, routes.dispatch.pending
        box.submit('甲', '改表格', '1. 步', pane='w1:p2', session_id='s')
        for testing in (True, False):
            pending.hear('测', None)
            if testing:
                box.begin('1', pending.turn())
            item = pending.create(turn=pending.turn(), identity=['mac', 'vision_edit'], name='浏览器', text='改字', prompt='要改吗')
            with self.subTest(testing=testing), patch.object(mac, 'confirmed', return_value=dict(ok=True, spoken='改成了')):
                self.assertEqual(self.post('confirm', json.dumps(dict(id=item['id'], accept=True))), 200)
                self.assertEqual(json.loads(self.payload)['spoken'], '改成了'+(routes.RESUME if testing else ''))

    def test_page_on_screen_reaches_the_front(self):
        body = json.dumps(dict(text='我现在在哪', pane_id='w1:p1', on='/quota'))
        with patch.object(routes, '_web', return_value=(200, {})) as web:
            self.assertEqual(self.post('talk', body), 200)
            self.assertEqual(web.call_args.kwargs['on'], '/quota')
            self.assertEqual(self.post('talk', json.dumps(dict(text='问', pane_id='w1:p1', on=['/quota']))), 400)
            self.assertEqual(self.post('talk', json.dumps(dict(text='问', pane_id='w1:p1'))), 200)       # 没刷新的旧页面不带这一项

    def test_web_controls(self):
        body = self.req('GET', '/voice')[1]
        for part in ('开始对话', '静音', '自动播报', '声音', '试听', '也可以打字', 'Telegram 电话', '看完整记录', 'audioWorklet',
                     '请用本机地址或 HTTPS 打开以启用麦克风', '未获得麦克风权限', '未检测到可用麦克风'):
            self.assertIn(part, body)
        for gone in ('点击说话', 'SpeechRecognition', '刷新状态'):
            self.assertNotIn(gone, body)
        self.assertNotIn('<iframe', re.sub(r'<script.*?</script>', '', body, flags=re.S))   # 脚本里点了才建的侧栏不算

    def test_native_microphone(self):
        root = Path(__file__).resolve().parents[1]/'ios/TowerMirror'
        project = (root/'project.yml').read_text()
        for name in ('Info.plist', 'Mac-Info.plist'):
            info = plistlib.loads((root/name).read_bytes())
            for key in ('NSMicrophoneUsageDescription', 'NSSpeechRecognitionUsageDescription'):
                self.assertTrue(info[key])
                self.assertEqual(project.count(key+': '+info[key]), 1)       # 手机和 Mac 的听写不在一处，说明各写各的
        key = 'com.apple.security.device.audio-input'
        self.assertTrue(plistlib.loads((root/'TowerMac.entitlements').read_bytes())[key])
        self.assertIn(key+': true', project)

    def test_only_one_page_is_heard(self):
        with patch.object(routes, '_active', None), patch.object(routes, '_talking', (None, 0)), patch.object(routes.asr, 'transcribe', return_value=dict(ok=True, text='好')) as recognize:
            for page in ('', 'a b', 'x'*21, 3):
                self.assertEqual(self.post('ear', json.dumps(dict(page=page))), 400)
            self.assertEqual(self.post('ear', json.dumps(dict(page='a')), False), 403)
            self.assertEqual(self.post('ear', json.dumps(dict(page='a'))), 200)
            self.assertEqual(self.post('ear', json.dumps(dict(page='b'))), 200)          # 后打开的接走
            self.assertEqual(self.post('transcribe', b'x', **{'X-Voice-Page': 'a'}), 200)
            self.assertEqual(json.loads(self.payload), dict(ok=False, quiet=True, elsewhere=True))
            recognize.assert_not_called()
            self.assertEqual(self.post('transcribe', b'x', **{'X-Voice-Page': 'b'}), 200)
            recognize.assert_called_once()
            def slow(*_):                                  # 识别、合成途中被接管：出结果那一刻再核一次
                routes._active = 'c'
                return dict(ok=True, text='旧指令')
            recognize.side_effect = slow
            self.post('transcribe', b'x', **{'X-Voice-Page': 'b'})
            self.assertEqual(json.loads(self.payload), dict(ok=False, quiet=True, elsewhere=True))
            with patch.object(routes.audio, 'synthesize', return_value=(b'mp3', 'audio/mpeg')):
                self.assertEqual(self.post('tts', '{"text":"好"}', **{'X-Voice-Page': 'b'}), 409)
                self.assertEqual(self.post('tts', '{"text":"好"}', **{'X-Voice-Page': 'c'}), 200)
                ear = lambda page: (self.post('ear', json.dumps(dict(page=page))), json.loads(self.payload)['wait'])[1]
                self.assertEqual(ear('c'), 0)                       # 自己刚念的不用等
                self.assertTrue(0 < ear('d') < 3)                   # 那边还在念短句：等它念完
                self.post('tts', json.dumps(dict(text='长'*200)), **{'X-Voice-Page': 'd'})
                self.assertEqual(ear('e'), routes.YIELD)            # 念长句：最多等到它刷新让开
            routes._active = 'b'
            with patch.object(routes.front, 'panes', return_value=[]), patch.object(routes.front, 'find_front_pane', return_value=None):
                self.assertEqual(json.loads(self.req('GET', '/voice/m')[1])['active'], 'b')

    def test_transcribe(self):
        with patch.object(routes.asr, 'transcribe', return_value=dict(ok=True,text='你好')) as recognize:
            self.assertEqual(self.post('transcribe', b'a', False), 403)
            for size in ('0','-1','bad',str(10*1024*1024+1)):
                self.assertEqual(self.post('transcribe', b'', **{'Content-Length':size}), 400)
            recognize.assert_not_called()
            self.assertEqual(self.post('transcribe', b'\xff\x00', **{'Content-Type':'audio/webm'}), 200)
            recognize.assert_called_once_with(b'\xff\x00','audio/webm',[*routes.names.HINTS, *routes.cast.called()])
            self.assertEqual(json.loads(self.payload),recognize.return_value)

    def test_mobile_layout(self):
        from tower_plugins.voice.ui.mirror_voice_css import CSS
        for rule in ('env(safe-area-inset-top) + 4px) 120px', '100dvh - 54px - env(safe-area-inset-bottom)', 'prefers-reduced-motion'):
            self.assertIn(rule, CSS)
        from tower_plugins.voice.ui.mirror_voice_css import BALL
        self.assertNotIn('--wait', BALL)         # 光球只有一套颜色：橙色的那种太突兀，用户不要
        self.assertNotIn('.say', CSS)            # 和右下角性能小圆圈的定位规则撞名，会压住输入框

    def test_talk_reply(self):
        headers = {'X-Board-Token':srv.csrf(KEY)}
        self.assertEqual(self.req('GET', '/voice/reply')[0], 403)
        self.assertEqual(self.post('talk', '{}', False), 403)
        self.assertEqual(self.post('talk', '{"text":"问"}'), 400)
        self.assertEqual(self.req('GET', '/voice/reply', **headers)[0], 400)
        with patch.object(routes.front, 'find_front_pane') as find, patch.object(routes.mirror_send, 'send') as send, \
             patch.object(routes.audio, 'latest_reply', return_value={'turn':'old', 'busy':False}) as latest:
            for pane in (None, {'channel':'phone'}):
                find.return_value = pane
                self.assertEqual(self.post('talk', '{"text":"问","pane_id":"w1:p1"}'), 409)
                self.assertEqual(self.req('GET','/voice/reply?pane_id=w1:p1', **headers)[0], 409)
            send.assert_not_called()
            find.return_value = {'channel':'web','pane_id':'w1:p1','agent':'pi'}
            send.return_value = 202, '已发送'
            self.assertEqual(self.post('talk', '{"text":"问","pane_id":"w1:p1"}'), 202)
            self.assertEqual(send.call_args.args[0]['id'], 'w1:p1')
            self.assertEqual(send.call_args.args[1], '问')
            self.assertEqual(json.loads(self.payload)['turn'], 'old')
            self.assertEqual(json.loads(self.req('GET','/voice/reply?pane_id=w1:p1', **headers)[1]), latest.return_value)

    def test_tts(self):
        self.assertEqual(self.post('tts', '{}', False), 403)
        with patch.object(routes.audio, 'synthesize', return_value=(b'\xffaudio','audio/mpeg')) as speak:
            for body in ('{"text":" "}', '{"text":"问","voice":[]}', '{"text":"问","voice":"other"}'):
                self.assertEqual(self.post('tts', body), 400)
            speak.assert_not_called()
            for voice in ('local','xiaoyi','yunxi','xiaoxiao'):
                self.assertEqual(self.post('tts', json.dumps(dict(text='问',voice=voice))), 200)
                speak.assert_called_with('问', voice=voice)
                self.assertEqual((self.payload,self.mime), speak.return_value)
            speak.return_value = None, None
            self.assertEqual(self.post('tts', '{"text":"问"}'), 503)

    def test_others_yield_while_this_computer_speaks(self):
        """这台电脑忙的时候放音断断续续：从它的喇叭念话时让别的活让路；声音从手机出的不用。"""
        with patch.object(routes.audio, 'synthesize', return_value=(b'mp3', 'audio/mpeg')) as speak, patch.object(routes.heavy_guard, 'speaking') as speaking:
            speak.side_effect = lambda *_, **__: (speaking.assert_called_once(), (b'mp3', 'audio/mpeg'))[1]      # 合成那会儿就开始让
            self.assertEqual(self.post('tts', json.dumps(dict(text='好'*40))), 200)
            self.assertEqual([call.args[0] for call in speaking.call_args_list], [6, 12])                       # 念多久让多久
            speaking.reset_mock()
            self.assertEqual(self.post('tts', json.dumps(dict(text='好'*40, pace=-20))), 200)
            self.assertEqual(speaking.call_args.args[0], 14.5)                                                  # 说得慢就多让一会儿
            speaking.reset_mock()
            speak.side_effect = None
            self.assertEqual(self.post('tts', '{"text":" "}'), 400)
            with patch.object(routes, '_here', return_value=False):
                self.assertEqual(self.post('tts', '{"text":"好"}'), 200)
        handler = lambda ip, **headers: Mock(client_address=(ip, 1), headers=headers)
        self.assertEqual([routes._here(one) for one in (handler('127.0.0.1'), handler('192.168.2.51'), handler('127.0.0.1', **{'Cf-Connecting-Ip': '1.2.3.4'}))], [True, False, False])

    def test_tts_tells_who_is_speaking(self):
        with patch.object(routes.audio, 'synthesize', return_value=(b'edge', 'audio/mpeg')), patch.object(routes.audio.windows, 'say') as say:
            for voice, own, heard in (('xiaohei', b'own', None), ('shanxin', None, '1'), ('xiaoyi', b'own', None)):
                say.return_value = own
                self.assertEqual(self.post('tts', json.dumps(dict(text='好', voice=voice, pace=10))), 200)
                self.assertEqual((self.payload, self.stand_in), (b'own' if voice == 'xiaohei' else b'edge', heard), voice)
            self.assertEqual([call.args[0] for call in say.call_args_list], ['xiaohei', 'shanxin'])
        with patch.object(routes.dispatch, '_everyone', return_value=[]):
            self.assertEqual(self.post('ready', '{"typed":true,"voice":"xiaobai"}'), 200)
        self.prepare.assert_called_once_with('xiaobai')

    def test_talk_in_character(self):
        pane = {'channel':'web','pane_id':'w1:p1','agent':'pi','agent_session':{'value':'front-in-character'}}
        def talk(**more):
            with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.audio, 'latest_reply', return_value={}), \
                 patch.object(routes.mirror_send, 'send', return_value=(202, '')) as send:
                return self.post('talk', json.dumps(dict(text='论文那个怎么样了', pane_id='w1:p1', **more))), send.call_args and send.call_args.args[1]
        for bad in ('nobody', 1, None, '../xiaohei'):
            self.assertEqual(talk(voice=bad), (400, None), bad)
        self.assertIn('（口吻：从这句起，你是小黑', talk(voice='xiaohei')[1])
        self.assertNotIn('口吻', talk()[1])                                       # 旧页面没说用的哪个声音

    def test_switches_voice_by_word_of_mouth(self):
        pane = {'channel':'web','pane_id':'w1:p1','agent':'pi'}
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.mirror_send, 'send') as send:
            for state, words in (('ready', '好，换成小黑了'), ('off', '自动换过去')):
                with patch.object(routes.audio.windows, 'state', return_value=state):
                    self.assertEqual(self.post('talk', '{"text":"把声音换成小黑的声音","pane_id":"w1:p1","voice":"xiaoyi"}'), 200)
                data = json.loads(self.payload)
                self.assertEqual((data['handled'], data['voice']), (True, 'xiaohei'))
                self.assertIn(words, data['spoken'])
            send.assert_not_called()

    def test_correcting_a_waiting_order_is_not_a_voice_switch(self):
        with patch.object(routes.switch, 'handle', return_value=dict(spoken='好', voice='xiaohei')) as handle, \
             patch.object(routes.front, 'find_front_pane', return_value={'channel':'web','pane_id':'w1:p1','agent':'pi'}):
            for item in (None, dict(id='a', name='B', text='图用小黑')):
                with patch.object(routes.dispatch.pending, 'current', return_value=item):
                    self.post('talk', '{"text":"改成小白","pane_id":"w1:p1","voice":"xiaoyi"}')
                self.assertIs(handle.call_args.args[-1], bool(item))

    def test_status_tells_how_windows_is_doing(self):
        with patch.object(routes.front, 'panes', return_value=[]), patch.object(routes.bridge, 'status', return_value={}), patch.object(routes.phone, 'listening', return_value=False), \
             patch.object(routes.audio.windows, 'state', return_value='loading'), patch.object(routes.audio.windows, 'resume') as resume:
            for pane, asked in ((None, 0), (dict(pane_id='w1:p2', channel='phone'), 0), (dict(pane_id='w1:p2', channel='web'), 1)):
                with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.front, 'crashed', return_value=False), \
                     patch.object(routes.phone, 'ensure'), patch.object(routes.front, 'renew_later'), patch.object(routes.record, 'left'):
                    self.assertEqual(json.loads(self.req('GET', '/voice/m')[1])['windows'], 'loading')
                self.assertEqual(resume.call_count, asked)

    def test_guards(self):
        for path in ('start','stop','call','hangup','mode','speak','confirm'):
            self.assertEqual(self.post(path, '{}', False), 403)
            self.assertEqual(self.post(path, '{'), 400)
        self.assertEqual(self.post('mode', '{"wake":1}'), 400)
        self.assertEqual(self.post('dispatch', '{"target":"B","text":"部署"}'), 404)

    def test_confirm(self):
        with patch.object(routes.dispatch, 'confirm', return_value=(202, dict(ok=True, spoken='已发给B'))) as confirm, \
             patch.object(routes.dispatch, 'cancel', return_value=(200, dict(ok=True, spoken='已取消'))) as cancel:
            for body in ('{}', '{"id":"a"}', '{"id":1,"accept":true}', '{"id":"a","accept":1}', '{"id":"a","accept":true,"x":1}'):
                self.assertEqual(self.post('confirm', body), 400)
            confirm.assert_not_called()
            self.assertEqual(self.post('confirm', '{"id":"a","accept":true}'), 202)
            confirm.assert_called_once_with('a')
            self.assertEqual(self.post('confirm', '{"id":"a","accept":false}'), 200)
            cancel.assert_called_once_with('a')

    def test_spoken_confirm_skips_front(self):
        pane = {'channel':'web','pane_id':'w1:p1','agent':'pi'}
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.mirror_send, 'send') as send, \
             patch.object(routes.dispatch, 'decide', return_value='已发给B') as decide:
            self.assertEqual(self.post('talk', '{"text":"确认","pane_id":"w1:p1"}'), 200)
            self.assertEqual(decide.call_args.args[0], '确认')
            decide.assert_called_once()
            self.assertEqual(json.loads(self.payload)['spoken'], '已发给B')
            send.assert_not_called()

    def test_talk_records_user_words(self):
        self.enterContext(patch.object(routes.dispatch, '_now', return_value='（现在）'))
        pane = {'channel':'web','pane_id':'w1:p1','agent':'pi'}
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.audio, 'latest_reply', return_value={}), \
             patch.object(routes.mirror_send, 'send', return_value=(202, '')) as send, patch.object(routes.dispatch, 'hear') as hear:
            self.assertEqual(self.post('talk', '{"text":"让B继续","pane_id":"w1:p1"}'), 202)
            self.personal.return_value = [dict(personal=True, title='#B 论文完善', awaiting='', last_line='', status='idle', busy=False)]
            self.assertEqual(self.post('talk', '{"text":"让B继续","pane_id":"w1:p1"}'), 202)
        full = '用户说：「让B继续」（会话现状：'+routes.dispatch.LEGEND+'个人会话1个。停着1个：论文完善）'+'（现在）'+routes.dispatch.REMIND
        self.assertEqual([call.args for call in hear.call_args_list], [('让B继续', '让B继续'), ('让B继续', full)])
        self.assertEqual(send.call_args.args[1], full)

    def test_front_is_told_once(self):
        pane = {'channel':'web','pane_id':'w1:p1','agent':'pi','agent_session':{'value':'front-told-once'}}
        self.personal.return_value = [dict(personal=True, title='#B 论文完善', awaiting='', last_line='', status='idle', busy=False)]
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.audio, 'latest_reply', return_value={}), \
             patch.object(routes.mirror_send, 'send', side_effect=[(500, ''), (202, ''), (202, '')]) as send, patch.object(routes.dispatch, 'hear'):
            for _ in range(3):
                self.post('talk', '{"text":"谁在等我","pane_id":"w1:p1"}')
        self.assertEqual(['论文完善' in call.args[1] for call in send.call_args_list], [True, True, False])       # 没送到的不算告诉过

    def test_taken_over_words_are_not_sent(self):
        body = '{"text":"确认","pane_id":"w1:p1","heard":true}'
        taken = []

        def find():                                          # 排队等前台时才被别的窗口接走，也要拦住
            taken and setattr(routes, '_active', 'b')
            return dict(pane_id='w1:p1', channel='web')
        with patch.object(routes, '_active', 'a'), patch.object(routes.front, 'find_front_pane', side_effect=find), \
                patch.object(routes.dispatch, 'decide', return_value='已发给论文') as decide:
            self.assertEqual(self.post('talk', body, **{'X-Voice-Page': 'a'}), 200)
            self.assertEqual(decide.call_args.args[0], '确认')
            taken.append(True)
            self.assertEqual(self.post('talk', body, **{'X-Voice-Page': 'a'}), 200)
            self.assertEqual(json.loads(self.payload), dict(ok=True, elsewhere=True))
            decide.assert_called_once()
            self.assertEqual(self.post('talk', body, **{'X-Voice-Page': 'b'}), 200)
            self.assertEqual(self.post('talk', body.replace(',"heard":true', ''), **{'X-Voice-Page': 'a'}), 200)    # 打字不受影响
            self.assertEqual(decide.call_count, 3)
            self.assertEqual(self.post('talk', '[]', **{'X-Voice-Page': 'a'}), 400)

    def test_taken_over_while_composing(self):
        sent = []

        def send(target, text, still_current):
            sent.append(still_current())
            return 409, '没发'

        def current(pane):                                   # 核对会话身份的当口被接走
            routes._active = 'b'
            return True
        with patch.object(routes, '_active', 'a'), patch.object(routes.front, 'find_front_pane', return_value=dict(pane_id='w1:p1', channel='web')), \
                patch.object(routes.dispatch, 'decide', return_value=None), patch.object(routes.dispatch, 'hear'), patch.object(routes.dispatch, '_current', side_effect=current), \
                patch.object(routes.audio, 'latest_reply', return_value={}), patch.object(routes.mirror_send, 'send', side_effect=send):
            self.assertEqual(self.post('talk', '{"text":"继续","pane_id":"w1:p1","heard":true}', **{'X-Voice-Page': 'a'}), 409)
        self.assertEqual(sent, [False])

    def test_asked_result_skips_front(self):
        pane = {'channel':'web','pane_id':'w1:p1','agent':'pi'}
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.mirror_send, 'send') as send, \
                patch.object(routes.dispatch, 'asked', return_value=dict(ids=['a'], text='论文好了')):
            self.assertEqual(self.post('talk', '{"text":"做完了吗","pane_id":"w1:p1"}'), 200)
        self.assertEqual(json.loads(self.payload), dict(ok=True, handled=True, spoken='论文好了', ids=['a']))
        send.assert_not_called()

    def test_mini_status_is_light(self):
        pane = {'channel':'web','pane_id':'w1:p1','agent':'pi'}
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.front, 'panes', return_value=[]), \
                patch.object(routes.bridge, 'status') as bridge, patch.object(routes.diary, 'recent') as history, patch.object(routes.dispatch, 'news', return_value=None):
            data = json.loads(self.req('GET', '/voice/m?mini=1')[1])
            self.assertEqual((data['running'], data['channel'], data['pane_id'], data['tell']), (True, 'web', 'w1:p1', True))
            self.assertRegex(data['build'], r'^[0-9a-f]{12}$')
            bridge.assert_not_called()
            history.assert_not_called()

    def test_gone_page_frees_the_microphone(self):
        with patch.object(routes, '_active', None), patch.object(routes, '_seen', 0), patch.object(routes.front, 'find_front_pane', return_value=None), \
                patch.object(routes.front, 'panes', return_value=[]), patch.object(routes.front, 'crashed', return_value=False):
            active = lambda page: json.loads(self.req('GET', '/voice/m?mini=1', **{'X-Voice-Page': page})[1])['active']
            self.post('ear', json.dumps(dict(page='a')))
            self.assertEqual(active('b'), 'a')
            routes._seen -= 10
            self.assertEqual(active('b'), 'a')
            self.assertEqual(active('a'), 'a')               # 它还在刷新：重新计时
            routes._seen -= 10
            self.assertEqual(active('b'), 'a')
            routes._seen -= 3
            self.assertIsNone(active('b'))                   # 关掉 12 秒以上：空出来
            self.post('ear', json.dumps(dict(page='a')))
            self.assertEqual(self.post('ear', json.dumps(dict(page='b', leave=True))), 200)
            self.assertEqual(active('b'), 'a')               # 只能让出自己占的
            self.post('ear', json.dumps(dict(page='a', leave=True)))
            self.assertIsNone(active('b'))                   # 切走时主动让出：不用等
            self.assertEqual(self.post('ear', json.dumps(dict(page='a', leave=1))), 400)

    def test_reads_share_one_run_id(self):
        for call in (routes.get, routes.post):
            self.assertTrue(hasattr(call, '__wrapped__'), call.__name__)     # 一次请求的各步日志用同一个运行号

    def test_mini_script_is_on_every_main_page(self):
        from tower_app.features.web.core import mirror_nav
        from tower_plugins.voice.ui import mirror_voice_mini as mini
        for page in ('/s', '/todo', '/quota'):
            self.assertIn(mini.URL, mirror_nav.tabs(page), page)
        self.assertIn('location.pathname==="/voice"', mini.LOADER)      # 语音页自己有大球，脚本在那里不装
        self.assertLess(len(mini.LOADER), 520)
        code, body, response = self.req('GET', mini.URL)
        self.assertEqual(code, 200)
        self.assertIn('javascript', response.getheader('Content-Type'))
        self.assertIn('immutable', response.getheader('Cache-Control'))
        self.assertEqual(body, mini.JS)

    def test_pauses_while_reading_are_logged(self):
        """念着念着停了、接上了：记第几秒和原因，内容和别的字段一概不收。"""
        with patch.object(routes, 'log') as log:
            for body in ('{}', '[]', '{"what":"x","why":"用户说话","at":1}', '{"what":"hold","why":"含 空格的一句话","at":1}', '{"what":"hold","why":"用户说话","at":-1}',
                         '{"what":"hold","why":"用户说话","at":true}', '{"what":"hold","why":"用户说话","at":1,"text":"原话"}', '{"what":"hold","why":1,"at":1}', '{"what":"sound","why":"含 空格","at":0}', '{"what":"sound","why":"'+'a'*61+'","at":0}', '{"what":"hold","why":"'+'a'*21+'","at":0}', '{"what":[],"why":"x","at":1}'):
                self.assertEqual(self.post('note', body), 400, body)
            self.assertEqual(self.post('note', '{"what":"hold","why":"用户说话","at":2}', False), 403)
            log.assert_not_called()
            self.assertEqual(self.post('note', '{"what":"hold","why":"用户说话","at":2.4}'), 200)
            self.assertEqual(self.post('note', '{"what":"go","why":"没听清是人话","at":2.4,"ms":1300}'), 200)
            self.assertEqual(self.post('note', '{"what":"dictate","why":"太久没回","at":8}'), 200)
            self.assertEqual(self.post('note', '{"what":"reach","why":"最响999门槛400听了999次要叫","at":9.5}'), 200)
            self.assertEqual(self.post('note', '{"what":"sound","why":"iPhone13_3_Speaker_48k_音量80","at":0}'), 200)
            self.assertEqual(self.post('note', '{"what":"wrap","why":"后面没字了","at":28.5}'), 200)
            self.assertEqual(self.post('note', '{"what":"flap","why":"鼠标移上来5","at":0}'), 200)
            self.assertEqual(self.post('note', '{"what":"aside","why":"换成这句","at":0}'), 200)
        self.assertEqual([call.args[0] for call in log.call_args_list], ['念到 2.4 秒停下：用户说话', '念到 2.4 秒接着念：没听清是人话，停了 1.3 秒', '手机听写没成：太久没回，等了 8.0 秒', '念着时收到的声音（千分之几）：最响999门槛400听了999次要叫，收了 9.5 秒',
                                                                           '念到 0.0 秒放音：iPhone13_3_Speaker_48k_音量80', '周围有响声，替他收尾：后面没字了，这句录了 28.5 秒', '框半分钟里弹了好几次：鼠标移上来5', '它在想时又听到一句：换成这句'])

    def test_words_from_a_page_with_an_old_script_are_logged(self):
        """悬浮小球一直开着、跑着旧脚本，改的都没用上，还以为是没改好：收到它的话就记一笔。"""
        from tower_plugins.voice.ui.mirror_voice_mini import BUILD
        with patch.object(routes, 'log') as log, patch.object(routes, '_action', return_value=(200, dict(ok=True))):
            for headers in ({'X-Voice-Page': 'float_a', 'X-Voice-Build': BUILD}, {'X-Voice-Page': 'abc'}):
                self.post('talk', '{"text":"你好"}', **headers)
            log.assert_not_called()
            for headers in ({'X-Voice-Page': 'float_a'}, {'X-Voice-Page': 'abc', 'X-Voice-Build': 'old'}):
                self.post('talk', '{"text":"你好"}', **headers)
        self.assertEqual([call.args[0] for call in log.call_args_list], ['这句来自还跑着旧脚本的页面（悬浮小球）', '这句来自还跑着旧脚本的页面'])

    def test_every_word_the_island_reports_is_logged(self):
        """App 报的话原样取自 Swift：格式一改、服务端不认，整条就悄悄没了，真机上出了事查不到。"""
        code = (Path(__file__).parents[1] / 'ios/TowerMirror/Sources/iOS/Voice/VoiceIsland.swift').read_text()
        lines = [re.sub(r'\\\((?:[^()]|\([^()]*\))*\)', '1234', line) for line in code.splitlines() if 'onTrouble?("' in line]
        said = [''.join(re.findall(r'"([^"]*)"', line)) for line in lines]
        self.assertEqual(said, ['波纹收下1234次没收下1234次最慢1234毫秒', '展开1234次收下1234次最慢1234毫秒，收起1234次', '第1234次才收下'])
        with patch.object(routes, 'log') as log:
            for why in said:
                self.assertEqual(self.post('note', json.dumps(dict(what='island', why=why, at=0))), 200, why)
            for what, why in (('island', '字' * 61), ('island', '含 空格'), ('hold', '展开，收起')):
                self.assertEqual(self.post('note', json.dumps(dict(what=what, why=why, at=0))), 400, why)
        self.assertEqual([call.args[0] for call in log.call_args_list], ['念到 0.0 秒灵动岛：' + why for why in said])

    def test_choose_when_to_tell(self):
        headers = {'X-Board-Token': srv.csrf(KEY)}
        with patch.object(routes.front, 'find_front_pane', return_value=None), patch.object(routes.front, 'panes', return_value=[]), \
                patch.object(routes.front, 'crashed', return_value=False), patch.object(routes.bridge, 'status', return_value={}):
            told = lambda: json.loads(self.req('GET', '/voice/m', **headers)[1])['tell']
            self.assertIs(told(), True)
            for body in ('{}', '{"tell":1}', '{"tell":true,"x":1}', '[]'):
                self.assertEqual(self.post('news', body), 400)
            self.assertEqual(self.post('news', '{"tell":false}', False), 403)
            self.assertEqual(self.post('news', '{"tell":false}'), 200)
            self.assertIs(told(), False)
            self.assertEqual(self.post('news', '{"tell":true}'), 200)
            self.assertIs(told(), True)
            self.assertEqual(self.post('news', '{"tell":"别的"}'), 400)
            for name in ('wait', 'all', 'ask', 'sent'):
                self.assertEqual(self.post('news', json.dumps(dict(tell=name))), 200)
                data = json.loads(self.req('GET', '/voice/m', **headers)[1])
                self.assertEqual((data['scope'], data['tell']), (name, name != 'ask'))

    def test_restarting_notice_is_surfaced_and_acked(self):
        headers = {'X-Board-Token': srv.csrf(KEY)}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, TOWER_LOG_DIR=folder), \
                patch.object(routes.front, 'find_front_pane', return_value={'pane_id': 'w1:p1', 'channel': 'web'}), \
                patch.object(routes.front, 'panes', return_value=[]), \
                patch.object(routes.front, 'crashed', return_value=False), \
                patch.object(routes.bridge, 'status', return_value={}), \
                patch.object(routes.audio, 'latest_reply', return_value={'busy': True}), \
                patch.object(routes.audio, 'speak', return_value=(b'RIFF', 'audio/wav', False)):
            now = routes.time.time()
            routes._active, routes._seen, routes._active_touched = 'p1', 0, 0
            self.assertEqual(routes._holder('p1'), 'p1')
            self.assertTrue((Path(folder) / 'voice-active').is_file())
            notice = Path(folder) / 'voice-restarting.json'
            notice.write_text(json.dumps({'id': 'old1', 'at': routes._BOOT - 0.1, 'until': now + 30}))
            self.assertNotIn('restarting', json.loads(self.req('GET', '/voice/m', **headers)[1]))
            notice.write_text(json.dumps({'id': 'new1', 'at': now, 'until': now + 30}))
            self.assertEqual(json.loads(self.req('GET', '/voice/m', **headers)[1]).get('restarting'), 'new1')
            self.assertEqual(json.loads(self.req('GET', '/voice/reply?pane_id=w1:p1', **headers)[1]).get('restarting'), 'new1')
            self.assertEqual(self.post('tts', json.dumps({'text': 'Tower 正在重启，稍等一下。', 'voice': 'xiaoyi'})), 200)
            ack = Path(folder) / 'voice-restarting.ack'
            for _ in range(100):  # 回执在回完声音之后才写
                if ack.is_file() and ack.read_text().strip():
                    break
                routes.time.sleep(.05)
            self.assertEqual(ack.read_text().strip(), 'new1')

    def test_where_the_computer_listens(self):
        with patch.object(routes.asr.windows, 'place', return_value='windows') as place, patch.object(routes.asr.windows, 'choose') as choose:
            for body in ('{}', '{"where":"手机"}', '{"where":["mac"]}', '{"where":"mac","x":1}'):
                self.assertEqual(self.post('hear', body), 400)
            self.assertEqual(self.post('hear', '{"where":"mac"}', False), 403)
            choose.assert_not_called()
            self.assertEqual(self.post('hear', '{"where":"mac"}'), 200)
            choose.assert_called_once_with('mac')
            place.return_value = None                        # 没配 Windows 就没得选
            self.assertEqual(self.post('hear', '{"where":"windows"}'), 400)
            choose.assert_called_once()

    def test_ready(self):
        with patch.object(routes.asr, 'warm') as warm:
            for body in ('{"voice":3}', '{"voice":"谁"}', '{"voice":["a"]}', '{"x":1}', '[]'):
                self.assertEqual(self.post('ready', body), 400)
            self.assertEqual(self.post('ready', '{}', False), 403)
            warm.assert_not_called()
            self.assertEqual(self.post('ready', '{}'), 200)
            warm.assert_called_once_with()
            self.personal.assert_called_once_with()
            self.prepare.assert_not_called()                 # 页面不念就不去连合成
            self.assertEqual(self.post('ready', '{"voice":"yunxi","typed":true}'), 200)
            warm.assert_called_once_with()                   # 打字用不着识别
            self.prepare.assert_called_once_with('yunxi')

    def test_opening_the_mic_wakes_only_windows(self):
        """刚开麦还没说话：只叫 Windows 那头，这台电脑不装模型；真开口了才看情况装。"""
        with patch.object(routes.asr.windows, 'warm', return_value=None) as far, patch.object(routes.asr, 'warm') as near:
            self.assertEqual(self.post('ready', '{"early":true}'), 200)
            far.assert_called_once_with()
            near.assert_not_called()
            self.personal.assert_not_called()
            for body in ('{"early":false}', '{"early":true,"typed":true}'):
                self.assertEqual(self.post('ready', body), 400, body)
            self.assertEqual(self.post('ready', '{}'), 200)
            near.assert_called_once_with()                   # Windows 用不了，才轮到这台电脑
            far.return_value = object()
            self.assertEqual(self.post('ready', '{}'), 200)
            near.assert_called_once_with()

    def test_sharp_ear_on_the_mac(self):
        """电脑装了千问：手机一开口就先把它备好；照着会话名听，听回来的不再改错字。"""
        self.personal.return_value = [dict(personal=True, title='#B 管家界面完善')]
        self.enterContext(patch.dict(os.environ, TOWER_VOICE_HINTS='甲公司，乙产品'))
        words = [*routes.names.HINTS, '甲公司', '乙产品', *routes.cast.called(), '管家界面完善']
        with patch.object(routes.asr, 'warm') as warm, patch.object(routes.asr, 'sharp', return_value=True) as sharp:
            self.assertEqual(self.post('ready', '{"phone":true}'), 200)
            self.assertIs(json.loads(self.payload)['sharp'], True)
            warm.assert_not_called()                                     # 只用手机听写的不占电脑内存
            self.ball.assert_called_once_with()                          # 重启后头一次锁屏就要用：开口时先画着
            self.assertEqual(self.post('ready', '{"phone":true,"mac":true}'), 200)
            warm.assert_called_once_with()
            self.assertEqual(self.post('ready', '{"phone":true,"mac":1}'), 400)
            sharp.return_value = False
            self.assertEqual(self.post('ready', '{"phone":true,"mac":true}'), 200)
            self.assertIs(json.loads(self.payload)['sharp'], False)
            warm.assert_called_once_with()
        with patch.object(routes.record.polish, 'polish', side_effect=lambda text, *_: text+'改') as polish:
            for found, said, more in ((dict(text='管家见面完善先停放吧。', sharp=True), '管家界面完善先停放吧。', None), (dict(text='你帮我跟管家界面完善那边说，然后', sharp=True), '你帮我跟管家界面完善那边说，然后', True),
                                      (dict(text='先停放吧'), '先停放吧改', None)):
                with patch.object(routes.asr, 'transcribe', return_value=dict(ok=True, **found)) as recognize:
                    self.assertEqual(self.post('transcribe', b'x'), 200)
                self.assertEqual(recognize.call_args.args[2], words)
                self.assertEqual(json.loads(self.payload), dict(found, ok=True, text=said, **(dict(more=True) if more else {})))      # 带上是不是千问听的，手机只信千问
            polish.assert_called_once()

    def test_phone_dictation_leaves_the_mac_alone(self):
        self.personal.return_value = [dict(personal=True, title='#B 管家界面完善'), dict(personal=True, title='论文完善')]
        with patch.object(routes.asr, 'warm') as warm, patch.object(routes.asr, 'transcribe') as recognize:
            self.assertEqual(self.post('ready', '{"phone":true,"voice":"yunxi"}'), 200)
            self.assertEqual(json.loads(self.payload)['names'], [*routes.names.HINTS, *routes.cast.called(), '管家界面完善', '论文完善'])     # 给手机听写当提示，编号不念不带
            self.assertEqual(self.post('ready', '{"phone":1}'), 400)
            self.assertEqual(self.post('heard', '{"text":"管家见面完善继续，绘画"}', False), 403)
            for body in ('{}', '{"text":3}', '{"text":" "}', '{"text":"好","x":1}', '[]'):
                self.assertEqual(self.post('heard', body), 400)
            with patch.object(routes, '_active', 'a'):
                self.assertEqual(self.post('heard', '{"text":"管家见面完善继续，绘画"}', **{'X-Voice-Page': 'a'}), 200)
                self.assertEqual(json.loads(self.payload), dict(ok=True, text='管家界面完善继续，会话'))   # 和电脑听写同样纠名
                self.assertEqual(self.post('heard', '{"text":"好"}', **{'X-Voice-Page': 'b'}), 200)
                self.assertEqual(json.loads(self.payload), dict(ok=False, quiet=True, elsewhere=True))
                with patch.object(routes.record, 'settle', return_value=dict(text='好')) as settle:      # 手机上的模型听的：千问的不再改字
                    for body, how in (('{"text":"好","model":"exact"}', ('好', '手机千问', True)), ('{"text":"好","model":"polish"}', ('好', '手机轻量模型', False)), ('{"text":"好"}', ('好', '手机听写', False))):
                        self.assertEqual(self.post('heard', body, **{'X-Voice-Page': 'a'}), 200)
                        settle.assert_called_with(*how, 'a')
                    self.assertEqual(self.post('heard', '{"text":"好","model":"别的"}', **{'X-Voice-Page': 'a'}), 400)
                self.assertEqual(self.post('note', '{"what":"model","why":"太久没回","at":2.5}'), 200)
            warm.assert_not_called()
            recognize.assert_not_called()

    def test_heard_names_are_corrected(self):
        self.personal.return_value = [dict(personal=True, title='#B 管家界面完善')]
        with patch.object(routes.asr, 'transcribe', return_value=dict(ok=True, text='管家见面完善继续')):
            self.assertEqual(self.post('transcribe', b'x'), 200)
        self.assertEqual(json.loads(self.payload)['text'], '管家界面完善继续')

    def test_only_answers_when_called(self):
        """先叫小克的方式：电脑听写到没叫的，到这里为止，不润色、不进对话记录。"""
        with patch.object(routes.asr, 'transcribe') as recognize, patch.object(routes.record, 'settle', side_effect=lambda text, via, sharp, page: dict(text=text)) as settle:
            for said, want in (('他说晚点再来', dict(ok=False, quiet=True, hailed=False)), ('小克。', dict(ok=False, quiet=True, hailed=True)), ('小克，打开论文', dict(ok=True, text='打开论文'))):
                recognize.return_value = dict(ok=True, text=said)
                self.assertEqual(self.post('transcribe', b'x', **{'X-Voice-Wake': '1'}), 200)
                self.assertEqual(json.loads(self.payload), want)
            settle.assert_called_once_with('打开论文', '电脑听写', False, None)
            recognize.return_value = dict(ok=True, text='他说晚点再来')
            self.assertEqual(self.post('transcribe', b'x'), 200)
            self.assertEqual(json.loads(self.payload)['text'], '他说晚点再来')

    def test_peek_only_says_whether_someone_spoke(self):
        """只问这点声音里有没有人话：不改字、不进对话记录、不把字送回去。"""
        with patch.object(routes.asr, 'transcribe') as recognize, patch.object(routes.record, 'settle') as settle:
            for heard, code, want in ((dict(ok=True, text='先别发'), 200, dict(ok=True, words=True)), (dict(ok=False, quiet=True), 200, dict(ok=True, words=False)), (dict(ok=False, error='坏了'), 400, dict(ok=False, error='坏了'))):
                recognize.return_value = heard
                self.assertEqual(self.post('transcribe', b'x', **{'X-Voice-Peek': '1'}), code)
                self.assertEqual(json.loads(self.payload), want)
            settle.assert_not_called()

    def test_live_words_are_only_for_showing(self):
        """正说着先听听看：不改字、不进对话记录；听不了就是空的，不当出错。"""
        with patch.object(routes.asr, 'transcribe') as formal, patch.object(routes.record, 'settle') as settle, patch.object(routes.asr, 'glimpse', side_effect=['先别', '', None]):
            for want in ('先别', '', None):
                self.assertEqual(self.post('transcribe', b'x', **{'X-Voice-Live': '1'}), 200)
                self.assertEqual(json.loads(self.payload), dict(ok=True, text=want))
            with patch.object(routes, '_active', 'a'):
                self.assertEqual(self.post('transcribe', b'x', **{'X-Voice-Live': '1', 'X-Voice-Page': 'b'}), 200)
                self.assertTrue(json.loads(self.payload)['elsewhere'])
            formal.assert_not_called()
            settle.assert_not_called()

    def test_switching_how_to_talk_skips_the_front(self):
        pane = dict(pane_id='w1:p1', channel='web', agent='pi', was='w1:p0')
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.mirror_send, 'send') as send:
            for text, on in (('切到唤醒模式', True), ('切到直接说', False), ('切换模式', None), ('先叫小克', True)):
                self.assertEqual(self.post('talk', json.dumps(dict(text=text, pane_id='w1:p1'))), 200)
                got = json.loads(self.payload)
                self.assertEqual((got['handled'], got.get('wake'), got['pending']), (True, on, None))
            send.assert_not_called()

    def test_called_sound_is_its_own(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (home/'.config/clawd-tg').mkdir(parents=True)
        for name in ('wake', 'filler'):
            (home/f'.config/clawd-tg/{name}.wav').write_text(name)
        with patch.object(Path, 'home', return_value=home), patch.dict(os.environ, TOWER_VOICE_CUE=''):
            self.assertEqual([self.req('GET', '/voice/cue'+tail)[1] for tail in ('', '?name=wake', '?name=../x')], ['filler', 'wake', 'filler'])

    def test_named_order_skips_the_front(self):
        pane = dict(pane_id='w1:p1', channel='web', agent='pi', was='w1:p0')
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.mirror_send, 'send') as send, \
             patch.object(routes.direct, 'handle', return_value=dict(spoken='打开论文', open='/s/w1:p7')) as handle:
            self.assertEqual(self.post('talk', '{"text":"打开论文","pane_id":"w1:p1","at":"w1:p7"}'), 200)
            self.assertEqual(json.loads(self.payload), dict(ok=True, handled=True, pending=None, spoken='打开论文', open='/s/w1:p7'))
            self.assertEqual(handle.call_args.args[:2], ('打开论文', 'w1:p7'))
            self.assertEqual(self.post('talk', '{"text":"打开论文","pane_id":"w1:p0"}'), 200)      # 前台刚自动换过，页面还没刷新
            for at in ('3', '"x"', '"/s/w1:p7"'):
                self.assertEqual(self.post('talk', '{"text":"打开论文","pane_id":"w1:p1","at":%s}' % at), 400)
            send.assert_not_called()

    def test_status_looks_for_an_outdated_front(self):
        pane = dict(pane_id='w1:p1', channel='web')
        with patch.object(routes.front, 'panes', return_value=[]), patch.object(routes.front, 'find_front_pane', return_value=pane), \
             patch.object(routes.front, 'renew_later') as renew, patch.object(routes, '_news', return_value=None):
            self.assertEqual(self.req('GET', '/voice/m?mini=1')[0], 200)
            renew.assert_called_once_with(pane)

    def test_pending_prompt_does_not_wait_for_the_front(self):
        """要用户确认的话是固定的，不等前台把同样的意思再说一遍。"""
        item = dict(id='a', name='B', text='部署', prompt='给B发「部署」，涉及部署上线，确认吗？')
        with patch.object(routes.front, 'find_front_pane', return_value=dict(pane_id='w1:p1', channel='web', agent_status='working')), \
             patch.object(routes.audio, 'latest_reply', return_value=dict(turn=None, last_id='1', text='', spoken='', busy=True)), \
             patch.object(routes.dispatch.pending, 'current', return_value=item):
            data = json.loads(self.req('GET', '/voice/reply?pane_id=w1:p1&prompt=x', **{'X-Board-Token': srv.csrf(KEY)})[1])
        self.assertEqual((data['busy'], data['spoken']), (False, item['prompt']))
        self.assertIsNotNone(data['turn'])

    def test_step_stays_off_a_locked_screen(self):
        """正在干嘛里有会话名：锁着屏不给。"""
        for locked in (False, True):
            with patch.object(routes.front, 'find_front_pane', return_value=dict(pane_id='w1:p1', channel='web', agent_status='working')), \
                 patch.object(routes.audio, 'latest_reply', return_value=dict(turn=None, last_id='1', text='', spoken='', busy=True, step='正在打开「接单」')), \
                 patch.object(routes.dispatch.pending, 'current', return_value=None), patch.object(routes, '_locked', return_value=locked):
                data = json.loads(self.req('GET', '/voice/reply?pane_id=w1:p1&prompt=x', **{'X-Board-Token': srv.csrf(KEY)})[1])
            self.assertEqual(data.get('step'), None if locked else '正在打开「接单」')

    def test_reply_speaks_pending_prompt(self):
        pane = {'channel':'web','pane_id':'w1:p1','agent':'pi'}
        item = dict(id='a', name='B', text='部署', prompt='你要给B发送「部署」，确认执行吗？', identity=['secret'])
        with patch.object(routes.front, 'find_front_pane', return_value=pane), \
             patch.object(routes.audio, 'latest_reply', return_value=dict(turn='t', busy=False, spoken='模型转述')), \
             patch.object(routes.dispatch.pending, 'current', return_value=item):
            data = json.loads(self.req('GET','/voice/reply?pane_id=w1:p1', **{'X-Board-Token':srv.csrf(KEY)})[1])
        self.assertEqual(data['spoken'], item['prompt'])
        self.assertEqual(data['pending'], dict(id='a', name='B', text='部署'))

    def test_front_can_open_a_session(self):
        """前台替用户打开会话：回答带上网址；前面还压着一条没确认的也照开。"""
        ask = lambda: json.loads(self.req('GET','/voice/reply?pane_id=w1:p1', **{'X-Board-Token':srv.csrf(KEY)})[1])
        done, pending = dict(turn='t', busy=False, spoken='打开接单分析'), routes.dispatch.pending
        with patch.object(routes.front, 'find_front_pane', return_value={'channel':'web','pane_id':'w1:p1','agent':'pi'}), patch.object(routes.audio, 'latest_reply', return_value=done):
            pending.hear('切到那个', None)
            self.assertEqual(ask(), done)
            pending.show(pending._heard(), 'open', '/s/w1:p7')
            self.assertEqual([ask(), ask()], [dict(done, open='/s/w1:p7')]*2)         # 手机断了一下网，再来问还在
            pending.told(pending.create(name='B', text='部署', prompt='确认吗？'), held=True)
            self.assertEqual(ask(), dict(done, open='/s/w1:p7'))
            pending.show(pending._heard(), 'voice', 'xiaobai')                        # 同一句里还换了声音
            self.assertEqual(ask(), dict(done, open='/s/w1:p7', voice='xiaobai'))
            pending.hear('谁在等我', None)
            self.assertEqual(ask(), done)

    def test_rests_after_people_nearby_keep_talking(self):
        """连着三句都是旁人在说：歇着，等他叫；中间答过一句正经的、只是在等他说完（单个句号）都从头数。"""
        record, turns = routes.record, iter(range(99))
        self.addCleanup(record._asides.clear)
        def hears(text, read=True):
            reply = dict(turn=f'aside-{type(self).__name__}-{next(turns)}', busy=False, text=text, spoken=text, last_id='1')
            with patch.object(routes.front, 'find_front_pane', return_value={'channel':'web','pane_id':'w1:p1','agent':'pi'}), patch.object(routes.audio, 'latest_reply', side_effect=lambda *_, **__: dict(reply)):
                first, again = (routes._web('reply', pane_id='w1:p1', read=read)[1] for _ in range(2))
            self.assertEqual(first, again, '断网重问，答的要一样')
            return first.get('restOnce', False)
        for break_ in ('听得到，你说。', '。'):
            record._asides.clear()
            self.assertEqual([hears(text) for text in ('……', '……', break_, '……', '……', '……')], [False]*5+[True], break_)
            self.assertEqual([hears('……') for _ in range(3)], [False, False, True], '叫醒后从头数，不能一句就又歇')
        record._asides.clear()
        self.assertEqual([hears('……', read=False) for _ in range(3)], [False]*3)      # 没人来取的不算告诉过他
        record._asides[:] = [(at-record.ASIDE_S, turn) for at, turn in record._asides]
        self.assertFalse(hears('……'), '隔久了从头数')
        record.said('大声点', '好')
        self.assertEqual([hears('……'), hears('……')], [False, False])

    def test_locked_phone(self):
        """锁屏后手机自己来问：带着「锁着」的标记，要确认的只挂起；念过一遍之后问别的，照常答别的。"""
        pane, locked = {'channel':'web','pane_id':'w1:p1','agent':'pi'}, {'X-Voice-Locked': '1'}
        item = routes.dispatch.pending.create(identity=['w1:p9'], name='B', text='部署', prompt='给B发「部署」，确认吗？')
        ask = lambda: json.loads(self.req('GET', '/voice/reply?pane_id=w1:p1', **{'X-Board-Token': srv.csrf(KEY)}, **locked)[1])
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.dispatch, 'confirm', return_value=(202, dict(ok=True, spoken='已发给B'))) as confirm, \
             patch.object(routes.audio, 'latest_reply', return_value=dict(turn='t', busy=False, spoken='论文写到第三章', last_id='1')), \
             patch.object(routes.mirror_send, 'send', return_value=(202, '')), patch.object(routes.dispatch, 'hear'):
            self.assertEqual(ask()['spoken'], item['prompt'])
            self.assertEqual(self.post('talk', '{"text":"确认","pane_id":"w1:p1"}', **locked), 200)
            confirm.assert_called_once()                                                       # 念过了，说「确认」就发
            confirm.reset_mock()
            self.assertEqual(self.post('talk', '{"text":"论文写到哪了","pane_id":"w1:p1"}', **locked), 202)
            self.assertEqual((ask()['spoken'], routes.dispatch.pending.current()['id']), ('论文写到第三章', item['id']))
            self.assertEqual(self.post('confirm', json.dumps(dict(id=item['id'], accept=True)), **locked), 409)
            other = routes.dispatch.pending.current()
            self.assertEqual(self.post('talk', '{"text":"行了","pane_id":"w1:p1","cut":"确认吗？"}', **locked), 200)
            self.assertEqual((json.loads(self.payload)['spoken'], routes.dispatch.pending.current()), ('要发就说「确认」，不发就说「取消」', other))      # 「行了」听不出算不算点头：问清，那条留着
            self.assertEqual(self.post('talk', '{"text":"论文写到哪了","pane_id":"w1:p1"}', **locked), 202)
            confirm.assert_not_called()
            self.assertEqual(self.post('talk', '{"text":"论文写到哪了","pane_id":"w1:p1"}'), 202)      # 解锁后照旧：说别的就作废
        self.assertIsNone(routes.dispatch.pending.current())

    def test_unread_prompt_waits_behind_the_answer(self):
        """锁着屏、上一句留下的那条还没念过：先答这一句，再接着念它；没人来取、系统代看的不算念过。"""
        pending, pane, busy, turn = routes.dispatch.pending, {'channel':'web','pane_id':'w1:p1','agent':'pi'}, True, 't'
        item = pending.create(turn=1, identity=['w1:p9'], name='B', text='部署', prompt='给B发「部署」，确认吗？')
        pending.hear('论文写到哪了', None)
        ask = lambda: json.loads(self.req('GET', '/voice/reply?pane_id=w1:p1', **{'X-Board-Token': srv.csrf(KEY), 'X-Voice-Locked': '1'})[1])
        with patch.object(routes.front, 'find_front_pane', return_value=pane), \
             patch.object(routes.audio, 'latest_reply', side_effect=lambda *_, **__: dict(turn=turn, busy=busy, spoken='' if busy or not turn else '写到第三章。'+'后面还有很多'*30, last_id='1')):
            self.assertTrue(ask()['busy'])
            busy, turn = False, None
            self.assertIsNone(ask()['turn'])                                 # 还没开始答：接着等
            turn = 't'
            self.assertEqual(routes._web('reply', pane_id='w1:p1', read=False)[0], 200)
            self.assertEqual(pending.since(pending.current()), float('inf'))
            self.assertEqual(ask()['spoken'], '写到第三章 '+item['prompt'])
            self.assertLess(pending.since(pending.current()), 5)
            self.assertNotIn('确认吗', ask()['spoken'])
            for size in (20, 100, 124, 150):                                 # 提示多长都得念到最后一个字
                pending.clear()
                long = pending.create(turn=1, identity=['w1:p9'], name='B', text='部署', prompt='前一条没发。'+'删'*size+'，确认吗？')
                pending.hear('论文写到哪了', None)
                self.assertTrue(routes.audio.clean_for_speech(ask()['spoken']).endswith(long['prompt']), size)

    def test_ordering_something_else_does_not_count_as_reading_it(self):
        """挂着的那条很久没念了，当场派别的不能让它变成「刚念过」。"""
        pending, pane = routes.dispatch.pending, {'channel':'web','pane_id':'w1:p1','agent':'pi'}
        pending.create(identity=['w1:p9'], name='B', text='部署', prompt='给B发「部署」，确认吗？')
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.direct, 'handle', return_value=dict(spoken='已发给论文')):
            self.assertEqual(self.post('talk', '{"text":"让论文继续","pane_id":"w1:p1"}', **{'X-Voice-Locked': '1'}), 200)
        self.assertEqual(pending.since(pending.current()), float('inf'))

    def test_he_is_told_the_waiting_one_was_dropped(self):
        """等确认时他另起一件、当场就办了：前一条作废要说一声，不能悄悄没了。"""
        pending, pane = routes.dispatch.pending, {'channel':'web','pane_id':'w1:p1','agent':'pi'}
        for identity, want in ((['w1:p9'], '前一条没发。已发给论文'), (['mac', 'script'], '前一条没办。已发给论文')):
            pending.create(identity=identity, name='B', text='部署', prompt='给B发「部署」，确认吗？')
            with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.dispatch.judge, 'answer', return_value='别的'), \
                 patch.object(routes.direct, 'handle', return_value=dict(spoken='已发给论文')):
                self.assertEqual(self.post('talk', '{"text":"你问问论文，字体能不能换","pane_id":"w1:p1"}'), 200)
            self.assertEqual(json.loads(self.payload)['spoken'], want)
            self.assertIsNone(pending.current())

    def test_tuning_and_repeating(self):
        """嫌声音小、要再听一遍：当场办，不惊动前台，也不算说了别的事。"""
        pane = {'channel':'web','pane_id':'w1:p1','agent':'pi'}
        item = routes.dispatch.pending.create(identity=['w1:p9'], name='B', text='部署', prompt='给B发「部署」，确认吗？')
        routes.diary.add('bot', '论文在等你定标题')
        talk = lambda text, **more: (self.post('talk', json.dumps(dict(text=text, pane_id='w1:p1', **more))), json.loads(self.payload))[1]
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.mirror_send, 'send') as send:
            self.assertEqual((talk('声音大一点')['tune'], talk('没听清，再说一遍')['spoken']), (dict(loud=25), '论文在等你定标题'))
            slow = talk('说慢一点', cut='还有三件事')
            self.assertEqual((slow['spoken'], slow['full']), ('好。还有三件事', '已经最慢了。还有三件事'))
            rest = '还有一件。'*100
            self.assertEqual(talk('说快一点', cut=rest)['spoken'], '好。'+rest)               # 剩得再长也接着念完
            self.assertEqual(talk('再说一遍')['spoken'], '论文在等你定标题')            # 要重听的是原话，不是调完接着念的那半截
            self.assertIn('当场调的', self.req('GET', '/voice/log')[1])
            send.assert_not_called()
        self.assertEqual(routes.dispatch.pending.current()['id'], item['id'])
        routes.dispatch.cancel(item['id'])
        routes.diary.add('bot', item['prompt'])
        with patch.object(routes.front, 'find_front_pane', return_value=pane):
            self.assertIn('过期', talk('再说一遍')['spoken'])
        with patch.object(routes.audio, 'synthesize', return_value=(b'x', 'audio/mpeg')) as synthesize:
            self.assertEqual(self.post('tts', '{"text":"好","loud":-25,"pace":15}'), 200)
            synthesize.assert_called_once_with('好', voice='xiaoyi', loud=-25, pace=15)
            for bad in ('"loud":-99', '"pace":"15"', '"loud":true', '"pitch":1'):
                self.assertEqual(self.post('tts', '{"text":"好",'+bad+'}'), 400, bad)
            self.assertEqual(self.post('ready', '{"loud":999}'), 400)

    def test_pocket_script(self):
        code, body, response = self.req('GET', '/voice/pocket.js')
        self.assertEqual((code, response.getheader('Content-Type')), (200, 'text/javascript; charset=utf-8'))
        self.assertIn('__tnPocketEnd', body)
        self.assertIn('const look={"image": "AAEC", "play": {}};', body, '每次锁屏都带上光球眼下的样子和动法')
        self.assertIn('no-cache', response.getheader('Cache-Control'))

    def test_status(self):
        pane = dict(pane_id='w1:p2')
        with patch.object(routes.front, 'panes', return_value=[]) as panes, \
             patch.object(routes.bridge, 'status', return_value={'online':True}), \
             patch.object(routes.front, 'find_front_pane', side_effect=[None, pane]), \
             patch.object(routes.front, 'crashed', side_effect=[True, False]), \
             patch.object(routes.phone, 'ensure') as ensure, patch.object(routes.phone, 'listening', return_value=True), \
             patch.object(routes.dispatch, 'news') as news, patch.object(routes.diary, 'recent', return_value=[{'id': 'a'}]), \
             patch.object(routes.dispatch, 'summary', return_value={'sessions':[]}):
            data = json.loads(self.req('GET','/voice/m')[1])
            panes.assert_called_once_with()
            self.assertTrue(data['online'])
            self.assertFalse({'targets', 'parent_pane', 'parent_label'} & data.keys())
            self.assertEqual((data['crashed'], data['running'], data['pending'], data['log']), (True, False, None, []))
            ensure.assert_not_called()
            data = json.loads(self.req('GET','/voice/m')[1])
            self.assertTrue(data['listening'])
            self.assertEqual(data['log'], [{'id': 'a'}])
            ensure.assert_called_once_with()
            news.assert_not_called()                 # 电话前台由接听线程念，网页不抢
            self.assertEqual(json.loads(self.req('GET','/voice/summary')[1])['sessions'], [])

    def test_news(self):
        item = dict(ids=['a'*32], text='论文完善：图改好了')
        pane = dict(pane_id='w1:p2', channel='web', agent_status='idle')
        with patch.object(routes.front, 'panes', return_value=[]), patch.object(routes.bridge, 'status', return_value={}), \
             patch.object(routes.front, 'find_front_pane', return_value=pane), \
             patch.object(routes.dispatch, 'news', return_value=item) as news, \
             patch.object(routes.dispatch.follow, 'take', side_effect=[True, False]) as take:
            self.assertEqual(json.loads(self.req('GET','/voice/m')[1])['news'], item)
            pane['agent_status'] = 'working'         # 正在回答用户时不插话
            self.assertIsNone(json.loads(self.req('GET','/voice/m')[1])['news'])
            news.side_effect = RuntimeError('读不到')  # 播报出错不能拖垮整页状态
            pane['agent_status'] = 'idle'
            self.assertIsNone(json.loads(self.req('GET','/voice/m')[1])['news'])
            for body in ('{}', '{"ids":"a"}', '{"ids":[1]}', '{"ids":["a"],"x":1}', '{"ids":["a"],"back":false}', '{"back":true}'):
                self.assertEqual(self.post('told', body), 400)
            take.assert_not_called()
            for expected in (True, False):
                self.assertEqual(self.post('told', json.dumps(dict(ids=item['ids']))), 200)
                self.assertEqual(json.loads(self.payload)['taken'], expected)
        with patch.object(routes.dispatch.follow, 'back') as back, patch.object(routes.dispatch.follow, 'take') as take:
            self.assertEqual(self.post('told', json.dumps(dict(ids=['a'], back=True))), 200)
        back.assert_called_once_with(['a'])
        take.assert_not_called()
        self.assertEqual(self.post('told', '{}', False), 403)

    def test_start(self):
        with patch.object(routes.front, 'start_front', return_value={'ok':True}) as start, patch.object(routes.phone, 'ensure'):
            for body in ('{"extra":1}', '{"parent_pane":"w1:p1"}', '{"channel":"bad"}'):
                self.assertEqual(self.post('start', body), 400)
            start.assert_not_called()
            self.assertEqual(self.post('start', '{}'), 200)
            start.assert_called_once_with(channel='phone')
            self.assertEqual(self.post('start', '{"channel":"web"}'), 200)
            start.assert_called_with(channel='web')
            for action in ('stop', 'hangup', 'call'):
                self.assertEqual(self.post(action, '{"channel":"web"}'), 400)

    def test_write(self):
        with patch.object(routes.bridge, 'set_speak', return_value={'ok':True}) as switch:
            self.assertEqual(self.post('speak', '{"on":false}'), 200)
            switch.assert_called_once_with(False)

    def test_outbound(self):
        with patch.object(routes.front, 'find_front_pane', return_value={'pane_id':'w1:p1'}), \
             patch.object(routes.bridge, 'call', return_value={'ok':True}), \
             patch.object(routes.bridge, 'notify_connected') as notify:
            self.assertEqual(self.post('call', '{}'), 200)
            notify.assert_called_once()

    def test_hangup_during_front_lookup(self):
        def lookup():
            self.assertEqual(self.post('hangup', '{}'), 200)
            return {'pane_id':'w1:p1'}

        with patch.object(routes.front, 'find_front_pane', side_effect=lookup), \
             patch.object(routes.bridge, 'call', return_value={'ok':True}) as call, \
             patch.object(routes.bridge, '_signal'), \
             patch.object(routes.bridge, '_request', return_value={'ok':True}) as request, \
             patch.object(routes.bridge, 'notify_connected') as notify:
            status = self.post('call', '{}')
            call.assert_not_called()
            notify.assert_not_called()
            request.assert_called_once_with('/hangup', {})
            self.assertNotEqual(status, 200)

    def test_hangup_during_call(self):
        def pending():
            self.assertEqual(self.post('hangup', '{}'), 200)
            return {'ok':True}

        with patch.object(routes.front, 'find_front_pane', return_value={'pane_id':'w1:p1'}), \
             patch.object(routes.bridge, 'call', side_effect=pending), \
             patch.object(routes.bridge, '_signal'), \
             patch.object(routes.bridge, '_request', return_value={'ok':True}), \
             patch.object(routes.bridge, 'notify_connected') as notify:
            self.post('call', '{}')
            notify.assert_not_called()

    def test_talk_and_reply_reject_switched_pane(self):
        pane = dict(pane_id='w1:p9', channel='web', agent='pi', agent_session={'value': 's1'})
        with patch.object(routes.front, 'find_front_pane', return_value=pane), \
                patch.object(routes.mirror_send, 'send') as send:
            self.assertEqual(self.post('talk', '{"text":"你好","pane_id":"w1:p2"}'), 409)
            send.assert_not_called()
            self.assertEqual(self.req('GET', '/voice/reply?pane_id=w1:p2', **{'X-Board-Token': srv.csrf(KEY)})[0], 409)

    def test_desk_mute_endpoint_and_sync(self):
        """电脑端远程静音：校验严格、区分未设(None)与已取消(False)、/voice/m 与 far=1 带 desk/desk_muted；电脑语音同步、手机不误伤。"""
        self.assertIsNone(routes._desk_muted())
        for bad in ('{}', '{"muted":"yes"}', '{"muted":true,"extra":1}'):
            self.assertEqual(self.post('mute', bad), 400)
        self.assertEqual(self.post('mute', '{"muted":true}'), 200)
        self.assertEqual(json.loads(self.payload), dict(ok=True, desk_muted=True))
        pane = dict(pane_id='w1:p1', channel='web', agent='pi')
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.front, 'panes', return_value=[]), \
                patch.object(routes.bridge, 'status', return_value={}), patch.object(routes.diary, 'recent', return_value=[]), \
                patch.object(routes.dispatch, 'news', return_value=None):
            desk = json.loads(self.req('GET', '/voice/m')[1])
            self.assertEqual((desk['desk'], desk['desk_muted']), (True, True))
            mini = json.loads(self.req('GET', '/voice/m?mini=1')[1])
            self.assertEqual((mini['desk'], mini['desk_muted']), (True, True))
            far_data = json.loads(self.req('GET', '/voice/m?far=1')[1])
            self.assertEqual((far_data['desk'], far_data['desk_muted']), (True, True))
            with patch.object(routes, 'is_public_request', return_value=True):
                phone = json.loads(self.req('GET', '/voice/m')[1])
                self.assertEqual((phone['desk'], phone['desk_muted']), (False, True))
            # 手机端说取消静音：不误伤电脑端
            with patch.object(routes, 'is_public_request', return_value=True), \
                    patch.object(routes.direct, 'handle', return_value=dict(outputMuted=False, spoken='助手已取消静音')):
                self.assertEqual(self.post('talk', '{"text":"取消静音","pane_id":"w1:p1"}'), 200)
            self.assertIs(routes._desk_muted(), True)
            # 电脑端说取消静音：同步清除电脑端静音（显式 False，不是 None）
            with patch.object(routes.direct, 'handle', return_value=dict(outputMuted=False, spoken='助手已取消静音')):
                self.assertEqual(self.post('talk', '{"text":"取消静音","pane_id":"w1:p1"}'), 200)
            self.assertIs(routes._desk_muted(), False)
            # 另一台外网电脑同步自己的本机静音(local:true)：不误改这台电脑；显式远程(无 local)才改
            with patch.object(routes, 'is_public_request', return_value=True):
                self.assertEqual(self.post('mute', '{"muted":true,"local":true}'), 200)
                self.assertIs(routes._desk_muted(), False)
                self.assertEqual(self.post('mute', '{"muted":true}'), 200)
                self.assertIs(routes._desk_muted(), True)
        self.assertEqual(self.post('mute', '{"muted":false}'), 200)
        self.assertIs(routes._desk_muted(), False)

    def test_desk_wake_endpoint_and_sync(self):
        """电脑端开口方式同步：严格校验、三态持久化、local:true 防外网误伤、电脑语音切换同步服务端。"""
        self.assertIsNone(routes._desk_wake())
        for bad in ('{}', '{"wake":"bad"}', '{"wake":"1","extra":1}', '{"wake":"1","local":"yes"}'):
            self.assertEqual(self.post('wake', bad), 400)
        self.assertEqual(self.post('wake', '{"wake":"1","local":true}'), 200)
        self.assertEqual(json.loads(self.payload), dict(ok=True, desk_wake='1'))
        self.assertEqual(routes._desk_wake(), '1')
        with patch.object(routes, 'is_public_request', return_value=True):
            self.assertEqual(self.post('wake', '{"wake":"","local":true}'), 200)
            self.assertEqual(routes._desk_wake(), '1', '外网他机同步不误改本机')
            self.assertEqual(self.post('wake', '{"wake":""}'), 200)
            self.assertEqual(routes._desk_wake(), '')
        pane = dict(pane_id='w1:p1', channel='web', agent='pi')
        with patch.object(routes.front, 'find_front_pane', return_value=pane), \
                patch.object(routes.front, 'panes', return_value=[]), \
                patch.object(routes.bridge, 'status', return_value={}), \
                patch.object(routes.diary, 'recent', return_value=[]), \
                patch.object(routes.dispatch, 'news', return_value=None):
            self.assertEqual(self.post('talk', '{"text":"切换到唤醒模式","pane_id":"w1:p1"}'), 200)
            self.assertEqual(routes._desk_wake(), '1')
            self.assertEqual(self.post('talk', '{"text":"切换到实时模式","pane_id":"w1:p1"}'), 200)
            self.assertEqual(routes._desk_wake(), '')
            self.assertEqual(json.loads(self.req('GET', '/voice/m')[1])['desk_wake'], '')
