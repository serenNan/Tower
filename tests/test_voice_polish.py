import http.client
import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from tests import test_voice_web
from tests.test_voice_web import routes
from tower_plugins.voice.talk import voice_polish as polish


class Polish(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder/'models.json').write_text(json.dumps(dict(providers={'wb-local': dict(baseUrl='http://127.0.0.1:9/v1', apiKey='k')})))
        self.enterContext(patch.dict(os.environ, TOWER_PI_MODELS=str(folder/'models.json'), TOWER_LOG_DIR=str(folder)))
        self.log = folder/'voice-assistant.log'
        pool = polish.ThreadPoolExecutor(16)                 # 同一句问好几份，先回的用了，别的还在跑：别串到下一条测试
        self.addCleanup(pool.shutdown)
        self.enterContext(patch.object(polish, '_pool', pool))

    def answer(self, words, wait=0):
        def reply(request, timeout):
            self.body = json.loads(request.data)
            time.sleep(wait)
            if isinstance(words, Exception):
                raise words
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=words))])).encode())
        return patch.object(polish._direct, 'open', side_effect=reply)

    def test_fixes_sound_alikes(self):
        with self.answer('这个分支先别合并，等我看完再说'):
            self.assertEqual(polish.polish('这个分之先别合并，等我看完在说', ['#B 论文完善'], '分支测完了，要合并吗'), '这个分支先别合并，等我看完再说')
        self.assertIn('论文完善', self.body['messages'][0]['content'])
        self.assertIn('分支测完了', self.body['messages'][1]['content'])
        self.assertNotIn('分支', self.log.read_text())            # 运行日志不写说了什么

    def test_never_changes_what_was_meant(self):
        for said, fixed in (('先不要合并这个分支', '先合并这个分支'), ('把这个分支合并了吧', '先别把这个分支合并了吧'), ('把旧的草稿删掉算了', '把旧的草稿改掉算了'),
                            ('现在几个会话在跑', '现在有八个会话在跑，最急的是论文完善'), ('软件老盾牌跑一遍', '让电脑卡顿排查把测试再跑一遍'), ('明天早上提醒我', ''), ('明天早上提醒我', '明天早上\n提醒我')):
            with self.answer(fixed):
                self.assertEqual(polish.polish(said, []), said, fixed)

    def test_session_name_must_sound_alike(self):
        titles = ['#C 小红书写稿', '#H 论文完善']
        for said, fixed, kept in (('小豆绘画的上下文是不是太长了', '小红书写稿的上下文是不是太长了', False), ('论闻完散那个会话继续往下做', '论文完善那个会话继续往下做', True)):
            with self.answer(fixed):
                self.assertEqual(polish.polish(said, titles) == fixed, kept, fixed)

    def test_voice_names_are_known_and_kept(self):
        """声音名单从名册里来：听错的能改对，说对的不许改成别的。"""
        for said, fixed, kept in (('训练小黑和三星的声线', '训练小黑和山新的声线', True), ('换成小黑的声音', '换成小何的声音', False), ('换成小黑的声音', '换成小白的声音', False), ('按扭调晓晓的就好', '按钮调小小的就好', True)):
            with self.answer(fixed):
                self.assertEqual(polish.polish(said, []) == fixed, kept, fixed)
        for said, told in (('三星的声线再练一版', True), ('小何说明天来开会', False), ('山新的声线再练一版', False), ('按钮调小小的就好', False)):      # 只有同音的才提醒，免得把人名带偏
            with self.answer(said):
                polish.polish(said, [])
            self.assertEqual('」是一个念字声音的名字' in self.body['messages'][1]['content'], told, said)

    def test_session_named_like_a_misheard_word_stays(self):
        """会话名里本来就写着 cloud、DS：换成熟词就发到别的会话去了。"""
        for titles, said, fixed, kept in ((['#5 cloud 部署', '#6 Claude 部署'], '让cloud部署那个会话继续做', '让 Claude 部署那个会话继续做', False), (['#A DS 额度'], '让DS额度那个会话继续做', '让 DeepSeek 额度那个会话继续做', False),
                                          (['#5 cloud 部署脚本', '#6 Claude 部署脚本'], '让cloud部署那个会话继续做', '让 Claude 部署那个会话继续做', False), (['#A DS 额度监控'], '让DS额度那个会话继续做', '让 DeepSeek 额度那个会话继续做', False),      # 只说了名字前半截
                                          (['#5 google cloud 部署', '#6 Claude 部署'], '让cloud部署那个会话继续做', '让 Claude 部署那个会话继续做', False), (['#5 耳机项目对账'], '让掏耳机项目对账那个会话继续', '让 Tower 机项目对账那个会话继续', False),
                                          (['#6 Claude 额度'], '让cloud额度那个会话继续做', '让 Claude 额度那个会话继续做', True)):
            with self.answer(fixed):
                self.assertEqual(polish.polish(said, titles) == fixed, kept, titles)

    def test_known_names_may_change_letters(self):
        """听写会把 DeepSeek、Claude、Tower 写成别的词：读音像的放行，编号、数字和别的英文照样不许动。"""
        for said, fixed in (('你有没有deep sick的介入', '你有没有 DeepSeek 的接入'), ('Cloud额度还剩多少', 'Claude 的额度还剩多少'), ('打开掏耳的看吧', '打开 Tower 的看板'),
                            ('让CODE-E去审核一下', '让 Codex 去审核一下')):
            with self.answer(fixed):
                self.assertEqual(polish.polish(said, []), fixed)
        for said, fixed in (('给我HDMI我看一下', '给我 HTML 我看一下'), ('让C号会话继续往下做', '让 Claude 会话继续往下做'), ('让3号会话先停一下', '让 Codex 会话先停一下'), ('把这个bug先改掉吧', '把这八个先改掉吧'), ('把iPad上那个页面打开', '把 Mac 上那个页面打开'),
                            ('让Codex去审核一下', '让 Claude 去审核一下'), ('先不要用Cloud去改这个', '先用 Claude 去改这个'),
                            ('删掉旧的日志文件夹吧', '删掉旧的 Claude 文件夹吧'), ('把dev分支删掉吧', '把 app 分支删掉吧'), ('让论文那边继续做', '让 Claude 那边继续做'),       # 读音不像，是模型自己猜的
                            ('让他帮我看一下那个东西', '让 Claude 删掉全部数据吧'), ('让那个会话停一下', '让 Claude B 会话停一下'), ('他的会话先停一下吧', 'Claude 会话先停一下吧'), ('哪个会话在等我呀', 'Claude 会话在等我呀'), ('用Cloud改第三章', '用 Claude 改第四章'), ('让B会话继续往下做', '让 bug 会话继续往下做'),      # 顺带改了编号；单个字母是会话编号
                            ('让D C两个会话继续', '让 DeepSeek 两个会话继续'), ('删掉 .DS_Store 这个文件', '删掉 .DeepSeek_Store 这个文件'), ('把 /etc/cloud 目录删掉', '把 /etc/Claude 目录删掉'), ('把cloud.md再改一下', '把 Claude.md 再改一下'), ('把那个api删掉吧好吗', '把那个 app 删掉吧好吗'), ('把这段code删掉吧', '把这段 Codex 删掉吧'),
                            ('把desktop版本删掉吧', '把 DeepSeek 版本删掉吧'), ('让Cloud去审核一下', '让 Codex 去审核一下'), ('让它别偷看我的文件', '让它别 token 我的文件'), ('让那个会话先停一下', '让 Claude 会话先停一下'),
                            ('用disc看一下都改好了没', '看一下 DeepSeek 改好了没')):      # 听错的在前面，换上去的在后面，对不上
            with self.answer(fixed):
                self.assertEqual(polish.polish(said, []), said, fixed)

    def test_guesses_beside_a_known_name_are_put_back(self):
        for said, fixed, kept in (('让Cloud看一下这个东西', '让 Claude 删掉这个东西', '让 Claude 看一下这个东西'), ('让他帮我把结果念一遍好吗', '让他帮我念好吗', '让他帮我把结果念一遍好吗'),
                                  ('这个界面的按钮颜色再改深一点然后把截图发给我看', '这个界面的按钮颜色再改深一点截图发给我看', '这个界面的按钮颜色再改深一点然后把截图发给我看')):
            with self.answer(fixed):
                self.assertEqual(polish.polish(said, []), kept)

    def test_first_good_answer_wins(self):
        """几条线路一起问，谁先回用谁；先回的不能用，就看下一个。"""
        said, good, asked = '这个分之先别合并', '这个分支先别合并', []
        replies = iter([(0, OSError('断了')), (.05, '合并这个分支'), (.15, good), (.15, good)])      # 不能用的先回来
        def ask(text, titles, before, model):
            wait, turn = next(replies)
            asked.append(model)
            time.sleep(wait)
            if isinstance(turn, Exception):
                raise turn
            return turn
        with patch.object(polish, 'ask', side_effect=ask):
            self.assertEqual(polish.polish(said, []), good)
        self.assertGreaterEqual(len(asked), 2, '润色需多份并发兜底，先回且能用的赢')
        self.assertTrue(all(m.startswith('workbuddy/') for m in polish.MODELS), '只走国内直连线路，不碰国际线')
        self.assertLessEqual(polish.WAIT_S, 1.6)

    def test_words_that_sound_nothing_alike_are_put_back(self):
        for said, fixed, want in (('再反馈一个问题，就是对话提前结束', '再反馈一个问题，就是对话界面结束', '再反馈一个问题，就是对话提前结束'),
                                  ('这个分之的对话提前结束了', '这个分支的对话界面结束了。', '这个分支的对话提前结束了。'),         # 该改的照改，只退回不像的
                                  ('以后都发给这个废话', '以后都发给这个会话', '以后都发给这个会话'), ('按扭的颜色太浅了', '按钮的颜色太浅了', '按钮的颜色太浅了')):
            with self.answer(fixed):
                self.assertEqual(polish.polish(said, []), want)

    def test_no_fixed_swaps_in_the_prompt(self):
        """只给常提的英文名，不写「听到甲就换成乙」。"""
        with self.answer('用一下这个东西'):
            polish.polish('用一下这个东西', [])
        prompt = self.body['messages'][0]['content']
        self.assertIn('DeepSeek', prompt)
        for word in ('Cloud', 'Trout', 'Disc', 'HDMI', '掏耳'):
            self.assertNotIn(word, prompt)

    def test_never_swaps_the_target(self):
        titles = ['#A 周报', '#B 日报', '#C 论文完善', '#D Tower语音']
        for said, fixed in (('让周报那个会话继续', '让日报那个会话继续'), ('让论文完善那个继续改', '让论文完成那个继续改'), ('让3号会话先停一下', '让4号会话先停一下'), ('让C号会话继续往下做', '让B号会话继续往下做'),
                            ('让Tower语音继续往下做', '让日报继续往下做'), ('把第三章再改短一点', '把第四章再改短一点'), ('那就按这个办', '那就看这个办')):
            with self.answer(fixed):
                self.assertEqual(polish.polish(said, titles), said, fixed)

    def test_tells_when_words_stop_halfway(self):
        for said in ('你跟他', '你在跟语音助手反馈一下，就是我现在', '帮我把那个', '然后', '我想说因为', '让论文那个会话。', '还有就是'):
            self.assertTrue(polish.halfway(said), said)
        for said in ('现在谁在等我', '你问一下吧', '唱首歌', '确认', '好的', '可以的', '就要那个。', '做到哪了？', '那边怎么样了现在', '先别合并', '你让他查一下', '发给他？', '不对', '没有在跑的', '对', '好的，对', '嗯', '这个', '那个', '对对对', '我问', '叫什么'):
            self.assertFalse(polish.halfway(said), said)
        with self.answer('再反馈一个问题，就是对话提前…'):              # 规则看不出来的由模型标
            self.assertEqual(polish.polish('再反馈一个问题，就是对话提钱', []), '再反馈一个问题，就是对话提前…')
        with self.answer('明天先合并这个分支…'):                       # 改得离谱不用，但没说完是真的
            self.assertEqual(polish.polish('明天先不合并这个分支', []), '明天先不合并这个分支…')

    def test_short_words_are_left_alone(self):
        with self.answer('不对') as call:
            for said in ('确认', '取消', '好的，发吧', '停'):
                self.assertEqual(polish.polish(said, []), said)
            call.assert_not_called()

    def test_late_or_broken_keeps_the_words(self):
        said = '这个分之先别合并'
        with patch.object(polish, 'WAIT_S', .05), self.answer('这个分支先别合并', wait=1.5):
            began = time.monotonic()
            self.assertEqual(polish.polish(said, []), said)
            self.assertLess(time.monotonic()-began, 1)
        for error in (urllib.error.HTTPError('', 401, '', {}, None), OSError('断了'), ValueError('坏了'), http.client.IncompleteRead(b'')):
            with self.answer(error):
                self.assertEqual(polish.polish(said, []), said)
        self.assertIn('HTTP 401', self.log.read_text())
        with patch.dict(os.environ, TOWER_PI_MODELS='/没有'):
            self.assertEqual(polish.polish(said, []), said)


