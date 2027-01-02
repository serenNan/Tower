"""用真实滚动容器验证浮窗收起、会话往返及贴底跟随。"""
import unittest

from tests.test_mirror_browser import browser, ui
from tests.test_mirror_model_line_layout import fixture
from tests import test_mirror_nav_perf as perf
from tower_app.features.web.chat.mirror_float_reading import JS as FLOAT_JS
from tower_app.features.web.chat.mirror_ui_order import ORDER_JS


class FloatReadingTest(unittest.TestCase):
    def test_reopen_and_return_restore_each_sessions_message(self):
        self.assertEqual(self.walk("TowerApp/1.0"), [-15, -15, -15, -15, 0, True])

    def test_new_shell_keeps_the_place_after_the_window_is_gone(self):
        self.assertEqual(self.walk("TowerLite/0.1", "return localStorage.getItem('tower-float-reading:a')!==null&&!sessionStorage.length"), True)

    def walk(self, agent, ask=None):
        boot = """
        Object.defineProperty(navigator,'userAgent',{value:'AGENT'});
        var c, P, stick, btn, unseen, hooks=[], mounts=[], HGEN=0, FEED='/feed', moreOld=true,loading=false;
        async function fetch(){return {ok:true,json:async()=>({msgs:Array.from({length:12},(_,i)=>({id:'m'+i,html:row(i)})),more:false})}}
        function gap(){return c.scrollHeight-c.clientHeight-c.scrollTop}
        function sync(){}
        function rwReconcile(){} function swap(){return false} function upd(){}
        function restore(){} function deco(){}
        function row(i){return '<div class="b ai" style="flex:none;height:90px" data-id="m'+i+'">'+i+'</div>'}
        function enter(p,first=0){
          const next=document.querySelector('#chat').cloneNode(false);
          document.querySelector('#chat').replaceWith(next);c=next;P=p;HGEN++;stick=true;unseen=0;loading=false;moreOld=true;
          c.innerHTML=Array.from({length:30-first},(_,i)=>row(i+first)).join('');
          down();mounts.forEach(fn=>fn());down();
        }
        """.replace("AGENT", agent)
        down = 'function down(' + ui.JS.split('function down(', 1)[1].split('\n', 1)[0]
        history = 'var TOUCH=false' + ui.JS.split('var TOUCH=false', 1)[1].split('function add(', 1)[0]
        add = 'function add(' + ui.JS.split('function add(', 1)[1].split('hooks.push', 1)[0]
        markup = fixture().replace('</body>', '<script>(function(){' + boot + down + history + ORDER_JS + add + browser.JS + FLOAT_JS
                                   + ';window.enter=enter;window.appendRow=i=>add([{id:"m"+i,html:row(i)}],true);window.pollCard=()=>{if(gap()<=80)down(false)};'
                                   + 'enter("a");})();</script></body>')
        got = perf.PerfDockLayoutTest.run_browser(self, """
const settle=()=>page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
const float=async on=>{await page.evaluate(on=>document.documentElement.classList.toggle('mac-session-float',on),on);await settle()};
const distance=()=>page.locator('[data-id=m9]').evaluate(el=>Math.round(el.getBoundingClientRect().top-document.querySelector('#chat').getBoundingClientRect().top));
await float(true);
await page.locator('[data-id=m9]').evaluate(el=>document.querySelector('#chat').scrollTop+=el.getBoundingClientRect().top-document.querySelector('#chat').getBoundingClientRect().top+15);
await settle();const start=await distance();
await page.evaluate(()=>appendRow(30));await settle();const afterNew=await distance();
await float(false);
await page.locator('#chat').evaluate(el=>el.scrollTop=el.scrollHeight);await settle();
await float(true);const reopened=await distance();
await page.evaluate(()=>enter('b'));await settle();
await page.evaluate(()=>appendRow(30));await settle();
const bottom=await page.locator('#chat').evaluate(el=>el.scrollHeight-el.clientHeight-el.scrollTop);
await page.locator('#chat').evaluate(el=>el.scrollTop-=25);await settle();
const near=await page.locator('#chat').evaluate(el=>el.scrollTop);
await page.evaluate(()=>pollCard());
await page.evaluate(()=>appendRow(31));await settle();
const stayed=await page.locator('#chat').evaluate((el,top)=>el.scrollTop===top,near);
await page.evaluate(()=>enter('a',12));await settle();
ASK
return [start,afterNew,reopened,await distance(),bottom,stayed];
""".replace("ASK", f"await page.waitForTimeout(400);return page.evaluate(()=>{{{ask}}});" if ask else ""), {'width': 940, 'height': 560}, markup)
        return got
