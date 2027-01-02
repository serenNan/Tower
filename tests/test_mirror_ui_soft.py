"""柔和出现：新内容只淡入、不挪位置；快的时候不露「读取中」；减弱动态效果时都不演；右栏和侧格不把对话挤来挤去。"""
import json
import re
import shutil
import unittest

from tests.test_mirror_ui_smooth_switch import node
from tests import test_mirror_nav_perf as perf
from tower_app.features.web.chat import mirror_sessions_ui as ui
from tower_app.features.web.chat.mirror_ui_diff import DIFF_JS
from tower_app.features.web.core import mirror_settings, mirror_ui_soft as soft
from tower_app.features.web.core.ui_theme import TOKENS

PAGE = ('<!doctype html><html><head><meta charset="utf-8"><style>' + TOKENS + ui.CSS + '</style>' + soft.HEAD + '</head><body><div class="wrap"><div class="main" id="main" style="flex:none;width:1300px">'
        '<div class="cw"><div class="chat" id="chat">正文</div></div><div class="rail" id="rail"></div></div></div></body></html>')


@unittest.skipUnless(shutil.which("node"), "需要 node")
class Soft(unittest.TestCase):
    def ask(self, js, motion=True):
        pre = "" if motion else "await page.emulateMedia({reducedMotion:'reduce'});"
        return perf.PerfDockLayoutTest.run_browser(self, pre + "return await page.evaluate(async()=>{const q=s=>document.querySelector(s),wait=t=>new Promise(r=>setTimeout(r,t));" + js + "});",
                                                   {"width": 1440, "height": 900}, PAGE)

    def test_fades_without_moving_and_cleans_up(self):
        got = self.ask("const e=q('#chat'),on=tnSoft(e,.25),a=e.getAnimations()[0],k=a.effect.getKeyframes().map(x=>[x.opacity,x.transform||'']),d=a.effect.getTiming().duration;"
                       "for(let i=0;i<100&&e.classList.contains('soft-in');i++)await wait(30);return [on,k,d,e.className,e.style.cssText]")
        self.assertEqual(got, [True, [["0.25", ""], ["1", ""]], 160, "chat", ""])

    def test_waits_for_the_first_frame_before_playing(self):
        """换完会话第一帧要算很久：这段时间不能算进淡入里，否则画面出来时已经演完了。"""
        got = self.ask("const e=q('#chat');tnSoft(e,.25);const a=e.getAnimations()[0];for(const t=performance.now();performance.now()-t<110;);"
                       "const first=await new Promise(r=>requestAnimationFrame(()=>r([a.currentTime,+getComputedStyle(e).opacity])));for(let i=0;i<100&&e.classList.contains('soft-in');i++)await wait(30);return [first,e.className,e.style.cssText]")
        self.assertEqual(got, [[0, 0.25], "chat", ""])

    def test_redrawn_halfway_carries_on_instead_of_jumping(self):
        got = self.ask("const e=q('#chat');const on=tnSoft(e,0,Date.now()-75),t=e.getAnimations()[0].currentTime-e.getAnimations()[0].effect.getTiming().delay;e.className='chat';return [on,t>=70&&t<120,tnSoft(e,0,Date.now()-500),e.className]")
        self.assertEqual(got, [True, True, False, "chat"])

    def test_reduced_motion_plays_nothing(self):
        got = self.ask("const e=q('#chat'),on=tnSoft(e);return [on,e.className,e.getAnimations().length]", motion=False)
        self.assertEqual(got, [False, "chat", 0])

    def test_waiting_words_stay_hidden_while_fast(self):
        js = "const e=document.createElement('p');e.className='soft-wait';e.textContent='读取中…';document.body.append(e);const v=()=>getComputedStyle(e).visibility,a=v();await wait(200);const b=v();await wait(500);return [a,b,v(),getComputedStyle(e).opacity]"
        for motion in (True, False):
            with self.subTest(motion=motion):
                self.assertEqual(self.ask(js, motion), ["hidden", "hidden", "visible", "1"])

    def test_rail_takes_its_place_at_once_and_slides_only_when_folded_by_hand(self):
        js = "const m=q('#main'),w=()=>Math.round(q('.cw').getBoundingClientRect().width);document.body.className='%s';const a=w();m.classList.add('railon');const b=w();for(let i=0;i<30&&a-w()<320;i++)await wait(50);return [a-b,a-w()]"
        self.assertEqual(self.ask(js % ""), [320, 320])
        at_once, settled = self.ask(js % "rail-go")
        self.assertLess(at_once, 320)
        self.assertEqual(settled, 320)

    def test_only_sections_with_fresh_content_fade(self):
        part = DIFF_JS[DIFF_JS.index("var RAT={}"):DIFF_JS.index("function rail(){")]
        got = self.ask("const $=i=>document.getElementById(i),railHold=()=>{},swapHtml=(e,h)=>{if(e.dataset.h===h)return;e.innerHTML=h;e.dataset.h=h};" + part +
                       "const s=(k,t)=>`<section class=\"rsec\" data-sec=\"${k}\">${t}</section>`,r=$('rail'),on=()=>[...r.querySelectorAll('.soft-in')].map(x=>x.dataset.sec),out=[];"
                       "railSet(r,s('a','甲')+s('g','<i class=\"soft-wait\">读取中</i>'),false);out.push(on());await wait(250);railSet(r,s('a','甲二')+s('g','<i class=\"soft-wait\">读取中</i>'),false);out.push(on());"
                       "railSet(r,s('a','甲二')+s('g','改动'),false);out.push(on());railSet(r,s('a','甲三')+s('g','改动'),false);out.push(on());await wait(250);railSet(r,s('a','甲')+s('g','改动二'),false);out.push(on());return out")
        self.assertEqual(got, [["a"], [], ["g"], ["g"], []])

    def test_every_page_carries_it_and_sizes_come_from_shared_variables(self):
        self.assertIn(soft.HEAD[:40], mirror_settings.inject("<html><head></head><body></body></html>"))
        for name in ("--soft", "--soft-ease", "--soft-wait"):
            self.assertIn(name + ":", TOKENS)
        self.assertIsNone(re.search(r"cubic-bezier|\.\d+s", soft.CSS))


