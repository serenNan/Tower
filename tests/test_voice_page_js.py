"""语音页脚本：免点击收音、断句、一问一答和结果播报；用假页面和假麦克风在 node 里跑。"""
import re
import shutil
import subprocess
import unittest

from tests.test_voice_web import routes  # noqa: F401  先把服务端导入路径准备好
from tower_plugins.voice.ui import mirror_voice_ear as ear, mirror_voice_page as page
from tower_plugins.voice.ui.mirror_voice_core import BASE_JS

WORLD = r'''
const assert=require('assert');
let clock=1e12;Date.now=()=>clock;
const flush=async()=>{for(let i=0;i<12;i++)await new Promise(r=>setImmediate(r))};
Math.random=()=>.5;const ME=(.5).toString(36).slice(2);
function makeEl(id){return {id,dataset:{},value:'',disabled:false,hidden:false,textContent:'',className:'',attrs:{},listeners:{},checked:true,children:[],
 style:{setProperty(){}},classList:{toggle(){}},scrollHeight:0,scrollTop:0,clientHeight:0,
 addEventListener(k,fn){(this.listeners[k]||=[]).push(fn)},setAttribute(k,v){this.attrs[k]=v},
 replaceChildren(...rows){this.children=rows},append(...rows){this.children.push(...rows)},querySelector(){return makeEl('x')}}}
const els=new Proxy({},{get:(all,id)=>all[id]||=makeEl(id)});
els.power.dataset.op=els.begin.dataset.op='start';
const main=makeEl('main'),docs={};global.nested=[];
global.location={pathname:'/voice',href:''};
global.document={hidden:false,querySelectorAll:()=>nested,body:{dataset:{csrf:'t'}},getElementById:id=>els[id],querySelector:()=>main,createElement:makeEl,addEventListener(k,fn){(docs[k]||=[]).push(fn)}};
let timers=[],every;global.setInterval=fn=>{every=fn;return 0};global.setTimeout=(fn,ms)=>timers.push([fn,ms]);global.clearTimeout=id=>{if(id)timers[id-1]=null};
const poll=async()=>{const due=timers;timers=[];for(const t of due)if(t&&t[1]===400)await t[0]();await flush()};
// 假麦克风：记录开了几个、放了几个；frame() 喂一段声音
let opened=0,open=0,mic=async()=>{opened++;open++;const track={stop(){open--}};mics.push(track);return {getTracks:()=>[track]}};const mics=[],nodes=[];
Object.defineProperty(global,'navigator',{value:{mediaDevices:{getUserMedia:()=>mic()}}});
let soundState='running';
global.AudioContext=class{constructor(){this.state=soundState;this.sampleRate=48000;this.audioWorklet={addModule:async()=>{}}}
 async resume(){if(soundState==='running')this.state='running'} async suspend(){this.state='suspended'} createMediaStreamSource(){return {connect(){},disconnect(){}}}};
global.AudioWorkletNode=class{constructor(){this.port={};nodes.push(this)}connect(){}disconnect(){}};
const casts=[];let line;global.BroadcastChannel=class{constructor(){line=this}postMessage(id){casts.push(id)}};
const store={};global.localStorage={getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=v}};
global.SpeechSynthesisUtterance=function(){};
const aloud=[];global.window={BroadcastChannel,addEventListener(){},isSecureContext:true,AudioWorkletNode:global.AudioWorkletNode,speechSynthesis:{speak(one){aloud.push(one)},cancel(){},getVoices:()=>[]}};
global.URL.createObjectURL=()=>'';global.URL.revokeObjectURL=()=>{};
const voices=[];let primed=0;global.Audio=function(){const one={paused:true,load(){primed++;voices.pop()},pause(){this.paused=true},async play(){this.paused=false}};voices.push(one);return one};
const ended=()=>{const one=voices.at(-1);one.paused=true;one.onended?.()};
const frame=level=>nodes.at(-1).port.onmessage?.({data:new Float32Array(1024).fill(level)});
const run=(level,ms)=>{for(let i=0;i<ms/21.33;i++)frame(level)};
const say=async()=>{clock+=1000;run(0,300);run(.1,900);run(0,1300);await flush()};
// 假服务端
const ok=data=>({ok:true,json:async()=>({ok:true,...data})});
const server={m:{online:true,wake:true,speak:true,listening:true,running:true,channel:'web',pane_id:'w1:p1',news:null,tell:true,pending:null,log:[]},heard:{text:'你好'},reply:{turn:'t',busy:false,spoken:'答'},hold:{}};
const ready=[],gazes=[],posts=[],said=[],count=name=>posts.filter(p=>p[0]===name).length;
const locks=[];global.fetch=async(url,opts={})=>{
 const name=url.split('?')[0].slice(7),body=typeof opts.body==='string'?JSON.parse(opts.body):opts.body;
 if(opts.method==='POST'){if(name==='ready'){const {at,on,...rest}=body;gazes.push([at,on]);ready.push(rest)}else posts.push([name,body]);if(name==='talk')locks.push(opts.headers['X-Voice-Locked'])}
 if(name==='tts')said.push(body.text);
 const hold=server.hold[name];
 if(hold&&!(name==='told'&&body.back))return new Promise((done,fail)=>{hold.push(done);opts.signal?.addEventListener('abort',()=>fail(Error('取消')))});
 if(server.down)throw Error('连不上');if(server.cut)throw TypeError('Failed to fetch');
 if(name==='ear'){if(!server.locked)server.m.active=body.page;return ok({wait:server.wait||0})}
 if(name==='style'){if(opts.method!=='POST')return ok({styles:server.styles});if(server.full)return {ok:false,json:async()=>({ok:false,error:'没存下'})};return ok({text:body.text.trim()})}
 if(name==='rules')return ok({rules:server.rules});
 if(name==='news'){Object.assign(server.m,{tell:body.tell!=='ask',scope:body.tell});return ok({})}
 if(name==='wake'){server.m.desk_wake=body.wake;return ok({desk_wake:body.wake})}
 if(name==='m')return ok(server.m);
 if(name==='transcribe')return server.busy-->0?ok({ok:false,error:'正在识别另一段'}):ok(server.heard);
 if(name==='heard')return ok(server.stolen?{ok:false,quiet:true,elsewhere:true}:server.echo?{text:body.text}:server.heard);
 if(name==='ready')return ok(body.phone?{names:['论文完善'],sharp:!!server.sharp}:{});
 if(name==='talk')return ok(server.stolen?{elsewhere:true}:server.handled?{handled:true,spoken:'已发给论文',...server.asked}:{pane_id:body.pane_id,after:'x'});
 if(name==='reply')return ok(server.reply);
 if(name==='told')return ok({taken:!server.gone});
 if(name==='cue')return server.chime?{ok:true,blob:async()=>({type:'audio/wav',arrayBuffer:async()=>new ArrayBuffer(8)})}:{ok:false};
 if(name==='tts')return server.refuse?{ok:false,status:409}:server.dumb?{ok:false}:{ok:true,headers:{get:name=>name==='X-Voice-Stand-In'?server.standIn:null},blob:async()=>({type:'audio/mpeg',arrayBuffer:async()=>new ArrayBuffer(8)})};
 return ok({spoken:'已发给论文'});
};
const press=(op,el=els.power)=>{el.dataset.op=op;return main.listeners.click[0]({target:{closest:()=>el}})};
let seen=false;const refresh=async()=>{if(seen!==document.hidden){seen=document.hidden;for(const fn of docs.visibilitychange)fn()}else every();await flush()};   // 切走切回发事件，其余算定时刷新
const phase=()=>main.dataset.phase,lines=()=>els.log.children.map(p=>p.className+':'+p.textContent);
const toast=()=>els.notice.textContent;
'''


# 手机 App 的原生收音和听写：喂的是 16k、0.1 秒一段的声音；不加密地址，没有浏览器麦克风
PHONE = r'''
window.isSecureContext=false;delete navigator.mediaDevices;navigator.userAgent='x TowerApp/1.0';
const app={calls:[],dictation:'ready',text:'手机听到的',error:'',open:0};
const calls=op=>app.calls.filter(c=>c.op===op);
window.webkit={messageHandlers:{towerVoice:{postMessage:async body=>{app.calls.push(body);
 if(body.op==='open'){if(app.slow)await app.slow;if(app.error)return {error:app.error};app.open++;return {dictation:app.dictation,...(app.model&&{model:app.model})}}
 if(body.op==='close'){app.open--;return {}}
 if(body.op==='ready')return app.loading?new Promise(()=>{}):app.unready?{error:'装不上'}:{};
 if(body.model){if(app.busy)return new Promise(()=>{});if(app.late)return new Promise(ok=>app.late.push(()=>ok({text:app.sharp,model:true})));return app.wrong?{error:app.wrong,skip:app.skip}:{text:app.sharp,model:true}}
 if(body.op==='recognize'){if(app.stuck)return new Promise(()=>{});if(app.hold)return new Promise(ok=>app.hold.push(text=>ok({text})));return app.fail?{error:'坏了'}:{text:app.text}}
 if(body.op==='play'){if(app.dumb)return {error:'放不出来'};app.play={at:'播'};return {length:app.len||10,...(app.how&&{how:app.how})}}
 if(['hold','go','hush'].includes(body.op)&&app.play)app.play.at={hold:'停',go:'播',hush:'关'}[body.op];
  if(body.op==='phase'&&!body.talk&&app.play&&app.play.at!=='关'){app.play.at='关';if(!app.mum)window.__tnSaid?.()}      // 不留通道就关；app.mum：关了也不吭声
 return body.op==='phase'?{locked:!!app.locked,cutin:!!app.cutin,cue:!!app.cue}:{}}}}};
const chunk=level=>window.__tnEar?.(Buffer.from(new Int16Array(1600).fill(level*32767).buffer).toString('base64'));
const talk=async()=>{clock+=1000;for(const [level,n] of [[0,3],[.1,9],[0,13]])for(let i=0;i<n;i++){chunk(level);await flush()}};
'''


# 网页版跳进 App 带的口令，照页面里那段算
PASSCODE = "const passcode=(()=>{const token='t';"+re.search(r'function passcode.*?\n}', BASE_JS, re.S)[0]+"return passcode})();"


