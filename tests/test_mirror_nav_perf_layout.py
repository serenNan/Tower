"""会话性能圆圈跟随常驻右栏；没有右栏时沿用输入框定位。"""
import unittest

from tests import test_mirror_nav_perf as perf
from tests import feature_file
import tower_app.features.web.chat.mirror_ui_a as mirror_ui_a
from tower_app.features.web.chat.mirror_ui_diff import DIFF_CSS
from tower_app.features.web.chat.mirror_sessions_ui import CSS as SESSION_CSS
from tower_app.features.web.chat.mirror_ui_fold import FOLD_CSS
from tower_app.features.web.core import mirror_ui_morebtn as more
from tower_app.features.web.chat.mirror_ui_mat import MAT_CSS
from tower_plugins.machine import ui as machine_ui


# 等滑动动画真的播完、再过两帧：电脑忙的时候，固定等几百毫秒会量到半路上的位置
SETTLE = '''const settle=page=>page.evaluate(async()=>{const frame=()=>new Promise(done=>requestAnimationFrame(done));await frame();
await Promise.all(document.getAnimations().filter(a=>a.effect.getComputedTiming().endTime<5000).map(a=>a.finished.catch(()=>{})));await frame();await frame();await frame()});
'''


def status_js():
    """真的状态行脚本（到整页拖入那段为止），不另写一份。"""
    js = mirror_ui_a.JS
    return js[js.index('function stSpan('):js.index('// ---- 整页拖入文件')]