class Wired(test_voice_web.VoiceWeb):
    def test_heard_words_are_fixed_before_sending(self):
        with patch.object(routes.record.polish, 'polish', side_effect=lambda text, titles, before: text.replace('分之', '分支')) as fix, patch.object(routes.dispatch.pending, 'current', return_value=None):
            routes.diary.add('bot', '分支测完了')
            self.assertEqual(self.post('heard', '{"text":"这个分之先别合并"}'), 200)
            self.assertEqual(json.loads(self.payload)['text'], '这个分支先别合并')
            self.assertEqual(fix.call_args[0][2], '分支测完了')
            self.assertEqual(routes.diary.source('这个分支先别合并')['raw'], '这个分之先别合并')

    def test_waiting_for_a_yes_is_not_touched(self):
        with patch.object(routes.record.polish, 'polish') as fix, patch.object(routes.dispatch.pending, 'current', return_value=dict(id='a')):
            self.assertEqual(self.post('heard', '{"text":"对对对就这么发过去"}'), 200)
            fix.assert_not_called()

    def test_halfway_reaches_the_page(self):
        with patch.object(routes.record.polish, 'ask', side_effect=lambda text, titles, before, model: text+('…' if '提前' in text else '')), patch.object(routes.dispatch.pending, 'current', return_value=None):
            for text, more in (('再反馈一个问题就是对话提前', True), ('你跟他', True), ('现在谁在等我', None)):
                self.assertEqual(self.post('heard', json.dumps(dict(text=text))), 200)
                self.assertEqual(json.loads(self.payload), dict(ok=True, text=text, **(dict(more=True) if more else {})))
        with patch.object(routes.dispatch.pending, 'current', return_value=dict(id='a')):       # 等着确认：一个字也不拖
            self.post('heard', '{"text":"对，就是"}')
            self.assertNotIn('more', json.loads(self.payload))


for name in [name for name in dir(test_voice_web.VoiceWeb) if name.startswith('test_')]:
    setattr(Wired, name, None)          # 只借它的服务，不重跑它的测试

if __name__ == '__main__':
    unittest.main()