@unittest.skipUnless(shutil.which("node"), "需要 node")
class RailHold(unittest.TestCase):
    def test_place_is_kept_only_when_the_rail_was_open_last_time(self):
        from tower_app.features.web.chat.mirror_ui_railsize import HEAD
        code = re.sub(r"</?script>", "", HEAD)
        run = ("const go=(path,box)=>{const set={},document={documentElement:{dataset:{},style:{setProperty:(k,v)=>{set[k]=v}}}},location={pathname:path},localStorage={getItem:k=>box[k]??null};" + code +
               ";return [document.documentElement.dataset.railhold||'',set['--rw']||'']};const on={'tower-rail-on':'1'};"
               "console.log(JSON.stringify([go('/s/w1%3Ap1',on),go('/s/w1%3Ap1',{...on,'tower-rail-w':'400'}),go('/s/w1%3Ap1',{}),go('/s',on),go('/s/w1%3Ap1',{...on,'tower-fold-sessions':'{\"w1:p1\":{\"r\":1}}'}),go('/s/%',on)]))")
        self.assertEqual(node(run), [["1", ""], ["1", "400px"], ["", ""], ["", ""], ["", ""], ["", ""]])

    def test_kept_place_is_given_back(self):
        """右栏摆出来就撤；先空着、随后才有内容的不提前撤；没有右栏或一直没内容也会撤，不留一块空白。"""
        part = DIFF_JS[DIFF_JS.index("var RHOLD=null"):DIFF_JS.index("var RAT={}")]
        got = node("const go=(rail,acts)=>{const d={dataset:{railhold:'1'}},box={},late=[],mounts=[];new Function('document','localStorage','setTimeout','mounts','$','RAIL','acts','late',"
                   + json.dumps(part, ensure_ascii=False) + "+';mounts.forEach(f=>f());acts.forEach(x=>railHold(x))')({documentElement:d},{setItem:(k,v)=>{box[k]=v}},f=>late.push(f),mounts,()=>rail,()=>true,acts,late);"
                   "const now=!!d.dataset.railhold;late.forEach(f=>f());return [now,!!d.dataset.railhold,box['tower-rail-on']||'']};"
                   "console.log(JSON.stringify([go({},[true]),go({},[false]),go({},[false,true]),go(null,[])]))")
        self.assertEqual(got, [[False, False, "1"], [True, False, "0"], [False, False, "1"], [False, False, ""]])


if __name__ == "__main__":
    unittest.main()
