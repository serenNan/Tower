"""设置里挑麦克风、检测麦克风：假页面假麦克风在 node 里跑，重点是怎么停都不能漏关麦克风。"""
import shutil
import subprocess
import unittest

from tests.test_voice_web import routes  # noqa: F401  先把服务端导入路径准备好
from tower_plugins.voice.ui import mirror_voice_ear as ear, mirror_voice_mics as mics, mirror_voice_prefs as prefs

WORLD = r'''
const assert=require('assert');const flush=async()=>{for(let i=0;i<12;i++)await new Promise(r=>setImmediate(r))};
const make=()=>({style:{},attrs:{},kids:[],textContent:'',setAttribute(k,v){this.attrs[k]=v},append(one){this.kids.push(one)},replaceChildren(...all){this.kids=all},click(){this.onclick?.()},focus(){}});
const els={'.mic-list':make(),'[data-mic-try]':make(),'[data-mic-say]':make(),'.mic-bar i':make()};let shown=true;const set={hidden:false,getClientRects:()=>shown?[1]:[]};
const docs={},wins={};global.CustomEvent=class{constructor(t,o){this.type=t;this.detail=o?.detail}};global.window={isSecureContext:true,addEventListener:(k,fn)=>{wins[k]=fn},dispatchEvent(){}};global.location={hash:''};
global.document={hidden:false,querySelector:q=>els[q.replace('#micSet ','')]||null,getElementById:id=>id==='micSet'?set:null,createElement:make,addEventListener(k,fn){(docs[k]||=[]).push(fn)}};
const store={};global.localStorage={getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=v}};
const said=[];global.BroadcastChannel=window.BroadcastChannel=class{postMessage(one){said.push(one.testing)}};
let level=.1,open=0,wait=null;const all=[['a','蓝牙耳机'],['b','外置麦克风']],tracks=[];
Object.defineProperty(global,'navigator',{value:{mediaDevices:{addEventListener(){},enumerateDevices:async()=>all.map(([deviceId,label])=>({kind:'audioinput',deviceId,label})),
 getUserMedia:async({audio})=>{if(wait)await wait;const id=audio.deviceId?.exact,one=id?all.find(o=>o[0]===id):all[0];if(!one)throw Object.assign(Error('x'),{name:'OverconstrainedError'});open++;let on=true;const track={label:one[1],stop(){if(on)open--;on=false}};tracks.push(track);return {getTracks:()=>[track]}}}}});
global.AudioContext=class{createAnalyser(){return {getFloatTimeDomainData(to){to.fill(level)}}}createMediaStreamSource(){return {connect(){}}}async resume(){}async close(){}};
let beats=new Map(),n=0;global.setInterval=(fn,ms)=>{beats.set(++n,[fn,ms]);return n};global.clearInterval=id=>beats.delete(id);global.setTimeout=fn=>{setImmediate(fn);return 1};
const tick=(times,every)=>{for(let i=0;i<times;i++)for(const [fn,ms] of [...beats.values()])if(ms===every)fn()};
const tap=async()=>{for(const fn of docs.click)fn({target:{closest:()=>({matches:()=>true})}});await flush()};
const names=()=>els['.mic-list'].kids.map(one=>(one.attrs['aria-checked']==='true'?'●':'○')+one.kids[0].textContent),say=()=>els['[data-mic-say]'].textContent;
'''


