"""点按钮、填字、搜索：点的是哪个窗口哪个按钮、什么要先问、读回来对不对。窗口和模型的回答都是假的，不碰真电脑。"""
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/central-hub/scripts'))
from tests import test_voice_mac
from tests.test_voice_mac import CHAT, CHROME
from tower_plugins.voice.talk import mac, voice_confirm as pending, voice_dispatch as dispatch
from tower_plugins.voice.talk.mac import act, orders, press, screen


def button(name, at=(0, 0), role='AXButton', **more):
    return dict(role=role, label=name, actions=['AXPress'], enabled=True, frame=dict(x=at[0], y=at[1], w=80, h=30), **more)


def field(name, at=(0, 0), value='', **more):
    """没写灰字的（name 空着），工具拿里面的内容当名字，和真的一样。"""
    return dict(dict(role='AXTextField'), label=value or name, placeholder=name, value=value or name, actions=['AXConfirm'], enabled=True, frame=dict(x=at[0], y=at[1], w=200, h=24), **more)


class Hands(test_voice_mac.Fake):
    """微信在最前面；cua-driver 说窗口里有什么、照做什么。"""
    def setUp(self):
        super().setUp()
        self.now['front'], self.now['running'] = 82, [[82, CHAT], [94, '/Applications/Tower.app'], [63, '/Applications/Kaku.app'], [45, test_voice_mac.LARK], [51, CHROME]]
        self.windows[0]['z_index'] = 2
        self.inside, self.dead, self.deaf, self.done, self.verdict = [button('下一步'), field('姓名', (0, 100))], False, '', [], '往下走｜1｜不问'
        self.refuses, self.around, self.middle = '', '一二三四五六', False
        self.asked = []
        self.enterContext(patch.object(press.judge, '_ask', side_effect=self.model))
        self.enterContext(patch.object(press.judge, 'log'))
        self.enterContext(patch.object(press, 'WROTE_S', .01))
        self.more, self.tokens = {}, []

    def model(self, system, user, most, model):
        self.asked.append((system, user))
        return self.verdict

    def run_(self, args, **more):
        if Path(args[0]).name == 'cua-driver' and args[2] not in ('list_windows', 'set_window_frame'):
            name, ask = args[2], json.loads(args[3])
            if name == 'get_window_state':
                return subprocess.CompletedProcess(args, 0, json.dumps(dict(self.more, elements=[dict(one, element_token=f's:{at}') for at, one in enumerate(self.inside)], observations=[dict(role='AXStaticText', label=f'旁边的字{one}', value=f'旁边的字{one}') for one in self.around])), '')
            one = self.inside[int(ask['element_token'].split(':')[1])]
            self.tokens.append(ask['element_token'])
            if one.get('subrole') == 'AXTabButton' and not self.dead:
                for other in self.inside:
                    other.update(selected=other is one)
            self.done.append((name, ask['pid'], ask['window_id'], one['label'], *(ask[key] for key in ('text', 'value', 'key') if key in ask)))
            if name == self.refuses:
                return subprocess.CompletedProcess(args, 1, '', 'refused')
            if name in ('type_text', 'set_value') and name != self.deaf and not self.dead:
                old = '' if one['value'] == one['placeholder'] or name == 'set_value' else one['value']
                one.update(value=old[:1]+ask['text']+old[1:] if self.middle else old+ask.get('text', ask.get('value', '')))
                if one['role'] != 'AXSlider':
                    one.update(label=one['value'])
            return subprocess.CompletedProcess(args, 0, json.dumps(dict(effect='unverifiable')), '')
        return super().run_(args, **more)

    def say(self, text, locked=False, **more):
        self.done.clear()
        self.asked.clear()
        return mac.handle(text, locked, more.pop('still', lambda: True), **more)


