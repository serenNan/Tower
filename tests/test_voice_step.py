"""语音前台正在干嘛，翻成框里的一句人话。"""
import unittest

from tower_plugins.voice.talk import voice_step as step

RUN = 'cd /Users/x/Tower && python3 -m tower_plugins.voice.talk.voice_dispatch '


def call(command, name='bash'):
    return '1', dict(role='assistant', content=[dict(type='thinking', thinking='想想'), dict(type='toolCall', name=name, arguments=dict(command=command))])


class VoiceStep(unittest.TestCase):
    def test_every_command_reads_like_a_person(self):
        for command, said in {
            RUN+'send "#3 论文完善" "用户说图太小"': '正在转给「#3 论文完善」',
            RUN+"open '接单'": '正在打开「接单」',
            RUN+'open "额度" "电脑"': '正在打开「额度」',
            RUN+'mac "打开微信，电脑音量调到30"': '正在动电脑：打开微信，电脑音量调到30',
            RUN+'voice "晓伊"': '正在换声音', RUN+'way "先叫小克"': '正在改怎么叫它', RUN+'news "等我的"': '正在改主动播报',
            RUN+'remember "以后别问我"': '正在记下来', RUN+'forget "以后别问我"': '正在去掉那条规矩',
            RUN+'summary': '正在看各个会话',
            'rg -n 密码 .local/x.log': '正在查资料', RUN+'whatever "x"': '正在查资料', RUN+'send "引号没配对': '正在查资料', '': '正在查资料',
        }.items():
            with self.subTest(command):
                self.assertEqual(step.now([call(command)]), said)

    def test_only_the_latest_and_never_too_long(self):
        self.assertEqual(step.now([call(RUN+'open "接单"'), ('2', dict(role='toolResult', content='ok')), call(RUN+'send "管家" "x"')]), '正在转给「管家」')
        both = call(RUN+'open "接单"')
        both[1]['content'] += call(RUN+'open "额度"')[1]['content']
        self.assertEqual(step.now([both]), '正在打开「额度」')
        self.assertEqual(step.now([call(RUN+'send "'+'名'*60+'" "x"')]), '正在转给「'+'名'*14+'…」')
        self.assertEqual(step.now([call(RUN+'open "接单" && '+RUN+'send "管家" "x"')]), '正在转给「管家」')

    def test_no_tool_no_words(self):
        for content in ('在，请说。', [], [dict(type='thinking', thinking='想')], [None, 'x']):
            with self.subTest(content):
                self.assertEqual(step.now([('1', dict(role='assistant', content=content))]), '')
        self.assertEqual(step.now([]), '')
        for odd in ({}, dict(arguments=None), dict(arguments='open'), dict(arguments=['x']), dict(arguments=dict(command=3))):      # 记录写得怪，也不能让取回答跟着出错
            with self.subTest(odd):
                self.assertEqual(step.now([('1', dict(role='assistant', content=[dict(type='toolCall', **odd)]))]), '正在查资料')