@unittest.skipUnless(shutil.which('node'), 'node not found')
class MicPanelJs(unittest.TestCase):
    def run_js(self, scene):
        script = mics.JS.removeprefix('<script>').removesuffix('</script>')
        done = subprocess.run(['node', '-e', f'{WORLD}\n{script}\n;(async()=>{{{scene}\nconsole.log("跑完")}})().catch(e=>{{console.error(e);process.exit(1)}});'], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertIn('跑完', done.stdout)

    def test_lists_picks_and_hears(self):
        self.run_js('''
 await tap();assert.deepStrictEqual(names(),['●跟随系统','○蓝牙耳机','○外置麦克风']);assert.strictEqual(els['.mic-list'].kids[0].kids[1].textContent,'现在是 蓝牙耳机');assert.strictEqual(open,1);
 tick(3,40);assert.ok(say().includes('「蓝牙耳机」能用'),say());assert.ok(els['.mic-bar i'].style.transform.includes('scaleX(1.00)'));
 els['.mic-list'].kids[2].click();await flush();assert.deepStrictEqual(names(),['○跟随系统','○蓝牙耳机','●外置麦克风']);assert.strictEqual(JSON.parse(store['tower.voice.mic']).id,'b');assert.strictEqual(tracks.at(-1).label,'外置麦克风');assert.strictEqual(open,1);
 assert.ok(!said.includes(false),'换一支接着试，中间别让语音助手抢着开麦');
 await tap();assert.strictEqual(open,0);assert.strictEqual(said.at(-1),false);assert.strictEqual(beats.size,0);''')

    def test_soft_voice_is_heard_and_noise_floor_is_ignored(self):
        """轻声试音（0.007）能快速听出并带动进度条，极微弱底噪（0.002）不误判。"""
        self.run_js('''level=.007;await tap();tick(3,40);assert.ok(say().includes('「蓝牙耳机」能用'),say());const m=/scaleX\\(([^)]+)\\)/.exec(els['.mic-bar i'].style.transform);assert.ok(m&&Number(m[1])>=0.35,els['.mic-bar i'].style.transform);await tap();''')
        self.run_js('''level=.002;await tap();tick(190,40);assert.ok(say().includes('还没听到声音'),say());await tap();''')

    def test_silent_one_is_called_out_and_released(self):
        self.run_js('''level=0;await tap();tick(190,40);assert.ok(say().includes('还没听到声音'));tick(260,40);assert.ok(say().includes('没在收音'),say());assert.strictEqual(open,0);assert.strictEqual(beats.size,0);assert.strictEqual(said.at(-1),false);''')

    def test_missing_pick_is_told(self):
        self.run_js('''store['tower.voice.mic']='{"id":"z","name":"旧耳机"}';await tap();assert.deepStrictEqual(names(),['○跟随系统','○蓝牙耳机','○外置麦克风','●旧耳机']);assert.ok(say().includes('「旧耳机」没插上，正在试「蓝牙耳机」'));''')

    def test_gate_try_hears_like_the_real_thing(self):
        """调门槛时不让系统自动放大；平时检测麦克风还是老样子。"""
        self.run_js('''const asks=[],md=navigator.mediaDevices,old=md.getUserMedia;md.getUserMedia=async want=>{asks.push(want.audio);return old(want)};
 window.__tnMicTest();await flush();assert.strictEqual(asks[0].autoGainControl,false);assert.strictEqual(asks[0].noiseSuppression,true);
 const metered=[];window.dispatchEvent=e=>metered.push(e.detail);els['.mic-list'].kids[2].click();await flush();tick(3,40);assert.strictEqual(asks[1].autoGainControl,false,'边调边换一支，收音方式不变');assert.ok(metered.at(-1).on);asks.splice(1,1);
 window.__tnMicTest();await tap();metered.length=0;tick(3,40);assert.ok(!metered.length,'只检测麦克风，不拿它的音量去比门槛');assert.strictEqual(asks[1].autoGainControl,true);assert.strictEqual(asks[1].noiseSuppression,false);await tap();assert.strictEqual(open,0);''')

    def test_always_lets_go(self):
        """关设置、切走、离开、拔掉、还在打开时就停、打开得慢时连点几支：麦克风都关掉，语音助手都接着听。"""
        for name, act in dict(关设置='shown=false;tick(1,40)', 切走='document.hidden=true;for(const fn of docs.visibilitychange)fn()', 离开='wins.pagehide()', 拔掉='tracks.at(-1).onended()').items():
            with self.subTest(name):
                self.run_js(f"await tap();assert.strictEqual(open,1);{act};await flush();assert.strictEqual(open,0);assert.strictEqual(beats.size,0);assert.strictEqual(said.at(-1),false);")
        self.run_js('''let go;wait=new Promise(ok=>{go=ok});await tap();said.length=0;tick(3,1000);assert.deepStrictEqual(said,[true,true,true],'蓝牙打开得慢，也要一直说着在试');
 await tap();assert.strictEqual(said.at(-1),false);go();await flush();assert.strictEqual(open,0,'停了以后才开好的也关掉');assert.strictEqual(beats.size,0);''')
        self.run_js('''let go;wait=new Promise(ok=>{go=ok});await tap();shown=false;tick(1,1000);assert.strictEqual(said.at(-1),false,'没打开就关了设置，也别让语音助手一直不听');go();await flush();assert.strictEqual(open,0);''')
        self.run_js('''let go;await tap();wait=new Promise(ok=>{go=ok});const [,a,b]=els['.mic-list'].kids;a.click();await flush();b.click();await flush();go();await flush();assert.strictEqual(open,1,'只留最后点的那支');assert.strictEqual(tracks.filter(one=>one.label==='外置麦克风').length,1);await tap();assert.strictEqual(open,0);''')


@unittest.skipUnless(shutil.which('node'), 'node not found')
class GateJs(unittest.TestCase):
    def run_js(self, scene):
        cutter = ear.JS[ear.JS.index('function makeCutter'):ear.JS.index('function wav(')]
        world = "const assert=require('assert'),store={};global.localStorage={getItem:k=>store[k]??null};"
        done = subprocess.run(['node', '-e', world+mics.GATE_JS+cutter+scene], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])

    def test_gate_top_blocks_loud_talk_and_keeps_soft_tail(self):
        """拉满能挡住平常说话；凑近大声说能开口，开了口后句尾轻下来不切。"""
        self.run_js('''
 const c=makeCutter(20,gateLevel(100)),run=(v,n)=>{let done=null;for(let i=0;i<n;i++)done=c.feed(new Float32Array(960).fill(v)).done||done;return done};
 run(.001,60);run(.2,50);assert.strictEqual(c.long,0,'平常说话拉满要挡住');
 run(.6,30);assert.ok(c.long>0,'大声说要开口');assert.ok(!run(.15,100),'句尾轻下来还在说，不能收掉');assert.ok(run(0,60),'停下来照常收尾');''')

    def test_old_gate_is_not_carried_over(self):
        """老尺上的数字不照搬，从默认开始，免得突然叫不应；坏值也回默认。"""
        self.run_js('''
 assert.strictEqual(gateVal(),20);
 store['tower.voice.gate']='100';assert.strictEqual(gateVal(),20);assert.ok(Math.abs(gateLevel(20)-.01)<1e-9);
 store['tower.voice.gateAt']='80';assert.strictEqual(gateVal(),80);store['tower.voice.gateAt']='乱写';assert.strictEqual(gateVal(),20);''')