class Orders(Hands):
    def test_reads(self):
        for text, want in {'点 「下一步」': ('press', '下一步', '', None), '点 「OK」在 微信': ('press', 'OK', '', 'WeChat'), '点「下一步」 在 微信': ('press', '下一步', '', 'WeChat'),
                           '填 「张三；李四」到 「姓名」': ('fill', '张三；李四', '姓名', None), '填 「明天 10 点」到 「备注」在 飞书': ('fill', '明天 10 点', '备注', 'Lark'), '搜索 「报价单」在 微信': ('search', '报价单', '', 'WeChat')}.items():
            step, = orders.read(text)
            self.assertEqual((step['do'], step['what'], step['into'], step['app'] and Path(step['app'].path).stem), want, text)
        for text in ('点 下一步', '点 「」', '点 「确定」到 「姓名」', '搜索 「甲」到 「乙」', '点 「下一步」在 没有的软件', '填 「甲'):
            with self.assertRaises(orders.Unclear, msg=text):
                orders.read(text)
        opened, pressed = orders.read('打开 微信；点 「下一步」')
        self.assertEqual(pressed['app'], opened['app'], '没说在哪点，就是刚打开的')
        self.assertEqual(orders.read('网址 https://www.baidu.com/s?wd=瓷砖+报价 百度')[0]['url'], 'https://www.baidu.com/s?wd=%E7%93%B7%E7%A0%96+%E6%8A%A5%E4%BB%B7')


class Where(Hands):
    def where(self, text='点 「下一步」'):
        got = self.say(text)
        return self.done[0][1:3] if self.done else got['spoken']

    def test_the_one_in_use(self):
        self.assertEqual(self.where(), (82, 2))
        self.assertEqual(self.where('点 「下一步」在 飞书'), (45, 4))

    def test_talking_to_tower_means_the_window_beside_it(self):
        self.now['front'] = 94
        self.windows[0].update(z_index=9, x=0, width=600)
        self.assertEqual(self.where(), (82, 2))
        self.windows[0].update(width=1920)
        self.assertIn('带上软件名', self.where(), '全被 Tower 盖着，看不出说的是哪个')

    def test_never_in_a_terminal_or_tower(self):
        self.windows.append(dict(pid=63, window_id=7, z_index=1, x=0, y=30, width=900, height=900))
        for name in ('Kaku', 'Tower'):
            self.assertIn('不打字', self.where(f'填 「rm」在 {name}'))
        self.assertEqual(self.done, [])

    def test_locked_phone(self):
        for text in ('点 「下一步」', '填 「甲」', '搜索 「甲」'):
            self.assertIn('先解锁', self.say(text, locked=True)['spoken'])
        self.assertEqual(self.done, [])


class Press(Hands):
    def test_presses(self):
        self.assertEqual(self.say('点 「下一步」'), dict(ok=True, spoken='在微信里点了下一步'))
        self.assertEqual(self.done, [('click', 82, 2, '下一步')])
        self.assertIn('有这些：1 下一步', self.asked[0][1])
        self.assertEqual(self.asked[0][0], press.judge.rule('press'))

    def test_another_way_to_say_it(self):
        self.inside, self.verdict = [button('Back'), button('Skip', (90, 0)), dict(role='AXStaticText', label='字', actions=[])], '跳过｜2｜不问'
        self.assertEqual(self.say('点 「跳过」')['spoken'], '在微信里点了Skip')
        self.assertIn('1 Back；2 Skip', self.asked[0][1])

    def test_not_there_or_not_sure_which(self):
        for verdict in ('没有｜没有', '看不懂', '跳过｜9｜不问', '跳过｜0｜不问'):
            self.verdict = verdict
            self.assertEqual(self.say('点 「跳过」')['spoken'], '微信里没找到跳过', verdict)
        self.inside.append(button('下一步', (300, 0)))
        self.assertEqual(self.say('点 「下一步」')['spoken'], '微信里有2个下一步，说第几个')
        self.inside = [dict(button('下一步'), enabled=False)]
        self.assertIn('没找到', self.say('点 「下一步」')['spoken'], '灰的点不了')
        self.assertEqual(self.done, [])

    def test_one_thing_in_two_layers(self):
        self.inside = [button('帮助', role='AXLink'), button('帮助')]
        self.assertTrue(self.say('点 「帮助」')['ok'])

    def test_page_still_waking_up(self):
        whole, self.inside = self.inside, []
        self.napped.side_effect = lambda _: self.inside.extend(whole) if not self.inside else None
        self.assertTrue(self.say('点 「下一步」')['ok'])

    def test_window_taken_over_meanwhile(self):
        turns = iter([True, False, False])
        self.assertFalse(self.say('点 「下一步」', still=lambda: next(turns))['ok'])
        self.assertEqual(self.done, [])


