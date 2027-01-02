"""语音小球的大小和右键菜单：设置里、菜单里改的是同一个数，每页一样；菜单不出屏，开着时 Esc 只收菜单。"""
import json
import re
import shutil
from pathlib import Path
import unittest

from tests import test_mirror_nav_perf as perf, test_voice_mini_js as mini_js
from tests.test_voice_place import DRAG
from tower_app.features.web.core import mirror_features as features
from tower_app.features.web.chat import mirror_keys as keys, mirror_ui_rewind as rewind, mirror_ui_sidepane as sidepane
from tower_app.features.web.chat.mirror_ui_blankfocus import BF_JS
from tower_app.features.web.core import mirror_settings as settings
from tower_app.features.web.home.mirror_ui_jump import JUMP_CSS
from tower_plugins.voice.ui import mirror_voice_mini as mini, mirror_voice_size as size


@unittest.skipUnless(shutil.which('node'), 'node not found')
class VoiceSizeJs(unittest.TestCase):
    run_js = mini_js.VoiceMiniJs.run_js

    def test_size_is_remembered_and_never_strange(self):
        self.run_js(DRAG+'''
 const big=()=>root['--orb-size'];await turn();assert.strictEqual(big(),'44px','电脑上和手机上一样大');near(at()[0],27);
 for(const [kept,want] of [['32','32px'],['72','72px'],['28','28px'],['61','61px'],['96','96px'],['44.6','45px'],['','44px'],['9999','44px'],['27','44px'],['97','44px'],['坏的','44px']]){store['tower.voice.size']=kept;await turn();assert.strictEqual(big(),want,kept)}
 store['tower.voice.size']='72';const [x]=at();for(const fn of wins['tower.voice.size'])fn();near(x,53,'改完当场变，横着不挪');
 store['tower.voice.size']='32';for(const fn of wins.storage)fn({key:'tower.voice.size'});assert.strictEqual(big(),'32px','别的标签页改了也跟着');near(x,24);
 store['tower.voice.size']='56';for(const fn of wins.storage)fn({key:'别的'});assert.strictEqual(big(),'32px');''')

    def test_dragging_only_moves(self):
        """按住球哪儿拖都是挪位置，右下角也一样；改大小只有菜单里的滑条。"""
        self.run_js(DRAG+'''
 const big=()=>parseFloat(root['--orb-size']),on={target:{closest:()=>els.orb}};await turn();const [a,b]=at();
 fire('pointerdown',a+14,b+14,on);fire('pointermove',a+60,b+200);fire('pointermove',614,414);fire('pointerup',614,414);near(600,400,'右下角拖也是挪');assert.strictEqual(big(),44);assert.ok(!store['tower.voice.size']);
 let got=0;els.knob.focus=()=>{got++};els.knob.value='50';els.knob.oninput();assert.strictEqual(got,1,'Safari 拖滑条不给光标');assert.strictEqual(big(),50);near(600,400,'球心不动');''')

    def test_growing_never_jumps_to_another_seat(self):
        """对话宽窄不同、右边开着格子：在菜单里调大时顶栏球只给光晕让位；格子里真放不下了，收了菜单才换。"""
        self.run_js(DRAG+'''
 const area=(id,left,width)=>({id,className:'',getBoundingClientRect:()=>({left,right:left+width,width})}),page={},pick=document.querySelector;let tip=null;document.querySelector=q=>q in page?page[q]:q==='.head>.hl'?area('',400,300):q.startsWith('.tn-wl')?tip:q==='.sp-in'?null:pick(q);
 els.knob.focus=()=>{};const top=()=>at()[1]-parseFloat(root['--orb-size'])/2,pull=async (why,below=false)=>{
  assert.strictEqual(top(),below?52:5,why+' 初始位置');let last=at()[0],big=44;els.menu.hidden=false;
  for(const [to,inset] of [[50,8],[61,13],[80,21],[96,27]]){els.knob.value=String(to);els.knob.oninput();const now=parseFloat(root['--orb-size']);assert.strictEqual(top(),below?52:inset,why+' 调到 '+to+' 跳走了');assert.ok(Math.abs(at()[0]-last)<=(now-big)/2+1,why+' 横着跳了');last=at()[0];big=now}
  assert.strictEqual(big,96);const beforeClose=[last,top()];for(const fn of wins.blur)fn();assert.ok(els.menu.hidden);return beforeClose};
 for(const width of [740,747,749,775,798,900]){store['tower.voice.size']='';page['#chat']=area('chat',300,width);await turn();const was=await pull(width,width<747);assert.deepStrictEqual([at()[0],top()],was,width+' 收了菜单跳走了');assert.strictEqual(root['--orb-low'],width<747?'0px':'132px','掉登录提醒只给顶栏里的球让')}
 store['tower.voice.size']='';page['#chat']=area('chat',300,500);page['.sp-in']=area('',800,460);els.ball.closest=()=>true;document.elementsFromPoint=()=>[els.ball];await turn();assert.deepStrictEqual([at()[0],top()],[1030,5],'放在格子的标题栏里');for(const fn of wins.resize)fn();assert.strictEqual(at()[0],1030,'苹果内核会报上球自己：不能当成障碍，不然左右晃');document.elementsFromPoint=()=>[{closest:()=>true}];await pull('格子');assert.strictEqual(top(),52,'放不下了，收了菜单才换');
 tip={getBoundingClientRect:()=>({bottom:Math.max(58,parseFloat(root['--orb-low']))+46})};document.elementsFromPoint=()=>[];store['tower.voice.size']='';await turn();assert.deepStrictEqual([top(),root['--orb-low']],[5,'0px'],'球在右边格子里，提醒在中间，不用让');
 page['.sp-in']=area('',800,300);for(const fn of wins.resize)fn();assert.strictEqual(root['--orb-low'],'58px','格子窄，提醒碰得到球');document.elementsFromPoint=()=>[{closest:()=>true}];await pull('有提醒');assert.strictEqual(top(),116,'排在提醒下面');for(const fn of wins.resize)fn();assert.strictEqual(top(),116,'过一会儿又自己挪了');
 for(const [x,y,low] of [[.5,.04,135],[.5,.12,160],[.5,.3,0],[.95,.04,0]]){store['tower.voice.place']=JSON.stringify([x,y]);for(const fn of wins.resize)fn();assert.strictEqual(root['--orb-low'],low+'px','拖到 '+[x,y]+' 时提醒该在哪')}''')

    def test_dropped_ball_keeps_its_centre_when_resized(self):
        self.run_js(DRAG+'''
 await turn();drag(300,500);store['tower.voice.size']='72';for(const fn of wins['tower.voice.size'])fn();near(300,500,'放大以后还以那一点为中心');drag(-90,-90);near(53,56,'顶边给光晕留出20像素');drag(9999,9999);near(1280-53,860-56,'大的也不出屏');''')

    def test_big_ball_on_a_phone_still_makes_way(self):
        self.run_js(DRAG+'''
 store['tower.voice.size']='72';phoneSize();await turn();near(390-18-36,844-158-36);composer={id:'appr',getBoundingClientRect:()=>({left:0,right:390,top:500,bottom:770,width:390,height:270})};await every();near(336,500-12-36,'卡片冒出来照样让开');''')

    def test_everything_that_makes_room_follows_the_size(self):
        """管家页放在标签右边、窄对话放到顶栏下面、管家小窗里字绕开多宽：都按小球实际大小算。"""
        self.run_js(DRAG+'''
 const area=(id,left,width,name='')=>({id,className:name,getBoundingClientRect:()=>({left,right:left+width,width})}),page={},pick=document.querySelector;document.querySelector=q=>q in page?page[q]:q==='.head>.hl'?area('',400,300):q==='.sp-in'||q.startsWith('.tn-wl')?null:pick(q);
 const place=async(px,what)=>{for(const k in page)delete page[k];Object.assign(page,what);store['tower.voice.size']=String(px);await turn();return at()};
 for(const [px,centerY] of [[28,24],[44,27],[61,43.5],[96,75]]){assert.strictEqual((await place(px,{'.st-center':area('',308,972,'st-center')}))[0]-px/2,308+(1280-308)/2+94,px+' 离标签一样远');
  assert.strictEqual((await place(px,{'#chat':area('chat',371,747)}))[1],centerY,px+' 刚好放得下');assert.ok(at()[0]+px/2+9<=371+747-341,px+' 压到右边按钮');assert.strictEqual(root['--orb-cut'],Math.round(at()[0]-px/2-10-400)+'px','标题到球左边为止');if(px<=44)assert.strictEqual(at()[0],745,'默认大小在正中');assert.strictEqual((await place(px,{'#chat':area('chat',371,746)}))[1],52+px/2,px+' 差一点就放到顶栏下面，不管球多大')}
 const vars={};frames=[{getBoundingClientRect:()=>({left:0,top:0,width:390,height:800}),contentDocument:{addEventListener(){},querySelectorAll:()=>[],documentElement:{style:{getPropertyValue:k=>vars[k]??'',setProperty:(k,v)=>{vars[k]=v}}}}}];
 phoneSize();await place(72,{});assert.strictEqual(vars['--orb-in'],'76px');await place(32,{});assert.strictEqual(vars['--orb-in'],'36px');''')

    def test_other_tabs_and_control_clicks(self):
        self.run_js(DRAG+'''
 await turn();const [x,y]=at();store['tower.voice.place']='[0.25,0.5]';for(const fn of wins.storage)fn({key:'tower.voice.place'});near(320,430,'别的标签页拖走了，这边也跟着');
 assert.ok(fire('click',320,430,{ctrlKey:true}),'按着 Control 点是右键，不能开语音');assert.ok(!fire('click',320,430));
 els.menu.hidden=false;for(const fn of wins.blur)fn();assert.ok(els.menu.hidden,'切走窗口就收菜单');
 // 再次右键小球：先 pointerdown(button:2) 再 contextmenu，菜单应关掉而不立刻重开
 els.menu.hidden=false;
 for(const fn of docs.pointerdown||[])fn({button:2,ctrlKey:false,composedPath:()=>[els.orb]});
 assert.ok(!els.menu.hidden,'右键 pointerdown 交给随后的 contextmenu 切换');
 for(const fn of els.orb.listeners.contextmenu||[])fn({preventDefault(){}});
 assert.ok(els.menu.hidden,'再次右键小球应关闭菜单');''')


