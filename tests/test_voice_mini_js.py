"""各页面右下角的语音圆钮：换页接续、不抢别处、自动静音累计。换页用同一进程里重跑一遍脚本来模拟。"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from tests.test_voice_page_js import PASSCODE, PHONE, WORLD
from tower_app.features.web.chat import mirror_ui_background as background
from tower_app.features.web.chat.mirror_sessions_ui import SAY
from tower_plugins.voice.ui import mirror_voice_mini as mini

BROWSER = r'''
const wins={};window.addEventListener=(k,fn)=>{(wins[k]||=[]).push(fn)};window.dispatchEvent=event=>{for(const fn of wins[event.type]||[])fn(event)};window.innerWidth=1280;window.innerHeight=860;
global.innerWidth=1280;global.innerHeight=860;global.location={href:'',pathname:'/todo'};
const session={};global.sessionStorage={getItem:k=>session[k]??null,setItem:(k,v)=>{session[k]=v},removeItem:k=>{delete session[k]}};
let composer=null,mounted=0,focused=true;document.hasFocus=()=>focused;
// 焦点离开、回到窗口；离开要等一拍才算数
const look=async on=>{focused=on;for(const fn of wins[on?'focus':'blur']||[])fn();timers.forEach((t,i)=>{if(t&&t[1]===0){timers[i]=null;t[0]()}});await flush()};
const back=()=>posts.filter(p=>p[0]==='told'&&p[1].back).map(p=>p[1].ids[0]);
const make=document.createElement;document.createElement=tag=>{const el=make(tag);el.style={setProperty(k,v){this[k]=v}};el.toggleAttribute=(name,on)=>{el.attrs[name]=on};el.hasAttribute=name=>!!el.attrs[name];el.contains??=one=>one==='自己';el.attachShadow=()=>{els.host=el;return {set innerHTML(v){},getElementById:id=>els[id],contains:one=>Object.values(els).includes(one),querySelector:()=>main,addEventListener(){},activeElement:null}};el.querySelector=name=>({form:els.typed,input:els.words})[name]||els.mark;el.remove=()=>{};el.getBoundingClientRect=()=>({left:1218,right:1262,top:800,bottom:844});return el};
const root={setProperty(k,v){this[k]=v},removeProperty(k){delete this[k]}};document.documentElement={append(){mounted++},style:root};document.getElementById=()=>null;let frames=[];const pick=document.querySelector;document.querySelector=q=>['#chat','#main','.st-center','header.bar'].includes(q)?null:pick?.(q)??null;(document.body??={}).getBoundingClientRect=()=>({left:64,right:innerWidth,width:innerWidth-64});document.querySelectorAll=name=>name==='iframe'?frames:composer?[composer]:[];
els.orb.getBoundingClientRect=()=>({width:44,height:44});els.menu.querySelectorAll=()=>[];els.bubble.hidden=true;els.floor.getBoundingClientRect=()=>({bottom:innerHeight-lowest,height:0});let lowest=18;const phoneSize=()=>{window.innerWidth=global.innerWidth=390;window.innerHeight=global.innerHeight=844;lowest=158};
let pages=0;
// 打开一个新页面：旧页面的定时器、监听、元素状态都不带过来
const boot=async()=>{Math.random=()=>(++pages)/97;timers=[];every=null;nodes.length=0;for(const k in docs)delete docs[k];for(const k in wins)delete wins[k];
 for(const k in els){els[k].listeners={};els[k].value='';els[k].textContent='';els[k].checked=true;els[k].hidden=false}els.bubble.hidden=els.menu.hidden=true;els.voice.value='xiaoxiao';main.dataset={};window.__tnVoiceOn=0;(0,eval)(SCRIPT);await flush()};
const leave=async()=>{for(const fn of wins.pagehide||[])fn();await flush()};
const turn=async()=>{await leave();clock+=300;await boot()};
const mine=()=>posts.findLast(p=>p[0]==='ear')?.[1].page;
const tap=async()=>{els.orb.onclick();await flush()};
const shown=()=>!els.bubble.hidden;
'''


@unittest.skipUnless(shutil.which('node'), 'node not found')
class VoiceMiniJs(unittest.TestCase):
    def run_js(self, scene, here=True, before='', out=False, left=''):
        code = f'{WORLD}\n{before}\nconst SCRIPT={json.dumps(mini.JS)};\n{BROWSER}\n{"store[`tower.voice.here`]=`1`;" if here else ""}{"store[`tower.voice.out`]=`1`;" if out else ""}{left}\n;(async()=>{{await boot();{scene}\nconsole.log("跑完")}})().catch(e=>{{console.error(e);process.exit(1)}});'
        code = code.replace('global.fetch=async(url,opts={})=>{', "const asked=[],sure=[];global.fetch=async(url,opts={})=>{asked.push(url);if(opts.method==='POST'&&opts.keepalive)sure.push(url);", 1)
        done = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertIn('跑完', done.stdout)

    def test_loader_tries_again_when_the_server_is_restarting(self):
        code = '''const made=[],later=[];global.window=global;global.addEventListener=()=>{};global.location={pathname:'/s'};global.top=global.self=global;global.setTimeout=(fn,ms)=>later.push([fn,ms]);
global.document={createElement:()=>({}),head:{appendChild(one){made.push(one)}}};const run=()=>{SCRIPT};run();run();
if(made.length!==0||later.length!==1)throw Error('没等页面空下来，或装了两遍');later[0][0]();if(made.length!==1||!made[0].src.startsWith('/voice/mini.js?v='))throw Error('没取脚本');
made[0].onerror();later[1][0]();if(made.length!==2||later[1][1]<5000)throw Error('没重取');
delete global.__tnVoice;later.length=0;location.pathname='/voice';run();if(later.length||global.__tnVoice)throw Error('语音页也装了小球');'''.replace('SCRIPT', mini.LOADER.removeprefix('<script>').removesuffix('</script>'))
        done = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])

    def test_bubble_has_no_close_button(self):
        self.assertNotIn('id="close"', mini.BODY)
        self.assertNotIn('#close', mini.CSS)

    def test_rest_badge_shows_only_when_resting(self):
        """只有进入休眠（standby 且 waitingForWake）才显示无框微光 Zz，唤醒或普通待机不显示。"""
        from tower_plugins.voice.ui import mirror_voice_page as voice_page
        self.assertIn('class="rest-mark"', mini.BODY)
        self.assertIn('class="rest-mark"', voice_page.BODY)
        self.assertIn('[data-resting="1"] .rest-mark', mini.CSS)
        self.assertIn('animation:rest-bob', mini.CSS)
        self.assertIn('animation:rest-rise', mini.CSS)
        self.run_js('''
 assert.strictEqual(phase(),'listening');
 assert.strictEqual(main.dataset.resting,'','平时不显示休眠标识');
 server.reply={turn:'t',busy:false,spoken:'好，先歇着'};
 // 模拟服务端返回休眠指令（restOnce）
 const origFetch=global.fetch;
 global.fetch=async(url,opts)=>{if(url==='/voice/talk')return ok({handled:true,spoken:'好，先歇着',restOnce:true});return origFetch(url,opts)};
 await say();await flush();
 assert.strictEqual(phase(),'standby');
 assert.strictEqual(main.dataset.resting,'1','休眠态显示 Zz 标识');
 // 点击圆球恢复实时对话：标识立刻消失
 await tap();
 assert.strictEqual(phase(),'listening');
 assert.strictEqual(main.dataset.resting,'','唤醒后休眠标识消失');''')

    def test_music_beat_animates_only_when_idle(self):
        """播放音乐时保留原版球体，60fps 弹簧律动并在周围飘出小音符；说话/思考时球体不叠加缩放，周围小音符继续随音乐飘。"""
        self.assertIn('id="beatNotes"', mini.BODY)
        self.assertIn('[data-beat="1"] #orb .ball', mini.CSS)
        self.assertNotIn('[data-beat="1"] #orb .ball{opacity:0}', mini.CSS)
        self.run_js('''
 const props={};main.style={setProperty(k,v){props[k]=v},removeProperty(k){delete props[k]}};
 const notes=[];els.beatNotes={append(el){notes.push(el)}};els.beatHalo={style:{}};
 assert.strictEqual(phase(),'listening');
 window.__tnBeat(0.65);
 assert.strictEqual(main.dataset.beat,'1');
 assert.strictEqual(notes.length,5,'固定 5 节点池复用，不反复建删 DOM');
 server.heard={text:'小克查一下'};server.reply={turn:null,busy:true,spoken:''};await say();
 assert.strictEqual(phase(),'thinking');
 assert.strictEqual(main.dataset.beat,undefined,'思考时球体自身不叠加音乐缩放');
 assert.strictEqual(props['--beat'],undefined);
 // 有 rAF 环境：思考期间收到音乐节拍，周围小音符照常飘动不让位
 let rafFn=null,rafId=0,nowMs=5000;
 global.performance={now:()=>nowMs};
 global.requestAnimationFrame=fn=>{rafFn=fn;return ++rafId};
 global.cancelAnimationFrame=()=>{rafFn=null};
 els.orb.getBoundingClientRect=()=>({top:8,width:48,height:48});
 window.__tnBeat(0.8);
 assert.strictEqual(main.dataset.beat,undefined,'球体保持思考动效');
 assert.ok(rafFn,'周围小音符继续随音乐驱动帧循环');
 const firstFrame=rafFn;rafFn=null;nowMs+=40;firstFrame(nowMs);
 const moved=notes[1].style.transform||'';
 assert.ok(moved.includes('translate('),'思考期间新生成的周围小音符照常飘出');
 const yVal=Number(moved.match(/translate\\([^,]+,([^p]+)px\\)/)[1]);
 assert.ok(yVal>0,'贴顶位新音符应向下/两侧飘出而非向上撞顶边: '+moved);
 server.reply={turn:'t',busy:false,spoken:'好了'};await poll();ended();await flush();
 window.__tnBeat(0);
 for(let i=0;i<160&&rafFn;i++){const fn=rafFn;rafFn=null;nowMs+=30;fn(nowMs)}
 assert.strictEqual(rafFn,null,'停歌收敛后自动停止 rAF，零后台空转');
 assert.strictEqual(main.dataset.beat,undefined);''')

    def test_media_beat_temporarily_requires_wake_word(self):
        """放歌或通话时临时切为先叫「小克」防歌词/通话误触发，停声后自动恢复，支持跨窗共享和开关关闭。"""
        self.run_js('''
 const wakes=[];const rawFetch=global.fetch;
 global.fetch=async(url,opts={})=>{
  if(url==='/voice/transcribe')wakes.push(opts.headers?.['X-Voice-Wake']||'');
  return rawFetch(url,opts);
 };
 assert.strictEqual(phase(),'listening');
 window.__tnBeat(0.5);
 assert.strictEqual(phase(),'listening','默认关闭时放歌不强制切唤醒模式');
 store['tower.voice.mediaGuard']='1';
 for(const fn of wins.storage||[])fn({key:'tower.voice.mediaGuard',newValue:'1'});
 window.__tnBeat(0.5);
 const mediaTimer=timers.findLast(t=>t&&t[1]===4580);
 assert.ok(mediaTimer,'挂了停声恢复定时器');
 assert.strictEqual(phase(),'standby','检测到外放声音后临时切为等唤醒');
 assert.ok(Number(store['tower.voice.mediaAt'])>0,'写入跨窗共享时间戳');
 server.heard={ok:true,quiet:true};
 await say();
 assert.strictEqual(wakes.at(-1),'1','外放期间识别请求带 X-Voice-Wake:1');
 assert.strictEqual(count('talk'),0,'服务端过滤歌词后不触发发问');
 server.heard={text:'帮我查进度'};
 await say();
 assert.strictEqual(wakes.at(-1),'1');
 assert.strictEqual(count('talk'),1,'叫小克通过后正常发问');
 await poll();ended();clock+=5000;
 mediaTimer[0]();
 await flush();
 assert.strictEqual(phase(),'listening','停声超过 4.5 秒后自动恢复直接说');
 server.heard={text:'现在直接说'};
 await say();
 assert.strictEqual(wakes.at(-1),'','停声后恢复不带 X-Voice-Wake');
 assert.strictEqual(count('talk'),2);
 await poll();ended();clock+=1000;await flush();
 // 跨窗口：另一页通过 storage 同步 mediaAt 立即生效
 store['tower.voice.mediaAt']=String(clock);
 for(const fn of wins.storage||[])fn({key:'tower.voice.mediaAt',newValue:store['tower.voice.mediaAt']});
 assert.strictEqual(phase(),'standby','跨窗同步外放状态');
 // 关闭开关后立刻恢复直接说
 store['tower.voice.mediaGuard']='0';
 for(const fn of wins.storage||[])fn({key:'tower.voice.mediaGuard',newValue:'0'});
 assert.strictEqual(phase(),'listening','关闭开关后不再临时切唤醒词');
 window.__tnBeat(0.8);
 assert.strictEqual(phase(),'listening','开关关闭时外放声音不触发保护');
 // 重新打开开关：语音助手自己播报及刚播完 1.5s 内收到 __tnBeat 不误触发静默
 clock+=5000;
 store['tower.voice.mediaGuard']='1';
 for(const fn of wins.storage||[])fn({key:'tower.voice.mediaGuard',newValue:'1'});
 server.heard={text:'查一下'};server.reply={turn:'t',busy:false,spoken:'一切正常'};
 await say();await poll();
 assert.strictEqual(phase(),'speaking');
 window.__tnBeat(0.7);
 ended();await flush();
 assert.strictEqual(phase(),'listening','自己播报期间收到的音频能量不误触发 4.5s 静默');
 clock+=400;window.__tnBeat(0.7);await flush();
 assert.strictEqual(phase(),'listening','刚播完余音期收到的音频能量也不误触发');
 clock+=2000;window.__tnBeat(0.7);await flush();
 assert.strictEqual(phase(),'standby','播完超过 1.5s 后的真外放正常触发保护');
 // 主动切到实时模式时立刻清掉残留外放保护，不等 4.5s
 store['tower.voice.wake']='1';
 els.menu.getBoundingClientRect=()=>({width:200,height:200});els.picks.replaceChildren=(...a)=>{els.picks.children=a};els.knob.focus=()=>{};
 for(const fn of els.orb.listeners.contextmenu||[])fn({preventDefault(){}});
 const switchBtn=(els.picks.children||[]).find(b=>b.textContent==='切到实时模式');
 assert.ok(switchBtn,'右键菜单含切到实时模式');
 switchBtn.onclick();
 await flush();
 assert.strictEqual(store['tower.voice.mediaAt'],'0','切实时模式时清掉跨窗 mediaAt');
 assert.strictEqual(phase(),'listening','切到实时模式后立刻恢复收音');
 // 跨窗同步：收到另一窗口清零 mediaAt='0' 立刻清本地 mediaGuardUntil；另一窗口正在播报（speakingAt）也不触发外放保护
 window.__tnBeat(0.7);
 assert.strictEqual(phase(),'standby');
 store['tower.voice.mediaAt']='0';
 for(const fn of wins.storage||[])fn({key:'tower.voice.mediaAt',newValue:'0'});
 assert.strictEqual(phase(),'listening','跨窗清零 mediaAt 立刻解除本地保护');
 store['tower.voice.speakingAt']=String(clock);
 window.__tnBeat(0.7);
 assert.strictEqual(phase(),'listening','另一窗口正在播报时不误触发外放保护');''')

    def test_restarting_notice_speaks_without_carry_and_dedups(self):
        """空闲和等回复时收到 restarting 都播报一次、同 id 不重复、空闲不写入 carry、思考中不叠念连不上电脑。"""
        self.run_js('''
 server.m.restarting='r1';
 await refresh();
 assert.deepStrictEqual(said,['Tower 正在重启，稍等一下。']);
 assert.strictEqual(session['tower.voice.carry'],undefined);
 ended();clock+=1000;
 await refresh();
 assert.strictEqual(said.length,1);                                          // 同 id 不重复念

 delete server.m.restarting;
 server.heard={text:'查一下进度'};server.reply={turn:null,busy:true,restarting:'r2'};
 await say();
 await poll();
 assert.deepStrictEqual(said,['Tower 正在重启，稍等一下。','Tower 正在重启，稍等一下。']);
 ended();clock+=6000;
 server.cut=true;                                                            // 重启中短暂断网，不再重复念连不上电脑
 await poll();
 assert.strictEqual(said.length,2);''')

    def test_stop_audio_hushes_native_while_phone_sound_is_starting(self):
        """原生通道正在起播（voicing!=0, player=null）时被点停或新一轮播报顶掉：发一次 hush，旧 play 晚到不误掐新声音。"""
        self.run_js('''
 const raw=window.webkit.messageHandlers.towerVoice.postMessage;const pending=[];
 window.webkit.messageHandlers.towerVoice.postMessage=async body=>{
  if(body.op==='play'){app.calls.push(body);return new Promise(ok=>{pending.push(ok)})}
  return raw(body);
 };
 // 1. 点圆球打断正在起播的原生通道
 server.m.restarting='r1';
 await refresh();
 assert.strictEqual(calls('play').length,1);
 clock+=1000;await tap();
 assert.strictEqual(calls('hush').length,1,'点停时必须立刻发 hush');
 pending.shift()({length:2,how:'Speaker'});await flush();
 assert.strictEqual(calls('hush').length,2,'无新播报时旧 play 晚到可兜底停掉');

 // 2. 双 play() 并发竞态：旧 play 卡在 phoneSound，新 play 进来先 hush 再起播，旧 play 晚到不误掐新声音
 clock+=1000;server.m.restarting='r2';
 await refresh();
 assert.strictEqual(calls('play').length,2);
 server.m.restarting='r3';
 await refresh();
 // 新一轮 play 会通过 stopAudio 发一次 hush（累计第 3 次），随后发起新 play（第 3 次）
 // 这里通过直接点 sample 模拟第二段播报紧跟而上（sayRestart 本身在 speaking 时会跳过）
 els.sample.onclick();await flush();
 assert.strictEqual(calls('hush').length,3,'新播报进来时应发一次 hush 停旧通道');
 assert.strictEqual(calls('play').length,3,'新播报应正常发起 play');
 pending.shift()({length:2,how:'Speaker'});await flush();                    // 旧 play 晚到 resolve
 assert.strictEqual(calls('hush').length,3,'旧 play 晚到绝不能再发 hush 误掐正在起播的新声音');
 pending.shift()({length:3,how:'Speaker'});await flush();                    // 新 play 正常起播
 assert.strictEqual(phase(),'speaking');''', before=PHONE+'app.cutin=true;')

    def test_volume_gate_blocks_distant_voice_and_updates_live(self):
        """调高触发音量阈值可挡掉远处弱人声，近处大声照常触发；同窗与跨窗 storage 事件及播报期插嘴均实时生效。"""
        self.run_js('''
 const speak=async(level)=>{for(let i=0;i<20;i++){clock+=20;nodes.at(-1).port.onmessage({data:new Float32Array(1024).fill(level)});await flush()}
  for(let i=0;i<60;i++){clock+=20;nodes.at(-1).port.onmessage({data:new Float32Array(1024).fill(0)});await flush()}};
 store['tower.voice.gateAt']='60';
 window.dispatchEvent(Object.assign(new Event('storage'),{key:'tower.voice.gateAt'}));await flush();
 await speak(.05);                                                           // 调到 60（约 0.063）：0.05 在老尺上拉满都挡不住
 assert.strictEqual(asked.filter(u=>u==='/voice/transcribe').length,0,'低于阈值不应送去听写');
 server.heard={text:'大声说一句'};
 await speak(.12);                                                           // 0.12 > 0.063：近处说话正常触发
 assert.ok(asked.includes('/voice/transcribe'),'高于阈值应正常送去听写');''')
        # 高阈值（60，约 0.063）下播报期插嘴门槛同样抬高，不被 0.05 穿透
        self.run_js('''
 store['tower.voice.gateAt']='60';
 window.dispatchEvent(Object.assign(new Event('storage'),{key:'tower.voice.gateAt'}));await flush();
 server.m.restarting='g1';await refresh();
 assert.strictEqual(phase(),'speaking');
 clock+=1000;for(let i=0;i<15;i++){clock+=100;chunk(.05);await flush()}
 assert.strictEqual(calls('hold').length,0,'高阈值下播报期弱声不应触发插嘴');''', before=PHONE+'app.cutin=true;')

    def test_gate_reopens_ear_only_when_crossing_default(self):
        """高过默认就关掉自动放大重开一次；同一侧来回调不重开；话说到一半的说完再换。"""
        self.run_js('''
 const md=navigator.mediaDevices,old=md.getUserMedia,asks=[];md.getUserMedia=async want=>{asks.push(want.audio.autoGainControl);return old.call(md,want)};
 const set=async v=>{store['tower.voice.gateAt']=v;window.dispatchEvent(Object.assign(new Event('storage'),{key:'tower.voice.gateAt'}));await flush();await flush()};
 await set('60');assert.deepStrictEqual(asks,[false]);
 await set('80');await set('40');assert.deepStrictEqual(asks,[false],'同一侧不重开');
 await set('20');assert.deepStrictEqual(asks,[false,true]);
 for(let i=0;i<20;i++){clock+=20;nodes.at(-1).port.onmessage({data:new Float32Array(1024).fill(.3)});await flush()}
 await set('60');assert.deepStrictEqual(asks,[false,true],'话说到一半不重开');''')

    def test_news_bubble_shows_session_jump_buttons(self):
        """播报会话完成或停下时，只有一条就点框跳过去、不摆按钮，多条按会话名各摆一个；点框从不触发说话，那只归小球。"""
        self.run_js('''
 const kids=[];els.jumps={hidden:true,children:kids,set textContent(v){if(!v)kids.length=0},append(...items){kids.push(...items)}};
 const opened=[];window.__tnOpenLater=url=>{opened.push(url);return true};
 server.m.news={ids:['n1'],text:'截图工具停下了',links:[{title:'截图工具',url:'/s/w1:p1'},{title:'非法1',url:'https://evil.com'},{title:'非法2',url:'/s/..'},{title:'非法3',url:'/s/.'}]};
 await refresh();assert.ok(shown());assert.strictEqual(els.jumps.hidden,true);assert.strictEqual(kids.length,0);
 let taps=0;const talk=els.orb.onclick;els.orb.onclick=()=>{taps++};
 const click=on=>{for(const fn of els.bubble.listeners.click)fn({target:{closest:()=>on||null}})};let picked='一段字';global.getSelection=()=>picked;
 click();assert.deepStrictEqual(opened,[],'刚用鼠标选了字，不算点');click('按钮');assert.deepStrictEqual(opened,[]);picked='';click();
 assert.deepStrictEqual(opened,['/s/w1:p1']);assert.ok(!shown());assert.strictEqual(els.jumps.hidden,true);

 // 多条结果：按钮不标 primary，各自跳对应会话
 server.m.news={ids:['n2','n3'],text:'2个会话有结果',links:[{title:'论文',url:'/s/w1:p2'},{title:'管家',url:'/s/w1:p3'}]};
 ended();clock+=1000;await refresh();assert.strictEqual(kids.length,2);click();els.bead.onclick();assert.strictEqual(opened.length,1,'不知道去哪个，点空白不动');
 kids[1].onclick({stopPropagation(){}});assert.deepStrictEqual(opened,['/s/w1:p1','/s/w1:p3']);assert.strictEqual(taps,0,'点框不开口也不停下');els.orb.onclick=talk;

 // 网页端已在目标会话：点跳转只收起，不刷新整页
 delete window.__tnOpenLater;
 location.pathname='/s/w1:p5';location.href='/s/w1:p5';
 server.m.news={ids:['n5'],text:'当前会话停下了',links:[{title:'当前',url:'/s/w1%3Ap5'}]};
 ended();clock+=1000;await refresh();assert.strictEqual(kids.length,0);
 els.bead.onclick();await flush();
 assert.strictEqual(location.href,'/s/w1:p5');assert.ok(!shown());

 // 网页端支持就地切换（towerReminderNavigate）：切换成功不走整页刷新
 const navs=[];window.towerReminderNavigate=url=>{navs.push(url);location.pathname=url};
 server.m.news={ids:['n6'],text:'另一会话停下了',links:[{title:'另一',url:'/s/w1:p6'}]};
 ended();clock+=1000;await refresh();
 els.bead.onclick();await flush();
 assert.deepStrictEqual(navs,['/s/w1:p6']);assert.strictEqual(location.href,'/s/w1:p5');

 // 网页端无法就地切换时退回整页跳转
 delete window.towerReminderNavigate;location.pathname='/todo';location.href='/todo';
 server.m.news={ids:['n4'],text:'论文完成了',links:[{title:'论文',url:'/s/w1:p4'}]};
 ended();clock+=1000;await refresh();assert.strictEqual(kids.length,0);
 els.bead.onclick();await flush();
 assert.strictEqual(location.href,'/s/w1:p4');''')

    def test_talks_on_any_page(self):
        self.run_js('''
 assert.strictEqual(phase(),'listening');assert.strictEqual(open,1);assert.ok(!shown());assert.ok(asked.includes('/voice/m?mini=1'));
 server.heard={text:'现在谁在等我'};server.reply.spoken='论文在等你';await say();assert.ok(shown());assert.strictEqual(els.mine.textContent,'现在谁在等我');assert.strictEqual(els.answer.textContent,'');        // 说了什么先给他看
 await poll();assert.deepStrictEqual(said,['论文在等你']);assert.ok(shown());assert.strictEqual(els.mine.textContent,'现在谁在等我');assert.strictEqual(els.answer.textContent,'论文在等你');
 ended();clock+=1000;server.reply.spoken='。';els.bubble.hidden=true;await say();await poll();assert.ok(!shown());assert.strictEqual(said.length,1);   // 不是对它说的：不出声也不弹''')

    def test_shows_words_while_talking(self):
        self.run_js('''
 const voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}};
 clock+=1000;await voice(0,3);assert.ok(!shown());app.text='让论文';await voice(.1,5);assert.ok(shown());assert.strictEqual(els.mine.textContent,'让论文');
 server.heard={text:'让论文完善继续'};await voice(0,12);assert.strictEqual(els.mine.textContent,'让论文完善继续');await poll();assert.strictEqual(els.answer.textContent,'答');ended();
 clock+=1000;app.text='嗯';await voice(.1,5);assert.strictEqual(els.mine.textContent,'嗯');assert.strictEqual(els.answer.textContent,'');app.text='';await voice(0,12);
 assert.strictEqual(els.mine.textContent,'让论文完善继续');assert.strictEqual(els.answer.textContent,'答');      // 不是人话：把刚才那一问一答放回去''', before=PHONE)

    def test_words_do_not_push_out_what_matters(self):
        self.run_js('''
 const voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}},run=ms=>{timers.forEach((t,i)=>{if(t&&t[1]===ms){timers[i]=null;t[0]()}})};
 clock+=1000;app.text='旁人';await voice(.1,5);assert.ok(shown());app.text='';await voice(0,12);assert.ok(!shown(),'没说成还留着空气泡');
 server.m.pending={id:'p',name:'论文',text:'合并'};await refresh();assert.ok(shown());app.text='旁人';server.hold.confirm=[];els.accept.onclick();clock+=1000;await voice(.1,5);
 server.m.pending=null;server.hold.confirm.splice(0).forEach(done=>done(ok({spoken:'已发给论文'})));delete server.hold.confirm;await flush();app.text='旁人又说';await voice(.1,8);assert.strictEqual(els.answer.textContent,'已发给论文');
 app.text='';await voice(0,12);assert.strictEqual(els.answer.textContent,'已发给论文');                                   // 确认的结果不会被旧回答盖掉
 clock+=1000;app.text='好像是';server.heard={text:'好像是',unsure:true};await voice(.1,8);await voice(0,12);assert.strictEqual(els.words.value,'好像是');
 server.heard={text:'旁人的话'};app.text='旁人的话';server.reply.spoken='。';await voice(.1,8);await voice(0,12);await poll();assert.strictEqual(els.words.value,'好像是');assert.ok(shown());      // 等核对的字不被旁人一句话清掉
 run(6000);assert.strictEqual(els.words.value,'好像是');clock+=20000;fold();assert.strictEqual(els.words.value,'');'''.replace('fold()',"timers.filter(Boolean).forEach(t=>t[1]>4000&&t[1]<=15000&&t[0]())"), before=PHONE)

    def test_quiet_on_devices_that_never_used_it(self):
        self.run_js('''
 assert.strictEqual(asked.length,0);assert.strictEqual(opened,0);assert.strictEqual(phase(),'off');await refresh();assert.strictEqual(asked.length,0);
 await tap();assert.strictEqual(phase(),'listening');assert.strictEqual(count('start'),0);assert.strictEqual(store['tower.voice.here'],'1');   // 前台本来就开着：直接听
 await turn();assert.strictEqual(phase(),'listening');''', here=False)

    WEB = "window.isSecureContext=false;delete navigator.mediaDevices;navigator.userAgent='Mozilla/5.0 (iPhone; CPU iPhone OS 18_7)';navigator.maxTouchPoints=5;"

    def test_web_page_on_a_phone_goes_on_in_the_app(self):
        source = (Path(__file__).parent.parent/'ios/TowerMirror/Sources/Shared/DeepLink.swift').read_text()
        lists = [re.findall('"([^"]+)"', re.search(name+r'[^=]*= \[([^\]]*)\]', source)[1]) for name in ('exact', 'prefixes')]
        self.run_js('''
 const [exact,prefixes]='''+json.dumps(lists)+''';const to=()=>decodeURIComponent(location.href.split('?path=')[1]);
 location.search='?x=1';location.pathname='/s/w1%3Ap7';await tap();assert.ok(location.href.startsWith('towermirror://open?path='));assert.strictEqual(to(),'/s/w1%3Ap7?x=1&voice='+passcode(Math.floor(clock/6e4)));
 assert.strictEqual(count('ear'),0);assert.strictEqual(count('start'),0);assert.strictEqual(asked.length,0);assert.ok(shown());assert.ok(els.notice.textContent.includes('App 图标'));      // 不抢别处的，也不开前台
 location.search='';for(const path of [...exact,...prefixes.map(one=>one+'a')]){location.pathname=path;await tap();assert.strictEqual(to(),path+'?voice='+passcode(Math.floor(clock/6e4)))}
 for(const path of ['/voice','/quota','/sx','/todo/a','/f']){location.pathname=path;await tap();assert.strictEqual(to(),'/s?voice='+passcode(Math.floor(clock/6e4)),path)}''', here=False, before=self.WEB+PASSCODE)

    COME = '''
 const gone=[],told=[];global.history={state:null,replaceState:(a,b,url)=>gone.push(String(url))};
 const go=async(code=passcode(Math.floor(clock/6e4)))=>{store['tower.voice.muted']='1';location.href='http://t/s/w1?a=1&voice='+code;location.search='?a=1&voice='+code;await turn();await flush()};'''

    def test_arriving_from_the_web_page_starts_listening(self):
        for here in (True, False):
            self.run_js(self.COME+'''await go();assert.strictEqual(phase(),'listening');assert.deepStrictEqual(gone,['http://t/s/w1?a=1']);''', here=here, before=PHONE+PASSCODE)
        self.run_js(self.COME+'''server.m.active='mac';await go();assert.strictEqual(phase(),'listening');''', before=PHONE+PASSCODE)        # 电脑正占着：接过来
        self.run_js(self.COME+'''server.m.running=false;await go();assert.strictEqual(count('start'),1);''', before=PHONE+PASSCODE)           # 前台没开：开起来
        self.run_js(self.COME+'''store['tower.voice.wake']='1';await go();assert.strictEqual(main.dataset.phase,'listening');server.m.active='mac';await go();assert.strictEqual(main.dataset.phase,'listening');''', before=PHONE+PASSCODE)      # 平时要先叫小克：这次不用叫
        self.run_js('''location.search='?voice=1';await turn();assert.strictEqual(phase(),'off');''', here=False)      # 不是 App 里就不理

    def test_words_go_on_across_pages(self):
        """说到一半点了别的页：前半句的录音带过去，和后半句合成一句认，只发一次；没说话时换页不留东西。"""
        half = "const kept=()=>session['tower.voice.half'],clips=()=>posts.filter(p=>p[0]==='transcribe').map(p=>(p[1].size-44)/32);"
        self.run_js(half+"""await turn();assert.strictEqual(kept(),undefined);
 clock+=1000;run(0,300);run(.1,900);assert.strictEqual(phase(),'hearing');await leave();assert.ok(kept());assert.strictEqual(open,0);
 clock+=300;await boot();assert.strictEqual(kept(),undefined,'取出就删');assert.strictEqual(phase(),'hearing');assert.strictEqual(clips().length,0);
 run(.1,600);run(0,1300);await flush();const all=clips();assert.ok(all.at(-1)>=1700,'两半合在一起：'+all);assert.strictEqual(count('talk'),1);""")
        self.run_js(half+"""clock+=1000;run(0,300);run(.1,900);await leave();clock+=16000;await boot();assert.strictEqual(phase(),'listening');assert.strictEqual(clips().length,0,'隔久了不算');""")
        self.run_js(half+"""clock+=1000;run(0,300);run(.1,900);els.mute.onclick();await turn();assert.strictEqual(kept(),undefined);assert.strictEqual(phase(),'muted');assert.strictEqual(clips().length,0,'自己静音的不带');""")

    def test_the_carried_half_waits_until_it_can_be_heard(self):
        """服务端说那边刚念完要等几秒：接着自己上一页说的不等，两半都在；新页面不抢着念插播。"""
        clips = "const clips=()=>posts.filter(p=>p[0]==='transcribe').map(p=>(p[1].size-44)/32);"
        self.run_js(clips+"""clock+=1000;run(0,300);run(.1,900);await leave();clock+=300;server.wait=4;server.m.news={ids:['n1'],text:'论文做完了'};await boot();
 assert.strictEqual(phase(),'hearing');assert.strictEqual(count('told'),0,'正说着，不念插播');run(.1,600);run(0,1300);await flush();assert.ok(clips().at(-1)>=1700);assert.strictEqual(count('talk'),1);""")

    def test_what_is_not_carried(self):
        """正念着时听到的可能是它自己的声音，不带；太长存不下的不带半截，请用户再说一遍。"""
        kept = "const kept=()=>session['tower.voice.half'];"
        self.run_js(kept+"""await say();await poll();assert.strictEqual(phase(),'speaking');clock+=5000;run(.1,900);await leave();assert.strictEqual(kept(),undefined);""")
        self.run_js(kept+"""clock+=1000;run(0,300);run(.1,45000);await leave();const one=JSON.parse(kept());assert.ok(one.over&&!one.audio);clock+=300;await boot();assert.strictEqual(phase(),'listening');assert.ok(els.notice.textContent.includes('再说一遍'));
 run(.1,900);run(0,1300);await flush();assert.strictEqual(count('talk'),0,'只剩后半截，不替他发');assert.strictEqual(els.words.value,'你好');clock+=9000;await say();assert.strictEqual(count('talk'),1);""")

    def test_a_torn_sentence_in_a_noisy_room_is_not_sent(self):
        """周围吵、靠「字不变了」收尾的，缺了前半截一样不替他发。"""
        for over, sent in (('true', 0), ('false', 1)):
            self.run_js("""await leave();clock+=300;session['tower.voice.half']=JSON.stringify({at:Date.now(),part:'',free:0,over:%s,audio:''});await boot();const voice=async n=>{for(let i=0;i<n;i++){clock+=100;chunk(.1);await flush()}};
 for(const text of ['让','让论文','让论文继续']){app.text=text;await voice(8)}server.heard={text:'让论文继续'};await voice(16);assert.strictEqual(count('talk'),%d);""" % (over, sent), before=PHONE)

    def test_called_once_covers_only_that_sentence(self):
        """要先叫小克时：上一页叫过的这一句不用再叫，下一句照旧要叫。"""
        self.run_js("store['tower.voice.wake']='1';await turn();els.auto.checked=false;els.orb.onclick();await say();await poll();assert.strictEqual(count('talk'),1);clock+=60000;run(0,300);run(.1,900);await leave();assert.strictEqual(JSON.parse(session['tower.voice.half']).called,false,'早先叫过的不算');")
        for called, look in (('true', 'hearing'), ('false', 'standby')):
            self.run_js("""store['tower.voice.wake']='1';await leave();clock+=300;const all=new Int16Array(16000).fill(3276);
 session['tower.voice.half']=JSON.stringify({at:Date.now(),part:'',called:%s,free:0,audio:Buffer.from(all.buffer).toString('base64')});await boot();els.auto.checked=false;run(.1,100);assert.strictEqual(main.dataset.phase,'%s');
 run(0,1300);await flush();await poll();clock+=60000;run(0,300);run(.1,900);assert.strictEqual(main.dataset.phase,'standby','下一句还得叫');""" % (called, look))

    def test_a_sentence_being_heard_is_not_lost(self):
        """刚说完、还在认就换了页：下一页重新认，照发。"""
        self.run_js("""server.hold.transcribe=[];await say();assert.strictEqual(phase(),'recognizing');await leave();delete server.hold.transcribe;clock+=300;await boot();await flush();
 if(phase()==='hearing')run(0,1300);await flush();assert.deepStrictEqual(posts.filter(p=>p[0]==='talk').map(p=>p[1].text),['你好']);""")

    def test_the_app_keeps_the_microphone_between_pages(self):
        """新版 App 换页不关麦克风：离开时不说关，下一页开麦时把这中间的补上；旧版照旧关。"""
        loud = "const loud=n=>{const all=new Int16Array(1600*n).fill(3276);return Buffer.from(all.buffer).toString('base64')};"
        self.run_js(loud+"""clock+=1000;const before=calls('close').length;await leave();assert.strictEqual(calls('close').length,before);
 app.late=loud(12);clock+=300;await boot();assert.strictEqual(phase(),'hearing','换页时开的口也听到了');""", before=PHONE.replace("return {dictation:app.dictation,","return {dictation:app.dictation,keep:'1',late:app.late||'',"))
        self.run_js("const before=calls('close').length;await leave();assert.strictEqual(calls('close').length,before+1);", before=PHONE)

    def test_the_phone_turns_this_computer(self):
        """看得见的电脑页面报到，没开过语音的也报；手机开着语音就每秒问，叫翻就翻；走了、被挡住说一声；手机自己不报。"""
        far = "const asks=()=>asked.filter(url=>/far=1&desk=\\d/.test(url)).length,gone=()=>asked.filter(url=>url.endsWith('desk=gone')).length;"
        desk = "window.matchMedia=()=>({matches:true,addEventListener(){}});"
        second = "const second=async()=>{const due=timers;timers=[];for(const t of due)if(t&&t[1]===1000)t[0]();await flush()};"
        self.run_js(far+second+"""assert.strictEqual(asks(),1,'一到就报');assert.ok(asked.at(-1).endsWith('desk=0'));assert.strictEqual(asked.filter(url=>!url.includes('far=1')).length,0,'别的不查');
 await second();assert.strictEqual(asks(),1,'手机没在说，不每秒问');server.m.near=true;every();await flush();assert.strictEqual(asks(),2);every();await flush();assert.strictEqual(asks(),2,'一条线在问就够');
 await second();assert.strictEqual(asks(),3);server.down=true;await second();server.down=false;every();await flush();assert.strictEqual(asks(),5,'断了能接上');
 server.m.near=false;await second();document.hidden=true;for(const fn of docs.visibilitychange)fn();await flush();assert.strictEqual(gone(),1);const was=asks();every();await flush();assert.strictEqual(asks(),was,'被挡住不问');""", here=False, before=desk)
        self.run_js(far+"server.m.near=true;server.m.go='/quota';every();await flush();assert.strictEqual(location.href,'/quota');", before=desk)
        self.run_js(far+"every();await flush();focused=false;clock+=40000;await turn();assert.strictEqual(gone(),1);every();await flush();assert.ok(asked.findLast(url=>/desk=\\d/.test(url)).endsWith('desk=40'),'换了页还记得多久前用过');", before=desk)
        self.run_js(far+"server.m.near=true;await refresh();await flush();assert.strictEqual(asks(),0);", before=PHONE+desk)

    def test_the_phone_button_starts_listening(self):
        """锁屏按钮、侧边按钮：App 叫一声就听，和点圆钮一样；正说着、正念着的不打断。"""
        press = "if(phase()==='listening'){els.mute.onclick();await flush();assert.strictEqual(phase(),'muted')}window.__tnTalk();await flush();"
        for here in (True, False):
            self.run_js(press+"""assert.strictEqual(phase(),'listening');assert.strictEqual(store['tower.voice.muted'],'0');""", here=here, before=PHONE)
        self.run_js("server.m.active='mac';"+press+"assert.strictEqual(phase(),'listening');", before=PHONE)                     # 电脑正占着：接过来
        self.run_js("server.m.running=false;await refresh();window.__tnTalk();window.__tnTalk();await flush();assert.strictEqual(count('start'),1);", before=PHONE)      # 前台没开：开起来，连按两下也只开一次
        self.run_js("store['tower.voice.wake']='1';"+press+"assert.strictEqual(main.dataset.phase,'listening');", before=PHONE)      # 平时要先叫小克：这次不用叫
        self.run_js("""clock+=1000;for(let i=0;i<8;i++)chunk(.1);await flush();assert.strictEqual(phase(),'hearing');window.__tnTalk();await flush();assert.strictEqual(phase(),'hearing');""", before=PHONE)
        self.run_js("assert.strictEqual(window.__tnTalk,undefined);")                                                   # 不是 App 里就没有

    def test_the_phone_button_waits_for_the_page(self):
        self.run_js("await flush();assert.strictEqual(phase(),'listening');assert.strictEqual(store['tower.voice.muted'],'0');", before=PHONE+"window.__tnWish=Date.now()+5000;store['tower.voice.muted']='1';")
        self.run_js("await flush();assert.strictEqual(phase(),'muted');assert.strictEqual(window.__tnWish,undefined);", before=PHONE+"window.__tnWish=Date.now()-1;store['tower.voice.muted']='1';")      # 脚本来晚了：不突然打开

    def test_the_phone_button_leaves_a_running_answer_alone(self):
        self.run_js("""server.m.news={ids:['b'],text:'图好了'};await refresh();assert.strictEqual(phase(),'speaking');const before=app.calls.length;window.__tnTalk();await flush();
 assert.strictEqual(phase(),'speaking');assert.ok(!app.calls.slice(before).some(c=>c.op==='hush'));""", before=PHONE)

    def test_the_phone_button_counts_as_talking(self):
        """快到十分钟自动静音时按下：重新算，不会几秒后又静音。"""
        self.run_js("clock+=599000;await refresh();assert.strictEqual(phase(),'listening');window.__tnTalk();await flush();clock+=5000;await refresh();assert.strictEqual(phase(),'listening');", before=PHONE)

    def test_only_this_site_can_make_the_app_listen(self):
        self.run_js(self.COME+'''
 await go('');const plain=posts.length;await go('');const usual=posts.length-plain;for(const code of ['1','',passcode(Math.floor(clock/6e4)-2),passcode(Math.floor(clock/6e4)+1)]){const before=posts.length;await go(code);assert.strictEqual(store['tower.voice.muted'],'1');assert.strictEqual(phase(),'muted');assert.strictEqual(posts.length-before,usual,code+JSON.stringify(posts.slice(before)))}''', before=PHONE+PASSCODE)

    def test_unlocking_long_after_does_not_listen(self):
        self.run_js(self.COME+'''
 server.m.running=false;app.locked=true;await go();clock+=300000;app.locked=false;window.__tnEarBack();await flush();assert.strictEqual(count('start'),0);assert.strictEqual(store['tower.voice.muted'],'1');''', before=PHONE+PASSCODE)

    def test_locked_app_listens_after_unlocking(self):
        self.run_js(self.COME+'''
 server.m.running=false;app.locked=true;await go();assert.strictEqual(count('start'),0);assert.strictEqual(store['tower.voice.muted'],'1');
 app.locked=false;window.__tnEarBack();await flush();
 for(const t of timers.splice(0))if(t?.[1]===100)t[0]();await flush();assert.strictEqual(count('start'),1);''', before=PHONE+PASSCODE)

    def test_tap_starts_the_front(self):
        self.run_js('''
 server.m.running=false;server.m.pane_id=null;await refresh();assert.strictEqual(phase(),'off');assert.strictEqual(open,0);const polls=asked.length;
 await refresh();assert.strictEqual(asked.length,polls);                                            // 没开就不反复问
 els.voice.value='xiaohei';server.hold.start=[];await tap();assert.strictEqual(phase(),'starting');assert.deepStrictEqual(ready.filter(one=>one.typed).map(one=>one.voice),['xiaohei']);await tap();assert.strictEqual(count('start'),1);      // Windows 念的声音同时叫起来
 server.m={...server.m,running:true,pane_id:'w1:p9'};server.hold.start[0](ok({}));delete server.hold.start;await flush();
 assert.deepStrictEqual(posts.find(p=>p[0]==='start')[1],{channel:'web'});assert.strictEqual(phase(),'listening');''')

    def test_box_says_what_it_is_doing(self):
        """在想时动手了，框里多一行正在干嘛，一直写到答完；没动手不写。用户自己收起了就不再弹。"""
        self.run_js('''
 const step=()=>els.step.textContent,due=async ms=>{const now=timers;timers=timers.map(t=>t&&t[1]===ms?null:t);for(const t of now)if(t&&t[1]===ms)await t[0]();await flush()},busy=words=>server.reply={turn:null,busy:true,spoken:'',...(words&&{step:words})};
 busy();server.heard={text:'打开接单'};await say();assert.ok(shown());await due(6000);assert.ok(!shown(),'想久了框先收起');
 await poll();assert.strictEqual(step(),'');assert.ok(!shown());busy('正在打开「接单」');await poll();assert.ok(shown(),'动手了要让他看到');assert.strictEqual(step(),'正在打开「接单」');assert.strictEqual(els.mine.textContent,'打开接单');
 await due(6000);await due(3000);assert.ok(shown(),'还在干活，框不收');
 busy();await poll();assert.strictEqual(step(),'正在打开「接单」','中间没带就留着，不一闪一闪');
 server.reply={turn:'t',busy:false,spoken:'打开了'};await poll();assert.strictEqual(step(),'');assert.strictEqual(els.answer.textContent,'打开了');ended();await flush();
 clock+=1000;busy('正在转给「管家」');await say();await poll();assert.strictEqual(step(),'正在转给「管家」');els.bubble.listeners.touchstart[0]({composedPath:()=>[],touches:[{clientY:200}]});els.bubble.listeners.touchmove[0]({cancelable:false,touches:[{clientY:150}]});assert.ok(!shown());
 busy('正在打开「额度」');await poll();assert.ok(!shown(),'他收起来了，别又弹');
 els.voice.value='xiaohei';els.voice.onchange();await flush();assert.ok(shown(),els.notice.textContent);els.notice.textContent='';await due(4000);assert.ok(!shown(),'收起后别的提示弹出来，到点照样收');
 server.reply={turn:'u',busy:false,spoken:'好了'};await poll();assert.ok(shown());assert.strictEqual(step(),'');ended();await flush();
 clock+=1000;busy();await say();await turn();els.bubble.hidden=true;busy('正在打开「接单」');await poll();assert.ok(shown(),'换了一页接着等，也写');assert.strictEqual(step(),'正在打开「接单」');''')

    def test_answer_follows_to_next_page(self):
        self.run_js('''
 server.reply={turn:null,busy:true,spoken:''};server.heard={text:'谁在等我'};await say();assert.strictEqual(phase(),'thinking');
 await turn();assert.strictEqual(phase(),'thinking');server.reply={turn:'t',busy:false,spoken:'论文在等你'};await poll();
 assert.deepStrictEqual(said,['论文在等你']);assert.strictEqual(els.mine.textContent,'谁在等我');assert.strictEqual(count('talk'),1);   // 接着等，不重发
 assert.ok(sure.includes('/voice/talk'));                                                           // 发出后马上换页也送得到
 ended();await turn();assert.strictEqual(phase(),'listening');assert.strictEqual(said.length,1);                                    // 念完了就不再念''')

    def test_speech_goes_on_from_where_it_stopped(self):
        self.run_js('''
 server.reply.spoken='有三个在等你。论文等你看图，管家等你定颜色。';await say();await poll();
 Object.assign(voices.at(-1),{currentTime:5,duration:10});await turn();assert.deepStrictEqual(said.slice(1),['论文等你看图，管家等你定颜色。']);assert.strictEqual(phase(),'speaking');
 await tap();assert.strictEqual(phase(),'listening');await turn();assert.strictEqual(said.length,2);                                // 自己打断的不续
 clock+=1000;await say();await poll();Object.assign(voices.at(-1),{currentTime:9.8,duration:10});await turn();assert.strictEqual(said.length,3);   // 差不多念完了
 clock+=1000;await say();await poll();Object.assign(voices.at(-1),{currentTime:37,duration:40});await turn();assert.deepStrictEqual(said.slice(4),['管家等你定颜色。']);   // 长句最后还剩三秒：接着念
 await tap();
 clock+=1000;await say();await poll();await leave();clock+=61000;await boot();assert.strictEqual(said.length,6);                      // 过了一分钟不再补''')

    def test_nothing_left_over_for_next_page(self):
        self.run_js('''
 server.reply.spoken='。';await say();await poll();await turn();assert.strictEqual(phase(),'listening');                           // 没当成对它说的：下一页不再等
 clock+=1000;server.reply.spoken='论文在等你';await say();await poll();Object.assign(voices.at(-1),{currentTime:9.5,duration:10});
 await turn();assert.strictEqual(said.length,1);                                                                                 // 末尾没有标点，也算念完了
 clock+=1000;server.reply={turn:null,busy:true,spoken:''};await say();server.m.pane_id='w1:p9';await turn();assert.strictEqual(phase(),'listening');   // 前台换过了：旧问题等不到回答''')

    def test_result_not_spoken_yet_is_returned_on_leave(self):
        self.run_js('''
 server.hold.tts=[];server.m.news={ids:['a'],text:'论文好了'};await refresh();assert.deepStrictEqual(said,['论文好了']);server.m.news=null;
 for(const fn of wins.pagehide)fn();assert.ok(back().includes('a'));await flush();clock+=300;await boot();          // 离开的当下就还，等不到后面
delete server.hold.tts;assert.strictEqual(said.length,1);                             // 由服务端再给，不从两头念两遍
 server.m.news={ids:['b'],text:'图好了'};await refresh();assert.strictEqual(phase(),'speaking');server.m.news=null;assert.strictEqual(shown(),true);
 Object.assign(voices.at(-1),{currentTime:0,duration:10});await turn();assert.deepStrictEqual(said.slice(1),['图好了','图好了']);assert.ok(!back().includes('b'));''')

    def test_does_not_grab_from_others(self):
        self.run_js('''
 const first=mine();await turn();assert.notStrictEqual(mine(),first);assert.strictEqual(phase(),'listening');                         // 自己上一页：直接接手
 await leave();server.m.active='phone';server.locked=true;const claims=count('ear');await boot();
 assert.strictEqual(phase(),'elsewhere');assert.strictEqual(open,0);assert.strictEqual(count('ear'),claims);await refresh();assert.strictEqual(count('ear'),claims);
 server.m.active=null;await refresh();assert.strictEqual(count('ear'),claims);server.locked=false;await refresh();assert.strictEqual(phase(),'listening');   // 确认走了才接
 server.m.active='phone';await refresh();assert.strictEqual(phase(),'elsewhere');await tap();assert.strictEqual(phase(),'listening');''')

    def test_second_window_does_not_take_the_first(self):
        self.run_js('''
 const first=mine();await boot();assert.strictEqual(phase(),'elsewhere');assert.strictEqual(mine(),first);await refresh();assert.strictEqual(mine(),first);   // 上一页没关：是另开的窗口
 store['tower.voice.resting']=first;await refresh();assert.strictEqual(phase(),'listening');assert.notStrictEqual(mine(),first);                          // 用户从那个窗口走到这个窗口：跟着过来''')

    def test_hands_over_when_out_of_sight(self):
        self.run_js('''
 const gone=()=>posts.filter(p=>p[0]==='ear'&&p[1].leave).length;document.hidden=true;await refresh();assert.strictEqual(open,0);assert.strictEqual(gone(),1);
 server.m.active=null;document.hidden=false;await refresh();assert.strictEqual(phase(),'listening');
 server.m.active='other';server.locked=true;await refresh();assert.strictEqual(phase(),'elsewhere');document.hidden=true;await refresh();assert.strictEqual(gone(),1);   // 不是自己占的不去让
 server.m.active=null;server.locked=false;document.hidden=false;await refresh();assert.strictEqual(phase(),'listening');                                    // 回到眼前看到空着：马上接
 server.reply={turn:null,busy:true,spoken:''};await say();document.hidden=true;await refresh();assert.strictEqual(gone(),1);                             // 还在等回答：先占着，不然念不出来
 server.reply={turn:'t',busy:false,spoken:'论文在等你'};await poll();assert.deepStrictEqual(said,['论文在等你']);''')

    def test_stops_listening_in_other_apps(self):
        self.run_js('''
 await look(false);assert.strictEqual(phase(),'away');assert.strictEqual(open,0);await refresh();assert.strictEqual(open,0);                             // 窗口还看得见也不收音
 await turn();assert.strictEqual(open,0);assert.strictEqual(phase(),'away');                                                                            // 页面自己重开也一样
 await look(true);assert.strictEqual(phase(),'listening');assert.strictEqual(open,1);await tap();assert.strictEqual(phase(),'listening');                 // 点圆钮回来：是回来，不是静音
 clock+=1000;await tap();assert.strictEqual(phase(),'muted');clock+=1000;await tap();
 for(const fn of wins.blur)fn();await look(true);assert.strictEqual(phase(),'listening');for(const fn of wins.blur)fn();timers.forEach(t=>t&&t[1]===0&&t[0]());assert.strictEqual(phase(),'listening');                                                                   // 点进页面里的小窗不算离开
 server.m.active='phone';await refresh();await look(false);server.m.active=null;await refresh();await refresh();assert.notStrictEqual(mine(),null);assert.strictEqual(server.m.active,null);   // 人不在这儿：空着也不接''')

    def test_phone_page_restored_after_the_unlock(self):
        self.run_js('''
 const old=[...wins.pageshow];app.error='locked';app.locked=true;window.__tnVoiceLock();await flush();assert.strictEqual(phase(),'away');await leave();   // 上着锁换了页，解锁只告诉新页面
 for(const fn of old)fn({persisted:true});await flush();assert.strictEqual(phase(),'away');assert.strictEqual(app.open,0);await leave();                    // 还锁着就滑回来：照样不听
 app.error='';app.locked=false;for(const fn of old)fn({persisted:true});await flush();await refresh();assert.strictEqual(phase(),'listening');assert.strictEqual(app.open,1);''', before=PHONE)

    def test_phone_app_keeps_listening_without_focus(self):
        self.run_js('''
 assert.strictEqual(phase(),'listening');focused=false;window.__tnVoiceAway=1;await look(false);await refresh();assert.strictEqual(phase(),'listening');assert.strictEqual(app.open,1);   // 手机网页常常报没焦点
 await turn();assert.strictEqual(phase(),'listening');await talk();assert.strictEqual(count('heard'),1);await poll();assert.strictEqual(phase(),'speaking');
 document.hidden=true;await refresh();assert.strictEqual(app.open,0);''', before=PHONE)

    def test_left_before_the_button_was_ready(self):
        self.run_js('''
 await leave();focused=false;window.__tnVoiceAway=1;await boot();assert.strictEqual(phase(),'away');assert.strictEqual(open,0);await look(true);assert.strictEqual(phase(),'listening');
 await leave();focused=false;window.__tnVoiceAway=0;await boot();assert.strictEqual(phase(),'listening');''')     # 没见过离开、只是浏览器报没焦点：照常听，免得一直不听
        self.assertIn('__tnVoiceAway=1', mini.LOADER)

    def test_other_window_takes_over_after_the_answer(self):
        self.run_js('''
 server.reply={turn:null,busy:true,spoken:''};await say();await look(false);assert.notStrictEqual(store['tower.voice.resting'],mine());               // 还在等回答：不让
 server.reply={turn:'t',busy:false,spoken:'论文在等你'};await poll();assert.deepStrictEqual(said,['论文在等你']);ended();await flush();
 assert.strictEqual(store['tower.voice.resting'],mine());                                                                                             // 答完就让''')

    def test_mute_follows_between_windows(self):
        self.run_js('''
 await look(false);server.m.active='b';await refresh();store['tower.voice.resting']='b';store['tower.voice.muted']='1';                                   // 另一个窗口接过去后静了音
 await look(true);assert.strictEqual(phase(),'muted');assert.strictEqual(open,0);
 await tap();assert.strictEqual(phase(),'listening');await look(false);clock+=700000;await look(true);assert.strictEqual(phase(),'muted');                 // 离开太久也算没说话''')

    def test_checks_whose_turn_before_opening_again(self):
        self.run_js('''
 await look(false);server.m.active='phone';server.locked=true;const before=opened;await look(true);assert.strictEqual(opened,before);assert.strictEqual(phase(),'elsewhere');''')

    def test_late_reply_from_before_leaving_does_not_count(self):
        self.run_js('''
 for(const [go,come] of [[()=>look(false),()=>look(true)],[()=>{document.hidden=true;return refresh()},()=>{document.hidden=false;return refresh()}]]){
  server.locked=false;server.m.active=null;await tap();if(phase()!=='listening')await tap();clock+=1000;
  server.hold.m=[];await refresh();const old={...server.m};await go();server.m.active='phone';server.locked=true;const before=opened;
  await come();const late=server.hold.m.shift();delete server.hold.m;late(ok({...old,active:null}));await flush();
  assert.strictEqual(opened,before);assert.strictEqual(phase(),'elsewhere')}''')      # 离开前发出的查询晚到：不能凭它开麦

    def test_keeps_asking_when_the_first_try_failed(self):
        self.run_js('''
 server.reply={turn:null,busy:true,spoken:''};await say();await leave();clock+=300;server.down=true;await boot();assert.strictEqual(open,0);
 server.down=false;server.reply={turn:'t',busy:false,spoken:'论文在等你'};await refresh();assert.strictEqual(phase(),'thinking');await poll();assert.deepStrictEqual(said,['论文在等你']);
 ended();clock+=1000;await refresh();assert.strictEqual(phase(),'listening');
 server.reply={turn:null,busy:true,spoken:''};await say();await leave();clock+=300;server.down=true;await boot();await look(false);
 server.down=false;await look(true);assert.strictEqual(phase(),'thinking');''')      # 换页赶上服务重启：恢复后照样接着答、接着听；中途切走再回来也一样

    def test_back_button_restores_the_page_and_goes_on(self):
        self.run_js('''
 server.reply={turn:null,busy:true,spoken:''};await say();await leave();assert.strictEqual(open,0);clock+=300;
 for(const fn of wins.pageshow)fn({persisted:true});await flush();assert.strictEqual(phase(),'thinking');                                               // 浏览器原样恢复的页面也接着等
 server.reply={turn:'t',busy:false,spoken:'论文在等你'};await poll();assert.deepStrictEqual(said,['论文在等你']);ended();clock+=1000;await refresh();assert.strictEqual(phase(),'listening');
 server.m.running=false;server.m.pane_id=null;await turn();const older=[...wins.pageshow];await leave();                                                    // 这一页打开时前台没开；去下一页开了、问了，再按返回
 server.m.running=true;server.m.pane_id='w1:p9';server.reply={turn:null,busy:true,spoken:''};await boot();await say();assert.strictEqual(phase(),'thinking');await leave();
 for(const fn of older)fn({persisted:true});await flush();assert.strictEqual(phase(),'thinking');''')

    def test_restored_page_knows_the_user_has_left(self):
        self.run_js('''
 const older=[...wins.pageshow],again=[...wins.focus];await leave();await boot();await look(false);await leave();                                            // 按了返回，页面恢复前就切去别的软件
 for(const fn of older)fn({persisted:true});await flush();assert.strictEqual(phase(),'away');assert.strictEqual(open,0);
 focused=true;for(const fn of again)fn();await flush();assert.strictEqual(phase(),'listening');''')

    def test_first_use_wakes_the_pages_already_open(self):
        for back in ('document.hidden=true;await refresh();document.hidden=false;await refresh();', 'await look(false);await look(true);'):
            self.run_js(f'''
 assert.strictEqual(phase(),'off');store['tower.voice.here']='1';{back}assert.strictEqual(phase(),'listening');''', here=False)      # 在别的页面头一次开了语音

    def test_answer_survives_a_short_outage(self):
        self.run_js('''
 server.reply={turn:null,busy:true,spoken:''};await say();const again=async()=>{timers.forEach((t,i)=>{if(t&&t[1]===2000){timers[i]=null;t[0]()}});await flush()};
 server.cut=true;await poll();assert.strictEqual(phase(),'thinking');await again();assert.strictEqual(phase(),'thinking');                                  // 服务重启的几秒：接着等
 server.cut=false;server.reply={turn:'t',busy:false,spoken:'论文在等你'};await again();assert.deepStrictEqual(said,['论文在等你']);ended();
 clock+=1000;server.reply={turn:null,busy:true,spoken:''};await say();server.cut=true;clock+=181000;await poll();assert.notStrictEqual(phase(),'thinking');''')   # 一直连不上也有个头

    def test_notices_a_front_opened_elsewhere(self):
        self.run_js('''
 server.m.running=false;server.m.pane_id=null;await turn();assert.strictEqual(phase(),'off');server.m.running=true;server.m.pane_id='w1:p9';
 await refresh();assert.strictEqual(phase(),'off');for(let i=0;i<5;i++)await refresh();assert.strictEqual(phase(),'listening');''')                          # 前台重开的空档查到没开：半分钟内自己发现

    def test_stops_when_tower_is_unreachable(self):
        self.run_js('''
 server.down=true;for(let i=0;i<2;i++){clock+=5000;await refresh()}assert.strictEqual(open,0);assert.strictEqual(phase(),'lost');                         // 12 秒后别处会接手，之前就要放开
 server.down=false;clock+=5000;await refresh();assert.strictEqual(phase(),'listening');
 server.down=true;clock+=5000;await refresh();assert.strictEqual(phase(),'listening');''')                                                                # 只断一下（比如重启）不受影响

    def test_old_leftover_is_not_kept_alive(self):
        self.run_js('''
 server.reply.spoken='有三个在等你。论文等你看图。';await say();await poll();Object.assign(voices.at(-1),{currentTime:1,duration:10});await leave();
 for(let i=0;i<4;i++){clock+=20000;server.hold.m=[];await boot();await leave()}delete server.hold.m;await boot();assert.strictEqual(said.length,1);   // 没接上就又换页：不重新计时''')

    def test_result_goes_back_only_once(self):
        self.run_js('''
 server.hold.tts=[];server.m.news={ids:['a'],text:'论文好了'};await refresh();server.m.news=null;await leave();await flush();assert.deepStrictEqual(back(),['a']);
 clock+=300;await boot();server.hold.told=[];server.m.news={ids:['b'],text:'图好了'};await refresh();server.m.news=null;assert.strictEqual(said.length,1);
 await leave();assert.deepStrictEqual(back(),['a','b']);                                                                                              // 刚领还没确认就走：也要还''')

    def test_fallback_voice_goes_on_too(self):
        self.run_js('''
 server.dumb=true;window.speechSynthesis.cancel=()=>{};await say();await poll();assert.strictEqual(aloud.length,1);await turn();assert.strictEqual(aloud.length,2);
 aloud.at(-1).onend();await turn();assert.strictEqual(aloud.length,2);''')

    def test_silence_adds_up_across_pages(self):
        self.run_js('''
 clock+=360000;await turn();assert.strictEqual(phase(),'listening');clock+=300000;await turn();assert.strictEqual(phase(),'muted');assert.strictEqual(open,0);
 await turn();assert.strictEqual(phase(),'muted');await tap();assert.strictEqual(phase(),'listening');await turn();assert.strictEqual(phase(),'listening');
 await tap();assert.strictEqual(phase(),'muted');await turn();assert.strictEqual(phase(),'muted');''')

    def test_confirm_in_the_bubble(self):
        self.run_js('''
 server.m.pending={id:'x',name:'论文',text:'部署'};await refresh();assert.ok(shown());assert.ok(!els.confirm.hidden);assert.ok(els.confirmText.textContent.includes('部署'));
 server.m.pending=null;await els.accept.onclick();await flush();assert.deepStrictEqual(posts.findLast(p=>p[0]==='confirm')[1],{id:'x',accept:true});assert.strictEqual(els.answer.textContent,'已发给论文');''')

    def test_choices_follow_from_voice_page(self):
        self.run_js('''
 store['tower.voice.sound']='xiaoxiao';await turn();assert.strictEqual(els.voice.value,'xiaoyi');                 // 换默认声音以前记下的不再算数
 els.voice.value='yunxi';els.voice.onchange();els.voice.value='';                                              // 重选的要记得住
 store['tower.voice.auto']='0';await turn();await say();await poll();
 assert.deepStrictEqual(said,[]);assert.ok(shown());assert.strictEqual(els.answer.textContent,'答');assert.strictEqual(els.voice.value,'yunxi');
 server.m.tell=false;server.m.news={ids:['a'],text:'论文好了'};await refresh();assert.strictEqual(els.answer.textContent,'论文好了');
 await turn();assert.ok(!shown());''')

    def test_unsure_words_can_be_fixed(self):
        self.run_js('''
 server.heard={text:'让论文','unsure':true};await say();assert.ok(shown());assert.ok(!els.typed.hidden);assert.strictEqual(els.words.value,'让论文');assert.strictEqual(count('talk'),0);
 els.words.value='让论文继续';els.typed.onsubmit({preventDefault(){}});await flush();assert.strictEqual(posts.findLast(p=>p[0]==='talk')[1].text,'让论文继续');''')

    def test_phone_channel_leads_to_voice_page(self):
        self.run_js('''
 server.m.channel='phone';await turn();assert.strictEqual(phase(),'phone');assert.strictEqual(open,0);await tap();assert.strictEqual(location.href,'/voice');''')

    def test_box_shows_words_not_tips(self):
        """平时框里只有说的话和回答；没话不弹空框，出了要他管的事才写一句。"""
        self.run_js('''
 await say();assert.ok(shown());assert.strictEqual(els.hint.textContent,'');await poll();assert.strictEqual(phase(),'speaking');assert.strictEqual(els.hint.textContent,'');assert.ok(els.orb.title,'鼠标停在圆钮上还看得到');
 ended();clock+=1000;await refresh();assert.strictEqual(els.hint.textContent,'');
 server.m.pending={id:'p',name:'论文',text:'合并'};els.answer.textContent='给论文发「合并」，涉及合并，确认吗？';await refresh();assert.ok(els.answer.hidden,'要发的话只写一遍');assert.strictEqual(els.why.textContent,'涉及合并');els.answer.textContent='别的话';await refresh();assert.ok(!els.answer.hidden);assert.strictEqual(els.why.textContent,'涉及合并','中间说了别的，原因不变');server.m.pending={id:'q',name:'论文',text:'删掉'};await refresh();assert.strictEqual(els.why.textContent,'这句要发吗？');
 server.m.pending=null;await refresh();assert.ok(!els.answer.hidden);
 els.bubble.hidden=true;els.mine.textContent=els.answer.textContent=els.draft.textContent='';els.orb.onclick();await flush();assert.ok(!shown(),'没话时点圆钮不弹空框');''')

    def test_tapping_still_tells_what_is_wrong(self):
        """框平时不弹，但麦克风没给权限这种事，点圆钮要说清楚。"""
        self.run_js('''
 navigator.mediaDevices.getUserMedia=async()=>{throw Object.assign(new Error('x'),{name:'NotAllowedError'})};await turn();await flush();assert.strictEqual(phase(),'denied');assert.ok(!shown(),'自己不弹');
 await tap();await flush();assert.strictEqual(phase(),'denied');assert.ok(shown());assert.ok(els.hint.textContent,'写着怎么办');''')

    def test_box_is_only_there_while_someone_talks(self):
        """圆钮一直在，框只在说话、回答时才有：上回的话还留着，点圆钮、重新开始听都不把它翻出来；出了要他管的事才弹。"""
        self.run_js('''
 await say();assert.ok(shown());await poll();assert.ok(shown());ended();for(let i=0;i<4&&shown();i++){clock+=6000;timers.forEach((t,i)=>{if(t&&t[1]<=6000&&t[1]>=3000){timers[i]=null;t[0]()}})}assert.ok(!shown(),'念完就收');
 assert.strictEqual(els.answer.textContent,'答');await tap();assert.strictEqual(phase(),'muted');assert.ok(!shown(),'点一下停');await tap();assert.strictEqual(phase(),'listening');assert.ok(!shown(),'再点一下开始听');
 server.m.running=false;await refresh();assert.ok(!shown());await tap();assert.strictEqual(count('start'),1);assert.ok(!shown(),'叫醒前台');server.m.running=true;await turn();assert.strictEqual(phase(),'listening');assert.ok(!shown(),'换一页');
 clock+=1000;await say();assert.ok(shown(),'开口了才有');''')

    def test_box_with_his_words_does_not_jump(self):
        """结果框还开着他就开口：框里换成他正说的话，点了不跳、线也收起；不是人话，还原以后照样能跳。"""
        self.run_js('''
 const voice=async(level,n)=>{for(let i=0;i<n;i++){clock+=100;chunk(level);await flush()}},opened=[];window.__tnOpenLater=url=>{opened.push(url);return true};
 server.m.news={ids:['n1'],text:'论文完成了',links:[{title:'论文',url:'/s/w1:p4'}]};clock+=1000;await refresh();server.m.news=null;ended();await flush();assert.strictEqual(els.bar.hidden,false);
 clock+=1000;app.text='嗯';await voice(.1,5);assert.strictEqual(els.mine.textContent,'嗯');els.bead.onclick();assert.deepStrictEqual(opened,[]);assert.strictEqual(els.bar.hidden,true);
 app.text='';await voice(0,12);assert.strictEqual(els.answer.textContent,'论文完成了');els.bead.onclick();assert.deepStrictEqual(opened,['/s/w1:p4']);''', before=PHONE)

    def test_result_box_leaves_by_itself(self):
        """鼠标停在框上点过去看，框一收就收不到「离开」：下一条结果照样到点自己收；真在看的（鼠标还在动）不收。"""
        self.run_js('''
 const on=kind=>{for(const fn of els.bubble.listeners[kind]||[])fn({})},later=async ms=>{for(let gone=0;gone<ms;gone+=1000){clock+=1000;for(const [i,t] of timers.entries())if(t&&t[1]>=3000&&t[1]<=9000){t.due??=clock-1000+t[1];if(clock>=t.due){timers[i]=null;t[0]()}}}await flush()};
 const kids=[];els.jumps={hidden:true,children:kids,set textContent(v){if(!v)kids.length=0},append(...items){kids.push(...items)}};
 const roll=async ms=>{for(let gone=0;gone<ms;gone+=200){clock+=200;for(const [i,t] of [...timers.entries()])if(t&&t[1]===200){timers[i]=null;t[0]()}}await flush()};
 let n=0;const news=async(text,url)=>{server.m.news={ids:['n'+n++],text,links:[{title:text,url}]};clock+=1000;await refresh();server.m.news=null;ended();await flush()};
 await news('论文完成了','/s/w1:p4');assert.ok(shown());assert.strictEqual(els.bar.hidden,false);on('pointerenter');els.bead.onclick();await flush();assert.ok(!shown());
 clock+=2000;await news('截图工具停下了','/s/w1:p1');await roll(8000);assert.ok(shown());assert.ok(!els.bar.still);await roll(2000);assert.ok(!shown(),'没人碰它，线走完就收');
 await news('又一条','/s/w1:p4');await roll(4000);for(let i=0;i<4;i++){on('pointermove');await roll(6000)}assert.ok(shown(),'鼠标还在上面动，正看着');assert.ok(els.bar.still);on('pointerleave');await roll(3000);assert.ok(shown(),'停住的那段不算');assert.ok(!els.bar.still);await roll(3000);assert.ok(!shown());
 await news('再一条','/s/w1:p4');on('pointerenter');await roll(26000);assert.ok(!shown(),'鼠标扔在那里不动，也不能一直占着');''')

    def test_words_can_be_put_away(self):
        """在框上划一下就收，等点头的事收不掉。"""
        self.run_js('''
 const hover=()=>{for(const kind of ['pointerenter','pointermove'])for(const fn of els.orb.listeners[kind]||[])fn({pointerType:'mouse',button:0,screenX:9,screenY:9,clientX:9,clientY:9,preventDefault(){}});timers.forEach((t,i)=>{if(t&&t[1]===600){timers[i]=null;t[0]()}})};
 let held=0;const swipe=(from,to,on)=>{held=0;els.bubble.listeners.touchstart[0]({touches:[{clientY:from}],composedPath:()=>on?[on,els.bubble]:[els.bubble]});els.bubble.listeners.touchmove[0]({touches:[{clientY:to}],cancelable:true,preventDefault(){held++}})};
 await say();await poll();assert.ok(shown());swipe(90,40);assert.ok(!shown());assert.strictEqual(phase(),'speaking');           // 只收字，照样念
 ended();clock+=1000;await say();await poll();assert.ok(shown());swipe(90,80);assert.ok(shown());assert.strictEqual(held,1,'不拦的话浏览器当成滚动，划到一半就断');swipe(90,40);assert.ok(!shown());
 ended();clock+=1000;await say();await poll();swipe(40,43);assert.strictEqual(held,0,'手抖一下还是点');swipe(40,90);assert.ok(!shown(),'往下划回球那边也收');
 ended();clock+=1000;await say();await poll();Object.assign(els.answer,{id:'answer',scrollHeight:900,clientHeight:300,scrollTop:0});swipe(90,20,els.answer);assert.ok(shown(),'字多时是在翻看');assert.strictEqual(held,0);
 els.answer.scrollTop=600;swipe(40,90,els.answer);assert.ok(shown());assert.strictEqual(held,0,'往回翻不能拦');els.answer.scrollTop=0;swipe(40,90,els.answer);assert.ok(!shown(),'翻到头了再往下划就收');els.bubble.hidden=false;els.answer.scrollTop=600;swipe(90,20,els.answer);assert.ok(!shown(),'看到底了再划就收');hover();assert.ok(!shown(),'没人说话，鼠标停在球上也不弹');
 server.m.pending={id:'p',name:'论文',text:'合并'};await refresh();swipe(90,20);assert.ok(shown());
 let taps=0;const was=els.orb.onclick;els.orb.onclick=()=>{taps++};els.bead.onclick();assert.strictEqual(taps,0,'等确认时点到空白');
 server.m.pending=null;await refresh();els.words.value='改一半';els.bead.onclick();assert.strictEqual(taps,0,'改字时点到空白');els.words.value='';els.bead.onclick();assert.strictEqual(taps,0,'平时点框也不开口：只有小球管说话');els.orb.onclick=was;''')

    def test_words_stay_put_when_a_page_moves_the_orb(self):
        """壳一旦有自己的位置，文字框就会跟着圆钮跑。"""
        shell = mini.CSS.split(':host{')[1].split('}')[0]
        self.assertIn('display:contents', shell)
        for owner in ('#bubble{', '#orb{'):
            self.assertIn(owner+'position:fixed', mini.CSS)
        self.assertNotRegex(mini.CSS.split('#bubble{')[1].split('}')[0], r'--(x|y)\b')

    def test_the_box_stretches_when_words_come_in(self):
        """框开着时字变多：从原来那么大接着长，靠窗口边的不会跳到别处；字没变、收着的时候不动。只缩放，不碰宽高。"""
        self.run_js('''
 const grown=[],moves=[];let runs=[],mid={a:1,d:1,e:0,f:0};global.ResizeObserver=class{constructor(fn){grown.push(fn)}observe(){}disconnect(){}};
 global.DOMMatrix=class{constructor(text){Object.assign(this,text==='none'?{a:1,d:1,e:0,f:0}:mid)}};global.getComputedStyle=()=>({transform:'matrix'});
 els.bubble.getAnimations=()=>[];els.bubble.children=[els.bead];els.bubble.getBoundingClientRect=els.bead.getBoundingClientRect=()=>({left:0,top:0,width:0});els.bead.getAnimations=()=>runs;els.bead.animate=(frames,how)=>{moves.push(frames);runs=[{id:how.id,playState:'running',cancel(){runs=[]}}]};
 await boot();assert.ok('desk' in els.host.attrs);els.bubble.hidden=false;let x=640,now=[0,0];els.orb.getBoundingClientRect=()=>({left:x-22,top:8,width:44,height:44});
 const size=(w,h)=>{now=[w,h];els.bubble.offsetWidth=w;els.bubble.offsetHeight=h;grown.at(-1)()},last=()=>{const [from,to]=moves.at(-1);assert.deepStrictEqual([Object.keys(from),to],[['transform'],{transform:'none'}]);const [l,t,a,d]=from.transform.match(/-?[\\d.]+(?:e-?\\d+)?/g).map(Number);return [a*now[0],d*now[1],l,t].map(Math.round)};
 size(0,0);size(240,56);assert.strictEqual(moves.length,0,'从球里长出来那一下另有动效');
 size(420,88);assert.deepStrictEqual(last(),[240,56,90,0]);
 mid={a:.8,d:.75,e:30,f:0};size(420,120);assert.deepStrictEqual(last(),[336,66,30,0],'正长着又来字：从眼下这么大接着长');
 runs=[];size(420,120);assert.strictEqual(moves.length,2,'大小没变');
 els.host.toggleAttribute('up',true);size(420,150);assert.deepStrictEqual(last(),[420,120,0,30],'下半屏往上长');els.host.toggleAttribute('up',false);
 x=40;runs=[];size(240,56);runs=[];size(420,88);assert.deepStrictEqual(last(),[240,56,0,0],'贴着左边：左边不动，往右长');
 const was=moves.length;runs=[];els.bubble.hidden=true;size(420,120);assert.strictEqual(moves.length,was,'正收着，不抢');els.bubble.hidden=false;
 runs=[];size(0,0);size(240,56);assert.strictEqual(moves.length,was,'收起再开，不从上回那么大接着长');
 phoneSize();await boot();els.bubble.hidden=false;size(0,0);size(240,56);runs=[];size(378,88);assert.strictEqual(moves.length,was+1,'手机上也一样');''')

    def test_buttons_above_the_composer_are_all_in_the_way_list(self):
        """输入框上面会冒出来的带按钮的条：盖住「转后台」「停止」「允许」，点它们就成了点语音。"""
        rivals = mini.JS.split("const RIVALS='")[1].split("'")[0].split(',')
        for bar in ('#act', '#cfm', '#appr', '#atts', '#bgrun', '#say'):
            self.assertIn(bar, rivals)
            self.assertIn(f'id="{bar[1:]}"', SAY + background.render({'command': 'sleep 60', 'elapsed': '30s'}))

    def test_sits_at_the_top_middle_on_a_computer(self):
        """每页一个固定位置，会话页在对话正中：标题长短、有没有按钮都不挪；只有窗口、栏位变了才重新定，平时不定时去量。"""
        self.run_js('''
 let tell=null,looks=0,watched=[],grown=null;global.MutationObserver=class{constructor(fn){this.fn=fn}observe(one){if(one===document.body)grown=this.fn}};global.ResizeObserver=class{constructor(fn){this.first=!tell;tell??=fn}observe(one){if(this.first)watched.push(one)}disconnect(){if(this.first)watched=[]}};
 let banner=null,pane=null,full=()=>true;const page={},at=()=>[els.host.style['--mid'],els.host.style['--t']],again=()=>{for(const fn of wins.resize)fn()};
 const area=(id,left,width,name='')=>({id,className:name,getBoundingClientRect:()=>{looks++;return {left,right:left+width,width}}}),title={getBoundingClientRect:()=>({left:437})};
 const pick=document.querySelector;document.querySelector=q=>q in page?page[q]:q.startsWith('.tn-wl')?banner:q==='.head>.hl'?title:q==='.sp-in'?pane:pick(q);
 document.elementsFromPoint=x=>[{closest:()=>full(x),childNodes:[]}];                                   // 顶栏上到处是按钮也不挪
 page['#chat']=area('chat',371,749);page['#main']=area('main',371,909);
 await boot();again();assert.deepStrictEqual(at(),['746px','5px']);assert.ok(els.host.attrs.desk);assert.strictEqual(els.host.style['--y'],undefined);assert.strictEqual(root['--orb-cut'],'277px','标题到小球左边为止');
 assert.deepStrictEqual(watched,[page['#chat']]);const before=looks;for(let i=0;i<5;i++)await every();assert.strictEqual(looks,before,'平时不去量');
 page['#chat']=area('chat',371,1000);tell();assert.strictEqual(at()[0],'871px','收起右栏就跟着居中');
 page['#chat']=area('chat',371,600);tell();assert.deepStrictEqual(at(),['671px','52px'],'太窄，正中间是按钮：放到顶栏下面');assert.strictEqual(root['--orb-cut'],undefined);
 banner={getBoundingClientRect:()=>({bottom:104})};grown();assert.deepStrictEqual(at(),['671px','116px'],'别压着掉登录提醒');assert.ok(watched.includes(banner),'提醒收起时要跟着回去');
 window.innerWidth=global.innerWidth=1440;page['#chat']=area('chat',371,649);pane={getBoundingClientRect:()=>({left:1020,width:420})};full=x=>x<1010||x>1330;again();const [x,t]=[parseInt(at()[0]),at()[1]];assert.strictEqual(t,'5px','右边开着功能格：放进格子的标题栏');assert.ok(x-32>=1010&&x+32<=1330,x);
 full=()=>true;again();assert.strictEqual(at()[1],'116px','格子标题栏也没空：还是放到顶栏下面');
 delete page['#chat'];page['#main']=null;pane=banner=null;
 page['.st-center']=area('',308,1132,'st-center');again();assert.deepStrictEqual(at(),['990px','5px'],'管家页中间是标签：放在标签右边');page['.st-center']=area('',308,832,'st-center');tell();assert.strictEqual(at()[0],'990px','管家页切到健康、理财，右边多一栏也不挪');
 page['.st-center']=null;page['header.bar']=area('',64,896);again();assert.strictEqual(at()[0],'512px','看板右边开着总管：按左边这块顶栏算');
 page['header.bar']=area('',0,0);again();assert.strictEqual(at()[0],'752px','没有顶栏的按整页算');''')

    def test_moves_up_the_moment_a_bar_appears_above_the_composer(self):
        self.run_js('''
 let grew=null,watched=[];global.ResizeObserver=class{constructor(fn){this.first=!grew;grew??=fn}observe(el){if(this.first)watched.push(el)}disconnect(){if(this.first)watched=[]}};      // 第二个盯的是文字框自己
 const chat={},other={};let now=chat;document.getElementById=id=>id==='chat'?now:null;
 const bar=top=>({id:'say',getBoundingClientRect:()=>({left:0,right:390,top,bottom:770,width:390,height:770-top})});
 phoneSize();composer=bar(620);await turn();assert.deepStrictEqual(watched,[chat]);assert.strictEqual(els.host.style['--y'],'236px');
 composer=bar(600);grew();assert.strictEqual(els.host.style['--y'],'256px');assert.strictEqual(watched.length,1);   // 不等 5 秒那一轮，也不重复盯
 now=other;grew();assert.deepStrictEqual(watched,[other]);now=null;grew();assert.deepStrictEqual(watched,[]);          // 换会话、离开会话都跟上
 const framed={},inside={addEventListener(){},querySelectorAll:()=>[],getElementById:()=>framed};
 frames=[{contentDocument:inside,getBoundingClientRect:()=>({left:0,top:0,width:480,height:860})}];grew();assert.deepStrictEqual(watched,[framed]);   // 管家页的对话嵌在小窗里，一样盯''')

    def test_waiting_card_buttons_make_way_for_the_orb(self):
        """窗口不宽时圆钮正好落在「在等你」最后一条的「解释」上：告诉页面往左让多少；没压着就不让。"""
        self.run_js('''
 global.ResizeObserver=class{observe(){}disconnect(){}};let edge=358,left=0,sets=0;const vars={};phoneSize();
 const line=()=>({getBoundingClientRect:()=>({right:edge,width:edge&&500})}),hidden={getBoundingClientRect:()=>({right:0,width:0})};
 const chat={style:{getPropertyValue:k=>vars[k]||'',setProperty(k,v){sets++;vars[k]=v}},querySelectorAll:q=>q==='#tpa .awbtn-controls'?[hidden,line()]:[],ownerDocument:{defaultView:{get frameElement(){return left?{getBoundingClientRect:()=>({left})}:null}}}};
 document.getElementById=id=>id==='chat'?chat:null;const gap=()=>vars['--orb-gap']||'';
 await turn();assert.strictEqual(els.host.style['--x'],'18px');assert.strictEqual(gap(),'34px');            // 圆钮左边在 328，再留 4
 const once=sets;await every();assert.strictEqual(sets,once);                                              // 没变就不重写
 edge=300;await every();assert.strictEqual(gap(),'');                                                      // 没压着：不用让
 left=60;await every();assert.strictEqual(gap(),'36px');left=0;edge=358;await every();assert.strictEqual(gap(),'34px');      // 嵌在小窗里：加上小窗的位置
 window.innerWidth=global.innerWidth=1280;for(const fn of wins.resize)fn();assert.strictEqual(gap(),'','电脑上在顶栏，不用让');''')

    def test_same_spot_on_every_phone_page(self):
        self.run_js('''
 window.innerWidth=global.innerWidth=390;window.innerHeight=global.innerHeight=844;lowest=158;const at=()=>[els.host.style['--x'],els.host.style['--y']],spot=['18px','158px'];
 const box=(id,top,height)=>({id,getBoundingClientRect:()=>({left:0,right:390,top,bottom:top+height,width:390,height})});
 for(const one of [null,box('say',721,49),box('stbar',772,30),box('td-tab',690,46),box('tn',740,104)]){composer=one;await turn();assert.deepStrictEqual(at(),spot,one?.id)}      // 平常的输入栏、底栏：都不动
 const list={isConnected:true,scrollTop:0,scrollHeight:2000,clientHeight:800};for(const fn of docs.touchmove||[])fn({});for(const top of [20,300,900]){list.scrollTop=top;for(const fn of docs.scroll||[])fn({target:list})}
 assert.deepStrictEqual(at(),spot);assert.ok(!els.host.attrs.tucked);                          // 翻页也不藏
 composer=box('appr',500,300);await turn();assert.deepStrictEqual(at(),['18px','356px']);      // 要点「允许」的卡片
 composer=box('say',640,130);await turn();assert.deepStrictEqual(at(),['18px','216px']);       // 打了好几行，不盖住字
 composer=box('act',677,32);await turn();assert.deepStrictEqual(at(),['18px','179px']);        // 输入栏上面多一条按钮
 composer=null;await turn();assert.deepStrictEqual(at(),spot);                                 // 没了就回原位
 for(const id of ['atts','anbar','modelbar','bgrun','sublist']){composer=box(id,677,32);await turn();assert.deepStrictEqual(at(),['18px','179px'],id)}composer=null;
 const vars={},inside={id:'say',getBoundingClientRect:()=>({left:12,right:381,top:640,bottom:720,width:369,height:80})};      // 管家页：输入框在小窗里，圆钮落在它里面，位置不变
 frames=[{contentDocument:{documentElement:{style:{getPropertyValue:k=>vars[k]||'',setProperty:(k,v)=>vars[k]=v}},addEventListener(){},querySelectorAll:()=>[inside]},getBoundingClientRect:()=>({left:0,top:47,width:390,height:700})}];
 await turn();assert.deepStrictEqual(at(),spot);assert.strictEqual(vars['--orb-in'],'48px');
 delete vars['--orb-in'];for(const fn of docs.load||[])fn({target:{tagName:'IFRAME'}});assert.strictEqual(vars['--orb-in'],'48px','小窗换了一页：当场让位，不等下一轮');
 window.innerWidth=global.innerWidth=1280;await turn();assert.strictEqual(vars['--orb-in'],'');''', here=False)

    def test_stays_off_a_tall_approval_card(self):
        self.run_js('''
 phoneSize();const box=(id,left=0,top=240)=>({id,getBoundingClientRect:()=>({left,right:390,top,bottom:770,width:390-left,height:770-top})});
 composer=box('appr');await turn();assert.strictEqual(els.host.style['--y'],'616px');        // 选项多的授权卡高过半屏也让开
 composer=box('side');await turn();assert.strictEqual(els.host.style['--y'],'158px');composer=null;
 const inside=[box('appr',0,400)],doc={addEventListener(){},querySelectorAll:()=>inside},frame={contentDocument:doc,getBoundingClientRect:()=>({left:0,top:47,width:390,height:700})};
 frames=[frame];await turn();assert.strictEqual(els.host.style['--y'],'409px');               // 嵌在小窗里的卡片：844-(47+400)+12
 frames=[{...frame,contentDocument:null},{get contentDocument(){throw Error('不同源')}}];await turn();assert.strictEqual(els.host.style['--y'],'158px');
 frames=[{...frame,getBoundingClientRect:()=>({left:0,top:0,width:0,height:0})}];await turn();assert.strictEqual(els.host.style['--y'],'158px');      // 藏着的不算''')


if __name__ == '__main__':
    unittest.main()
