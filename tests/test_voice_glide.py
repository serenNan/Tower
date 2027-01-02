"""语音球换页、换地方、换样子都是接着变，不是一下子没了又冒出来：真页面、真脚本，浏览器补间的那段只看名字和时长。"""
import json
import re
import unittest
from pathlib import Path

from tests import test_mirror_nav_perf as perf
from tower_app.features.web.core import mirror_settings
from tower_plugins.voice.ui import mirror_voice_glide as glide, mirror_voice_mini as mini, mirror_voice_page as voice

FETCH = ('<script>window.asked=[];window.fetch=async(url,o)=>{asked.push(url);return {ok:true,status:200,headers:{get:()=>null},json:async()=>({ok:true,running:true,channel:"web",pane_id:"w1:p1",log:[],active:null})}}</script>')
PAGE = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS + 'body{margin:0}</style>' + FETCH + glide.HEAD + '<body data-csrf="t">')
SMALL, VOICE = PAGE + mini.LOADER, PAGE + '<style>' + voice.CSS + '</style>' + voice.BODY + voice.JS
# 大球还没解析到就开画了：正文晚一步才来
EARLY = PAGE + '<script>window.build=()=>document.body.insertAdjacentHTML("beforeend",' + json.dumps('<style>' + voice.CSS + '</style>' + voice.BODY).replace('</', '<\\/') + ')</script>'
OPEN = 'const EARLY=' + json.dumps(EARLY) + ',PAGES=' + json.dumps({'/voice': VOICE, '/voice/log': PAGE, '/': SMALL}) + ';let hold=false,waiting=[];const MINI=' + json.dumps(mini.JS) + r''';
await page.route('http://tower.test/**',async one=>{const path=new URL(one.request().url()).pathname;if(path==='/voice/mini.js'){if(hold)await new Promise(done=>waiting.push(done));return one.fulfill({contentType:'text/javascript; charset=utf-8',body:MINI}).catch(()=>{})}
 return one.fulfill({contentType:'text/html; charset=utf-8',body:PAGES[path]||PAGES['/']})});
const open=async(path,ready=true)=>{await page.goto('http://tower.test'+path);if(ready)await page.waitForFunction(()=>document.querySelector('tower-voice,main.voice'));await page.waitForTimeout(ready?350:80);
 if(ready)await page.waitForFunction(()=>{const orb=document.querySelector('tower-voice')?.shadowRoot.getElementById('orb')||document.getElementById('orb');return !orb?.getAnimations().length})},letGo=async()=>{hold=false;waiting.splice(0).forEach(done=>done());await page.waitForFunction(()=>document.querySelector('tower-voice'));await page.waitForTimeout(60)};
const look=()=>page.evaluate(()=>{const one=document.querySelector('tower-ball'),real=document.querySelector('tower-voice'),orb=real?.shadowRoot.getElementById('orb')||document.getElementById('orb'),at=x=>{if(!x)return null;const r=x.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2,r.width].map(Math.round)};
 return {stand:at(one),phase:one?.shadowRoot.querySelector('main').dataset.phase,ball:at(orb),real:(real?.shadowRoot.querySelector('main')||document.querySelector('main.voice'))?.dataset.phase,names:[one,orb].filter(Boolean).map(x=>getComputedStyle(x).viewTransitionName)}});
const out={};'''
SIZES = {'电脑': ({'width': 1280, 'height': 800}, False), '手机': ({'width': 390, 'height': 844}, True)}