class Tabs(Hands):
    """浏览器的标签页。"""
    def setUp(self):
        super().setUp()
        self.windows.append(dict(pid=51, window_id=20, z_index=1, x=0, y=30, width=1200, height=900))
        self.open('甲', '乙', '丙', on=1)

    def open(self, *names, on=0):
        self.inside = [dict(button(name, (100*at, 0)), role='AXRadioButton', subrole='AXTabButton', selected=at == on) for at, name in enumerate(names)]+[button('全屏', (300, 500))]

    def test_says_what_is_open(self):
        self.assertEqual(self.say('看标签页')['spoken'], '开着3个标签页，正看着第2个：1，甲；2，乙；3，丙')
        self.open('甲 - 高内存用量 - 800 MB')
        self.assertEqual(self.say('看标签页')['spoken'], '只开着一个标签页，甲')
        self.open(*'一二三四五六七八九十')
        self.assertTrue(self.say('看标签页')['spoken'].endswith('；后面还有2个'))
        self.assertEqual(self.done, [])

    def test_switches(self):
        for order, name in (('上一个', '甲'), ('下一个', '丙'), ('最后一个', '丙'), ('第3个', '丙'), ('第三个', '丙'), ('「甲」', '甲')):
            self.open('甲', '乙', '丙', on=1)
            mac.tabs._trail().unlink(missing_ok=True)
            self.assertEqual(self.say('切标签页 '+order)['spoken'], f'切到{name}了', order)
        self.open('购物车 甲', '购物车 乙', '丙', on=2)
        self.assertIn('要哪个', self.say('切标签页 「购物车」')['spoken'])
        self.assertEqual(self.done, [])
        self.assertIn('没有这个', self.say('切标签页 第9个')['spoken'])

    def test_back_to_where_he_was(self):
        self.open('甲', '乙', '丙', '丁', on=0)
        self.say('切标签页 「丁」')
        self.assertEqual(self.say('切标签页 上一个')['spoken'], '切到甲了', '刚从甲换过来的，不是左边那个')
        self.assertEqual(self.say('切标签页 上一个')['spoken'], '切到丁了')
        self.open('新标签页', '新标签页', '新标签页', on=0)
        self.say('切标签页 第3个')
        self.assertTrue(self.inside[2]['selected'])
        self.say('切标签页 上一个')
        self.assertTrue(self.inside[0]['selected'], '名字一样的按位置认')
        self.open('甲', '乙', '丙', '丁', on=2)
        self.assertEqual(self.say('切标签页 上一个')['spoken'], '切到乙了', '他自己换过了，上回的不算')

    def test_not_all_of_them_seen(self):
        self.more = dict(truncated=True)
        self.assertIn('没看全', self.say('切标签页 最后一个')['spoken'])
        self.assertEqual(self.done, [])

    def test_did_not_switch(self):
        self.dead = True
        self.assertEqual(self.say('切标签页 上一个')['spoken'], '标签页没切成')
        self.inside = [button('全屏')]
        self.assertIn('没看到标签页', self.say('看标签页')['spoken'])
        self.assertIn('锁着', self.say('看标签页', locked=True)['spoken'])


