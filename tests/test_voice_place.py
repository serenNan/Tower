"""语音小球能拖：放哪就待在哪、每一页都一样；电脑上文字框从球那里展开，球在哪都不出屏。"""
import json
import shutil
import unittest

from tests import test_mirror_nav_perf as perf, test_voice_mini_js as mini_js
from tower_plugins.voice.ui import mirror_voice_mini as mini

# 球的真实位置从样式里算出来：电脑按 --mid、--t，手机按 --x、--y
DRAG = '''
 const px=name=>parseFloat(els.host.style[name]),desk=()=>innerWidth>=900;let held=0;els.orb.setPointerCapture=()=>{held++};
 els.orb.getBoundingClientRect=()=>{const big=parseFloat(root['--orb-size']);return desk()?{left:px('--mid')-big/2,top:px('--t'),width:big,height:big}:{left:innerWidth-px('--x')-big,top:innerHeight-px('--y')-big,width:big,height:big}};
 const at=()=>{const r=els.orb.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]},near=(x,y,why)=>{const [a,b]=at();assert.ok(Math.hypot(a-x,b-y)<2,`${why||''} 在 ${a},${b}，该在 ${x},${y}`)};
 const fire=(kind,x,y,more)=>{let stopped=false;for(const fn of els.orb.listeners[kind]||[])fn({clientX:x,clientY:y,button:0,buttons:1,isPrimary:true,pointerId:1,pointerType:'mouse',detail:1,stopImmediatePropagation(){stopped=true},...more});return stopped};
 const drag=(x,y,end='pointerup')=>{const [a,b]=at();fire('pointerdown',a+3,b+3);fire('pointermove',(a+x)/2,(b+y)/2);fire('pointermove',x+3,y+3);fire(end,x+3,y+3);return fire('click',x+3,y+3)};
'''