@unittest.skipUnless(shutil.which('node'), 'node not found')
class VoicePrefsJs(unittest.TestCase):
    def test_prefs_sync_storage_event_and_scope(self):
        script = prefs.JS.removeprefix('<script>').removesuffix('</script>')
        code = r'''
const assert=require('assert');
const store={},events=[],fetches=[],docs={},wins={};
global.localStorage={getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=String(v)}};
global.Event=class{constructor(t){this.type=t}};
global.window={isSecureContext:true,addEventListener:(k,fn)=>{(wins[k]||=[]).push(fn)},dispatchEvent:e=>{events.push(e.type);for(const fn of wins[e.type]||[])fn(e)}};
Object.defineProperty(global,'navigator',{value:{mediaDevices:{getUserMedia:async()=>({})}},configurable:true});
const make=(extra={})=>({dataset:{},attrs:{},value:'',checked:true,disabled:false,textContent:'',setAttribute(k,v){this.attrs[k]=v},closest(sel){return this._closest?.(sel)||null},...extra});
const sp=make({dataset:{vp:'speaker'},value:'xiaoyi',_closest:s=>s.includes('voicePrefs')?root:null});
const au=make({dataset:{vp:'auto'},checked:true,_closest:s=>s.includes('voicePrefs')?root:null});
const cu=make({dataset:{vp:'cue'},checked:true,_closest:s=>s.includes('voicePrefs')?root:null});
const mg=make({dataset:{vp:'mediaGuard'},checked:true,_closest:s=>s.includes('voicePrefs')?root:null});
const pr=make({dataset:{vp:'pace'},value:'0',_closest:s=>s.includes('voicePrefs')?root:null});
const pv=make(),pb=make({_closest:s=>s.includes('voicePrefs')||s.includes('pace-reset')?pb:null});
const gr=make({dataset:{vp:'gate'},value:'20',_closest:s=>s.includes('voicePrefs')?root:null});
const gn=make(),gb=make({_closest:s=>s.includes('voicePrefs')||s.includes('gate-reset')?gb:null});
const gm=make({style:{}}),gfill=make({style:{},classes:new Set(),classList:{toggle(c,on){on?gfill.classes.add(c):gfill.classes.delete(c)},remove(c){gfill.classes.delete(c)}}});
const gtag=make({classes:new Set(),classList:{toggle(c,on){on?gtag.classes.add(c):gtag.classes.delete(c)},remove(c){gtag.classes.delete(c)}}});
const gtry=make({_closest:s=>s.includes('voicePrefs')||s.includes('gate-try')?gtry:null});
const wn=make(),sn=make();
const wakes=[make({dataset:{vpWake:''}}),make({dataset:{vpWake:'1'}})];
const scopes=['ask','sent','wait','all'].map(n=>make({dataset:{vpScope:n}}));
const root={
 querySelector:q=>({'[data-vp="speaker"]':sp,'[data-vp="auto"]':au,'[data-vp="cue"]':cu,'[data-vp="mediaGuard"]':mg,'[data-vp="pace"]':pr,'[data-vp-pace]':pv,'[data-vp-pace-reset]':pb,'[data-vp="gate"]':gr,'[data-vp-gate]':gn,'[data-vp-gate-reset]':gb,'[data-vp-gate-note]':gm,'[data-vp-meter]':gfill,'[data-vp-tag]':gtag,'[data-vp-gate-try]':gtry,'[data-vp-wake-note]':wn,'[data-vp-scope-note]':sn}[q]||null),
 querySelectorAll:q=>q==='[data-vp-wake]'?wakes:q==='[data-vp-scope]'?scopes:[]
};
global.location={hash:''};
global.document={body:{dataset:{}},getElementById:id=>id==='remind-runtime'?{dataset:{csrf:'sid-tok'}}:null,querySelector:q=>q==='#stg #voicePrefs'?root:null,addEventListener:(k,fn)=>{(docs[k]||=[]).push(fn)}};
global.fetch=async(url,opts={})=>{fetches.push([url,opts]);if(url.startsWith('/voice/m'))return {ok:true,json:async()=>({scope:'wait'})};return {ok:true,json:async()=>({ok:true})}};
global.setTimeout=fn=>fn();
''' + script + r'''
;(async()=>{
 assert.strictEqual(pv.textContent,'正常');assert.strictEqual(pb.disabled,true);
 sp.value='xiaobai';docs.change.forEach(fn=>fn({target:sp}));
 assert.strictEqual(store['tower.voice.speaker'],'xiaobai');
 au.checked=false;docs.change.forEach(fn=>fn({target:au}));
 assert.strictEqual(store['tower.voice.auto'],'0');
 assert.strictEqual(mg.checked,false);
 mg.checked=true;docs.change.forEach(fn=>fn({target:mg}));
 assert.strictEqual(store['tower.voice.mediaGuard'],'1');
 pr.value='15';docs.input.forEach(fn=>fn({target:pr}));
 assert.strictEqual(store['tower.voice.pace'],'15');assert.strictEqual(pv.textContent,'快 15%');assert.strictEqual(pb.disabled,false);
 docs.click.forEach(fn=>fn({target:pb}));
 assert.strictEqual(store['tower.voice.pace'],'0');assert.strictEqual(pv.textContent,'正常');assert.strictEqual(pb.disabled,true);
 assert.strictEqual(gn.textContent,'默认');assert.strictEqual(gb.disabled,true);
 gr.value='60';docs.input.forEach(fn=>fn({target:gr}));
 assert.strictEqual(store['tower.voice.gateAt'],'60');assert.strictEqual(gn.textContent,'60（只听近处）');assert.strictEqual(gb.disabled,false);
 const hear=level=>{for(let i=0;i<2;i++)wins['tower.voice.meter'].forEach(fn=>fn({detail:{level,on:true}}))};
 wins['tower.voice.meter'].forEach(fn=>fn({detail:{level:.5,on:true}}));assert.strictEqual(gtag.textContent,'不理','敲一下桌子不算');
 hear(.03);assert.strictEqual(gtag.textContent,'不理');assert.strictEqual(gtag.classes.has('hit'),false);assert.strictEqual(gtry.textContent,'停止');
 hear(.1);assert.strictEqual(gtag.textContent,'会理你');assert.strictEqual(gtag.classes.has('hit'),true);
 wins['tower.voice.meter'].forEach(fn=>fn({detail:{level:0,on:false}}));
 assert.strictEqual(gtag.textContent,'');assert.strictEqual(gfill.style.transform,'scaleX(0)');assert.strictEqual(gtry.textContent,'边说边调');
 assert.strictEqual(gtry.hidden,false);
 window.webkit={messageHandlers:{towerVoice:{}}};window.dispatchEvent(new Event('tower.voice.prefs'));
 assert.strictEqual(gtry.hidden,true);
 delete window.webkit;window.dispatchEvent(new Event('tower.voice.prefs'));
 docs.click.forEach(fn=>fn({target:gb}));
 assert.strictEqual(store['tower.voice.gateAt'],'20');assert.strictEqual(gn.textContent,'默认');assert.strictEqual(gb.disabled,true);
 wakes[1]._closest=s=>s.includes('voicePrefs')?root:s.includes('vp-wake')?wakes[1]:null;
 docs.click.forEach(fn=>fn({target:wakes[1]}));
 assert.strictEqual(store['tower.voice.wake'],'1');assert.strictEqual(wakes[1].attrs['aria-pressed'],'true');
 scopes[3]._closest=s=>s.includes('voicePrefs')?root:s.includes('vp-scope')?scopes[3]:null;
 docs.click.forEach(fn=>fn({target:scopes[3]}));
 await new Promise(r=>setImmediate(r));
 assert.ok(fetches.some(([u,o])=>u==='/voice/news'&&o.headers['X-Board-Token']==='sid-tok'&&o.body.includes('"all"')));
 location.hash='#settings';wins.hashchange.forEach(fn=>fn());
 await new Promise(r=>setImmediate(r));
 assert.ok(fetches.some(([u,o])=>u==='/voice/m?mini=1'&&o.headers['X-Board-Token']==='sid-tok'));
 assert.ok(events.includes('tower.voice.prefs'));
 console.log('跑完');
})().catch(e=>{console.error(e);process.exit(1)});
'''
        done = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertIn('跑完', done.stdout)
