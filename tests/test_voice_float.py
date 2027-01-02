"""Tower 外面悬浮的那颗语音小球：和页面里是同一份脚本，失去焦点也听，打开页面交给 Tower 主窗口，框多大当场告诉外壳。"""
import http.client
import json
import re
import shutil
import subprocess
import unittest
from unittest.mock import patch

from tests.test_mirror_nav_perf import NODE, PerfDockLayoutTest as Dock
from tests.test_voice_mini_js import VoiceMiniJs as Mini
from tests.test_voice_web import KEY, VoiceWeb as Web, routes, srv
from tower_plugins.voice.ui import mirror_voice_far as far, mirror_voice_float as floating, mirror_voice_mini as mini

FLOAT = "window.__tnFloat={at:[.5,.5]};window.__tnMe='float_1';const sent=[];window.__tnOpenLater=url=>sent.push(url);"


class FloatPage(Web):
    def test_page_holds_only_the_ball(self):
        code, body, _ = self.req('GET', '/voice/ball')
        self.assertEqual(code, 200)
        self.assertIn(mini.URL, body)
        self.assertIn(f'"{mini.BUILD}"', body)
        self.assertIn('data-csrf=', body)
        self.assertNotIn('<nav', body)
        self.assertTrue(body.endswith('</script></body></html>') and body.count('<script') == floating.page('t').count('<script'), '别的页面用的提醒、弹层塞进来会盖住小球')

    def test_server_lets_the_ball_take_the_voice(self):
        """真接口认得小球的编号；它还在等回答、在念的时候，隐藏了也算在用。"""
        made = subprocess.run(['node', '-e', 'global.window={};'+re.search(r"window\.__tnMe=.*?;", floating.JS)[0]+'console.log(window.__tnMe)'], capture_output=True, text=True, check=True).stdout.strip()
        self.assertTrue(far.is_desk(made), made)
        now = [1000.0]
        with patch.object(routes, '_active', None), patch.object(routes, '_seen', 0), patch.object(routes.time, 'monotonic', side_effect=lambda: now[0]), patch.object(routes, '_web', return_value=(200, dict(ok=True))):
            self.assertEqual(self.post('ear', json.dumps(dict(page=made))), 200, self.payload)
            now[0] += routes.GONE_S-1
            asking = http.client.HTTPConnection(self.host, timeout=5)
            asking.request('GET', '/voice/reply?pane_id=w1:p1&prompt=x', headers={'X-Voice-Page': made, 'X-Board-Token': srv.csrf(KEY)})
            self.assertEqual(asking.getresponse().status, 200)
            asking.close()
            now[0] += routes.GONE_S-1
            self.assertEqual(routes._holder(None), made, '还在问回答就当它走了')
            self.post('tts', json.dumps(dict(text='')), **{'X-Voice-Page': made})
            now[0] += routes.GONE_S-1
            self.assertEqual(routes._holder(None), made, '还在念就当它走了')
            now[0] += 2
            self.assertIsNone(routes._holder(None))


