import unittest

from tests.test_voice_web import routes  # noqa: F401  先把服务端导入路径准备好
from tower_plugins.voice.talk import voice_tune as tune


class Tune(unittest.TestCase):
    def test_louder_quieter_slower_faster(self):
        for words, want in {
            '把声音关小一点。': dict(loud=-25), '声音小一点': dict(loud=-25), '小声点': dict(loud=-25), '你说话小声一点行吗': dict(loud=-25), '声音太大了': dict(loud=-25), '声音有点大': dict(loud=-25),
            '声音大一点': dict(loud=25), '大声一点，听不清': dict(loud=25), '你声音有点小': dict(loud=25), '音量调高一些': dict(loud=25),
            '说慢一点': dict(pace=-15), '你说得太快了': dict(pace=-15), '语速放慢点': dict(pace=-15), '讲慢点吧': dict(pace=-15),
            '说快一点': dict(pace=15), '语速快一些': dict(pace=15), '你说话太慢了': dict(pace=15),
            '声音小了': dict(loud=25), '声音变小了': dict(loud=25), '声音大了点': dict(loud=-25), '你说快了': dict(pace=-15), '你说得快了点': dict(pace=-15), '说慢了': dict(pace=15),
            '声音调小了一点': dict(loud=-25), '能小声点吗': dict(loud=-25), '可以说慢一点吗': dict(pace=-15), '声音恢复正常': {}, '语速调回默认': {},
        }.items():
            got = tune.handle(words)
            self.assertIsNotNone(got, words)
            self.assertEqual(got['tune'], want, words)
            self.assertTrue(got['spoken'], words)

    def test_orders_for_sessions_are_left_alone(self):
        for words in ('再跟它说快一点', '让论文改快一点', '快一点', '小一点', '图标小一点', '把字调大一点', '让它把提示音的声音调小一点', '语音助手的声音是不是太小了要不要改', '说一下论文', '做得太慢了',
                      '告诉语音助手声音小一点', '你说快要到期的有哪些', '声音功能做到哪了', '大一点的那个会话', '速度快一点', '声音大吗', '说得快吗'):
            self.assertIsNone(tune.handle(words, last='上一句'), words)

    def test_again(self):
        for words in ('再说一遍', '你再说一遍', '没听清', '我没听清，你再说一遍', '你刚才说什么？', '重复一遍', '刚才说的是什么', '再念一次吧'):
            self.assertEqual(tune.handle(words, last='论文在等你定标题'), dict(spoken='论文在等你定标题'), words)
            self.assertIsNone(tune.handle(words), words)
        for words in ('让它再说一遍', '再跑一遍测试', '重新做一遍', '论文刚才说什么了', '再说一遍论文的进度', '刚才说的那个改一下'):
            self.assertIsNone(tune.handle(words, last='上一句'), words)

    def test_fit(self):
        self.assertEqual([tune.fit(v, 'loud') for v in (-25, 50, 51, -71, '1', True, None)], [-25, 50, None, None, None, None, None])