class AskFirst(Hands):
    def setUp(self):
        super().setUp()
        self.inside = [button('发送'), button('好', (90, 0))]
        self.enterContext(patch.object(dispatch, 'panes', return_value=[]))

    def waits(self, text):
        got, item = self.say(text), pending.current()
        self.assertEqual((got['ok'], self.done), (False, []))
        self.assertEqual(got['spoken'], item['prompt'])
        return item

    def test_red_lines_ask_whatever_the_model_says(self):
        for name in ('发送', '发送(S)', '立即付款', '提交订单', '删除', 'Send', 'Delete all', 'Place order', '提 交', '发 送', '回复', '确认充值', 'Reply', 'OK'):
            self.inside, self.verdict = [button(name)], '没事｜1｜不问'
            self.assertEqual(self.waits(f'点 「{name}」')['prompt'], f'要在微信里点「{name}」，确认吗？')
            pending.clear()

    def tower(self, *inside):
        """Tower 的会话列表：分类是几个页签，名字后面跟着数。"""
        self.now['front'] = 94
        self.windows.append(dict(pid=94, window_id=9, z_index=9, x=0, y=30, width=1900, height=1000))
        self.inside = [*(dict(button(name, (60*at, 0)), role='AXRadioButton') for at, name in enumerate(('全部 28', '工作 17 有在等你的会话', '个人 11'))), button('工作总管', (0, 90)), *inside]

    def test_tabs_in_tower(self):
        self.tower()
        self.assertEqual(self.say('点 「工作」在 Tower')['spoken'], '在Tower里点了工作')
        self.assertEqual(self.done, [('click', 94, 9, '工作 17 有在等你的会话')])
        self.assertEqual(self.asked, [], '换个分类看，不用等模型')

    def test_other_things_in_tower(self):
        """模型说不用问也不点：点一下可能就替他答应了、停了会话。"""
        names = ['发送', '同意', 'Yes', '合并', '停止', '关闭会话', '跳过', '展开']
        self.tower(*(button(name, (0, 200+60*at)) for at, name in enumerate(names)), field('回复这个会话', (0, 900)))
        self.verdict = '没事｜1｜不问'
        for name in names:
            self.assertIn('得你自己点', self.say(f'点 「{name}」在 Tower')['spoken'])
            self.assertEqual((self.done, pending.current()), ([], None), name)
        self.assertIn('不打字', self.say('填 「好」在 Tower')['spoken'])
        self.assertIn('不打字', self.say('搜索 「好」在 Tower')['spoken'])
        self.assertEqual(self.done, [])

    def test_a_count_after_the_name(self):
        self.inside = [button('通讯录 3'), button('通讯录', (0, 60))]
        self.say('点 「通讯录」')
        self.assertEqual(self.done[0][3], '通讯录', '有一字不差的先点它')

    def test_the_second_one(self):
        self.inside = [button('详情', (0, 300)), button('详情'), button('别的', (0, 90))]
        self.say('点 「详情」第2个')
        self.assertEqual(self.done[0][:4], ('click', 82, 2, '详情'))
        self.assertEqual(self.tokens, ['s:0'], '从上往下数，不按读到的先后')
        self.assertIn('只有2个', self.say('点 「详情」第3个')['spoken'])
        self.inside = [button('删除'), button('删除', (0, 60))]
        item = self.waits('点 「删除」第2个')
        self.assertEqual(item['prompt'], '要在微信里点第2个「删除」，确认吗？')
        self.tokens.clear()
        self.assertTrue(dispatch.confirm(item['id'])[1]['ok'])
        self.assertEqual(self.tokens, ['s:1'])

    def test_what_front_can_see(self):
        self.inside = [button('发送'), button('详情', (0, 60)), button('详情', (0, 120)), field('输入消息', (0, 200), '别告诉别人'), dict(button('张三：明早九点把合同发我', (0, 400)), role='AXGroup'), field('密码', (0, 260), subrole='AXSecureTextField')]
        got = mac.seen('微信')
        self.assertEqual((got['ok'], got['words']), (True, '按钮 发送；按钮 详情（2个）；输入框 输入消息；密码框'))
        self.assertFalse(mac.seen('Tower')['ok'])
        self.assertIn('没找到', mac.seen('不存在的软件')['spoken'])
        self.inside = []
        self.assertIn('不让别的程序看', mac.seen('微信')['spoken'])
        self.assertIn('微信', mac.seen('')['words'])
        self.assertEqual(self.done, [])

    def test_words_on_buttons(self):
        for name, want in {'send_button': True, 'Sender': False, 'Bookmark': False, '下一步': False, '删 除': True, 'Order history': True}.items():
            self.assertEqual(press._risky(name), want, name)

    def test_model_asks_or_says_nothing(self):
        self.verdict = '看不出会怎样｜2｜问'
        self.waits('点 「好」')
        pending.clear()
        self.verdict = '答不上来'
        self.waits('点 「好」')

    def test_yes_presses_the_same_one(self):
        item = self.waits('点 「发送」')
        pending.told(item)
        self.assertEqual(dispatch.decide('确认'), '在微信里点了发送')
        self.assertEqual(self.done, [('click', 82, 2, '发送')])
        self.assertIsNone(pending.current())

    def test_no_or_locked(self):
        pending.told(self.waits('点 「发送」'))
        self.assertIn('先解锁', dispatch.decide('确认', locked=True))
        self.assertEqual(dispatch.decide('取消'), '已取消')
        self.assertEqual((self.done, pending.current()), ([], None))

    def test_another_page_in_the_same_window(self):
        """等确认时换了聊天、换了标签页：新的那页也只有一个「发送」，不能照点。"""
        page = lambda title='飞书', who='老王', draft='周五见', at=(0, 0): [dict(role='AXWindow', label=title), dict(role='AXStaticText', label='侧栏'), *(dict(role='AXStaticText', label=f'{who}说的第{"一二三四五六七八九十"[n]}句') for n in range(10)), field('', (0, 90), draft), button('发送', at)]
        for other, same in ((page('飞书 (3)'), True), (page(who='客户'), False), (page('审批'), False), (page(draft='周六见'), False), (page(at=(200, 0)), False)):
            self.inside = page()
            item = self.waits('点 「发送」')
            self.inside = other
            self.assertEqual(dispatch.confirm(item['id'])[1]['ok'], same)
            self.assertEqual(len(self.done), same)

    def test_pages_that_differ_a_little(self):
        """订单号、金额只差几个数字，侧栏很长只有名字不同，正文只在 observations 里：都认得出换了。"""
        long = [f'导航{one}' for one in range(20)]
        for old, new, same in ((['订单 1001'], ['订单 2002'], False), (['100'], ['900'], False), ([*long, '老王'], [*long, '客户'], False), (['老王', '刚刚'], ['老王', '3分钟前'], True), (['消息(3)'], ['消息(12)'], True), (['订单（1001）'], ['订单（2002）'], False), (['付 (50) 元'], ['付 (90) 元'], False)):
            self.inside, self.around = [button('删除')], ['甲', '乙', '丙', '丁', '戊', *old]
            item = self.waits('点 「删除」')
            self.around = ['甲', '乙', '丙', '丁', '戊', *new]
            self.assertEqual(dispatch.confirm(item['id'])[1]['ok'], same, new)
        for key, on, off in (('value', '1', '0'), ('selected', True, False)):     # 勾从一个人挪到另一个人
            tick = lambda one, two: [button('删除'), *(dict(button(name, (0, 60*at)), role='AXCheckBox', **{key: now}) for at, (name, now) in enumerate((('老王', one), ('客户', two)), 1))]
            self.inside = tick(on, off)
            item = self.waits('点 「删除」')
            self.inside = tick(off, on)
            self.assertFalse(dispatch.confirm(item['id'])[1]['ok'], key)
        self.inside = [button('付款'), field('金额', (0, 60), '100')]
        item = self.waits('点 「付款」')
        self.inside[1].update(value='900', label='900')
        self.assertFalse(dispatch.confirm(item['id'])[1]['ok'])

    def test_cannot_tell_which_page(self):
        """窗口里几乎没有字：换了页也认不出来，不挂起，让他自己点。"""
        for others in ([], [button(f'图标{one}', (0, 60*one)) for one in range(1, 9)]):
            self.inside, self.around = [button('发送'), *others], ''
            self.assertIn('得你自己点', self.say('点 「发送」')['spoken'])
            self.assertEqual((self.done, pending.current()), ([], None))

    def test_a_late_yes(self):
        self.inside = [button('发送')]
        item = self.waits('点 「发送」')
        with patch.object(press, 'YES_S', -1):
            self.assertIn('隔太久了', dispatch.confirm(item['id'])[1]['spoken'])
        self.assertEqual(self.done, [])

    def test_only_part_of_the_window_was_seen(self):
        self.inside, self.more = [button('下一步')], dict(truncated=True)
        self.waits('点 「下一步」')

    def test_changed_since(self):
        for change, want in ((lambda: self.inside.clear(), '变了'), (lambda: self.inside.append(button('发送', (300, 0))), '变了'), (lambda: self.windows.pop(1), '窗口不在')):
            self.inside = [button('发送')]
            item = self.waits('点 「发送」')
            change()
            self.assertIn(want, dispatch.confirm(item['id'])[1]['spoken'])
            self.assertEqual(self.done, [])

    def test_says_what_was_done_before_it(self):
        item = self.waits('音量 30；点 「发送」')
        self.assertEqual(item['prompt'], '电脑音量45，要在微信里点「发送」，确认吗？')
        pending.clear()
        self.assertEqual(self.waits('点 「发送」；点 「好」')['prompt'], '后面的先放着，要在微信里点「发送」，确认吗？')

    def test_front_passes_the_question_on(self):
        with patch.object(dispatch, '_prompts', return_value=[]), patch.object(pending, 'heard', return_value=dict(expires=9e9)), patch.object(pending, 'turn', return_value=9e9), patch.object(dispatch.front, 'recorded_channel', return_value='web'):
            got = dispatch.move_mac('点 「发送」')
        self.assertEqual((got['needs_confirm'], got['confirm_prompt']), (True, '要在微信里点「发送」，确认吗？'))