class VoiceGlide(unittest.TestCase):
    run_browser = perf.PerfDockLayoutTest.run_browser

    def go(self, act, kind='手机'):
        size, phone = SIZES[kind]
        return self.run_browser(OPEN + act + 'return out;', size, phone=phone)

    def test_the_ball_is_there_from_the_first_frame(self):
        """换到别的页，脚本还没到：球已经在原处，样子和上一页一样；脚本到了当场换成真的，不挪不跳。"""
        for kind in SIZES:
            with self.subTest(kind):
                got = self.go('''await open('/s');out.was=await look();hold=true;await open('/s',false);out.early=await look();await letGo();out.late=await look();
await page.evaluate(()=>localStorage.setItem('tower.voice.place','[0.3,0.6]'));hold=true;await open('/todo',false);out.moved=await look();await letGo();out.stay=await look();
await open('/voice');out.voice=await look();hold=true;await open('/s',false);out.back=await look();await letGo();out.end=await look();''', kind)
                self.assertIsNone(got['was']['stand'], '刚打开、前面没有球：不顶')
                self.assertEqual((got['early']['stand'], got['early']['phase'], got['early']['ball']), (got['was']['ball'], got['was']['real'], None))
                self.assertEqual((got['late']['stand'], got['late']['ball']), (None, got['was']['ball']))
                for before, after in (('moved', 'stay'), ('back', 'end')):
                    self.assertEqual((got[before]['stand'], got[after]['stand']), (got[after]['ball'], None), '用户放在哪就在哪')
                self.assertEqual({name for step in got.values() for name in step['names']}, {'tower-orb'}, '两边同名，浏览器才会把它们当同一颗')
                self.assertGreater(got['voice']['ball'][2], got['end']['ball'][2] * 2)

    def test_what_happens_before_the_script_comes(self):
        """顶着的那颗点得动；又换一页也不断；记录页没有小球，不留一颗在那儿；Mac 上有悬浮的那颗时页面里不顶。"""
        got = self.go('''await open('/s');hold=true;await open('/s',false);await open('/todo',false);out.twice=!!(await look()).stand;
await page.locator('tower-ball').click();await letGo();out.tapped=await page.evaluate(()=>[localStorage.getItem('tower.voice.here'),asked.some(url=>url.startsWith('/voice/m'))]);
hold=true;await open('/voice/log',false);out.log=!!(await look()).stand;await open('/s',false);out.after=!!(await look()).stand;await page.evaluate(()=>localStorage.setItem('tower.voice.out','1'));await open('/todo',false);out.out=[!!(await look()).stand,await page.evaluate(()=>document.documentElement.style.getPropertyValue('--orb-name'))];''')
        self.assertEqual((got['twice'], got['log'], got['after'], got['out']), (True, False, True, [False, 'none']))
        self.assertTrue(got['tapped'][1], '点了就算点了球')

    def test_the_floating_ball_on_the_mac_takes_over(self):
        """Mac 上有悬浮的那颗：外壳在语音页上会把标记清掉，离开时页面里也不能再顶一颗、往页面里飞。关掉悬浮就照旧。"""
        got = self.go("""const name=()=>page.evaluate(()=>document.documentElement.style.getPropertyValue('--orb-name')),mark=on=>page.evaluate(on=>localStorage.setItem('tower.voice.out',on),on);
await open('/s');await mark('1');await open('/voice');out.big=await name();await mark('');hold=true;await open('/s',false);out.left=[!!(await look()).stand,await name()];
await mark('1');await open('/todo',false);await mark('');await letGo();await open('/s');hold=true;await open('/todo',false);out.off=[!!(await look()).stand,await name()];
await letGo();await mark('1');await page.evaluate(()=>localStorage.setItem('tower.voice.fly',Date.now()));await open('/voice');const seen=()=>page.evaluate(()=>getComputedStyle(document.getElementById('orb')).visibility);out.veiled=await seen();await page.evaluate(()=>__tnBall.veil(false));out.shown=await seen();await page.reload();await page.waitForTimeout(200);out.again=await seen();""", '电脑')
        self.assertEqual((got['big'], got['left']), ('none', [False, 'none']))
        self.assertEqual(got['off'], [True, ''])
        self.assertEqual((got['veiled'], got['shown'], got['again']), ('hidden', 'visible', 'visible'), '外壳说正飞着才藏，揭开就露出来，刷新不再藏')

    def test_the_mac_shell_flies_the_same_way(self):
        """Mac 外壳量落点时大球正从小放大着出来：要照摆好的大小算，不然落地猛地变大。快慢和网页里的一样，慢慢起步。"""
        shell = (Path(__file__).parents[1] / 'ios/TowerMirror/Sources/Mac/VoiceBallFlight.swift').read_text()
        measure = re.search(r'static let measure = """(.*?)"""', shell, re.S)[1]
        got = self.go("""await open('/voice');Object.assign(out,await page.evaluate(async code=>{const orb=document.getElementById('orb'),still=orb.getBoundingClientRect(),run=new (Object.getPrototypeOf(async()=>{}).constructor)('name','wait',code);
__tnBall.veil(true);const grow=orb.animate([{transform:'scale(.6)'},{}],{duration:1000});grow.pause();const at=await run('orb',true);grow.cancel();return {still:[still.left,still.top,still.width].map(Math.round),at:at.map(Math.round)}},""" + json.dumps(measure) + """));""")
        self.assertEqual(got['at'], got['still'])
        self.assertIn(f'seconds = {float(glide.FLY[:-1])},', shell)
        self.assertIn(f"controlPoints: {glide.FAR[13:-1].replace('.', '0.').replace(',', ', ')})", shell)

    def test_mac_waits_for_answer_layout_before_landing(self):
        shell = (Path(__file__).parents[1] / 'ios/TowerMirror/Sources/Mac/VoiceBallFlight.swift').read_text()
        code = re.search(r'static let measure = """(.*?)"""', shell, re.S)[1]
        got = self.go("""await open('/s');await page.evaluate(()=>sessionStorage.setItem('tower.voice.fly',Date.now()));
PAGES['/voice']=PAGES['/voice'].replace('<main class="voice"',`<script>const oldFetch=fetch;window.fetch=async(url,o)=>{
 const res=await oldFetch(url,o);if(url!='/voice/m')return res;
 await new Promise(done=>window.releaseReply=done);const data=await res.json();
 return {...res,json:async()=>({...data,log:[{role:'bot',text:'打开录屏了。',id:1}]})}}</script><main class="voice"`);
await open('/voice',false);await page.waitForFunction(()=>window.releaseReply);
Object.assign(out,await page.evaluate(async code=>{
const orb=document.getElementById('orb'),hidden=getComputedStyle(orb).visibility;
const run=new (Object.getPrototypeOf(async()=>{}).constructor)('name','wait',code);
const landing=run('orb',true);await new Promise(r=>setTimeout(r,400));releaseReply();
const at=await landing;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
const extra=orb.getAnimations().length;for(const a of orb.getAnimations())a.finish();const r=orb.getBoundingClientRect();
__tnBall.layoutReady=false;const timeout=await run('orb',true);return {hidden,extra,timeout,at:at?.map(Math.round),actual:[r.left,r.top,r.width].map(Math.round)}} ,""" + json.dumps(code) + """));""", '电脑')
        self.assertEqual((got['hidden'], got['extra']), ('hidden', 0))
        self.assertIsNone(got['timeout'])
        self.assertEqual(got['actual'][2], 92)
        self.assertEqual(got['at'], got['actual'])

    def test_nothing_is_swapped_in_mid_flight(self):
        """正跨页飞着：顶着的那颗撤了，浏览器就把整段掐断。要等落了地才换；电脑忙、大球还没解析到就先画了的，也先顶一颗。"""
        fly = "await page.evaluate(()=>{const turn=new Event('pagereveal');turn.viewTransition={finished:new Promise(done=>window.arriveNow=done)};dispatchEvent(turn)});"
        got = self.go("""await open('/voice');const big=(await look()).ball;await open('/s');out.home=(await look()).ball;
await page.addInitScript(()=>{for(const kind of ['pagereveal'])addEventListener(kind,event=>{if(!event.viewTransition)event.stopImmediatePropagation()},true)});
hold=true;await open('/s',false);"""+fly+"""await letGo();const seen=()=>page.evaluate(()=>{const one=document.querySelector('tower-voice')?.shadowRoot.getElementById('orb')||document.getElementById('orb');return one&&getComputedStyle(one).visibility});
out.mid=[(await look()).stand,await seen()];await page.evaluate(()=>arriveNow());await page.waitForTimeout(30);out.done=[(await look()).stand,await seen()];
PAGES['/voice']=EARLY;await open('/voice',false);"""+fly+"""out.early=[(await look()).stand,big];await page.evaluate(()=>build());await page.waitForTimeout(80);out.both=await seen();await page.evaluate(()=>arriveNow());await page.waitForTimeout(30);out.end=[(await look()).stand,await seen()];""")
        self.assertEqual(got['mid'], [got['home'], 'hidden'])
        self.assertEqual(got['done'], [None, 'visible'])
        self.assertEqual(got['early'][0], got['early'][1], '上回大球在哪就顶在哪')
        self.assertEqual((got['both'], got['end']), ('hidden', [None, 'visible']))

    def test_moves_on_one_page_slide(self):
        """语音页出了字：球从刚才的地方、刚才那么大滑过去；滑到一半又变，从半路接着；停下来什么都不跑。改窗口大小直接到位。"""
        got = self.go('''await open('/voice');Object.assign(out,await page.evaluate(async()=>{
const orb=document.getElementById('orb'),stage=document.getElementById('stage'),mine=document.getElementById('mine'),frame=()=>new Promise(done=>requestAnimationFrame(done)),at=()=>{const r=orb.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2,r.width]},gap=(a,b)=>Math.max(...a.map((one,i)=>Math.abs(one-b[i])));
const glides=()=>orb.getAnimations().filter(one=>one.id==='glide'),run=orb.animate.bind(orb);orb.animate=(...how)=>{const one=run(...how);one.pause();return one};await frame();      // 一开滑就停在起点：机器慢时一帧就能把整段滑完
const was=at();stage.classList.add('said');mine.textContent='现在谁在等我';await frame();await frame();const first=gap(at(),was);for(const one of glides()){one.currentTime=140}const half=at();mine.textContent='现在谁在等我，'.repeat(12);await frame();await frame();const again=gap(at(),half);
for(const one of glides())one.finish();await frame();const end=at();return {first,again,moved:gap(end,was),runs:document.getAnimations().length,still:glides().length}}));
await page.setViewportSize({width:390,height:700});await page.waitForTimeout(60);out.resized=await page.evaluate(()=>document.getElementById('orb').getAnimations().filter(one=>one.id==='glide').length);''')
        self.assertLess(got['first'], 2, '从刚才的样子开始')
        self.assertLess(got['again'], 2, '从半路接着')
        self.assertGreater(got['moved'], 30)
        self.assertEqual((got['runs'], got['still'], got['resized']), (0, 0, 0))

    def test_looks_change_smoothly(self):
        """在想胀着的时候换到在答：大小、颜色从当时的样子接着变；刚换页时直接到位，不边飞边变。"""
        got = self.go('''await open('/voice');Object.assign(out,await page.evaluate(async()=>{
const main=document.querySelector('main.voice'),ball=document.getElementById('ball'),frame=()=>new Promise(done=>requestAnimationFrame(done)),wide=()=>ball.getBoundingClientRect().width,tone=()=>getComputedStyle(ball).getPropertyValue('--tone-a');
main.dataset.phase='thinking';await frame();for(const one of ball.getAnimations()){if(one.animationName==='ball-breathe'){one.pause();one.currentTime=550}else one.finish()}const full=wide(),pink=tone();
document.documentElement.style.setProperty('--orb-shift','0s');main.dataset.phase='speaking';const cyan=tone();main.dataset.phase='thinking';tone();document.documentElement.style.removeProperty('--orb-shift');
main.dataset.phase='speaking';tone();for(const one of ball.getAnimations())if(one.transitionProperty){one.pause();one.currentTime=100}const mid=tone();return {pink,cyan,mid,full,runs:ball.getAnimations().map(one=>one.transitionProperty).filter(Boolean).sort()}}));''')
        self.assertNotEqual(got['pink'], got['cyan'])
        self.assertNotIn(got['mid'], (got['pink'], got['cyan']), '颜色是渐变过去的')
        self.assertEqual(got['runs'], ['--tone-a', '--tone-b', '--tone-c'])

    def test_every_page_brings_it(self):
        self.assertIn(glide.HEAD, mirror_settings.inject('<html><head></head><body></body></html>'))
        self.assertIn('animation-duration:var(--orb-fly,.15s)', glide.CSS, '普通换页和整页淡入一样快，只有进出语音页放慢')
        self.assertIn('prefers-reduced-motion:no-preference', glide.CSS)


if __name__ == '__main__':
    unittest.main()
