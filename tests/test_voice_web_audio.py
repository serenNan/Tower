import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from tower_plugins.voice.talk import voice_asr as asr, voice_names as asr_names, voice_sherpa as sherpa, voice_web_audio as audio


# 真的起一个进程、走真的管道，只把识别换成照单念
WORKER = '''import json, pathlib, sys
root = pathlib.Path(__file__).parent
with open(root/'starts', 'a') as out:
    print(json.dumps(sys.argv[1:]), file=out)
for line in sys.stdin:
    if not line.strip():
        continue
    text, *rest = json.loads((root/'texts').read_text())
    (root/'texts').write_text(json.dumps(rest))
    if text is None:
        break
    print(json.dumps(text), flush=True)
'''


class Audio(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=str(self.root), TOWER_VOICE_TTS_PYTHON=sys.executable, TOWER_VOICE_HEAR_WINDOWS=''))      # 别连真的 Windows
        self.paths = []
        self.enterContext(patch.object(asr, 'WORKER', self.root/'worker.py'))
        self.enterContext(patch.object(asr, '_worker', None))
        self.enterContext(patch.object(asr, '_sick', float('-inf')))
        self.addCleanup(self.stop_worker)
        asr.WORKER.write_text(WORKER)

    def stop_worker(self):
        if asr._worker:
            with asr._worker[1] as process:
                process.kill()

    def hears(self, *texts):
        """识别进程接下来依次回这些字；None 表示它直接退出。"""
        (self.root/'texts').write_text(json.dumps(texts))

    def starts(self):
        path = self.root/'starts'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def run_audio(self, args, **kwargs):
        if args[0] != '/usr/bin/say':
            if self.fail:
                raise subprocess.TimeoutExpired('edge', 12)
            return subprocess.CompletedProcess(args, 0, b'audio', b'')
        path = Path(args[args.index('-o')+1])
        self.paths.append(path)
        path.write_bytes(b'audio')
        return subprocess.CompletedProcess(args, 0)

    def test_transcribe_bounds(self):
        with patch.object(subprocess,'run') as run:
            for clip in (b'',b'x'*(10*1024*1024+1)):
                self.assertFalse(asr.transcribe(clip)['ok'])
            run.assert_not_called()

    def test_transcribe_engines(self):
        def execute(args, **opts):
            if args[0]=='ffmpeg':
                self.assertEqual(opts['timeout'],15)
                self.assertIn('16000',args)
                self.paths.append(Path(args[-1]))
                self.paths[-1].write_bytes(b'wav')
                return subprocess.CompletedProcess(args,0,b'')
            self.assertEqual(opts['env']['HF_HUB_OFFLINE'],'1')
            self.paths[-1].with_suffix('.txt').write_text('备用结果')
            return subprocess.CompletedProcess(args,0,b'')

        (self.root/asr.ASR_MODELS).mkdir(parents=True)
        (self.root/asr.ASR_MODELS/'silero_vad.onnx').touch()
        with patch.dict(os.environ,TOWER_FFMPEG='ffmpeg',TOWER_VOICE_ASR_MODEL=str(self.root)), \
                patch.object(Path,'home',return_value=self.root), \
                patch.object(subprocess,'run',side_effect=execute) as run:
            for fallback in (False,True):
                self.hears(*([None, None] if fallback else ['你好 ']))
                result = asr.transcribe(b'clip','audio/mp4')
                self.assertEqual(result,dict(ok=True,text='备用结果',unsure=True) if fallback else dict(ok=True,text='你好'))
                self.assertFalse(self.paths[-1].parent.exists())
            run.side_effect = OSError()
            self.assertFalse(asr.transcribe(b'bad')['ok'])
            self.assertFalse(Path(run.call_args.args[0][-1]).parent.exists())
        self.assertNotRegex((self.root/'voice-assistant.log').read_text(),'你好|备用结果')

    def test_page_clip_skips_conversion(self):
        def clip(rate=16000, channels=1, seconds=1):
            data = io.BytesIO()
            with wave.open(data, 'wb') as out:
                out.setnchannels(channels)
                out.setsampwidth(2)
                out.setframerate(rate)
                out.writeframes(b'\0\0'*rate*channels*seconds)
            return data.getvalue()

        converted = []

        def execute(args, **opts):
            converted.append(args[0])
            Path(args[-1]).write_bytes(b'wav')
            return subprocess.CompletedProcess(args, 0, b'')
        self.hears(*'好'*5)
        with patch.dict(os.environ, TOWER_FFMPEG='ffmpeg', TOWER_VOICE_ASR_MODEL=str(self.root)), patch.object(subprocess, 'run', side_effect=execute):
            for data, used in ((clip(), []), (clip(48000), ['ffmpeg']), (clip(channels=2), ['ffmpeg']),
                               (clip()[:60], ['ffmpeg']), (b'RIFFxxxxWAVE', ['ffmpeg'])):
                converted.clear()
                self.assertTrue(asr.transcribe(data, 'audio/wav')['ok'])
                self.assertEqual(converted, used)
            converted.clear()
            self.assertIn('3 分钟', asr.transcribe(clip(seconds=181), 'audio/wav')['error'])
            self.assertEqual(converted, [])
        self.assertEqual(len(self.starts()), 1)                         # 五段共用一个装好的进程

    def test_worker_is_kept_and_replaced(self):
        with patch.dict(os.environ, TOWER_VOICE_ASR_MODEL=str(self.root/'没装')):
            self.assertIsNone(asr.warm())
        (self.root/'另一个').mkdir()
        with patch.dict(os.environ, TOWER_VOICE_ASR_MODEL=str(self.root)):
            first = asr.warm()
            self.assertIs(asr.warm(), first)
            self.hears('一', None, '二')
            self.assertEqual(asr._ask('a.wav', 1), '一')
            self.assertEqual(asr._ask('b.wav', 1), '二')                    # 恰好退出了：重开再认，不丢这句话
            self.assertIsNotNone(first.returncode)
            self.assertEqual(len(self.starts()), 2)
            asr.WORKER.write_text('import time; time.sleep(60)')
            asr._worker[1].kill()
            asr._worker[1].wait()
            with patch.object(asr.select, 'select', return_value=([], [], [])) as wait:
                with self.assertRaises(TimeoutError):                         # 卡住：不再重来一遍让人干等
                    asr._ask('c.wav', 1)
                wait.assert_called_once()
            self.assertIsNotNone(asr._worker[1].returncode)
            asr.WORKER.write_text(WORKER)
            second = asr.warm()
        with patch.dict(os.environ, TOWER_VOICE_ASR_MODEL=str(self.root/'另一个')):
            self.assertIsNot(asr.warm(), second)                         # 换了模型就换进程
            second.wait(5)
        for process in (first, second):
            process.stdin.close()
            process.stdout.close()

    def test_worker_hands_freed_memory_back(self):
        asr.WORKER.write_text('import json, os, sys\nfor line in filter(str.strip, sys.stdin): print(json.dumps(os.environ.get(line.strip(), "没带")), flush=True)')
        with patch.dict(os.environ, TOWER_VOICE_ASR_MODEL=str(self.root), MallocLargeCache='1'):
            self.assertEqual(asr._ask('MallocLargeCache', 1), '0')            # 装模型用过的几百 MB 不留着
            self.assertEqual(asr._ask('TOWER_VOICE_ASR_MODEL', 1), str(self.root))   # 其余环境照旧
            self.assertEqual(os.environ['MallocLargeCache'], '1')             # 只管识别进程，不动 Tower 自己

    def test_online_voice_gives_up_waiting(self):
        stub = self.root/'stub'
        (stub/'edge_tts').mkdir(parents=True)
        (stub/'aiohttp.py').write_text('class ClientSession:\n def __init__(s, **k): pass\n async def __aenter__(s): return s\n async def __aexit__(s, *a): pass\n')
        (stub/'edge_tts/__init__.py').write_text('')
        (stub/'edge_tts/communicate.py').write_text("WSS_URL = 'x=1'\n")
        (stub/'edge_tts/data_classes.py').write_text('TTSConfig = None\n')
        path = Path(audio.__file__).with_name('voice_edge.py')
        code = f'''import asyncio, importlib.util
spec = importlib.util.spec_from_file_location('edge', {str(path)!r})
edge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edge)
async def connect(session): await asyncio.sleep(60)
edge._connect, edge.WAIT_S = connect, .1
print(asyncio.run(edge.main('v')))'''
        with subprocess.Popen([sys.executable, '-c', code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=dict(os.environ, PYTHONPATH=str(stub))) as process:
            try:
                self.assertEqual(process.wait(10), 0)             # 没人要它念，输入一直没关也按时退出
                self.assertEqual(process.stdout.read(), b"b''\n")
            finally:
                process.kill()

    def test_long_clip_gets_longer_and_next_waits(self):
        with patch.dict(os.environ, TOWER_VOICE_ASR_MODEL=str(self.root)), patch.object(asr.select, 'select', return_value=([], [], [])) as wait:
            for seconds in (1, 60):
                self.assertRaises(TimeoutError, asr._ask, 'a.wav', seconds)
            with patch.object(asr, '_ready', return_value=True), patch.object(asr, '_audio_command') as spare:
                self.assertFalse(asr.transcribe(b'clip')['ok'])
                spare.assert_not_called()                         # 也不接着跑要一分钟的备用识别
            short, long = [call.args[3] for call in wait.call_args_list][:2]
        self.assertLess(short+1, long)
        self.assertLess(short, asr.WAIT_S)                        # 上一段卡死也先放弃，轮得到后面整句

    def test_recognizer_loop(self):
        code = '''import sys, wave
from pathlib import Path
import tower_plugins.voice.talk.voice_sherpa as s
s.IDLE_S = s.SPEAK_S = float(sys.argv[1])
s._streaming = lambda model: lambda samples, names: '好'+samples+'、'.join(names)
s._samples = lambda path: path
s.main(Path('没有'), Path('没有'))'''
        def run(idle, words):
            return subprocess.Popen([sys.executable, '-c', code, str(idle)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=asr.ROOT), words
        process, words = run(30, 'a\nb\t论文\t总管\n')
        self.assertEqual([json.loads(line) for line in process.communicate(words, timeout=10)[0].splitlines()], ['好a', '好b论文、总管'])   # 服务停了就跟着退
        process, _ = run(.1, '')
        with process:
            self.assertEqual(process.wait(10), 0)                        # 没人说话自己退出，不长占内存

    def test_speaking_again_keeps_the_worker(self):
        """空闲快到点时又开口：重新计时，而且留够一句话最长的时间，不在说话途中退出。"""
        read, write = os.pipe()
        os.write(write, '\n甲\n\n乙\n'.encode())                          # 开口和录音可能挤在一起到
        waits, ready = [], sherpa.select.select

        def wait(*args):
            waits.append(args[3])
            return ready(*args[:3], 0)                                   # 没有新内容就当等到头了
        said = io.StringIO()
        with open(read, encoding='utf-8') as stdin, patch.object(sherpa.sys, 'stdin', stdin), patch.object(sherpa.select, 'select', wait), \
                patch.object(sherpa, '_streaming', lambda model: lambda samples, names: samples), patch.object(sherpa, '_samples', str), \
                contextlib.redirect_stdout(said):
            sherpa.main(self.root/'没有', self.root/'没有')
        os.close(write)
        self.assertEqual([json.loads(line) for line in said.getvalue().splitlines()], ['甲', '乙'])
        self.assertEqual(waits, [sherpa.SPEAK_S, sherpa.SPEAK_S, sherpa.IDLE_S, sherpa.SPEAK_S, sherpa.IDLE_S])
        self.assertGreater(sherpa.SPEAK_S, 60)                           # 网页一句最长 60 秒
        self.assertLessEqual(sherpa.IDLE_S, 30)

    def test_word_list_is_not_taken_for_speech(self):
        """没听到话时千问会把提示词背出来（真跑过：噪声、嗡嗡声、音乐、静音都会）。"""
        words = ['会话', 'DeepSeek', 'Codex', 'Claude', 'Tower', '论文完善', '个人总管']
        for text in ('会话, DeepSeek, Codex, Claude, Tow', '会话，DeepSeek，Codex。', '论文完善 个人总管 claude tower 论文完善'):
            self.assertTrue(sherpa.recited(text, words), text)
        for text in ('让 Codex 审核一下，再让 Claude 改', '打开 Tower 的论文完善', '', '会话'):
            self.assertFalse(sherpa.recited(text, words), text)
        self.assertFalse(sherpa.recited('随便', ['会话']))
        self.assertTrue(sherpa.looping('你问一下他这个'+'Tower 整体界面完善，内置浏览器控制完善，'*5))      # 真跑飞过的一句
        self.assertTrue(sherpa.crammed('这一句话字数多得根本不可能在这么短的时间里说得完呀', 1))
        for text, seconds in (('等一下等一下等一下，先别合并', 2.5), ('你问一下语音助手这个思考程度会不会太蠢了能不能稍微高一点用成第一次的思考程度呢', 5.2), ('好', .3), ('', 0)):
            self.assertFalse(sherpa.looping(text) or sherpa.crammed(text, seconds), text)
        self.assertLess(asr_names.HINTS.index('Codex'), asr_names.HINTS.index('DeepSeek'))      # 倒过来就把 Codex 听成 DeepSeek，真跑过 8 句全错
        stubs, asked = self.root/'stubs', self.root/'asked'
        (stubs/'mlx').mkdir(parents=True)
        (stubs/'mlx_audio').mkdir()
        (stubs/'mlx/core.py').write_text('set_cache_limit = lambda n: None\nclear_cache = lambda: None')
        (stubs/'numpy.py').write_text('float32 = 0\nzeros = lambda n, dtype: [0]*n')
        (stubs/'zhconv.py').write_text('convert = lambda text, to: text.replace("這", "这")')
        (stubs/'mlx_audio/stt.py').write_text(f"""
class Engine:
    def generate(self, samples, system_prompt=None, max_tokens=0, **_):
        print('库里打印的字')
        open({str(asked)!r}, 'a').write(f'{{len(samples)}} {{system_prompt}}\\n')
        self.text = '啦啦啦啦'*9 if len(samples) == 7 else '不对'*6 if len(samples) == 32000 else system_prompt[7:] if system_prompt and len(samples) == 5 else ' 這句 '
        return self
def load(path):
    print('装模型')
    return Engine()""")
        (self.root/'model.safetensors').touch()
        code = f"""import sys; sys.path.insert(0, {str(stubs)!r})
from pathlib import Path
import tower_plugins.voice.talk.voice_sherpa as s
s._samples = lambda path: [0]*int(path)
s.main(Path({str(self.root)!r}), Path('没有'))"""
        out = subprocess.run([sys.executable, '-c', code], input='5\t甲\t乙\t丙\n9\t甲\t乙\t丙\n7\t甲\n32000\n', capture_output=True, text=True, timeout=10, cwd=asr.ROOT)
        self.assertEqual([json.loads(line) for line in out.stdout.splitlines()], ['这句', '这句', '', '不对'*6], out.stderr)      # 用户真这么连着说的不丢
        told = '可能提到的词：甲、乙、丙。'
        self.assertEqual([line.split(' ', 1)[1] for line in asked.read_text().splitlines()], ['None', told, 'None', told, '可能提到的词：甲。', 'None', 'None', 'None'])      # 先空跑一次；背词表、复读的去掉词表重听，还复读就当没听清

    def test_sharp_model_first_then_the_old_one(self):
        old, new = self.root/asr.ASR_MODELS/asr.ASR_NAMES[0], self.root/asr.QWEN
        old.mkdir(parents=True)
        (old.parent/'silero_vad.onnx').touch()
        with patch.object(Path, 'home', return_value=self.root), patch.dict(os.environ), patch.object(asr, '_ready', return_value=True):
            os.environ.pop('TOWER_VOICE_ASR_MODEL', None)
            self.assertFalse(asr.sharp())
            (new/asr.QWEN_MODEL).mkdir(parents=True)
            self.assertFalse(asr.sharp())                                # 只下了模型、环境没装好：不用
            (new/'env/bin').mkdir(parents=True)
            (new/'env/bin/python').symlink_to(sys.executable)
            self.assertTrue(asr.sharp())
            self.hears('先停放绘画')
            self.assertEqual(asr.transcribe(b'clip', '', ['论文 完善\n', '总管']), dict(ok=True, text='先停放会话', sharp=True))
            self.hears(None, None, '老的')
            self.assertEqual(asr.transcribe(b'clip'), dict(ok=True, text='老的'))      # 坏了：换老的接着认，不丢这句
            self.assertFalse(asr.sharp())                                # 歇一阵再试，别句句先白起一次
            self.hears('又一句')
            begun = len(self.starts())
            self.assertEqual(asr.transcribe(b'clip'), dict(ok=True, text='又一句'))
            self.assertEqual(len(self.starts()), begun)
            with patch.object(asr, '_sick', float('-inf')), patch.object(asr, '_ask', side_effect=[TimeoutError, '卡死也换老的']):
                self.assertEqual(asr.transcribe(b'clip'), dict(ok=True, text='卡死也换老的'))
                self.assertFalse(asr.sharp())
        self.assertEqual([Path(args[0]).name for args in self.starts()][-1], asr.ASR_NAMES[0])

    def test_warm_tells_a_live_worker(self):
        asr.WORKER.write_text('''import json, sys
blank = 0
for line in sys.stdin:
    blank += not line.strip()
    if line.strip():
        print(json.dumps(str(blank)), flush=True)''')
        with patch.dict(os.environ, TOWER_VOICE_ASR_MODEL=str(self.root)):
            first = asr.warm()
            self.assertIs(asr.warm(), first)
            self.assertEqual(asr._ask('a.wav', 1), '2')                   # 再开口、送录音前各报一次
            asr.WORKER.write_text('import os, time; os.close(0); print("关了", flush=True); time.sleep(60)')
            first.kill()
            first.wait()
            deaf = asr.warm()
            deaf.stdout.readline()
            self.assertIsNot(asr.warm(), deaf)                            # 活着但不听了：换一个
            deaf.wait(5)
            with contextlib.suppress(OSError):
                deaf.stdin.close()

    def test_transcribe_quiet_and_model_choice(self):
        def execute(args, **opts):
            Path(args[-1]).write_bytes(b'wav')
            return subprocess.CompletedProcess(args, 0, b'')
        self.hears('', '让绘画继续', '谢谢观看')

        models = self.root/asr.ASR_MODELS
        (models/asr.ASR_NAMES[1]).mkdir(parents=True)
        with patch.dict(os.environ, TOWER_FFMPEG='ffmpeg'), patch.object(Path, 'home', return_value=self.root), \
                patch.object(subprocess, 'run', side_effect=execute):
            os.environ.pop('TOWER_VOICE_ASR_MODEL', None)
            result = asr.transcribe(b'clip')
            self.assertEqual((result['ok'], result['quiet']), (False, True))      # 没有人声：页面当没听见
            (models/asr.ASR_NAMES[0]).mkdir()
            (models/'silero_vad.onnx').touch()
            self.assertEqual(asr.transcribe(b'clip'), dict(ok=True, text='让会话继续'))
            (models/'silero_vad.onnx').unlink()             # 缺人声模型：没法确认，页面不能直接发
            self.assertEqual(asr.transcribe(b'clip'), dict(ok=True, text='谢谢观看', unsure=True))
        self.assertEqual([Path(args[0]).name for args in self.starts()], [asr.ASR_NAMES[1], asr.ASR_NAMES[0]])
        self.assertEqual(self.starts()[0][1], str(models/'silero_vad.onnx'))

    def replies(self, *messages, prompt='让论文继续', status='working'):
        path = self.root/'front.jsonl'
        path.write_text('\n'.join(json.dumps(dict(id=str(i), message=row)) for i, row in enumerate(messages)))
        with patch.object(audio, '_session', return_value=path):
            return audio.latest_reply(dict(agent_status=status), prompt=prompt)

    def test_promise_without_a_record_is_not_spoken(self):
        """「你得说明一下，是回复哪个会话呀」，它答「好，往后念进展先说是哪个会话」却什么也没记：不能让他以为记住了。"""
        ask = dict(role='user', content='用户说：「让论文继续」')
        def call(text, ok):
            return (dict(role='assistant', stopReason='toolUse', content=[dict(type='toolCall', id='c1', name='bash', arguments=dict(command='python3 -m tower_plugins.voice.talk.voice_dispatch '+text))]),
                    dict(role='toolResult', toolCallId='c1', content=json.dumps(dict(ok=ok, spoken='x'), ensure_ascii=False)))
        says = lambda text: dict(role='assistant', stopReason='stop', content=text)
        promise = '好，往后念进展先说是哪个会话。'
        self.assertEqual(self.replies(ask, says(promise), status='idle')['text'], promise+audio.UNKEPT)
        for said in ('刚才那句是答旅行计划的。以后我先说会话名。', '好，以后我先说会话名，这次是旅行计划在问。', '好，那以后先说会话名。', '行，之后都先说。', '嗯，从现在起先说会话名。', '好，每次都先说。', '我下次先说会话名'):
            got = self.replies(ask, says(said), status='idle')
            self.assertEqual((got['text'], got['spoken'].endswith(audio.UNKEPT)), (said+audio.UNKEPT, True), '他问的照样答，不删')
        self.assertTrue(self.replies(ask, says('好，以后我先说会话名。'+'后面是一大段说明，讲了很多。'*12), status='idle')['spoken'].endswith(audio.UNKEPT), '话长也要说到')
        for call_, kept in ((('remember "先说会话名"', False), False), (('open "论文"', True), False), (('remember "先说会话名"', True), True)):
            self.assertEqual(self.replies(ask, *call(*call_), says(promise), status='idle')['text'], promise+('' if kept else audio.UNKEPT))
        self.assertEqual(self.replies(ask, *call('remember "别的"', True), says('记住了'), dict(role='user', content='用户说：「再说一句」'), says(promise), prompt='再说一句', status='idle')['text'], promise+audio.UNKEPT)
        for fine in ('以后再说吧。', '他建议以后每次先备份。', '好，都先发给个人总管。', '论文说以后都用新格式。', '以后都这样吗？', '下次部署定在周五。', '好，下次提醒是明天九点。', '往后三天都有雨。', '以后可以在设置里改。', '好，以后可以在设置里改。', '好，每次都要先备份吗？'):
            self.assertEqual(self.replies(ask, says(fine), status='idle')['text'], fine)

    def test_working_reply_says_what_it_is_doing(self):
        """还在干活时带上一句正在干嘛；只看这一问里的，没动手、答完了都不带。"""
        ask, bash = dict(role='user', content='用户说：「让论文继续」'), lambda text: dict(role='assistant', stopReason='toolUse', content=[
            dict(type='toolCall', name='bash', arguments=dict(command='python3 -m tower_plugins.voice.talk.voice_dispatch '+text))])
        back, done = dict(role='toolResult', content='{"ok": false}'), dict(role='assistant', content='好了。')
        self.assertEqual(self.replies(ask, bash('open "接单"'))['step'], '正在打开「接单」')
        self.assertEqual(self.replies(ask, bash('open "接单"'), back)['step'], '正在打开「接单」')      # 有结果了、还没开口：接着写，别一闪一闪
        for rows, status in (((ask,), 'working'), ((bash('open "接单"'), done, ask), 'working'), ((ask, bash('open "接单"'), back, done), 'working'),
                             ((ask, bash('open "接单"'), back), 'idle')):
            with self.subTest(len(rows)):
                self.assertNotIn('step', self.replies(*rows, status=status))
        self.assertNotIn('step', self.replies(ask, bash('open "接单"'), prompt='别的问题'))

    def test_a_command_typed_as_the_answer_is_not_read_as_done(self):
        """命令没跑、写成了回答：念出来像是发了，其实没发。照实说没办成，同一句只记一次。"""
        ask = dict(role='user', content='用户说：「让论文继续」')
        with patch.object(audio, 'log') as log:
            for typed in ('send “论文” “继续写第三章”', '`send "论文" "继续"`', 'python3 -m tower_plugins.voice.talk.voice_dispatch open "论文"'):
                for _ in range(2):
                    reply = self.replies(ask, dict(role='assistant', stopReason='stop', content=typed), status='idle')
                    self.assertEqual((reply['text'], reply['spoken']), (audio.UNDONE,)*2, typed)
            self.assertTrue(log.called)
            log.reset_mock()
            self.assertEqual(self.replies(ask, dict(role='assistant', stopReason='stop', content='open 是打开的意思'), status='idle')['spoken'], 'open 是打开的意思')
            log.assert_not_called()

    def test_status_note_is_not_user_words(self):
        for sent in ('用户说：「现在谁在等我」（会话现状：共3个）', '用户说：「现在谁在等我（你上一句没播完的是：半句）」（会话现状：共3个）'):
            rows = [dict(role='user', content=sent), dict(role='assistant', content='论文在等你\n\nAWAITING: 无')]
            self.assertEqual(self.replies(*rows, prompt='现在谁在等我', status='idle')['spoken'], '论文在等你')      # 看板尾注不念
        self.assertEqual(audio.said('改成「好」'), '改成「好」')
        self.assertEqual(audio.said('用户说：「改成「好」」（会话现状：共3个）'), '改成「好」')

    def test_said_full_stop_is_silence(self):
        for text in ('。', '句号', '句号。', '（句号）', '。\nAWAITING: 无', 'AWAITING: 无'):                  # 模型偶尔把「回一个句号」念成字
            rows = [dict(role='user', content='妈我等会儿下来'), dict(role='assistant', content=text)]
            reply = self.replies(*rows, prompt='妈我等会儿下来', status='idle')
            self.assertNotRegex(reply['spoken'], r'\w')
            self.assertIsNotNone(reply['turn'])
        self.assertEqual(self.replies(dict(role='user', content='问'), dict(role='assistant', content='句号改成逗号了'), prompt='问')['spoken'], '句号改成逗号了')

    def test_send_result_is_spoken_at_once(self):
        def call(command='python3 -m tower_plugins.voice.talk.voice_dispatch send 论文 继续'):
            return dict(role='assistant', stopReason='toolUse', content=[dict(type='toolCall', name='bash', arguments=dict(command=command))])

        def result(**data):
            return dict(role='toolResult', content=[dict(type='text', text=json.dumps(data, ensure_ascii=False)+'\n')])
        said = dict(role='user', content='用户说：「让论文继续」（会话现状：共3个，和、都）')
        done = self.replies(said, call(), result(ok=True, spoken='已发给论文完善', target='论文完善'))
        self.assertEqual((done['spoken'], done['busy'], done['turn']), ('已发给论文完善', False, '2'))
        asked = self.replies(said, call(), result(ok=False, needs_confirm=True, spoken='给论文发「合并」，确认吗？'))
        self.assertEqual((asked['spoken'], asked['busy']), ('给论文发「合并」，确认吗？', False))
        for rows in ([call()], [call(), result(ok=False, spoken='没有找到这个会话')],          # 没找到时前台会换个名字再试
                     [call('… voice_dispatch summary'), result(spoken='3个个人会话', sessions=[])],
                     [call('echo hi'), result(ok=True, spoken='冒充的')]):
            self.assertIsNone(self.replies(said, *rows)['turn'])
        both = dict(role='user', content='让论文和小程序都继续')
        self.assertIsNone(self.replies(both, call(), result(ok=True, spoken='已发给论文完善'), prompt=both['content'])['turn'])
        then = dict(role='user', content='让论文完善继续往下做，再把它打开')              # 派完还要打开：等它都办完，网址才带得过去
        self.assertIsNone(self.replies(then, call(), result(ok=True, spoken='已发给论文完善'), prompt=then['content'])['turn'])

    def test_waits_for_the_voice_change(self):
        """「换成小白的声音，跟论文说进度发我」：先派了活也要等它换完，不然声音换了页面不知道。"""
        call = dict(role='assistant', stopReason='toolUse', content=[dict(type='toolCall', name='bash', arguments=dict(command='python3 -m tower_plugins.voice.talk.voice_dispatch send 论文 进度发我'))])
        done = dict(role='toolResult', content=[dict(type='text', text=json.dumps(dict(ok=True, spoken='已发给论文完善'), ensure_ascii=False))])
        for text in ('换成小白的声音，跟论文说进度发我', '用小白的声音跟我说，让论文继续', '换个人来说，让论文继续'):
            with self.subTest(text=text):
                self.assertIsNone(self.replies(dict(role='user', content=text), call, done, prompt=text)['turn'])

    def test_online_voice_is_connected_ahead(self):
        started = []

        class Warm:
            def __init__(self, args, **options):
                self.args, self.alive, self.said = args, True, None
                started.append(self)

            def poll(self):
                return None if self.alive else 1

            def communicate(self, data=None, timeout=None):
                self.said, self.alive, self.returncode = data, False, 0
                return self.out, None

            def kill(self):
                self.alive = False
        Warm.out = b'mp3'
        self.addCleanup(setattr, audio, '_warm', None)
        python = self.root/'python'
        python.touch()
        with patch.dict(os.environ, TOWER_VOICE_TTS_PYTHON=str(python)), patch.object(subprocess, 'Popen', Warm), \
                patch.object(subprocess, 'run', side_effect=AssertionError('不该再重新连接')) as run:
            audio.prepare('local')
            self.assertEqual(started, [])                                  # 本机声音不用连
            audio.prepare('xiaoyi')
            audio.prepare('xiaoyi')
            self.assertEqual(len(started), 1)
            self.assertEqual(audio._warm[0], ('zh-CN-XiaoyiNeural', '+10%', '+0%'))   # 默认：晓伊，快 10%
            self.assertEqual(audio.synthesize('你好 <b>'), (b'mp3', 'audio/mpeg'))
            self.assertEqual(started[0].said.decode(), '你好 <b')
            self.assertEqual(len(started), 2)                              # 念完就备好下一句的
            audio.prepare('xiaoyi')
            self.assertEqual(len(started), 2)
            audio.prepare('yunxi')                                         # 换了声音就重连
            self.assertFalse(started[1].alive)
            Warm.out = b''
            run.side_effect = lambda args, **opts: subprocess.CompletedProcess(args, 0, b'again', b'')
            self.assertEqual(audio.synthesize('你好', 'yunxi')[0], b'again')  # 预连的失败了按老路重试
            self.assertEqual(audio.synthesize('你好', 'yunxi')[0], b'again')  # 没预连也能念

    def test_short_opening_runs_into_the_next_sentence(self):
        """「还没好。」后面的停顿有 0.6 秒，听着像先回一句短的、再回一句长的：短句按逗号念，屏幕上的字不变。"""
        for text, read in (('还没好。新版已装到手机，还在继续。', '还没好，新版已装到手机，还在继续。'), ('好。行。知道了。', '好，行，知道了。'), ('没有。', '没有。'),
                           ('你是指哪里的叫声？我没听明白。', '你是指哪里的叫声？我没听明白。'), ('第三章的图已经全部换成彩色的。参考文献还差两条。', '第三章的图已经全部换成彩色的。参考文献还差两条。')):
            with patch.object(audio, '_from_warm', return_value=None), patch.object(audio, '_online', return_value=b'x') as render:
                audio.synthesize(text)
            self.assertEqual(render.call_args[0][0], read)
            self.assertEqual(audio.clean_for_speech(text), text)

    def test_clean(self):
        self.assertEqual(audio.clean_for_speech('A/B 1/2 7899/7899'), 'A/B 1/2 7899/7899')
        self.assertEqual(audio.clean_for_speech('详情：/tmp/demo.py。'), '详情：。')
        self.assertEqual(audio.clean_for_speech('**你好** [世界](https://test.cn) ```秘密``` /tmp/file.py'), '你好 世界')
        self.assertEqual(audio.clean_for_speech('第一句。'+'二'*230), '第一句。')
        self.assertEqual(len(audio.clean_for_speech('好'*300)), 220)

    def test_for_tts_cleans_symbols_for_clarity(self):
        """朗读前把斜杠、艾特、短括号、连续引号洗成自然停顿，保留英文编号斜杠。"""
        self.assertEqual(audio._for_tts('做成「页内抽屉/大弹窗资料卡」，优先出「@ 机器人」'), '做成「页内抽屉、大弹窗资料卡」，优先出「艾特机器人」')
        self.assertEqual(audio._for_tts('所有的「你做：」「你拍」「你答」'), '所有的「你做」、「你拍」、「你答」')
        self.assertEqual(audio._for_tts('改派给 L（已唤醒接手），A/B 方案。'), '改派给 L，已唤醒接手，A/B 方案。')
        self.assertEqual(audio._for_tts('选项是/否/取消，函数 f(x) 发给 test@qq.com'), '选项是、否、取消，函数 f(x) 发给 test@qq.com')

    def test_long_english_is_read_out(self):
        """英文一个字母不顶一个汉字：一句英文曾经被当成超长，退回上一个句号，只念了开头「那我念啦。」五个字。"""
        text = ('那我念啦。The quick brown fox jumps over the lazy dog, and then it runs through the tall green grass '
                'to find its friend. 念得还好听吗？')
        self.assertEqual(audio.clean_for_speech(text, 90), text)
        long = '那我念啦。'+'This sentence keeps going and going without a stop, '*12
        read = audio.clean_for_speech(long, 90)
        self.assertTrue(120 < len(read) < 300, len(read))
        self.assertTrue(long.startswith(read+' ') or long.startswith(read+','), '不在一个词中间断开')
        read = audio.clean_for_speech('好的。'+'这一句特别长一直没有句号，'*12, 90)
        self.assertTrue(45 < len(read) <= 90 and read.endswith('句号'), read)

    def test_online_uses_new_endpoint(self):
        """旧地址 speech.platform.bing.com 已一律拒绝。"""
        code = Path(audio.__file__).with_name('voice_edge.py').read_text()
        self.assertIn('wss://api.msedgeservices.com/', code)
        self.assertNotIn('speech.platform.bing.com', code)

    def test_online(self):
        self.fail = False
        with patch.object(subprocess,'run',side_effect=self.run_audio) as run:
            for voice in ('xiaoxiao','yunxi','xiaoyi'):
                self.assertEqual(audio.synthesize('你好',voice), (b'audio','audio/mpeg'))
                self.assertIn('zh-CN-'+voice.capitalize()+'Neural', run.call_args.args[0])
                self.assertEqual(run.call_args.kwargs['timeout'], 12)
        self.assertFalse(any(path.exists() for path in self.paths))

    def test_a_hiccup_does_not_change_the_voice(self):
        """在线合成偶尔失败一次，整句突然换成本机声音；再试一次就好了，原因记下来。"""
        answers = [subprocess.CompletedProcess([], 1, b'', b'WSServerHandshakeError'), subprocess.CompletedProcess([], 0, b'mp3', b'')]
        with patch.object(audio, '_from_warm', return_value=None), patch.object(audio, 'log') as log, patch.object(subprocess, 'run', side_effect=answers):
            self.assertEqual(audio.synthesize('你好'), (b'mp3', 'audio/mpeg'))
        self.assertIn('WSServerHandshakeError', log.call_args_list[0].args[0])
        with patch.object(audio, '_local', return_value=b'wav'), patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, b'', b'x')) as run:
            self.assertEqual(audio.synthesize('你好', 'yunxi'), (b'wav', 'audio/wav'))
            self.assertEqual(run.call_count, 2)                            # 两次都报错才换

    def test_local_and_fallback(self):
        self.fail = True
        with patch.object(subprocess,'run',side_effect=self.run_audio) as run:
            self.assertEqual(audio.synthesize('你好','local'), (b'audio','audio/wav'))
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0][0], '/usr/bin/say')
            self.assertEqual(audio.synthesize('你好'), (b'audio','audio/wav'))
            self.assertEqual(run.call_count, 3)                            # 等满了还没好：不再试，换本机
            run.side_effect = OSError()
            self.assertEqual(audio.synthesize('你好'), (None,None))
        self.assertFalse(any(path.exists() for path in self.paths))

    def test_reply(self):
        path = self.root/'session.jsonl'
        rows = [dict(id=str(index),message=dict(role=role,content=[dict(type='text',text=text)]))
                for index,(role,text) in enumerate([('assistant','旧'),('user','问'),('assistant','**答**\n\nAWAITING: 无'),('toolResult','隐藏')])]
        original = '\n'.join(map(json.dumps,rows))+'\n{'
        path.write_text(original)
        pane = dict(agent_session={'value':str(path)},agent_status='working')
        self.assertEqual(audio.latest_reply(pane),dict(turn='2',last_id='3',text='答',spoken='答',busy=True))
        self.assertEqual(path.read_text(), original)

    def test_work_mark_is_neither_shown_nor_spoken(self):
        path = self.root/'work.jsonl'
        path.write_text(json.dumps(dict(id='a', message=dict(role='assistant', content='工作·乙方问题单在等你，工作总管停着。'))))
        reply = audio.latest_reply(dict(agent_session={'value': str(path)}, agent_status='idle'))
        self.assertEqual((reply['text'], reply['spoken']), ('乙方问题单在等你，工作总管停着。',)*2)

    def test_private_directory(self):
        name = 'voice-'+'a'*16
        folder = self.root/name
        folder.mkdir()
        path = folder/'now_abc.jsonl'
        path.write_text(json.dumps(dict(message=dict(role='assistant', content='回答'))))
        with patch.dict(os.environ, TOWER_PI_SESSIONS=str(self.root)):
            for session in ('abc', str(path)):
                self.assertEqual(audio.latest_reply(dict(agent_name=name,session_id=session))['text'], '回答')
            with self.assertRaises(RuntimeError):
                audio.latest_reply(dict(agent_name=name,session_id=str(self.root/'other.jsonl')))

    def test_prompt_scoped_reply_excludes_previous_tool_and_aborted(self):
        path = self.root/'chat.jsonl'
        rows = [
            dict(id='u1', message=dict(role='user', content='第一问')),
            dict(id='a1', message=dict(role='assistant', content='第一问迟到回答')),
            dict(id='u2', message=dict(role='user', content='第二问')),
            dict(id='a2', message=dict(role='assistant', content=[{'type':'text','text':'我查一下'},{'type':'toolCall','name':'bash'}])),
            dict(id='a3', message=dict(role='assistant', stopReason='aborted', content='中断半句')),
        ]
        path.write_text('\n'.join(json.dumps(r) for r in rows) + '\n')
        pane = dict(agent_session={'value': str(path)}, agent_status='idle')
        # 发送前基线为 u1；第一问迟到 a1、工具调用中间句 a2、中断句 a3 都不应被当成第二问的最终回复
        res = audio.latest_reply(pane, after='u1', prompt='第二问')
        self.assertIsNone(res['turn'])
        rows.append(dict(id='a4', message=dict(role='assistant', stopReason='stop', content='第二问最终答复')))
        path.write_text('\n'.join(json.dumps(r) for r in rows) + '\n')
        res2 = audio.latest_reply(pane, after='u1', prompt='第二问')
        self.assertEqual(res2['turn'], 'a4')
        self.assertEqual(res2['spoken'], '第二问最终答复')
        # 后续追加同文第三问（「第二问」）和第三答，从基线 u1 查仍锁定首次匹配的第二问并截断在第三问前
        rows.extend([dict(id='u3', message=dict(role='user', content='第二问')),
                     dict(id='a5', message=dict(role='assistant', stopReason='stop', content='第三问答复'))])
        path.write_text('\n'.join(json.dumps(r) for r in rows) + '\n')
        res3 = audio.latest_reply(pane, after='u1', prompt='第二问')
        self.assertEqual(res3['turn'], 'a4')
        self.assertEqual(res3['spoken'], '第二问最终答复')
        # 传了基线但基线不在窗口内时，直接返回空，不回退搜全窗口误选旧答
        self.assertIsNone(audio.latest_reply(pane, after='missing', prompt='第二问')['turn'])

    def test_spoken_reply_is_short_unless_asked(self):
        path = self.root/'long.jsonl'
        answer = '先说结论，图已经改好了。' + '后面是一大段细节说明，讲了很多过程。'*12
        for prompt, low, high in (('论文怎么样了', 10, 90), ('详细说说论文', 91, 220)):
            path.write_text('\n'.join(json.dumps(row) for row in (
                dict(id='u', message=dict(role='user', content=prompt)),
                dict(id='a', message=dict(role='assistant', content=answer)))))
            reply = audio.latest_reply(dict(agent_session={'value': str(path)}, agent_status='idle'), prompt=prompt)
            self.assertEqual(reply['text'], answer)
            self.assertTrue(low <= len(reply['spoken']) <= high, len(reply['spoken']))
            self.assertTrue(reply['spoken'].endswith('。'))

    def test_prompts(self):
        name = 'voice-'+'b'*16
        folder = self.root/name
        folder.mkdir()
        state = self.root/'front.json'
        with patch.dict(os.environ, TOWER_PI_SESSIONS=str(self.root), TOWER_VOICE_FRONT_STATE=str(state)):
            self.assertEqual(audio.prompts(), [])
            state.write_text(json.dumps(dict(agent_name=name, pane_id='w1:p1')))
            self.assertEqual(audio.prompts(), [])
            (folder/'now_abc.jsonl').write_text('\n'.join(json.dumps(row) for row in (
                dict(id='1', message=dict(role='user', content='旧话')),
                dict(id='2', message=dict(role='user', content=[dict(type='text', text='让B继续 ')])),
                dict(id='3', message=dict(role='assistant', content='好')))))
            self.assertEqual(audio.prompts(), [('1', '旧话'), ('2', '让B继续')])