@unittest.skipUnless(shutil.which('node'), 'node not found')
class VoicePlaceJs(unittest.TestCase):
    run_js = mini_js.VoiceMiniJs.run_js

    def test_stays_where_it_is_dropped(self):
        self.run_js(DRAG+'''
 await turn();const home=at();assert.ok(drag(300,500),'松手不能当成点了一下');near(300,500);assert.ok(held);
 await turn();near(300,500,'换一页');for(const fn of wins.resize)fn();await every();near(300,500,'过一会儿');
 window.innerWidth=global.innerWidth=1600;for(const fn of wins.resize)fn();near(375,500,'窗口变宽，按占几成跟着');window.innerWidth=global.innerWidth=1280;for(const fn of wins.resize)fn();
 assert.strictEqual(root['--orb-cut'],undefined,'标题不用再让它');
 drag(home[0]+9,home[1]+9);near(...home,'放回原处边上就归位');assert.strictEqual(store['tower.voice.place'],'');await turn();near(...home);''')

    def test_a_press_is_still_a_press(self):
        self.run_js(DRAG+'''
 await turn();const [x,y]=at();fire('pointerdown',x,y);fire('pointermove',x+4,y+3);fire('pointerup',x+4,y+3);assert.ok(!fire('click',x+4,y+3),'手抖一下还是点');near(x,y);assert.ok(!store['tower.voice.place']);
 fire('pointerdown',x,y,{button:2});fire('pointermove',x+90,y+90);near(x,y,'右键不拖');fire('pointerdown',x,y,{ctrlKey:true});fire('pointermove',x+90,y+90);near(x,y,'按着 Control 点是右键菜单，不拖');
 fire('pointerdown',x,y);fire('pointermove',300,500);fire('pointerup',300,500);assert.ok(!fire('click',300,500,{detail:0}),'手指拖完浏览器不补那一下点：接着用键盘按，照常算');fire('pointerdown',300,500);fire('pointerup',300,500);assert.ok(!fire('click',300,500),'拖过以后再点，照常算');
 fire('pointerdown',300,500);fire('pointermove',500,500);for(const fn of wins.resize)fn();near(500,500,'正拖着不拽回去');fire('pointercancel',500,500);near(500,500,'拖到一半被系统打断：停在那儿');''')

    def test_never_sticks_to_the_pointer(self):
        self.run_js(DRAG+'''
 await turn();const [x,y]=at();fire('pointerdown',x,y);fire('pointermove',300,500);fire('pointermove',600,600,{buttons:0});near(300,500,'松手没收到（弹了菜单）：键已经抬起就停下');fire('pointermove',700,700,{buttons:0});near(300,500);
 fire('pointerdown',300,500);fire('pointermove',400,500);fire('pointerdown',410,510,{pointerId:2,isPrimary:false});fire('pointermove',900,700,{pointerId:2,isPrimary:false});near(400,500,'第二根手指不能把球抢走');
 fire('pointerup',900,700,{pointerId:2,isPrimary:false});fire('pointermove',500,500);near(500,500,'第二根手指抬起，第一根接着拖');fire('pointerup',500,500);assert.ok(fire('click',500,500));near(500,500);''')

    def test_never_leaves_the_screen(self):
        self.run_js(DRAG+'''
 await turn();drag(-90,-90);near(39,30);drag(9999,9999);near(1280-39,860-30);
 store['tower.voice.place']='[0.99,0.99]';window.innerWidth=global.innerWidth=1000;await turn();near(961,830,'窗口变小也不出去');
 for(const bad of ['坏的','[1]','{"right":18}','[null,3]']){store['tower.voice.place']=bad;await turn();assert.strictEqual(at()[1],27,bad+' 当没拖过')}
 store['tower.voice.size']='96';store['tower.voice.place']='';await turn();assert.ok(at()[1]-48>=27,'大球默认顶部留够上浮放大与光晕余白: '+(at()[1]-48));
 drag(640,-90);assert.ok(at()[1]-48>=30,'大球拖到顶边也留够余白不切光晕: '+(at()[1]-48));''')

    def test_box_opens_towards_the_room(self):
        self.run_js(DRAG+'''
 await turn();assert.ok(!els.host.attrs.up);drag(1200,700);assert.ok(els.host.attrs.up,'球在下半屏：往上展开');drag(300,200);assert.ok(!els.host.attrs.up);
 els.bubble.hidden=false;drag(400,300);assert.ok(els.bubble.hidden,'拖的时候先收起文字框');''')

    def test_dragging_near_an_open_box(self):
        """手机上框开着时拖球，手指按在球哪儿就一直是哪儿；悬浮窗里在框上拖一下再松手，不算点球。"""
        self.run_js(DRAG+'''
 phoneSize();await turn();els.bubble.hidden=false;const [a,b]=at();fire('pointerdown',a+12,b+9);fire('pointermove',a-60,b-200);fire('pointermove',212,309);fire('pointerup',212,309);near(200,300,'球跳到手指底下了');
 window.__tnFloat={};let stopped=0;const press=(kind,x,y)=>{for(const fn of els.bead.listeners[kind]||[])fn({clientX:x,clientY:y,button:0,buttons:1,isPrimary:true,pointerId:1,pointerType:'mouse',detail:1,stopImmediatePropagation(){stopped++}})};
 press('pointerdown',300,40);press('click',302,41);assert.strictEqual(stopped,0);press('pointerdown',300,40);press('pointermove',340,60);press('click',340,60);assert.strictEqual(stopped,1);delete window.__tnFloat;''')

    def test_on_a_phone_makes_way_for_buttons(self):
        """手机上拖过了也不压要点「允许」的卡片、输入栏；让完回到放的地方。"""
        self.run_js(DRAG+'''
 const box=(id,left,top,bottom)=>({id,getBoundingClientRect:()=>({left,right:390,top,bottom,width:390-left,height:bottom-top})}),vars={};
 frames=[{getBoundingClientRect:()=>({left:0,top:0,width:390,height:800}),contentDocument:{addEventListener(){},querySelectorAll:()=>[],documentElement:{style:{getPropertyValue:k=>vars[k]??'',setProperty:(k,v)=>{vars[k]=v}}}}}];
 phoneSize();await turn();near(350,664);assert.strictEqual(vars['--orb-in'],'48px');drag(60,700);near(60,700);await turn();near(60,700,'换一页');assert.strictEqual(vars['--orb-in'],'','球走开了，管家页的字不用再绕');
 composer=box('appr',0,500,770);await every();near(60,466,'卡片冒出来：让到它上面');composer=null;await every();near(60,700,'卡片没了：回到放的地方');
 composer=box('say',0,680,770);await every();near(60,646,'不压输入栏');composer=box('appr',200,500,770);await every();near(60,700,'够不着就不用让');composer=null;
 drag(200,9999);near(200,844-34-66-22,'最低到底部导航上面，不盖住它');
 els.floor.getBoundingClientRect=()=>({bottom:innerHeight-158,height:59});drag(200,-50);near(200,59+8+22,'别伸进状态栏');drag(60,700);
 frames[0].contentDocument.querySelectorAll=()=>[box('say',0,640,770)];await every();near(60,606,'管家页小窗里的输入框也不压');''')

    def test_on_a_phone_the_box_stays_clear_too(self):
        """框比球宽、比球高：球没碰到的输入框、按钮条，框也让开；键盘弹着就排到键盘上面。球都不动。"""
        self.run_js(DRAG+'''
 const box=(id,left,top,bottom)=>({id,getBoundingClientRect:()=>({left,right:390,top,bottom,width:390-left,height:bottom-top})}),lift=()=>parseInt(els.host.style['--lift']);
 const views={resize:[],scroll:[]};window.visualViewport={scale:1,height:844,offsetTop:0,addEventListener:(kind,fn)=>views[kind].push(fn)};
 phoneSize();await turn();near(350,664);assert.strictEqual(lift(),33,'贴着球，压住框沿一点');assert.ok(els.host.attrs.up);assert.deepStrictEqual([els.host.style['--mid'],els.host.style['--t']],['350px','642px'],'框从球那里长');
 frames=[{getBoundingClientRect:()=>({left:0,top:0,width:390,height:800}),contentDocument:{addEventListener(){},querySelectorAll:()=>[box('say',12,640,760)],documentElement:{style:{getPropertyValue:()=>'',setProperty(){}}}}}];
 await every();near(350,664,'管家页：球照旧在输入框右上角');assert.strictEqual(lift(),686-632,'框排在输入框上面');frames=[];
 composer=box('act',200,650,690);drag(100,664);await every();near(100,664);assert.strictEqual(lift(),686-642,'球够不着的按钮条，框会压到');composer=null;await every();assert.strictEqual(lift(),33);
 window.visualViewport.height=500;window.visualViewport.offsetTop=0;for(const fn of views.resize)fn();near(100,664,'键盘弹出来球不挪');assert.strictEqual(lift(),686-492,'框在键盘上面');window.visualViewport.height=844;for(const fn of views.resize)fn();assert.strictEqual(lift(),33);
 window.visualViewport.height=500;window.visualViewport.offsetTop=120;for(const fn of views.scroll)fn();assert.strictEqual(lift(),686-612,'键盘弹着又滚了一下');assert.strictEqual(els.host.style['--roof'],'120px');window.visualViewport.height=844;window.visualViewport.offsetTop=0;for(const fn of views.scroll)fn();
 composer=box('appr',0,424,726);await every();near(100,390);assert.ok(els.host.attrs.up,'卡片把球顶到上半屏：下面没地方，照旧往上长');assert.strictEqual(lift(),33);composer=null;
 drag(195,370);await every();assert.ok(!els.host.attrs.up);window.visualViewport.height=440;composer=box('say',0,380,430);for(const fn of views.resize)fn();assert.ok(els.host.attrs.up,'键盘加输入框把下面占了');window.visualViewport.height=844;composer=null;
 drag(100,200);await every();assert.ok(!els.host.attrs.up);assert.strictEqual(lift(),0);composer=box('say',0,700,770);await every();assert.strictEqual(lift(),844-692,'往下长的，最多长到输入框上面');
 window.innerWidth=global.innerWidth=1280;for(const fn of wins.resize)fn();assert.ok('desk' in els.host.attrs);assert.strictEqual(lift(),0,'变宽屏了就不用让');''')

    def test_nothing_is_measured_while_idle(self):
        self.run_js(DRAG+'''let looks=0;const was=els.floor.getBoundingClientRect;await turn();drag(300,500);els.floor.getBoundingClientRect=()=>{looks++;return was()};for(const fn of wins.resize)fn();assert.ok(looks>0,'定一次位就要量它');looks=0;for(let i=0;i<5;i++)await every();assert.strictEqual(looks,0,'电脑上平时不定时重新定位');''')

    def test_dragging_avoids_redundant_root_and_layout_work(self):
        """拖动时：不反复写根样式触发整页重算，手机端不每帧重复量 floor 引发回流。"""
        self.run_js(DRAG+'''
 await turn();
 let rootSets=0,rootRems=0;const set0=root.setProperty,rem0=root.removeProperty;
 root.getPropertyValue=k=>root[k]??'';
 root.setProperty=(k,v)=>{rootSets++;set0.call(root,k,v)};root.removeProperty=k=>{rootRems++;rem0.call(root,k)};
 const [x,y]=at();fire('pointerdown',x,y);
 for(let i=1;i<=10;i++)fire('pointermove',300+i*15,400+i*10);
 assert.ok(rootSets<=1,'拖动期间 --orb-low 没变就不反复写根样式: '+rootSets);
 assert.ok(rootRems<=1,'拖动期间 --orb-cut 清一次就够: '+rootRems);
 fire('pointerup',450,500);
 phoneSize();await turn();
 let floorReads=0;const f0=els.floor.getBoundingClientRect;els.floor.getBoundingClientRect=()=>{floorReads++;return f0()};
 const [px0,py0]=at();fire('pointerdown',px0,py0);
 for(let i=1;i<=10;i++)fire('pointermove',px0-i*10,py0-i*15);
 assert.strictEqual(floorReads,1,'手机拖动只在抬起那一刻量一次 floor，不每帧回流: '+floorReads);
 fire('pointerup',px0-100,py0-150);''')


