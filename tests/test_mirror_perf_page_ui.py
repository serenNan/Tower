"""机器状态面板五页：真浏览器里渲染造的数据，核对换页、筛选、不换位、行内确认、滚动和焦点。"""
import json
import unittest

from tests import test_mirror_nav_perf as perf
from tower_app.features.web.core.ui_theme import TOKENS
from tower_plugins.machine import ui as machine_ui

G, M = 1024 ** 3, 1024 ** 2


def _row(name, memory, days=1, note='', buttons=()):
    return {'id': name, 'name': name, 'memory': memory, 'started': 'DAYS%d' % days, 'note': note,
            'buttons': [{'label': label, 'action': {'action': action, 'bundle': f'/A/{name}.app'}} for label, action in buttons]}


def _prog(key, group, memory, cpu, days, note='', buttons=(), name=None):
    row = {**_row(key, memory, days or 1, note, buttons), 'group': group, 'cpu': cpu, 'name': name or key}
    return row if days else {**row, 'started': None}


BOTH = (('重启', 'app_restart'), ('退出', 'app_quit'))
DATA = {
    'level': 'warning', 'headline': '内存偏紧 · 建议先处理下面 2 项', 'summary': '●内存偏紧 · 交换 80% · 负载 4', 'stale': False,
    'pressure': {'value': 2, 'label': '警告'}, 'load': {'one': 4.2, 'cores': 12}, 'swap': {'used': 8 * G, 'total': 10 * G, 'percent': 80},
    'memory': {'total': 24 * G, 'used': 23 * G, 'compressed': 6 * G}, 'claude': {'count': 24, 'memory': 5 * G},
    'codex': {'count': 6, 'idle': 2, 'memory': G}, 'chronod': {'count': 1, 'memory': 400 * M}, 'last_clean': None,
    'ios_cert': {'label': '剩余 4.0 天', 'status': 'ok'}, 'test_budget': {'used': 1, 'limit': 4, 'reserved': 0}, 'offload': {'state': 'loading'},  # 分担插件装着、还没看到那边
    'alerts': [{'kind': 'pytest_high_n', 'pid': 77, 'level': 'warning', 'memory': G, 'text': 'pytest 高并发 (-n 8) 占 1.0G'}],
    'plan': {
        'fix': [_row('微信', int(1.9 * G), 15, '重启会断开一下，可能要手机确认登录', BOTH[:1]),
                {**_row('文件监视服务', 2 * G, 1, '第一次要在电脑上输密码，以后直接点'), 'buttons': [{'label': '重启', 'action': {'action': 'fseventsd'}, 'wait': '去电脑上输一次密码，一分钟内有效…'}]}],
        'programs': [_prog('微信', 'apps', int(1.9 * G), 3, 15, '重启会断开一下，可能要手机确认登录', BOTH)]
                    + [_prog(f'应用{i}', 'apps', (900 - i * 50) * M, i * 2, 2, '', BOTH) for i in range(9)]
                    + [_prog('会话:claude', 'sessions', 8 * G, 60, None, '30 个', name='Claude 会话'), _prog('会话:x', 'sessions', 2 * G, 93.4, None, '归属 #A 论文', name='脚本 a.py'),
                       _prog('屏幕显示', 'system', G, 40, None), _prog('Tower 后台', 'tower', 900 * M, 12, None)],
        'note': '电脑已经开了 54 天，系统占用只有重启电脑能清掉一部分',
        'totals': {'system': 9 * G, 'sessions': 12 * G, 'apps': 13 * G, 'tower': G}},
}

WIN = {'state': 'on', 'percent': 80, 'test': '', 'memory': {'total': int(15.2 * G), 'used': 11 * G, 'tests': 0, 'voice': int(3.7 * G), 'apps': {
    'rows': [{'name': '语音助手', 'note': '念字和听写的模型', 'count': 4, 'memory': int(3.7 * G)}, {'name': '<b>企业微信</b>', 'note': '', 'count': 26, 'memory': 399 * M, 'close': '关了收不到消息'},
             {'name': 'Steam', 'note': '', 'count': 9, 'memory': 300 * M, 'close': '先请它正常退出'}],
    'small': {'count': 36, 'memory': 190 * M}}}}


HIST = '''function HIST(range){var n=Math.floor(Date.now()/1000),span={"1h":3600,"24h":86400,"7d":604800}[range],pts=[];
for(var i=0;i<=20;i++)if(i<8||i>11)pts.push([n-span+i*span/20,5000+i*250,i===15?2:1]);
return {range:range,start:n-span,end:n,first:n-span,gap:span/12,points:pts,peak:[n-span/4,19456],now:[n,9933],grew:GREW,grew_since:n-span,grew_until:range==="7d"?n-7200:n}};'''