@unittest.skipUnless(perf.NODE, '需要 node')
class VoiceMenuLayout(unittest.TestCase):
    run_browser = perf.PerfDockLayoutTest.run_browser

    def page(self, act, phone=False, extra='', body='', script=''):
        """真页面：带设置面板和小球，数请求看有没有误开语音。"""
        html = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS + settings.CSS + size.PANEL_CSS + 'body{margin:0;height:2000px}</style><body data-csrf="t">'
                + body + '<nav class="tn">' + settings.BTN + '</nav>' + settings.PANEL + settings.JS + size.JS +
                '<script>window.asked=[];window.escapes=0;document.addEventListener("keydown",e=>{if(e.key==="Escape")escapes++});window.fetch=async(url,o)=>{asked.push(url);return {ok:true,status:200,headers:{get:()=>null},json:async()=>({ok:true,running:false,channel:"web",log:[]})}};'
                + extra + '</script>' + script + '<script>' + mini.JS.replace('</', '<\\/') + '</script>')
        return self.run_browser('const HTML='+json.dumps(html)+r''';await page.route('http://tower.test/**',one=>one.fulfill({contentType:'text/html; charset=utf-8',body:HTML}));
let open=async path=>{await page.goto('http://tower.test'+path);await page.waitForTimeout(300)},
 see=()=>page.evaluate(()=>{for(let one of document.querySelector('tower-voice').shadowRoot.getAnimations())if(one.id==='glide')one.finish();let id=x=>document.querySelector('tower-voice').shadowRoot.getElementById(x),r=id('orb').getBoundingClientRect(),menu=id('menu'),m=menu.getBoundingClientRect(),set=document.getElementById('stg');
  return {ball:[r.left+r.width/2,r.top+r.height/2].map(Math.round),size:Math.round(r.width),open:!menu.hidden,inside:m.left>=0&&m.top>=0&&m.right<=innerWidth&&m.bottom<=innerHeight,covers:m.left<r.right&&r.left<m.right&&m.top<r.bottom&&r.top<m.bottom,where:[m.left,m.top].map(Math.round),items:[...menu.querySelectorAll('button')].map(b=>b.textContent),knob:+id('knob').value,
   low:Math.min(...[...menu.querySelectorAll('input,button')].map(b=>b.getBoundingClientRect().height)),settings:!set.hidden,tab:set.querySelector('.stg-tab[aria-selected=true]').textContent,slider:+set.querySelector('[data-voice-size]').value,usual:set.querySelector('[data-voice-usual]').disabled,place:localStorage.getItem('tower.voice.place'),asked:asked.filter(url=>url.startsWith('/voice')&&!url.includes('far=1')).length,mutes:asked.filter(url=>url==='/voice/mute').length,wakes:asked.filter(url=>url==='/voice/wake').length,escapes}}),
 menu=async()=>{let {ball:[x,y]}=await see();await page.mouse.click(x,y,{button:'right'});await page.waitForTimeout(60);return see()},
 pick=async text=>{await page.evaluate(text=>[...document.querySelector('tower-voice').shadowRoot.querySelectorAll('#menu button')].find(b=>b.textContent===text).click(),text);await page.waitForTimeout(80);return see()},
 slide=async(px,where='tower-voice #knob')=>{let r=await page.locator(where).boundingBox(),x=v=>r.x+8+(v-28)/68*(r.width-16),now=await page.locator(where).inputValue();await page.mouse.move(x(+now),r.y+r.height/2);await page.mouse.down();await page.mouse.move(x((+now+px)/2),r.y+r.height/2);await page.mouse.move(x(px),r.y+r.height/2);await page.mouse.up();await page.waitForTimeout(60);return see()};
await open('/s');let out={};'''+act+'return out;', {'width': 390, 'height': 844} if phone else {'width': 1280, 'height': 800}, phone=phone)

    def test_right_click_opens_the_menu_and_the_slider_resizes(self):
        got = self.page('''out.first=await menu();out.focus=await page.evaluate(()=>document.querySelector('tower-voice').shadowRoot.activeElement?.id);out.big=await slide(80);out.odd=await slide(51);out.esc=(await page.keyboard.press('Escape'),await see());await open('/todo');out.next=await see();out.again=await menu();await page.mouse.click(300,600);out.away=await see();''')
        first = got['first']
        self.assertEqual((first['open'], first['inside'], first['knob'], first['size']), (True, True, 44, 44))
        self.assertEqual(first['items'], ['静音', '休眠', '切到唤醒模式', '打开语音页', '更多设置'], '没拖过就没有「放回原处」')
        self.assertEqual(first['asked'], 0, '右键不能当成点一下开了语音')
        self.assertEqual(got['focus'], 'knob', '一打开就能用左右键调大小')
        self.assertGreaterEqual(first['low'], 34)
        for step, want in (('big', 80), ('odd', 51)):
            self.assertAlmostEqual(got[step]['size'], want, delta=2, msg='拖到哪就多大，不是一档一档的')
            self.assertEqual((got[step]['size'], got[step]['open']), (got[step]['knob'], True), '当场变，菜单留着好接着试')
        self.assertEqual((first['covers'], got['big']['covers'], got['big']['where']), (False, False, first['where']), '菜单不盖球，改大小时也不跳')
        self.assertEqual((got['esc']['open'], got['esc']['escapes']), (False, 0), 'Esc 只收菜单，页面收不到，免得打断会话')
        self.assertEqual((got['next']['size'], got['again']['knob']), (got['odd']['size'],) * 2, '换一页还是这么大')
        self.assertFalse(got['away']['open'], '点到别处就收')

    def test_rest_once_survives_navigation(self):
        got = self.page("await menu();await pick('休眠');await open('/todo');out.after=await menu();await pick('恢复实时对话');out.back=await menu();")
        self.assertEqual(got['after']['items'][:2], ['静音', '恢复实时对话'])
        self.assertEqual(got['back']['items'][:2], ['静音', '休眠'])

    def test_wake_mode_switch_survives_navigation(self):
        got = self.page("await menu();await pick('切到唤醒模式');out.wake=await page.evaluate(()=>localStorage.getItem('tower.voice.wake'));await open('/todo');out.after=await menu();await pick('切到实时模式');out.real=await page.evaluate(()=>localStorage.getItem('tower.voice.wake'));out.back=await menu();")
        self.assertEqual(got['wake'], '1')
        self.assertEqual(got['after']['items'][2], '切到实时模式')
        self.assertEqual(got['real'], '')
        self.assertEqual(got['back']['items'][2], '切到唤醒模式')
        self.assertEqual(got['back']['wakes'], 1)
        self.assertEqual(got['back']['asked'] - got['back']['wakes'], 0, '只同步电脑端模式，不能误开语音')

    def test_output_mute_survives_navigation(self):
        got = self.page('''await menu();await pick('静音');await open('/todo');out.after=await menu();await pick('取消静音');out.back=await menu();''')
        self.assertEqual(got['after']['items'][0], '取消静音')
        self.assertEqual(got['back']['items'][0], '静音')
        self.assertEqual(got['back']['mutes'], 1)
        self.assertEqual(got['back']['asked'] - got['back']['mutes'], 0, '只同步电脑端静音，不能误开语音')

    def test_no_icon_on_the_ball_ever(self):
        """球上什么时候都没有放大缩小的图标：各种状态、鼠标移上去、按着、拖过、调过大小；从右下角拖也只是挪位置。"""
        got = self.page('''let extra=()=>page.evaluate(()=>{let r=document.querySelector('tower-voice').shadowRoot,o=r.getElementById('orb');return [[...o.querySelectorAll('*')].filter(one=>!one.matches('#ball,.beat-halo,.beat-notes,.beat-notes *,.rest-mark,.rest-mark *')||one.tagName==='svg'&&one.checkVisibility({opacityProperty:true})).length,r.querySelectorAll('#grip').length,getComputedStyle(o).cursor]});
await page.mouse.move(300,600);out.seen=[];for(let phase of ['off','standby','listening','hearing','thinking','speaking','muted','lost']){await page.evaluate(phase=>{document.querySelector('tower-voice').shadowRoot.querySelector('main').dataset.phase=phase},phase);out.seen.push(await extra())}
let s=await see(),[x,y]=s.ball;await page.mouse.move(x,y);await page.waitForTimeout(700);out.seen.push(await extra());await page.mouse.move(x+13,y+13);out.seen.push(await extra());
await page.mouse.down();await page.mouse.move(500,300,{steps:4});out.seen.push(await extra());await page.mouse.move(613,413,{steps:4});await page.mouse.up();await page.waitForTimeout(80);out.after=await see();out.seen.push(await extra());''')
        self.assertEqual({tuple(one[:2]) for one in got['seen']}, {(0, 0)})
        self.assertNotIn('nwse-resize', [one[2] for one in got['seen']])
        self.assertEqual((got['after']['size'], got['after']['ball'], got['after']['asked']), (44, [600, 400], 0), '只挪了位置')

    def test_menu_stays_on_screen_and_ball_goes_home(self):
        got = self.page('''let home=(await see()).ball;for(let [x,y] of [[20,20],[1270,20],[20,790],[1270,790]]){let {ball:[a,b]}=await see();await page.mouse.move(a,b);await page.mouse.down();await page.mouse.move(600,400,{steps:3});await page.mouse.move(x,y,{steps:3});await page.mouse.up();let one=await menu();(out.inside||=[]).push(one.open&&one.inside&&!one.covers);out.items=one.items;await page.keyboard.press('Escape')}
await menu();let back=await pick('放回原处');out.home=[back.ball,home];out.place=back.place;out.shut=back.open;''')
        self.assertEqual(got['inside'], [True] * 4, '球在四个角上，菜单也不出屏、不盖球')
        self.assertIn('放回原处', got['items'])
        self.assertEqual(got['home'][0], got['home'][1])
        self.assertEqual((got['place'], got['shut']), ('', False))

    def test_settings_panel_changes_the_same_size(self):
        got = self.page('''await menu();out.jump=await pick('更多设置');out.sample=await page.evaluate(()=>{let box=document.getElementById('orbSample'),ball=()=>Math.round(box.shadowRoot.getElementById('orb').getBoundingClientRect().width),was=ball();let knob=document.querySelector('[data-voice-size]');knob.value=57;knob.dispatchEvent(new Event('input',{bubbles:true}));let r=box.getBoundingClientRect();return [box.hidden,was,ball(),r.height>=96]});out.after=await see();
await page.evaluate(()=>localStorage.setItem('tower.voice.place','[0.2,0.7]'));await page.click('[data-voice-home]');out.home=await see();out.slid=await slide(90,'[data-voice-size]');await page.click('[data-voice-usual]');out.usual=await see();''')
        self.assertEqual((got['jump']['settings'], got['jump']['tab'], got['jump']['slider'], got['jump']['usual'], got['jump']['open']), (True, '语音', 44, True, False))
        self.assertEqual(got['sample'], [False, 44, 57, True], '示意的那颗跟着变')
        self.assertEqual((got['after']['size'], got['after']['slider'], got['after']['usual']), (57, 57, False))
        self.assertEqual((got['home']['place'], got['home']['ball']), ('', got['after']['ball']))
        self.assertAlmostEqual(got['slid']['size'], 90, delta=2)
        self.assertEqual((got['usual']['size'], got['usual']['slider'], got['usual']['usual']), (44, 44, True), '一下就能回到默认大小')

    def test_settings_follow_changes_made_in_another_tab(self):
        got = self.page('''await menu();await pick('更多设置');out.odd=await page.evaluate(()=>{localStorage.setItem('tower.voice.size','9999');window.dispatchEvent(new Event('tower.voice.size'))});out.odd=(await see()).slider;
await page.evaluate(()=>{localStorage.setItem('tower.voice.size','32');window.dispatchEvent(new StorageEvent('storage',{key:'tower.voice.size'}))});out.small=await see();''')
        self.assertEqual((got['odd'], got['small']['slider'], got['small']['size']), (44, 32, 32))

    def test_typing_goes_on_after_the_menu_is_closed(self):
        got = self.page('''await page.click('#note');await page.keyboard.type('ab');await menu();await menu();await page.keyboard.press('Escape');await page.keyboard.type(' cd');out.esc=await page.inputValue('#note');
await menu();await slide(60);await page.keyboard.press('Escape');await page.keyboard.type('e');out.size=await page.inputValue('#note');out.end=await see();''', body='<input id="note" style="position:fixed;top:300px">')
        self.assertEqual((got['esc'], got['size']), ('ab cd', 'ab cde'), '收起菜单，光标回到刚才打字的地方')
        self.assertEqual(got['end']['asked'], 0, '空格不能落到小球上开了语音')

    def test_session_page_leaves_the_keyboard_to_the_menu(self):
        '''会话页爱把光标拉回回复框，Esc 会停会话、回车会发草稿：菜单开着时都归菜单。'''
        pops = [re.search(pattern, code)[1] for pattern, code in ((r'var RW_POP="([^"]+)"', rewind.REW_JS), (r'var LAYERS="([^"]+)"', sidepane.JS))]
        chat = ('<main id="main"><form id="say"><textarea id="txt" style="position:fixed;top:500px">草稿</textarea></form></main>')
        script = ('<script>window.sent=0;var see=x=>x.checkVisibility({visibilityProperty:true});window.stopped=0;window.tnEsc=e=>{if([...document.querySelectorAll(' + json.dumps(pops[0]) + ')].some(see))return true;stopped++;e.stopImmediatePropagation();return true};'
                  'window.layer=()=>' + json.dumps(pops) + '.map(q=>[...document.querySelectorAll(q)].some(see));document.getElementById("txt").addEventListener("keydown",e=>{if(e.key==="Enter")sent++});'
                  '(()=>{var P="w1:p1",t=document.getElementById("txt"),mounts=[];' + BF_JS + ';mounts.forEach(f=>f())})()</script>' + keys.JS)
        got = self.page('''let state=()=>page.evaluate(()=>[sent,stopped,document.getElementById('txt').value,document.activeElement.id]);await page.waitForTimeout(100);out.start=await state();out.none=await page.evaluate(()=>layer());
await menu();out.seen=await page.evaluate(()=>layer());out.click=await slide(60);
await page.keyboard.press('ArrowRight');out.key=await see();await page.keyboard.press('Enter');await page.keyboard.press('Space');await page.keyboard.type('x');out.stray=await see();await page.keyboard.press('ArrowDown');await page.keyboard.press('ArrowDown');out.focus=await page.evaluate(()=>document.querySelector('tower-voice').shadowRoot.activeElement.textContent);await page.keyboard.press('ArrowUp');await page.keyboard.press('ArrowUp');out.back=await page.evaluate(()=>document.querySelector('tower-voice').shadowRoot.activeElement?.id);
await page.keyboard.press('Escape');await page.waitForTimeout(80);out.shut=await see();out.end=await state();await page.keyboard.press('Escape');out.next=await state();
await page.click('#txt');await menu();await pick('更多设置');await page.keyboard.press('Escape');out.set=[(await see()).settings,(await state())[1]];''', body=chat, script=script)
        self.assertEqual(got['start'], [0, 0, '草稿', 'txt'])
        self.assertEqual((got['none'], got['seen']), ([False, False], [True, True]), '页面自己的脚本认得出有菜单开着')
        self.assertEqual([got[step]['size'] - got['click']['size'] for step in ('key', 'stray')], [1, 1], '拖完滑条，左右键接着微调；回车、空格、字母不往外漏')
        self.assertTrue(got['stray']['open'])
        self.assertEqual((got['focus'], got['back']), ('休眠', 'knob'), '上下键在滑条和几项之间走')
        self.assertFalse(got['shut']['open'])
        self.assertEqual(got['end'], [0, 0, '草稿', 'txt'], '没发出去、没停会话、草稿没动，光标回到回复框')
        self.assertEqual(got['next'][1], 1, '菜单收了，Esc 照旧归会话')
        self.assertEqual(got['set'], [False, 1], '从菜单进设置，按 Esc 只关设置，不停会话')

    def test_floating_window_can_add_its_own_items(self):
        got = self.page('''out.menu=await menu();await pick('隐藏小球');out.ran=await page.evaluate(()=>window.hid);''',
                        extra='window.__tnFloat={};window.__tnVoiceMenu=()=>[{text:"隐藏小球",run:()=>{window.hid=1}}];localStorage.setItem("tower.voice.place","[0.5,0.5]");')
        self.assertEqual(got['menu']['items'][-1], '隐藏小球')
        self.assertNotIn('放回原处', got['menu']['items'], '悬浮窗的位置由外壳记，它自己加一项')
        self.assertEqual(got['ran'], 1)

    def test_phone_keeps_every_size_easy_to_hit(self):
        got = self.page('''for(let px of [28,96]){await page.evaluate(px=>localStorage.setItem('tower.voice.size',px),px);await open('/s');
 // 入场从六成大小开始，等外层球停稳再量；球内的循环动效不影响点击范围。
 await page.waitForFunction(()=>document.querySelector('tower-voice').shadowRoot.getElementById('orb').getAnimations().length===0,null,{timeout:3000});
 out[px]=await page.evaluate(()=>{let id=x=>document.querySelector('tower-voice').shadowRoot.getElementById(x),r=id('orb').getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2,hit=(dx,dy)=>id('orb').contains(document.querySelector('tower-voice').shadowRoot.elementFromPoint(x+dx,y+dy));return [Math.round(r.width),[[21,0],[-21,0],[0,21],[0,-21]].every(p=>hit(...p))]})}
out.rows=await page.evaluate(()=>{      // 开关本身藏在标签里，手指点的是整个标签；没显示的不算
document.getElementById('tnSet').click();document.querySelector('.stg-tab[data-cat=voice]').click();return [...document.querySelectorAll('section[data-cat=voice] :is(button,a,input)')].map(b=>b.type==='checkbox'?b.closest('label'):b).filter(b=>b.checkVisibility()).map(b=>b.getBoundingClientRect()).map(r=>r.height>=40&&r.left>=0&&r.right<=innerWidth)});''', phone=True)
        self.assertEqual(got['28'], [28, True], '选小的，能点的地方不跟着变小')
        self.assertEqual(got['96'], [96, True])
        self.assertGreater(len(got['rows']), 5, '设置面板没打开')
        self.assertTrue(all(got['rows']))


class VoiceSizeRules(unittest.TestCase):
    def test_question_list_button_sits_left_of_any_size(self):
        self.assertIn('.qj{right:calc(32px + var(--orb-size,44px))}', JUMP_CSS)

    def test_one_default_everywhere(self):
        root = Path(mini.__file__).parents[3]
        found = [(path.name, px) for part in ('tower_app', 'tower_plugins') for path in (root/part).rglob('*.py') for px in re.findall(r'var\(--orb-size,(\d+)px\)', path.read_text())]
        self.assertIn('mirror_ui_jump.py', {name for name, _ in found}, '提问导航跟着小球大小让')
        from tower_app.features.web.core import mirror_plugins as plugins
        if banner_css := plugins.ask('nav.banner_css', default=''):
            self.assertIn('top:max(58px,var(--orb-low,58px))', banner_css, '掉登录提醒让开顶栏里的球')
        self.assertEqual({px for _, px in found}, {str(size.DEFAULT)})
        self.assertIn(f'--orb:var(--orb-size,{size.DEFAULT}px)', mini.CSS)


if __name__ == '__main__':
    unittest.main()