@unittest.skipUnless(shutil.which('node'), 'node not found')
class FloatJs(unittest.TestCase):
    run_js = Mini.run_js

    def test_keeps_listening_in_other_apps(self):
        self.run_js('''
 focused=false;await turn();assert.strictEqual(phase(),'listening');assert.strictEqual(open,1);await look(false);assert.strictEqual(phase(),'listening');assert.strictEqual(open,1);
 assert.ok(mine().startsWith('float_'));assert.ok(!asked.some(url=>url.includes('far=1')),'把自己登记成电脑页面了')''', before=FLOAT)

    def test_swaps_itself_for_the_new_version(self):
        """小球那一页从不翻页，服务端更新了它得自己换：闲着才换，正说着、念着、开着框不换；同一版只换一次，免得来回重载。"""
        self.run_js("""
 let loads=0;location.reload=()=>{loads++};const beat=async()=>{await every();await flush()};
 server.m.build='旧';await beat();assert.strictEqual(loads,0,'没变不换');server.m.build='新';
 run(.1,600);await beat();assert.strictEqual(loads,0,'正说着');run(0,1300);await flush();await poll();assert.strictEqual(phase(),'speaking');await beat();assert.strictEqual(loads,0,'正念着');
 ended();await flush();els.bubble.hidden=true;clock+=20000;await beat();assert.strictEqual(loads,1);await beat();assert.strictEqual(loads,1,'同一版换过了');""", before=FLOAT+"window.__tnFloat.build='旧';")
        self.run_js("""let loads=0;location.reload=()=>{loads++};server.m.build='新';clock+=20000;await every();await flush();assert.strictEqual(loads,0,'页面里那颗不管')""")

    def test_ball_in_the_page_stands_aside(self):
        """悬浮的那颗在：页面里这颗不开麦、不接手、不来回查，只记下正看着哪一页；悬浮的收起来，这里马上接着用。"""
        self.run_js('''
 const flip=async on=>{store['tower.voice.out']=on?'1':'';for(const fn of wins['tower-ball-out'])fn();await flush()},polls=()=>asked.filter(url=>url==='/voice/m?mini=1').length;
 assert.strictEqual(open,0,'藏着还开了麦');assert.strictEqual(polls(),0);assert.ok(!posts.some(([to])=>to==='ear'),'藏着还抢着听');
 for(let i=0;i<7;i++)await every();for(const fn of wins.focus)fn();await flush();assert.strictEqual(open,0);assert.strictEqual(polls(),0);
 assert.strictEqual(JSON.parse(store['tower.voice.view']).on,location.pathname);const show=async on=>{document.hidden=!on;for(const fn of docs.visibilitychange)fn();await flush()};await show(false);assert.strictEqual(store['tower.voice.view'],'','被挡住了就不算在看');await show(true);assert.strictEqual(open,0);
 await flip(false);assert.strictEqual(open,1);assert.strictEqual(phase(),'listening');
 await flip(true);assert.strictEqual(open,0);assert.strictEqual(store['tower.voice.resting'],mine(),'没说让给谁，悬浮的那颗要等它过期');assert.ok(posts.some(([to,body])=>to==='ear'&&body.leave))''', out=True)

    def test_finishes_what_it_is_saying_before_standing_aside(self):
        self.run_js('''
 await say();await poll();assert.strictEqual(phase(),'speaking');store['tower.voice.out']='1';for(const fn of wins['tower-ball-out'])fn();await flush();
 assert.strictEqual(phase(),'speaking','念到一半被掐了');ended();await flush();await every();await flush();assert.strictEqual(open,0)''')

    def test_says_it_only_once_when_the_ball_comes_back(self):
        """页面里正念着，悬浮的那颗回来了：这句由页面念完，不转过去再念一遍，也不让它马上来抢。"""
        self.run_js('''
 await say();await poll();assert.strictEqual(phase(),'speaking');store['tower.voice.out']='1';for(const fn of wins['tower-ball-out'])fn();await flush();
 assert.ok(!store['tower.voice.carry'],'转过去就会念两遍');assert.notStrictEqual(store['tower.voice.resting'],mine(),'马上被抢走，这句就断了')''')

    def test_page_takes_back_what_the_ball_never_picked_up(self):
        self.run_js('''
 store['tower.voice.out']='';store['tower.voice.carry']=JSON.stringify({say:'额度打开了',at:Date.now()});for(const fn of wins['tower-ball-out'])fn();await flush();await flush();
 assert.deepStrictEqual(said,['额度打开了']);assert.strictEqual(store['tower.voice.carry'],'')''', out=True)

    def test_page_hands_over_what_it_was_doing(self):
        """从语音页翻到别的页：占着听的、没念完的都转给悬浮的那颗；悬浮的没了，页面从它那儿接。"""
        self.run_js('''
 assert.strictEqual(store['tower.voice.resting'],'old');assert.strictEqual(JSON.parse(store['tower.voice.carry']).say,'额度打开了');assert.strictEqual(said.length,0);
 store['tower.voice.carry']='';store['tower.voice.float']='float_9';store['tower.voice.out']='';server.m.active='float_9';for(const fn of wins['tower-ball-out'])fn();await flush();assert.strictEqual(phase(),'listening');assert.strictEqual(open,1)''',
                    out=True, left="session['tower.voice.owner']='old';session['tower.voice.carry']=JSON.stringify({say:'额度打开了',at:Date.now()});")
        with self.subTest('Tower 不在前面时，悬浮的没了也不开麦'):
            self.run_js("focused=false;store['tower.voice.out']='';for(const fn of wins['tower-ball-out'])fn();await flush();assert.strictEqual(open,0);await look(true);assert.strictEqual(open,1)", out=True)

    def test_ball_picks_up_where_the_page_left(self):
        self.run_js('''
 server.m.active='old';store['tower.voice.resting']='old';store['tower.voice.carry']=JSON.stringify({say:'额度打开了',at:Date.now()});for(const fn of wins.storage)fn({key:'tower.voice.carry'});await flush();await flush();
 assert.deepStrictEqual(said,['额度打开了']);assert.strictEqual(store['tower.voice.carry'],'','还留着会再念一遍');assert.strictEqual(store['tower.voice.float'],mine())''', before=FLOAT)

    def test_knows_which_page_is_in_front(self):
        """说「这个会话」指的是 Tower 窗口里那个，不是小窗自己；太久没更新就不算。"""
        for age, wanted in ((3000, "{on:'/s',at:'w1:p9'}"), (20000, "{on:location.pathname}")):
            with self.subTest(age):
                self.run_js(f"""store['tower.voice.view']=JSON.stringify({{on:'/s',at:'w1:p9',seen:Date.now()-{age}}});await say();
 const sent1=posts.find(([to])=>to==='talk')[1],want={wanted};assert.strictEqual(sent1.on,want.on);assert.strictEqual(sent1.at,want.at)""", before=FLOAT)

    def test_opens_pages_in_the_main_window(self):
        self.run_js('''
 server.heard={text:'打开额度'};server.reply.spoken='打开额度';server.reply.open='/quota';const was=location.href;await say();await poll();
 assert.deepStrictEqual(sent,['/quota']);assert.strictEqual(location.href,was);assert.deepStrictEqual(said,['打开额度'])''', before=FLOAT)


    def test_stays_in_charge_while_busy_out_of_sight(self):
        """页面被挡住时还在念、在等：几秒报一声，不然服务端当它走了，回答念一半被别处接走。"""
        self.run_js('''
 await say();await poll();assert.strictEqual(phase(),'speaking');document.hidden=true;for(const fn of docs.visibilitychange||[])fn();await flush();const beat=()=>asked.filter(url=>url==='/voice/m?far=1').length,was=beat();
 every();await flush();assert.strictEqual(beat(),was+1);ended();await flush();every();await flush();assert.strictEqual(beat(),was+1,'闲着还在报')''', before=FLOAT)

    def test_gives_way_when_tower_comes_back(self):
        """正念着，用户切回 Tower：念完就让出来，页面里那颗接着听，不用等服务端当它走了。"""
        self.run_js('''
 await say();await poll();assert.strictEqual(phase(),'speaking');const mark=mine();document.hidden=true;for(const fn of docs.visibilitychange||[])fn();await flush();
 assert.notStrictEqual(store['tower.voice.resting'],mark,'还念着就让了');ended();await flush();assert.strictEqual(store['tower.voice.resting'],mark);
 document.hidden=false;for(const fn of docs.visibilitychange)fn();await flush();assert.ok(!store['tower.voice.resting'],'又用上了还写着让');assert.strictEqual(phase(),'listening')''', before=FLOAT)


