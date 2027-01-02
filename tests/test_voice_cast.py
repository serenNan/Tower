"""声音名册：每份文件写全了没有，加一份是不是处处能用。"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/central-hub/scripts'))
from tower_plugins.voice.talk import cast, voice_front_ctl as front, voice_web_audio as audio, voice_windows as windows
from tower_plugins.voice.talk.cast import switch
from tower_plugins.voice.ui.mirror_voice_core import VOICES


class Cast(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())      # 不读本机上用户自己改过的风格
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=self.root))

    def test_every_file_is_complete(self):
        self.assertEqual({path.stem for path in cast.FOLDER.glob('*.md')}, set(cast.CAST))
        self.assertEqual(len({head['name'] for head in cast.CAST.values()}), len(cast.CAST))
        for voice, head in cast.CAST.items():
            with self.subTest(voice):
                self.assertRegex(voice, r'^[a-z]+$')
                self.assertLessEqual({'name', 'about', 'hello', 'by', 'order'}, set(head))
                self.assertLessEqual(set(head), {'name', 'heard', 'about', 'hello', 'by', 'order', 'edge'})
                self.assertIn(head['by'], cast.WHERE)
                self.assertEqual('edge' in head, head['by'] != 'mac')                    # Windows 念不了时也要有人顶
                self.assertLessEqual(len(head['about']), 24)
                self.assertLessEqual(len(head['hello']), 24)
                self.assertEqual(audio.clean_for_speech(head['hello']), head['hello'])
                self.assertLessEqual(len(cast.persona(voice)), 300)                      # 太长会拖慢回答

    def test_personas_introduce_themselves(self):
        for voice in windows.VOICES:
            self.assertRegex(cast.persona(voice), '^你是.*'+cast.CAST[voice]['name'][-1])
            self.assertNotRegex(cast.persona(voice), '[（）*#]')                          # 括号会把附在话后面的那段提前收尾
        self.assertEqual([cast.persona(voice) for voice in ('xiaoyi', 'local', 'nobody', '../xiaohei', None)], ['']*5)

    def test_nobody_talks_like_customer_service(self):
        for voice in cast.by('windows'):
            self.assertNotRegex(cast.plain(voice), '尽管说|随时|为你|需要我做什么|很高兴|句尾常带|不辛苦')
            self.assertRegex(cast.plain(voice), '平时「.+」高兴「.+」没办成「.+」')           # 三种场面都有例子，才不会句句一个调
        rule = re.search('说话像熟人，不像客服.*?不受这几条管。', front.prompt())[0]              # 三个人都守的只写一遍
        for word in ('不追问还要什么', '「尽管说」', '只问一句', '语气词一次回答最多一个', '他问你是谁', '要他确认的，照原样念'):
            self.assertIn(word, rule)

    def test_the_user_rewrites_a_style(self):
        shipped, mine = cast.persona('xiaohei'), Path(self.root)/'voice-cast'
        self.assertEqual(cast.restyle('xiaohei', '  你是小黑，话很少。\r\n只说正事。 \n'), '你是小黑，话很少。\n只说正事。')
        self.assertEqual(cast.persona('xiaohei'), '你是小黑，话很少。\n只说正事。')
        self.assertEqual(cast.plain('xiaohei'), shipped)                                  # 自带的那份没动
        rows = {row['voice']: row for row in cast.styles()}
        self.assertEqual(list(rows), list(cast.CAST))
        self.assertEqual((rows['xiaohei']['text'], rows['xiaohei']['plain']), ('你是小黑，话很少。\n只说正事。', shipped))
        self.assertEqual(rows['xiaobai']['text'], rows['xiaobai']['plain'])
        cast.restyle('xiaohei', '')                                                        # 清空就是照平常说话
        self.assertEqual(cast.persona('xiaohei'), '')
        cast.restyle('xiaohei', shipped+'\n')                                             # 和自带的一样：删掉，以后自带的改好了能跟上
        self.assertEqual((cast.persona('xiaohei'), list(mine.iterdir())), (shipped, []))
        cast.restyle('xiaoyi', '你说话很简短。')
        self.assertEqual(cast.persona('xiaoyi'), '你说话很简短。')
        cast.restyle('xiaoyi', '')
        self.assertEqual((cast.persona('xiaoyi'), list(mine.iterdir())), ('', []))

    def test_a_broken_rewrite_falls_back(self):
        (Path(self.root)/'voice-cast').mkdir()
        (Path(self.root)/'voice-cast/xiaohei.md').write_bytes(b'\xff')
        with patch.object(cast, 'log') as log:
            self.assertEqual(cast.persona('xiaohei'), cast.plain('xiaohei'))
        self.assertIn('xiaohei.md', log.call_args.args[0])

    def test_choices_come_from_the_files(self):
        self.assertEqual(re.findall(r'<option value="(\w+)"', VOICES), list(cast.CAST))
        self.assertEqual(re.findall(r'<optgroup label="([^"]+)"', VOICES), list(cast.WHERE.values()))
        self.assertEqual(set(audio.VOICES), set(cast.CAST))
        self.assertEqual({audio.VOICES[voice] for voice in windows.VOICES}, {audio.VOICES['xiaoyi']})
        self.assertIsNone(audio.VOICES['local'])

    def test_one_more_file_is_one_more_voice(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ('xiaoyi', 'xiaohei'):
                (Path(root)/f'{name}.md').write_text((cast.FOLDER/f'{name}.md').read_text())
            new = Path(root)/'dashu.md'
            new.write_text('name: 大叔\nabout: 稳重\nhello: 你好: 我是大叔\nby: windows\nedge: zh-CN-YunxiNeural\norder: 0\n\n你是大叔。\n')
            loaded = cast._load(Path(root))
            self.assertEqual(list(loaded), ['dashu', 'xiaohei', 'xiaoyi'])
            self.assertEqual(loaded['dashu']['hello'], '你好: 我是大叔')
            with patch.object(cast, 'FOLDER', Path(root)), patch.object(cast, 'CAST', loaded):
                self.assertEqual(cast.persona('dashu'), '你是大叔。')
                new.write_text(new.read_text().replace('你是大叔。', '你是大叔，话少。'))
                self.assertEqual(cast.persona('dashu'), '你是大叔，话少。')                # 改了马上生效

    def test_one_bad_file_costs_only_that_voice(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root)/'xiaoyi.md').write_text((cast.FOLDER/'xiaoyi.md').read_text())
            for name, text in (('a', '没有冒号'), ('b', 'name: 乙\norder: 1'), ('c', 'name: 丙\nabout: x\nhello: x\nby: 火星\nedge: x\norder: 1'),
                               ('d', 'name: 丁\nabout: x\nhello: x\nby: windows\norder: 1'), ('e', 'name: 戊\nabout: x\nhello: x\nby: mac\norder: 一')):
                (Path(root)/f'{name}.md').write_text(text)
            (Path(root)/'f.md').write_bytes(b'\xff\xfe')
            with patch.object(cast, 'log') as log:
                self.assertEqual(list(cast._load(Path(root))), ['xiaoyi'])
            self.assertEqual([call.args[0].split()[1] for call in log.call_args_list], [f'{name}.md' for name in 'abcdef'])
            with patch.object(cast, 'FOLDER', Path(root)), patch.object(cast, 'log'):      # 跑着的时候改坏、删掉：这句照样发得出去
                (Path(root)/'xiaohei.md').write_bytes(b'\xff')
                self.assertEqual([cast.persona('xiaohei'), cast.persona('xiaobai')], ['', ''])

    def test_switches_when_told(self):
        for text, voice in (('把声音换成小黑的声音', 'xiaohei'), ('换成小白', 'xiaobai'), ('能不能换成三星的声音？', 'shanxin'), ('切换成小一的声音。', 'xiaoyi'), ('换回小黑', 'xiaohei'), ('声音改成三星', 'shanxin'), ('用原来的声音吧', 'xiaoyi'), ('换个小黑的声音', 'xiaohei'), ('好的，换成小白好不好', 'xiaobai'), ('切换成山新的人设', 'shanxin'), ('用云西的声音说话', 'yunxi'),
                            ('让小白来念', 'xiaobai'), ('切到小黑的声音', 'xiaohei'), ('换回原来的声音', 'xiaoyi'), ('你的声音给我换成婷婷吧', 'local')):
            self.assertEqual(switch.handle(text)['voice'], voice, text)
        for text in ('切到小黑', '打开小黑', '小黑', '小黑，你在吗', '让小黑那个会话继续', '把字体换成小小的', '换成小黑的图', '让三星来看一下', '换小一点', '声音小一点', '变小一点吧', '小黑的声音怎么这么闷', '把小黑换成小白的图',
                     '改回原来的', '改成默认的', '换成原来的', '换回正常', '改为默认', '换成三星', '换成小一', '把声音调成小小的', '声音调小一点',
                     '把语音改回原来的', '语音改回之前的', '把语音改成小白', '把人设改回原来的', '改语音', '换个人设', '把小黑的人设改一下', '告诉语音那个换成小黑的声音'):
            self.assertIsNone(switch.handle(text), text)
        for text, voice in (('改成小白', None), ('让小白来念', None), ('换成小白的声音', 'xiaobai'), ('把声音换成小白', 'xiaobai')):      # 有话等他确认：没说声音的留给前台去改那句
            self.assertEqual((switch.handle(text, strict=True) or {}).get('voice'), voice, text)
        asked = switch.handle('换个声音')
        self.assertNotIn('voice', asked)
        self.assertEqual(switch.handle('小黑吧', asked['spoken'])['voice'], 'xiaohei')      # 问了换成谁，只答名字也行

    def test_says_when_the_new_voice_starts(self):
        self.assertEqual(switch.handle('换成小黑', now='xiaoyi'), dict(spoken='好，换成小黑了', voice='xiaohei'))
        slow = lambda voice: False
        self.assertIn('好了自动换过去', switch.handle('换成小黑', now='xiaoyi', ready=slow)['spoken'])
        for ready in (slow, lambda voice: True):
            same = switch.handle('换成小黑', now='xiaohei', ready=ready)
            self.assertNotIn('voice', same)
            self.assertEqual('还在启动' in same['spoken'], ready is slow)

    def test_front_knows_what_a_character_is_for(self):
        text = front.prompt()
        self.assertTrue(all(f'{head["name"]}（{head["about"]}）' in text for head in cast.CAST.values()))      # 「换个温柔点的」要挑得出来
        for part in ('voice "名字"', '「口吻」', '一个字不改', '指令里不带口吻', '照实说是程序'):
            self.assertIn(part, text)