@unittest.skipUnless(perf.NODE, '需要 node')
class VoicePlaceLayout(unittest.TestCase):
    run_browser = perf.PerfDockLayoutTest.run_browser

    def test_the_box_grows_from_under_the_ball_wherever_it_is(self):
        '''球放在四角、四边、中间，字少字多：球一直看得见、点得到、位置不变，压着框沿一点；框不出屏，字都在里面，球胀到最大也不压字；皮怎么缩见 test_the_box_only_scales。'''
        fixture = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS + 'body{margin:0}</style><body><tower-voice></tower-voice><script>'
                   'document.querySelector("tower-voice").attachShadow({mode:"open"}).innerHTML=' + json.dumps('<style>'+mini.CSS+'*,:before,:after{transition:none!important;animation:none!important}</style>'+mini.BODY) + '</script>')
        for phone in (False, True):
            with self.subTest('手机' if phone else '电脑'):
                self.assertEqual(self.run_browser(r'''return await page.evaluate(()=>{
let host=document.querySelector('tower-voice'),desk=innerWidth>=900,root=host.shadowRoot,id=x=>root.getElementById(x),bad=[],W=innerWidth,H=innerHeight,bubble=id('bubble'),orb=id('orb'),box=x=>x.getBoundingClientRect(),same=(a,b)=>['left','top','width','height'].every(k=>Math.abs(a[k]-b[k])<1);
host.toggleAttribute('desk',desk);id('confirm').hidden=true;
for(let size of [28,44,61,96])for(let x of [size/2+17,...(desk?[150,W-223,W-150]:[]),W/2,W-size/2-17])for(let t of [8,H/2-60,H/2+20,H-size-8])for(let words of ['好','这句话长一点，要折成两三行才放得下，'.repeat(9)]){
 document.documentElement.style.setProperty('--orb-size',size+'px'); host.style.setProperty('--mid',x+'px');host.style.setProperty('--t',t+'px');host.style.setProperty('--x',W-x-size/2+'px');host.style.setProperty('--y',H-t-size+'px');host.toggleAttribute('up',t+size/2>H/2);id('mine').textContent=id('answer').textContent=words;
 let where=[size,x,t,words.length].join();bubble.hidden=false;bubble.style.display='';
 let b=box(bubble),o=box(orb),skin=box(id('bead')),parts=['mine','answer'].map(part=>[part,box(id(part))]);
 if(o.width!==size)bad.push(where+' 大小不对');if(b.left<0||b.top<0||b.right>W||b.bottom>H)bad.push(where+' 出屏');if(!same(skin,b))bad.push(where+' 皮没铺满框');let up=t+size/2>H/2,over=up?b.bottom-o.top:o.bottom-b.top;if(o.left<b.left||o.right>b.right||over<size*.15||over>size*.35)bad.push(where+' 框没贴着球 '+over);
 if(Math.abs(o.left+size/2-x)>1||Math.abs(o.top-t)>1)bad.push(where+' 球挪了');if(root.elementFromPoint(o.left+size/2,o.top+size*(up?.12:.88))?.closest('#orb')!==orb||getComputedStyle(orb).opacity!=='1')bad.push(where+' 框开着球就看不见了');
 let far=size*.61,mid=o.top+size/2;for(let [part,r] of parts)if(r.right>x-far&&r.left<x+far&&(up?r.bottom>mid-far:r.top<mid+far))bad.push(where+' 球压着 '+part);
 for(let [part,r] of parts){if(!r.width)bad.push(where+' 看不见 '+part);if(r.left<b.left+3||r.right>b.right-3||r.top<b.top+3||r.bottom>b.bottom-3)bad.push(where+' 贴边 '+part)}
 if(root.elementFromPoint(b.left+30,up?b.top+3:b.bottom-3)?.id!=='bead')bad.push(where+' 框边上点不到球');
 bubble.hidden=true;if(root.elementFromPoint(o.left+size/2,o.top+size/2)?.closest('#orb')!==orb)bad.push(where+' 收起后点不到球');
}return bad});''', {'width': 390, 'height': 844} if phone else {'width': 1280, 'height': 800}, fixture, phone=phone), [])

    def test_the_box_only_scales(self):
        """长大、收回时每一帧都改宽高、圆角、阴影就卡：只许动缩放、透明度和颜色。头一帧、最后一帧缩在球后面不露角，途中又变从半路接着。"""
        got = self.drags(False, """out.on=await page.evaluate(async()=>{
const root=document.querySelector('tower-voice').shadowRoot,id=x=>root.getElementById(x),bubble=id('bubble'),bead=id('bead'),tick=()=>new Promise(done=>setTimeout(done)),box=()=>{const r=bead.getBoundingClientRect();return [r.left,r.top,r.right,r.bottom]},skin=()=>bead.getAnimations().find(one=>one.id==='skin');
const ran=()=>[...new Set(root.getAnimations().flatMap(one=>one.transitionProperty||one.animationName||Object.keys(one.effect.getKeyframes()[0])).filter(name=>!['offset','easing','composite','computedOffset','display'].includes(name)&&!name.startsWith('--tone')))].sort(),out={};
const at=ms=>{const one=skin();one.pause();one.currentTime=ms;return box()},inside=(r,o)=>r[0]>=o.left&&r[1]>=o.top&&r[2]<=o.right&&r[3]<=o.bottom;
id('answer').textContent='打开了接单页面';bubble.hidden=false;await tick();out.open=ran();const ball=id('orb').getBoundingClientRect();out.born=inside(at(0),ball);const half=at(60);out.grows=half[2]-half[0]>60;skin().play();
bubble.hidden=true;await tick();const from=at(0);out.joint=Math.max(...from.map((one,i)=>Math.abs(one-half[i])))<60;out.shut=ran();out.gone=inside(at(319.9),ball);skin().finish();
for(let i=0;i<40&&getComputedStyle(bubble).display!=='none';i++)await new Promise(done=>setTimeout(done,50));out.hidden=getComputedStyle(bubble).display;bubble.hidden=false;await tick();out.again=inside(at(0),ball);skin().finish();const full=box(),b=bubble.getBoundingClientRect();out.full=Math.abs(full[2]-full[0]-b.width)<1&&Math.abs(full[3]-full[1]-b.height)<1;return out});
await page.evaluate(()=>{document.querySelector('tower-voice').shadowRoot.getElementById('bubble').hidden=true});await page.waitForTimeout(450);await page.emulateMedia({reducedMotion:'reduce'});out.on.calm=await page.evaluate(async()=>{const id=x=>document.querySelector('tower-voice').shadowRoot.getElementById(x);id('bubble').hidden=false;await new Promise(done=>setTimeout(done,50));return Math.abs(id('bead').getBoundingClientRect().width-id('bubble').offsetWidth)<1});""")['on']
        self.assertTrue(got.pop('calm'), '收过一次再打开「减少动态效果」：框直接是整个，不停在小的那头')
        self.assertIn('transform', got['open'])
        self.assertLessEqual(set(got.pop('open')) | set(got.pop('shut')), {'transform', 'opacity', 'filter', 'z-index'})
        self.assertEqual(got, dict(born=True, grows=True, joint=True, gone=True, hidden='none', again=True, full=True))

    def test_words_never_stick_out_while_the_box_grows(self):
        """框开着时字变多：字一下就排好了，框要三分之一秒才长到，中间哪一刻字都不能露在框外；慢慢起步，长完不留痕迹。"""
        for phone in (False, True):
            with self.subTest(phone=phone):
                got = self.drags(phone, """out.on=await page.evaluate(async()=>{
const root=document.querySelector('tower-voice').shadowRoot,id=x=>root.getElementById(x),bubble=id('bubble'),bead=id('bead'),wait=ms=>new Promise(done=>setTimeout(done,ms)),out={bad:[]};
id('answer').textContent='打开了';bubble.hidden=false;await wait(500);await Promise.all(bead.getAnimations().filter(one=>one.id==='skin').map(one=>one.finished.catch(()=>{})));const was=bead.getBoundingClientRect();
id('answer').textContent='打开了接单页面，里面有三条新的在等你看，第一条是昨天那单，客户问什么时候能交，另外两条是新来的询价，要不要我先念给你听？';
await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));const runs=[...bubble.children].flatMap(one=>one.getAnimations()).filter(one=>one.id==='skin');out.runs=runs.length;
const seen=()=>{const word=id('answer').getBoundingClientRect(),cut=(/inset\\((.*)\\)/.exec(getComputedStyle(id('answer')).clipPath)?.[1]||'0px').split(' ').map(parseFloat),[t,r=t,b=t,l=r]=cut;return [word.left+l,word.top+t,word.right-r,word.bottom-b]};
for(const one of runs)one.pause();for(const at of [0,20,60,120,200,280,319]){for(const one of runs)one.currentTime=at;const box=bead.getBoundingClientRect(),word=seen();if(at===0)out.start=Math.abs(box.width-was.width)<2;if(at===20)out.slow=box.width-was.width<(bubble.offsetWidth-was.width)*.1+1;
 if(word[0]<box.left-1||word[1]<box.top-1||word[2]>box.right+1||word[3]>box.bottom+1)out.bad.push([at,...word.map(Math.round),Math.round(box.left),Math.round(box.top),Math.round(box.right),Math.round(box.bottom)])}
for(const one of runs)one.finish();await wait(30);out.after=[getComputedStyle(id('answer')).clipPath,Math.abs(bead.getBoundingClientRect().width-bubble.offsetWidth)<1];return out});""")['on']
                self.assertGreater(got.pop('runs'), 1)
                self.assertEqual(got, dict(bad=[], start=True, slow=True, after=['none', True]))

    def test_buttons_and_the_input_stay_inside_a_growing_box(self):
        """框长大时，「确认」按钮、改字的输入框哪一刻都不露在框外；长完点得到；已经在里面的，再多一行字也不闪；半路收起再开不留痕迹。"""
        for phone, up in ((False, False), (True, True)):
            with self.subTest(phone=phone):
                got = self.drags(phone, """out.on=await page.evaluate(async()=>{
const host=document.querySelector('tower-voice'),root=host.shadowRoot,id=x=>root.getElementById(x),bubble=id('bubble'),form=host.querySelector('form'),wait=ms=>new Promise(done=>setTimeout(done,ms)),frame=()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))),out={bad:[],faint:[]};
const skins=()=>[...bubble.children,form].flatMap(one=>one.getAnimations()).filter(one=>one.id==='skin');
const watch=async(name,one)=>{await frame();const runs=skins();for(const run of runs)run.pause();for(const at of [0,60,120,200,300]){for(const run of runs)run.currentTime=at;const box=id('bead').getBoundingClientRect(),r=one.getBoundingClientRect(),style=getComputedStyle(one),[t,x=t,b=t,l=x]=(/inset\\((.*)\\)/.exec(style.clipPath)?.[1]||'0px').split(' ').map(parseFloat);
 if(r.height-t-b>1&&(r.top+t<box.top-1||r.bottom-b>box.bottom+1||r.left+l<box.left-1||r.right-x>box.right+1))out.bad.push([name,at]);if(name==='多一行'&&style.opacity!=='1')out.faint.push(at)}
 for(const run of runs)run.finish();await wait(30);return runs.length>1};
id('answer').textContent='打开了';bubble.hidden=false;await wait(500);out.up=host.hasAttribute('up');
id('confirmText').textContent='要发给接单吗：明天下午三点之前把那份报价单改好发过来';id('confirm').hidden=false;out.cut=[await watch('确认',id('confirm'))];
await wait(400);const r=id('accept').getBoundingClientRect();out.hit=root.elementFromPoint(r.left+r.width/2,r.top+r.height/2)?.id;
id('answer').textContent='打开了接单页面，里面有三条新的在等你看，第一条是昨天那单，客户问什么时候能交，另外两条是新来的询价，要不要我先念给你听？';await watch('多一行',id('confirm'));
id('confirm').hidden=true;id('answer').textContent='打开了';await wait(500);form.hidden=false;out.cut.push(await watch('输入框',form));
id('answer').textContent='打开了接单页面，里面有三条新的在等你看，第一条是昨天那单，客户问什么时候能交，另外两条是新来的询价。';await frame();bubble.hidden=true;await wait(450);bubble.hidden=false;await wait(500);out.left=[skins().length,getComputedStyle(form).clipPath];return out});""")['on']
                self.assertEqual(got, dict(bad=[], faint=[], up=up, cut=[True, True], hit='accept', left=[0, 'none']))

    def test_only_moves_when_there_is_something_to_tell(self):
        '''球照总表动，框跟着声音、跟着颜色流动；在想时框不动，两样一起动开销翻倍。待命、停下都一点不动。'''
        fixture = ('<!doctype html><style>' + perf.TOKENS + 'body{margin:0}</style><body><tower-voice desk style="--mid:640px;--t:8px"></tower-voice><script>'
                   'document.querySelector("tower-voice").attachShadow({mode:"open"}).innerHTML=' + json.dumps('<style>'+mini.CSS+'</style>'+mini.BODY) + '</script>')
        got = self.run_browser(r'''return await page.evaluate(async()=>{
let root=document.querySelector('tower-voice').shadowRoot,id=x=>root.getElementById(x),main=root.querySelector('main'),wait=ms=>new Promise(done=>setTimeout(done,ms)),out={};id('answer').textContent='回答';id('confirm').hidden=true;
for(let open of [true,false])for(let phase of ['listening','thinking','speaking','standby','muted','lost','off']){
 main.dataset.phase=phase;id('bubble').hidden=!open;await wait(420);id('bead').style.setProperty('--loud',1);await wait(300);await Promise.all(root.querySelector('#bead i').getAnimations().map(one=>one.finished.catch(()=>{})));      // 忙时晚画，固定等会量到半路

 out[phase+(open?'':' 收起')]=[root.getAnimations().map(one=>one.animationName).filter(name=>open&&name).sort().join(),open?getComputedStyle(root.querySelector('#bead i')).scale:0,Math.round(id('bead').getBoundingClientRect().width-id('bubble').getBoundingClientRect().width),getComputedStyle(root.querySelector('#bead i')).transitionProperty.includes('scale')];id('bead').style.setProperty('--loud',0)}
return out});''', {'width': 1280, 'height': 800}, fixture)
        moving = {phase: got[phase][0] for phase in got}
        self.assertEqual({phase: name for phase, name in moving.items() if name}, dict(thinking='ball-breathe,ball-turn', speaking='ball-bounce,ball-turn,ball-turn'), '在想只有球摇摆、流光，在答球轻弹、球和框的颜色都流动；别的状态都没有动画')
        self.assertEqual([got[phase][1] for phase in ('listening', 'standby', 'muted', 'lost', 'off')], ['0.97 0.88'] + ['none'] * 4, '只有听你说话时跟着声音')
        self.assertEqual({got[phase][2] for phase in got if '收起' not in phase}, {0}, '框自己不晃')
        self.assertEqual([phase for phase in got if got[phase][3]], ['listening'], '这段过渡留到在想，每帧都重画，开销翻一倍多')

    def test_confirm_buttons_never_leave_the_box(self):
        """手机横过来、小屏、球很大又在正中：要确认的话再长，自己滚，「确认发送」「取消」都点得到。"""
        fixture = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS + 'body{margin:0}</style><body><tower-voice></tower-voice><script>'
                   'document.querySelector("tower-voice").attachShadow({mode:"open"}).innerHTML=' + json.dumps('<style>'+mini.CSS+'*,:before,:after{transition:none!important;animation:none!important}</style>'+mini.BODY) + '</script>')
        for width, height in ((844, 390), (874, 402), (667, 375), (375, 667), (402, 874), (1280, 640)):
            with self.subTest(f'{width}×{height}'):
                self.assertEqual(self.run_browser(r'''return await page.evaluate(()=>{
let host=document.querySelector('tower-voice'),root=host.shadowRoot,id=x=>root.getElementById(x),bad=[],W=innerWidth,H=innerHeight,box=x=>x.getBoundingClientRect();host.toggleAttribute('desk',W>=900);id('confirm').hidden=false;
for(let size of [28,44,96])for(let t of [8,H/2-size/2-1,H/2-size/2+1,H-size-8])for(let x of [size/2+17,W/2,W-size/2-17])for(let words of ['下午一点叫我出门。','这句话很长，要折成好几行才放得下，'.repeat(10)])for(let said of ['提醒我带伞','我自己说的这句也很长，'.repeat(12)]){
 document.documentElement.style.setProperty('--orb-size',size+'px');host.style.cssText=`--mid:${x}px;--t:${t}px;--x:${W-x-size/2}px;--y:${H-t-size}px`;host.toggleAttribute('up',t+size/2>H/2);id('mine').textContent=said;id('why').textContent='这句要发吗？';id('confirmText').textContent=words;id('bubble').hidden=false;
 let where=[size,Math.round(x),Math.round(t),words.length,said.length].join(),b=box(id('bubble'));if(b.top<0||b.bottom>H)bad.push(where+' 框出屏');if(box(id('confirmText')).height<24)bad.push(where+' 要发的话看不见 '+box(id('confirmText')).height);
 for(let name of ['reject','accept']){let r=box(id(name));if(r.bottom>b.bottom-3||r.top<b.top+3)bad.push(where+' 出框 '+name+' '+Math.round(r.bottom-b.bottom));if([[r.left+4,r.top+r.height/2],[r.right-4,r.top+r.height/2],[r.left+r.width/2,r.top+3],[r.left+r.width/2,r.bottom-3]].some(([a,c])=>root.elementFromPoint(a,c)?.id!==name))bad.push(where+' 点不到 '+name)}
}return bad});''', {'width': width, 'height': height}, fixture, phone=width < 900), [])

    def test_every_look_is_cheap_to_draw(self):
        '''球动起来只许动一层：跟着声音变大小的过渡只在听的时候带着（换样子时的颜色渐变不算，变完就停），平时画多大就是多大、不能缩着，不然每一帧都要重画。换样子的途中球也不忽然变大（在答时轻弹，最多大一成）。'''
        fixture = ('<!doctype html><style>' + perf.TOKENS + 'body{margin:0}</style><body><tower-voice desk style="--mid:640px;--t:8px"></tower-voice><script>'
                   'document.querySelector("tower-voice").attachShadow({mode:"open"}).innerHTML=' + json.dumps('<style>'+mini.CSS+'</style>'+mini.BODY) + '</script>')
        got, flash = self.run_browser(r'''return await page.evaluate(async()=>{let root=document.querySelector('tower-voice').shadowRoot,ball=root.getElementById('ball'),out={},flash=[],frame=()=>new Promise(done=>requestAnimationFrame(done));
for(let phase of ['listening','thinking','speaking','standby']){root.querySelector('main').dataset.phase=phase;await new Promise(done=>setTimeout(done,200));for(const one of ball.getAnimations())if(one.animationName)one.cancel();      // 动起来的摇摆、轻弹不算，量的是它平时画多大
 const now=getComputedStyle(ball);out[phase]=[now.transitionProperty.split(', ').some(name=>['scale','transform','all'].includes(name)),['none','matrix(1, 0, 0, 1, 0, 0)'].includes(now.transform),Math.round(ball.getBoundingClientRect().width*10)/10]}
for(let from of ['listening','thinking','speaking','standby'])for(let to of ['listening','speaking','standby'])if(from!==to){let main=root.querySelector('main');main.dataset.phase=from;await frame();await frame();main.dataset.phase=to;for(let i=0,big=0;i<12;i++){big=Math.max(big,ball.getBoundingClientRect().width);await frame();if(i===11&&big>(from==='thinking'?48.5:to==='speaking'?43.7:39.7))flash.push(from+'→'+to+' '+big)}}
return [out,flash]});''', {'width': 1280, 'height': 800}, fixture)
        self.assertEqual(got, dict(listening=[True, True, 39.6], thinking=[False, True, 39.6], speaking=[False, True, 39.6], standby=[False, True, 39.6]))
        self.assertEqual(flash, [], '换样子的那一下球忽然变大')

    def drags(self, phone, act):
        '''真页面、真脚本：开一页，拖一下，换一页。'''
        html = ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>' + perf.TOKENS + 'body{margin:0;height:3000px}img{position:absolute;inset:0;width:100%;height:900px}</style><body data-csrf="t"><img src="data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27/%3E">'      # 球底下有图片：浏览器会以为在拖图片，把拖动抢走
                '<script>window.asked=[];window.fetch=async(url,o)=>{asked.push(url);return {ok:true,status:200,headers:{get:()=>null},json:async()=>({ok:true,running:false,channel:"web",log:[]})}}</script><script>' + mini.JS.replace('</', '<\\/') + '</script>')
        return self.run_browser('const HTML='+json.dumps(html)+r''';await page.route('http://tower.test/**',one=>one.fulfill({contentType:'text/html; charset=utf-8',body:HTML}));
let open=async path=>{await page.goto('http://tower.test'+path);await page.waitForTimeout(300)},ball=()=>page.evaluate(()=>{let r=document.querySelector('tower-voice').shadowRoot.getElementById('orb').getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2].map(Math.round)}),asked=()=>page.evaluate(()=>asked.filter(url=>!url.includes('far=1')).length);      // far=1 是看手机有没有叫它翻页，不算

await open('/s');let [x,y]=await ball(),out={};'''+act+'''out.asked=await asked();out.scroll=await page.evaluate(()=>scrollY);await open('/todo');out.next=await ball();return out;''',
                                {'width': 390, 'height': 844} if phone else {'width': 1280, 'height': 800}, phone=phone)

    def test_really_drags_with_a_mouse(self):
        got = self.drags(False, '''await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(700,400,{steps:4});out.during=await ball();await page.mouse.move(900,600,{steps:4});await page.mouse.up();await page.waitForTimeout(100);out.after=await ball();''')
        self.assertEqual(got, dict(during=[700, 400], after=[900, 600], next=[900, 600], asked=0, scroll=0))

    OPEN = "await page.evaluate(()=>{const r=document.querySelector('tower-voice').shadowRoot;r.getElementById('answer').textContent='现在有两件事在等你。';r.getElementById('bubble').hidden=false;const two=()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));return two().then(()=>Promise.all(r.getAnimations().filter(one=>one.transitionProperty||one.id==='skin').map(one=>one.finished.catch(()=>{}))))});"      # 等它真长完：测试浏览器偶尔卡帧，固定等会赶在前头
    STATE = "await page.evaluate(()=>{const r=document.querySelector('tower-voice').shadowRoot;return [r.getElementById('bubble').hidden,r.getElementById('menu').hidden]})"

    def test_the_box_is_still_the_ball(self):
        """摊成框以后，框边上照样能拖、能右键；点框不开口；字还能选中。"""
        edge = "const r=await page.evaluate(()=>{const b=document.querySelector('tower-voice').shadowRoot.getElementById('bubble').getBoundingClientRect();return [b.left,b.top,b.width,b.height]});const [ex,ey]=[r[0]+12,r[1]+r[3]/2];"
        with self.subTest('拖'):
            got = self.drags(False, self.OPEN + edge + "await page.mouse.move(ex,ey);await page.mouse.down();await page.mouse.move(700,400,{steps:4});out.during=await ball();out.shut=(" + self.STATE + ")[0];await page.mouse.move(900,600,{steps:4});await page.mouse.up();await page.mouse.move(902,601);await page.waitForTimeout(900);out.after=await ball();out.later=(" + self.STATE + ")[0];")
            self.assertEqual(got, dict(during=[700, 400], shut=True, later=True, after=[900, 600], next=[900, 600], asked=0, scroll=0))
        with self.subTest('点'):
            self.assertEqual(self.drags(False, self.OPEN + edge + "await page.mouse.click(ex,ey);await page.waitForTimeout(100);")['asked'], 0, '点框不开口，只有小球管说话')
        with self.subTest('右键'):
            got = self.drags(False, self.OPEN + edge + "await page.mouse.click(ex,ey,{button:'right'});await page.waitForTimeout(450);await page.waitForTimeout(500);await page.mouse.move(ex+1,ey);await page.waitForTimeout(800);out.state=" + self.STATE + ";await page.keyboard.press('Escape');await page.mouse.move(300,600);await page.mouse.move(x,y,{steps:2});await page.waitForTimeout(900);out.back=" + self.STATE + ";")
            self.assertEqual((got['state'], got['asked']), ([True, False], 0), '框收起，菜单出来，过一会儿也不弹回来')
            self.assertEqual(got['back'], [True, True], '没人说话：鼠标停在球上也不弹框')
        with self.subTest('框收起时鼠标正停在球上'):
            got = self.drags(False, "await page.mouse.move(x,y);" + self.OPEN + "await page.evaluate(()=>{document.querySelector('tower-voice').shadowRoot.getElementById('bubble').hidden=true});await page.waitForTimeout(1200);out.state=" + self.STATE + ";await page.mouse.move(x+6,y);await page.waitForTimeout(900);out.again=" + self.STATE + ";")
            self.assertEqual((got['state'][0], got['again'][0]), (True, True), '没人说话：鼠标怎么动都不弹框')
        with self.subTest('选字'):
            got = self.drags(False, self.OPEN + "const w=await page.evaluate(()=>{const b=document.querySelector('tower-voice').shadowRoot.getElementById('answer').getBoundingClientRect();return [b.left,b.top+b.height/2,b.right]});await page.mouse.move(w[0]+1,w[1]);await page.mouse.down();await page.mouse.move(w[2]-2,w[1],{steps:4});await page.mouse.up();out.picked=await page.evaluate(()=>String(document.querySelector('tower-voice').shadowRoot.getSelection?.()||getSelection()));out.state=" + self.STATE + ";")
            self.assertIn('两件事', got['picked'])
            self.assertEqual((got['state'][0], got['asked']), (False, 0))

    def test_a_click_still_clicks(self):
        got = self.drags(False, '''await page.mouse.click(x,y);await page.waitForTimeout(100);out.home=await ball();''')
        self.assertGreater(got['asked'], 0, '点一下照样开语音')
        self.assertEqual(got['home'], got['next'])

    def test_really_drags_with_a_finger(self):
        got = self.drags(True, '''let cdp=await page.context().newCDPSession(page),touch=(type,...at)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:at.length?[{x:at[0],y:at[1]}]:[]});
await touch('touchStart',x,y);for(let i=1;i<=6;i++)await touch('touchMove',x+(80-x)*i/6,y+(300-y)*i/6);await touch('touchEnd');await page.waitForTimeout(400);out.after=await ball();''')
        self.assertEqual(got, dict(after=[80, 300], next=[80, 300], asked=0, scroll=0))

    def test_the_box_under_a_finger(self):
        """手机上球摊成了框：点框、点字都不开口；划一下收起，球不跟着跑；点确认只是确认。"""
        start = "let cdp=await page.context().newCDPSession(page),touch=(type,...at)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:at.length?[{x:at[0],y:at[1]}]:[]}),tap=async(a,b)=>{await touch('touchStart',a,b);await touch('touchEnd');await page.waitForTimeout(150)};" + self.OPEN + "const spot=name=>page.evaluate(name=>{const b=document.querySelector('tower-voice').shadowRoot.getElementById(name).getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2,b.left,b.top]},name);await page.waitForTimeout(400);"
        for name, where in (('点字', "const [a,b]=await spot('answer');await tap(a,b);"), ('点框边', "const [,,a,b]=await spot('bubble');await tap(a+14,b+30);")):
            with self.subTest(name):
                self.assertEqual(self.drags(True, start + where)['asked'], 0)
        with self.subTest('划'):
            got = self.drags(True, start + "const [,,a,b]=await spot('bubble');await touch('touchStart',a+14,b+20);for(let i=1;i<=6;i++)await touch('touchMove',a+14,b+20+i*10);await touch('touchEnd');await page.waitForTimeout(400);out.shut=(" + self.STATE + ")[0];out.home=await ball();out.was=[x,y];")
            self.assertEqual((got['shut'], got['home'], got['next'], got['asked']), (True, got['was'], got['was'], 0))
        with self.subTest('「允许」卡片很高'):
            got = self.drags(True, "await page.evaluate(()=>{const one=document.createElement('div');one.id='appr';one.style.cssText='position:fixed;left:0;right:0;top:424px;height:302px';document.body.append(one);dispatchEvent(new Event('resize'))});" + start + "out.box=await page.evaluate(()=>{const id=x=>document.querySelector('tower-voice').shadowRoot.getElementById(x),r=x=>{const b=id(x).getBoundingClientRect();return [b.top,b.bottom].map(Math.round)};id('confirm').hidden=false;id('confirmText').textContent='下午一点叫我出门。';return {frame:r('bubble'),yes:r('accept'),say:r('answer')}});")['box']
            self.assertLess(got['frame'][1], 424, '压着卡片')
            self.assertTrue(got['frame'][0] < got['say'][0] and got['yes'][1] < got['frame'][1] and got['yes'][1]-got['yes'][0] >= 44, got)
        with self.subTest('取消按钮'):
            got = self.drags(True, start + "await page.evaluate(()=>{const id=x=>document.querySelector('tower-voice').shadowRoot.getElementById(x);id('confirm').hidden=false;id('reject').onclick=()=>{window.no=(window.no||0)+1}});await page.waitForTimeout(350);const [a,b]=await spot('reject');await tap(a,b);out.no=await page.evaluate(()=>window.no);")
            self.assertEqual((got['no'], got['asked']), (1, 0))
