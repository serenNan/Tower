"""触发词「小克」和两种说话方式的切换。"""
import re
import unittest
from unittest.mock import patch

from tower_plugins.voice.talk import voice_wake as wake


class VoiceWake(unittest.TestCase):
    def test_called_by_name(self):
        for text, rest in {'小克帮我查下天气': '帮我查下天气', '嗯，小克，几点了？': '几点了？', '小可，帮我': '帮我', '晓客，帮我': '帮我', 'Claude 打开论文': '打开论文', '小克。': '', '喂小克': '', '小白，打开论文': '打开论文', '小白打开论文': '打开论文', '晓白。': '', '嗯，小百，几点了': '几点了'}.items():
            self.assertEqual(wake.strip(text), rest, text)
        for text in ('今天天气怎么样', '我跟小克说过了', '小的那个', '小白菜多少钱一斤', '小百货那单呢', '小白板在哪', '小白鞋脏了', '小百科全书', '我跟小白说过了', '', None):
            self.assertIsNone(wake.strip(text), text)

    def test_ordinary_words_are_not_the_name(self):
        """不用叫的时候说的话：近音字后面有停顿才当作在叫。"""
        for text, rest in {'小克打开论文': '打开论文', '小可，确认': '确认', '嗯小克确认': '确认', '小柯': '', '小课题做到哪了': None, '小客户那单呢': None, '小白，确认': '确认', '小白': '', '小白的声音太快了': None, '确认': None}.items():
            found = re.match(wake.PLAIN, text, re.S)
            self.assertEqual(found and found.group(1), rest, text)

    def test_switching(self):
        for text in ('切到唤醒模式', '切换唤醒模式。', '帮我切回唤醒词模式', '改成触发词模式吧', '打开触发模式', '退出实时对话模式', '以后叫小克才理我', '叫你再回答'):
            self.assertEqual((wake.handle(text) or {}).get('wake'), True, text)
        for text in ('切到实时对话模式', '切到实时模式', '换成直接说模式', '关掉唤醒模式', '不用叫小克了', '以后不用叫小克也能回我'):
            self.assertEqual((wake.handle(text) or {}).get('wake'), False, text)

    def test_switching_in_everyday_words(self):
        """设置里写着「直接说」「先叫小克」，照着念、换个说法都得认；近音听错的也算。"""
        for text in ('唤醒模式', '把模式切换成唤醒模式', '切换成先叫小克', '改成先叫小克', '先叫小克再说', '我要先叫你你再说', '把说话方式改成先叫小克', '小克，切到唤醒模式', '小克切到唤醒模式',
                     '换成叫小克才理的模式', '切换到要叫你名字的模式', '用唤醒词', '开启唤醒', '打开唤醒', '唤醒模式打开', '把唤醒模式打开', '切到换醒模式', '切换到叫醒模式', '切换到唤醒', '改成先叫小可', '不要直接说了', '不，切到唤醒模式'):
            self.assertEqual((wake.handle(text) or {}).get('wake'), True, text)
        for text in ('切到直接说', '切换到直接说', '改成直接说', '换成直接说', '直接说模式', '切到直接说话模式', '直接说话模式', '把唤醒模式关掉', '唤醒模式关掉', '关闭唤醒', '不用唤醒', '不用唤醒词了', '取消唤醒词',
                     '我想直接说', '我要直接说', '以后直接说就行', '把模式切换成直接说', '切回直接说', '切换到直接讲模式', '不用叫你名字了', '不用先叫小克', '改成不用叫小克', '小克，切到直接说', '语音切换成直接说', '不要，切到直接说', '不用。切到直接说', '好，不用，切到直接说', '把唤醒关了', '唤醒关掉', '唤醒词关掉', '把唤醒模式给我关掉', '把唤醒功能关掉', '免唤醒', '免唤醒模式', '切到免唤醒',
                     '不用叫名字了', '以后不用叫名字'):
            self.assertEqual((wake.handle(text) or {}).get('wake'), False, text)

    def test_switching_from_one_to_the_other(self):
        """前半句说的是现在这种，要的是后半句那种；换到别的去、派给会话的不算。"""
        for text, on in (('从唤醒模式切换到实时模式', False), ('帮我从实时模式切到唤醒模式', True), ('从直接说换成先叫小克', True), ('不要唤醒模式，用实时模式', False), ('不要实时模式了，换成唤醒模式', True)):
            self.assertEqual((wake.handle(text) or {}).get('wake'), on, text)
        for text in ('从实时模式切到论文', '不要唤醒模式，打开论文', '告诉论文从唤醒模式切到实时模式', '从实时模式切到唤醒模式要怎么做'):
            self.assertIsNone(wake.handle(text), text)

    def test_asks_which_when_only_told_to_switch(self):
        for text, answer, on in (('切换模式', '直接说', False), ('换一种说话方式', '先叫小克', True), ('切换一下说话模式', '第二个', False), ('唤醒模式和直接说切换一下', '唤醒', True), ('我要切换模式', '还是直接说吧', False), ('切换模式', '直接说就行', False),
                                 ('切换模式', '那还是先叫小克吧', True), ('切换模式', '不要，直接说', False), ('切换模式', '不，要叫你', True), ('切换模式', '小克，直接说', False), ('切换模式', '小克，还是先叫小克', True)):
            asked = wake.handle(text)
            self.assertNotIn('wake', asked, text)
            self.assertTrue(asked['spoken'].endswith('？'))
            self.assertEqual(wake.handle(answer)['wake'], on, answer)
            self.assertIsNone(wake.handle('直接说'), '没在问，单说这几个字不算')
        wake.handle('切换模式')
        self.assertIsNone(wake.handle('打开论文'))
        self.assertIsNone(wake.handle('直接说'), '说了别的，就不再等这个答案')
        with patch.object(wake.time, 'time', return_value=1000):
            wake.handle('切换模式')
        with patch.object(wake.time, 'time', return_value=1061):
            self.assertIsNone(wake.handle('直接说'))

    def test_work_about_the_mode_is_not_switching(self):
        for text in ('你跟语音助手说一下唤醒模式和直接说两种模式切换要能通过语音来改', '你直接说结论', '直接说', '你直接说吧', '我直接说重点', '以后直接说结论', '先叫小克改代码', '叫小克', '先叫你一声', '打开直接说的那个会话', '叫醒我', '取消叫醒', '叫你再说一遍', '不要，直接说重点', '取消实时', '叫你再说', '好，不用，直接说', '那不用，直接说', '哎，不要，直接说', '嗯，不用，直接说', '唤醒关了吗', '唤醒关掉了吗', '唤醒功能', '把叫醒取消',
                     '用触发器', '切换到深色模式', '换个方式', '关掉直接派活', '告诉论文切到直接说', '不用叫他了', '唤醒模式为什么不行', '切到直接说怎么没反应', '你说话的方式换一下', '让语音那个会话把唤醒模式做好', '唤醒模式做得怎么样了', '唤醒模式是什么', '告诉论文不用叫小克了', '切到论文那个会话', '叫小克的那个功能好了吗', '实时对话模式的卡顿修好了吗', '别叫小王了'):
            self.assertIsNone(wake.handle(text), text)


if __name__ == '__main__':
    unittest.main()