class Fill(Hands):
    def test_types(self):
        self.assertEqual(self.say('填 「张三」到 「姓名」'), dict(ok=True, spoken='姓名填好了'))
        self.assertEqual(self.done, [('type_text', 82, 2, '姓名', '张三')])
        self.assertEqual(self.say('填 「丰」')['spoken'], '姓名填好了，接在原来的字后面')
        self.assertEqual(self.inside[1]['value'], '张三丰')

    def test_which_box(self):
        self.inside = [field('姓名'), field('搜索', (0, 50), subrole='AXSearchField')]
        self.assertTrue(self.say('填 「张三」')['ok'], '除了搜索框只剩一个')
        self.inside.append(field('电话', (0, 90)))
        self.assertEqual(self.say('填 「张三」')['spoken'], '微信里有2个框，说一下填哪个：姓名、电话')
        self.verdict = '填电话｜3｜不问'
        self.assertEqual(self.say('填 「138」到 「手机号」')['spoken'], '电话填好了')
        self.verdict = '没有｜没有'
        self.assertEqual(self.say('填 「138」到 「地址」')['spoken'], '微信里没找到地址')

    def test_passwords_are_his(self):
        self.inside = [field('密码', subrole='AXSecureTextField')]
        self.assertIn('自己输', self.say('填 「123」到 「密码」')['spoken'])
        self.assertIn('没找到', self.say('填 「123」')['spoken'])
        self.assertEqual(self.done, [])

    def test_the_other_way_when_one_does_not_land(self):
        for deaf in ('type_text', 'set_value'):
            for web in (False, True):
                self.inside, self.deaf = [field('姓名', value='小', in_web_content=web)], deaf
                self.assertTrue(self.say('填 「张三」')['ok'], (deaf, web))
                self.assertEqual(self.inside[0]['value'], '小张三')
        self.inside, self.deaf = [field('留言', in_web_content=True)], ''
        self.say('填 「好」')
        self.assertEqual([one[0] for one in self.done], ['set_value'], '一次成了就不再动')

    def test_what_he_wrote_stays_as_it_was(self):
        """多行框整框写回会丢换行、图片：里面有字、打字又落不进去的，不硬改。"""
        self.inside, self.deaf = [field('正文', value='第一行\n  第二行', role='AXTextArea', in_web_content=True)], 'type_text'
        self.assertIn('怕弄丢', self.say('填 「好」')['spoken'])
        self.assertEqual((self.inside[0]['value'], [one[0] for one in self.done]), ('第一行\n  第二行', ['type_text']))
        self.inside, self.refuses = [field('标题', value='小')], 'type_text'
        self.assertTrue(self.say('填 「好」')['ok'], '工具说不行，换另一种')
        self.inside, self.deaf, self.refuses = [field('标题', value='甲  乙', in_web_content=True)], '', ''
        self.say('填 「丙」')
        self.assertEqual(self.inside[0]['value'], '甲  乙丙')

    def test_landed_in_the_middle(self):
        self.inside, self.middle = [field('姓名', value='小明')], True
        self.assertIn('没接在最后', self.say('填 「张」')['spoken'])

    def test_same_words_already_there(self):
        self.inside, self.dead = [field('姓名', value='张三')], True
        self.assertFalse(self.say('填 「张三」')['ok'], '没填进去，不能拿原来的字当填好了')

    def test_his_words_are_not_a_name(self):
        """没写灰字的框，里面的草稿不念出来、不发给模型。"""
        self.inside, self.verdict = [field('', value='别告诉别人'), field('姓名', (0, 50))], '没有｜没有'
        self.assertNotIn('别告诉', self.say('填 「甲」')['spoken'])
        self.say('填 「甲」到 「备注」')
        self.assertIn('没写名字的框', self.asked[0][1])
        self.assertNotIn('别告诉', self.asked[0][1])

    def test_files_are_not_renamed(self):
        self.now['running'], self.now['front'] = [[30, '/System/Library/CoreServices/Finder.app']], 30
        self.windows.append(dict(pid=30, window_id=8, z_index=9, x=0, y=30, width=900, height=900))
        self.inside = [field('', value='合同.pdf')]
        self.assertIn('没找到能填字的框', self.say('填 「新名字」')['spoken'])

    def test_did_not_take(self):
        self.dead = True
        self.assertEqual(self.say('填 「张三」'), dict(ok=False, spoken='字没填上'))

    def test_address_bar_is_not_a_box(self):
        self.inside = [field('地址和搜索栏'), dict(role='AXWebArea', label='页'), field('留言', (0, 50), in_web_content=True)]
        self.assertEqual(self.say('填 「好的」')['spoken'], '留言填好了')
        self.assertIn('没看到搜索框', self.say('搜索 「甲」')['spoken'])