@unittest.skipUnless(shutil.which('node'), 'node not found')
class VoicePageJs(unittest.TestCase):
    def run_js(self, scene, before='', script=None):
        script = page.JS.removeprefix('<script>').removesuffix('</script>') if script is None else script
        code = f'{WORLD}\n{before}\n{script}\n;(async()=>{{await flush();{scene}\nconsole.log("跑完")}})().catch(e=>{{console.error(e);process.exit(1)}});'
        done = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertIn('跑完', done.stdout)              # 中途卡住也会以 0 退出

    def test_keeps_its_turn_while_busy_out_of_sight(self):
        """语音页被别的软件盖住时还在念：几秒报一声还在用，不然十几秒后被别处接走，念一半停下。"""
        self.run_js('''
 const plain=global.fetch;let beat=0;global.fetch=(url,opts)=>{if(url==='/voice/m?far=1')beat++;return plain(url,opts)};
 await say();await poll();assert.strictEqual(phase(),'speaking');document.hidden=true;await refresh();every();await flush();const busy=beat;assert.ok(busy>0,'念着没报');
 ended();await flush();every();await flush();assert.strictEqual(beat,busy,'闲着还在报')''')

    def test_cutter(self):
        self.run_js('''
 const cut=makeCutter(20),f=v=>new Float32Array(320).fill(v),feed=(v,ms)=>{let out=[];for(let i=0;i<ms/20;i++){const r=cut.feed(f(v));if(r.done)out.push(r.done.length/16000)}return out};
 assert.deepStrictEqual(feed(.001,3000),[]);                       // 安静
 assert.deepStrictEqual(feed(.1,100).concat(feed(0,1500)),[]);     // 敲一下桌子太短
 feed(.1,600);assert.ok(cut.talking);feed(0,600);feed(.1,400);     // 句中停顿不切断
 const [one]=feed(0,1200);assert.ok(one>2.6&&one<3.4,one);assert.ok(!cut.talking);   // 含开口前半秒
 assert.strictEqual(feed(.1,61000).length,1);                      // 一直不停也有上限
 const tell=(v,ms)=>{const out=[];for(let i=0;i<ms/20;i++){const r=cut.feed(f(v));if(r.maybe)out.push('可能说完');if(r.more)out.push('又说了');if(r.done)out.push('说完')}return out};
 cut.reset();tell(0,1500);assert.deepStrictEqual(tell(.1,600).concat(tell(0,300),tell(.1,60),tell(0,700),tell(.1,300),tell(0,1300)),['可能说完','又说了','可能说完','说完']);
 cut.reset();feed(.02,6000);cut.reset();feed(.03,1000);assert.ok(!cut.talking);feed(.02,1500);   // 比风扇声大一点不算开口
 assert.ok((feed(.2,800),cut.talking));
 cut.reset();feed(0,1500);feed(.3,3000);assert.deepStrictEqual(feed(.06,1500),[]);assert.ok(cut.talking,'越说越小声不算停');      // 小到五分之一还在说
 cut.reset();feed(0,1500);feed(.3,3000);const gust=ms=>{const got=[];for(let i=0;i<ms/100;i++)got.push(...feed(i%3?.012:.035,100));return got};assert.deepStrictEqual(gust(1500),[]);const nth=cut.lull;assert.ok(nth,'轻了很多，该去听听');      // 说完只剩忽大忽小的响声：听过没字才收尾
 assert.ok(cut.settle(nth,true));assert.strictEqual(gust(100).length,1);feed(.3,1500);gust(1500);const old=cut.lull;feed(.3,100);assert.strictEqual(cut.settle(old,true),false,'又开口了，晚回来的不算');gust(1500);cut.settle(cut.lull,false);assert.strictEqual(cut.lull,0,'听得出字，从头量');assert.deepStrictEqual(gust(2000),[])''', script=ear.JS)

    def test_wav(self):
        self.run_js('''
 const at44=wav(new Float32Array(44100).fill(.5),44100),view=new DataView(await at44.arrayBuffer());
 assert.strictEqual(at44.type,'audio/wav');assert.strictEqual(view.getUint32(24,true),16000);
 assert.strictEqual(view.getUint32(40,true),32000);assert.strictEqual(view.byteLength,32044);
 assert.ok(Math.abs(view.getInt16(44+3000,true)-16383)<2);''', script=ear.JS)

    def test_hands_free_turns(self):
        self.run_js('''
 assert.strictEqual(phase(),'listening');assert.strictEqual(opened,1);
 for(const text of ['第一句','第二句']){
  server.heard={text};server.reply.spoken='答'+text;await say();
  const sent=posts.findLast(p=>p[0]==='transcribe')[1];assert.strictEqual(sent.type,'audio/wav');
  assert.deepStrictEqual(posts.findLast(p=>p[0]==='talk')[1],{text,pane_id:'w1:p1',voice:'xiaoyi',on:'/voice',heard:true});assert.strictEqual(phase(),'thinking');
  const before=count('transcribe');
  await poll();assert.strictEqual(said.at(-1),'答'+text);assert.strictEqual(phase(),'speaking');
  await say();assert.strictEqual(count('transcribe'),before);                                     // 在念时不收自己的声音
  ended();run(.1,200);assert.strictEqual(phase(),'listening');clock+=1000;
 }
 assert.strictEqual(opened,1);                                        // 全程没有重开麦克风，也没有点击''')

    def test_phone_app_listens_and_writes_by_itself(self):
        self.run_js('''
 assert.strictEqual(phase(),'listening');assert.strictEqual(app.open,1);assert.deepStrictEqual(ready,[{phone:true,mac:true}]);      // 先取会话名、叫电脑备好识别，不去备合成
 await talk();assert.strictEqual(count('transcribe'),0);assert.deepStrictEqual(posts.find(p=>p[0]==='heard')[1],{text:'手机听到的'});
 const sent=calls('recognize').at(-1);assert.deepStrictEqual(sent.names,['论文完善']);
 const samples=new Int16Array(Uint8Array.from(Buffer.from(sent.audio,'base64')).buffer);assert.ok(samples.length>16000&&samples.length<40000,samples.length);assert.ok(Math.max(...samples)>3000);
 assert.deepStrictEqual(posts.findLast(p=>p[0]==='talk')[1],{text:'你好',pane_id:'w1:p1',voice:'xiaoyi',on:'/voice',heard:true});
 assert.ok(ready.slice(1).every(r=>r.phone));                                    // 开口时也不让电脑装识别模型
 assert.strictEqual(phase(),'thinking');assert.strictEqual(app.open,0);           // 在想、在念时放开麦克风
 await poll();assert.strictEqual(phase(),'speaking');await refresh();assert.strictEqual(app.open,0);
 ended();clock+=1000;await flush();await refresh();assert.strictEqual(app.open,1);assert.strictEqual(phase(),'listening');
 app.text='';await talk();assert.strictEqual(count('talk'),1);assert.strictEqual(phase(),'listening');assert.strictEqual(app.open,1);   // 没听到人声：当没听见
 document.hidden=true;await refresh();assert.strictEqual(app.open,0);''', before=PHONE)

    def test_phone_falls_back_to_the_mac(self):
        self.run_js('''
 app.fail=true;await talk();assert.strictEqual(count('heard'),0);assert.ok(count('transcribe')>0);assert.strictEqual(count('talk'),1);   // 这一句直接交给电脑，不用重说
 await poll();ended();clock+=1000;ready.length=0;app.fail=false;await flush();await refresh();await talk();assert.strictEqual(count('heard'),1);   // 重新开麦再试手机
 await poll();ended();clock+=1000;app.dictation='installing';await flush();await refresh();ready.length=0;const before=calls('recognize').length;await talk();
 assert.strictEqual(calls('recognize').length,before);assert.ok(ready.length&&ready.every(r=>!r.phone));assert.strictEqual(count('talk'),3);''', before=PHONE)

    def test_phone_dictation_that_hangs_goes_to_the_mac(self):
        self.run_js('''
 app.stuck=true;await talk();assert.strictEqual(count('talk'),0);const late=timers.filter(t=>t&&t[1]===8000);assert.ok(late.length);for(const t of late)t[0]();await flush();
 assert.strictEqual(count('transcribe'),1);assert.strictEqual(count('talk'),1);''', before=PHONE)

    # 数同时跑着几路听写；bad 是接下来要失败几次
    COUNTED = r"""const box=window.webkit.messageHandlers.towerVoice,plain=box.postMessage,ran={now:0,most:0,bad:0};box.postMessage=async body=>{
 if(body.op!=='recognize')return plain(body);ran.most=Math.max(ran.most,++ran.now);try{const got=await plain(body);return ran.bad-->0?{error:'系统说：太多了 (16)'}:got}finally{ran.now--}};
 const voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}},notes=()=>posts.filter(p=>p[0]==='note'&&p[1].what==='dictate').map(p=>p[1].why);"""

    def test_phone_never_runs_three_dictations_at_once(self):
        """系统只许同时听写两路，多了就报错：停停说说的长句，作废的那几次也占着位子。"""
        self.run_js(self.COUNTED+"""
 app.hold=[];await voice(0,3);for(let i=0;i<3;i++){await voice(.1,9);await voice(0,6)}await voice(.1,9);await voice(0,13);
 assert.ok(ran.most<=2,ran.most);assert.strictEqual(count('talk'),0);
 for(let i=0;i<9&&!count('talk');i++){for(const go of app.hold.splice(0))go('现在谁在等我');await flush()}
 assert.strictEqual(count('transcribe'),0);assert.strictEqual(count('heard'),1);assert.strictEqual(count('talk'),1);assert.ok(ran.most<=2,ran.most);""", before=PHONE)

    def test_phone_dictation_is_tried_again_before_the_mac(self):
        self.run_js(self.COUNTED+"""
 await voice(0,3);await voice(.1,9);ran.bad=1;await voice(0,13);
 assert.strictEqual(count('transcribe'),0);assert.strictEqual(count('heard'),1);assert.strictEqual(count('talk'),1);assert.deepStrictEqual(notes(),['系统说太多了16']);""", before=PHONE)

    def test_one_bad_dictation_does_not_leave_the_phone(self):
        self.run_js(self.COUNTED+"""
 server.heard={quiet:true};const opens=calls('open').length,wrote=()=>calls('recognize').length;
 app.fail=true;await talk();assert.strictEqual(count('transcribe'),1);app.fail=false;app.text='';const one=wrote();await talk();assert.ok(wrote()>one);assert.strictEqual(count('transcribe'),1);      // 只有那一句交给电脑
 app.fail=true;await talk();await talk();assert.strictEqual(count('transcribe'),3);const two=wrote();app.fail=false;await talk();assert.strictEqual(wrote(),two);assert.strictEqual(count('transcribe'),4);      // 连着两句都不行才先用电脑
 assert.strictEqual(calls('open').length,opens);assert.ok(notes().every(why=>why==='坏了'));""", before=PHONE)

    def test_one_sentence_counts_as_one_miss(self):
        """一句话中间停了一下，提前那次和整句都没成，也只算一句；成了一句就从头数。"""
        self.run_js(self.COUNTED+"""
 server.heard={quiet:true};const wrote=()=>calls('recognize').length;app.text='';
 app.fail=true;await voice(0,3);await voice(.1,9);await voice(0,6);await voice(.1,9);await voice(0,13);const macs=count('transcribe');assert.ok(macs>=1);
 app.fail=false;const one=wrote();await talk();assert.ok(wrote()>one);assert.strictEqual(count('transcribe'),macs);
 app.fail=true;await talk();app.fail=false;const two=wrote();await talk();assert.ok(wrote()>two);""", before=PHONE)

    def test_late_miss_belongs_to_its_own_sentence(self):
        """第二句都说完了，第一句才报没听成：是两句，不能都算到第二句头上。"""
        self.run_js(self.COUNTED+"""
 server.heard={quiet:true};app.text='';app.hold=[];const wrote=()=>calls('recognize').length;
 await voice(0,3);await voice(.1,9);await voice(0,13);await voice(.1,9);await voice(0,13);
 const held=app.hold;app.hold=null;app.fail=true;ran.bad=99;for(const go of held)go('');for(let i=0;i<5;i++)await flush();
 const before=wrote(),macs=count('transcribe');assert.ok(macs>=2,macs);app.fail=false;ran.bad=0;await talk();assert.strictEqual(wrote(),before);assert.ok(count('transcribe')>macs);""", before=PHONE)

    def test_dropped_dictation_does_not_start_late(self):
        self.run_js(self.COUNTED+"""
 app.hold=[];const wrote=()=>calls('recognize').length;await voice(0,3);await voice(.1,9);await voice(0,6);assert.strictEqual(ran.now,2);      // 边说边写、提前听写各一路，都没回
 await voice(.1,9);await voice(0,6);await voice(.1,3);assert.strictEqual(wrote(),2);                                                          // 又停了一下：排着队，还没轮到就作废了
 for(const go of app.hold.splice(0))go('现在');await flush();assert.strictEqual(wrote(),2);""", before=PHONE)

    def test_writing_along_gives_way(self):
        self.run_js(self.COUNTED+"""
 app.hold=[];await voice(0,3);await voice(.1,9);for(const go of app.hold.splice(0))go('现在');await flush();
 await voice(0,6);assert.strictEqual(ran.now,1);await voice(.1,60);assert.strictEqual(ran.now,1);      // 提前那次还没回：边说边写先不抢
 for(const go of app.hold.splice(0))go('现在');await flush();await voice(.1,60);assert.strictEqual(ran.now,1);""", before=PHONE)

    def test_hung_phone_dictation_is_not_waited_for_again(self):
        self.run_js(self.COUNTED+"""
 server.heard={quiet:true};app.stuck=true;await talk();for(const t of timers.filter(t=>t&&t[1]===8000))t[0]();await flush();assert.strictEqual(count('transcribe'),1);
 const tried=calls('recognize').length;await talk();assert.strictEqual(calls('recognize').length,tried);assert.strictEqual(count('transcribe'),2);assert.ok(notes().includes('太久没回'));
 app.stuck=false;els.mute.onclick();await flush();els.mute.onclick();await flush();app.text='';await talk();assert.ok(calls('recognize').length>tried);assert.strictEqual(count('transcribe'),2);      // 重新开麦：卡死的那几路不再占位""", before=PHONE)

    def test_phone_asks_the_sharp_mac_first(self):
        """电脑听得准：正式那次先问电脑；没赶上、没听出来由手机接上；连着两句没赶上歇半分钟；选了只用手机就不问。"""
        self.run_js('''
 const talks=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),next=async()=>{await poll();ended();clock+=1000;await refresh()};
 server.heard={text:'电脑听到的',sharp:true};ready.length=0;await talk();assert.deepStrictEqual(talks(),['电脑听到的']);assert.strictEqual(count('heard'),0);assert.ok(ready.every(r=>r.phone&&r.mac));
 await next();server.heard={quiet:true};app.text='';await talk();assert.strictEqual(talks().length,1);                                   // 都没听出话来：当没听见
 const late=()=>{for(const t of timers.splice(0))if(t&&t[1]>=2500&&t[1]<4000)t[0]()},notes=()=>posts.filter(p=>p[0]==='note').map(p=>p[1].what);
 server.heard={text:'手机听到的',sharp:true};app.text='手机听到的';
 for(const n of [1,2]){server.hold.transcribe=[];await next();await talk();late();await flush();assert.strictEqual(talks().length,1+n);assert.strictEqual(count('heard'),n);assert.deepStrictEqual(notes(),Array(n).fill('mac'))}
 delete server.hold.transcribe;const asked=count('transcribe');await next();ready.length=0;await talk();assert.strictEqual(count('transcribe'),asked);assert.ok(ready.length&&ready.every(r=>r.phone&&!r.mac));      // 歇着
 clock+=31000;await next();await talk();assert.ok(count('transcribe')>asked);
 els.byPhone.onclick();await flush();assert.deepStrictEqual([els.byBoth,els.byPhone,els.byMac].map(b=>b.attrs['aria-pressed']),['false','true','false']);
 const kept=count('transcribe');await next();await talk();assert.strictEqual(count('transcribe'),kept);assert.strictEqual(phase()!=='off',true);
 els.byBoth.onclick();await flush();assert.strictEqual(els.byBoth.attrs['aria-pressed'],'true');''', before=PHONE+'server.sharp=true;')

    def test_phone_model_goes_first(self):
        """手机里有识别模型：说完的一句先用它听，不打扰电脑；听成了就算数，千问听的告诉电脑别再改字。"""
        for model in ('exact', 'polish'):
            self.run_js(f"""app.sharp='模型听到的';server.echo=true;ready.length=0;await talk();const mine=()=>calls('recognize').filter(c=>c.model);
 assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['模型听到的']);assert.strictEqual(count('transcribe'),0);assert.ok(mine().length);
 assert.deepStrictEqual(posts.findLast(p=>p[0]==='heard')[1],{{text:'模型听到的',model:'{model}'}});assert.ok(ready.length&&ready.every(r=>r.phone&&!r.mac));      // 不叫电脑装模型
 assert.ok(calls('ready').length);assert.deepStrictEqual(mine().at(-1).names,['论文完善']);
 els.gear?.onclick?.();els.byBoth.onclick();assert.ok(els.dictateNote.textContent.includes('手机上的模型'));""", before=PHONE+f"server.sharp=true;app.model='{model}';")

    def test_phone_model_falls_back(self):
        """手机模型没听成、没赶上：交给电脑；连着两句不行歇半分钟，照旧先叫电脑备着；选了只用手机的不问电脑；太长听不了的不算坏。"""
        self.run_js('''
 const talks=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),next=async()=>{await poll();ended();clock+=1000;await refresh()},notes=()=>posts.filter(p=>p[0]==='note').map(p=>p[1].what);
 const mine=()=>calls('recognize').filter(c=>c.model).length;server.heard={text:'电脑听到的',sharp:true};
 app.wrong='太长';app.skip=true;for(const n of [1,2,3]){await talk();assert.strictEqual(talks().length,n);await next()}assert.deepStrictEqual(notes(),[]);
 app.skip=false;app.wrong='坏了';await talk();assert.deepStrictEqual(talks().at(-1),'电脑听到的');assert.ok(notes().includes('model'));
 await next();if(notes().length<2){await talk();await next()}const tried=mine();ready.length=0;await talk();assert.strictEqual(mine(),tried);assert.ok(ready.length&&ready.every(r=>r.mac));      // 歇着
 await next();clock+=31000;app.wrong='';app.sharp='模型听到的';server.echo=true;await talk();assert.strictEqual(talks().at(-1),'模型听到的');
 await next();app.wrong='坏了';app.text='自带听到的';els.byPhone.onclick();await flush();const asked=count('transcribe');await talk();assert.strictEqual(count('transcribe'),asked);assert.strictEqual(talks().at(-1),'自带听到的');''', before=PHONE+"server.sharp=true;app.model='exact';")

    def test_phone_model_late_or_silent(self):
        self.run_js('''
 app.busy=true;server.heard={text:'电脑听到的',sharp:true};await talk();for(const t of timers.splice(0))if(t&&t[1]>=2500&&t[1]<4000)t[0]();await flush();
 assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['电脑听到的']);
 await poll();ended();clock+=1000;await refresh();app.busy=false;app.sharp='';app.text='杂音当成的话';const asked=count('transcribe');const own=calls('recognize').filter(c=>c.model).length;await talk();
 assert.ok(calls('recognize').filter(c=>c.model).length>own);assert.strictEqual(count('heard'),0);assert.strictEqual(count('transcribe'),asked);assert.strictEqual(count('talk'),1);assert.strictEqual(phase(),'listening');''', before=PHONE+"server.sharp=true;app.model='exact';")

    def test_first_words_after_a_pause_do_not_wait_for_the_phone(self):
        """隔一阵没说话，手机要重新装模型：等一秒没回就让电脑一起听，谁先听成用谁，只发一次；刚听成过的不打扰电脑。"""
        start = """const talks=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),next=async()=>{await poll();ended();clock+=1000;await refresh()},notes=()=>posts.filter(p=>p[0]==='note').map(p=>p[1].what);
 const second=async()=>{for(const t of timers.splice(0))if(t&&t[1]===1000)t[0]();await flush()};server.echo=true;server.heard={text:'电脑听到的',sharp:true};app.sharp='手机模型听到的';
"""
        before = PHONE+"server.sharp=true;app.model='exact';"
        with self.subTest('电脑先听成'):
            self.run_js(start+"""app.late=[];await talk();assert.strictEqual(count('transcribe'),0,'还没到一秒就叫电脑');await second();assert.deepStrictEqual(talks(),['电脑听到的']);
 for(const go of app.late.splice(0))go();await flush();assert.strictEqual(talks().length,1,'手机后来听成又发了一遍');assert.deepStrictEqual(notes(),[],'没让用户等，不算没听成');
 delete app.late;await next();const asked=count('transcribe');await talk();await second();assert.strictEqual(talks().at(-1),'手机模型听到的');assert.strictEqual(count('transcribe'),asked);""", before=before)
        with self.subTest('手机先听成'):
            self.run_js(start+"""app.late=[];server.hold.transcribe=[];await talk();await second();assert.ok(count('transcribe')>0);for(const go of app.late.splice(0))go();await flush();
 assert.deepStrictEqual(talks(),['手机模型听到的']);""", before=before)
        with self.subTest('一分钟内听成过：不叫电脑'):
            self.run_js(start+"""await talk();await next();app.late=[];const asked=count('transcribe');await talk();await second();assert.strictEqual(count('transcribe'),asked);
 for(const go of app.late.splice(0))go();await flush();await next();clock+=70000;await talk();await second();assert.ok(count('transcribe')>asked,'隔了一阵又白等了');""", before=before)
        due = """const fire=async fits=>{for(const [i,t] of [...timers.entries()])if(t&&fits(t[1])){timers[i]=null;t[0]()}await flush()},due=()=>fire(ms=>ms>=2500&&ms<4000),second2=()=>fire(ms=>ms===1000),mine=()=>calls('recognize').filter(c=>c.model).length;
"""
        with self.subTest('手机卡死：电脑次次先听成，也照样歇着，不句句等一秒'):
            self.run_js(start+due+"""app.busy=true;for(const n of [1,2]){await talk();await second2();assert.strictEqual(talks().length,n);await due();await next()}
 assert.deepStrictEqual(notes(),['model','model']);const tried=mine();await talk();assert.strictEqual(mine(),tried);assert.strictEqual(talks().length,3);""", before=before)
        with self.subTest('手机只是慢：迟到听成了就不算坏'):
            self.run_js(start+due+"""for(const n of [1,2]){app.late=[];clock+=70000;await talk();await second2();await due();for(const go of app.late.splice(0))go();await flush();assert.strictEqual(talks().length,n);await next()}
 const tried=mine();clock+=70000;await talk();assert.ok(mine()>tried,'慢两回就不用手机了');""", before=before)
        with self.subTest('手机句句都慢：迟到听成也不算好，照样歇'):
            self.run_js(start+due+"""app.late=[];for(const n of [1,2,3]){await talk();await second2();await due();assert.strictEqual(talks().length,n);for(const go of app.late.splice(0))go();await flush();await next()}
 const tried=mine();await talk();assert.strictEqual(mine(),tried,'句句白等');assert.strictEqual(talks().length,4);""", before=before)
        with self.subTest('电脑没听出来：接着等手机'):
            self.run_js(start+"""app.late=[];server.heard={quiet:true};await talk();await second();assert.strictEqual(talks().length,0);server.heard={text:'别的'};for(const go of app.late.splice(0))go();await flush();
 assert.deepStrictEqual(talks(),['手机模型听到的']);""", before=before)
        with self.subTest('选了只用手机'):
            self.run_js(start+"els.byPhone.onclick();await flush();app.late=[];await talk();await second();assert.strictEqual(count('transcribe'),0);", before=before)

    def test_mac_stands_by_while_the_phone_model_is_slow(self):
        """刚装好头一次要装十几秒，或者装不上：先叫电脑备着；装得快就不打扰。"""
        slow = "for(const t of timers.splice(0))if(t&&t[1]===1500)t[0]();await flush();"
        for how, mac in (("app.loading=true;", True), ("app.unready=true;", True), ("", False)):
            self.run_js(f"ready.length=0;await voiceOn();{slow}assert.strictEqual(ready.some(r=>r.mac),{str(mac).lower()});",
                        before=PHONE+f"server.sharp=true;app.model='exact';{how}const voiceOn=async()=>{{clock+=1000;for(const [level,n] of [[0,3],[.1,9]])for(let i=0;i<n;i++){{chunk(level);await flush()}}}};")

    def test_phone_model_waits_for_the_call(self):
        """要先叫小克的方式：没叫的话不用模型听，也不装模型。"""
        self.run_js('''
 app.text='今天中午吃什么';app.sharp='今天中午吃什么';await talk();assert.strictEqual(calls('recognize').filter(c=>c.model).length,0);assert.strictEqual(calls('ready').length,0);assert.strictEqual(count('talk'),0);''', before=PHONE+"app.model='exact';store['tower.voice.wake']='1';")

    def test_when_the_mac_answer_does_not_count(self):
        for answer, heard, talked in (("{text:'拿不准',sharp:true,unsure:true}", 1, 1), ("{text:'老识别听的'}", 1, 1), ("{ok:false,quiet:true}", 1, 1), ("{ok:false,quiet:true,elsewhere:true}", 0, 0)):
            self.run_js(f"""const plain=global.fetch;global.fetch=async(url,opts)=>{{const got=await plain(url,opts);return url.endsWith('/transcribe')?{{ok:true,json:async()=>({{ok:true,...{answer}}})}}:got}};
 server.heard={{text:'手机听到的'}};app.text='手机听到的';await talk();assert.ok(count('transcribe')>0);assert.strictEqual(count('heard'),{heard});assert.strictEqual(count('talk'),{talked});""", before=PHONE+'server.sharp=true;')

    def test_mac_gets_longer_for_a_longer_sentence(self):
        self.run_js('''
 const voice=async n=>{clock+=1000;for(const [level,k] of [[0,3],[.1,n],[0,13]])for(let i=0;i<k;i++){chunk(level);await flush()}},given=()=>Math.max(...timers.filter(t=>t&&t[1]>=2500&&t[1]<8000).map(t=>t[1]));
 server.hold.transcribe=[];await voice(9);const short=given();els.mute.onclick();await flush();els.mute.onclick();await flush();timers=[];await voice(150);assert.ok(given()>short+500,[short,given()]);''', before=PHONE+'server.sharp=true;')

    def test_one_slip_now_and_then_does_not_rest_the_mac(self):
        self.run_js('''
 const next=async()=>{await poll();ended();clock+=1000;await refresh()},late=()=>{for(const t of timers.splice(0))if(t&&t[1]>=2500&&t[1]<4000)t[0]()};
 for(const slow of [true,false,true]){if(slow)server.hold.transcribe=[];else delete server.hold.transcribe;server.heard={text:'好',sharp:true};await talk();if(slow){late();await flush()}await next()}
 delete server.hold.transcribe;const asked=count('transcribe');await talk();assert.ok(count('transcribe')>asked);''', before=PHONE+'server.sharp=true;')

    def test_mac_is_not_bothered_until_called(self):
        """要先叫小克的方式：没叫的话由手机判断，录音不传给电脑，也不让它装模型。"""
        self.run_js('''
 ready.length=0;app.text='今天中午吃什么';await talk();assert.strictEqual(count('transcribe'),0);assert.ok(ready.every(r=>!r.mac));''', before=PHONE+"server.sharp=true;store['tower.voice.wake']='1';")

    def test_phone_can_choose_the_mac(self):
        self.run_js('''
 assert.strictEqual(els.dictate.hidden,false);els.byMac.onclick();await flush();assert.strictEqual(store['tower.voice.dictate'],'mac');assert.strictEqual(els.byMac.attrs['aria-pressed'],'true');
 ready.length=0;await talk();assert.strictEqual(calls('recognize').length,0);assert.ok(count('transcribe')>0);assert.ok(ready.every(r=>!r.phone));
 await poll();ended();clock+=1000;els.byPhone.onclick();await flush();await refresh();await talk();assert.strictEqual(calls('recognize').length>0,true);''', before=PHONE)

    def test_phone_microphone_trouble(self):
        self.run_js('''
 window.__tnEarLost();await flush();assert.strictEqual(calls('open').length,2);assert.strictEqual(phase(),'listening');      // 换耳机：自己重开
 app.error='NotReadableError';window.__tnEarLost();await flush();assert.strictEqual(phase(),'denied');                             // 来电话：先停
 app.error='';window.__tnEarBack();await flush();assert.strictEqual(phase(),'listening');                                         // 挂了接着听
 app.error='NotAllowedError';els.mute.onclick();await flush();els.mute.onclick();await flush();assert.strictEqual(phase(),'denied');assert.ok(els.hint.textContent.includes('麦克风'));''', before=PHONE)

    def test_phone_left_while_opening_the_microphone(self):
        self.run_js('''
 let go;app.slow=new Promise(ok=>go=ok);window.__tnEarLost();await flush();document.hidden=true;await refresh();app.error='AbortError';go();await flush();   // 正开着麦就锁屏：这次作废
 const tried=calls('open').length;document.hidden=false;await refresh();await refresh();assert.strictEqual(calls('open').length,tried);         // 缓一下，不空转
 app.slow=null;app.error='';for(const t of timers.filter(t=>t&&t[1]===300))await t[0]();await flush();assert.strictEqual(phase(),'listening');assert.strictEqual(app.open,1);
 app.error='NotReadableError';window.__tnEarLost();await flush();assert.strictEqual(phase(),'denied');                             // 来电话，系统没说什么时候结束
 document.hidden=true;await refresh();app.error='';document.hidden=false;await refresh();assert.strictEqual(phase(),'listening');''', before=PHONE)

    def test_phone_locked_app_neither_listens_nor_speaks(self):
        self.run_js('''
 await talk();await poll();assert.strictEqual(phase(),'speaking');app.error='locked';window.__tnVoiceLock();await flush();assert.strictEqual(phase(),'away');   // 上了锁：正在念的也停
 clock+=1000;const before=calls('open').length,said=count('tts');await refresh();await refresh();assert.strictEqual(phase(),'away');assert.ok(calls('open').length-before<2);
 document.hidden=true;await refresh();document.hidden=false;await refresh();assert.strictEqual(phase(),'away');assert.strictEqual(count('tts'),said);         // 回来还锁着
 app.error='';window.__tnEarBack();await flush();assert.strictEqual(phase(),'speaking');assert.strictEqual(count('tts'),said+1);ended();clock+=1000;await flush();await refresh();   // 解锁：没念完的接着念完，再听
 assert.strictEqual(phase(),'listening');assert.strictEqual(app.open,1);''', before=PHONE)

    def test_phone_locked_before_the_page_loaded(self):
        self.run_js('''
 assert.strictEqual(phase(),'muted');server.m.news={ids:['a'],text:'论文好了'};await refresh();await refresh();
 document.hidden=true;await refresh();document.hidden=false;await refresh();await refresh();assert.strictEqual(count('told'),0);assert.strictEqual(count('tts'),0);   // 静音着、不开麦，也得知道上了锁
 app.locked=false;window.__tnEarBack();await flush();await refresh();assert.deepStrictEqual(said,['论文好了']);''',
                    before=PHONE+"app.locked=true;localStorage.setItem('tower.voice.muted','1');")

    def test_phone_answer_waits_for_the_unlock(self):
        self.run_js('''
 await talk();assert.strictEqual(phase(),'thinking');app.locked=true;app.error='locked';window.__tnVoiceLock();await poll();assert.strictEqual(count('tts'),0);assert.strictEqual(phase(),'thinking');
 app.locked=false;app.error='';window.__tnEarBack();for(const t of timers.filter(t=>t&&t[1]===1000))await t[0]();await flush();assert.deepStrictEqual(said,['答']);''', before=PHONE)

    def test_phone_dropped_early_guess_stays_quiet(self):
        self.run_js('''
 app.stuck=true;clock+=1000;for(const [level,n] of [[0,3],[.1,9],[0,6],[.1,9]])for(let i=0;i<n;i++){chunk(level);await flush()}             // 停了一下又接着说：提前听写的作废
 const late=timers.filter(t=>t&&t[1]===8000);assert.ok(late.length);for(const t of late)t[0]();await flush();app.stuck=false;
 for(let i=0;i<13;i++){chunk(0);await flush()}assert.strictEqual(count('transcribe'),0);assert.strictEqual(count('heard'),1);''', before=PHONE)

    def test_opens_a_session_without_reloading_the_page(self):
        """会话页能就地换：整页重开要一两秒，声音、麦克风、光效全得重来。"""
        from tower_app.features.web.chat import mirror_sessions_ui
        self.assertIn('window.towerReminderNavigate=function(url){go(url,true', mirror_sessions_ui.JS)      # 会话页还给着这个入口
        self.run_js('''
 const went=[];let slow=false;window.towerReminderNavigate=url=>{went.push(url);if(!slow)location.pathname=url};
 const wait=async n=>{for(let i=0;i<n;i++){const at=timers.findIndex(t=>t&&t[1]===100);if(at<0)return;const go=timers[at][0];timers[at]=null;go();await flush()}};
 const open=async pane=>{clock+=1000;server.handled=true;server.asked={spoken:'打开'+pane,open:'/s/'+pane};await say();return said.at(-1)==='打开'+pane};
 location.href='';location.pathname='/s/w1%3Ap3';assert.ok(await open('w1:p7'),'留在这一页，当场就念');assert.deepStrictEqual(went,['/s/w1:p7']);assert.strictEqual(location.href,'');assert.strictEqual(phase(),'speaking');
 ended();slow=true;assert.ok(!await open('w1:p8'),'还没换好先不开口');assert.strictEqual(phase(),'thinking');await wait(3);assert.strictEqual(phase(),'thinking');
 location.pathname='/s/w1%3Ap8';await wait(1);assert.strictEqual(said.at(-1),'打开w1:p8');assert.strictEqual(location.href,'');assert.strictEqual(phase(),'speaking');
 ended();assert.ok(!await open('w1:p5'));await wait(100);assert.strictEqual(location.href,'/s/w1:p5','一直换不过去：整页过去');assert.strictEqual(said.at(-1),'打开w1:p8','到那边再念');
 for(const page of ['/s/w1:p3/a/x1','/b']){location.href='';location.pathname=page;went.length=0;assert.ok(!await open('w1:p9'));assert.deepStrictEqual(went,[],page);assert.strictEqual(location.href,'/s/w1:p9')}''')

    def test_opens_a_tower_page(self):
        self.run_js('''
 const went=[];window.towerReminderNavigate=url=>{went.push(url);location.pathname=url};location.href='';location.pathname='/s/w1%3Ap3';
 server.handled=true;server.asked={spoken:'打开额度页',open:'/quota'};clock+=1000;await say();
 assert.strictEqual(location.href,'/quota');assert.deepStrictEqual(went,[],'会话页的就地换页只认会话');assert.strictEqual(said.length,0,'到那边再念');
 assert.strictEqual(posts.findLast(p=>p[0]==='talk')[1].on,'/s/w1%3Ap3');
 location.href='';location.pathname='/quota';clock+=1000;await say();assert.strictEqual(location.href,'','本来就在这一页');assert.deepStrictEqual(said,['打开额度页']);
 assert.strictEqual(posts.findLast(p=>p[0]==='talk')[1].on,'/quota')''')

    def test_opens_a_tower_page_beside_the_session(self):
        """电脑会话页上说「打开额度」：开在右边，页面不动，当场就念。右格不接的照旧整页过去。"""
        self.run_js('''
 const beside=[];window.tnSide={takes:p=>p==='/quota',link:u=>beside.push(u),active:()=>beside.at(-1)||''};location.href='http://x/s/w1%3Ap3';location.pathname='/s/w1%3Ap3';
 server.handled=true;server.asked={spoken:'打开额度页',open:'/quota'};clock+=1000;await say();
 assert.deepStrictEqual(beside,['/quota']);assert.strictEqual(location.href,'http://x/s/w1%3Ap3');assert.deepStrictEqual(said,['打开额度页']);
 ended();clock+=1000;await say();assert.deepStrictEqual(beside,['/quota'],'已经开着就不重开');
 ended();window.tnSide.takes=p=>p==='/quota'||p==='/steward';let side='/steward';window.tnSide.active=()=>side;server.asked={spoken:'打开理财页',open:'/steward?view=finance'};clock+=1000;await say();
 assert.deepStrictEqual(beside.splice(1),['/steward?view=finance'],'右边开着管家，也要切到理财');
 const plain=document.querySelector,all=document.querySelectorAll;let part='finance';document.querySelectorAll=q=>q==='iframe'?[{getBoundingClientRect:()=>({width:1,right:1,left:0,bottom:1,top:0}),contentWindow:{location:{pathname:'/steward'},document:{querySelector:()=>({dataset:{active:part}})}}}]:all(q);
 ended();clock+=1000;await say();assert.deepStrictEqual(beside.splice(1),[],'理财已经开着就不重开');
 ended();server.asked={spoken:'打开管家页',open:'/steward'};clock+=1000;await say();assert.deepStrictEqual(beside.splice(1),['/steward'],'从理财切得回管家');
 document.querySelectorAll=all;side='/quota';
 ended();server.asked={spoken:'打开语音页',open:'/voice'};clock+=1000;await say();assert.deepStrictEqual(beside,['/quota']);assert.strictEqual(location.href,'/voice')''')

    def test_the_front_can_open_a_session_too(self):
        """规则没认出来、前台听懂了的「切到那个会话」：和当场办的一样翻过去。"""
        self.run_js('''
 const went=[];window.towerReminderNavigate=url=>{went.push(url);location.pathname=url};location.href='';location.pathname='/s/w1%3Ap3';
 server.reply={turn:'t',busy:false,spoken:'打开接单分析',open:'/s/w1%3Ap7'};await say();await poll();await flush();assert.deepStrictEqual(went,['/s/w1%3Ap7']);assert.strictEqual(location.href,'');assert.deepStrictEqual(said,['打开接单分析']);assert.strictEqual(phase(),'speaking');
 ended();location.pathname='/b';clock+=1000;await say();await poll();await flush();assert.strictEqual(location.href,'/s/w1%3Ap7','别的页面整页过去');assert.strictEqual(said.length,1,'到那边再念');assert.strictEqual(JSON.parse(kept['tower.voice.carry']).say,'打开接单分析');''',
                    before="const kept={};global.sessionStorage={getItem:k=>kept[k]??null,setItem:(k,v)=>{kept[k]=v},removeItem:k=>{delete kept[k]}};")

    def test_named_order_is_done_at_once(self):
        self.run_js('''
 server.handled=true;server.asked={pending:{id:'q',name:'论文',text:'删掉旧稿'},spoken:'给论文发「删掉旧稿」，涉及删除，确认吗？'};
 server.m.pending=server.asked.pending;await say();assert.strictEqual(count('talk'),1);assert.strictEqual(els.confirm.hidden,false);assert.strictEqual(said.at(-1),server.asked.spoken);ended();server.m.pending=null;   // 要确认的留着按钮
 assert.strictEqual('at' in posts.filter(p=>p[0]==='talk').at(-1)[1],false);
 const talk=()=>posts.filter(p=>p[0]==='talk').at(-1)[1].at,frame=(path,left=0)=>({contentWindow:{location:{pathname:path}},getBoundingClientRect:()=>({width:9,left,right:left+9,top:0,bottom:9})});global.innerWidth=390;global.innerHeight=844;
 server.asked={spoken:'打开论文',open:'/s/w1%3Ap7'};location.pathname='/s/w1%3Ap3';clock+=1000;
 await say();assert.strictEqual(talk(),'w1:p3');assert.strictEqual(location.href,'/s/w1%3Ap7');assert.strictEqual(said.at(-1).includes('确认吗'),true);
 assert.strictEqual(said.filter(t=>t==='打开论文').length,0);                // 换过去那一页再念
 location.pathname='/steward';nested=[frame('/s/w1:p4'),frame('/files'),frame('/s/w1:p8',400)];clock+=1000;await say();assert.strictEqual(talk(),'w1:p4');
 nested=[frame('/s/w1:p4'),frame('/s/w1:p5')];clock+=1000;await say();assert.strictEqual(talk(),undefined);      // 并排两个，说不准是哪个
 location.pathname='/s/w1:p7';location.href='';nested=[];clock+=1000;await say();assert.strictEqual(location.href,'');assert.strictEqual(said.at(-1),'打开论文');   // 本来就在这一页
 for(const [on,to] of [['/s/w1%3Ap7','/s/w1%3Ap7'],['/s/w1:p7','/s/w1%3Ap7'],['/s/w1%3Ap7','/s/w1:p7']]){server.asked.open=to;location.pathname=on;clock+=1000;await say();assert.strictEqual(location.href,'','冒号转没转义都是同一个会话')}''')

    def test_mac_app_is_not_told_to_update(self):
        self.run_js('''
 assert.strictEqual(phase(),'denied');assert.ok(els.hint.textContent.includes('请用本机地址或 HTTPS'));''',
                    before="window.isSecureContext=false;delete navigator.mediaDevices;navigator.userAgent='x TowerApp/1.0';")

    def test_phone_answers_without_a_gap(self):
        """想完接着念，中间不能冒出一下「在听」：手机会把插嘴用的通道拆了重建，屏幕还闪一下。"""
        steps = "const from=app.calls.findIndex(c=>c.op==='phase'&&c.talk);assert.deepStrictEqual(app.calls.slice(from).map(c=>c.op==='phase'?[c.phase,c.talk].join():c.op),['calm,true','close','calm,true','play']);"
        for answer in ("server.reply={turn:'t',busy:false,spoken:'论文在等你'}", "location.pathname='/s/w1:p7';server.reply={turn:'t',busy:false,spoken:'打开论文',open:'/s/w1%3Ap7'}",
                       "server.handled=true;server.asked={spoken:'已发给论文'}", "location.pathname='/s/w1:p7';server.handled=true;server.asked={spoken:'打开论文',open:'/s/w1%3Ap7'}"):
            self.run_js(answer+";await talk();await poll();await flush();"+steps, before=PHONE+'app.cutin=true;')

    def test_phone_glow_stays_dark_while_talking(self):
        """平时只看光球：在听、在想、在说，四边的彩光都不亮；没变就不重复说。"""
        self.run_js('''
 const lights=['opening','listening','hearing','recognizing','thinking','speaking'],glow=()=>calls('phase').map(c=>c.phase);assert.strictEqual(glow().at(-1),'calm');
 await talk();await poll();assert.strictEqual(phase(),'speaking');assert.ok(!glow().some(one=>lights.includes(one)),glow().join());
 const before=glow().length;await refresh();await refresh();assert.strictEqual(glow().length,before);
 ended();clock+=1000;await refresh();els.mute.onclick();await flush();assert.strictEqual(glow().at(-1),'muted');''', before=PHONE)

    def test_phone_glow_lights_up_while_opening(self):
        """替他打开会话、页面时亮一下：就地换的换好再亮一小会儿就灭，整页过去的到那边接着亮；锁屏交接时照实说。"""
        before = "const kept={};global.sessionStorage={getItem:k=>kept[k]??null,setItem:(k,v)=>{kept[k]=v},removeItem:k=>{delete kept[k]}};"
        steps = '''
 const glow=()=>calls('phase').at(-1).phase,rest=async()=>{clock+=2000;for(const t of timers.filter(t=>t&&t[1]>400&&t[1]<2000))t[0]();await flush()};
 window.towerReminderNavigate=url=>{location.pathname=url};location.href='';location.pathname='/s/w1%3Ap3';server.handled=true;server.asked={spoken:'打开论文',open:'/s/w1%3Ap7'};
 await talk();await flush();assert.strictEqual(phase(),'speaking');assert.strictEqual(glow(),'opening');assert.ok(!kept['tower.voice.lit']);await rest();assert.strictEqual(phase(),'speaking');assert.strictEqual(glow(),'calm');
 window.__tnPocket();await flush();assert.strictEqual(glow(),'speaking','灵动岛要知道真状态');window.__tnUnpack();await flush();
 ended();clock+=20000;await refresh();const at=location.pathname;window.towerReminderNavigate=()=>{};server.asked={spoken:'打开小红书',open:'/s/w1:p8'};let begun=false;talk().then(()=>{begun=true});for(let i=0;i<40&&!begun;i++)await flush();assert.strictEqual(location.pathname,at);assert.strictEqual(glow(),'opening','还没换过去就先亮着');
 location.pathname='/s/w1:p8';for(let i=0;i<4;i++){const due=timers.findIndex(t=>t&&t[1]===100);if(due<0)break;const go=timers[due][0];timers[due]=null;go();await flush()}assert.strictEqual(phase(),'speaking');await rest();assert.strictEqual(glow(),'calm');
 ended();clock+=1000;await refresh();server.asked={spoken:'已发给论文'};let seen=calls('phase').length;await talk();await flush();assert.ok(!calls('phase').slice(seen).some(c=>c.phase==='opening'),'没翻页就不亮');
 ended();clock+=1000;await refresh();server.asked={spoken:'打开额度页',open:'/quota'};await talk();await flush();assert.strictEqual(location.href,'/quota');assert.strictEqual(glow(),'opening');assert.strictEqual(Number(kept['tower.voice.lit']),clock);
'''
        self.run_js(steps, before=PHONE + before)
        self.run_js("""assert.strictEqual(calls('phase').at(-1).phase,'opening','刚翻过来，接着亮');assert.ok(!kept['tower.voice.lit']);
 clock+=2000;for(const t of timers.filter(t=>t&&t[1]>400&&t[1]<2000))t[0]();await flush();assert.strictEqual(calls('phase').at(-1).phase,'calm');""", before=PHONE + before + "kept['tower.voice.lit']=String(clock-700);")
        self.run_js("assert.ok(!timers.some(t=>t&&t[1]>400&&t[1]<2000));", before=before + "kept['tower.voice.lit']=String(clock-700);")      # 电脑浏览器没有这圈光

    def test_phone_talk_over_the_answer(self):
        self.run_js('''
 server.reply={turn:'t',busy:false,spoken:'论文在等你回话，图改好了，还有三件事要你定'};
 await talk();assert.strictEqual(calls('phase').at(-1).talk,true);assert.strictEqual(app.open,0);await poll();assert.strictEqual(phase(),'speaking');assert.strictEqual(app.play.at,'播');assert.strictEqual(voices.length,0);
 clock+=1000;chunk(.1);await flush();assert.strictEqual(app.play.at,'播');chunk(.1);await flush();                                   // 一开口就停下来听
 assert.strictEqual(app.play.at,'停');assert.strictEqual(phase(),'hearing');assert.strictEqual(app.open,0);
 app.text='先说第三件';server.heard={text:'先说第三件'};for(let i=0;i<8;i++)chunk(.1);for(let i=0;i<13;i++){chunk(0);await flush()}
 const sent=posts.filter(p=>p[0]==='talk').at(-1)[1];assert.strictEqual(sent.text,'先说第三件');assert.ok(sent.cut.includes('三件事'));assert.strictEqual(app.play.at,'关');assert.strictEqual(phase(),'thinking');
 await poll();assert.strictEqual(app.play.at,'播');window.__tnSaid();await flush();clock+=1000;await refresh();assert.strictEqual(phase(),'listening');assert.strictEqual(app.open,1);assert.strictEqual(calls('phase').at(-1).talk,false);''', before=PHONE+'app.cutin=true;')

    def test_phone_false_alarm_goes_on_speaking(self):
        self.run_js('''
 server.reply={turn:'t',busy:false,spoken:'论文在等你回话，图改好了，还有三件事要你定'};await talk();await poll();clock+=1000;const asked=count('talk');
 for(let i=0;i<3;i++)chunk(.1);await flush();assert.strictEqual(app.play.at,'停');app.text='';for(let i=0;i<4;i++)chunk(.1);for(let i=0;i<13;i++){chunk(0);await flush()}   // 咳嗽、关门：不是话就接着念
 assert.strictEqual(app.play.at,'播');assert.strictEqual(phase(),'speaking');assert.strictEqual(count('talk'),asked);
 app.text=server.heard.text='等你回话';for(let i=0;i<8;i++)chunk(.2);for(let i=0;i<13;i++){chunk(0);await flush()}                                      // 录到的是它自己刚念的
 assert.strictEqual(app.play.at,'播');assert.strictEqual(count('talk'),asked);
 for(let i=0;i<9;i++)chunk(.2);await flush();assert.strictEqual(app.play.at,'播');                                                                       // 误停两次，这一段不再听，免得念得断断续续
 window.__tnSaid();await flush();clock+=1000;await refresh();assert.strictEqual(phase(),'listening');''', before=PHONE+'app.cutin=true;')

    def test_phone_muted_while_cutting_in(self):
        self.run_js('''
 await talk();await poll();clock+=1000;for(let i=0;i<3;i++)chunk(.1);await flush();assert.strictEqual(phase(),'hearing');els.mute.onclick();await flush();
 assert.strictEqual(phase(),'muted');assert.strictEqual(app.play.at,'关');''', before=PHONE+'app.cutin=true;')

    def test_the_phone_button_starts_listening_here_too(self):
        self.run_js("els.mute.onclick();await flush();assert.strictEqual(phase(),'muted');window.__tnTalk();await flush();assert.strictEqual(phase(),'listening');", before=PHONE)
        self.run_js("await flush();assert.strictEqual(phase(),'listening');", before=PHONE+"window.__tnWish=Date.now()+5000;store['tower.voice.muted']='1';")

    def test_computer_shows_words_while_talking(self):
        """电脑上由 Windows 听的也边说边出字；只能在 Mac 上听的不问，免得一直占着识别。"""
        self.run_js('''
 let live='打开',asks=0;const real=global.fetch;global.fetch=(url,opts={})=>{if(opts.headers?.['X-Voice-Live']){asks++;return Promise.resolve(live==='坏'?{ok:false,json:async()=>({})}:ok({text:live}))}return real(url,opts)};
 const voice=async(level,ms)=>{for(let i=0;i<ms/100;i++){clock+=100;run(level,100);await flush()}},shown=()=>lines().filter(line=>line.includes('live'));
 clock+=1000;await voice(0,300);await voice(.1,900);assert.strictEqual(asks,0,'在 Mac 上听：说完再显示');assert.deepStrictEqual(shown(),[]);await voice(0,1500);await poll();ended();
 server.m.hear='windows';clock+=1000;await refresh();await voice(0,300);await voice(.1,900);assert.deepStrictEqual(shown(),['me live:打开']);
 live='打开论文';await voice(.1,1200);assert.deepStrictEqual(shown(),['me live:打开论文']);assert.ok(asks>=2&&asks<=5,asks);
 live=null;await voice(.1,1600);assert.deepStrictEqual(shown(),['me live:打开论文'],'那头正忙：先留着已有的字');assert.strictEqual(phase(),'hearing');
 const spent=asks,sent=count('talk');server.heard={text:'打开论文。'};await voice(0,1500);assert.strictEqual(asks,spent,'停下来就让正式那次先听');assert.strictEqual(count('talk'),sent+1);assert.deepStrictEqual(shown(),[]);
 await poll();ended();clock+=1000;live='坏';await voice(.1,900);const bad=asks;await voice(.1,2000);assert.strictEqual(asks,bad,'没听成：歇五秒');''')

    def test_computer_half_heard_name_is_not_a_call(self):
        """先叫小克的方式：半句里听着像叫了只先显示，算不算数由说完那次定；没叫的不显示。"""
        self.run_js('''
 let live='他说晚点';const heads=[],real=global.fetch;global.fetch=(url,opts={})=>{if(opts.headers?.['X-Voice-Live'])return Promise.resolve(ok({text:live}));if(url==='/voice/transcribe')heads.push(opts.headers['X-Voice-Wake']);return real(url,opts)};
 const voice=async(level,ms)=>{for(let i=0;i<ms/100;i++){clock+=100;run(level,100);await flush()}},shown=()=>lines().filter(line=>line.includes('live'));
 store['tower.voice.wake']='1';server.m.hear='windows';await refresh();server.heard={ok:false,quiet:true,hailed:false};clock+=60000;const sent=count('talk');
 await voice(0,300);await voice(.1,900);assert.deepStrictEqual(shown(),[]);live='小克，打开';await voice(.1,1200);assert.deepStrictEqual(shown(),['me live:打开']);
 await voice(0,1500);assert.ok(heads.length);assert.ok(heads.every(one=>one==='1'),heads);assert.strictEqual(count('talk'),sent);assert.deepStrictEqual(shown(),[]);''')

    def test_phone_shows_words_while_talking(self):
        self.run_js('''
 const voice=async n=>{for(let i=0;i<n;i++){clock+=100;chunk(.1);await flush()}},hush=async n=>{for(let i=0;i<n;i++){clock+=100;chunk(0);await flush()}};
 clock+=1000;await hush(3);app.text='现在谁';await voice(5);assert.deepStrictEqual(lines(),['me live:现在谁']);const first=calls('recognize').length;
 app.text='现在谁在等我';await voice(8);assert.deepStrictEqual(lines(),['me live:现在谁在等我']);const spent=calls('recognize').length;assert.ok(first>=1&&spent>first&&spent<=5,spent);     // 边说边长，不是每一小段都去听写
 await hush(3);assert.strictEqual(calls('recognize').length,spent);                                          // 停下来了：让正式那次先跑
 server.heard={text:'现在谁在等我？'};server.hold.heard=[];await hush(10);assert.strictEqual(phase(),'recognizing');assert.deepStrictEqual(lines(),['me live:现在谁在等我']);      // 还在改字也看得见
 server.hold.heard.splice(0).forEach(done=>done(ok(server.heard)));delete server.hold.heard;await flush();assert.deepStrictEqual(lines(),['me:现在谁在等我？']);
 await poll();ended();clock+=1000;const kept=lines().length;app.text='咳';await voice(3);assert.strictEqual(lines().length,kept+(phase()==='hearing'?1:0));app.text='';await hush(12);assert.ok(!lines().some(line=>line.includes('live')));      // 没说成的收掉
 let late;app.text='晚到';const post=window.webkit.messageHandlers.towerVoice.postMessage;window.webkit.messageHandlers.towerVoice.postMessage=async body=>{if(body.op==='recognize')await new Promise(ok=>late=ok);return post(body)};
 clock+=9000;await voice(5);assert.ok(late);els.mute.onclick();late();await flush();assert.ok(!lines().some(line=>line.includes('live')));      // 静音之后才回来的不显示''', before=PHONE)

    def test_phone_caption_rests_and_clears(self):
        self.run_js('''
 const voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}},live=()=>lines().filter(line=>line.includes('live')).length,wrote=()=>calls('recognize').length;
 clock+=1000;app.text='先说';await voice(.1,5);await voice(0,2);const one=wrote();clock+=2000;chunk(0);await flush();assert.strictEqual(wrote(),one);              // 停了一会儿就不再边听边写
 assert.strictEqual(live(),1);await voice(0,10);await poll();ended();clock+=1000;
 app.fail=true;await voice(.1,5);const bad=wrote();await voice(.1,20);assert.strictEqual(wrote(),bad);await voice(.1,35);assert.ok(wrote()>bad);              // 写坏了歇五秒再试''', before=PHONE)

    def test_phone_caption_goes_when_reading_stops(self):
        self.run_js('''
 const live=()=>lines().some(line=>line.includes('live')),cut=async()=>{for(let i=0;i<5;i++){clock+=100;chunk(.2);await flush()}};
 await talk();await poll();clock+=2500;app.text='先别念了听我说';await cut();assert.ok(live());app.text=server.heard.text='';for(let i=0;i<12;i++){clock+=100;chunk(0);await flush()}
 assert.strictEqual(app.play.at,'播');assert.ok(!live());                                                      // 停错了接着念：字也收掉
 clock+=3000;app.text='先别念了听我说';await cut();assert.ok(live());els.auto.checked=false;els.auto.onchange();assert.ok(!live(),'关了播报还留着');
 els.auto.checked=true;app.text=server.heard.text='好';await talk();await poll();clock+=2500;app.text='换一个问题问你';await cut();server.hold.heard=[];for(let i=0;i<12;i++){clock+=100;chunk(0);await flush()}
 assert.strictEqual(phase(),'recognizing');chunk(.2);chunk(.2);await flush();assert.ok(live(),'正在定稿，又来声音就没了');server.hold.heard.splice(0).forEach(done=>done(ok({text:'换一个问题问你'})));delete server.hold.heard;await flush();
 await poll();clock+=2500;let late;const post=window.webkit.messageHandlers.towerVoice.postMessage;window.webkit.messageHandlers.towerVoice.postMessage=async body=>{if(body.op==='recognize')await new Promise(ok=>late=ok);return post(body)};
 app.text='等你回话';clock+=5000;await cut();assert.ok(late);window.__tnSaid();late();await flush();assert.ok(!live());      // 念的那头先断了，晚回来的不显示''', before=PHONE+'app.cutin=true;')

    def test_chimes_when_the_words_are_taken(self):
        self.run_js('''
 server.chime=true;const rung=()=>voices.length;await say();assert.strictEqual(rung(),1);assert.strictEqual(phase(),'thinking');await poll();assert.strictEqual(rung(),2);ended();clock+=1000;      // 一声提示，一段回答
 server.heard={quiet:true};await say();assert.strictEqual(rung(),2);                                       // 咳嗽、关门不响
 server.heard={text:'你好'};els.cue.checked=false;els.cue.onchange();assert.strictEqual(store['tower.voice.cue'],'0');await say();assert.strictEqual(rung(),2);
 els.words.value='打字问';els.typed.onsubmit({preventDefault(){}});els.cue.checked=true;await flush();assert.strictEqual(rung(),2);        // 打字的不响''')

    def test_phone_chimes_once_when_taken(self):
        self.run_js('''
 server.chime=true;server.heard={text:'你跟他',more:true};await talk();assert.strictEqual(calls('cue').length,0);      // 还没说完，不响
 server.heard={text:'说先别合并'};await talk();assert.strictEqual(phase(),'thinking');assert.strictEqual(calls('cue').length,1);assert.ok(calls('cue')[0].audio);''', before=PHONE+'app.cue=true;')

    def test_waits_for_the_rest(self):
        self.run_js('''
 const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),late=async()=>{for(const t of timers.splice(0))if(t&&t[1]===2500)t[0]();await flush()};
 server.heard={text:'你跟他',more:true};await say();assert.deepStrictEqual(sent(),[]);assert.strictEqual(phase(),'listening');assert.strictEqual(els.phase.textContent,'接着说');assert.deepStrictEqual(lines(),['me live:你跟他…']);
 server.heard={text:'说先别合并。'};await say();assert.deepStrictEqual(sent(),['你跟他，说先别合并。']);await poll();ended();clock+=1000;                       // 接上了，拼成一句
 server.heard={text:'再反馈一个问题。',more:true};await say();run(.1,400);await late();assert.strictEqual(sent().length,1,'正说着不能发');server.heard={quiet:true};run(0,1300);await flush();
 await late();assert.deepStrictEqual(sent().slice(1),['再反馈一个问题。…']);assert.strictEqual(phase(),'thinking');await poll();ended();clock+=1000;           // 后面没话了：等一会儿照发，一个字不丢
 server.heard={text:'那个',more:true};await say();els.mute.onclick();await late();assert.strictEqual(sent().length,2);assert.ok(!lines().some(line=>line.includes('live')));      // 静音了就作废
 els.mute.onclick();await flush();clock+=1000;await say();els.words.value='打字问';els.typed.onsubmit({preventDefault(){}});await late();assert.deepStrictEqual(sent().slice(2),['打字问']);''')

    def test_half_a_sentence_is_not_lost_when_leaving(self):
        self.run_js('''
 const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text);server.heard={text:'让论文先把',more:true};
 await say();document.hidden=true;await refresh();assert.deepStrictEqual(sent(),['让论文先把…']);document.hidden=false;await refresh();await poll();ended();clock+=1000;      // 切走：照发
 await say();server.m.active='别人';await refresh();assert.strictEqual(sent().length,1);assert.strictEqual(phase(),'elsewhere');els.orb.onclick();await flush();clock+=1000;       // 别的窗口接走：作废
 await say();mics.at(-1).onended();await flush();for(const t of timers.splice(0))if(t&&t[1]===2500)t[0]();await flush();assert.strictEqual(sent().length,2);                 // 麦克风断了：等不到下文也发
 await poll();ended();clock+=1000;await flush();await refresh();await say();for(const go of gone)go();assert.strictEqual(sent().length,2);assert.strictEqual(JSON.parse(sess['tower.voice.carry']).said,'让论文先把…');''',
                    before="const gone=[];window.addEventListener=(k,fn)=>{if(k==='pagehide')gone.push(fn)};const sess={};global.sessionStorage={getItem:k=>sess[k]??null,setItem:(k,v)=>{sess[k]=v},removeItem:k=>{delete sess[k]}};")
        self.run_js("await flush();assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['让论文先把…']);assert.strictEqual(phase(),'thinking');",
                    before="const sess={'tower.voice.carry':JSON.stringify({said:'让论文先把…',at:clock})};global.sessionStorage={getItem:k=>sess[k]??null,setItem:(k,v)=>{sess[k]=v},removeItem:k=>{delete sess[k]}};")

    def test_half_that_may_mean_the_opposite_is_not_sent(self):
        store = "const gone=[];window.addEventListener=(k,fn)=>{if(k==='pagehide')gone.push(fn)};const sess={};global.sessionStorage={getItem:k=>sess[k]??null,setItem:(k,v)=>{sess[k]=v},removeItem:k=>{delete sess[k]}};"
        for leave in ("document.hidden=true;await refresh();assert.strictEqual(els.words.value,'让论文接着改吧，但是');",
                      "for(const go of gone)go();assert.strictEqual(JSON.parse(sess['tower.voice.carry']).draft,'让论文接着改吧，但是');"):
            for second in ("run(.1,600);", "server.hold.transcribe=[];run(.1,900);run(0,1300);await flush();"):      # 后半句「先不要」正说着、正在认
                self.run_js(f"server.heard={{text:'让论文接着改吧，但是',more:true}};await say();{second}{leave}await flush();assert.strictEqual(count('talk'),0);", before=store)
        self.run_js("await flush();assert.strictEqual(els.words.value,'让论文接着改吧，但是');assert.strictEqual(count('talk'),0);",
                    before="const sess={'tower.voice.carry':JSON.stringify({draft:'让论文接着改吧，但是',at:clock})};global.sessionStorage={getItem:k=>sess[k]??null,setItem:(k,v)=>{sess[k]=v},removeItem:k=>{delete sess[k]}};")

    def test_hands_over_when_the_phone_locks(self):
        """锁屏时手机 App 来要：正在做的打包交走，这边停手；回来还了再接上，同一个窗口编号。没有 App 来要的照旧。"""
        store = """const keep=seed=>{const all=Object.create({getItem(k){return this[k]??null},setItem(k,v){this[k]=String(v)},removeItem(k){delete this[k]}});return Object.assign(all,seed)};
 global.localStorage=keep({});global.sessionStorage=keep({});app.cutin=true;const hide=async()=>{window.__tnResign=true;document.hidden=true;await refresh()},show=async()=>{window.__tnResign=false;document.hidden=false;await refresh()};
 const step=async()=>{clock+=50;for(const t of timers.splice(0))if(t&&t[1]===50)t[0]();await flush()};"""
        self.run_js("""
 await hide();const given=JSON.parse(await window.__tnPocket());assert.deepStrictEqual([given.token,given.page,given.path],['t',ME,'/voice']);assert.strictEqual(given.passes['tower.voice.owner'],ME);assert.ok(given.kept['tower.voice.talk']);
 assert.strictEqual(app.open,0);const before=posts.length;await show();await refresh();assert.strictEqual(posts.length,before,'还没还回来不能抢');assert.strictEqual(app.open,0);
 sessionStorage.setItem('tower.voice.carry',JSON.stringify({say:'还有三件事',at:clock}));window.__tnUnpack(1);await flush();assert.deepStrictEqual(said,['还有三件事']);assert.ok(posts.filter(p=>p[0]==='ear').every(p=>p[1].page===ME&&!p[1].leave),'没换窗口');""", before=PHONE+store)
        self.run_js("""
 for(let i=0;i<9;i++)chunk(.1);await hide();let got;window.__tnPocket().then(one=>{got=JSON.parse(one)});await step();assert.ok(!got,'话没说完，先别交');for(let i=0;i<13;i++){chunk(0);await flush()}
 await step();await step();assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['手机听到的']);assert.deepStrictEqual(locks,['1'],'锁屏后才发的也算锁着屏');assert.strictEqual(JSON.parse(got.passes['tower.voice.carry']).text,'手机听到的');""", before=PHONE+store+"server.heard={text:'手机听到的'};")
        self.run_js("""
 for(let i=0;i<9;i++)chunk(.1);await hide();const asked=window.__tnPocket();await show();window.__tnUnpack();await step();assert.strictEqual(await asked,null);assert.strictEqual(app.open,1,'刚走又回来：照常听');assert.strictEqual(phase(),'hearing');""", before=PHONE+store)
        self.run_js("""
 for(let i=0;i<9;i++)chunk(.1);await hide();window.__tnPocket();const mic=()=>calls('open').length,was=mic();await show();window.__tnSaid?.();window.__tnEarLost?.();window.__tnUnpack();await step();await flush();assert.strictEqual(mic(),was+1,'App 那边已经关了麦，要重开');assert.strictEqual(phase(),'listening');""", before=PHONE+store)
        self.run_js("""els.mute.onclick();await flush();await hide();assert.strictEqual(await window.__tnPocket(),null);els.mute.onclick();await show();await flush();assert.strictEqual(app.open,1);
 window.__tnResign=false;document.hidden=true;await refresh();assert.strictEqual(app.open,0,'只是切到别的标签页，照旧放开');""", before=PHONE+store)
        self.run_js("""await hide();await window.__tnPocket();await show();for(const t of timers.splice(0))if(t&&t[1]===12000)t[0]();await flush();assert.strictEqual(app.open,1,'App 一直没来还，自己接着听');await talk();assert.deepStrictEqual(locks,[undefined]);
 await poll();window.__tnSaid?.();clock+=1000;await flush();await refresh();sessionStorage.setItem('tower.voice.carry',JSON.stringify({say:'迟到的',at:clock}));window.__tnUnpack(1);await flush();assert.strictEqual(said.at(-1),'迟到的','刷新过的页面也接得上');""", before=PHONE+store)
        self.run_js("""
 for(let i=0;i<9;i++)chunk(.1);await hide();let got;window.__tnPocket().then(one=>{got=one});for(let i=0;i<200;i++){app.text='字'.repeat(1+i/5);chunk(.1);await step()}assert.ok(!got,'十秒长句也等');app.text='手机听到的';for(let i=0;i<13;i++){chunk(0);await flush()}
 await step();await step();assert.ok(got);assert.strictEqual(count('talk'),1);""", before=PHONE+store)

    def test_nodding_does_not_interrupt(self):
        """它念的时候附和一声「嗯」「对」，接着念，不发出去；它在问话时，「好」是回答。"""
        self.run_js("""
 await talk();await poll();const chat=async text=>{app.text=text;server.heard={text};clock+=1000;for(const [level,n] of [[0,3],[.3,9],[0,13]])for(let i=0;i<n;i++){chunk(level);await flush()}};
 assert.strictEqual(phase(),'speaking');const before=count('talk');for(const word of ['嗯','对，对。','好的']){await chat(word);assert.strictEqual(app.play.at,'播',word);assert.strictEqual(phase(),'speaking',word)}
 assert.strictEqual(count('talk'),before);await chat('那论文呢');assert.strictEqual(count('talk'),before+1);await poll();""", before=PHONE+'app.cutin=true;')
        self.run_js("""
 server.reply={turn:'t',busy:false,spoken:'要不要我接着查下去？'};await talk();await poll();const before=count('talk');app.text='好';server.heard={text:'好'};clock+=1000;for(const [level,n] of [[0,3],[.3,9],[0,13]])for(let i=0;i<n;i++){chunk(level);await flush()}
 assert.strictEqual(count('talk'),before+1);""", before=PHONE+'app.cutin=true;')

        for spoken in ('要我发给论文吗？它现在正空着。', '都查完了，行的话说一声。', '接下来做哪个，你定。'):
            self.run_js(f"""
 server.reply={{turn:'t',busy:false,spoken:'{spoken}'}};await talk();await poll();const before=count('talk');app.text='好';server.heard={{text:'好'}};clock+=1000;for(const [level,n] of [[0,3],[.3,9],[0,13]])for(let i=0;i<n;i++){{chunk(level);await flush()}}
 assert.strictEqual(count('talk'),before+1);""", before=PHONE+'app.cutin=true;')
        self.run_js("""
 await talk();await poll();const before=count('talk'),voice=async(level,n)=>{for(let i=0;i<n;i++){chunk(level);await flush()}};clock+=1000;server.hold.heard=[];await voice(0,3);await voice(.3,9);await voice(0,13);await voice(.3,8);
 server.hold.heard.splice(0).forEach(free=>free(ok({text:'嗯'})));await flush();assert.notStrictEqual(app.play.at,'播','还在说，别接着念');await voice(0,13);server.hold.heard.splice(0).forEach(free=>free(ok({text:'先不要发'})));await flush();
 assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').slice(before).map(p=>p[1].text),['嗯，先不要发']);""", before=PHONE+'app.cutin=true;')

        self.run_js("""
 server.reply={turn:'t',busy:false,spoken:'论文第三章写完了，格式也查过一遍，没有发现别的毛病。要我把钱包的改动发上线吗？'};await talk();await poll();const before=count('talk');app.text='好';server.heard={text:'好'};clock+=600;for(const [level,n] of [[0,3],[.3,9],[0,13]])for(let i=0;i<n;i++){chunk(level);await flush()}
 assert.strictEqual(count('talk'),before,'问题还没念到，「好」只是应声');assert.strictEqual(app.play.at,'播');""", before=PHONE+'app.cutin=true;')

    def test_locked_app_keeps_the_rest_for_later(self):
        """上了锁还没念完的留着，解锁后接着念；上着锁时不取，取了也念不了。"""
        store = "const keep=seed=>Object.assign(Object.create({getItem(k){return this[k]??null},setItem(k,v){this[k]=String(v)},removeItem(k){delete this[k]}}),seed);global.sessionStorage=keep({});"
        self.run_js("""
 server.reply.spoken='第一件。第二件。';await talk();await poll();assert.strictEqual(said.length,1);clock+=5000;window.__tnVoiceLock();await flush();assert.strictEqual(app.play.at,'关');await refresh();assert.strictEqual(said.length,1);
 clock+=1000;window.__tnEarBack();await flush();assert.deepStrictEqual(said.slice(1),['第二件。']);""", before=PHONE+store+'app.cutin=true;')
        self.run_js("""
 server.reply.spoken='第一件。第二件。';await talk();await poll();clock+=5000;window.__tnVoiceLock();await flush();clock+=120000;window.__tnEarBack();await flush();await refresh();assert.strictEqual(said.length,1,'过期了不念');
 window.__tnResign=true;document.hidden=true;await refresh();const given=JSON.parse(await window.__tnPocket());assert.ok(!given.passes['tower.voice.carry'],'换页、交给 App 时也不能又当成刚说的');""", before=PHONE+store+'global.localStorage=keep({});app.cutin=true;')

    def test_voice_is_tuned_by_voice(self):
        self.run_js("""
 const tts=()=>posts.filter(p=>p[0]==='tts').at(-1)[1],step=async(tune,full)=>{server.asked={spoken:'好，大声一点',tune,full};await say();await flush();ended();clock+=1000;await flush()};server.handled=true;
 await step({loud:25},'已经最大声了');assert.deepStrictEqual([tts().loud,tts().pace,tts().text],[25,undefined,'好，大声一点']);await step({loud:25},'已经最大声了');assert.strictEqual(tts().loud,50);
 await step({loud:25},'已经最大声了');assert.deepStrictEqual([tts().loud,tts().text],[50,'已经最大声了']);await step({pace:-15});assert.deepStrictEqual([tts().loud,tts().pace],[50,-15]);assert.strictEqual(ready.at(-1).loud,50,'预备时也要带上，不然白备');
 await step({});assert.deepStrictEqual([tts().loud,tts().pace],[undefined,undefined]);""")

    def test_pace_slider(self):
        """设置里拖语速：下一句就照这个念，关了页面还记着；嘴上说的和这里是同一个数。"""
        self.run_js("""
 const tts=()=>posts.filter(p=>p[0]==='tts').at(-1)[1],bar=els.pace;await refresh();assert.deepStrictEqual([Number(bar.value),els.paceNote.textContent,els.paceBack.disabled],[0,'正常',true]);
 bar.value='-20';bar.oninput();assert.deepStrictEqual([els.paceNote.textContent,els.paceBack.disabled,String(store['tower.voice.pace'])],['慢 20%',false,'-20']);
 server.handled=true;server.asked={spoken:'好，说快一点',tune:{pace:15}};await say();await flush();assert.strictEqual(tts().pace,-5);ended();await refresh();assert.deepStrictEqual([Number(bar.value),els.paceNote.textContent],[-5,'慢 5%']);
 bar.value='45';bar.oninput();assert.strictEqual(els.paceNote.textContent,'快 45%');els.paceBack.onclick();assert.deepStrictEqual([Number(bar.value),els.paceNote.textContent],[0,'正常']);
 clock+=1000;await say();await flush();""")

    def test_three_pieces_stay_in_order(self):
        self.run_js('''
 const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),burst=async()=>{for(let i=0;i<9;i++)chunk(.1);for(let i=0;i<13;i++){chunk(0);await flush()}};
 const free=text=>server.hold.heard.shift()(ok({text}));server.hold.heard=[];await talk();await burst();for(let i=0;i<9;i++)chunk(.1);for(let i=0;i<5;i++){chunk(0);await flush()}      // 第三段停了一下，还没断句
 assert.strictEqual(server.hold.heard.length,3);free('一');await flush();free('二');await flush();for(let i=0;i<8;i++){chunk(0);await flush()}free('三');await flush();assert.deepStrictEqual(sent(),['一，二，三']);''', before=PHONE)

    def test_trouble_with_one_piece(self):
        self.run_js('''
 const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),burst=async()=>{for(let i=0;i<9;i++)chunk(.1);for(let i=0;i<13;i++){chunk(0);await flush()}};
 const bad=()=>server.hold.heard.shift()({ok:false,json:async()=>({ok:false,error:'坏了'})}),free=text=>server.hold.heard.shift()(ok({text}));server.hold.heard=[];
 await talk();await burst();bad();await flush();server.hold.heard.pop()({ok:false,json:async()=>({ok:false,error:'坏了'})});await flush();free('第二段');await flush();assert.deepStrictEqual(sent(),['第二段']);await poll();ended();clock+=1000;await flush();await refresh();      // 前一段没认出来，后一段照发
 delete server.hold.heard;server.heard={text:'先帮我把那个',more:true};await talk();server.heard={ok:false,error:'坏了'};await talk();for(const t of timers.splice(0))if(t&&t[1]===2500)t[0]();await flush();
 assert.strictEqual(sent().length,1,'后半句没听清，残句不能自己发');assert.strictEqual(els.words.value,'先帮我把那个');assert.ok(els.draft.textContent.includes('后半句'));''', before=PHONE)

    def test_a_yes_is_sent_at_once(self):
        self.run_js('''
 server.m.pending={id:'a',name:'论文',text:'合并'};await refresh();server.hold.heard=[];server.handled=true;await talk();for(let i=0;i<5;i++)chunk(.1);await flush();
 server.hold.heard.shift()(ok({text:'确认'}));await flush();assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['确认']);''', before=PHONE)

    def test_noises_cannot_hold_it_forever(self):
        self.run_js('''
 const sent=()=>count('talk');server.heard={text:'你跟他',more:true};await say();server.heard={quiet:true};for(let i=0;i<6&&!sent();i++){clock+=2400;run(.1,400);run(0,1300);await flush();for(const t of timers.splice(0))if(t&&t[1]<=0)t[0]();await flush()}
 assert.strictEqual(sent(),1);''')

    def test_keeps_listening_while_recognizing(self):
        self.run_js('''
 const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),free=text=>server.hold.heard.splice(0,1).forEach(done=>done(ok({text})));server.hold.heard=[];
 await talk();assert.strictEqual(phase(),'recognizing');assert.strictEqual(app.open,1);for(let i=0;i<9;i++)chunk(.1);await flush();              // 刚断句又接着说
 free('我想说锁屏的时候。');await flush();assert.deepStrictEqual(sent(),[]);assert.ok(['hearing','listening'].includes(phase()),phase());
 for(let i=0;i<13;i++){chunk(0);await flush()}free('语音就停了');await flush();assert.deepStrictEqual(sent(),['我想说锁屏的时候。语音就停了']);await poll();ended();clock+=1000;await flush();await refresh();
 await talk();for(let i=0;i<9;i++)chunk(.1);for(let i=0;i<13;i++){chunk(0);await flush()}free('第一段');await flush();free('第二段');await flush();assert.deepStrictEqual(sent().slice(1),['第一段，第二段']);      // 前一段还没认完，后一段也说完了''', before=PHONE)

    def test_phone_unfinished_words_over_the_answer(self):
        self.run_js('''
 server.reply={turn:'t',busy:false,spoken:'论文在等你回话，图改好了，还有三件事要你定'};await talk();await poll();clock+=1000;const cut=async text=>{app.text=text;for(let i=0;i<9;i++)chunk(.1);for(let i=0;i<13;i++){chunk(0);await flush()}};
 server.heard={text:'先帮我把那个',more:true};await cut('先帮我把那个');assert.strictEqual(app.play.at,'停');assert.strictEqual(count('talk'),1);assert.strictEqual(phase(),'hearing');      // 等他说完，不接着念
 server.heard={text:'合并了吧'};await cut('合并了吧');const last=posts.filter(p=>p[0]==='talk').at(-1)[1];assert.strictEqual(last.text,'先帮我把那个，合并了吧');assert.ok(last.cut);''', before=PHONE+'app.cutin=true;')

    def test_phone_does_not_show_its_own_voice(self):
        self.run_js('''
 server.reply.spoken='论文在等你回话，小程序也在等你';await talk();await poll();clock+=2500;app.text='等你回话';for(let i=0;i<5;i++){clock+=100;chunk(.2);await flush()}
 assert.strictEqual(phase(),'speaking');assert.strictEqual(app.play.at,'播');assert.ok(!lines().some(line=>line.includes('live')),String(lines()));
 app.text='先别念了听我说';clock+=2000;for(let i=0;i<5;i++){clock+=100;chunk(.2);await flush()}assert.strictEqual(lines().at(-1),'me live:先别念了听我说');''', before=PHONE+'app.cutin=true;')

    CHAT = """const notes=()=>posts.filter(p=>p[0]==='note').map(p=>[p[1].what,p[1].why]),voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}},chat=async(text,n=9)=>{app.text=text;server.heard={text};await voice(.3,n);await voice(0,13)};
 server.reply={turn:'t',busy:false,spoken:'论文在等你挑标题，图改好了，还有三件事没做完，不急，晚上再说'};await talk();await poll();clock+=1000;const asked=count('talk');let stops=0;const post=window.webkit.messageHandlers.towerVoice.postMessage;window.webkit.messageHandlers.towerVoice.postMessage=body=>{if(body.op==='hold')stops++;return post(body)};
"""

    def test_reading_goes_on_until_it_is_really_the_user(self):
        """念着念着卡一下：响动、附和、它自己漏进来的声音都不能让它停，只有用户说话才停。"""
        self.run_js(self.CHAT+"""
 for(const text of ['','嗯','论文在等你挑标题','论文在等你调标题']){await chat(text);assert.strictEqual(stops,0,text);assert.strictEqual(app.play.at,'播',text);assert.strictEqual(phase(),'speaking');clock-=2200}
 assert.strictEqual(count('talk'),asked);assert.deepStrictEqual(notes(),[['kept','附和']],'一段里只记一次');
 await chat('先说第三件');assert.strictEqual(stops,1);assert.strictEqual(count('talk'),asked+1);assert.deepStrictEqual(notes().at(-1),['hold','用户说话']);""", before=PHONE+'app.cutin=true;')

    # 听写按录音里真有的字给：每个字 200 毫秒，音量里带着是第几个字；开头不到 lag 毫秒的还听不出来
    SPOKEN = """const talkBox=window.webkit.messageHandlers.towerVoice,plainPost=talkBox.postMessage;let words='',lag=0;const hearing=audio=>{const raw=Buffer.from(audio,'base64'),got=[];let loud=0;
 for(let at=0;at+640<=raw.length;at+=640){const level=raw.readInt16LE(at+2)/32767;if(level>.15){loud+=20;const i=Math.round((level-.2)/.01);if(got.at(-1)!==i)got.push(i)}}return loud<=lag?'':got.map(i=>words[i]??'').join('')};
 talkBox.postMessage=async body=>body.op==='recognize'?{text:hearing(body.audio)}:plainPost(body);
 const tick=async level=>{clock+=100;chunk(level);await flush()},speak=async(text,after=()=>{})=>{words=text;for(let i=0;i<text.length;i++)for(let k=0;k<2;k++){await tick(.2+i*.01);after(i*2+k+1)}for(let i=0;i<13;i++)await tick(0)};
 Object.defineProperty(server,'heard',{get:()=>({text:posts.filter(p=>p[0]==='heard').at(-1)?.[1].text||''}),set(){}});      // 电脑那头照单收下手机听写的字
 const heardText=()=>posts.filter(p=>p[0]==='talk').at(-1)[1].text,reads=async(spoken,at)=>{app.text='开始';server.heard={text:'开始'};server.reply={turn:'t',busy:false,spoken};talkBox.postMessage=async body=>body.op==='recognize'?{text:'开始'}:plainPost(body);await talk();await poll();talkBox.postMessage=async body=>body.op==='recognize'?{text:hearing(body.audio)}:plainPost(body);for(;at>4000;at-=4000){clock+=4000;await refresh()}clock+=at;await refresh()};
"""

    def test_first_words_of_a_cut_in_are_kept(self):
        """头一两个字正好它也在念：不能当成它的声音扔掉，剩下半句意思就反了。"""
        for reading, at, said in (('稿子还没定，先不急着发，等老王回话再说吧', 3000, '不要发给他'), ('这版还没做完，没做完的有三处，晚上再看', 4000, '没做完就别发'), ('要不要现在就发给他，还是等明天早上再说', 1000, '不要发'),
                                  ('要不要先合并到主线，然后把看板重启一下', 1000, '先不合并'), ('要不要现在就发给他，还是等明天早上再说', 1000, '不发了')):
            self.run_js(self.SPOKEN+f"""await reads('{reading}',{at});await speak('{said}');assert.strictEqual(heardText(),'{said}');""", before=PHONE+'app.cutin=true;')

    def test_talking_as_the_reading_ends(self):
        """快念完时用户就接话了：念完的那一下不能把他前半句弄丢；只是响动就照常收尾。"""
        for early in (1, 3, 5, 6):
            self.run_js(self.SPOKEN+f"""lag=400;await reads('都查完了，第三章没有问题，格式也对',9900-{early}*100);await speak('帮我发给老王说晚点到',n=>{{if(n==={early})window.__tnSaid()}});
 assert.strictEqual(heardText(),'帮我发给老王说晚点到');assert.strictEqual(phase(),'thinking');""", before=PHONE+'app.cutin=true;')
        self.run_js(self.SPOKEN+"""await reads('都查完了，第三章没有问题，格式也对',9300);await speak('先别发给他等我看',n=>{if(n===6){assert.strictEqual(app.play.at,'停');window.__tnSaid()}});assert.strictEqual(heardText(),'先别发给他等我看','已经停下来听了，念完的信号才到');""", before=PHONE+'app.cutin=true;')
        self.run_js(self.SPOKEN+"""lag=9999;await reads('都查完了，第三章没有问题，格式也对',9400);const asked=count('talk');for(let i=0;i<3;i++)await tick(.2);window.__tnSaid();assert.strictEqual(phase(),'hearing');for(let i=0;i<13;i++)await tick(0);
 assert.strictEqual(count('talk'),asked);clock+=1000;await refresh();assert.strictEqual(phase(),'listening');assert.strictEqual(app.open,1);""", before=PHONE+'app.cutin=true;')
        self.run_js(self.SPOKEN+"""await reads('都查完了，第三章没有问题，格式也对',9400);words='帮我';await tick(.2);await tick(.21);window.__tnSaid();assert.strictEqual(phase(),'hearing');await refresh();assert.strictEqual(phase(),'hearing');clock+=6000;await every();await flush();clock+=1000;await refresh();
 assert.strictEqual(phase(),'listening','来电话把声音掐了：不能一直等');""", before=PHONE+'app.cutin=true;')
        self.run_js(self.SPOKEN+"""await reads('都查完了，第三章没有问题，格式也对',4000);words='帮我';await tick(.2);await tick(.21);window.__tnSaid();assert.notStrictEqual(phase(),'hearing','念到一半被掐断：直接收');""", before=PHONE+'app.cutin=true;')

    def test_its_own_voice_misheard_at_first(self):
        """头一回把它自己的声音听岔了、停了下来：整句听清后对得上，接着念，不拿去当用户的话问。"""
        self.run_js(self.SPOKEN+"""const all='论文在等你挑标题，图改好了，还有三件事没做完，不急，晚上再说，看板那边也重启过了，没有别的事要你定';await reads(all,1000);const asked=count('talk'),from=Math.round(all.length/10);words=all.slice(from);
 const right=talkBox.postMessage;let wrong=0;talkBox.postMessage=async body=>{const got=await right(body);return body.op==='recognize'&&!wrong&&got.text.length>3?(wrong++,{text:'吻合灯泥条'}):got};
 for(let i=0;app.play.at==='播'&&i<20;i++)await tick(.2+(i/2|0)*.01);assert.strictEqual(app.play.at,'停');for(let i=0;i<13;i++)await tick(0);
 assert.strictEqual(wrong,1);assert.strictEqual(count('talk'),asked);assert.strictEqual(app.play.at,'播');""", before=PHONE+'app.cutin=true;')

    def test_short_answers_to_its_question_are_kept(self):
        """它念着问，用户只答一两个字、照着选项答：都算用户说的，不能没反应。"""
        ask = '第三章改完了，参考文献也对过一遍，附录没有动。要不要现在就发给他，还是等明天早上再说'
        for said, at in (('行', 3000), ('删', 3000), ('不要', 7000), ('不要', 8500)):
            self.run_js(self.SPOKEN+f"""lag=100;await reads('{ask}',{at});await speak('{said}');assert.strictEqual(heardText(),'{said}');""", before=PHONE+'app.cutin=true;')
        for said, early in (('等明天早上再说', 2), ('等明天早上再说', 6), ('明天早上再说吧', 6), ('明天早上吧', 6), ('现在发给他', 6)):
            self.run_js(self.SPOKEN+f"""await reads('{ask}',9900-{early}*100);await speak('{said}',n=>{{if(n==={early})window.__tnSaid()}});assert.strictEqual(heardText(),'{said}');""", before=PHONE+'app.cutin=true;')
        # 手机走电脑听写（先停再听，无 cutFrom）中途 5 字插嘴：不能误判成回声吞掉
        self.run_js(self.CHAT+"""server.heard={text:'图改好了吗'};await voice(.3,9);await voice(0,13);assert.strictEqual(posts.filter(p=>p[0]==='talk').at(-1)[1].text,'图改好了吗');""", before=PHONE+"app.cutin=true;app.dictation='old';")
        for quiet in (3, 6):      # 刚说完、还没等够停顿，它就念完了
            self.run_js(self.SPOKEN+f"""lag=300;await reads('{ask}',9400-{quiet}*100);words='可以';for(let i=0;i<4;i++)await tick(.2+(i>>1)*.01);for(let i=0;i<13;i++){{if(i==={quiet})window.__tnSaid();await tick(0)}}assert.strictEqual(heardText(),'可以');""", before=PHONE+'app.cutin=true;')

    # 屋里一直有响声；定时器到点才响，跟着假时钟走
    NOISY = """const due=async()=>{for(const [key,timer] of timers.entries())if(timer&&timer[1]!==400&&timer[1]<8500){timer.due??=clock+timer[1];if(clock>=timer.due){timers[key]=null;timer[0]();await flush()}}},step=async level=>{await tick(level);await due()};
 const talks=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),half=async()=>{let first=true;const right=talkBox.postMessage;talkBox.postMessage=async body=>body.op==='recognize'&&first?{text:'帮我把那个'}:right(body);
 Object.defineProperty(server,'heard',{get:()=>{const text=posts.filter(p=>p[0]==='heard').at(-1)?.[1].text||'';return {text,more:text==='帮我把那个'}},set(){}});for(let i=0;i<9;i++)await step(.2);for(let i=0;i<13;i++)await step(0);first=false};clock+=1000;
"""

    def test_noise_does_not_hold_everything_up(self):
        """屋里一直有响声：等下文的那半句到点照发，派出去的结果照念，页面不装作一直在听人说话。"""
        self.run_js(self.SPOKEN+self.NOISY+"""await half();for(let i=0;i<90;i++)await step(.15);assert.deepStrictEqual(talks(),['帮我把那个…']);""", before=PHONE)
        self.run_js(self.SPOKEN+self.NOISY+"""const noisy=async n=>{for(let i=0;i<n;i++){await step(.15);if(i%10===0)await refresh()}};await noisy(60);assert.strictEqual(phase(),'listening');
 server.m.news={ids:['a'],text:'论文做完了'};await noisy(20);assert.strictEqual(count('told'),1);""", before=PHONE)

    def test_talking_over_noise_is_not_cut(self):
        """一直有响声时用户开口：头几个字不丢，半句不抢着发，结果不插进来念。"""
        for noise in (12, 14, 20, 26):
            self.run_js(self.SPOKEN+self.NOISY+f"""await half();for(let i=0;i<{noise};i++)await step(.15);words='别发给老王';for(let i=0;i<10;i++)await step(.2+(i>>1)*.01);for(let i=0;i<30;i++)await step(0);assert.deepStrictEqual(talks(),['帮我把那个，别发给老王']);""", before=PHONE)
        for at in (2, 4, 6):
            self.run_js(self.SPOKEN+self.NOISY+f"""for(let i=0;i<60;i++)await step(.15);words='帮我看看那个报价';for(let i=0;i<16;i++){{await step(.2+(i>>1)*.01);if(i==={at}){{server.m.news={{ids:['a'],text:'论文做完了'}};await refresh();assert.strictEqual(count('told'),0)}}}}for(let i=0;i<30;i++)await step(0);assert.deepStrictEqual(talks(),['帮我看看那个报价']);""", before=PHONE)

    def test_its_own_voice_is_never_sent_as_the_user(self):
        """它自己的声音漏进来：刚开始念就听岔、或只漏进「要不要」的后两个字，都不能当成用户说的发出去。"""
        for nth in (2, 5):
            self.run_js(self.SPOKEN+f"""const all='论文在等你挑标题，图改好了，还有三件事没做完，不急，晚上再说，看板那边也重启过了';await reads(all,1000);const asked=count('talk');words=all.slice(Math.round(all.length/10));
 const right=talkBox.postMessage;let n=0;talkBox.postMessage=async body=>{{const got=await right(body);return body.op==='recognize'&&got.text&&++n==={nth}?{{text:'吻合灯泥条'}}:got}};
 for(let i=0;app.play.at==='播'&&i<30;i++)await tick(.2+Math.floor(i/10*all.length/10)*.01);assert.strictEqual(app.play.at,'停');for(let i=0;i<20;i++)await tick(0);assert.strictEqual(count('talk'),asked);assert.strictEqual(app.play.at,'播');""", before=PHONE+'app.cutin=true;')
        for ask, leak in (('这件事已经准备好了，要不要现在交给老王看一下呢', '不要'), ('附录有没有问题我还没看，晚点再跟你讲这件事', '没有'), ('改完以后是不是要重启，我晚点再查一下这件事', '不是')):
            self.run_js(self.SPOKEN+f"""lag=100;await reads('{ask}',{ask.index(leak)*round(10000/len(ask))+400});const asked=count('talk');words='{leak}';for(let i=0;i<4;i++)await tick(.2+(i>>1)*.01);for(let i=0;i<20;i++)await tick(0);assert.strictEqual(count('talk'),asked,'{leak}');assert.strictEqual(app.play.at,'播');""", before=PHONE+'app.cutin=true;')
        # 手机外放时把刚念完的短句听岔两三个字：不能停下来，也不能当成用户的话发出去
        for reading, leak in (('已发给个人总管', '一发点个总管'), ('已发给语音助手', '你发动语音助手')):
            self.run_js(self.SPOKEN+f"""app.len=1.6;lag=9999;await reads('{reading}',400);const asked=count('talk');words='{leak}';for(let i=0;i<11;i++)await tick(.2+Math.ceil((i+1)*words.length/11)*.01);window.__tnSaid();lag=0;for(let i=0;i<14;i++)await tick(0);assert.strictEqual(count('talk'),asked,'{leak}');""", before=PHONE+'app.cutin=true;')
        # 念到一半外放回声听岔两字：手机端也要认出是自己的声音，不自己打断自己
        self.run_js(self.SPOKEN+"""lag=100;await reads('已发给语音助手，等它做完我再告诉你',500);const asked=count('talk');words='你发动语音助手';for(let i=0;i<10;i++)await tick(.2+Math.ceil((i+1)*words.length/10)*.01);for(let i=0;i<14;i++)await tick(0);assert.strictEqual(app.play.at,'播');assert.strictEqual(count('talk'),asked);""", before=PHONE+'app.cutin=true;')

        # 「没超」听成「没抄」：带「没」也还是它自己念的；他改了意思的照样算他说的
        reading = '现在正好四个在跑，没超呀。你说的是谁在占着？'
        self.run_js(self.SPOKEN+f"""app.len=5;await reads('{reading}',800);const asked=count('talk');await speak('四个在跑没抄呀');assert.strictEqual(count('talk'),asked);assert.strictEqual(app.play.at,'播');""", before=PHONE+'app.cutin=true;')
        for said in ('四个在跑不对呀', '四个没在跑呀', '没超那就再开一个'):
            self.run_js(self.SPOKEN+f"""app.len=5;await reads('{reading}',800);await speak('{said}');assert.strictEqual(heardText(),'{said}');""", before=PHONE+'app.cutin=true;')

        for reading, said in (('旧的不删，新的先发，等你回来再看一眼就行', '旧的不要'), ('旧的不删，新的先发，等你回来再看一眼就行', '旧的不留新的先发'), ('三个在跑，别的都没动，等你回来再看一眼', '三个在跑别停'),
                              ('三个在跑，别的都没动，等你回来再看一眼', '别的都没停'), ('那个旧的我不建议删，还有两处在用着它', '那个旧的我不删')):
            self.run_js(self.SPOKEN+f"""app.len=6;await reads('{reading}',600);await speak('{said}');assert.ok(heardText().length>=4&&'{said}'.endsWith(heardText()),heardText());""", before=PHONE+'app.cutin=true;')

    # 说一长段再停下，屋里剩忽大忽小的响声（noise 是最响的那下）；手机从头听一遍要录音长度的 cost 倍。返回停下后多少毫秒发出去的，发出去的字
    LONG = SPOKEN+"""const queue=[],long=(n=>Array.from({length:n},(_,i)=>String.fromCharCode(0x4e00+i)).join(''));const quickPost=talkBox.postMessage;
 const stopAfter=async(size,noise,cost=.08)=>{talkBox.postMessage=async body=>{if(body.op!=='recognize')return quickPost(body);const until=clock+body.audio.length*.75/32*cost;while(clock<until)await new Promise(ok=>queue.push(ok));return quickPost(body)};
  const step=async level=>{for(const go of queue.splice(0))go();for(const [at,timer] of timers.entries())if(timer&&timer[1]!==400&&timer[1]<8000){timer.due??=clock+timer[1];if(clock>=timer.due){timers[at]=null;timer[0]();await flush()}}await tick(level)};words=long(size);clock+=1000;for(let i=0;i<20;i++)await step(noise/3);
  for(let i=0;i<size;i++)for(let k=0;k<2;k++)await step(.2+i*.01);assert.strictEqual(count('talk'),0,'还在说就发了');
  const from=clock;for(let i=0;i<200&&!count('talk');i++)await step([noise,noise/3,noise/2,noise/3,noise*.9][i%5]);return [clock-from,count('talk')&&heardText()]};
"""

    def test_long_sentence_ends_when_the_talking_stops(self):
        """说了一长段再停下，屋里有忽大忽小的响声：该发就发，不用再说两个字把它叫醒；一个字不丢。"""
        for size, noise, most in ((70, .02, 2000), (70, .06, 2000), (12, .05, 3200), (70, .14, 4000), (12, .14, 3500)):      # 后几种响声大得快赶上说话声，只能靠听没听出字
            self.run_js(self.LONG+f"""const [took,text]=await stopAfter({size},{noise});assert.strictEqual(text,long({size}));assert.ok(took<={most},'停下后 '+took+' 毫秒才发');const wraps=posts.filter(p=>p[0]==='note'&&p[1].what==='wrap').map(p=>p[1]);assert.strictEqual(!!wraps.length,{str(noise > .02).lower()},'真安静下来的不记，替他收尾的要记 '+JSON.stringify(wraps));""", before=PHONE)

    def test_finished_sentence_is_not_held_by_a_noise(self):
        """一句已经说完，听写途中屋里又响了一声：不是人话就照发；真是接着说的就等他说完，拼成一句。"""
        beep = '''const peeks=[],right=fetch;global.fetch=async(url,opts={})=>{if(opts.headers?.['X-Voice-Peek']){peeks.push(1);return ok({words:WORDS})}return right(url,opts)};
 const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),due=async ms=>{for(const [at,t] of [...timers.entries()])if(t&&t[1]===ms){timers[at]=null;await t[0]()}await flush()},peek=async()=>{await due(PEEK_MS);await due(0)};
 server.hold.transcribe=[];server.heard={text:'前一句'};run(0,300);run(.1,900);run(0,1300);await flush();run(.1,500);server.hold.transcribe[0](ok({text:'前一句'}));await flush();assert.deepStrictEqual(sent(),[],'可能还在说，先别急着发');delete server.hold.transcribe;'''
        self.run_js(beep.replace('WORDS', 'false').replace('PEEK_MS', '500')+'''await peek();assert.deepStrictEqual([peeks.length,sent()],[0,[]],'刚响了半秒，听不出有没有字，先不下结论');run(.1,1600);await peek();assert.ok(peeks.length>0);assert.deepStrictEqual(sent(),['前一句']);''')
        self.run_js(beep.replace('WORDS', 'false').replace('PEEK_MS', '500')+'''run(.1,1600);await due(500);const waiting=timers.filter(t=>t&&t[1]===0).length;assert.ok(waiting,'接着计时');''')
        self.run_js(beep.replace('{words:WORDS}', "{error:'坏了'}").replace('PEEK_MS', '500')+'''run(.1,1600);await due(500);assert.deepStrictEqual(sent(),[]);assert.strictEqual(timers.filter(t=>t&&t[1]===2000).length,1,'没听成，过会儿再听');''')
        # 先听出没字、紧接着那次没听成：隔两秒再试，不能零毫秒地转圈
        self.run_js(beep.replace('{words:WORDS}', "peeks.length>1&&peeks.length<4?{error:'坏了'}:{words:false}").replace('PEEK_MS', '500')+'''run(.1,1600);await due(500);for(let i=0;i<20;i++)await due(0);assert.strictEqual(peeks.length,2,'空转 '+peeks.length);assert.deepStrictEqual(sent(),[]);
 for(let i=0;i<4;i++){await due(2000);await due(0)}assert.deepStrictEqual(sent(),['前一句'],'好了就发');''')
        self.run_js(beep.replace('WORDS', 'true').replace('PEEK_MS', '500')+'''run(.1,1600);await peek();assert.ok(peeks.length>0);assert.deepStrictEqual(sent(),[]);server.heard={text:'后一句'};run(.1,500);run(0,1300);await flush();assert.deepStrictEqual(sent(),['前一句，后一句']);''')

    def test_changing_headphones_does_not_strand_the_sentence(self):
        """手上有一句等着发、正要听听那点响动是什么，这时换了耳机：话不能就此卡住。"""
        self.run_js("""server.echo=true;const voice=async(v,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(v);await flush()}},fire=async()=>{for(let r=0;r<6;r++){clock+=2600;for(const [at,t] of [...timers.entries()])if(t&&[0,500,2000,2500].includes(t[1])){timers[at]=null;await t[0]();await flush()}}};
 clock+=1000;await voice(0,3);app.hold=[];await voice(.1,9);await voice(0,13);await voice(.1,4);const held=app.hold.splice(0);app.hold=null;for(const go of held)go('帮我把那个发给老王');await flush();
 app.text='';window.__tnEarLost();await flush();await fire();await voice(0,20);await fire();assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['帮我把那个发给老王']);""", before=PHONE)

    def test_speaking_softer_is_not_the_end(self):
        """说着说着拿远了、声音轻了很多：听得出还在说就不能断开，一个字不丢；没人话了才收尾。"""
        for loud, soft in ((.5, .05), (.4, .04), (.5, .1)):
            self.run_js(f"""server.echo=true;const box=window.webkit.messageHandlers.towerVoice,plain=box.postMessage;box.postMessage=async body=>{{if(body.op!=='recognize')return plain(body);const raw=Buffer.from(body.audio,'base64');let a=0,b=0;for(let at=0;at+1<raw.length;at+=2){{const v=Math.abs(raw.readInt16LE(at))/32767;if(v>{loud/2})a++;else if(v>{soft/2})b++}}return {{text:'前'.repeat(Math.ceil(a/8000))+'后'.repeat(Math.ceil(b/8000))}}}};
 const voice=async(v,n)=>{{for(let i=0;i<n;i++){{clock+=100;chunk(v);await flush()}}}};clock+=1000;await voice(0,15);await voice({loud},30);await voice({soft},40);await voice(0,15);await flush();
 assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['前前前前前前后后后后后后后后']);""", before=PHONE)

    def test_abandoned_early_listening_does_not_queue_up(self):
        """长句里每停一下都会先送去听一次，接着说就作废，可手机照样会听完：手上还有一句没听完就不再送，免得最后整句排在后面等。"""
        self.run_js("""
 const all=[],plain=window.webkit.messageHandlers.towerVoice.postMessage;window.webkit.messageHandlers.towerVoice.postMessage=body=>body.model?new Promise(done=>all.push(done)):plain(body);
 const voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}};clock+=1000;await voice(0,3);
 for(let i=0;i<4;i++){for(let k=0;k<3;k++){app.text='第'+i+k+'截';await voice(.1,3)}await voice(0,6)}assert.strictEqual(all.length,1,'头一次还没听完，后面的不送');
 await voice(0,8);assert.strictEqual(all.length,2,'说完了整句一定要送');all[0]({text:'旧的半句'});all[1]({text:'整句'});await flush();assert.strictEqual(posts.filter(p=>p[0]==='heard').at(-1)[1].text,'整句');""", before=PHONE+"app.model='exact';")

    def test_two_words_misheard_are_not_enough_to_stop(self):
        """头两个字听岔了先不停，再听一下对上了就当没事：不卡那一下。"""
        self.run_js(self.CHAT+"""let nth=0;window.webkit.messageHandlers.towerVoice.postMessage=async body=>{if(body.op==='hold')stops++;return body.op==='recognize'?{text:nth++?'论文在等你挑标题':'吻合'}:plain0(body)};const plain0=post;server.heard={text:'论文在等你挑标题'};
 await voice(.3,8);await voice(0,13);assert.ok(nth>1);assert.strictEqual(stops,0);assert.strictEqual(app.play.at,'播');""", before=PHONE+'app.cutin=true;')

    def test_a_no_added_to_its_own_words_is_the_user(self):
        self.run_js(self.CHAT+"""server.reply={turn:'u',busy:false,spoken:'要不要先合并到主线，然后把看板重启一下'};await chat('换一个');await poll();clock+=2000;const before=count('talk');await chat('先不合并');assert.strictEqual(count('talk'),before+1);""", before=PHONE+'app.cutin=true;')

    def test_long_noise_does_not_pile_up(self):
        """念的时候屋里一直响：每次只听最近一小段，不越听越慢；用户一开口照样听得全。"""
        self.run_js(self.SPOKEN+"""await reads('论文在等你挑标题，图改好了，还有三件事没做完，不急，晚上再说',500);let longest=0;const kind=talkBox.postMessage;talkBox.postMessage=async body=>{if(body.op!=='recognize')return kind(body);longest=Math.max(longest,Buffer.from(body.audio,'base64').length/32000);return {text:hearing(body.audio)}};
 for(let i=0;i<60;i++)await tick(.1);assert.ok(longest<2.5,String(longest));assert.strictEqual(app.play.at,'播');await speak('帮我看看那个报价');assert.strictEqual(heardText(),'帮我看看那个报价');""", before=PHONE+'app.cutin=true;')

    def test_noise_does_not_eat_the_first_word(self):
        for wait in range(12, 26, 2):
            self.run_js(self.SPOKEN+f"""lag=300;clock+=1000;for(let i=0;i<{wait};i++)await tick(.1);await speak('帮我看看那个论文');assert.strictEqual(heardText(),'帮我看看那个论文');""", before=PHONE)

    def test_one_word_is_enough_to_stop_the_reading(self):
        self.run_js(self.CHAT+"""await chat('停',2);assert.strictEqual(stops,1);assert.strictEqual(posts.filter(p=>p[0]==='talk').at(-1)[1].text,'停');""", before=PHONE+'app.cutin=true;')

    def test_words_finished_before_the_check_came_back(self):
        """手机还在听写，这句已经说完了：听出来是用户说的就直接发，不能停在那里没人接。"""
        for text, sent in (('先说第三件', 1), ('嗯', 0)):
            self.run_js(self.CHAT+f"""
 const held=[];window.webkit.messageHandlers.towerVoice.postMessage=async body=>{{if(body.op==='recognize')await new Promise(ok=>held.push(ok));return post(body)}};
 await chat('{text}');assert.strictEqual(app.play.at,'播');for(let i=0;i<4;i++){{held.splice(0).forEach(free=>free());await flush()}}
 assert.strictEqual(count('talk'),asked+{sent});assert.strictEqual(app.play.at,'{'关' if sent else '播'}');""", before=PHONE+'app.cutin=true;')

    def test_stops_first_when_the_phone_cannot_write(self):
        self.run_js(self.CHAT+"""app.fail=true;await chat('先说第三件');assert.strictEqual(stops,1);assert.strictEqual(count('talk'),asked+1);assert.deepStrictEqual(notes().find(note=>note[0]==='hold'),['hold','手机没听成']);""", before=PHONE+'app.cutin=true;')

    def test_device_change_is_noted(self):
        self.run_js(self.CHAT+"""window.__tnHitch('设备变了');const note=posts.filter(p=>p[0]==='note').at(-1)[1];assert.deepStrictEqual(note,{what:'hitch',why:'设备变了',at:note.at});assert.ok(note.at>0);""", before=PHONE+'app.cutin=true;')

    def test_noisy_room_still_ends_the_sentence(self):
        """周围一直有响声，等不到安静：字不再变了就发；一个字都没有的响声不发。"""
        self.run_js("""
 const voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}};clock+=1000;
 for(const text of ['让','让论文','让论文继续']){app.text=text;await voice(.1,8)}assert.strictEqual(count('talk'),0,'还在说');
 server.heard={text:'让论文继续'};await voice(.1,16);assert.strictEqual(count('talk'),1);assert.strictEqual(posts.filter(p=>p[0]==='talk')[0][1].text,'让论文继续');""", before=PHONE)
        self.run_js("""
 app.text='';clock+=1000;for(let i=0;i<40;i++){clock+=100;chunk(.1);await flush()}assert.strictEqual(count('talk'),0);assert.strictEqual(count('heard'),0);assert.ok(['listening','hearing'].includes(phase()));""", before=PHONE)

    NAMED = """store['tower.voice.wake']='1';await refresh();clock+=1000;const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),wrote=()=>posts.filter(p=>p[0]==='heard').map(p=>p[1].text);
 server.echo=true;const voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}},chat=async(text,n=9)=>{app.text=text;await voice(.3,n);await voice(0,13)};
"""

    def test_rest_once_returns_to_live_and_preserves_mute(self):
        self.run_js(self.NAMED+"""
 server.handled=true;server.asked={restOnce:true,spoken:'已休眠'};await chat('小克，休眠');await flush();
 assert.strictEqual(phase(),'standby');assert.strictEqual(store['tower.voice.wake'],'once');
 server.m.news={ids:['new'],text:'进度'};await refresh();await flush();assert.strictEqual(count('told'),0);
 server.m.news=null;server.handled=false;await chat('旁边的人在聊天');assert.deepStrictEqual(sent(),['休眠']);assert.deepStrictEqual(wrote(),['休眠']);
 await chat('小客');clock+=20000;await refresh();assert.strictEqual(phase(),'listening');await chat('现在几点');assert.deepStrictEqual(sent(),['休眠','现在几点']);
 assert.strictEqual(store['tower.voice.outputMuted'],'1');""", before=PHONE+"store['tower.voice.outputMuted']='1';")

    def test_rest_once_short_phone_call(self):
        self.run_js(self.NAMED.replace("='1';", "='once';")+"""
 await chat('旁人',2);assert.strictEqual(phase(),'standby');assert.deepStrictEqual(wrote(),[]);
 await chat('小科',2);assert.strictEqual(phase(),'listening');assert.deepStrictEqual(sent(),[]);
 clock+=20000;await chat('现在几点');assert.deepStrictEqual(sent(),['现在几点']);""", before=PHONE)

    def test_rest_once_phone_call_over_background_noise(self):
        self.run_js(self.NAMED.replace("='1';", "='once';")+"""
 app.text='旁边在聊天';await voice(.12,25);assert.strictEqual(phase(),'standby');
 assert.deepStrictEqual(lines(),[]);assert.deepStrictEqual(wrote(),[]);assert.strictEqual(count('transcribe'),0);
 await voice(0,12);app.text='小科';await voice(.3,6);await voice(.09,23);
 assert.strictEqual(store['tower.voice.wake'],'');assert.deepStrictEqual(sent(),[]);assert.deepStrictEqual(wrote(),[]);""", before=PHONE)

    def test_rest_once_phone_call_over_quieter_noise(self):
        self.run_js(self.NAMED.replace("='1';", "='once';")+"""
 await voice(0,15);app.text='小科';await voice(.3,7);
 const original=window.webkit.messageHandlers.towerVoice.postMessage;
 window.webkit.messageHandlers.towerVoice.postMessage=async body=>body.op==='recognize'&&body.audio.length<50000?{text:''}:original(body);
 for(let i=0;i<17;i++)await voice(i%3?.012:.035,1);
 assert.strictEqual(store['tower.voice.wake'],'');assert.deepStrictEqual(sent(),[]);assert.deepStrictEqual(wrote(),[]);""", before=PHONE)

    def test_rests_when_the_front_says_people_are_talking(self):
        """前台说旁边一直有人说话：念一声，转成先叫小克。"""
        self.run_js("""
 server.reply={turn:'t',busy:false,restOnce:true,spoken:'我先歇着'};await say();await poll();await flush();
 assert.deepStrictEqual(said,['我先歇着']);assert.strictEqual(store['tower.voice.wake'],'once');ended();clock+=20000;await refresh();assert.strictEqual(phase(),'standby');""")

    def test_half_heard_name_waits_for_the_next_word(self):
        """先叫名字的方式：半句停在「小白」上先不响，后面是「菜」就不算叫；说完只有「小白」照样算。"""
        self.run_js(self.NAMED+"""
 app.text='小白';await voice(.3,9);assert.notStrictEqual(phase(),'hearing');app.text='小白菜多少钱';await voice(0,13);await flush();assert.deepStrictEqual(sent(),[]);
 clock+=2000;await refresh();app.text='小白，现在谁在等我';await voice(.3,9);assert.strictEqual(phase(),'hearing');await voice(0,13);await flush();assert.deepStrictEqual(sent(),['现在谁在等我']);
 await poll();ended();clock+=13000;await refresh();await chat('小白');assert.strictEqual(phase(),'listening');""", before=PHONE)

    def test_rest_once_desktop_waits_for_a_full_call(self):
        self.run_js("""
 const heads=[],real=global.fetch;global.fetch=(url,opts={})=>{if(url==='/voice/transcribe')heads.push(opts.headers['X-Voice-Wake']);return real(url,opts)};
 server.handled=true;server.asked={restOnce:true,spoken:'已休眠'};await say();await flush();assert.deepStrictEqual(said,[]);assert.strictEqual(phase(),'standby');
 assert.ok(els.wayNote.textContent.includes('恢复实时对话'));heads.length=0;server.handled=false;server.heard={ok:false,quiet:true};await say();assert.deepStrictEqual(heads,['1']);assert.strictEqual(count('talk'),1);
 server.heard={ok:false,quiet:true,hailed:true};await say();clock+=20000;await refresh();assert.strictEqual(phase(),'listening');
 heads.length=0;server.heard={text:'查看任务'};await say();assert.ok(heads.length&&heads.every(x=>!x));assert.strictEqual(count('talk'),2);""")

    def test_rest_and_mute_hold_even_if_he_stops_waiting(self):
        """说了休眠、静音，等的时候点球不等了：服务端已经答应，照办，不再播报。"""
        self.run_js("""
 server.hold.talk=[];await say();els.orb.onclick();await flush();assert.notStrictEqual(phase(),'thinking');server.m.news={ids:['n'],text:'进度'};
 server.hold.talk[0](ok({handled:true,restOnce:true,spoken:'已休眠'}));await flush();await refresh();await flush();
 assert.strictEqual(store['tower.voice.wake'],'once');assert.strictEqual(phase(),'standby');assert.deepStrictEqual(said,[]);assert.strictEqual(count('told'),0);""")
        self.run_js("""
 server.hold.talk=[];await say();els.orb.onclick();await flush();server.hold.talk[0](ok({handled:true,outputMuted:true,spoken:'助手已静音'}));await flush();
 assert.strictEqual(store['tower.voice.outputMuted'],'1');""")

    def test_late_rest_does_not_swallow_what_he_is_saying(self):
        """回执到时他正说着、正听写着新的一句：那句照发；只是响声才照办休眠。"""
        late = """const look=async()=>{for(const t of timers.splice(0)){if(t&&t[1]===200)t[0]();else if(t)timers.push(t)}await flush()};
 server.hold.talk=[];await say();els.orb.onclick();await flush();clock+=1000;const [talk]=server.hold.talk;delete server.hold.talk;server.hold.transcribe=[];run(.1,900);WHEN;const go=server.hold.transcribe;delete server.hold.transcribe;
 """
        rest = "talk(ok({handled:true,restOnce:true,spoken:'已休眠'}));await flush();await look();"
        for before in (True, False):
            flow = late.replace('WHEN', (rest if before else '')+'run(0,1300);await flush();'+('' if before else rest))
            self.run_js(flow+"for(const one of go)one(ok({text:'帮我看日报'}));await flush();await look();assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['你好','帮我看日报']);assert.notStrictEqual(store['tower.voice.wake'],'once');")
            self.run_js(flow+"for(const one of go)one(ok({ok:false,quiet:true}));await flush();await look();await look();assert.strictEqual(store['tower.voice.wake'],'once');")

    def test_rest_does_not_override_what_he_asked_afterwards(self):
        self.run_js("""
 server.hold.talk=[];await say();els.orb.onclick();await flush();clock+=1000;await say();assert.strictEqual(server.hold.talk.length,2);
 server.hold.talk[0](ok({handled:true,restOnce:true,spoken:'已休眠'}));await flush();assert.notStrictEqual(store['tower.voice.wake'],'once');assert.strictEqual(phase(),'thinking');""")

    def test_rest_once_beats_late_mode_reply(self):
        self.run_js('''
 server.hold.talk=[];await say();assert.strictEqual(phase(),'thinking');
 store['tower.voice.wake']='once';
 for(const fn of listeners)fn({key:'tower.voice.wake',newValue:'once'});
 server.hold.talk[0](ok({handled:true,spoken:'好，直接说',wake:false}));await flush();
 assert.strictEqual(store['tower.voice.wake'],'once');assert.strictEqual(phase(),'standby');
 assert.deepStrictEqual(said,[]);''',
                    before="const listeners=[];window.addEventListener=(key,fn)=>{if(key==='storage')listeners.push(fn)};")

    def test_rest_once_pending_cannot_bypass_wake(self):
        self.run_js(self.NAMED.replace("='1';", "='once';")+"""
 server.m.pending={id:'abc',prompt:'确认吗？'};await refresh();await chat('确认');assert.deepStrictEqual(sent(),[]);assert.deepStrictEqual(wrote(),[]);
 await chat('小客，现在谁在等我');assert.deepStrictEqual(sent(),['现在谁在等我']);assert.strictEqual(store['tower.voice.wake'],'');""", before=PHONE)

    def test_answers_only_when_called_by_name(self):
        """叫了才理：没叫的不发、不显示、不送出手机；叫了去掉「小克」照办；单叫一声后几秒内直接说。"""
        self.run_js(self.NAMED+"""
 assert.strictEqual(phase(),'standby');await chat('今天中午吃什么');assert.strictEqual(phase(),'standby');assert.deepStrictEqual([sent(),wrote(),lines()],[[],[],[]]);assert.strictEqual(calls('phase').at(-1).phase,'standby');assert.deepStrictEqual(calls('recognize').at(-1).names,['小克','小白','论文完善'],'名字也给手机听写当提示');
 app.text='小克，现在';await voice(.3,9);assert.strictEqual(phase(),'hearing','一叫就亮，不等说完');assert.deepStrictEqual(lines(),['me live:现在']);app.text='小克，现在谁在等我';await voice(0,13);
 assert.deepStrictEqual(wrote(),['现在谁在等我']);assert.deepStrictEqual(sent(),['现在谁在等我']);await poll();ended();clock+=1000;await refresh();assert.strictEqual(phase(),'listening','答完先留 12 秒续聊窗');
 clock+=12000;await refresh();assert.strictEqual(phase(),'standby','过了 12 秒回到先叫小克');
 await chat('他说晚点再来');assert.strictEqual(sent().length,1);await chat('小克');assert.strictEqual(sent().length,1);assert.strictEqual(phase(),'listening');await chat('打开论文');assert.deepStrictEqual(sent().slice(1),['打开论文']);
 await poll();ended();clock+=13000;await refresh();await chat('小克');clock+=9000;await chat('打开论文');assert.strictEqual(sent().length,2,'单叫一声过了八秒要重新叫');""", before=PHONE)

    def test_wake_mode_keeps_conversation_open_for_followup_and_confirm(self):
        """唤醒模式下，一轮对话内答完保留 12 秒免唤醒续聊窗，反问/确认保留 20 秒且播报中可直接答，静音时也生效。"""
        self.run_js(self.NAMED+"""
 // 1. 普通问答后 12 秒内可直接追问，不用再叫小克
 server.reply={turn:'t',busy:false,spoken:'进度正常'};
 await chat('小克，查一下进度');await poll();ended();clock+=5000;await refresh();
 assert.strictEqual(phase(),'listening','5 秒内仍在续聊窗');
 await chat('顺便发给会话A');assert.deepStrictEqual(sent().slice(-1),['顺便发给会话A'],'续聊窗内直接说不用再叫小克');
 // 2. 口头反问确认（无 pending 框）：播完 20 秒内可直接回复确认，超过 20 秒回 standby
 server.reply={turn:'t',busy:false,spoken:'要发给会话A吗，确认一下'};
 await poll();ended();clock+=15000;await refresh();
 assert.strictEqual(phase(),'listening','反问确认 15 秒仍在免唤醒窗');
 await chat('确认');assert.deepStrictEqual(sent().slice(-1),['确认'],'口头确认不用再叫小克');
 await poll();ended();clock+=21000;await refresh();
 assert.strictEqual(phase(),'standby','超时后自动结束本轮回到先叫小克');
 // 3. 关闭自动播报时，回答完同样打开免唤醒续聊窗
 els.auto.checked=false;
 server.reply={turn:'t',busy:false,spoken:'已查到两条记录'};
 await chat('小克，再查一下');await poll();clock+=2000;await refresh();
 assert.strictEqual(phase(),'listening','不播报时答完也保持续聊窗');
 await chat('第一条发出去');assert.deepStrictEqual(sent().slice(-1),['第一条发出去']);
 // 4. 开启放歌/通话守护期间，即使回复带问句也不开免唤醒窗（防歌词钻入）
 store['tower.voice.mediaGuard']='1';
 store['tower.voice.mediaAt']=String(clock);
 server.reply={turn:'t',busy:false,spoken:'要发给会话A吗？'};
 await poll();clock+=1000;await refresh();
 assert.strictEqual(phase(),'standby','放歌守护期间带问句也不误开免唤醒窗');
 delete store['tower.voice.mediaAt'];delete store['tower.voice.mediaGuard'];""", before=PHONE)
        # 5. 播报口头确认/反问期间可直接开口回答打断，不用等念完也不用再叫小克
        self.run_js(self.NAMED+"""
 server.reply={turn:'t',busy:false,spoken:'要发给会话A吗？确认一下'};
 await chat('小克，发给会话A说好了');await poll();clock+=1000;assert.strictEqual(phase(),'speaking');
 app.text='确认';await voice(.3,9);await voice(0,13);
 assert.deepStrictEqual(sent().slice(-1),['确认'],'念着确认时直接说确认就能打断并发送');""", before=PHONE+'app.cutin=true;')
        # 6. 合成中被新提问或暂让打断（play 返回 false）不误开续聊窗
        self.run_js(self.NAMED+"""
 server.hold.tts=[];server.reply={turn:'t',busy:false,spoken:'好的'};
 await chat('小克，查一下');await poll();
 server.m.active='other';await refresh();
 for(const go of server.hold.tts.splice(0))go({ok:false,status:409,headers:{get:()=>null}});
 await flush();server.m.active=null;els.orb.onclick();await flush();
 assert.strictEqual(phase(),'standby','合成被抢占打断后不误开续聊窗');""", before=PHONE)

    def test_the_name_comes_off_however_it_was_heard(self):
        """听成同音字、前面带「嗯」都要去掉名字；不用叫的时候只在后面有停顿时才当作在叫，正常的话不能剪掉半截。"""
        self.run_js(self.NAMED+"""
 const next=async()=>{await poll();ended();clock+=13000;await refresh()};
 for(const text of ['小可，现在谁在等我','嗯，小克，现在谁在等我','小克。现在谁在等我','晓客现在谁在等我']){await chat(text);assert.strictEqual(sent().at(-1),'现在谁在等我',text);assert.strictEqual(wrote().at(-1),'现在谁在等我',text);await next()}
 assert.strictEqual(sent().length,4);const again=async text=>{await chat('小克');await chat(text);const got=sent().at(-1);await next();return got};
 assert.strictEqual(await again('小可，确认'),'确认');assert.strictEqual(await again('嗯小克确认'),'确认');assert.strictEqual(await again('小课题做到哪了'),'小课题做到哪了');assert.strictEqual(await again('小客户那单呢'),'小客户那单呢');""", before=PHONE)

    def test_talking_freely_keeps_every_word(self):
        """直接说的方式和从前一样：带着「小克」两个字的话一个字都不能少。"""
        self.run_js("""server.echo=true;const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text);
 for(const text of ['小克隆一下这个仓库','小克。','小克，打开论文','小课题做到哪了']){app.text=text;await talk();assert.strictEqual(sent().at(-1),text);await poll();ended();clock+=1000;await refresh()}assert.strictEqual(sent().length,4);""", before=PHONE)
        self.run_js("""server.heard={text:'小克隆一下这个仓库'};await say();assert.strictEqual(posts.findLast(p=>p[0]==='talk')[1].text,'小克隆一下这个仓库');""")

    def test_going_on_right_after_the_name(self):
        """叫一声，没等认完就接着说：后面那句要发，不能丢，也不能留到下一句才一起发。"""
        self.run_js(self.NAMED+"""
 app.hold=[];await voice(.3,5);await voice(0,10);app.text='打开论文';await voice(.3,9);for(const go of app.hold.splice(0))go('小克');delete app.hold;await voice(0,13);
 assert.deepStrictEqual(sent(),['打开论文']);assert.deepStrictEqual(wrote(),['打开论文']);""", before=PHONE)
        self.run_js("""store['tower.voice.wake']='1';await refresh();const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text);server.hold.transcribe=[];const talked=async()=>{clock+=1000;run(0,300);run(.1,900);run(0,1300);await flush()};
 await talked();await talked();const held=server.hold.transcribe;delete server.hold.transcribe;server.heard={text:'打开论文'};for(const go of held.splice(0))go(ok({ok:false,quiet:true,hailed:true}));await flush();await flush();
 assert.deepStrictEqual(sent(),['打开论文'],'已经说完、排着队的那句也要发');""")

    def test_answering_just_before_it_finishes_asking(self):
        self.run_js(self.NAMED+"""
 server.reply={turn:'t',busy:false,spoken:'论文在等你，要不要现在选？'};await chat('小克，现在谁在等我');await poll();clock+=9000;assert.strictEqual(phase(),'speaking');
 app.text='现在选';await voice(.3,3);assert.strictEqual(phase(),'speaking','没叫名字，先不停');window.__tnSaid();await flush();await voice(.3,6);await voice(0,13);assert.deepStrictEqual(sent().slice(1),['现在选']);""", before=PHONE+'app.cutin=true;')

    def test_only_the_name_cuts_in_when_the_mac_writes(self):
        """手机里用电脑听写时，念着也只有「小克」能停：先不停，认出来叫了才停。"""
        self.run_js("""store['tower.voice.wake']='1';store['tower.voice.dictate']='mac';await refresh();clock+=1000;const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}};
 const none={ok:false,quiet:true,hailed:false};server.heard={text:'现在谁在等我'};server.reply={turn:'t',busy:false,spoken:'论文在等你挑标题，图改好了，还有三件事没做完，不急，晚上再说'};await voice(.3,9);await voice(0,13);await poll();clock+=1000;assert.strictEqual(phase(),'speaking');
 server.heard=none;for(let i=0;i<3;i++){await voice(.3,9);await voice(0,13);assert.strictEqual(phase(),'speaking');assert.strictEqual(calls('hold').length,0,'旁边聊天不停')}
 server.heard={text:'先说第三件'};await voice(.3,9);await voice(0,13);assert.strictEqual(sent().at(-1),'先说第三件');assert.strictEqual(sent().length,2);""", before=PHONE+'app.cutin=true;')

    def test_the_phone_fails_while_waiting_for_the_name(self):
        """手机没听成的那句照样交给电脑，不能悄悄丢了；没叫的由电脑那边拦下。"""
        self.run_js(self.NAMED+"""
 const heads=[],real=global.fetch;global.fetch=(url,opts={})=>{if(url==='/voice/transcribe')heads.push(opts.headers['X-Voice-Wake']);return real(url,opts)};
 app.fail=true;server.heard={ok:false,quiet:true,hailed:false};await chat('他说晚点再来');assert.ok(heads.length>0&&heads.every(x=>x==='1'));assert.strictEqual(sent().length,0);assert.strictEqual(phase(),'standby');
 app.dictation='old';window.__tnEarLost();await flush();clock+=1000;server.heard={text:'现在谁在等我'};await chat('小克，现在谁在等我');assert.deepStrictEqual(sent(),['现在谁在等我']);""", before=PHONE)

    def test_the_mac_answers_late(self):
        """电脑认得慢：认回来时已经念完了，叫过名字的照办；先叫一声、停一下再说的，后一句也算。"""
        start = """store['tower.voice.wake']='1';store['tower.voice.dictate']='mac';await refresh();clock+=1000;const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}};
 server.heard={text:'现在谁在等我'};server.reply={turn:'t',busy:false,spoken:'论文在等你挑标题，图改好了，还有三件事没做完，不急，晚上再说'};await voice(.3,9);await voice(0,13);await poll();clock+=1000;assert.strictEqual(phase(),'speaking');
 const none={ok:false,quiet:true,hailed:false},name={ok:false,quiet:true,hailed:true};server.hold.transcribe=[];const held=server.hold.transcribe,answer=async data=>{held.shift()(ok(data));for(let i=0;i<4;i++)await flush()};
"""
        late = PHONE+'app.cutin=true;'
        self.run_js(start+"""clock+=5000;await voice(.3,9);await voice(0,13);assert.strictEqual(held.length,1);window.__tnSaid();await flush();clock+=500;await refresh();assert.strictEqual(phase(),'listening');
 await answer({text:'先说第三件'});assert.deepStrictEqual(sent().slice(1),['先说第三件']);""", before=late)
        self.run_js(start+"""clock+=5000;await voice(.3,9);await voice(0,13);window.__tnSaid();await flush();clock+=500;await refresh();await answer(none);assert.strictEqual(sent().length,1);assert.strictEqual(phase(),'listening');clock+=13000;await refresh();assert.strictEqual(phase(),'standby');""", before=late)
        self.run_js(start+"""await voice(.3,4);await voice(0,13);await voice(.3,9);await voice(0,13);assert.strictEqual(held.length,1,'一句一句认');await answer(name);assert.strictEqual(held.length,1);await answer({text:'先说第三件'});
 assert.deepStrictEqual(sent().slice(1),['先说第三件']);""", before=late)
        self.run_js(start+"""await voice(.3,9);await voice(0,13);els.orb.onclick();await flush();await answer({text:'先说第三件'});assert.strictEqual(sent().length,1,'自己点停了的不算');""", before=late)

    def test_buttons_on_the_lock_screen_reach_the_page(self):
        self.run_js("""window.__tnPress(false);await flush();assert.strictEqual(phase(),'muted');window.__tnPress(false);await flush();assert.strictEqual(phase(),'listening');
 window.__tnPress(false,true);window.__tnPress(false,true);await flush();assert.strictEqual(phase(),'muted','补静音的不能又切回去');window.__tnPress(false);await flush();
 await talk();window.__tnPress(true);await flush();assert.strictEqual(phase(),'muted');assert.strictEqual(store['tower.voice.muted'],'1');const said=calls('play').length;await poll();assert.strictEqual(calls('play').length,said,'结束了就不念');""", before=PHONE)

    def test_only_the_name_cuts_in(self):
        """叫了才理时，念着说别的不打断，叫「小克」才停；它问完话，回答不用叫。"""
        self.run_js(self.NAMED+"""
 server.reply={turn:'t',busy:false,spoken:'论文在等你挑标题，图改好了，还有三件事没做完，不急，晚上再说'};await chat('小克，现在谁在等我');await poll();clock+=1000;assert.strictEqual(phase(),'speaking');
 await chat('这个菜不错你尝尝看');assert.strictEqual(app.play.at,'播');assert.strictEqual(phase(),'speaking');assert.strictEqual(sent().length,1);
 app.text='小白';await voice(.3,9);assert.strictEqual(app.play.at,'播','半句停在小白上先不停');await chat('小白菜多少钱一斤');assert.strictEqual(app.play.at,'播');assert.strictEqual(sent().length,1);
 await chat('小克，先说第三件');assert.strictEqual(sent().length,2);assert.strictEqual(sent()[1],'先说第三件');server.reply={turn:'t2',busy:false,spoken:'第三件是选标题，要不要现在选？'};await poll();clock+=9000;window.__tnSaid();await flush();clock+=500;
 assert.strictEqual(phase(),'listening');await chat('现在选');assert.strictEqual(sent()[2],'现在选');""", before=PHONE+'app.cutin=true;')

    def test_choosing_how_to_talk(self):
        """一句话或在设置里切；点一下圆钮等于叫它；等着人叫的十分钟不静音。"""
        self.run_js("""
 assert.strictEqual(phase(),'listening');server.handled=true;server.asked={spoken:'好，叫小克我才理',wake:true};await say();assert.strictEqual(store['tower.voice.wake'],'1');await flush();ended();clock+=1000;await refresh();assert.strictEqual(phase(),'standby');
 assert.strictEqual(els.wayName.attrs['aria-pressed'],'true');els.orb.onclick();await flush();assert.strictEqual(phase(),'listening');clock+=9000;await refresh();
 for(let i=0;i<80;i++){clock+=10000;await every?.();await flush()}assert.strictEqual(phase(),'standby','十分钟过了还在等');for(let i=0;i<300;i++){clock+=10000;await every?.();await flush()}assert.strictEqual(phase(),'muted','一小时没叫就静音');
 els.orb.onclick();await flush();els.wayFree.onclick();await flush();assert.strictEqual(phase(),'listening');assert.ok(!store['tower.voice.wake']);""")

    def test_the_mac_checks_the_name_too(self):
        """电脑听写的，没叫的由服务端拦下，不润色不记；只叫一声也认。"""
        self.run_js("""
 store['tower.voice.wake']='1';await refresh();const heads=[];const real=global.fetch;global.fetch=(url,opts={})=>{if(url==='/voice/transcribe')heads.push(opts.headers['X-Voice-Wake']);return real(url,opts)};
 server.heard={ok:false,quiet:true};await say();assert.strictEqual(count('talk'),0);assert.ok(heads.length&&heads.every(one=>one==='1'));assert.strictEqual(phase(),'standby');
 server.heard={ok:false,quiet:true,hailed:true};await say();assert.strictEqual(phase(),'listening');heads.length=0;server.heard={text:'打开论文'};await say();assert.ok(heads.length&&heads.every(one=>one===undefined));assert.strictEqual(count('talk'),1);""")

    def test_tells_the_app_where_the_button_is(self):
        self.run_js("""
 els.orb.getBoundingClientRect=()=>({left:330,top:672,width:44,height:44});await talk();const {x,y}=calls('phase').at(-1);assert.deepStrictEqual([x,y],[352,694]);
 els.orb.getBoundingClientRect=undefined;await poll();assert.ok(!('x' in calls('phase').at(-1)));""", before=PHONE)

    def test_phone_own_yes_does_not_count(self):
        self.run_js('''
 const cut=async text=>{app.text=server.heard.text=text;for(let i=0;i<4;i++)chunk(.2);for(let i=0;i<13;i++){chunk(0);await flush()}};
 server.reply={turn:'t',busy:false,spoken:'给论文发「合并到主线」，涉及合并，确认吗？'};await talk();await poll();const asked=count('talk');
 clock+=9500;await cut('确认');assert.strictEqual(count('talk'),asked);assert.strictEqual(app.play.at,'播');assert.ok(toast().includes('念完再说'));                       // 它自己念的「确认」不能算用户点头
 window.__tnSaid();await flush();clock+=1000;await refresh();app.text=server.heard.text='确认';await talk();assert.strictEqual(count('talk'),asked+1);       // 念完再说就算
 server.reply={turn:'u',busy:false,spoken:'先合并这个分支，还是先跑测试？'};await poll();clock+=5500;await cut('先合并这个分支');assert.strictEqual(count('talk'),asked+2);   // 用户照着选的长句不是回声''', before=PHONE+'app.cutin=true;')

    def test_phone_channel_closed_without_a_word(self):
        self.run_js('''
 app.mum=true;await talk();await poll();assert.strictEqual(phase(),'speaking');app.play.at='关';clock+=12000;await refresh();assert.strictEqual(phase(),'speaking');
 clock+=2000;server.m.active=undefined;await refresh();clock+=1000;await refresh();assert.strictEqual(phase(),'listening');''', before=PHONE+'app.cutin=true;')

    def test_phone_muted_before_it_starts(self):
        self.run_js('''
 let go;const post=window.webkit.messageHandlers.towerVoice.postMessage;window.webkit.messageHandlers.towerVoice.postMessage=async body=>{if(body.op==='play')await new Promise(ok=>go=ok);return post(body)};
 await talk();await poll();els.mute.onclick();await flush();assert.strictEqual(calls('phase').at(-1).talk,true);go();await flush();assert.strictEqual(app.play.at,'播');
 assert.ok(!els.hint.textContent.includes('直接说话'));window.__tnSaid();await flush();assert.strictEqual(phase(),'muted');''', before=PHONE+'app.cutin=true;')

    def test_phone_reading_off_keeps_the_channel_closed(self):
        self.run_js('''
 els.auto.checked=false;await talk();assert.strictEqual(phase(),'thinking');assert.strictEqual(calls('phase').at(-1).talk,false);''', before=PHONE+'app.cutin=true;')

    def test_phone_cut_in_but_not_understood(self):
        self.run_js('''
 const cut=async()=>{for(let i=0;i<4;i++)chunk(.1);for(let i=0;i<13;i++){chunk(0);await flush()}};
 await talk();await poll();clock+=1000;app.dictation='';app.fail=true;server.down=true;await cut();server.down=false;assert.strictEqual(app.play.at,'关');clock+=1000;await refresh();assert.strictEqual(phase(),'listening');   // 听写坏了：不能一直停着
 app.fail=false;app.dictation='old';window.__tnEarLost();await flush();await talk();await poll();clock+=1000;server.heard={text:'好像是',unsure:true};await cut();assert.strictEqual(els.words.value,'好像是');assert.strictEqual(app.play.at,'关');
 clock+=1000;await refresh();assert.strictEqual(phase(),'listening');''', before=PHONE+'app.cutin=true;')

    def test_phone_muted_while_it_speaks(self):
        self.run_js('''
 await talk();await poll();clock+=1000;els.mute.onclick();await flush();assert.strictEqual(phase(),'speaking');assert.strictEqual(calls('phase').at(-1).talk,true);      // 静音只是不听，正在念的念完
 for(let i=0;i<9;i++)chunk(.2);await flush();assert.strictEqual(app.play.at,'播');window.__tnSaid();await flush();assert.strictEqual(phase(),'muted');assert.strictEqual(calls('phase').at(-1).talk,false);''', before=PHONE+'app.cutin=true;')

    def test_phone_result_waits_while_cutting_in(self):
        self.run_js('''
 await talk();await poll();clock+=1000;for(let i=0;i<3;i++)chunk(.1);await flush();chunk(0);server.m.news={ids:['a'],text:'论文好了'};await refresh();
 assert.strictEqual(count('told'),0);assert.strictEqual(phase(),'hearing');''', before=PHONE+'app.cutin=true;')

    def test_phone_stop_word_just_stops(self):
        self.run_js('''
 await talk();await poll();clock+=1000;server.handled=true;server.asked={spoken:''};app.text=server.heard.text='停';const spoken=count('tts');for(let i=0;i<4;i++)chunk(.1);for(let i=0;i<13;i++){chunk(0);await flush()}
 assert.strictEqual(count('tts'),spoken);assert.strictEqual(app.play.at,'关');clock+=1000;await refresh();assert.strictEqual(phase(),'listening');assert.ok(!lines().some(l=>l==='bot:'));''', before=PHONE+'app.cutin=true;')

    def test_phone_cannot_be_cut_in(self):
        self.run_js('''
 await talk();await poll();assert.strictEqual(phase(),'speaking');assert.strictEqual(voices.length,1);assert.strictEqual(calls('phase').at(-1).talk,false);        // 旧 App：照旧用网页放
 ended();clock+=1000;await refresh();app.cutin=true;els.mute.onclick();await flush();assert.strictEqual(phase(),'muted');
 els.words.value='打字问';els.typed.onsubmit({preventDefault(){}});await flush();await poll();assert.strictEqual(phase(),'speaking');assert.strictEqual(calls('play').length,0);   // 静音着就不开麦克风
 ended();clock+=1000;els.mute.onclick();await flush();app.dumb=true;await talk();await poll();assert.strictEqual(calls('play').length,1);assert.strictEqual(phase(),'speaking');assert.ok(!voices.at(-1).paused);   // 那条通道开不了：换回网页放
 ''', before=PHONE)

    def test_notes_where_the_sound_comes_out(self):
        self.run_js('''
 const notes=()=>posts.filter(p=>p[0]==='note'&&p[1].what==='sound').map(p=>p[1].why),once=async()=>{await talk();await poll();window.__tnSaid();await flush()};
 await once();assert.deepStrictEqual(notes(),[]);                          // 旧 App 不说，就不记
 app.how='iPhone13_3_Speaker_48k_音量80';await once();await once();assert.deepStrictEqual(notes(),[app.how]);      // 没变不重复记
 app.how='iPhone13_3_BluetoothHFP_24k_音量80';await once();assert.strictEqual(notes().length,2);''', before=PHONE+'app.cutin=true;')

    WAVE = '''const draws=[];els.ball.style={setProperty(k,v){if(k==='--loud')draws.push(+v)}};
 const paintWave=()=>{const due=timers.filter(t=>t&&(t[1]===0||t[1]===60));timers=timers.map(t=>due.includes(t)?null:t);due.forEach(t=>t[0]());return {n:due.length,got:draws.splice(0).at(-1)}};'''

    def test_ball_follows_the_voice(self):
        self.run_js(self.WAVE+'''
 await refresh();for(let i=0;i<20;i++)chunk(.003);assert.strictEqual(paintWave().n,0);assert.strictEqual(phase(),'listening');      // 没人说话：一下都不画
 chunk(.02);const soft=paintWave().got;chunk(.1);const high=paintWave().got;
 assert.ok(soft>.1&&high>soft+.3,JSON.stringify([soft,high]));                 // 一出声就变大，越响越大
 const down=[];for(let i=0;i<6;i++){chunk(0);down.push(paintWave().got)}
 assert.ok(down[0]<high&&down[0]>down[1]);assert.strictEqual(down.filter(v=>v!==undefined).at(-1),0);      // 一停就收回来，不是一下弹回
 chunk(0);assert.strictEqual(paintWave().n,0);      // 收完不再画''', before=PHONE)

    def test_page_is_not_swapped_while_he_talks_or_waits(self):
        self.run_js('''
 let sheet=null;document.querySelector=()=>sheet;await refresh();run(0,1200);assert.strictEqual(window.__towerHold(),false,'闲着就能换新版');
 sheet={};assert.strictEqual(window.__towerHold(),true,'开着设置');sheet=null;
 run(.1,400);assert.strictEqual(window.__towerHold(),true,'正说着');run(0,1300);await flush();await flush();
 assert.strictEqual(phase(),'thinking');assert.strictEqual(window.__towerHold(),true,'正想着');''')
        self.run_js('''let sheet=null;document.querySelector=()=>sheet;await refresh();server.heard={text:'你跟他',more:true};await say();
 assert.strictEqual(phase(),'listening');assert.strictEqual(window.__towerHold(),true,'话说一半，等下文');''')

    def test_ball_moves_only_for_real_speech_while_thinking(self):
        self.run_js(self.WAVE+'''
 await refresh();run(0,1200);run(.1,300);assert.ok(paintWave().got>.5);
 timers=timers.filter(t=>t&&t[1]!==60);await say();assert.strictEqual(phase(),'thinking');paintWave();run(.1,120);run(0,1300);      // 在想：一下响声不跟着跳，真开口了才跳
 assert.strictEqual(paintWave().n,0);run(.1,500);assert.ok(paintWave().got>.5);assert.deepStrictEqual(draws,[]);''')

    STAGE = '''const on={};els.stage.classList={toggle(k,v){on[k]=v}};const stage=()=>[els.mine.textContent,els.answer.textContent,!!on.said,!!on.news];'''

    def test_stage_shows_only_the_current_exchange(self):
        self.run_js(self.STAGE+'''
 server.m.log=[{id:'a',role:'me',text:'头一句'},{id:'b',role:'bot',text:'头一答'},{id:'c',role:'me',text:'第二句'},{id:'d',role:'bot',text:'先答'},{id:'e',role:'bot',text:'再答'}];await refresh();
 assert.deepStrictEqual(stage(),['第二句','再答',true,false]);assert.strictEqual(lines().length,5);      // 旧话都在记录里
 server.m.log=[...server.m.log,{id:'f',role:'me',text:'旁人聊天',ignored:true}];await refresh();assert.deepStrictEqual(stage(),['第二句','再答',true,false]);
 server.hold.talk=[];server.heard={text:'第三句'};await say();assert.deepStrictEqual(stage(),['第三句','',false,false]);      // 又问一句：上一问一答让开
 server.m.log=[...server.m.log,{id:'g',role:'me',text:'第三句'},{id:'h',role:'bot',text:'第三答'},{id:'i',role:'news',text:'论文改好了'}];await refresh();
 assert.deepStrictEqual(stage(),['','论文改好了',true,true]);      // 派出去的结果不配上一句问话
 server.m={...server.m,pane_id:'w1:p9',log:[]};await refresh();assert.deepStrictEqual(stage(),['','',false,false]);''')

    def test_confirm_says_why_and_the_words_once(self):
        self.run_js('''
 server.m.log=[{id:'a',role:'me',text:'把代码合了'},{id:'b',role:'bot',text:'给论文发「合并」，涉及合并，确认吗？'}];server.m.pending={id:'p',name:'论文',text:'合并'};await refresh();
 assert.strictEqual(els.why.textContent,'涉及合并');assert.ok(els.answer.hidden&&els.mine.hidden);assert.ok(els.confirmText.textContent.includes('合并'));
 server.m.log=[...server.m.log,{id:'c',role:'me',text:'先说进度'},{id:'d',role:'bot',text:'写到第三章'}];await refresh();assert.ok(!els.answer.hidden&&!els.mine.hidden);assert.strictEqual(els.why.textContent,'涉及合并','中间问了别的，原因不变');
 els.gear.onclick();assert.ok(!els.panel.hidden);server.m.pending={id:'q',name:'论文',text:'删掉'};await refresh();assert.strictEqual(els.why.textContent,'这句要发吗？','换了一件，不能还写上一件的原因');assert.ok(els.panel.hidden,'要点头时面板让开');
 els.gear.onclick();await refresh();assert.ok(!els.panel.hidden,'同一件只让一次，还能再打开');
 server.m.pending=null;await refresh();assert.ok(els.confirm.hidden);''')

    def test_typing_box_comes_out_when_needed(self):
        self.run_js('''
 let focused=0;els.words.focus=()=>focused++;await refresh();assert.strictEqual(els.typed.hidden,true);
 els.type.onclick();assert.strictEqual(els.typed.hidden,false);assert.strictEqual(focused,1);assert.strictEqual(els.type.attrs['aria-expanded'],'true');
 await refresh();assert.strictEqual(els.typed.hidden,false);els.type.onclick();assert.strictEqual(els.typed.hidden,true);
 server.heard={text:'听不准的',unsure:true};await say();assert.strictEqual(els.typed.hidden,false);assert.strictEqual(els.words.value,'听不准的');assert.strictEqual(focused,1);      // 要核对：自己出来，不抢着弹键盘
 els.type.onclick();await refresh();assert.strictEqual(els.typed.hidden,true);      // 他收起来了，同一段不再弹
 server.m={...server.m,channel:'phone'};await refresh();assert.ok(els.typed.hidden&&els.type.hidden);''')

    def test_ball_opens_the_front(self):
        """关着的时候也是那颗球：点它和点「开始对话」一样，正在开时按钮让开，再点不重复开。"""
        self.run_js('''
 server.m={...server.m,running:false,pane_id:null};await refresh();assert.strictEqual(phase(),'off');assert.ok(!els.stage.hidden&&!els.orb.hidden&&!els.launch.hidden);
 let clicks=0;els.begin.click=()=>{clicks++;press('start',els.begin)};server.hold.start=[];els.orb.onclick();await flush();
 assert.strictEqual(phase(),'starting');assert.ok(els.begin.hidden&&!els.launch.hidden,'按钮让开，位置还占着');els.orb.onclick();await flush();assert.strictEqual(clicks,1);assert.strictEqual(count('start'),1);
 const start=server.hold.start;delete server.hold.start;start[0](ok());await flush();assert.strictEqual(phase(),'starting','开好了、状态还没读回来：不退回开始');assert.ok(els.begin.hidden);
 server.m={...server.m,running:true,pane_id:'w1:p1'};await refresh();assert.notStrictEqual(phase(),'starting');assert.ok(els.launch.hidden&&!els.ctl.hidden);
 server.m={...server.m,running:false,pane_id:null};await refresh();assert.strictEqual(phase(),'off','开好过就不算还在开');assert.ok(!els.begin.hidden);
 server.m.crashed=true;await refresh();assert.ok(els.notice.textContent.includes('意外退出'));els.notice.textContent='';await refresh();assert.strictEqual(els.notice.textContent,'','只说一次');''')

    def test_end_button_keeps_its_icon(self):
        self.run_js('''
 await refresh();assert.strictEqual(els.ctl.hidden,false);const word={textContent:'结束'};els.end.textContent='图标';els.end.lastElementChild=word;
 server.hold.stop=[];const closing=press('stop',els.end);await flush();assert.strictEqual(word.textContent,'正在关…');assert.strictEqual(els.end.textContent,'图标');
 server.m={...server.m,running:false,pane_id:null};server.hold.stop[0](ok());await closing;await flush();
 assert.strictEqual(word.textContent,'结束');assert.ok(els.ctl.hidden&&!els.stage.hidden&&!els.launch.hidden);assert.strictEqual(open,0);''')

    def test_phone_call_during_the_answer(self):
        self.run_js('''
 await talk();await poll();window.__tnSaid();app.error='NotReadableError';window.__tnEarLost?.();await flush();assert.notStrictEqual(phase(),'speaking');                    // 来电话，念的被掐断
 app.error='';window.__tnEarBack();clock+=1000;await refresh();assert.strictEqual(phase(),'listening');
 await talk();await poll();window.__tnVoiceLock();await flush();assert.strictEqual(app.play.at,'关');assert.strictEqual(phase(),'away');''', before=PHONE+'app.cutin=true;')

    def test_web_page_on_a_phone_points_to_the_app(self):
        self.run_js('''
 location.search='';assert.strictEqual(els.phase.textContent,'网页版用不了麦克风');assert.ok(els.hint.textContent.includes('Tower App'));
 els.orb.onclick();assert.strictEqual(location.href,'towermirror://open?path='+encodeURIComponent('/s?voice='+passcode(Math.floor(clock/6e4))));
 location.href='';els.begin.id='begin';for(const one of [els.begin,els.power]){location.href='';await press('start',one);assert.ok(location.href.startsWith('towermirror://'))}assert.strictEqual(count('start'),0);''',
                    before="window.isSecureContext=false;delete navigator.mediaDevices;navigator.userAgent='Mozilla/5.0 (iPhone)';navigator.maxTouchPoints=5;"+PASSCODE)

    def test_old_app_says_update(self):
        self.run_js('''
 assert.strictEqual(phase(),'denied');assert.ok(els.hint.textContent.includes('更新'));assert.strictEqual(els.dictate.hidden,true);''',
                    before="window.isSecureContext=false;delete navigator.mediaDevices;navigator.userAgent='x TowerApp/1.0';navigator.maxTouchPoints=5;")

    def test_browser_keeps_the_mac_dictation(self):
        self.run_js('''
 assert.strictEqual(els.dictate.hidden,true);await say();assert.ok(count('transcribe')>0);assert.strictEqual(count('heard'),0);assert.ok(ready.every(r=>!r.phone));
 await poll();assert.strictEqual(phase(),'speaking');assert.strictEqual(open,1);''')         # 电脑上照旧一直开着麦克风

    def test_recognizes_during_the_pause(self):
        self.run_js('''
 server.hold.transcribe=[];const heard=text=>server.hold.transcribe.at(-1)(ok({text}));
 clock+=1000;run(0,300);run(.1,900);run(0,700);await flush();assert.strictEqual(count('transcribe'),1);assert.strictEqual(phase(),'hearing');   // 停半秒就先识别
 heard('让论文');await flush();assert.strictEqual(count('talk'),0);                                    // 还没判定说完，不能发
 run(.1,600);run(0,700);await flush();assert.strictEqual(count('transcribe'),2);heard('让论文继续');
 run(0,600);await flush();assert.strictEqual(count('transcribe'),2);                                   // 判定说完时结果已经在手，不再传一遍
 assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['让论文继续']);
 await poll();ended();clock+=1000;run(0,300);run(.1,900);run(0,700);await flush();const talks=count('talk');   // 提前识别途中静音：作废
 els.mute.onclick();await flush();heard('旧话');await flush();assert.strictEqual(count('talk'),talks);
 els.mute.onclick();await flush();delete server.hold.transcribe;server.busy=1;await say();assert.strictEqual(count('talk'),talks+1);           // 提前那次没成，整段再识别一次''')

    def test_talking_on_to_the_limit_uses_whole_clip(self):
        self.run_js('''
 run(0,300);run(.1,900);run(0,500);assert.strictEqual(count('transcribe'),1);   // 停一下：先识别前半句
 run(.1,60000);await flush();assert.strictEqual(count('transcribe'),2);         // 接着一直说到上限：整段重来，不拿前半句充数
 run(0,1300);await flush();assert.strictEqual(count('talk'),1);                // 到上限还在说：等说完，两段一起发''')

    def test_where_the_computer_listens(self):
        self.run_js('''
 const on=()=>[els.hearWindows,els.hearMac].map(b=>b.attrs['aria-pressed']);assert.strictEqual(els.hear.hidden,true,'没配 Windows 就不出现');
 server.m.hear='windows';await refresh();assert.strictEqual(els.hear.hidden,false);assert.deepStrictEqual(on(),['true','false']);
 await els.hearMac.onclick();await flush();assert.deepStrictEqual(posts.at(-1),['hear',{where:'mac'}]);assert.deepStrictEqual(on(),['false','true']);assert.match(els.hearNote.textContent,/1 GB/);
 server.down=true;await els.hearWindows.onclick();await flush();assert.deepStrictEqual(on(),['false','true']);assert.strictEqual(toast(),'连不上');''')

    def test_opening_the_mic_wakes_windows_once(self):
        """交给 Windows 听的：开麦那一下叫醒它，之后每 5 秒的刷新不再叫，不然它永远闲不下来。"""
        self.run_js('''
 server.m.hear='windows';await refresh();ready.length=0;for(let i=0;i<5;i++)await refresh();assert.deepStrictEqual(ready,[]);
 els.mute.onclick();await flush();els.mute.onclick();await flush();assert.deepStrictEqual(ready,[{early:true}]);
 for(let i=0;i<5;i++)await refresh();assert.strictEqual(ready.length,1);
 server.m.hear='mac';await refresh();els.mute.onclick();await flush();els.mute.onclick();await flush();assert.strictEqual(ready.length,1,'这台电脑听的等开口再装');''')

    def test_tell_only_when_asked(self):
        self.run_js('''
 const on=()=>[els.tellSent,els.tellAsk].map(b=>b.attrs['aria-pressed']);assert.deepStrictEqual(on(),['true','false']);
 await els.tellAsk.onclick();await flush();assert.deepStrictEqual(posts.at(-1),['news',{tell:'ask'}]);assert.deepStrictEqual(on(),['false','true']);
 server.m.news={ids:['a'],text:'论文好了'};await refresh();await refresh();
 assert.strictEqual(count('told'),0);assert.deepStrictEqual(said,[]);assert.strictEqual(lines().filter(l=>l==='news:论文好了').length,1);   // 只显示文字，不出声、不领走
 await els.tellSent.onclick();await flush();assert.deepStrictEqual(on(),['true','false']);await refresh();assert.deepStrictEqual(said,['论文好了']);
 server.down=true;await els.tellAsk.onclick();await flush();assert.deepStrictEqual(on(),['true','false']);assert.strictEqual(toast(),'连不上');''')

    def test_choose_whose_results_are_told(self):
        self.run_js('''
 const on=()=>['tellAsk','tellSent','tellWait','tellAll'].filter(id=>els[id].attrs['aria-pressed']==='true').join();
 for(const [id,name] of [['tellWait','wait'],['tellAll','all']]){await els[id].onclick();await flush();assert.deepStrictEqual(posts.at(-1),['news',{tell:name}]);assert.strictEqual(on(),id);assert.ok(els.tellNote.textContent.includes('个人会话'))}
 server.m.scope='wait';await refresh();assert.strictEqual(on(),'tellWait','别的窗口改了也跟着变');''')

    def test_a_word_when_the_answer_takes_long(self):
        """过五秒还没答：说一句在干嘛，只说一次；答案到了等它说完再念。"""
        self.run_js('''
 server.reply={busy:true};await say();clock+=4000;await poll();assert.deepStrictEqual(said,[],'不到五秒不说');
 clock+=1200;server.reply={busy:true,step:'正在看「论文」的任务'};await poll();assert.deepStrictEqual(said,['稍等，我正在看论文的任务。']);assert.strictEqual(phase(),'thinking');
 await poll();server.reply={turn:'t',busy:false,spoken:'论文还剩两件'};await poll();assert.strictEqual(said.length,1,'话没说完不掐断');
 ended();await poll();assert.deepStrictEqual(said.slice(1),['论文还剩两件']);''')
        self.run_js('''
 server.reply={busy:true,step:'正在动电脑：关闭 微信'};await say();clock+=5200;await poll();ended();for(let i=0;i<5;i++)await poll();
 assert.deepStrictEqual(said,['稍等，我还在想。'],'一问只应一次，命令不念');''')

    def test_a_stuck_wait_word_never_holds_the_answer(self):
        self.run_js('''
 server.reply={busy:true};await say();clock+=5200;await poll();server.reply={turn:'t',busy:false,spoken:'论文好了'};clock+=5000;await poll();assert.strictEqual(said.length,1);
 clock+=1500;await poll();assert.deepStrictEqual(said.slice(1),['论文好了'],'那一声没报念完，也不能一直等');''')

    def test_offline_it_says_so_with_the_local_voice(self):
        self.run_js('''
 const real=fetch;let down=false;fetch=(url,init)=>down&&(url.includes('/voice/reply')||url.includes('/voice/tts'))?Promise.reject(new TypeError('连不上')):real(url,init);
 server.reply={busy:true};await say();down=true;clock+=5200;await poll();for(let i=0;i<4;i++)await flush();assert.strictEqual(aloud.length,1,'在线的念不了，用本机声音说一声');assert.strictEqual(phase(),'thinking');
 down=false;server.reply={turn:'t',busy:false,spoken:'论文好了'};aloud[0].onend();for(const t of timers.splice(0))if(t&&t[1]===2000)await t[0]();await flush();await poll();assert.deepStrictEqual(said.at(-1),'论文好了');''')

    def test_no_word_while_muted_reading_is_off(self):
        self.run_js('''els.auto.checked=false;server.reply={busy:true};await say();clock+=9000;await poll();assert.deepStrictEqual(said,[]);''')

    def test_asked_result_is_returned_when_not_spoken(self):
        self.run_js('''
 const back=()=>posts.filter(p=>p[0]==='told'&&p[1].back).map(p=>p[1].ids[0]);
 server.handled=true;server.asked={ids:['a'],spoken:'论文好了'};
 await say();assert.deepStrictEqual(said,['论文好了']);assert.deepStrictEqual(back(),[]);ended();clock+=1000;      // 念出来了
 server.hold.tts=[];await say();assert.strictEqual(said.length,2);els.words.value='先问别的';server.handled=false;els.typed.onsubmit({preventDefault(){}});await flush();
 assert.deepStrictEqual(back(),['a']);delete server.hold.tts;await poll();ended();clock+=1000;                    // 还没开口就被打断
 server.handled=true;server.asked.ids=['b'];server.refuse=true;await say();assert.deepStrictEqual(back(),['a','b']);server.refuse=false;''')

    def test_asked_result_is_returned_when_page_moved_on(self):
        self.run_js('''
 server.handled=true;server.asked={ids:['a'],spoken:'论文好了'};server.hold.talk=[];await say();
 els.words.value='先问别的';els.typed.onsubmit({preventDefault(){}});await flush();
 server.hold.talk[0](ok({handled:true,spoken:'论文好了',ids:['a']}));await flush();
 assert.deepStrictEqual(posts.filter(p=>p[0]==='told').map(p=>p[1]),[{ids:['a'],back:true}]);assert.deepStrictEqual(said,[]);''')

    def test_choosing_quiet_stops_what_is_coming(self):
        self.run_js('''
 const back=()=>posts.filter(p=>p[0]==='told'&&p[1].back).map(p=>p[1].ids[0]);
 server.hold.told=[];server.m.news={ids:['a'],text:'论文好了'};await refresh();
 await els.tellAsk.onclick();server.hold.told[0](ok({taken:true}));delete server.hold.told;await flush();
 assert.deepStrictEqual(said,[]);assert.deepStrictEqual(back(),['a']);                                          // 领取途中切走：不念，还回去
 server.m.news=null;await els.tellSent.onclick();await flush();server.hold.tts=[];server.m.news={ids:['b'],text:'图好了'};await refresh();assert.deepStrictEqual(said,['图好了']);
 await els.tellAsk.onclick();await flush();assert.deepStrictEqual(back(),['a','b']);''')

    def test_gets_ready_while_talking(self):
        self.run_js('''
 assert.strictEqual(primed,1);                  // 打开页面就备好播放，第一句不用等几秒
 run(0,300);assert.deepStrictEqual(ready,[]);run(.1,400);assert.deepStrictEqual(ready,[{voice:'xiaoyi'}]);   // 刚开口就备，只在开口、停顿和接着说时各说一次
 run(.1,2000);assert.strictEqual(ready.length,1);run(0,700);assert.strictEqual(ready.length,2);
 run(.1,2000);assert.strictEqual(ready.length,3);                       // 停顿后接着说：再报一次，识别进程才不会按空闲退出
 run(0,1300);await flush();assert.strictEqual(ready.length,4);
 await poll();ended();clock+=1000;els.auto.checked=false;ready.length=0;await say();assert.deepStrictEqual(ready,[{},{}]);
 await poll();els.words.value='进度';els.typed.onsubmit({preventDefault(){}});await flush();assert.deepStrictEqual(ready.at(-1),{typed:true});assert.deepStrictEqual(gazes.at(-1),[undefined,'/voice']);      // 顺带说正看着哪，听懂「这个会话」要用''')

    def test_own_voices_are_woken_early(self):
        """Windows 念的声音要半分钟以上才装好：语音一开、一选中就叫，别等要念了；晓伊顶着的时候说清楚，十分钟只提一次。"""
        self.run_js('''
 const woke=()=>ready.filter(one=>one.typed).map(one=>one.voice);assert.deepStrictEqual(woke(),['xiaohei']);await refresh();assert.strictEqual(woke().length,1);
 els.voice.value='shanxin';els.voice.onchange();await refresh();assert.deepStrictEqual(woke(),['xiaohei','shanxin']);assert.strictEqual(store['tower.voice.speaker'],'shanxin');
 els.voice.value='xiaoyi';els.voice.onchange();els.auto.checked=false;els.voice.value='xiaobai';els.voice.onchange();await refresh();assert.strictEqual(woke().length,2);els.auto.checked=true;   // 在线的不用叫，不播报的不占内存
 els.voice.selectedOptions=[{text:'小白',dataset:{}}];const once=async()=>{els.notice.textContent='';await els.sample.onclick();await flush();ended();return toast()};
 assert.strictEqual(await once(),'');server.standIn='1';assert.match(await once(),/^小白这会儿念不了，先由晓伊念$/);assert.strictEqual(await once(),'');
 clock+=6e5+1;assert.match(await once(),/小白/);els.voice.onchange();assert.match(await once(),/小白/);''', before="store['tower.voice.speaker']='xiaohei';")

    def test_own_voices_start_together_with_the_front(self):
        """叫醒前台要二十秒，Windows 装声音要半分钟：点「开始对话」就两边一起来，别等前台好了才开始装。"""
        self.run_js('''
 const woke=()=>ready.filter(one=>one.typed).map(one=>one.voice);els.voice.selectedOptions=[{text:'小黑',dataset:{}}];server.m.running=false;server.m.windows='off';await refresh();ready.length=0;
 server.hold.start=[];const starting=press('start',els.begin);await flush();assert.deepStrictEqual(woke(),['xiaohei']);assert.match(toast(),/^小黑正在 Windows 上启动/);
 server.m.running=true;server.m.windows='loading';server.hold.start[0](ok({}));delete server.hold.start;await starting;await refresh();assert.strictEqual(new Set(woke()).size,1);
 els.notice.textContent='';server.m.windows='ready';await refresh();assert.match(toast(),/^小黑好了/);
 ready.length=0;server.m.running=false;await refresh();els.phone.onclick();await press('start',els.begin);await flush();assert.deepStrictEqual(woke(),[]);''', before="store['tower.voice.speaker']='xiaohei';")      # 打电话用不着

    def test_own_voices_say_when_they_are_ready(self):
        self.run_js('''
 els.voice.selectedOptions=[{text:'小黑',dataset:{about:'小猫妖',hello:'我是小黑'}}];els.voice.value='xiaohei';const pick=()=>{els.notice.textContent='';els.voice.onchange();return toast()};
 server.m.windows='off';await refresh();assert.match(pick(),/^小黑正在 Windows 上启动，约半分钟，先由晓伊念$/);
 els.notice.textContent='';await refresh();assert.strictEqual(toast(),'');                                       // 刚叫的那几秒还没连上，不算连不上
 server.m.windows='loading';clock+=2e4;await refresh();assert.strictEqual(toast(),'');
 server.m.windows='ready';await refresh();assert.match(toast(),/^小黑好了，下一句就是它$/);els.notice.textContent='';await refresh();assert.strictEqual(toast(),'');      // 只说一次
 assert.strictEqual(pick(),'');                                                                                 // 本来就好着的不用说
 server.m.windows='off';await refresh();pick();clock+=2e4;await refresh();assert.match(toast(),/^连不上 Windows，小黑先由晓伊顶着$/);
 pick();els.voice.value='xiaoyi';els.voice.onchange();els.notice.textContent='';server.m.windows='ready';await refresh();assert.strictEqual(toast(),'');      // 又换走了就不提它
 els.voice.value='xiaohei';server.m.windows='loading';await refresh();server.standIn='1';await els.sample.onclick();await flush();assert.match(toast(),/^小黑还在启动，先由晓伊念$/);ended();
 assert.strictEqual(said.at(-1),'我是小黑');server.m.windows='ready';await refresh();assert.match(toast(),/好了/);''')

    def test_switches_voice_when_told(self):
        self.run_js('''
 server.handled=true;server.asked={spoken:'好，换成小黑了',voice:'xiaohei'};server.m.windows='ready';await refresh();await say();
 assert.strictEqual(els.voice.value,'xiaohei');assert.strictEqual(store['tower.voice.speaker'],'xiaohei');
 const last=posts.findLast(p=>p[0]==='tts')[1];assert.strictEqual(last.text,'好，换成小黑了');assert.strictEqual(last.voice,'xiaohei');''')

    def test_switches_voice_when_the_front_says_so(self):
        """说法规则没认出来、前台听懂了去换的：取回答时换好，用新的声音念这一句。"""
        self.run_js('''
 server.m.windows='ready';await refresh();server.reply={turn:'t',busy:true,spoken:null,voice:'xiaobai'};await say();await poll();assert.notStrictEqual(els.voice.value,'xiaobai');      // 还没答完先不换
 server.reply={turn:'t',busy:false,spoken:'你好呀，我是小白',voice:'xiaobai'};await poll();await flush();
 assert.strictEqual(els.voice.value,'xiaobai');assert.strictEqual(store['tower.voice.speaker'],'xiaobai');
 const last=posts.findLast(p=>p[0]==='tts')[1];assert.deepStrictEqual([last.text,last.voice],['你好呀，我是小白','xiaobai']);
 ended();clock+=20000;server.reply={turn:'t2',busy:true,spoken:null};await say();await poll();els.voice.value='shanxin';els.voice.onchange();      // 等的时候自己另选了：听他的
 server.reply={turn:'t2',busy:false,spoken:'换好了',voice:'xiaohei'};await poll();await flush();assert.strictEqual(els.voice.value,'shanxin');''')

    def test_front_changed_how_to_talk(self):
        self.run_js("""server.reply={turn:'t',busy:false,spoken:'好，叫小克我才理',wake:true};await say();await poll();await flush();assert.strictEqual(store['tower.voice.wake'],'1');
 ended();clock+=1000;await refresh();assert.strictEqual(phase(),'standby');""")
        self.run_js("server.reply={turn:'t',busy:false,spoken:'好，直接说就行',wake:false};await say();store['tower.voice.wake']='1';await poll();await flush();assert.strictEqual(store['tower.voice.wake'],'');")

    def test_missed_sentence_is_not_a_restart(self):
        self.run_js('''
 els.voice.selectedOptions=[{text:'小黑',dataset:{}}];els.voice.value='xiaohei';server.m.windows='ready';await refresh();server.standIn='1';
 await els.sample.onclick();await flush();assert.match(toast(),/^这句小黑没赶上，先由晓伊念$/);els.notice.textContent='';await refresh();assert.strictEqual(toast(),'');''')

    def test_settings_tell_who_is_speaking(self):
        self.run_js('''
 els.voice.selectedOptions=[{text:'小黑',dataset:{about:'小猫妖'}}];for(const fn of els.voice.listeners.change)fn();assert.strictEqual(els.voiceNote.textContent,'小猫妖');
 els.voice.selectedOptions=[{text:'小白',dataset:{about:'好朋友'}}];await refresh();assert.strictEqual(els.voiceNote.textContent,'好朋友');
 els.voice.value='xiaobai';await say();assert.strictEqual(posts.findLast(p=>p[0]==='talk')[1].voice,'xiaobai');''')

    def test_own_voices_are_left_alone_until_needed(self):
        self.run_js('''
 const woke=()=>ready.filter(one=>one.typed).length;await refresh();assert.strictEqual(woke(),0);       // 语音没开，只是翻翻页面
 els.voice.onchange();assert.strictEqual(woke(),1);await refresh();assert.strictEqual(woke(),1);          // 自己选的，好试听
 server.m.running=true;server.m.active='别的窗口';await refresh();await refresh();const before=woke();
 server.m.active=ME;await refresh();assert.strictEqual(woke(),before+1);await refresh();assert.strictEqual(woke(),before+1);''', before="store['tower.voice.speaker']='xiaohei';server.m.running=false;")

    def test_noise_is_silent(self):
        self.run_js('''
 server.heard={ok:false,quiet:true,error:'没有听清'};await say();
 assert.strictEqual(phase(),'listening');assert.strictEqual(count('talk'),0);assert.strictEqual(els.draft.textContent,'');assert.strictEqual(toast(),'');
 server.heard={ok:false,error:'识别不可用'};await say();assert.strictEqual(els.draft.textContent,'识别不可用');assert.strictEqual(phase(),'listening');''')

    def test_not_meant_for_it(self):
        self.run_js('''server.reply.spoken='。';await say();await poll();assert.deepStrictEqual(said,[]);assert.strictEqual(phase(),'listening');''')

    def test_uses_the_microphone_he_picked(self):
        """挑过哪支就用哪支；编号变了按名字找回；没插上先用系统的并说一声；插回来自己换过去；设置里在试时放开。"""
        world = """
 let all=[['a','蓝牙耳机'],['b','外置麦克风']],asked=[],change;const box=navigator.mediaDevices;
 box.enumerateDevices=async()=>all.map(([deviceId,label])=>({kind:'audioinput',deviceId,label}));box.addEventListener=(k,fn)=>{change=fn};
 box.getUserMedia=async({audio})=>{const id=audio.deviceId?.exact,one=id?all.find(o=>o[0]===id):all[0];asked.push(id||'系统');if(!one)throw Object.assign(Error('x'),{name:'OverconstrainedError'});
  opened++;open++;const track={label:one[1],stop(){open--}};mics.push(track);return {getTracks:()=>[track]}};
 const swap=async()=>{change();for(const t of timers.splice(0))if(t&&t[1]===500)await t[0]();await flush();await flush()},now=()=>JSON.parse(store['tower.voice.mics']).now;"""
        self.run_js("""
 assert.deepStrictEqual(asked,['系统']);assert.strictEqual(now(),'蓝牙耳机');assert.strictEqual(JSON.parse(store['tower.voice.mics']).all.length,2);assert.strictEqual(toast(),'');
 all.unshift(['c','新插的']);await swap();assert.strictEqual(now(),'新插的','没挑过的跟着系统');assert.strictEqual(open,1);assert.ok(toast().includes('新插的'));
 const n=opened;await swap();assert.strictEqual(opened,n,'没插没拔不重开');""", before=world)
        self.run_js("""
 assert.deepStrictEqual(asked,['b']);assert.strictEqual(now(),'外置麦克风');
 all.unshift(['c','新插的']);await swap();assert.deepStrictEqual(asked,['b'],'挑过的不被新插的抢走');
 all=all.filter(o=>o[0]!=='b');mics.at(-1).onended();await flush();await flush();assert.strictEqual(now(),'新插的');assert.ok(toast().includes('没找到「外置麦克风」'),toast());assert.strictEqual(phase(),'listening');
 all.push(['b2','外置麦克风']);await swap();assert.strictEqual(now(),'外置麦克风','插回来换过去，编号变了也认');assert.strictEqual(JSON.parse(store['tower.voice.mic']).id,'b2');assert.strictEqual(open,1);""",
                    before=world+"store['tower.voice.mic']=JSON.stringify({id:'b',name:'外置麦克风'});")
        self.run_js("""
 heldLine.onmessage({data:{testing:true}});await flush();assert.strictEqual(open,0,'在试就让开');assert.strictEqual(phase(),'away');await refresh();assert.strictEqual(open,0);
 store['tower.voice.mic']=JSON.stringify({id:'b',name:'外置麦克风'});heldLine.onmessage({data:{testing:false}});await flush();assert.strictEqual(now(),'外置麦克风');assert.strictEqual(open,1);
 const plain=box.getUserMedia;let grant;box.getUserMedia=want=>new Promise(done=>{grant=()=>{box.getUserMedia=plain;plain(want).then(done)}});store['tower.voice.mic']='';heldLine.onmessage({data:{testing:false}});await flush();store['tower.voice.mic']=JSON.stringify({id:'b',name:'外置麦克风'});heldLine.onmessage({data:{testing:false}});grant();await flush();assert.strictEqual(now(),'外置麦克风','正打开时换了一支，用新挑的');assert.strictEqual(open,1);
 heldLine.onmessage({data:{testing:true}});await flush();clock+=3000;await refresh();assert.strictEqual(open,1,'试到一半页面关了，过几秒自己接着听');""",
                    before=world+"let heldLine;{const Plain=BroadcastChannel;global.BroadcastChannel=window.BroadcastChannel=class extends Plain{constructor(name){super();if(name==='tower.voice.mic')heldLine=this}}}")

    def test_microphone_replugged(self):
        """拔掉再插回要自己接上：换的那一下没开成会再试；试了十秒不行才说，插回来马上重开；没报断开却没声了也重开。"""
        world = """
 let fail=0,all=[['b','外置麦克风'],['a','内置']],change;const box=navigator.mediaDevices,notes=()=>posts.filter(p=>p[0]==='note'&&p[1].what==='mic').map(p=>p[1].why);
 box.enumerateDevices=async()=>all.map(([deviceId,label])=>({kind:'audioinput',deviceId,label}));box.addEventListener=(k,fn)=>{change=fn};
 box.getUserMedia=async()=>{if(fail-->0)throw Object.assign(Error('x'),{name:'NotReadableError'});const one=all[0];opened++;open++;const track={label:one[1],muted:false,stop(){open--}};mics.push(track);return {getTracks:()=>[track]}};
 const due=async ms=>{for(const [i,t] of [...timers.entries()])if(t&&t[1]===ms){timers[i]=null;await t[0]()}await flush();await flush()},plug=async()=>{change();await due(500)},now=()=>JSON.parse(store['tower.voice.mics']).now;"""
        for name, scene in dict(
            没开成再试="""fail=2;all.shift();mics.at(-1).onended();await flush();assert.strictEqual(phase(),'opening');clock+=1000;await due(1000);clock+=1000;await due(1000);
 assert.strictEqual(phase(),'listening');assert.strictEqual(now(),'内置');assert.deepStrictEqual(notes(),['没打开NotReadableError','又打开了']);all.unshift(['b','外置麦克风']);await plug();assert.strictEqual(now(),'外置麦克风');assert.strictEqual(open,1);""",
            一直不行再插回="""fail=99;all.shift();mics.at(-1).onended();await flush();for(let i=0;i<10;i++){clock+=1000;await due(1000)}assert.strictEqual(phase(),'denied');const left=fail;clock+=1000;await due(1000);assert.strictEqual(fail,left,'说了没打开就不再空试');
 fail=1;all.unshift(['b','外置麦克风']);await plug();assert.strictEqual(phase(),'opening','插回那一下没成也接着试');clock+=1000;await due(1000);assert.strictEqual(phase(),'listening');assert.strictEqual(now(),'外置麦克风');assert.strictEqual(open,1);""",
            每次都要卡很久才报错="""fail=99;mics.at(-1).onended();await flush();for(let i=0;i<3;i++){clock+=5500;await due(1000)}assert.strictEqual(phase(),'denied');assert.deepStrictEqual(notes(),['没打开NotReadableError','试了十秒还没打开']);""",
            试着时静音再打开="""fail=99;mics.at(-1).onended();await flush();els.mute.onclick();clock+=60000;await due(1000);els.mute.onclick();await flush();assert.strictEqual(phase(),'opening','从头数十秒');""",
            正在听写不重开="""const n=opened;server.hold.transcribe=[];await say();assert.strictEqual(phase(),'recognizing');for(let i=0;i<4;i++)await due(2200);assert.strictEqual(opened,n);""",
            时好时坏越等越久="""const n=opened;for(let i=0;i<4;i++){const gap=2200*2**i;run(.1,60);await due(gap);await due(gap);await due(gap);assert.strictEqual(opened,n+i+1,"第"+i+"轮")}
 const far=2200*16;run(.1,60);for(let i=0;i<10;i++){await due(i?35200:far);run(.1,60)}await due(2200);await due(2200);assert.strictEqual(opened,n+4);await due(2200);assert.strictEqual(opened,n+5,"稳了一阵就恢复勤看");""",
            静音时插回不开="""fail=99;mics.at(-1).onended();await flush();els.mute.onclick();await flush();fail=0;await plug();await due(1000);assert.strictEqual(open,0);assert.strictEqual(phase(),'muted');""",
            插拔后全是零="""const n=opened;run(.1,100);await plug();await due(2200);run(0,200);await due(2200);run(0,200);await due(2200);assert.strictEqual(opened,n+1);assert.strictEqual(open,1);assert.deepStrictEqual(notes(),['插拔后没声重开']);run(.1,100);await due(4400);run(.1,100);await due(4400);assert.strictEqual(opened,n+1);""",
            系统标了没声="""const n=opened;mics.at(-1).muted=true;run(0,100);await due(2200);run(0,100);await due(2200);assert.strictEqual(opened,n+1);""",
            一段都不来="""const n=opened;await due(2200);await due(2200);assert.strictEqual(opened,n+1);await due(2200);assert.strictEqual(opened,n+1,'没用就越等越久');await due(4400);await due(4400);assert.strictEqual(opened,n+2);assert.strictEqual(open,1);""",
            平时安静不折腾="""const n=opened;for(let i=0;i<6;i++){run(0,100);clock+=2200;await due(2200)}assert.strictEqual(opened,n);assert.deepStrictEqual(notes(),['开着但一直没声'],'只记一笔');for(let i=0;i<3;i++){run(.1,60);await due(2200);for(let k=0;k<6;k++){run(0,100);await due(2200)}}assert.strictEqual(notes().length,1,'断断续续也只记一笔');""",
        ).items():
            with self.subTest(name):
                self.run_js(scene, before=world)
        self.run_js("""mic=async()=>{asks++;throw Object.assign(Error('x'),{name:'NotAllowedError'})};mics.at(-1).onended();await flush();assert.strictEqual(phase(),'denied');for(const t of timers)if(t&&t[1]===1000)await t[0]();assert.strictEqual(asks,1,'没权限不反复要');""", before='let asks=0;')

    def test_microphone_released(self):
        self.run_js('''
 assert.strictEqual(open,1);
 document.hidden=true;await refresh();assert.strictEqual(open,0);                 // 切走
 document.hidden=false;await refresh();assert.strictEqual(open,1);
 els.mute.onclick();await flush();assert.strictEqual(open,0);assert.strictEqual(phase(),'muted');assert.strictEqual(store['tower.voice.muted'],'1');
 els.orb.onclick();await flush();assert.strictEqual(open,1);assert.strictEqual(store['tower.voice.muted'],'0');
 mics.at(-1).onended();await flush();assert.strictEqual(open,1);                   // 麦克风被拔掉后自动重开
 // 还在等授权时就切走：拿到后立刻放开
 els.mute.onclick();await flush();let grant;const quick=mic;mic=()=>new Promise(done=>{grant=()=>quick().then(done)});
 els.mute.onclick();await flush();document.hidden=true;await refresh();grant();await flush();assert.strictEqual(open,0);
 mic=quick;document.hidden=false;await refresh();assert.strictEqual(open,1);
 server.hold.stop=[];const closing=press('stop');await flush();assert.strictEqual(open,0);   // 一点关闭就放开，不等关完
 server.m={...server.m,running:false,pane_id:null};server.hold.stop[0](ok());await closing;await flush();assert.strictEqual(phase(),'off');''')

    def test_idle_mutes_itself(self):
        self.run_js('''
 clock+=590000;await refresh();assert.strictEqual(open,1);
 clock+=20000;await refresh();assert.strictEqual(open,0);assert.strictEqual(phase(),'muted');assert.ok(toast().includes('自动静音'));
 assert.notStrictEqual(store['tower.voice.muted'],'1');            // 只是这次，不记成用户的选择
 document.hidden=true;await refresh();document.hidden=false;await refresh();assert.strictEqual(phase(),'listening');   // 回到页面接着听
 server.down=true;clock+=610000;every();await flush();assert.strictEqual(open,0);assert.strictEqual(phase(),'muted');   // 断网也照样到点静音''')

    def test_leaving_drops_what_was_said(self):
        self.run_js('''
 const leave=[()=>els.mute.onclick(),async()=>{document.hidden=true;await refresh()}],back=[()=>els.mute.onclick(),async()=>{document.hidden=false;await refresh()}];
 for(const i of [0,1]){
  run(0,300);run(.1,900);assert.strictEqual(phase(),'hearing');                    // 说到一半离开：残句作废
  await leave[i]();await flush();await back[i]();await flush();assert.strictEqual(phase(),'listening');
  run(0,1500);await flush();assert.strictEqual(count('transcribe'),0);
 }
 for(const i of [0,1]){
  server.hold.transcribe=[];const talks=count('talk');await say();assert.strictEqual(phase(),'recognizing');   // 正在听写时离开：结果不发
  await leave[i]();await flush();server.hold.transcribe.at(-1)(ok({text:'把分支合并'}));await flush();
  assert.strictEqual(count('talk'),talks);delete server.hold.transcribe;await back[i]();await flush();posts.length=0;
 }
 run(0,300);run(.1,900);mics.at(-1).onended();await flush();run(0,1500);await flush();assert.strictEqual(count('transcribe'),0);   // 麦克风中途断开也一样''')

    def test_only_one_window_listens(self):
        self.run_js('''
 assert.deepStrictEqual(posts[0],['ear',{page:ME}]);
 server.m.active='other';server.m.news={ids:['n'],text:'论文好了'};await refresh();
 assert.strictEqual(phase(),'elsewhere');assert.strictEqual(open,0);assert.strictEqual(count('told'),0);   // 念出来会被那边听进去
 server.m.news=null;server.m.active=null;await refresh();assert.strictEqual(phase(),'elsewhere');           // 那边关了也不自己打开麦克风
 server.m.active='other';els.orb.onclick();await flush();assert.strictEqual(server.m.active,ME);assert.strictEqual(phase(),'listening');
 server.m.active=null;posts.length=0;await refresh();assert.deepStrictEqual(posts,[['ear',{page:ME}]]);      // 服务重启后由正在听的这页重新登记
 server.locked=true;server.heard={ok:false,quiet:true,elsewhere:true};await say();                          // 刚被别的窗口接走，这句服务端不收
 assert.strictEqual(phase(),'elsewhere');assert.strictEqual(count('talk'),0);assert.strictEqual(open,0);
 server.locked=false;server.heard={text:'确认'};els.orb.onclick();await flush();server.stolen=true;await say();   // 听写完、发出前那一刻被接走
 assert.strictEqual(phase(),'elsewhere');assert.strictEqual(open,0);assert(!lines().some(line=>line.includes('确认')));''')

    def test_taken_over_midway(self):
        self.run_js('''
 assert.deepStrictEqual(casts,[ME]);const taken=()=>{server.m.active='other';line.onmessage({data:'other'})};
 const retake=async()=>{els.orb.onclick();await flush();assert.strictEqual(phase(),'listening');clock+=1000};
 line.onmessage({data:ME});assert.strictEqual(open,1);
 taken();assert.strictEqual(open,0);assert.strictEqual(phase(),'elsewhere');await retake();                       // 同一浏览器：当场放开，不等刷新
 server.hold.transcribe=[];await say();taken();server.hold.transcribe[0](ok({text:'旧指令'}));await flush();        // 听写途中
 assert.strictEqual(count('talk'),0);delete server.hold.transcribe;await retake();
 await say();assert.strictEqual(phase(),'thinking');taken();await poll();assert.deepStrictEqual(said,[]);           // 等回答途中：只显示不念
 await retake();await say();await poll();const one=voices.at(-1);assert.strictEqual(phase(),'speaking');taken();assert.ok(one.paused);   // 正在念
 await retake();const back=()=>posts.filter(p=>p[0]==='told'&&p[1].back).map(p=>p[1].ids[0]);
 server.hold.tts=[];server.m.news={ids:['a'],text:'论文好了'};await refresh();taken();await flush();assert.deepStrictEqual(back(),['a']);   // 合成途中：还回去
 const twice=()=>lines().filter(l=>l==='news:论文好了').length;assert.strictEqual(twice(),1);
 delete server.hold.tts;await retake();await refresh();assert.strictEqual(said.at(-1),'论文好了');assert.strictEqual(twice(),1);ended();clock+=1000;   // 再领到同一条：补念，不重复显示
 server.hold.m=[];const old={...server.m,active:ME,news:null};await refresh();taken();server.hold.m[0](ok(old));delete server.hold.m;await flush();
 assert.strictEqual(phase(),'elsewhere');assert.strictEqual(open,0);await retake();                             // 刷新途中被接管：迟到的旧状态不能重新开麦
 server.refuse=true;server.m.news={ids:['b'],text:'论文好了'};await refresh();                                      // 别的浏览器接管：合成时服务端拒绝
 assert.deepStrictEqual(back(),['a','b']);assert.strictEqual(phase(),'elsewhere');assert.strictEqual(open,0);assert.deepStrictEqual(aloud,[]);''')

    def test_waits_for_other_window_to_stop_talking(self):
        self.run_js('''
 server.wait=4;server.m.active='other';await refresh();els.orb.onclick();await flush();frame(0);
 assert.strictEqual(phase(),'opening');await say();assert.strictEqual(count('transcribe'),0);     // 那边还在念，先不听
 els.sample.onclick();await flush();ended();clock+=500;await say();assert.strictEqual(count('transcribe'),0);   // 中间试听一句，也不提前开始听
 clock+=4000;await say();assert.strictEqual(count('transcribe'),1);''')

    def test_mute_follows_other_tab(self):
        self.run_js('''
 document.hidden=true;await refresh();store['tower.voice.muted']='1';document.hidden=false;await refresh();
 assert.strictEqual(open,0);assert.strictEqual(phase(),'muted');
 // 两个窗口都看得见：那边静音后，在这边打字提问会接管，但不开麦
 els.orb.onclick();await flush();server.m.active='other';await refresh();store['tower.voice.muted']='1';
 els.words.value='进度';els.typed.onsubmit({preventDefault(){}});await flush();await poll();ended();
 assert.strictEqual(server.m.active,ME);assert.strictEqual(open,0);assert.strictEqual(phase(),'muted');''')

    def test_unsure_words_wait_for_enter(self):
        self.run_js('''
 server.heard={text:'谢谢观看',unsure:true};await say();
 assert.strictEqual(count('talk'),0);assert.strictEqual(els.words.value,'谢谢观看');assert.ok(els.draft.textContent.includes('回车'));
 server.heard={text:'进度',unsure:true};await say();assert.strictEqual(els.words.value,'进度');
 els.words.value='我自己打的';await say();assert.strictEqual(els.words.value,'我自己打的');''')

    def test_permission_states(self):
        self.run_js('''
 assert.strictEqual(phase(),'denied');assert.ok(els.hint.textContent.includes('未获得麦克风权限'));assert.strictEqual(els.mute.hidden,true);assert.strictEqual(opened,0);
 await refresh();assert.strictEqual(phase(),'denied');
 mic=allowed;els.orb.onclick();await flush();assert.strictEqual(phase(),'listening');''',
                    before="const allowed=mic;mic=async()=>{throw {name:'NotAllowedError'}};")
        self.run_js('''
 assert.strictEqual(phase(),'gesture');server.m.news={ids:['n'],text:'论文好了'};await refresh();assert.strictEqual(count('told'),0);
 soundState='running';for(const fn of docs.pointerdown)fn();await flush();run(0,60);assert.strictEqual(phase(),'listening');''',
                    before="soundState='suspended';")

    def test_interrupt_and_cancel(self):
        self.run_js('''
 server.hold.transcribe=[];await say();assert.strictEqual(phase(),'recognizing');
 els.orb.onclick();await flush();assert.strictEqual(phase(),'listening');          // 听错了：发出去之前能取消
 server.hold.transcribe.at(-1)(ok({text:'迟到'}));await flush();assert.strictEqual(count('talk'),0);
 delete server.hold.transcribe;await say();await poll();assert.strictEqual(phase(),'speaking');
 els.orb.onclick();await flush();assert.strictEqual(phase(),'listening');
 els.words.value=' 打字问 ';els.typed.onsubmit({preventDefault(){}});await flush();assert.strictEqual(posts.findLast(p=>p[0]==='talk')[1].text,'打字问');assert.strictEqual(els.words.value,'');''')

    def test_channel_switch_and_start(self):
        self.run_js('''
 els.mute.onclick();server.m={...server.m,running:false,pane_id:null};await refresh();assert.strictEqual(els.launch.hidden,false);assert.strictEqual(open,0);
 server.m={...server.m,running:true,pane_id:'w1:p2'};await press('start',els.begin);await flush();
 assert.deepStrictEqual(posts.findLast(p=>p[0]==='start'),['start',{channel:'web'}]);assert.strictEqual(phase(),'muted');   // 自己点过静音，重开也不偷偷打开
 els.orb.onclick();await flush();assert.strictEqual(phase(),'listening');
 posts.length=0;server.m={...server.m,channel:'phone',pane_id:'w1:p3'};await els.phone.onclick();await flush();
 assert.deepStrictEqual(posts,[['stop',{}],['start',{channel:'phone'}]]);
 assert.strictEqual(phase(),'phone');assert.strictEqual(open,0);assert.strictEqual(els.phoneDock.hidden,false);assert.strictEqual(els.orb.hidden,false,'换成电话也还是那颗球');''')

    def test_confirm_card(self):
        self.run_js('''
 server.m.pending={id:'p1',name:'B',text:'<b>部署</b>'};await refresh();
 assert.strictEqual(els.confirm.hidden,false);assert.ok(els.confirmText.textContent.includes('<b>部署</b>'));
 server.m.pending=null;await els.accept.onclick();await flush();
 assert.deepStrictEqual(posts.at(-1),['confirm',{id:'p1',accept:true}]);assert.ok(els.confirm.hidden);
 server.handled=true;server.heard={text:'确认'};await say();                       // 亲口确认：不进前台，页面自己补两行
 assert.deepStrictEqual(lines(),['bot:已发给论文','me:确认','bot:已发给论文']);assert.strictEqual(said.at(-1),'已发给论文');''')

    def test_log(self):
        self.run_js('''
 server.m.log=[{id:'a',role:'bot',text:'请讲'}];await refresh();
 server.heard={text:'进度'};server.hold.talk=[];await say();assert.deepStrictEqual(lines(),['bot:请讲','me:进度']);   // 一识别完就显示
 server.m.log=[...server.m.log,{id:'b',role:'me',text:'进度'},{id:'c',role:'bot',text:'都好'}];await refresh();
 assert.deepStrictEqual(lines(),['bot:请讲','me:进度','bot:都好']);                                                  // 不重复
 server.m.log=[...server.m.log,{id:'d',role:'me',text:'旁人聊天',ignored:true}];await refresh();
 assert.strictEqual(lines().at(-1),'me ignored:旁人聊天');
 server.m={...server.m,pane_id:'w1:p9',log:[]};await refresh();assert.deepStrictEqual(lines(),[]);''')

    def test_output_mute_preserves_pending_question_on_navigation(self):
        self.run_js('''
 await say();const pending=JSON.parse(sess['tower.voice.carry']);assert.ok(pending.ask);
 for(const fn of listeners.storage)fn({key:'tower.voice.outputMuted',newValue:'1'});
 for(const fn of listeners.pagehide)fn();
 assert.strictEqual(JSON.parse(sess['tower.voice.carry']).ask,pending.ask);''',
                    before="const listeners={storage:[],pagehide:[]};window.addEventListener=(key,fn)=>listeners[key]?.push(fn);const sess={};global.sessionStorage={getItem:k=>sess[k]??null,setItem:(k,v)=>{sess[k]=v},removeItem:k=>{delete sess[k]}};")

    def test_output_mute_interrupts_playback_and_pending_audio(self):
        self.run_js('''
 await say();await poll();const current=voices.at(-1);assert.ok(!current.paused);
 const change=value=>listeners.forEach(handle=>handle({key:'tower.voice.outputMuted',newValue:value}));
 change('1');await flush();assert.ok(current.paused);assert.strictEqual(phase(),'listening');
 change('0');server.hold.tts=[];await say();await poll();assert.strictEqual(server.hold.tts.length,1);
 change('1');await flush();assert.strictEqual(phase(),'listening');assert.deepStrictEqual(aloud,[]);
 assert.strictEqual(voices.at(-1),current);assert.strictEqual(open,1);''',
                    before="const listeners=[];window.addEventListener=(key,fn)=>{if(key==='storage')listeners.push(fn)};")

    def test_output_mute_keeps_listening_and_shows_news(self):
        self.run_js('''
 server.handled=true;server.asked={outputMuted:true,spoken:'已静音'};await say();await flush();
 assert.strictEqual(phase(),'listening');assert.deepStrictEqual(said,[]);assert.ok(els.auto.checked);
 assert.strictEqual(lines().at(-1),'bot:已静音');assert.strictEqual(store['tower.voice.outputMuted'],'1');
 server.m.news={ids:['quiet'],text:'图改好了'};await refresh();await flush();
 assert.strictEqual(lines().at(-1),'news:图改好了');assert.deepStrictEqual(said,[]);assert.strictEqual(count('told'),1);
 server.m.news=null;clock+=1000;server.asked={outputMuted:false,spoken:'恢复播报'};await say();await flush();
 assert.deepStrictEqual(said,['恢复播报']);assert.strictEqual(count('talk'),2);''')

    def test_news(self):
        self.run_js('''
 const news=id=>{server.m.news={ids:[id],text:'论文完善：图改好了'}},back=()=>posts.filter(p=>p[0]==='told'&&p[1].back).map(p=>p[1].ids[0]);
 run(0,300);run(.1,400);assert.strictEqual(phase(),'hearing');news('n0');await refresh();assert.strictEqual(count('told'),0);   // 用户正在说，不插话
 run(0,1300);await flush();server.m.news=null;await poll();ended();clock+=1000;said.length=0;
 news('n1');await refresh();assert.deepStrictEqual(said,['论文完善：图改好了']);assert.strictEqual(lines().at(-1),'news:论文完善：图改好了');
 await refresh();assert.strictEqual(said.length,1);                                 // 还在念，不叠
 voices.at(-1).paused=true;await refresh();assert.strictEqual(said.length,2);       // 被系统打断没收尾，也不能一直占着
 ended();clock+=1000;server.gone=true;await refresh();assert.strictEqual(said.length,2);server.gone=false;   // 别的页面领走了
 // 领取途中用户开口、点关闭、关闭成功但状态没刷新：不念，原样还回去
 server.hold.told=[];const give=async()=>{server.hold.told.pop()(ok({taken:true}));await flush()};
 news('n2');await refresh();run(0,300);run(.1,400);await give();assert.deepStrictEqual(back(),['n2']);
 server.heard={ok:false,quiet:true};run(0,1300);await flush();
 news('n3');await refresh();server.hold.stop=[];const closing=press('stop');await flush();await give();assert.deepStrictEqual(back(),['n2','n3']);
 server.hold.m=[];server.hold.stop[0](ok());await closing;await flush();
 server.m={...server.m,running:false,pane_id:null,news:null};server.hold.m[0](ok(server.m));delete server.hold.m;delete server.hold.stop;await flush();
 assert.strictEqual(said.length,2);
 // 还在合成就被用户问话打断：没念出声，还回去；用户自己叫停则算念过
 delete server.hold.told;server.m={...server.m,running:true,pane_id:'w1:p5'};server.hold.tts=[];
 news('n4');await refresh();assert.strictEqual(phase(),'speaking');els.words.value='先问个别的';els.typed.onsubmit({preventDefault(){}});await flush();
 assert.deepStrictEqual(back(),['n2','n3','n4']);server.reply.spoken='。';server.m.news=null;await poll();clock+=1000;
 news('n5');await refresh();els.orb.onclick();await flush();assert.strictEqual(back().length,3);
 // 领取途中点了叫停：领到也不开口
 server.hold.told=[];const made=said.length;news('n6');await refresh();els.auto.checked=false;els.auto.onchange();assert.strictEqual(store['tower.voice.auto'],'0');els.auto.checked=true;els.auto.onchange();await give();
 assert.strictEqual(said.length,made);assert.strictEqual(back().length,3);delete server.hold.told;delete server.hold.tts;
 // 领取或合成途中切走：没念出声就还回去
 delete server.hold.tts;for(const step of ['told','tts']){
  server.hold[step]=[];const id='h'+step,before=said.length;news(id);await refresh();document.hidden=true;await refresh();
  if(step==='told')await give();await flush();assert.strictEqual(back().at(-1),id);if(step==='told')assert.strictEqual(said.length,before);
  delete server.hold[step];server.m.news=null;document.hidden=false;await refresh();
 }
 // 不自动播报的页面只显示、不领取，同一条只显示一次
 els.auto.checked=false;const told=count('told'),shown=lines().length;news('n7');await refresh();await refresh();
 assert.strictEqual(count('told'),told);assert.strictEqual(lines().length,shown+1);els.auto.checked=true;
 // 合成失败、本机也没有声音：还回去，之后只显示不再领，换了声音再试
 server.dumb=true;const synth=window.speechSynthesis;window.speechSynthesis=undefined;
 news('n8');await refresh();assert.strictEqual(back().at(-1),'n8');const tried=said.length;await refresh();assert.strictEqual(said.length,tried);
 window.speechSynthesis=synth;server.dumb=false;els.voice.onchange();await refresh();assert.strictEqual(said.length,tried+1);''')


    def test_settings_close_from_outside(self):
        self.run_js('''
 let focused=0;els.gear.focus=()=>focused++;els.panel.hidden=els.past.hidden=true;
 const click=path=>{for(const fn of docs.click||[])fn({composedPath:()=>path})},key=name=>{for(const fn of docs.keydown||[])fn({key:name})},shut=()=>[els.panel.hidden,els.gear.attrs['aria-expanded']];
 const open=()=>{els.gear.onclick();click([els.gear,main]);assert.deepStrictEqual(shut(),[false,'true'])};      // 打开的这一下自己不算点外面
 open();click([els.wayName,els.panel,main]);assert.deepStrictEqual(shut(),[false,'true']);                         // 点里面的选项不收
 click([els.log,main]);assert.deepStrictEqual(shut(),[true,'false']);
 open();els.shut.onclick();assert.deepStrictEqual(shut(),[true,'false']);
 open();key('a');assert.deepStrictEqual(shut(),[false,'true']);key('Escape');assert.deepStrictEqual(shut(),[true,'false']);assert.strictEqual(focused,1);
 key('Escape');assert.strictEqual(focused,1);
 open();els.gear.onclick();assert.deepStrictEqual(shut(),[true,'false']);
 open();els.history.onclick();click([{id:'history'},main]);assert.deepStrictEqual([...shut(),els.past.hidden],[true,'false',false]);      // 一次只开一个
 els.shutPast.onclick();assert.strictEqual(els.past.hidden,true);''')


    def test_style_of_each_voice(self):
        self.run_js('''
 server.styles=[{voice:'xiaohei',name:'小黑',text:'我改的',plain:'自带的'},{voice:'xiaoyi',name:'晓伊',text:'',plain:''}];
 const chip={};for(const name of ['xiaohei','xiaoyi'])chip[name]=Object.assign(makeEl(name+'Chip'),{dataset:{voice:name},closest(){return this}});
 els.styleNames.children=[chip.xiaohei,chip.xiaoyi];els.styleNames.querySelectorAll=()=>els.styleNames.children;
 const pick=name=>els.styleNames.onclick({target:chip[name]}),type=text=>{els.styleText.value=text;els.styleText.oninput()},acts=()=>[els.styleSave.disabled,els.styleDrop.hidden,els.stylePlain.hidden];
 const click=path=>{for(const fn of docs.click||[])fn({composedPath:()=>path})},key=name=>{for(const fn of docs.keydown||[])fn({key:name})};
 els.panel.hidden=els.past.hidden=els.styles.hidden=true;els.voice.value='xiaohei';els.gear.onclick();
 server.down=true;await els.style.onclick();assert.ok(/没读到/.test(els.styleText.placeholder));assert.strictEqual(els.styleText.disabled,true);server.down=false;els.styleBack.onclick();
 const reading=els.style.onclick();click([els.style,els.panel,main]);assert.deepStrictEqual([els.styles.hidden,els.panel.hidden,els.styleText.disabled],[false,true,true]);
 await reading;assert.deepStrictEqual([els.styleText.value,els.styleText.disabled,...acts()],['我改的',false,true,true,false]);assert.strictEqual(chip.xiaohei.attrs['aria-pressed'],'true');
 type('我改的 ');assert.deepStrictEqual(acts(),[true,true,false]);                       // 只多个空格不算改
 type('再改');assert.deepStrictEqual(acts(),[false,false,false]);
 pick('xiaoyi');assert.deepStrictEqual([els.styleText.value,...acts()],['',true,true,true]);      // 自带没写、也没改过
 pick('xiaohei');assert.strictEqual(els.styleText.value,'再改');                           // 没存的换回来还在
 els.styleBack.onclick();click([els.styleBack,els.styles,main]);assert.deepStrictEqual([els.styles.hidden,els.panel.hidden],[true,false]);      // 返回设置，不当成点外面
 await els.style.onclick();assert.strictEqual(els.styleText.value,'再改');
 server.full=true;await els.styleSave.onclick();assert.strictEqual(toast(),'没存下');assert.deepStrictEqual([els.styleText.value,els.styleSave.disabled],['再改',false]);server.full=false;
 await els.styleSave.onclick();assert.deepStrictEqual(posts.at(-1),['style',{voice:'xiaohei',text:'再改'}]);assert.ok(/下一句/.test(toast()));assert.deepStrictEqual(acts(),[true,true,false]);
 els.stylePlain.onclick();assert.deepStrictEqual([els.styleText.value,...acts()],['自带的',false,false,true]);      // 恢复原样先填进框里，存了才算
 els.styleDrop.onclick();assert.deepStrictEqual([els.styleText.value,...acts()],['再改',true,true,false]);
 type('长'.repeat(1001));assert.strictEqual(els.styleSave.disabled,true);assert.ok(/1001/.test(els.styleNote.textContent));
 const n=posts.length;await els.styleSave.onclick();assert.strictEqual(posts.length,n);els.styleDrop.onclick();
 pick('xiaoyi');type('话少');const slow=server.hold.style=[],saving=els.styleSave.onclick();await flush();assert.deepStrictEqual([els.styleDrop.disabled,els.stylePlain.disabled],[true,true]);pick('xiaohei');slow[0](ok({text:'话少'}));await saving;delete server.hold.style;      // 存的时候换去看别人：不串
 assert.strictEqual(els.styleText.value,'再改');assert.ok(/晓伊/.test(toast()));pick('xiaoyi');assert.deepStrictEqual([els.styleText.value,...acts()],['话少',true,true,false]);
 for(const fn of docs.keydown)fn({key:'Escape',isComposing:true});assert.strictEqual(els.styles.hidden,false);      // 输入法选字时按 Esc 不退出
 assert.strictEqual(els.styleDrop.disabled,false);els.style.focus=()=>{};key('Escape');assert.deepStrictEqual([els.styles.hidden,els.panel.hidden],[true,false]);
 server.down=true;await els.style.onclick();assert.strictEqual(els.styleText.disabled,false);assert.strictEqual(toast(),'连不上');''')


    def test_what_waits_for_a_yes(self):
        self.run_js('''
 server.m.pending={id:'a',name:'微信',text:'点「发送」',mac:true};await refresh();assert.deepStrictEqual([els.confirm.hidden,els.why.textContent,els.confirmText.textContent,els.accept.textContent],[false,'要点这个吗？','在微信里点「发送」','确认点击']);
 server.m.pending={id:'b',name:'论文',text:'部署'};await refresh();assert.deepStrictEqual([els.confirmText.textContent,els.accept.textContent],['发给 论文：部署','确认发送']);
 server.m.pending=null;await refresh();assert.ok(els.confirm.hidden);''')

    def test_rules_in_the_settings(self):
        self.run_js('''
 server.rules=[{name:'README',title:'语音规则总览',about:'一句话怎么走',html:'<p>总览</p>'},{name:'mac',title:'电脑命令',about:'只有这些写法',html:'<p>关闭</p>'}];
 const key=name=>{for(const fn of docs.keydown||[])fn({key:name})},pick=name=>els.ruleList.onclick({target:{closest:()=>({dataset:{rule:name}})}}),at=()=>[els.ruleBook.hidden,els.ruleList.hidden,els.ruleText.hidden,els.panel.hidden];
 for(const name of ['panel','past','styles','ruleBook'])els[name].hidden=true;els.ruleText.focus=els.rules.focus=()=>{};els.gear.onclick();
 server.down=true;await els.rules.onclick();assert.ok(/没读到/.test(els.ruleNote.textContent));server.down=false;
 await els.rules.onclick();assert.deepStrictEqual(at(),[false,false,true,true]);assert.deepStrictEqual(els.ruleList.children.map(one=>[one.dataset.rule,one.children[0].textContent,one.children[1].textContent]),[['README','语音规则总览','一句话怎么走'],['mac','电脑命令','只有这些写法']]);
 pick('mac');assert.deepStrictEqual(at(),[false,true,false,true]);assert.deepStrictEqual([els.ruleTitle.textContent,els.ruleNote.textContent,els.ruleText.innerHTML],['电脑命令','只有这些写法','<p>关闭</p>']);
 key('Escape');assert.deepStrictEqual(at(),[false,false,true,true]);                    // 先回目录，再回设置
 key('Escape');assert.deepStrictEqual(at(),[true,false,true,false]);
 await els.rules.onclick();pick('README');els.ruleBack.onclick();assert.strictEqual(els.ruleTitle.textContent,'语音规则');els.ruleBack.onclick();assert.strictEqual(els.panel.hidden,false);
 await els.rules.onclick();els.shutRules.onclick();assert.deepStrictEqual([els.ruleBook.hidden,els.panel.hidden],[true,true]);''')

    def test_one_click_mute_on_desktop_and_phone(self):
        """语音页一键静音：电脑端单按钮并与服务端同步；手机端区分本机静音和电脑静音，互不误伤；覆盖升级迁移、旧查询晚到、连点串行与隐藏页停嘴。"""
        # 升级迁移：启动前电脑本地已静音、服务端从未设过(null) -> 首次刷新保留静音并自动上报服务端
        self.run_js('''
 assert.deepStrictEqual([els.muteHere.attrs['aria-pressed'],els.muteHere.textContent],['true','播报已静音']);
 assert.deepStrictEqual(posts.at(-1),['mute',{muted:true,local:true}],'升级后保留原有本地静音并上报服务端');''',
            before="store['tower.voice.outputMuted']='1';server.m.desk=true;server.m.desk_muted=null;")
        # 电脑端：单按钮、旧 /voice/m 晚到不覆盖、连点串行不乱序、隐藏页走 far=1 停嘴
        self.run_js('''
 server.m.desk=true;server.m.desk_muted=false;await refresh();
 assert.deepStrictEqual([els.muteDesk.hidden,els.muteHere.attrs['aria-pressed'],els.muteHere.textContent],[true,'false','静音播报']);
 // 旧 /voice/m 晚到 + 连点串行：不乱序、不被旧查询盖回
 server.hold.mute=[];server.hold.m=[];
 const stale=refresh();await flush();
 els.muteHere.onclick();await flush();
 assert.strictEqual(server.hold.mute.length,1,'首条 POST 在途');
 els.muteHere.onclick();await flush();
 assert.strictEqual(server.hold.mute.length,1,'连点排队，不并发乱序');
 server.hold.m[0](ok({...server.m,desk:true,desk_muted:false}));await stale;delete server.hold.m;
 assert.strictEqual(els.muteHere.attrs['aria-pressed'],'false');
 server.hold.mute[0](ok({desk_muted:true}));await flush();
 assert.strictEqual(server.hold.mute.length,2,'前一条完成后才发最后值');
 assert.deepStrictEqual(posts.at(-1),['mute',{muted:false,local:true}]);
 server.hold.mute[1](ok({desk_muted:false}));await flush();delete server.hold.mute;
 assert.strictEqual(els.muteHere.attrs['aria-pressed'],'false');
 // 正在念且页面被盖住：holdOn 走 far=1 收到远程静音立刻停嘴
 await say();await poll();assert.strictEqual(phase(),'speaking');
 document.hidden=true;const before=count('mute');
 server.m.desk_muted=true;every();await flush();
 assert.strictEqual(count('mute'),before,'收到远程同步不重发');
 assert.strictEqual(els.muteHere.attrs['aria-pressed'],'true');assert.notStrictEqual(phase(),'speaking');''')
        # 手机端：双按钮，静音本机不发 /voice/mute，静音电脑不改本机，失败回滚
        self.run_js('''
 server.m.desk=false;server.m.desk_muted=false;await refresh();
 assert.deepStrictEqual([els.muteDesk.hidden,els.muteHere.textContent,els.muteDesk.textContent],[false,'静音本机','静音电脑']);
 els.muteHere.onclick();await flush();
 assert.strictEqual(count('mute'),0,'只静音本手机，不碰电脑');
 assert.deepStrictEqual([els.muteHere.attrs['aria-pressed'],els.muteHere.textContent,els.muteDesk.attrs['aria-pressed']],['true','本机已静音','false']);
 els.muteHere.onclick();await flush();assert.strictEqual(els.muteHere.attrs['aria-pressed'],'false');
 els.muteDesk.onclick();await flush();
 assert.deepStrictEqual(posts.at(-1),['mute',{muted:true}]);
 assert.deepStrictEqual([els.muteHere.attrs['aria-pressed'],els.muteDesk.attrs['aria-pressed'],els.muteDesk.textContent],['false','true','电脑已静音']);
 server.m.desk_muted=true;await refresh();
 assert.strictEqual(els.muteHere.attrs['aria-pressed'],'false','远程电脑静音不误伤本手机');
 server.down=true;els.muteDesk.onclick();await flush();server.down=false;
 assert.strictEqual(els.muteDesk.attrs['aria-pressed'],'true','失败回滚');''')

    def test_wake_mode_survives_broken_localstorage_and_syncs(self):
        """即使 localStorage 卡死抛错，内存兜底仍能切到实时模式并同步服务端；覆盖升级迁移、跨页旧查询、失败重试与手机隔离。"""
        # 1) localStorage 写失败仍可切换并同步服务端；持续失败不死循环、限频重试不重复弹提示，下轮连通自动补报
        self.run_js('''
 assert.strictEqual(els.wayName.attrs['aria-pressed'],'true');
 let failWake=true,wakeTries=0;const rawFetch=global.fetch;
 global.fetch=(u,o)=>{if(u==='/voice/wake'){wakeTries++;if(failWake)return Promise.resolve({ok:false,status:503,json:async()=>({ok:false,error:'没存下'})})}return rawFetch(u,o)};
 els.wayFree.onclick();await flush();
 assert.deepStrictEqual([els.wayFree.attrs['aria-pressed'],els.wayName.attrs['aria-pressed']],['true','false'],'写失败+服务端写不进也保留本地实时模式');
 assert.strictEqual(toast(),'没存下','首次同步失败要提示');
 els.notice.textContent='';
 const n0=wakeTries;await refresh();await flush();
 assert.strictEqual(wakeTries,n0,'未满重试点不立刻重试');
 clock+=5000;await refresh();await flush();
 assert.strictEqual(wakeTries,n0+1,'满周期只重试一次，不死循环');
 assert.strictEqual(toast(),'','重试失败不重复弹提示');
 failWake=false;server.m.desk_wake='1';clock+=5000;await refresh();await flush();
 assert.strictEqual(els.wayFree.attrs['aria-pressed'],'true','下轮刷新不被旧值覆盖，而是自动补报');
 assert.deepStrictEqual(posts.at(-1),['wake',{wake:'',local:true}]);
 server.m.desk_wake='1';await refresh();
 assert.strictEqual(els.wayName.attrs['aria-pressed'],'true','服务端新模式正常同步到电脑端');''',
            before="store['tower.voice.wake']='1';localStorage.setItem=()=>{throw Error('QuotaExceededError')};server.m.desk=true;server.m.desk_wake='1';")
        # 2) POST 在途时嘴上切唤醒，随后旧 POST 失败：代次号拦住旧重试，不盖回实时
        self.run_js('''
 server.hold.wake=[];els.wayFree.onclick();await flush();
 assert.strictEqual(server.hold.wake.length,1);
 server.handled=true;server.asked={wake:true,spoken:'好'};server.m.desk_wake='1';
 await say();await flush();
 assert.strictEqual(store['tower.voice.wake'],'1');
 server.hold.wake[0]({ok:false,status:503,json:async()=>({ok:false,error:'没存下'})});delete server.hold.wake;await flush();
 const before=count('wake');clock+=6000;await refresh();await flush();
 assert.strictEqual(count('wake'),before,'在途旧失败被代次号丢弃，不再补报');
 assert.strictEqual(store['tower.voice.wake'],'1');''',
            before="store['tower.voice.wake']='1';server.m.desk=true;server.m.desk_wake='1';")
        # 3) 同页连点（唤醒→实时），无论首条 POST 成功还是失败，第二条新值都必须接着发出去且不卡死
        for first_ok in (True, False):
            reply = "ok({desk_wake:'1'})" if first_ok else "{ok:false,status:503,json:async()=>({ok:false,error:'没存下'})}"
            self.run_js(f'''
 server.hold.wake=[];els.wayName.onclick();await flush();
 els.wayFree.onclick();await flush();
 assert.strictEqual(server.hold.wake.length,1,'首条在途时排队不并发');
 server.hold.wake[0]({reply});await flush();
 assert.strictEqual(server.hold.wake.length,2,'首条结束立刻续发最新值');
 server.hold.wake[1](ok({{desk_wake:''}}));delete server.hold.wake;await flush();
 assert.deepStrictEqual(posts.filter(p=>p[0]==='wake').map(p=>p[1].wake),['1','']);
 server.m.desk_wake='once';await refresh();
 assert.strictEqual(store['tower.voice.wake'],'once','续发完成后仍正常跟随服务端');''',
                before="server.m.desk=true;server.m.desk_wake='';")
        # 4) 多窗口共享待补报标记：10 秒内挡住旧值覆盖，超 10 秒新页自动接手补报并清标记，且重试成功后旧 /voice/m 不闪回
        self.run_js('''
 store['tower.voice.wake']='';store['tower.voice.wakeRetry']=String(clock);
 await refresh();
 assert.strictEqual(store['tower.voice.wake'],'','10 秒内另一窗口在办，不拿旧值覆盖');
 server.hold.wake=[];clock+=11000;await refresh();await flush();
 assert.strictEqual(server.hold.wake.length,1,'超 10 秒由新页接手补报');
 server.hold.m=[];const stale=refresh();await flush();
 server.hold.wake[0](ok({desk_wake:''}));delete server.hold.wake;await flush();
 server.hold.m[0](ok({...server.m,desk:true,desk_wake:'1'}));await stale;delete server.hold.m;
 assert.strictEqual(store['tower.voice.wake'],'','重试成功后旧 /voice/m 晚到不闪回');
 assert.strictEqual(store['tower.voice.wakeRetry'],'','补报成功后清标记');''',
            before="store['tower.voice.wake']='1';server.m.desk=true;server.m.desk_wake='1';")
        # 4) 升级迁移：服务端 desk_wake=null 时，电脑本地已有 '1' 自动上报一次
        self.run_js('''
 assert.strictEqual(els.wayName.attrs['aria-pressed'],'true');
 assert.deepStrictEqual(posts.at(-1),['wake',{wake:'1',local:true}],'未设过时保留电脑本地模式并上报');''',
            before="store['tower.voice.wake']='1';server.m.desk=true;server.m.desk_wake=null;")
        # 5) 跨页 storage 切换作废在途 /voice/m 旧查询，不被旧 '1' 盖回；休眠 once 也能同步
        self.run_js('''
 server.m.desk=true;server.m.desk_wake='1';await refresh();
 server.hold.m=[];const stale=refresh();await flush();
 store['tower.voice.wake']='';for(const fn of wins.storage)fn({key:'tower.voice.wake',newValue:''});
 server.hold.m[0](ok({...server.m,desk:true,desk_wake:'1'}));await stale;delete server.hold.m;
 assert.strictEqual(store['tower.voice.wake'],'','跨页切实时后，旧 /voice/m 晚到不能盖回 1');
 server.m.desk_wake='once';await refresh();
 assert.strictEqual(store['tower.voice.wake'],'once','休眠 once 也能同步');''',
            before="const wins={storage:[]};window.addEventListener=(k,fn)=>{(wins[k]||=[]).push(fn)};store['tower.voice.wake']='1';server.m.desk=true;server.m.desk_wake='1';")
        # 6) 手机端不被电脑端 desk_wake 误改
        self.run_js('''
 server.m.desk=false;server.m.desk_wake='1';await refresh();
 assert.strictEqual(els.wayFree.attrs['aria-pressed'],'true','手机端不被电脑端模式误改');''')


if __name__ == '__main__':
    unittest.main()