@unittest.skipUnless(perf.NODE, '需要 node')
class PerfPageTest(unittest.TestCase):
    def run_page(self, actions, data=DATA, viewport=None, start='home', grew=(['会话', 3174], ['<b>x</b>', 812])):
        body = json.dumps(data, ensure_ascii=False)
        fixture = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + TOKENS + perf.nav.CSS + machine_ui.CSS
                   + '</style><body class="tn-pad" data-csrf="tok"><script>window.sent=[];window.asked=[];window.polls=0;window.reply={ok:true,message:"微信 1.9G → 600M（刚启动，用着会涨一些）"};' + HIST.replace('GREW', json.dumps(grew, ensure_ascii=False)) + 'window.DATA=' + body + ';'
                   'window.fetch=function(u,o){if(o&&o.method==="POST"){sent.push([JSON.parse(o.body),o.headers["X-Board-Token"]]);var r=window.reply;'
                   'return (window.gate||Promise.resolve()).then(function(){return new Response(JSON.stringify(r),{status:r.ok?200:409})})}'
                   'var h=/history\\.json\\?range=(\\w+)/.exec(u);if(h){asked.push(h[1]);return Promise.resolve(new Response(JSON.stringify(HIST(h[1])),{status:200}))}'
                   'if(!/perf\\.json/.test(u))return new Promise(function(){});polls++;var now=Date.now()/1000;'
                   'return Promise.resolve(new Response(JSON.stringify(DATA).replace(/"DAYS(\\d+)"/g,function(_,d){return now-d*86400-60}).replace(/}$/,",\\"updated_at\\":"+now+"}")))};</script>'
                   + machine_ui.HTML + machine_ui.JS)
        prelude = '''const text=s=>page.locator(s).allInnerTexts().then(a=>a.map(x=>x.replace(/\\s+/g,' ').trim()));
const tab=k=>page.locator('#tn-perf-tab-'+k).click(),rows=()=>page.locator('.tn-perf-apps .tn-perf-row-name').allInnerTexts();
const refresh=async()=>{const n=await page.evaluate(()=>{const n=polls;document.dispatchEvent(new Event('visibilitychange'));return n});await page.waitForFunction(n=>polls>n,n);await page.waitForTimeout(60)};
await page.locator('#tn-perf>summary').click();await page.waitForSelector('.tn-perf-mode:not(:disabled)');'''
        if start != 'home':
            prelude += f"await tab('{start}');" + ("await page.waitForSelector('.tn-perf-chart svg path');" if start == 'hist' else '')
        return perf.PerfDockLayoutTest.run_browser(self, prelude + actions, viewport or {'width': 1200, 'height': 900}, fixture)

    def test_overview_shows_state_groups_suggestions_and_modes_on_one_screen(self):
        got = self.run_page('''return {status:await text('.tn-perf-status'),titles:await text('.tn-perf-data h3'),tiles:await text('.tn-perf-tile'),over:await text('.tn-perf-over'),
fix:await text('.tn-perf-fix .tn-perf-row'),modes:await text('.tn-perf-mode'),pressed:await page.locator('.tn-perf-mode').evaluateAll(a=>a.map(b=>b.getAttribute('aria-pressed'))),
test:await text('.tn-perf-modes+.tn-perf-row'),tabs:await text('.tn-perf-tab'),
fits:await page.evaluate(()=>{const d=document.querySelector('.tn-perf-data');return d.scrollHeight-d.clientHeight}),
bar:await page.locator('.tn-perf-bar i').evaluateAll(a=>a.map(i=>i.getBoundingClientRect().width)),label:await page.locator('#tn-perf>summary').getAttribute('aria-label')};''')
        self.assertEqual(got['status'], ['内存偏紧 · 建议先处理下面 2 项'])
        self.assertEqual(got['titles'], ['整机内存 24G 的内存，装了约 35G 的程序', 'Windows 内存 正在读…', '建议处理', '测试档位 同时跑几路测试 · 现在用了 1 / 4'])
        self.assertEqual(got['tiles'], ['系统 9.0G ›', '会话 12.0G ›', '应用 13.0G ›', 'Tower 1.0G ›'])
        self.assertEqual(got['over'], ['其中 6.0G 被压缩，8.0G 挪到了硬盘'])
        self.assertEqual(got['fix'], ['微信 已开 15 天 · 重启会断开一下，可能要手机确认登录 1.9G 重启',
                                      '文件监视服务 已开 1 天 · 第一次要在电脑上输密码，以后直接点 2.0G 重启'])
        self.assertEqual(got['modes'], ['流畅 2 电脑最顺，测试排队', '均衡 4 两边都照顾', '放开 8 测试最快，可能会卡'])
        self.assertEqual((got['pressed'], got['tabs']), (['false', 'true', 'false'], ['总览 2', '程序', 'Windows', '记录', '工具']))
        self.assertEqual(got['test'], ['pytest 高并发 (-n 8) 会话在跑的测试，开的路数多 1.0G 停止'])
        self.assertLessEqual(got['fits'], 60)  # 两条建议再加一条测试，最多差一行
        self.assertTrue(got['bar'][0] < got['bar'][1] < got['bar'][2] and got['bar'][3] < got['bar'][0], got['bar'])
        self.assertEqual(got['label'], '机器状态：内存偏紧 · 建议先处理下面 2 项')

    def test_windows_offload_row_opens_directly_and_closes_after_confirm(self):
        got = self.run_page('''const row=()=>text('.tn-perf-offload .tn-perf-row'),set=async o=>{await page.evaluate(o=>{DATA.offload=o},o);await refresh()},
press=async(name,n)=>{await page.locator('.tn-perf-offload').getByRole('button',{name:name,exact:true}).click();await page.waitForTimeout(n||80)},out={};
out.loading=await row();for(const s of ['off','closed','stuck','offline']){await set({state:s});out[s]=await row()}
await set({state:'on',percent:80,at:Date.now()/1000-90});out.old=await row();await set({state:'stuck',enabled:true});out.stuck_on=await row();
await set({state:'on',percent:80,test:''});await press('关闭',450);out.quiet=await row();await press('取消');
await set({state:'on',percent:80,test:'test_x.py',cpu:37});out.on=await row();await press('关闭',450);out.armed=await row();out.before=await page.evaluate(()=>sent.length);
await page.evaluate(()=>{window.reply={ok:true,message:'已关闭，测试都在 Mac 上跑'};DATA.offload={state:'off'}});await press('确认关闭',300);out.closed_now=(await row())[0].includes('已关闭');
await refresh();await press('打开',300);out.sent=await page.evaluate(()=>sent.map(s=>s[0].action));return out;''', data={**DATA, 'offload': {'state': 'loading'}})
        self.assertEqual(got['loading'], ['Windows 分担 正在看 Windows 那边…'])
        self.assertEqual(got['off'], ['Windows 分担 测试都在 Mac 上跑 关着 打开'])
        self.assertEqual(got['closed'], ['Windows 分担 Windows 上的分担程序没开，点打开会一起启动 关着 打开'])
        self.assertEqual((got['stuck'], got['offline']), (['Windows 分担 上一个测试还没退干净，先不接新的 等一下'],
                                                          ['Windows 分担 连不上 Windows，看看那台电脑开着没、有没有联网 连不上']))
        self.assertEqual(got['on'], ['Windows 分担 正在跑 test_x.py · 处理器 37% 开着 关闭'])
        self.assertEqual((got['armed'], got['before']), (['Windows 分担 关掉会停掉正在跑的 test_x.py 开着 取消 确认关闭'], 0))
        self.assertEqual(got['old'], got['loading'])  # 面板关了很久，上次的不当现状
        self.assertEqual(got['stuck_on'], ['Windows 分担 上一个测试还没退干净，先不接新的 等一下 关闭'])
        self.assertEqual(got['quiet'], ['Windows 分担 有测试正在跑的话，会一起停掉 开着 取消 确认关闭'])
        self.assertTrue(got['closed_now'])
        self.assertEqual(got['sent'], ['offload_off', 'offload_on'])

    def test_windows_limit_is_one_tap_and_shows_what_is_chosen(self):
        got = self.run_page('''const set=async o=>{await page.evaluate(o=>{DATA.offload=o},o);await refresh()},at=()=>page.locator('.tn-perf-offload .tn-perf-mode').evaluateAll(a=>a.map(b=>b.getAttribute('aria-pressed'))),out={};
out.names=await text('.tn-perf-offload .tn-perf-mode');out.first=await at();await page.locator('.tn-perf-offload').getByRole('button',{name:/^80%/}).click();out.same=await page.evaluate(()=>sent.length);
await page.evaluate(()=>{window.reply={ok:true,message:'已改成最多用 20% 处理器'};DATA.offload.percent=20});await page.locator('.tn-perf-offload').getByRole('button',{name:/^20%/}).click();await page.waitForTimeout(200);
out.after=await at();out.told=await text('.tn-perf-offload .tn-perf-row');out.sent=await page.evaluate(()=>sent.map(s=>s[0]));
for(const s of ['loading','offline','closed','stuck','mismatch']){await set({state:s});out[s]=(await at()).length}
await set({state:'off',percent:35});out.odd=await at();return out;''', data={**DATA, 'offload': {'state': 'on', 'percent': 80, 'test': ''}})
        self.assertEqual(got['names'], ['20% 省着用', '50% 一半', '80% 尽量用'])
        self.assertEqual((got['first'], got['same']), (['false', 'false', 'true'], 0))
        self.assertEqual((got['after'], got['sent']), (['true', 'false', 'false'], [{'action': 'offload_limit', 'limit': 20}]))
        self.assertIn('已改成最多用 20% 处理器', got['told'][0])
        self.assertEqual([got[s] for s in ('loading', 'offline', 'closed', 'stuck', 'mismatch')], [0] * 5)
        self.assertEqual(got['odd'], ['false'] * 3)

    def test_windows_memory_says_how_much_voice_and_tests_take(self):
        got = self.run_page('''const out=[];for(const m of [{total:16,used:10,tests:4,voice:3},{total:16,used:10,tests:0,voice:0},{total:16,used:10,tests:null,voice:3}]){
await page.evaluate(m=>{for(const k in m)if(m[k])m[k]*=1073741824;DATA.offload.memory=m},m);await refresh();out.push([await text('.tn-perf-winmem'),await text('.tn-perf-winkey span'),await page.locator('.tn-perf-winbar i').evaluateAll(a=>a.map(i=>i.className.slice(8)+Math.round(i.getBoundingClientRect().width/i.parentNode.clientWidth*16)))])}
const M={total:16e9,used:8e9,tests:0,voice:0};
for(const o of [{state:'on',percent:80,memory:null},{state:'on',percent:80,memory_reading:true},{state:'loading'},{state:'offline',memory:M},{state:'mismatch',memory:M},{state:'closed',memory:M}]){await page.evaluate(o=>{DATA.offload=o},o);await refresh();out.push([...await text('.tn-perf-winmem'),...await text('.tn-perf-winkey span')])}return out;''',
                            data={**DATA, 'offload': {'state': 'on', 'percent': 80, 'test': ''}})
        used, reading, idle = ['Windows 内存 用了 10.0G / 16.0G'], ['语音助手 …', '测试 …', '其他 …'], ['Windows 内存 用了 7.5G / 14.9G', '语音助手 没占', '测试 没占', '其他 7.5G']
        self.assertEqual(got[:3], [[used, ['语音助手 3.0G', '测试 4.0G', '其他 3.0G'], ['voice3', 'ours4', 'rest3', 'free6']],
                                   [used, ['语音助手 没占', '测试 没占', '其他 10.0G'], ['rest10', 'free6']],
                                   [used, ['语音助手 3.0G', '其他和测试 7.0G'], ['voice3', 'rest7', 'free6']]])
        self.assertEqual(got[3:], [['Windows 内存 这次没读到，过会儿再试'], ['Windows 内存 正在读…', *reading], ['Windows 内存 正在读…', *reading],
                                   ['Windows 内存 连不上那台电脑'], idle, idle])

    def test_old_windows_memory_is_shown_with_its_age(self):
        got = self.run_page('''const out=[];for(const o of [{state:'loading',memory_age:61},{state:'on',percent:80,memory_age:1500,memory_reading:true},{state:'on',percent:80,memory_age:7300},{state:'on',percent:80,at:Date.now()/1000-300}]){
await page.evaluate(o=>{DATA.offload={...o,memory:{total:16e9,used:8e9,tests:4e9,voice:0}}},o);await refresh();out.push([...await text('.tn-perf-winmem'),await page.locator('.tn-perf-winbar i').count()])}return out;''',
                            viewport={'width': 360, 'height': 750}, data={**DATA, 'offload': {'state': 'loading'}})
        self.assertEqual(got, [['Windows 内存 用了 7.5G / 14.9G · %s' % ago, 3] for ago in ('1 分钟前', '25 分钟前', '2 小时前', '5 分钟前')])

    def test_windows_memory_is_seen_on_a_phone_without_scrolling_and_arrives_soon(self):
        got = self.run_page('''const seen=()=>page.evaluate(()=>{const b=s=>document.querySelector(s).getBoundingClientRect().bottom;return b('.tn-perf-winkey')<b('.tn-perf-data')-90});
const at=()=>page.evaluate(()=>document.querySelector('.tn-perf-tests').getBoundingClientRect().top);
const waiting=await text('.tn-perf-winmem'),before=await at();await page.evaluate(()=>{DATA.offload.memory={total:16e9,used:15.9e9,tests:4.2e9,voice:7.4e9};delete DATA.offload.memory_reading});
await page.waitForFunction(()=>!document.querySelector('.tn-perf-winmem').textContent.includes('正在读'),null,{timeout:5000});return {waiting,moved:await at()-before,seen:await seen(),top:await page.evaluate(()=>document.querySelector('.tn-perf-data').scrollTop)};''',
                            viewport={'width': 360, 'height': 750}, data={**DATA, 'offload': {'state': 'on', 'percent': 80, 'test': '', 'memory_reading': True}})
        self.assertEqual(got, {'waiting': ['Windows 内存 正在读…'], 'moved': 0, 'seen': True, 'top': 0})

    def test_quick_asking_stops_once_answered_or_when_the_mac_is_unreachable(self):
        got = self.run_page('''const count=async()=>{await refresh();const n=await page.evaluate(()=>polls);await page.waitForTimeout(3000);return await page.evaluate(()=>polls)-n},out={};
out.pending=await count()>0;for(const m of [null,{total:16e9,used:8e9,tests:0,voice:0}]){await page.evaluate(m=>{DATA.offload.memory=m;delete DATA.offload.memory_reading},m);out[m?'read':'unread']=await count()}
await page.evaluate(()=>{DATA.offload.memory_reading=true;DATA.offload.at=Date.now()/1000-90});await refresh();
await page.evaluate(()=>{const old=window.fetch;window.fetch=(u,o)=>/perf\\.json/.test(u)?(polls++,Promise.reject(Error('断网'))):old(u,o)});out.cut=await count();return out;''',
                            data={**DATA, 'offload': {'state': 'on', 'percent': 80, 'test': '', 'memory_reading': True}})
        self.assertEqual(got, {'pending': True, 'unread': 0, 'read': 0, 'cut': 0})

    def test_without_offload_plugin_windows_is_gone(self):
        got = self.run_page("""await page.locator('#tn-perf-tab-apps').press('ArrowRight');
return [await page.locator('.tn-perf-tab:visible').allInnerTexts().then(a=>a.map(x=>x.replace(/\\s+/g,' '))),await page.evaluate(()=>document.activeElement.id),await page.locator('.tn-perf-win,.tn-perf-offload').count()];""",
                            data={k: v for k, v in DATA.items() if k != 'offload'})
        self.assertEqual(got, [['总览 2', '程序', '记录', '工具'], 'tn-perf-tab-hist', 0])

    def test_tabs_keep_size_scroll_and_work_with_keyboard(self):
        got = self.run_page('''const size=()=>page.evaluate(()=>{const r=document.getElementById('tn-perf-panel').getBoundingClientRect();return [r.width,r.height,r.top]}),
top=v=>page.evaluate(v=>{const d=document.querySelector('.tn-perf-data');if(v!==undefined)d.scrollTop=v;return d.scrollTop},v),
at=()=>page.evaluate(()=>[document.activeElement.id,...[...document.querySelectorAll('.tn-perf-tab')].map(b=>b.getAttribute('aria-selected')+b.tabIndex),document.querySelector('.tn-perf-data').getAttribute('aria-labelledby')]);
const sizes=[await size()];await tab('apps');sizes.push(await size());await top(150);await tab('hist');sizes.push(await size());const fresh=await top();await tab('tools');sizes.push(await size());
await tab('apps');const kept=await top();await page.locator('#tn-perf-tab-apps').press('ArrowRight');const right=await at();await page.keyboard.press('End');await page.keyboard.press('ArrowRight');const wrap=await at();await refresh();const still=await at();
await tab('tools');await page.locator('.tn-perf-close').click();await page.locator('#tn-perf>summary').click();await page.waitForTimeout(100);
return [sizes,[fresh,kept],right,wrap,still,await page.locator('.tn-perf-tab[aria-selected=true]').innerText(),await page.locator('.tn-perf-mode').count()];''')
        self.assertEqual(len({tuple(size) for size in got[0]}), 1, got[0])
        self.assertEqual(got[1], [0, 150])
        self.assertEqual(got[2], ['tn-perf-tab-win', 'false-1', 'false-1', 'true0', 'false-1', 'false-1', 'tn-perf-tab-win'])
        self.assertEqual(got[3], ['tn-perf-tab-home', 'true0', 'false-1', 'false-1', 'false-1', 'false-1', 'tn-perf-tab-home'])
        self.assertEqual(got[4], got[3])  # 刷新不抢标签上的焦点
        self.assertEqual((got[5][:2], got[6]), ('总览', 3))  # 关掉再开回到总览

    def test_group_tile_opens_the_filtered_list_that_adds_up(self):
        got = self.run_page('''await page.locator('.tn-perf-tile').nth(1).click();const one=[await text('.tn-perf-row'),await text('.tn-perf-apps-note'),await text('.tn-perf-apps-left'),
await page.locator('.tn-perf-chip[aria-pressed=true]').innerText(),await page.evaluate(()=>document.activeElement.dataset.key),await page.locator('.tn-perf-apps button').count()];
await page.locator('.tn-perf-chip').nth(3).click();const sys=[await text('.tn-perf-row'),await text('.tn-perf-apps-note')];
await page.locator('.tn-perf-chip').first().click();const all=[(await rows()).length,(await text('.tn-perf-row')).slice(0,3),await text('.tn-perf-apps-left'),await text('.tn-perf-chip')];
await page.locator('.tn-perf-bar2 button').last().click();return [one,sys,all,(await text('.tn-perf-row')).slice(0,3),await rows()];''')
        one, system, everything, hot, names = got
        self.assertEqual(one[0], ['Claude 会话 30 个 8.0G', '脚本 a.py 归属 #A 论文 2.0G'])
        self.assertEqual(one[1], ['会话得一直开着，不建议关。Claude 24 个，Codex 6 个（空闲 2）。'])
        self.assertEqual(one[2:], [['其余小的加起来 2.0G'], '会话 12.0G', 'group:sessions', 0])
        self.assertEqual(system, [['屏幕显示 1.0G'], ['电脑已经开了 54 天，系统占用只有重启电脑能清掉一部分']])
        self.assertEqual(everything[0], 14)
        self.assertEqual(everything[1], ['Claude 会话 会话 · 30 个 8.0G', '脚本 a.py 会话 · 归属 #A 论文 2.0G', '微信 已开 15 天 · 重启会断开一下，可能要手机确认登录 1.9G 重启 退出'])
        self.assertEqual(everything[3], ['全部 35.0G', '应用 13.0G', '会话 12.0G', '系统 9.0G', 'Tower 1.0G'])
        self.assertEqual(hot, ['脚本 a.py 会话 · 归属 #A 论文 93%', 'Claude 会话 会话 · 30 个 60%', '屏幕显示 系统 40%'])
        self.assertNotIn('应用0', names)  # CPU 不到 1% 的不列

    def test_rows_stay_put_under_the_pointer_and_resort_after_leaving(self):
        got = self.run_page('''await page.locator('.tn-perf-chip').nth(1).click();const before=await rows();await page.locator('.tn-perf-row').nth(3).hover();
await page.evaluate(()=>{const p=DATA.plan.programs;p.find(r=>r.name==='应用7').memory=5e9;p.splice(p.findIndex(r=>r.name==='应用1'),1);
const old=p.find(r=>r.name==='应用3');p.splice(p.indexOf(old),1);p.push({...old,id:'新编号'});p.push({...old,id:'新来的',name:'新来的',memory:9e9})});
await refresh();const held=[await rows(),await text('.tn-perf-row-gone'),await text('.tn-perf-bar2 small'),await page.locator('.tn-perf-row').nth(8).innerText()];
await page.mouse.move(5,5);await refresh();return [before,held,await rows()];''', start='apps')
        before, (held, gone, count, moved), after = got
        self.assertEqual(before, ['微信'] + [f'应用{i}' for i in range(9)])
        self.assertEqual(held, before + ['新来的'])  # 换了编号的还在原位，新来的排最后
        self.assertEqual(gone, ['应用1 已退出，或占用降下来了'])
        self.assertIn('共 10 个', count[0])
        self.assertIn('4.7G', moved)  # 位置不动，数字照常更新
        self.assertEqual(after[:3], ['新来的', '应用7', '微信'])
        self.assertNotIn('应用1', after)

    def test_double_click_only_arms_and_cancel_or_escape_backs_out(self):
        got = self.run_page('''const row=page.locator('.tn-perf-apps .tn-perf-row',{hasText:'应用2'}),n=()=>page.evaluate(()=>[sent.length,document.getElementById('tn-perf').open]);
await row.locator('button').last().dblclick();const armed=[await row.innerText(),await n(),await row.evaluate(r=>r.classList.contains('tn-perf-row-armed'))];
await page.waitForTimeout(450);await row.locator('button').first().click();const cancelled=[await row.locator('button').allInnerTexts(),await n()];
await row.locator('button').first().dblclick();const left=[await row.locator('button').allInnerTexts(),await n()];await page.keyboard.press('Escape');
await row.locator('button').first().focus();await page.keyboard.down('Enter');for(let i=0;i<8;i++){await page.waitForTimeout(80);await page.keyboard.down('Enter')}await page.keyboard.up('Enter');const hold=await n();await page.keyboard.press('Escape');
await row.locator('button').first().focus();await page.keyboard.press('Enter');const kb=[await page.evaluate(()=>document.activeElement.innerText)];await page.keyboard.press('Enter');kb.push(await n());
await page.keyboard.press('Escape');kb.push(await row.locator('button').allInnerTexts(),await n(),await page.evaluate(()=>document.activeElement.innerText));
await page.keyboard.press('Escape');return [armed,cancelled,left,hold,kb,await n()];''', start='apps')
        armed, cancelled, left, hold, keyboard, closed = got
        self.assertEqual(left, [['取消', '确认重启'], [0, True]])  # 连点左边的按钮，第二下也不算取消
        self.assertEqual(hold, [0, True])  # 按住回车不放也不会执行
        self.assertIn('确认退出', armed[0])
        self.assertEqual(armed[1:], [[0, True], True])
        self.assertEqual(cancelled, [['重启', '退出'], [0, True]])
        self.assertEqual(keyboard, ['确认重启', [0, True], ['重启', '退出'], [0, True], '重启'])  # 紧接着的第二下回车不算
        self.assertEqual(closed, [0, False])

    def test_progress_and_result_show_in_the_row(self):
        got = self.run_page('''const row=page.locator('.tn-perf-fix .tn-perf-row').first(),b=row.locator('button');await b.click();await page.waitForTimeout(450);
await page.evaluate(()=>{window.gate=new Promise(ok=>window.open_=ok)});await b.last().click();const busy=[await row.innerText(),await b.first().isDisabled(),await page.locator('.tn-perf-tile').first().isDisabled()];
await page.evaluate(()=>open_());await page.waitForFunction(()=>/600M/.test(document.querySelector('.tn-perf-fix').textContent));
return [busy.map(x=>typeof x==='string'?x.replace(/\\s+/g,' '):x),await page.evaluate(()=>sent),await text('.tn-perf-told'),await page.locator('.tn-perf-msg').isVisible(),await text('.tn-perf-live')];''')
        self.assertEqual(got[0], ['微信 正在重启，最多要二十秒… 1.9G 重启', True, False])
        self.assertEqual(got[1], [[{'action': 'app_restart', 'bundle': '/A/微信.app'}, 'tok']])
        self.assertEqual(got[2:], [['1.9G → 600M（刚启动，用着会涨一些）'], False, ['微信：1.9G → 600M（刚启动，用着会涨一些）']])

    def test_result_is_never_told_on_a_row_that_was_not_clicked(self):
        twins = [_prog(f'残留{i}', 'apps', (900 - i * 100) * M, 0, 1, '', [('停止', 'proc_stop')], name='残留搜索命令') for i in range(2)]
        got = self.run_page('''await page.evaluate(()=>window.reply={ok:true,message:'已停止 grep'});const told=()=>page.locator('.tn-perf-row').evaluateAll(a=>a.map(r=>/已停止/.test(r.textContent)));
const b=page.locator('.tn-perf-row').nth(1).locator('button');await b.last().click();await page.waitForTimeout(450);await b.last().click();await page.waitForFunction(()=>/已停止/.test(document.querySelector('.tn-perf-apps').textContent));
const one=await told();await page.mouse.move(5,5);await page.evaluate(()=>DATA.plan.programs.pop());await refresh();return [one,await told(),await text('.tn-perf-msg')];''',
                            {**DATA, 'plan': {**DATA['plan'], 'programs': twins}}, start='apps')
        self.assertEqual(got, [[False, True], [False], ['残留搜索命令：已停止 grep']])

    def test_restarted_program_keeps_its_result_under_a_new_number(self):
        got = self.run_page('''await tab('apps');const b=page.locator('.tn-perf-row',{hasText:'微信'}).locator('button');await b.first().click();await page.waitForTimeout(450);await b.last().click();
await page.waitForSelector('.tn-perf-told');await page.mouse.move(5,5);await page.evaluate(()=>{const r=DATA.plan.programs.find(r=>r.id==='微信');r.id='新编号';r.memory=2e8;DATA.plan.fix=DATA.plan.fix.slice(1)});await refresh();
const there=await text('.tn-perf-told');await tab('home');return [there,await text('.tn-perf-msg')];''')
        self.assertEqual(got, [['1.9G → 600M（刚启动，用着会涨一些）'], ['微信：1.9G → 600M（刚启动，用着会涨一些）']])

    def test_suggestions_stay_put_while_confirming(self):
        got = self.run_page('''const names=()=>text('.tn-perf-fix .tn-perf-row-name');const row=page.locator('.tn-perf-fix .tn-perf-row').first();await row.locator('button').click();await page.mouse.move(5,5);
await page.evaluate(()=>DATA.plan.fix.reverse());await refresh();const armed=[await names(),await row.locator('button').allInnerTexts()];
await page.waitForTimeout(450);await row.locator('button').first().click();const over=await (async()=>{await refresh();return names()})();await page.mouse.move(5,5);await refresh();const free=await names();
await page.locator('.tn-perf-fix .tn-perf-row').nth(1).locator('button').click();await page.evaluate(()=>DATA.plan.fix.pop());await refresh();
return [armed,over,free,await text('.tn-perf-fix .tn-perf-row-gone'),await page.locator('.tn-perf-row-armed').count(),await text('.tn-perf-live')];''')
        self.assertEqual(got[0], [['微信', '文件监视服务'], ['取消', '确认重启']])
        self.assertEqual(got[1:3], [['微信', '文件监视服务'], ['文件监视服务', '微信']])  # 鼠标还指着就不动，移开才重排
        self.assertEqual(got[3:], [['微信 已退出，或占用降下来了'], 0, ['它已经不在了，已取消']])  # 等确认的那个自己没了，就不再等

    def test_numbers_line_up_whether_or_not_a_row_has_buttons(self):
        got = self.run_page('''const right=()=>page.locator('.tn-perf-row b').evaluateAll(a=>[...new Set(a.map(b=>Math.round(b.getBoundingClientRect().right)))].length);
const mixed=await right();await page.locator('.tn-perf-chip').nth(2).click();return [mixed,await right(),await page.evaluate(()=>{const b=document.querySelector('.tn-perf-row b').getBoundingClientRect(),r=document.querySelector('.tn-perf-row').getBoundingClientRect();return Math.round(r.right-b.right)})];''', start='apps')
        self.assertEqual(got, [1, 1, 0])

    def test_result_moves_to_the_bottom_when_its_row_is_not_on_this_page(self):
        got = self.run_page('''await page.evaluate(()=>{window.reply={ok:false,error:'应用2 没退出，可能在等你确认保存，切过去看一眼'};window.gate=new Promise(ok=>window.open_=ok)});
const b=page.locator('.tn-perf-apps .tn-perf-row',{hasText:'应用2'}).locator('button');await b.last().click();await page.waitForTimeout(450);await b.last().click();
await tab('tools');const going=await text('.tn-perf-msg');await page.evaluate(()=>open_());await page.waitForFunction(()=>/没退出/.test(document.querySelector('.tn-perf-msg').textContent));
const failed=[await text('.tn-perf-msg'),await page.locator('.tn-perf-msg').getAttribute('class')];await tab('apps');
return [going,failed,await page.locator('.tn-perf-msg').isVisible(),await text('.tn-perf-told-err')];''', start='apps')
        self.assertEqual(got[0], ['应用2：正在退出，最多要二十秒…'])
        self.assertEqual(got[1], [['应用2：失败：没退出，可能在等你确认保存，切过去看一眼'], 'tn-perf-msg tn-perf-msg-err'])
        self.assertEqual(got[2:], [False, ['失败：没退出，可能在等你确认保存，切过去看一眼']])

    def test_test_mode_switches_at_once_and_says_why_when_it_fails(self):
        got = self.run_page('''const m=page.locator('.tn-perf-mode'),on=()=>m.evaluateAll(a=>a.map(b=>b.getAttribute('aria-pressed')==='true'));await m.nth(1).click();const same=await page.evaluate(()=>sent.length);
await m.first().click();await page.waitForFunction(()=>document.querySelector('.tn-perf-mode').getAttribute('aria-pressed')==='true');const ok=[await page.evaluate(()=>sent),await page.locator('.tn-perf-msg').isVisible()];
await page.evaluate(()=>{DATA.test_budget.limit=2;window.reply={ok:false,error:'写不进去'}});await m.last().click();await page.waitForFunction(()=>/写不进去/.test(document.querySelector('.tn-perf-msg').textContent));await refresh();return [same,ok,await on(),await text('.tn-perf-msg')];''')
        self.assertEqual(got, [0, [[[{'action': 'test_mode', 'limit': 2}, 'tok']], False], [True, False, False], ['测试档位：失败：写不进去']])

    def test_history_page_draws_the_line_and_says_who_grew(self):
        got = self.run_page('''const t=s=>page.locator(s).innerText().then(x=>x.replace(/\\s+/g,' ').trim());
const first=[await t('.tn-perf-nums'),await t('.tn-perf-hist-sum'),await t('.tn-perf-grew h3'),await text('.tn-perf-grow'),await page.evaluate(()=>[document.querySelectorAll('.tn-perf-chart .line').length,document.querySelectorAll('.tn-perf-chart .tight').length,document.querySelector('.tn-perf-grew b b')])];
const box=await page.locator('.tn-perf-chart svg').boundingBox();await page.mouse.move(box.x+box.width*.76,box.y+40);const tip=await t('.tn-perf-tip');
await page.locator('.tn-perf-range button').last().click();await page.waitForFunction(()=>/从 .+ 到(?!现在)/.test(document.querySelector('.tn-perf-grew')?.textContent));
return [first,tip,await page.evaluate(()=>[asked,[...document.querySelectorAll('.tn-perf-range button')].map(b=>b.getAttribute('aria-pressed'))])];''', start='hist')
        (nums, total, title, grew, (lines, tight, injected)), tip, (asked, pressed) = got
        self.assertRegex(nums, r'^最高（.+） 19\.0G 现在 9\.7G$')
        self.assertEqual(total, '内存吃紧 · 空白处没有记录')
        self.assertRegex(title, r'^涨得最多 从 .+ 到现在 · 点一下看那个程序$')
        self.assertEqual(grew, ['会话 +3.1G ›', '<b>x</b> +812M ›'])  # 名字按纯文字显示
        self.assertEqual((lines, tight, injected), (2, 1, None))  # 中间缺数据就断开，不连成假线；吃紧的那段标红
        self.assertRegex(tip, r'8\.5G.*内存吃紧')
        self.assertEqual((asked, pressed), (['24h', '7d'], ['false', 'false', 'true']))

    def test_history_is_only_fetched_on_its_own_page(self):
        got = self.run_page('''await tab('apps');await tab('tools');await refresh();return await page.evaluate(()=>asked.length);''')
        self.assertEqual(got, 0)

    def test_grown_program_jumps_to_its_row(self):
        got = self.run_page('''const pick=async n=>{await tab('hist');await page.waitForSelector('.tn-perf-grow');await page.locator('.tn-perf-grow').nth(n).click();
return page.evaluate(()=>{const d=document.querySelector('.tn-perf-data').getBoundingClientRect(),h=document.querySelector('.tn-perf-row-hit'),r=h&&h.getBoundingClientRect();
return [document.querySelector('.tn-perf-tab[aria-selected=true]').innerText,document.querySelector('.tn-perf-chip[aria-pressed=true]').textContent.split(' ')[0],h&&h.querySelector('.tn-perf-row-name').innerText,!!r&&r.top>=d.top&&r.bottom<=d.bottom,document.activeElement.className,[...document.querySelectorAll('.tn-perf-apps-note')].map(e=>e.innerText)]})};
return [await pick(0),await pick(1),await pick(2)];''', start='hist', grew=[['会话', 3174], ['应用8', 900], ['小程序', 812]])
        group, program, missing = got
        self.assertEqual(group[:3], ['程序', '会话', None])
        self.assertEqual(program, ['程序', '全部', '应用8', True, 'tn-perf-row tn-perf-row-hit', []])
        self.assertEqual((missing[2], missing[5]), (None, ['「小程序」现在没单独列出：已退出，或占用降下来了']))

    def test_history_waiting_failing_and_refreshing(self):
        got = self.run_page('''const t=s=>page.locator(s).innerText().then(x=>x.replace(/\\s+/g,' ').trim());
await page.evaluate(()=>document.querySelector('.tn-perf-chart svg').focus());await page.keyboard.press('ArrowLeft');const tip=await t('.tn-perf-tip');
await refresh();const kept=[await page.evaluate(()=>document.activeElement.tagName),await t('.tn-perf-tip')===tip];
await page.evaluate(()=>{const real=AbortSignal.timeout.bind(AbortSignal),old=window.fetch,now=Date.now;window.limits=[];AbortSignal.timeout=ms=>{limits.push(ms);return real(300)};
window.fetch=(u,o)=>/history/.test(u)?new Promise((_,no)=>{asked.push('hang');o.signal.addEventListener('abort',()=>no(o.signal.reason))}):old(u,o);Date.now=()=>now()+61000});
await page.locator('.tn-perf-range button').last().click();const waiting=await page.evaluate(()=>document.querySelector('.tn-perf-chart').inert);
await page.waitForFunction(()=>/没取到/.test(document.querySelector('.tn-perf-data').textContent));
await page.locator('.tn-perf-range button').nth(1).click();await page.waitForFunction(()=>/新记录没取到/.test(document.querySelector('.tn-perf-hist-sum').textContent));
return [kept,waiting,await t('.tn-perf-nums'),await page.evaluate(()=>[asked,Math.min(...limits),document.querySelector('.tn-perf-chart').inert])];''', start='hist')
        kept, waiting, total, (asked, limit, inert) = got
        self.assertEqual(kept, ['svg', True])  # 15 秒一次的刷新不丢键盘位置和正在看的点
        self.assertEqual((waiting, inert), (True, False))  # 换时段等数据时，旧图不能再点
        self.assertNotIn('现在', total)  # 取不到新的，旧数字不能还说成「现在」
        self.assertEqual((asked, limit), (['24h', 'hang', 'hang'], 10000))

    def test_switching_back_and_forth_asks_once_per_range(self):
        got = self.run_page('''
await page.evaluate(()=>{const old=window.fetch;window.held=[];window.fetch=(u,o)=>/history/.test(u)?new Promise(ok=>{const r=/range=(\\w+)/.exec(u)[1];asked.push(r);held.push(()=>ok(new Response(JSON.stringify(HIST(r)),{status:200})))}):old(u,o)});
const b=page.locator('.tn-perf-range button');await b.first().click();await b.last().click();await b.first().click();const sent=await page.evaluate(()=>asked.slice(1));
await page.evaluate(()=>held.forEach(f=>f()));await page.waitForFunction(()=>!document.querySelector('.tn-perf-chart').inert);
return [sent,await page.locator('.tn-perf-nums').innerText()];''', start='hist')
        self.assertEqual(got[0], ['1h', '7d'])  # 同一档只有一个在路上，先发的晚回来也盖不掉新数据
        self.assertIn('现在', got[1])

    def test_chart_redrawn_with_new_data_keeps_the_point_being_read(self):
        got = self.run_page('''const tip=()=>page.locator('.tn-perf-tip').innerText();
await page.evaluate(()=>document.querySelector('.tn-perf-chart svg').focus());for(let i=0;i<4;i++)await page.keyboard.press('ArrowLeft');const before=await tip();
await page.evaluate(()=>{const now=Date.now;window.first=document.querySelector('.tn-perf-chart');Date.now=()=>now()+61000;document.dispatchEvent(new Event('visibilitychange'))});
await page.waitForFunction(()=>document.querySelector('.tn-perf-chart')!==first);return [before.slice(0,4),(await tip()).slice(0,4),await page.evaluate(()=>document.activeElement.tagName)];''', start='hist')
        self.assertEqual(got[1:], [got[0], 'svg'])

    def test_refresh_keeps_scroll_and_focus(self):
        got = self.run_page('''await page.evaluate(()=>{const b=document.querySelectorAll('.tn-perf-apps button')[11];b.focus({preventScroll:true});document.querySelector('.tn-perf-data').scrollTop=120});
const state=()=>page.evaluate(()=>[document.querySelector('.tn-perf-data').scrollTop,document.activeElement.dataset.key]);const before=await state();await refresh();return [before,await state()];''', start='apps')
        self.assertEqual(got[0], [120, 'apps:app_quit:/A/应用4.app'])
        self.assertEqual(got[1], got[0])

    def test_tools_keep_every_old_function(self):
        got = self.run_page('''return [await text('.tn-perf-data .tn-perf-row'),await text('.tn-perf-foot')];''', start='tools')
        self.assertEqual(got[0], ['手机 App 证书 剩余 4.0 天，到期后手机上打不开 续签', '日常 Chrome 点图标没窗口时，从这里新开一个 打开', '小组件服务 占用涨高时清一下，会自动重开 400M 清理'])
        self.assertRegex(got[1][0], r'^1 分钟负载 4\.2（12 核）· 内存压力 警告 · .+ 更新$')

    def test_tools_confirm_in_place_and_expired_certificate(self):
        got = self.run_page('''const row=page.locator('.tn-perf-row',{hasText:'小组件'});await row.locator('button').click();const armed=await row.locator('button').allInnerTexts();await refresh();return [armed,await row.locator('button').allInnerTexts(),(await text('.tn-perf-row'))[0]];''',
                            {**DATA, 'ios_cert': {'label': '已过期', 'status': 'expired'}}, start='tools')
        self.assertEqual(got, [['取消', '确认清理'], ['取消', '确认清理'], '手机 App 证书 已过期，手机上已经打不开 续签'])

    def test_open_chrome_needs_no_second_click(self):
        got = self.run_page('''await page.evaluate(()=>window.reply={ok:true,message:'已打开'});await page.locator('.tn-perf-row',{hasText:'日常 Chrome'}).locator('button').click();
await page.waitForFunction(()=>/已打开/.test(document.querySelector('.tn-perf-told')?.textContent));return [await page.evaluate(()=>sent[0][0]),await text('.tn-perf-told')];''', start='tools')
        self.assertEqual(got, [{'action': 'chrome_open'}, ['已打开']])

    def test_phone_fits_width_and_touch_size(self):
        got = self.run_page('''const out=[];for(const k of ['home','apps','win','hist','tools']){await tab(k);if(k==='hist')await page.waitForSelector('.tn-perf-grow');
out.push(await page.evaluate(()=>{const d=document.querySelector('.tn-perf-data'),p=document.getElementById('tn-perf-panel').getBoundingClientRect(),all=[...p.width?document.querySelectorAll('#tn-perf-panel button'):[]];
return [d.scrollWidth<=d.clientWidth,p.left,p.right,p.bottom,Math.min(...all.map(b=>b.getBoundingClientRect().height))>=34,all.every(b=>b.getBoundingClientRect().right<=innerWidth)]}))}return out;''',
                            viewport={'width': 360, 'height': 780}, data={**DATA, 'offload': WIN})
        self.assertEqual(got, [[True, 0, 360, 780, True, True]] * 5)

    def test_windows_page_lists_who_holds_memory(self):
        got = self.run_page('''const out={};await page.getByRole('button',{name:'看谁在占'}).click();out.tab=await page.locator('.tn-perf-tab[aria-selected=true]').innerText();
out.rows=await text('.tn-perf-data .tn-perf-row');out.head=await text('.tn-perf-winmem');out.again=await page.getByRole('button',{name:'看谁在占'}).count();
for(const [k,o] of [['wait',{state:'loading'}],['unread',{state:'on',memory:null}],['offline',{state:'offline',memory:DATA_WIN.memory}]]){await page.evaluate(o=>{DATA.offload=o},o);await refresh();out[k]=[await text('.tn-perf-winmem'),await page.locator('.tn-perf-data .tn-perf-row').count()]}
return out;'''.replace('DATA_WIN', json.dumps(WIN)), data={**DATA, 'offload': WIN})
        self.assertEqual((got['tab'], got['again']), ('Windows', 0))
        self.assertEqual(got['rows'], ['语音助手 念字和听写的模型 3.7G', '<b>企业微信</b> 399M 关闭', 'Steam 300M 关闭', '其余 36 个小的 每个都不到 30M 190M'])
        self.assertIn('用了 11.0G / 15.2G', got['head'][0])
        self.assertEqual([got[k][1] for k in ('wait', 'unread', 'offline')], [0, 0, 0])
        self.assertRegex(got['wait'][0][0] + got['unread'][0][0] + got['offline'][0][0], '正在读.*这次没读到.*连不上那台电脑')

    def test_windows_program_closes_in_place_and_force_needs_its_own_confirm(self):
        got = self.run_page('''const row=page.locator('.tn-perf-wins .tn-perf-row',{hasText:'Steam'}),say=async()=>(await row.innerText()).replace(/\\s+/g,' '),out={},press=async(n,w)=>{await row.getByRole('button',{name:n,exact:true}).click();await page.waitForTimeout(w||450)};
await press('关闭');out.armed=await say();out.others=await page.locator('.tn-perf-row-armed').count();await press('取消');out.cancelled=[await say(),await page.evaluate(()=>sent.length)];
await page.evaluate(()=>window.reply={ok:false,force:true,error:'它还有窗口开着'});await press('关闭');await press('确认关闭');out.stuck=await say();out.other=(await text('.tn-perf-wins .tn-perf-row'))[1];
await tab('home');await tab('win');out.back=await say();await press('关闭');await press('确认关闭');
await press('强制关闭');out.force=await say();await page.evaluate(()=>{window.reply={ok:true,message:'已关掉，腾出 300M'};DATA.offload.memory.apps.rows.pop()});await press('确认强制关闭');out.done=await say();
await refresh();out.gone=await row.getByRole('button').count();out.sent=await page.evaluate(()=>sent.map(s=>s[0]));return out;''', data={**DATA, 'offload': WIN}, start='win')
        self.assertEqual(got['armed'], 'Steam 先请它正常退出 300M 取消 确认关闭')
        self.assertEqual((got['others'], got['cancelled']), (1, ['Steam 300M 关闭', 0]))
        self.assertEqual(got['stuck'], 'Steam 失败：它还有窗口开着 300M 强制关闭')
        self.assertTrue(got['other'].endswith('399M 关闭'), got['other'])  # 只有没关成的那个变
        self.assertTrue(got['back'].endswith('300M 关闭'), got['back'])  # 换过页就从正常关闭重新来
        self.assertEqual(got['force'], 'Steam 没保存的内容会丢 300M 取消 确认强制关闭')
        self.assertIn('已关掉，腾出 300M', got['done'])
        self.assertEqual(got['gone'], 0)
        self.assertEqual(got['sent'], [{'action': 'win_close', 'app': 'Steam'}] * 2 + [{'action': 'win_close', 'app': 'Steam', 'force': True}])

    def test_whole_machine_says_it_is_still_counting(self):
        early = {**DATA, 'plan': {**DATA['plan'], 'totals': None}}
        got = self.run_page("const one=(await text('.tn-perf-sec'))[0];await tab('apps');return [one,await text('.tn-perf-chip'),await page.locator('.tn-perf-apps-left').count()];", early)
        self.assertIn('正在统计', got[0])
        self.assertEqual(got[1:], [['全部', '应用', '会话', '系统', 'Tower'], 0])

    def test_nothing_to_handle_and_stale(self):
        calm = {**DATA, 'level': 'normal', 'headline': '内存正常 · 没有要处理的', 'plan': {**DATA['plan'], 'fix': []}}
        got = self.run_page('''return [await page.locator('.tn-perf-fix').count(),await text('.tn-perf-status'),await text('.tn-perf-tab'),
await page.locator('#tn-perf>summary').getAttribute('aria-label')];''', calm)
        self.assertEqual(got, [0, ['内存正常 · 没有要处理的'], ['总览', '程序', 'Windows', '记录', '工具'], '机器状态：内存正常 · 没有要处理的'])
        stale = {**DATA, 'stale': True, 'level': 'stale', 'headline': '采集停了，下面是旧数据'}
        self.assertEqual(self.run_page("const home=[await text('.tn-perf-status'),await page.locator('.tn-perf-msg').isVisible()];await tab('apps');return [home,await text('.tn-perf-msg'),await page.locator('#tn-perf').getAttribute('data-level')];", stale),
                         [[['采集停了，下面是旧数据'], False], ['采集停了，下面是旧数据'], 'stale'])


if __name__ == '__main__':
    unittest.main()