@unittest.skipUnless(NODE, 'node not found')
class FloatBox(unittest.TestCase):
    run_browser = Dock.run_browser

    def ball_fixture(self):
        src = f'<script src="{mini.URL}" onload="watchBall()" onerror="setTimeout(()=>location.reload(),10000)"></script>'
        body = floating.page('t')
        self.assertIn(src, body)
        fake = ("<script>window.told=[];window.webkit={messageHandlers:{towerBall:{postMessage:one=>told.push([performance.now(),one])}}};"
                "window.fetch=async()=>({ok:true,json:async()=>({ok:true,running:false,log:[]})});</script>")
        return body.replace('<head>', '<head>' + fake, 1).replace(src, '<script>' + mini.JS.replace('</', '<\\/') + ';watchBall()</script>')

    def test_reply_and_window_follow_the_moving_skin(self):
        got = self.run_browser('''return await page.evaluate(async()=>{
const root=document.querySelector('tower-voice').shadowRoot,id=name=>root.getElementById(name),bubble=id('bubble'),answer=id('answer'),bead=id('bead');
const wait=ms=>new Promise(done=>setTimeout(done,ms)),frame=()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
id('mine').textContent='帮我看一下';id('step').textContent='正在查看';bubble.hidden=false;await wait(450);
id('step').textContent='';answer.textContent='今天的清单已经整理好了，先看第一项，再看下一项。';await frame();
const seek=ms=>{for(const run of root.getAnimations())if(run.id==='skin'||run.transitionProperty==='opacity'){run.pause();run.currentTime=ms}};
seek(100);const visible=Number(getComputedStyle(answer).opacity)>.25;
for(const run of root.getAnimations())if(run.playState==='paused')run.finish();await wait(400);
answer.textContent='好了';await frame();seek(60);const [left,top,width,height]=told.at(-1)[1].box,skin=bead.getBoundingClientRect();
const fits=skin.left>=left-1&&skin.right<=left+width+1&&skin.top>=top-1&&skin.bottom<=top+height+1;
for(const run of root.getAnimations())if(run.playState==='paused')run.finish();await wait(420);
const settled=Math.abs(told.at(-1)[1].box[2]-bubble.offsetWidth)<1;
bubble.hidden=true;await frame();seek(80);const gradual=bead.getBoundingClientRect().width>bubble.offsetWidth*.65;
return {visible,fits,settled,gradual}})''', {'width': 940, 'height': 600}, self.ball_fixture())
        self.assertEqual(got, dict(visible=True, fits=True, settled=True, gradual=True))

    def test_reset_drops_the_menu_frame_before_sliding(self):
        got = self.run_browser('''return await page.evaluate(async()=>{
const root=document.querySelector('tower-voice').shadowRoot,orb=root.getElementById('orb'),wait=ms=>new Promise(done=>setTimeout(done,ms));
__tnFloat.move([.9,.8]);orb.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));await wait(60);
const opened=told.at(-1)[1].menu;told.length=0;
[...root.querySelectorAll('[role=menuitem]')].find(item=>item.textContent==='放回原处').click();
await wait(450);return [opened,...told.map(([,msg])=>msg.op==='box'&& !msg.box&&!msg.menu?'ball':msg.op)]
})''', {'width': 940, 'height': 600}, self.ball_fixture())
        self.assertEqual(got, [True, 'ball', 'reset'])

    def test_shell_hears_when_the_box_opens_and_closes(self):
        """外壳按报来的大小露出框，缩回球里以后才收小；整页除了球和框都是透明的。"""
        fixture = self.ball_fixture()
        got = self.run_browser('''await page.waitForTimeout(500);return await page.evaluate(async()=>{
const wait=ms=>new Promise(done=>setTimeout(done,ms)),root=document.querySelector('tower-voice').shadowRoot,bubble=root.getElementById('bubble'),id=x=>root.getElementById(x);
const ready=told.some(([,one])=>one.op==='ready'),clear=getComputedStyle(document.body).backgroundColor;told.length=0;
id('answer').textContent='回答';bubble.hidden=false;await wait(100);const open=told.at(-1)[1].box,real=bubble.getBoundingClientRect();
id('answer').textContent='很长的回答'.repeat(60);await wait(100);const taller=told.at(-1)[1].box;told.length=0;__tnFloat.move([.5,.6]);const again=told.length;told.length=0;
const from=performance.now();bubble.hidden=true;await wait(600);const shut=told.at(-1);
return [ready,clear,[real.left,real.top].every((at,i)=>Math.abs(at-open[i])<2),taller[3]>open[3],again,told.length,!shut[1].box,shut[0]-from>=320]})''', {'width': 940, 'height': 600}, fixture)
        with self.subTest('放哪听外壳的，不看页面里那颗拖到了哪'):
            where = self.run_browser('''await page.waitForTimeout(500);return await page.evaluate(()=>{const host=document.querySelector('tower-voice'),orb=host.shadowRoot.getElementById('orb'),
bubble=host.shadowRoot.getElementById('bubble');host.shadowRoot.getElementById('answer').textContent='回答';bubble.hidden=false;
return [[.5,.5],[.9,.93],[.1,.05]].map(at=>{__tnFloat.move(at);const a=orb.getBoundingClientRect(),b=bubble.getBoundingClientRect();
return [Math.round(a.left+a.width/2-at[0]*innerWidth),Math.round(a.top+a.height/2-at[1]*innerHeight),host.hasAttribute('up'),b.left>=0&&b.right<=innerWidth&&b.top>=0&&b.bottom<=innerHeight]})})''', {'width': 940, 'height': 600}, fixture)
            self.assertEqual(where, [[0, 0, False, True], [0, 0, True, True], [0, 0, False, True]])
        with self.subTest('右键菜单也露得出来，点了别处就收'):
            menu = self.run_browser('''await page.waitForTimeout(500);return await page.evaluate(async()=>{const wait=ms=>new Promise(done=>setTimeout(done,ms)),root=document.querySelector('tower-voice').shadowRoot,orb=root.getElementById('orb'),menu=root.getElementById('menu');
told.length=0;orb.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));await wait(60);const shown=told.at(-1)[1],at=menu.getBoundingClientRect(),words=[...menu.querySelectorAll('[role=menuitem]')].map(one=>one.textContent);
const knob=root.getElementById('knob');knob.value=72;knob.dispatchEvent(new Event('input'));await wait(60);const big=told.at(-1)[1].ball;__tnFloat.leave();await wait(500);const shut=told.at(-1)[1];localStorage.removeItem('tower.voice.size');
return [shown.menu,Math.abs(shown.box[0]-at.left)<2&&Math.abs(shown.box[3]-at.height)<2,words,big,shut.menu,!shut.box]})''', {'width': 940, 'height': 600}, fixture)
            self.assertEqual(menu, [True, True, ['静音', '休眠', '切到唤醒模式', '打开语音页', '放回原处', '隐藏悬浮小球'], 72, False, True])
        self.assertEqual(got, [True, 'rgba(0, 0, 0, 0)', True, True, 1, 1, True, True])


    def test_box_that_keeps_popping_open_is_noted_with_its_cause(self):
        """框没完没了地展开收起时，日志里要看得出是谁弹的；鼠标移到球上不弹。"""
        fake = ("<script>window.sent=[];window.fetch=async(url,opts)=>{if(String(url).endsWith('/voice/note'))sent.push(JSON.parse(opts.body));if(String(url).endsWith('/voice/start'))throw new Error('没叫醒');"
                "return {ok:true,json:async()=>({ok:true,running:false,log:[]})}};</script>")
        page = f'<!doctype html><html><head><meta charset="utf-8">{fake}</head><body data-csrf="t"><script>' + mini.JS.replace('</', '<\\/') + '</script></body></html>'
        got = self.run_browser('''await page.waitForTimeout(400);return await page.evaluate(async()=>{
const wait=ms=>new Promise(done=>setTimeout(done,ms)),root=document.querySelector('tower-voice').shadowRoot,orb=root.getElementById('orb'),bubble=root.getElementById('bubble'),seen=[];
root.getElementById('answer').textContent='回答';for(const kind of ['pointerenter','pointermove'])orb.dispatchEvent(new PointerEvent(kind,{pointerType:'mouse',screenX:50,screenY:9}));await wait(750);const hovered=!bubble.hidden;
for(let i=0;i<5;i++){orb.click();await wait(80);seen.push(!bubble.hidden);bubble.hidden=true;await wait(20)}
return [hovered,seen.every(Boolean),sent.map(one=>[one.what,one.why])]})''', {'width': 1200, 'height': 700}, page)
        self.assertEqual(got, [False, True, [['flap', '提示5']]])


del Web, Mini, Dock


if __name__ == '__main__':
    unittest.main()