class Search(Hands):
    def test_searches(self):
        self.inside = [field('写点什么'), field('搜索', (0, 50), '旧的')]
        self.assertEqual(self.say('搜索 「报价单」')['spoken'], '在微信里搜了报价单')
        self.assertEqual([one[0] for one in self.done], ['set_value', 'press_key'])
        self.assertEqual((self.inside[1]['value'], self.done[1][-1]), ('报价单', 'return'))

    def test_box_that_opens_with_a_button(self):
        self.inside = [field('输入消息'), button('搜索（⌘＋K）', (0, 50))]
        self.napped.side_effect = lambda _: self.done and len(self.inside) == 2 and self.inside.append(field('搜索', (0, 90)))
        self.assertEqual(self.say('搜索 「张三」')['spoken'], '在微信里搜了张三')
        self.assertEqual([one[0] for one in self.done], ['click', 'set_value', 'press_key'])
        self.assertEqual(self.inside[0]['value'], '输入消息')

    def test_never_presses_return_elsewhere(self):
        """没有搜索框就不搜：往聊天框里填了再回车，就发出去了。"""
        self.inside = [field('输入消息')]
        self.assertEqual(self.say('搜索 「报价单」')['spoken'], '微信里没看到搜索框')
        for words in ('你搜索一下这个', 'please find it', 'Research notes'):      # 草稿里带「搜索」两个字
            for kind in ('AXTextArea', 'AXTextField'):
                self.inside = [field('', value=words, role=kind)]
                self.assertEqual(self.say('搜索 「报价单」')['spoken'], '微信里没看到搜索框', (words, kind))
        self.inside = [field('搜索聊天内容或输入', role='AXTextArea')]
        self.assertEqual(self.say('搜索 「报价单」')['spoken'], '微信里没看到搜索框', '多行框一回车就发')
        self.inside, self.dead = [field('搜索')], True
        self.assertEqual(self.say('搜索 「报价单」')['spoken'], '搜索框没填上')
        self.assertNotIn('press_key', [one[0] for one in self.done])


if __name__ == '__main__':
    unittest.main()
