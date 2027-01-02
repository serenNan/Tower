"""浮动按钮互不压住：「最新」与提问跳转按钮；问题记录页接收方名单滚到附近才生成。真浏览器量几何。"""
import json
import re
import unittest

from tests import test_mirror_nav_perf as perf
from tower_app.features.web.chat import mirror_sessions_ui as sessions_ui
from tower_app.features.web.home.mirror_ui_jump import JUMP_CSS, JUMP_JS
from tower_plugins.voice.ui import mirror_voice_css as voice_css, mirror_voice_mini as mini, mirror_voice_page as page
from tests.feature_file import needs, plugin
send, issues_ui = plugin('issues', 'mirror_issues_send'), plugin('issues', 'mirror_issues_ui')
import tower_app.features.web.core.mirror_features as features

PILLS = ('<div class="qj"><button class="qnav-dot">•</button><div class="qnav-actions"><button>↑ <span class="lg">上一</span>问</button>'
         '<button>↓ <span class="lg">下一</span>问</button><button class="qnav-recent">↩ <span class="lg">最近</span>问</button>'
         '<button data-q="d">☰<span class="lg"> 目录</span></button></div></div>')


@unittest.skipUnless(perf.NODE, '需要 node')
class FloatOverlapTest(unittest.TestCase):
    run_browser = perf.PerfDockLayoutTest.run_browser

    def test_latest_never_touches_jump_buttons(self):
        fixture = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS
                   + sessions_ui.CSS + JUMP_CSS + 'body{margin:0}#main{position:fixed;inset:0 auto 0 0;height:100vh}</style><body>'
                   '<main id="main" class="main"><div class="cw"><div class="chat" id="chat"></div>'
                   '<button type="button" class="latest" id="latest" style="display:block">↓ 最新</button>' + PILLS + '</div></main>')
        got = self.run_browser('''let out=[];for(let [width,column,lw] of [[1440,560,0],[1440,700,0],[1440,1000,0],[1440,1000,1],[1000,620,1],[820,820,0],[390,390,0],[320,320,0]]){
await page.setViewportSize({width,height:860});out.push(await page.evaluate(([column,lw])=>{
let m=document.getElementById('main'),w=document.querySelector('.cw');m.style.width=column+'px';w.classList.toggle('lw',!!lw);QTIGHT qtight(w,document.querySelector('.qj'));
let a=document.getElementById('latest').getBoundingClientRect(),shown=[...document.querySelectorAll('.qj button')].map(x=>x.getBoundingClientRect()).filter(r=>r.width);
return [w.getBoundingClientRect().bottom-a.bottom,shown.length,shown.filter(b=>a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom).length]},[column,lw]))}return out;'''.replace('QTIGHT', re.search(r'function qtight\(.*', JUMP_JS)[0]), {'width': 1440, 'height': 860}, fixture)
        self.assertEqual([hits for _, _, hits in got], [0] * 8)
        self.assertEqual([gap for gap, shown, _ in got if shown <= 1], [4] * 3)  # 宽屏刻度条、手机圆点：都落在底下的空带里

    def test_voice_orb_sits_clear_on_phones(self):
        """圆钮在每页同一个点：提问导航排在它左边。"""
        base = re.search(r'--base:calc\(env\(safe-area-inset-bottom\) \+ (\d+)px\)', mini.CSS)[1]
        fixture = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS + sessions_ui.CSS + JUMP_CSS
                   + 'body{margin:0}#main{position:fixed;inset:0 0 auto}</style><body><main id="main" class="main"><div class="cw"><div class="chat"></div>' + PILLS + '</div></main>')
        got = self.run_browser('''let out=[];for(let width of [320,390,820]){await page.setViewportSize({width,height:844});out.push(...await page.evaluate(()=>{
document.documentElement.appendChild(document.createElement('tower-voice'));let orb={left:innerWidth-62,right:innerWidth-18,bottom:innerHeight-BASE,top:innerHeight-BASE-44};
return [74,89].map(say=>{document.getElementById('main').style.height=innerHeight-say-6+'px';let all=[...document.querySelectorAll('.qj button')].map(x=>x.getBoundingClientRect()).filter(r=>r.width);
return [all.length>0,all.filter(r=>r.left<orb.right&&r.right>orb.left&&r.top<orb.bottom&&r.bottom>orb.top).length]})}))}return out;'''.replace('BASE', base), {'width': 390, 'height': 844}, fixture)
        self.assertEqual(got, [[True, 0]] * 6)

    def test_voice_page_fits_every_screen(self):
        """问话、回答、要确认的话都很长，又开着打字框：光球和每个按钮都在屏幕里，互不相压，也不横着溢出。"""
        fixture = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS + voice_css.CSS + '</style><body>'
                   + page.BODY.replace('data-phase="off"', 'data-phase="listening"'))
        got = self.run_browser('''let out=[];for(let [width,height] of [[320,568],[390,844],[844,390],[820,1180],[1280,700]])for(let asks of [false,true]){await page.setViewportSize({width,height});out.push(...await page.evaluate(asks=>{
let id=x=>document.getElementById(x);for(let x of ['stage','status','ctl','typed'])id(x).hidden=false;id('launch').hidden=true;id('stage').className='stage said'+(asks?' asks':'');id('confirm').hidden=!asks;
id('mine').textContent='问'.repeat(200);id('answer').textContent='答'.repeat(900);id('confirmText').textContent='发'.repeat(500);id('phase').textContent='在听，直接说';id('hint').textContent='说完停一下就发出去';id('notice').textContent='';document.getAnimations().forEach(a=>a.cancel());
let main=document.querySelector('main').getBoundingClientRect(),all=['orb','words','mute','type','end',...(asks?['accept','reject']:[])].map(x=>[x,id(x).getBoundingClientRect()]),bad=[];if(asks&&innerHeight<440)all=all.filter(([x])=>!['orb','words'].includes(x));      // 横着拿又要点头：先让出这两样
for(let [x,r] of all){if(!r.width||r.top<0||r.left<0||r.right>innerWidth||r.bottom>main.bottom+.5)bad.push(x+' 出屏');for(let [y,q] of all)if(x<y&&r.left<q.right-.5&&q.left<r.right-.5&&r.top<q.bottom-.5&&q.top<r.bottom-.5)bad.push(x+' 压 '+y)}
id('notice').textContent='没听清，再说一次好吗';let n=id('notice').getBoundingClientRect();for(let [x,r] of all)if(x!=='orb'&&r.left<n.right&&n.left<r.right&&r.top<n.bottom&&n.top<r.bottom)bad.push('提示压 '+x);
if(['mute','type','end'].some(x=>getComputedStyle(id(x).querySelector('span')).display==='none'))bad.push('按钮没了名字');if(innerHeight>440&&id('mine').clientHeight<20)bad.push('问的话看不见');if(!asks&&id('answer').clientHeight<60)bad.push('回答看不见');
if(asks&&id('confirmText').clientHeight<40)bad.push('要发的话看不见');if(document.documentElement.scrollWidth>innerWidth)bad.push('横向溢出');return [[innerWidth,asks,bad]]},asks))}return out;''', {'width': 390, 'height': 844}, fixture)
        self.assertEqual(len(got), 10)
        self.assertEqual([row for row in got if row[2]], [])

    def test_same_ball_in_every_state(self):
        """开着、关着都是同一颗球：位置大小不变，只换样子；平时不写状态，要他动手的才写一句。右下角的圆钮也一样。"""
        phases = ['off', 'starting', 'opening', 'listening', 'hearing', 'recognizing', 'thinking', 'speaking', 'muted', 'standby', 'away', *voice_css.TELL]
        head = '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>:root{--stop:0}' + perf.TOKENS
        look = '''let out=[];for(let name of PHASES){out.push(await page.evaluate(async name=>{let id=x=>document.getElementById(x),main=document.querySelector('main');main.dataset.phase=name;
if(id('launch')){id('ctl').hidden=name==='off';id('launch').hidden=name!=='off'}if(id('bubble'))id('bubble').hidden=false;id('phase').textContent='在听，直接说';id('hint').textContent='说完停一下就发出去';
let orb=id('orb'),ball=id('ball');for(let a of document.getAnimations())a.cancel();ball.style.transition='none';ball.style.transform='none';let r=ball.getBoundingClientRect(),o=orb.getBoundingClientRect(),t=id('phase').getBoundingClientRect(),paint=getComputedStyle(ball,':before');
return [name,[r.left,r.top,r.width,r.height].map(Math.round).join(),o.width>=44&&Math.abs(r.width-o.width*.9)<.2&&Math.abs(r.left+r.width/2-o.left-o.width/2)<.2&&Math.abs(r.top+r.height/2-o.top-o.height/2)<.2,[...orb.querySelectorAll('svg')].filter(one=>one.checkVisibility({opacityProperty:true})).length,t.width>9&&t.height>9,[paint.backgroundImage,paint.opacity,getComputedStyle(ball).filter].join()]},name))}return out;'''.replace('PHASES', json.dumps(phases))
        for name, fixture in (('语音页', head + voice_css.CSS + '</style><body>' + page.BODY), ('圆钮', head + mini.CSS.replace(':host', ':root') + '</style><body>' + mini.BODY)):
            with self.subTest(name):
                got = self.run_browser(look, {'width': 390, 'height': 844}, fixture)
                self.assertEqual(len(got), len(phases))
                self.assertEqual(len({row[1] for row in got}), 1, got)
                self.assertTrue(all(row[2] and not row[3] for row in got), got)
                self.assertEqual([row[0] for row in got if row[4]], list(voice_css.TELL))
                skin = {row[0]: row[5] for row in got}
                self.assertEqual(len({skin[one] for one in ('off', 'listening', 'thinking', 'speaking', 'muted', 'standby', 'denied')}), 7, skin)

    def test_ball_stays_put_while_opening(self):
        """让页面自己的脚本走一遍关着、正在开、开好了还没读到、开着：球一直在原处，中间不冒出「开始对话」。"""
        fixture = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS + voice_css.CSS + '''</style><body data-csrf="t">
<script>window.state={ok:true,running:false,channel:'web',pane_id:null,log:[],tell:true};window.fetch=async u=>{if(/start$/.test(u)){await new Promise(go=>window.opened=go);window.late=1}
if(/voice.m$/.test(u)&&window.late)await new Promise(go=>window.read=go);return {ok:true,status:200,headers:{get:()=>null},json:async()=>/voice.m$/.test(u)?window.state:{ok:true}}}</script>''' + page.BODY + page.JS)
        got = self.run_browser('''let out=[],look=async()=>{await page.waitForTimeout(400);out.push(await page.evaluate(()=>{document.getElementById('hint').textContent='';for(const one of document.getElementById('orb').getAnimations())one.cancel();      // 无头浏览器没有麦克风，那句原因会折行，把球顶开又滑回来：量的是它该停的地方，不是半路
let r=document.getElementById('orb').getBoundingClientRect(),shown=x=>document.getElementById(x).getBoundingClientRect().height>0;return [document.querySelector('main').dataset.phase,Math.round(r.top+r.height/2),shown('begin'),shown('end')]}))};
for(let [width,height] of [[390,844],[320,568],[1280,800]]){await page.setViewportSize({width,height});await page.evaluate(()=>document.getElementById('notice').textContent='');
await look();await page.click('#orb');await look();await page.evaluate(()=>opened());await look();await page.evaluate(()=>{state={...state,running:true,pane_id:'w1:p1'};read();late=0});await look();out.at(-1)[0]='on';await page.evaluate(()=>state={...state,running:false,pane_id:null});await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await page.waitForTimeout(300)}return out;''', {'width': 390, 'height': 844}, fixture)
        for i in range(0, 12, 4):
            self.assertEqual([[row[0], *row[2:]] for row in got[i:i+4]], [['off', True, False], ['starting', False, False], ['starting', False, False], ['on', False, True]], got)
            self.assertEqual(len({row[1] for row in got[i:i+4]}), 1, got)

    @needs('wb_login')
    def test_voice_sheets_can_be_closed_under_a_banner(self):
        from tower_plugins.wb_login import banner
        """顶上正挂着「有号掉登录」的提醒条：小屏上记录和设置的关闭按钮不能被它挡住，光球也要让开（点它能打断）。"""
        fixture = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS + voice_css.CSS + banner.CSS + '</style><body>'
                   + page.BODY + '<div class="tn-wl"><a>WorkBuddy 有 5 个号掉登录<b>去续登</b></a><button>×</button></div>')
        got = self.run_browser('''let out=[];for(let width of [320,390,1280]){await page.setViewportSize({width,height:568});out.push(await page.evaluate(()=>[['past','shutPast'],['panel','shut']].map(([sheet,shut])=>{
let s=document.getElementById(sheet),b=document.getElementById(shut);s.hidden=false;let r=b.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);s.hidden=true;return b.contains(hit)})));out.push(await page.evaluate(()=>{let id=x=>document.getElementById(x);for(let x of ['stage','status','ctl'])id(x).hidden=false;id('launch').hidden=true;id('stage').className='stage said';id('answer').textContent='答'.repeat(900);
document.getAnimations().forEach(a=>a.cancel());return id('orb').getBoundingClientRect().top>=document.querySelector('.tn-wl').getBoundingClientRect().bottom}))}return out;''', {'width': 320, 'height': 568}, fixture)
        self.assertEqual(got, [[True, True], True]*3)

    @needs('issues')
    def test_targets_fill_when_row_is_near_and_keep_pick(self):
        rows = [dict(date='2026-12-22', bl=str(i), issue='x', cause='', fix='') for i in range(80)]
        targets = [dict(name=n, pane=p, agent='claude') for n, p in (('甲', 'w1:p1'), ('工作总管', 'w1:p2'), ('乙', 'w1:p3'))]
        body = '<section>' + ''.join(issues_ui._ledger_row(row, targets) for row in rows) + '</section>' + send.template(targets)
        fixture = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS
                   + issues_ui.CSS + '</style><body data-csrf="t"><main id="ip-root">' + body + '</main>' + send.JS)
        # 等填好而不是等固定时长：机器忙时 200 毫秒不够，会误报
        got = self.run_browser('''let filled=which=>page.waitForFunction(w=>{let a=[...document.querySelectorAll('select.ip-target')];return a.at(w).options.length>0},which,{timeout:10000});
await filled(0);
let state=()=>page.evaluate(()=>{let a=[...document.querySelectorAll('select.ip-target')];return [a.filter(s=>s.options.length).length,a[0].value,a[79].options.length,a[0].getBoundingClientRect().width]});
let out=[await state()];
await page.locator('select.ip-target').first().selectOption('w1:p3');
await page.evaluate(()=>scrollTo(0,document.body.scrollHeight));await filled(-1);
out.push(await page.evaluate(()=>{let s=[...document.querySelectorAll('select.ip-target')].pop();return [s.options.length,s.value]}));
await page.evaluate(()=>{scrollTo(0,0);let r=document.getElementById('ip-root');r.innerHTML=r.innerHTML.replace(/<option[^]*?<\\/option>(?=[^]*<template)/g,'')});await filled(0);
out.push((await state()).slice(0,2));
await page.evaluate(()=>{let b=[...document.querySelectorAll('.ip-send')].pop();b.click()});
out.push(await page.evaluate(()=>!!document.querySelector('.ip-dlg textarea')));return out;''', {'width': 390, 'height': 844}, fixture)
        first, scrolled, refreshed, dialog = got
        self.assertTrue(0 < first[0] < 40, first)      # 只生成看得见附近的
        self.assertEqual((first[1], first[2]), ('w1:p2', 0))  # 默认工作总管；最远那行还没生成
        self.assertEqual(scrolled, [3, 'w1:p3'])       # 滚到才生成，并跟上刚才手选的接收方
        self.assertEqual(refreshed[1], 'w1:p3')        # 轮询整段换新后仍保留手选
        self.assertTrue(dialog)                        # 还没生成名单的行直接点发送也能用


if __name__ == '__main__':
    unittest.main()