@unittest.skipUnless(perf.NODE, '需要 node')
class PerfComposerLayoutTest(unittest.TestCase):
    run_browser = perf.PerfDockLayoutTest.run_browser

    def rail_fixture(self):
        return ('<!doctype html><style>' + perf.TOKENS + perf.nav.CSS + machine_ui.CSS
                + MAT_CSS + DIFF_CSS + FOLD_CSS
                + '*{box-sizing:border-box}body{margin:0}.main{position:fixed;inset:60px 0 0 64px}'
                '.say{position:absolute;left:16px;right:336px;bottom:0;height:60px;margin-bottom:2px}'
                '.tail{height:24px}</style><body>'
                '<script>window.fetch=()=>new Promise(()=>{});</script>'
                '<main id="main" class="main railon"><form class="say"></form>'
                '<aside id="rail" class="rail"><div style="height:1800px">任务、改动、资料</div>'
                '<button class="tail">末条任务</button></aside></main>'
                '<aside id="mat" class="mat"><div class="mbody">抽屉资料</div></aside>'
                + machine_ui.HTML + machine_ui.JS)

    def test_rail_tracks_geometry_fold_hidden_replacement_and_removal(self):
        got = self.run_browser(SETTLE + '''async function state(){await page.waitForTimeout(320);await settle(page);return await page.evaluate(()=>{
let g=document.getElementById('tn-perf'),d=g.getBoundingClientRect(),r=document.getElementById('rail'),a=r&&r.getBoundingClientRect(),f=document.querySelector('.say').getBoundingClientRect();
if(getComputedStyle(g).display==='none')return ['hidden'];return document.body.classList.contains('tn-perf-below')?['composer',d.right-f.right,innerHeight-d.bottom]:['rail',a.right-d.right,a.bottom-d.bottom]})}
let states=[await state()];await page.locator('#rail').evaluate(r=>r.style.width='380px');states.push(await state());
await page.locator('#rail').evaluate(r=>{r.style.bottom='70px';r.style.right='24px'});states.push(await state());
await page.evaluate(()=>document.body.classList.add('nofr'));states.push(await state());
await page.evaluate(()=>document.body.classList.remove('nofr'));states.push(await state());
await page.locator('#rail').evaluate(r=>r.hidden=true);states.push(await state());
await page.locator('#rail').evaluate(r=>r.hidden=false);states.push(await state());
await page.locator('#rail').evaluate(r=>r.style.display='none');states.push(await state());
await page.locator('#rail').evaluate(r=>r.style.display='');states.push(await state());
await page.locator('#rail').evaluate(r=>r.replaceWith(r.cloneNode(true)));states.push(await state());
await page.locator('#rail').evaluate(r=>r.remove());states.push(await state());return states;''',
                               {'width': 1440, 'height': 900}, self.rail_fixture())
        rail, fallback = ['rail', 8, 8], ['composer', 0, 4]
        # 右栏折起（nofr）时圆点整个隐藏，展开即恢复
        self.assertEqual(got, [rail, rail, rail, ['hidden'], rail, fallback, rail,
                               fallback, rail, rail, fallback])

    def test_drawer_at_1024_and_portrait_do_not_replace_composer_anchor(self):
        got = self.run_browser('''let states=[];
for(let viewport of [{width:1024,height:768},{width:1200,height:1400}]){
await page.setViewportSize(viewport);
for(let opened of [false,true]){await page.evaluate(opened=>document.body.classList.toggle('matopen',opened),opened);await page.waitForTimeout(320);
states.push(await page.evaluate(()=>{let d=document.getElementById('tn-perf').getBoundingClientRect(),f=document.querySelector('.say').getBoundingClientRect();return [d.right-f.right,innerHeight-d.bottom,document.body.classList.contains('tn-perf-below')]}))}}
await page.setViewportSize({width:899,height:844});
await page.evaluate(()=>{document.documentElement.dataset.tabs='docs orders quota';window.dispatchEvent(new Event('resize'))});
await page.waitForTimeout(320);
let phone=await page.evaluate(()=>{let g=document.getElementById('tn-perf'),r=g.getBoundingClientRect();return [getComputedStyle(g.querySelector('summary')).display,r.width,r.height,document.body.classList.contains('tn-perf-below')]});
return {states,phone};''', {'width': 1024, 'height': 768}, self.rail_fixture())
        self.assertEqual(got['states'], [[0, 4, True]] * 4)
        self.assertEqual(got['phone'], ['none', 0, 0, False])  # 899 宽及以下手机不再有圆点

    def phone_fixture(self):
        menu = '<div class="head hm"><details class="menu"><summary>更多</summary><div class="pop">' + more.items() + '</div></details></div>'
        return ('<!doctype html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' + perf.nav.dock.HEAD
                + '<style>' + perf.TOKENS + SESSION_CSS + perf.nav.CSS + machine_ui.CSS
                + '</style></head><body><script>window.fetch=()=>new Promise(()=>{});var mounts=[],hooks=[],hits=[],c=null,P=null;function $(i){return document.getElementById(i)}function showFiles(){hits.push("改动")}</script>'
                + '<nav class="tn sec">' + perf.nav.dock.BTN + '</nav>' + menu
                + '<main id="main" class="main" style="position:fixed;inset:120px 0 0;display:flex;flex-direction:column;justify-content:flex-end">'
                '<form class="say"><textarea rows="1"></textarea><button type="submit">发</button></form>'
                '<div class="stbar" id="stbar" hidden></div></main>'
                "<script>document.querySelector('.say').onsubmit=e=>{e.preventDefault();hits.push('发送')};"
                + status_js() + more.JS + "mounts.forEach(f=>f());stSet({session_git:{project:'Tower',branch:'main',dirty:1,add:160,del:1}})</script>"
                + machine_ui.HTML + machine_ui.JS + perf.nav.phone.JS + perf.nav.dock.JS)

    def test_phone_tap_around_send_opens_no_panel(self):
        """手机不再摆性能圆点：点发送按钮或状态行都不开机器状态；从「···→全部功能→机器状态」能进。"""
        got = self.run_browser('''let b=await page.locator('.say button').boundingBox(),t=await page.locator('#stbar .br').boundingBox(),x=b.x+b.width/2;
let open=()=>page.evaluate(()=>document.getElementById('tn-perf').open);
await page.touchscreen.tap(x,b.y+b.height-1);await page.touchscreen.tap(x,843);
let near=[await page.evaluate(()=>hits.splice(0)),await open(),await page.evaluate(()=>getComputedStyle(document.querySelector('#tn-perf>summary')).display)];
await page.touchscreen.tap(t.x+5,t.y+t.height/2);let text=await page.evaluate(()=>hits.splice(0));
await page.locator('.head .menu>summary').tap();await page.waitForTimeout(300);await page.locator('.mproxy[data-m=all]').tap();await page.waitForTimeout(100);
await page.locator('.ta-r[data-do=perf]').tap();await page.waitForTimeout(100);let menu=await open();
await page.locator('.tn-perf-close').tap();let shut=await open(),hidden=[];
for(let width of [393,820])for(let h of [false,true]){await page.setViewportSize({width,height:852});await page.evaluate(h=>document.getElementById('stbar').hidden=h,h);await page.waitForTimeout(150);
hidden.push(await page.evaluate(()=>[getComputedStyle(document.querySelector('#tn-perf>summary')).display,document.body.classList.contains('tn-perf-below')]))}
return [near,text,menu,shut,hidden];''', {'width': 393, 'height': 852}, self.phone_fixture(), phone=True)
        self.assertEqual(got, [[['发送'], False, 'none'], [], True, False, [['none', False]] * 4])

    @unittest.skipUnless(feature_file.has('steward'), '没装管家')
    def test_steward_phone_dot_sits_in_its_own_slot_beside_the_tabs(self):
        """管家页手机（<900px）不再单独摆机器状态圆点，底栏三格完整铺开。"""
        from tests import test_mirror_steward_page as steward
        got = self.run_browser(SETTLE + '''let out=[];for(let width of [320,393,820]){await page.setViewportSize({width,height:852});await page.waitForTimeout(150);
out.push(await page.evaluate(()=>{let g=document.getElementById('tn-perf'),d=g.getBoundingClientRect(),b=[...document.querySelectorAll('.st-tabbar button')];
return [b.length,getComputedStyle(g.querySelector('summary')).display,d.width,d.height]}))}
return out;''', {'width': 393, 'height': 852}, steward.page_mod.page('T', steward.bound()), phone=True)
        self.assertEqual(got, [[3, 'none', 0, 0]] * 3)
