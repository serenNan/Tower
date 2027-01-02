import unittest
from unittest.mock import patch

from tower_plugins.voice.talk import voice_names as names

TITLES = ['论文完善', '微信小程序开发', '#A 管家界面完善', 'agy 接入 magpie 多账号切换', 'Tower 整体界面完善', 'Tailscale 慢排查',
          '内置浏览器控制完善', '电脑桌面通知', '电脑卡顿排查', '等会话回答时可以干什么', '研究回访短信小程序需求', '个人总管', 'wgw', '自动会话回复', '停放会话回复提醒']


@unittest.skipUnless(names.pinyin('论') == 'lun', '只有 macOS 自带转拼音')
class Names(unittest.TestCase):
    def test_same_sound(self):
        for heard, meant in {'管家见面完善继续': '管家界面完善继续', '论文晚上那个做到哪了': '论文完善那个做到哪了',
                             '让微信小城序开发继续': '让微信小程序开发继续', '电脑卡盾排查有结果吗': '电脑卡顿排查有结果吗'}.items():
            self.assertEqual(names.fix(heard, TITLES), meant)

    def test_ordinary_words_stay(self):
        for text in ['让微信小程序开始往下做', '现在有哪些会话在等我', '好的就按你说的办', '帮我看看今天晚上的论文', '电脑有点卡', '界面太丑了改一下',
                     '取消吧先别发', '管家那个先停一下', '等会儿回答我', '嗯', '', 'ok 继续', '个人的事先放放', '把通知关掉', '小程序需求再研究一下',
                     '自动排序那个会话恢复一下', 'Cloud会话会恢复吗', '控制浏览器功能呢', '研究会什么时候开', '最好是可以录视频给我看看']:
            self.assertEqual(names.fix(text, TITLES), text)

    def test_never_swaps_one_name_for_another(self):
        for titles in (['数据导入工具', '数据导出工具', '文件输出工具'], ['文件输出工具', '数据导出工具', '数据导入工具']):
            for text in ('让数据导入工具继续', '让数据导出工具继续', '文件删除工具继续', '数据导航工具继续'):
                self.assertEqual(names.fix(text, titles), text)
        for titles in (['管家见面', '管家界面完善'], ['管家界面完善', '管家见面']):
            self.assertEqual(names.fix('管家见面完善一下', titles), '管家见面完善一下')      # 真有这个名字就不动
        for titles in (['AI 账号管理', '帐号管理优化'], ['帐号管理优化', '#C AI 账号管理']):
            self.assertEqual(names.fix('让AI 账号管理优化一下', titles), '让AI 账号管理优化一下')    # 中英混着的整名也一样
        twins = ['周报整理', '州报整理']
        for titles in (twins, twins[::-1]):
            self.assertEqual(names.fix('洲报整理继续', titles), '洲报整理继续')              # 两个都像：不替用户挑
            self.assertEqual(names.fix('州报整理继续', titles), '州报整理继续')

    def test_no_word_is_swapped_by_a_fixed_table(self):
        """「那如果我就是要 Office 呢」：听错的词看前后文判断，代码里不见词就换。"""
        for text in ['以为是DC', '用deep sick来润色', '把超人那个分支合并', '打开掏耳的看板', 'Trout的额度还剩多少', '让CODE-E去审核', '发到Tegra那边', '打开论文那个废话', '切到那个非法']:
            self.assertEqual(names.fix(text, TITLES), text)

    def test_only_words_that_sound_like_it(self):
        """模型说要换成英文名：读音像、单独一个词、不是删东西的话才认。"""
        def spot(name, text, titles=()):
            at = names.misheard(name, text, names._tokens(text), titles)
            return at and text[slice(*at)]
        for name, text, want in (('DeepSeek', '用deep sick来润色', 'deep sick'), ('Claude', 'Cloud的额度', 'Cloud'), ('Tower', '打开掏耳的看板', '掏耳'), ('Telegram', 'Tegra那边怎么样', 'Tegra')):
            self.assertEqual(spot(name, text), want)
        for name, text in (('Claude', '用Trout看看'), ('Claude', '看看cloud.md'), ('Claude', '看看/etc/cloud目录'), ('DeepSeek', '让DC两个会话继续'), ('Claude', '把cloud目录删掉'), ('Office', '打开offices')):
            self.assertIsNone(spot(name, text), text)
        self.assertIsNone(spot('Claude', '让cloud那个继续', ['#5 google cloud 迁移']))

    def test_find(self):
        for query, title in {'论文': '论文完善', '管家见面': '#A 管家界面完善', 'tower界面': 'Tower 整体界面完善', 'AGY多账号': 'agy 接入 magpie 多账号切换'}.items():
            self.assertEqual([name for name in TITLES if name in names.find(query, TITLES)], [title])
        self.assertEqual(len(names.find('电脑', TITLES)), 2)       # 不唯一就都给，由调用方反问
        for query in ('不存在的', '界完', ' ', ''):                  # 太短的漏字不猜
            self.assertEqual(names.find(query, TITLES), [])

    def test_without_pinyin(self):
        names.sound.cache_clear()
        self.addCleanup(names.sound.cache_clear)
        with patch.object(names, 'pinyin', side_effect=lambda char: char):
            self.assertEqual(names.fix('论文晚上', TITLES), '论文晚上')
            self.assertEqual(names.find('论文', TITLES), ['论文完善'])
