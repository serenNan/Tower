"""语音页的一问一答：听完自动发、等回答、念出来，再接着听；派出去的会话有结果时插播。"""

from .mirror_voice_between import JS as BETWEEN_JS
from .mirror_voice_wait import JS as WAIT_JS
from .mirror_voice_caption import JS as CAPTION_JS
from .mirror_voice_cue import JS as CUE_JS
from .mirror_voice_cutin import JS as CUTIN_JS
from .mirror_voice_more import JS as MORE_JS
from .mirror_voice_ours_ui import JS as OURS_JS
from .mirror_voice_stream import JS as STREAM_JS
from .mirror_voice_tune_ui import JS as TUNE_JS
from .mirror_voice_wake_ui import JS as WAKE_JS

JS = BETWEEN_JS+WAIT_JS+CUTIN_JS+CAPTION_JS+CUE_JS+MORE_JS+OURS_JS+STREAM_JS+TUNE_JS+WAKE_JS+r'''
const draft=byId('draft'),voice=byId('voice'),auto=byId('auto'),orb=byId('orb');
// 手机浏览器、主屏上的网页版用不了麦克风：点圆球就到 Tower App 的同一页接着说。App 只认下面这几类页面，别的页面到会话列表
const TOAPP=!canRecord&&navigator.maxTouchPoints>1&&/iPhone|iPad|Macintosh/.test(navigator.userAgent)&&!/TowerApp\//.test(navigator.userAgent);
const GOAPP='点圆球，到 Tower App 里说';
function toApp(){
 const same=/^\/(?:$|(?:s|b|docs)(?:$|\/)|(?:todo|steward)$|f\/)/.test(location.pathname),query=new URLSearchParams(same?location.search:'');query.set('voice',passcode(minute()));
 toast('正在打开 Tower App。没反应就回主屏点 App 图标');location.href='towermirror://open?path='+encodeURIComponent((same?location.pathname:'/s')+'?'+query);
}
const unsupported=TOAPP?GOAPP:!canRecord&&!window.isSecureContext&&/TowerApp\//.test(navigator.userAgent)&&navigator.maxTouchPoints>1?'更新手机上的 Tower App 后就能直接说话':window.isSecureContext?'当前浏览器不支持录音，可以打字或切到电话':'请用本机地址或 HTTPS 打开以启用麦克风';
const IDLE_MS=600000,REST_MS=300,POLL_MS=400;
let channel='web',turn='',question=0,poll=0,upload=null,player=null,playId=0,loading=null;
let pinned=false,muted=false,denied='',waiting=null,telling=false,shown=MINI&&recall('shown')||'',hushed=0,silent=false,lastTalk=Date.now(),restUntil=0,painted='',glowing='',settling=false,guess='',saying='',holding=null,given=null,kept=null,leaving=false,packing=null;      // packing：正交给 App 接着办
const idleMs=()=>waitingForWake()?Infinity:byName()?STANDBY_MS:IDLE_MS;      // 等着人叫的，本来就要一直开着
const starting=()=>busy==='start'||Date.now()-(recall('starting')||0)<60000;
// 同一时刻只有一个窗口听和念：谁最后打开或被点就归谁，记在服务端，别的浏览器和手机也算
const line=window.BroadcastChannel&&new BroadcastChannel('tower.voice');   // 同一浏览器的窗口当场让开，其余靠服务端把关加定时刷新
let elsewhere=false,own=false,claims=0,vacant=0,former=passed('owner');   // former：同一标签页上一页，在用着就直接接手
const left=()=>!!(passed('away')||window.__tnVoiceAway)&&MINI&&!NATIVE&&!window.__tnFloat&&!document.hasFocus();
const out=()=>MINI&&!NATIVE&&!window.__tnFloat&&recall('out')==='1';      // Mac 版 Tower 有悬浮的那颗在：页面里这颗藏着，不听、不念、不查。这一格由外壳写，别的浏览器没有
let away=left()||out();                   // 焦点在别的软件，或用着悬浮的那颗；只有圆钮管这个
let shut=false;                          // 手机 App 上了锁：不听也不念，解锁再说
let fresh=Date.now(),lost=false;          // 多久没和服务端对上了：对不上就不知道该不该自己听
const idle=()=>!turn&&!speaking()&&!cutting;
if(line)line.onmessage=event=>{if(event.data!==me)yieldEar()};
function yieldEar(){claims++;own=false;former='';if(!elsewhere){elsewhere=true;stopAudio();syncEar()}}
async function claim(){
 const mine=owing();elsewhere=false;own=true;claims++;vacant=0;former='';line?.postMessage(me);
 try{const {wait}=await request('/voice/ear',{page:me});if(wait&&!mine)holdOff(wait*1000)}   // 那边还在念，等它停了再听；接着上一页说的不等，上一页已经停了
 catch{}finally{claims++}
}
// 语音页打开就接手；圆钮只在没人用、占用者是自己上一页、或用户刚从那个窗口过来时接手，别处走了要连着两次看到空着才接
function place(active){
 const yours=MINI&&active&&(active===former||!away&&active===recall('resting'));if(active)vacant=0;
 if(active===me){elsewhere=false;own=true}else if(active&&!yours)yieldEar();
 else if(!away&&(!elsewhere||yours||MINI&&++vacant>1))claim();
}
// 自己点过的静音跟着浏览器走，别的标签页刚点的也算
function chosenMute(){const kept=recall('muted');if(kept!=null)pinned=kept==='1';return pinned}
// 最后一次说话的时间跨页面累计；自动静音不算说话
function talked(){lastTalk=Date.now();remember('talk',lastTalk)}
function takeOver(){muted=chosenMute();return claim()}
let cutter=makeCutter(20,gateLeast()),early=null;   // early：停顿 0.4 秒就先送去识别的那一段
function dropEarly(){early?.control.abort();early=null}
function forget(){cutter.reset();dropEarly();if(turn!=='recognizing')caption('');if(part&&!turn&&!partTimer)rearm()}
// 刚开口就让服务端备好识别和合成，说完不用再等它们启动；没备成也不影响，只是慢一点
function getReady(typed){
 if(cue.checked&&!typed)readyChime();const own=!typed&&onPhone()&&ownEar();if(own)wakeModel();
 prepare({...(typed?{typed}:onPhone()&&{phone:true,...!own&&macToo()}),...(auto.checked&&{voice:voice.value,...manner()})});
}
// 手机模型平时一秒内装好；头一次要十几秒，或者装不上，就叫电脑也备着
function wakeModel(){
 const spare=()=>{const mac=macToo();if(mac)prepare({phone:true,...mac})},slow=setTimeout(spare,1500);
 NATIVE.postMessage({op:'ready',names}).then(got=>got.error&&spare(),spare).finally(()=>clearTimeout(slow));
}
function prepare(body){request('/voice/ready',{...body,...viewing()}).then(got=>{if(got.names){names=got.names;sharp=!!got.sharp}}).catch(()=>{})}
const onPhone=()=>dictation==='ready'&&recall('dictate')!=='mac';
// 正式那次先问电脑（听得准得多），边说边写、插嘴仍用手机；选了只用手机的、电脑刚连着没回的不问
let sharp=false,macSlips=0,macRest=0;
const macToo=()=>recall('dictate')!=='phone'&&Date.now()>=macRest&&{mac:true};
function recallChoices(){voice.value=recall('speaker')||'xiaoyi';if(!voice.value)voice.value='xiaoyi';auto.checked=recall('auto')!=='0';cue.checked=recall('cue')!=='0'}
recallChoices();muted=chosenMute();
let gateLater=0;
const syncGate=()=>{const v=gateLeast();(plain||cutter).setLeast?.(v);if(plain)cutter.setLeast?.(Math.max(v,.015));clearTimeout(gateLater);if(!NATIVE&&ear&&ear.high!==gateHigh()){if(cutting||cutter.talking)gateLater=setTimeout(syncGate,1000);else swapEar()}};      // 过了默认那一格，收音方式不同，重开一次；话说到一半的说完再换
window.addEventListener('tower.voice.prefs',e=>{recallChoices();syncGate();if(e?.detail&&'wake' in e.detail)setWay(e.detail.wake==='1');if(recall('mediaAt')==='0'){mediaGuardUntil=0;mediaSavedAt=0;clearTimeout(mediaGuardTimer)}if(byName()){freeUntil=0;called=''}if(!auto.checked&&speaking())hush();giveOrTake();syncEar()});
window.addEventListener('storage',e=>{if(e.key==='tower.voice.gateAt')syncGate()});

function holdOff(ms){restUntil=Math.max(restUntil,Date.now()+ms)}   // 先不听；只延长不缩短
const speaking=()=>!!(loading||player&&!player.paused||window.speechSynthesis?.speaking);
function phase(){
 if(!state?.running)return starting()?'starting':'off';
 if(channel!=='web')return 'phone';
 if(turn)return turn==='thinking'&&!window.__tower&&called&&cutter.talking&&between()?'hearing':turn;      // 在想的时候他又开口：球要跟着他动，看得出听到了。锁屏后那份没有球，岛上接着写原来那句
 if(cutting||overtaken)return 'hearing';
 if(speaking())return 'speaking';
 if(elsewhere)return 'elsewhere';
 if(!canRecord||denied)return 'denied';
 if(muted)return 'muted';
 if(away||shut||micBusy()||yielding())return 'away';
 if(lost)return 'lost';
 if(!ear||restUntil-Date.now()>REST_MS)return 'opening';
 if(sound.state!=='running')return 'gesture';
 return cutter.talking&&!murmur?'hearing':'listening';
}
const LOOK={off:['语音助手',TOAPP?GOAPP:'点一下开始说话'],starting:['正在叫醒前台','约 20 秒'],phone:['电话通道',''],recognizing:['正在听写','点圆球取消'],thinking:['在想','点圆球不等了'],
 speaking:['在说','点圆球打断'],denied:['麦克风没打开','点圆球再试'],muted:['已静音','点圆球继续听'],away:['没在听','回到这个窗口就接着听'],lost:['连不上 Tower',''],
 opening:['正在打开麦克风',''],elsewhere:['在别的窗口听，点圆球换过来',''],gesture:['点一下页面，开始听',''],hearing:['听着呢',''],standby:['叫「小克」再说话','点圆球直接说'],listening:['在听','']};
if(TOAPP)LOOK.denied=['网页版用不了麦克风',GOAPP];
// 状态看光球，不写字；只有光看球不知道该怎么办的才写一句，其余的字只给读屏
const TELL=['phone','denied','gesture','elsewhere','lost'];
// 带图标的按钮，字在最后那个元素里
const label=button=>button.lastElementChild||button;
function paint(){
 const now=seen(),[title,hint]=now==='away'&&yielding()?['先让给别的输入法','用完自动接着听，点圆球抢回来']:now==='standby'&&waitingForWake()?['已休眠','叫「小克」或点圆球恢复实时对话']:now==='standby'&&mediaGuarding()&&!manualByName()?['叫「小克」再说话','放歌或通话中，点圆球直接说']:now==='speaking'&&overhear()?['在说',strict()?'叫「小克」就能打断':'直接说话就能打断']:now==='listening'&&byName()&&!waitingForWake()?['接着说',waiting?'直接说确认或取消':'不用再叫「小克」']:part&&now==='listening'?['接着说','']:LOOK[now];painted=now;
 dress(now);
 byId('phase').textContent=now==='phone'?phoneText():title;
 byId('hint').textContent=now==='denied'?denied||unsupported:!MINI||TELL.includes(now)?hint:'';orb.setAttribute('aria-label',[title,hint].filter(Boolean).join('，'));
 byId('mute').hidden=['off','starting','phone','denied','elsewhere'].includes(now);
 label(byId('mute')).textContent=muted?'取消静音':'静音';byId('mute').setAttribute('aria-pressed',String(muted));
 afterPaint(hint||title);
 if(NATIVE&&!settling){settling=true;queueMicrotask(settle)}
}
// 圆钮中心在屏幕哪里：启动光浪从那儿展开
function center(){const {left,top,width,height}=orb.getBoundingClientRect?.()||{};return width?{x:left+width/2,y:top+height/2}:{}}
// 屏幕四边的彩光只在替他打开会话、页面时亮，整页过去的到了那边再亮一会儿；平时看光球就够了。
// App 按状态名点灯，所以平时报 calm（不认识的名字，不亮）；锁屏后跑的那份、正在往那边交的，照实报给灵动岛
const LIT_MS=1800,came=Number(passed('lit')),LIGHTS=['opening','listening','hearing','recognizing','thinking','speaking'];
let litUntil=Date.now()-came<10000?Math.max(came+LIT_MS,Date.now()+800):0;
const tone=now=>window.__tnOpenLater||packing?now:Date.now()<litUntil?'opening':LIGHTS.includes(now)?'calm':now;
function light(ms){if(!NATIVE)return;litUntil=Date.now()+ms;settle();setTimeout(settle,ms+20)}
if(NATIVE&&litUntil)setTimeout(settle,litUntil-Date.now()+20);
// 手机 App：等这一步都做完再报，中途的变化不算；麦克风也在这里跟着开合
function settle(){
 settling=false;if(leaving)return;const now=seen(),talk=wantsTalk();   // 正在换页：别又把麦克风打开
 const shown=tone(now),look=now+shown+talk+muted;if(look!==glowing){glowing=look;NATIVE.postMessage({op:'phase',phase:shown,talk,muted,...center()}).then(got=>{cutin=!!got.cutin;nativeCue=!!got.cue;if(got.locked)shutUp()}).catch(()=>{})}
 if(!opening&&!!ear!==hearing())syncEar();
 borrowEar();
}
// 上了锁：正在念的停下，不再听。新页面在第一次报状态、或开麦时从 App 的回答里得知
function shutUp(){
 if(shut)return;shut=true;
 if(speaking()){const say=!holding&&(player?unsaid(saying,player.currentTime,player.duration):saying);stopAudio();if(say)carry({say})}      // 没念完的留着，解锁再念
 syncEar();
}
const willing=()=>!leaving&&!!state?.running&&channel==='web'&&!elsewhere&&!muted&&!denied&&!away&&!shut&&!micBusy()&&!lost&&(!document.hidden||!!packing)&&canRecord&&!busy;
const listening=()=>willing()&&!yielding();
// 用户开了别的语音输入法：先不听（麦克风开着的别关，见 holdsEar），正念着的停下、刚到的答案留着，等它用完再接着听、接着念。他点了圆球就是要抢回来，这一回不再让。
// 手机 App 用的是自己的麦克风，锁屏后放开了就开不回来，不让
let rival=NATIVE?'':passed('rival')||'',keepIt=false,watchingRival=false,gave=!!rival,later=null;      // later：让出时没念的，[念什么,念完要不要接着听,是不是歇下前的最后一句]
const givesWay=()=>!NATIVE&&recall('giveWay')!=='0',yielding=()=>!!rival&&!keepIt&&givesWay();
// 让出时已经开着的麦克风不关，听到的全丢掉：一关，系统过三秒收尾要重配声卡，会把输入法正录的那句掐断。静音、切走、点了关的照样真关
const holdsEar=()=>yielding()&&willing();
function sayLater(...what){later=what;carry({say:what[0]})}
function giveOrTake(){
 const now=yielding();if(now===gave)return;gave=now;
 if(now&&speaking()){const say=!holding&&!hinting()&&(player?unsaid(saying,player.currentTime,player.duration):saying);stopAudio();if(say)sayLater(say)}
 if(!now&&swapOwed)swapEar();else syncEar();if(!now)wake();if(now||!later)return;
 const what=later;later=null;if(!auto.checked)carry(null);if(turn||!auto.checked)return;play(what[0],null,what[1],what[2]);
}
function takeMic(){keepIt=true;giveOrTake()}
async function watchRival(){
 if(watchingRival||!givesWay())return;watchingRival=true;
 while(!leaving&&(yielding()||givesWay()&&willing())){      // 让着的时候静音、切走也接着问：不然不知道它什么时候用完
  try{const got=await request('/voice/m?rival='+(rival?1:0)+'&wait=20');if(typeof got.rival!=='string')break;rival=got.rival;if(!rival)keepIt=false;if(!leaving)giveOrTake()}
  catch{await new Promise(done=>setTimeout(done,5000))}
 }
 watchingRival=false;rival='';keepIt=false;if(!leaving)giveOrTake();
}
const hearing=()=>listening()&&!(NATIVE&&(turn&&turn!=='recognizing'||speaking()||cutting||overtaken));   // 手机上在想、在念时放开平时的麦克风：同时占着会压低播放的声音，也费电
function syncEar(){
 wakeVoice();if(willing()||yielding())watchRival();
 if(!listening()){const left=owed(),prior=gap&&awaited;if(turn==='recognizing')cancelQuestion();if(cutting)stopAudio();dropBetween();if(!holdsEar())closeEar();dropPart();forget();if(left?.said)ask(left.said,true,prior);else if(left)keepDraft(left.draft)}   // 不听了：说到一半的、正在听写的都作废
 else if(!hearing())closeEar();
 else{const fresh=!ear;openEar(()=>hearing()||holdsEar(),heard,()=>{forget();syncEar()}).then(()=>{if(ear&&!cutter.rate){cutter=makeCutter(FRAME*1000/sound.sampleRate,gateLeast());cutter.rate=sound.sampleRate}if(ear){remember('here','1');replay();if(onPhone()&&!names.length)prepare({phone:true,...(!byName()&&macToo())});else if(fresh&&!onPhone()&&state?.hear==='windows')prepare({early:true})}paint()},error=>{if(error.name==='locked')shutUp();else if(error.name!=='AbortError'&&!micAgain(error))denied=micError(error);paint()})}
 paint();
}
let swapOwed=false;      // 让着时要换麦克风：等输入法用完再换
function swapEar(){if(ear&&holdsEar()){swapOwed=true;return}swapOwed=false;micStale=opening;denied='';micSince=0;closeEar();forget();syncEar()}
watchMics(swapEar);
// 光球跟着说话声变大变小；不出声就不动，一下都不画。App 后台那份没有界面，不画
const balls=window.__tower?[]:['ball','bead'].map(byId).filter(Boolean);
let swell=0,loudest=0,waving=false;
function swellTo(next){swell=next;for(const ball of balls)ball.style.setProperty('--loud',next.toFixed(2))}
function calmDown(){loudest=0;if(swell)swellTo(0)}
function wave(loud){
 loudest=Math.max(loudest,loud);if(waving||!balls.length||!loudest&&!swell)return;
 waving=true;setTimeout(()=>{waving=false;const next=Math.max(loudest,swell*.5);loudest=0;swellTo(next<.05?0:next)},NATIVE?0:60);      // 手机一次送来十分之一秒，攒齐了画一次
}
let torn=false;      // 正说着的这句缺了前半截：不替他发
const clipOf=raw=>Object.assign(()=>wav(raw,sound.sampleRate),{raw,torn});      // 说完的一段：要认时才编码；raw 换页时带走
// 刚念完的余音不收；在想、正准备念时说的另走一路，见 mirror_voice_between
function heard(frame){
 if(yielding())return;      // 说给别的输入法的
 if(half||late)replay();
 if(between()&&Date.now()>=restUntil){overtake(frame);return}
 const over=overhear();
 if(Date.now()<restUntil||!over&&!['listening','hearing','recognizing'].includes(phase())){forget();calmDown();if(seen()!==painted)paint();return}
 const before=cutter.talking,{level,maybe,more,done}=cutter.feed(frame);if(over&&!cutting)reach(level);
 if(cutter.talking&&!before){spoke++;torn=Date.now()<tornBy;called=(over?!strict():free())?'free':'';if(!called)readyChime('wake')}
 if(over&&!cutting&&(!NATIVE||onPhone()||strict())){if(NATIVE&&!onPhone())done&&askMac(done);else if(cutter.talking||done)doubt(done);if(seen()!==painted)paint();return}      // 念着呢：先听清是不是用户，再决定停不停
 if(over&&cutter.talking)giveWay();
 if(called&&(cutter.talking&&!before||maybe||more))getReady();
 if(more)dropEarly();
 if(!waitingForWake()&&maybe&&!(modelBusy&&onPhone()&&ownEar())){const control=new AbortController();early={control,how:called,result:recognize(wav(maybe,sound.sampleRate),control,called).catch(()=>null)}}
 if(!waitingForWake())wave(cutter.loud(level));
 if(seen()!==painted)paint();
 if(cutter.talking&&!before){murmur=false;clearTimeout(partTimer);partTimer=0;if(part&&!turn)peek()}
 if(done){const one=[clipOf(done),early,called];early=null;if(turn)backlog.push(one);else transcribe(...one)}
 else if(done===false){if(!turn)part?rearm():cutting?goOn():caption('')}
 else if(!waitingForWake()){askLull();writeAlong()}
 else if(onPhone()&&cutter.talking){
  // 两个字可能只有 200 毫秒。保留短句给手机核对名字，仍由完整听写决定是否唤醒。
  cutter.trust();askLull();writeAlong();
 }
}
function setMuted(value,keep=true){
 muted=value;denied='';micSince=0;
 if(keep){pinned=value;talked();remember('muted',value?'1':'0')}
 wake();forget();syncEar();
}
// 每 5 秒一次：太久没人说话就静音；连不上就放开麦克风，要赶在服务端把位置让给别处（12 秒）之前
function rest(){
 if(player?.overdue)player.end();
 hurry();
 if(yielding())return;      // 正让着：静音、断连的收尾都等它用完，免得关麦掐断它
 if(!busy&&!document.hidden&&Date.now()-fresh>8000){lost=true;syncEar()}
 if(!document.hidden&&state?.running&&channel==='web'&&!muted&&Date.now()-lastTalk>idleMs()){setMuted(true,false);toast(byName()?'一小时没叫它，已自动静音':'十分钟没说话，已自动静音')}}

function stopAudio(){
 if(speaking()){holdOff(REST_MS);markSelfSpeak()}
 clearTimeout(selfSpeakTimer);
 playId++;loading?.abort();loading=null;saying='';holding=null;carry(null);
 if(player){player.pause();URL.revokeObjectURL(player.src);player=null}
 else if(NATIVE&&voicing){voicing=0;NATIVE.postMessage({op:'hush'}).catch(()=>{})}
 endCutIn();
 window.speechSynthesis?.cancel();
}
// 留给下一页的只有一条；leaving 之后不再改它
function carry(item){if(leaving||!item?.ask&&!item?.said&&!item?.draft&&hint&&awaited&&kept?.ask)return;kept=item;pass('carry',item&&JSON.stringify({...item,at:Date.now()}))}
// 还没念到的部分，从断开的那一句开始；「1,280」里的逗号不算断句
function unsaid(text,at,total){
 if(total-at<1)return '';                         // 只剩不到一秒，算念完了
 const said=text.length*(at/total||0);let from=0;for(const mark of text.matchAll(/[。！？；，!?;]|,(?!\d)/g))if(mark.index<said)from=mark.index+1;
 return text.slice(from).trim();
}
function leave(){
 if(saying&&!hinting()&&player&&(!player.paused||cutting)){const say=unsaid(saying,player.currentTime,player.duration);carry(say?{say}:null)}
 else if(kept)carry(kept);                        // 从离开时重新计时；更早的页面留下、这里没接上的不续
 pass('owner',own?me:former);pass('away',away?'1':'');pass('rival',yielding()?rival:'');
 const half=owed();if(half)carry(half);
 const ids=holding;leaving=true;cancelQuestion();closeEar();giveBack(ids);
}
function browserSpeak(text,sound,follow){
 const synth=window.speechSynthesis;
 if(!synth){toast('播报不可用，请查看文字回复');return false}
 const speech=new SpeechSynthesisUtterance(text);speech.lang='zh-CN';
 if(sound==='local'){
  const offline=synth.getVoices().find(item=>item.localService&&/^zh[-_]CN/i.test(item.lang));
  if(!offline){toast('本机中文声音不可用');return false}
  speech.voice=offline;
 }
 const ticket=playId;speech.onend=()=>{if(ticket===playId){saying='';carry(null);markSelfSpeak();const ms=followWindow(text,follow);if(ms)openFor(ms)}holdOff(REST_MS);paint()};
 synth.speak(speech);markSelfSpeak(true);return true;
}
// 返回是否真的开了口；还在合成就被打断返回 false，这台设备发不出声则记到 silent
// ids：念的是领来的结果，出声前离开要还回去，不留给下一页
async function play(text,ids,follow=false,last=false){      // last：歇下前的最后一句，歇着也念完
 if(elsewhere||shut||outputMuted||waitingForWake()&&!last)return false;
 if(yielding()){if(!ids)sayLater(text,follow,last);return false}      // 领来的结果还回去，回头再报
 stopAudio();silent=false;const ticket=playId,sound=voice.value;
 loading=new AbortController();saying=text;holding=ids||null;markSelfSpeak(true);if(!ids)carry({say:text});paint();
 const all=pieces(text),how=manner(),ask=(text,signal,more)=>fetch('/voice/tts',{...postOptions({text,voice:sound,...how,...(more&&{more})}),signal});let more=null;
 try{
  const res=await ask(all[0],loading.signal);
  if(res.status===409){if(ticket===playId)yieldEar();return false}
  if(!res.ok)throw Error();
  if(res.headers?.get('X-Voice-Stand-In'))standIn();
  const blob=await res.blob();if(ticket!==playId||between()&&await letHim(text,ids,ticket,last)||ticket!==playId)return false;
  if(sound!=='local'&&/wav/.test(blob.type))toast('在线声音暂不可用，已换本机声音');
  more=all.length>1?following(all,(text,signal)=>ask(text,signal,true)):null;
  const live=canCutIn()?await phoneSound(blob,heard,ticket,more):deskCutIn()&&await deskSound(blob,more);if(ticket!==playId){more?.stop();if(live&&(!NATIVE||!voicing&&!player?.live))live.pause();return false}
  const plain=!live&&more&&await deskSound(blob,more,false);if(ticket!==playId){plain?.pause();return false}
  player=live||plain||new Audio(URL.createObjectURL(blob));markSelfSpeak(true);
  player.onended=()=>{if(ticket===playId){const mid=text===hint&&cutter.talking,was=restUntil;stopAudio();if(mid)restUntil=was;else holdOff(REST_MS);const ms=followWindow(text,follow);if(ms)openFor(ms);paint()}};
  if(live&&hinting()){if(!cutter.talking)holdOff(REST_MS)}else if(live)listenOver();else if(!plain)await player.play();      // 应一声时照旧按「在想」那样听，说完也不丢他说到一半的话
  if(ticket===playId){loading=null;holding=null;if(!ids)carry({say:text})}
  return true;
 }catch{
  more?.stop();if(ticket!==playId)return false;
  stopAudio();silent=!browserSpeak(text,sound,follow);if(!silent){if(!ids)carry({say:text});if(ids&&text===hint)saying=text}return !silent;
 }finally{paint()}
}
const hush=()=>{hushed++;stopAudio();paint()};   // 用户自己叫停，算念过
let outputMuted=recall('outputMuted')==='1',deskMuted=false,muteBusy=false,deskPending=null,deskMigrated=false;
const isDesk=()=>typeof state?.desk==='boolean'?state.desk:!!window.__tnFloat||!NATIVE&&!!window.matchMedia?.('(hover:hover) and (pointer:fine)').matches;
async function syncDeskMute(value){
 deskPending=value;
 if(muteBusy)return;
 muteBusy=true;
 if(!busy)version++;
 try{
  while(deskPending!==null){
   const want=deskPending;deskPending=null;
   await request('/voice/mute',{muted:want,local:true});
   deskMuted=want;if(state)state.desk_muted=want;
  }
  if(!busy)version++;
 }catch(error){
  deskPending=null;toast(error.message);muteBusy=false;refresh();return;
 }
 muteBusy=false;paint();
}
function syncRemoteMute(data){
 if(!data||!('desk_muted' in data)||muteBusy||deskPending!==null)return;
 if(data.desk_muted===null){
  if(data.desk&&outputMuted&&!deskMigrated){deskMigrated=true;deskMuted=true;syncDeskMute(true)}
  else deskMuted=false;
  return;
 }
 if(typeof data.desk_muted!=='boolean')return;
 deskMuted=data.desk_muted;
 if(data.desk&&outputMuted!==deskMuted)setOutputMuted(deskMuted,true,false);
}
function setOutputMuted(value,save=true,sync=true){
 const changed=outputMuted!==value;
 outputMuted=value;
 if(save)remember('outputMuted',value?'1':'0');
 if(isDesk()){deskMuted=value;if(state)state.desk_muted=value}
 if(value){
  hushed++;
  if(!kept?.ask||speaking()||player)stopAudio();  // 没在念时保留换页要接着等的问题
 }
 if(changed||value)paint();
 if(sync&&isDesk())syncDeskMute(value);
}
async function setDeskMuted(value){
 if(muteBusy)return;muteBusy=true;if(!busy)version++;
 const prev=deskMuted;deskMuted=value;if(state)state.desk_muted=value;paint();
 try{
  await request('/voice/mute',{muted:value});
  if(!busy)version++;
  toast(value?'已静音电脑端播报':'已取消电脑端静音');
 }catch(error){
  deskMuted=prev;if(state)state.desk_muted=prev;toast(error.message);muteBusy=false;paint();refresh();return;
 }
 muteBusy=false;paint();
}
window.addEventListener('storage',event=>{if(event.key==='tower.voice.outputMuted')setOutputMuted(event.newValue==='1',false,false)});
// 派出去的会话有结果：领到就念；没念出声（用户开口、提问，前台被关被切）就还回去，页面不存结果
async function tell(news){
 const blocked=()=>waitingForWake()||busy||turn||part||owing()||yielding()||elsewhere||shut||document.hidden||cutter.talking&&!murmur||cutting||overtaken||lineup.length||speaking()||phase()==='gesture'||channel!=='web'||!state?.running;
 if(!news||telling||blocked()||!await onlyNoise()||telling||blocked())return;
 const ids=news.ids,at=version,quiet=hushed,mark=ids.join()+news.text;
 const show=()=>{if(shown!==mark){shown=mark;if(MINI)remember('shown',mark);addNote('news',news.text,MINI?news.links:false)}};
 if(!auto.checked||silent||state.tell===false&&!news.say){show();return}   // 选了问了才念、不播报或发不出声的页面只显示、不领取，留给能念的页面或电话
 telling=true;holding=ids;                        // 领取的请求还在路上就离开，也要还
 try{
  if(!(await request('/voice/told',{ids})).taken)return;
  if(at===version&&!blocked()){show();if(outputMuted||quiet!==hushed||await play(news.text,ids)||quiet!==hushed)return}
  await giveBack(ids);
 }catch(error){toast(error.message)}finally{telling=false;if(holding===ids)holding=null}
}

const giveBack=async ids=>{if(!ids?.length||ids===given)return;given=ids;try{await request('/voice/told',{ids,back:true})}catch(error){toast(error.message)}};
async function speakAsked(sent,follow=false){const quiet=hushed,ok=await play(sent.spoken,sent.ids,follow);if(!ok&&quiet===hushed)await giveBack(sent.ids);return ok}   // 问来的结果没念出声也还回去

// 「给某某发「…」，原因，确认吗？」里的原因；不是在等点头、或不是这种问法就是空的
let reason={};
function askWhy(text){const why=waiting&&/」，(.+)，确认吗？$/.exec(text)?.[1]||'';if(why)reason={id:waiting.id,why};return why}
const whyNow=()=>waiting&&reason.id===waiting.id?reason.why:'';      // 中间又问了别的，原因还是那个
function showPending(item){
 waiting=item||null;byId('confirm').hidden=!waiting;
 if(waiting)byId('accept').textContent=waiting.mac?'确认点击':'确认发送';
 if(waiting)byId('confirmText').textContent=waiting.mac?'在'+waiting.name+'里'+waiting.text:'发给 '+waiting.name+'：'+waiting.text;
}
for(const [name,accept] of [['accept',true],['reject',false]])byId(name).onclick=async()=>{
 if(!waiting)return;
 const id=waiting.id;cancelQuestion();showPending(null);
 try{addNote('bot',(await request('/voice/confirm',{id,accept})).spoken||'已处理')}catch(error){const said=error.message||'没有发出去';addNote('bot',said);toast(said)}
 await refresh();
};
function cancelQuestion(){
 question++;clearTimeout(poll);poll=0;upload?.abort();upload=null;turn='';awaited=null;dropBetween();draft.textContent='';dropPart();
 stopAudio();forget();paint();
}
function finish(message=''){awaited=null;if(cutting)stopAudio();turn='';poll=0;carry(null);caption('');draft.textContent=message;if(MINI&&message)show(6000,'出错提示');paint()}
// 管家一页里分对话、理财、健康几栏：把正开着的那一栏也算进网址，不然说「打开管家」时以为已经到了
function paneAt(path){
 if(path!=='/steward')return path;
 for(const page of [window,...[...document.querySelectorAll('iframe')].map(item=>item.contentWindow)])try{const part=page.document.querySelector('.st-wrap')?.dataset.active;if(part)return path+(part==='chat'?'':'?view='+part)}catch{}
 return path;
}
// 正看着哪一页、哪个会话：网址里就有；页面里只嵌着一个会话的也算，并排几个就说不准，收到屏幕外的不算
function onScreen(){
 const read=page=>{try{return /^\/s\/(w\w+:p\w+)$/.exec(decodeURIComponent(page.location.pathname))?.[1]}catch{}},own=document.body?.classList?.contains('spm')&&window.tnSide?.session?.()||read({location});  // 手机上右侧展开的会话盖着全屏，看的是它
 const inside=own?[own]:[...document.querySelectorAll('iframe')].filter(item=>{const at=item.getBoundingClientRect();return at.width&&at.right>0&&at.left<innerWidth&&at.bottom>0&&at.top<innerHeight}).map(item=>read(item.contentWindow)).filter(Boolean);
 return {on:paneAt(location.pathname).slice(0,80),...(inside.length===1&&{at:inside[0]})};
}
// 要开的就是正看着的：网址里的冒号转没转义都算同一个会话
function already(url){let plain=url;try{plain=decodeURIComponent(url)}catch{}return url===paneAt(location.pathname)||plain==='/s/'+onScreen().at}
// 悬浮的那颗自己没有页面：说「这个会话」指的是 Tower 窗口里正看着的，由那边的页面记下来。隔太久没更新就是没在看了
function viewing(){
 if(!window.__tnFloat)return onScreen();
 try{const {seen,...page}=JSON.parse(recall('view'));if(Date.now()-seen<12000)return page}catch{}
 return onScreen();
}
const tellView=()=>{if(out())remember('view',document.hidden?'':JSON.stringify({...onScreen(),seen:Date.now()}))};
// 会话页上要开的是额度、待办这些：直接开在右边，页面不动。
// 会话列表、会话页自己能就地换到另一个会话：只换中间那块，麦克风、光效都不断。换好了才算到；别的页面没这本事、或八秒还没换好，返回 false，整页跳过去
const leap=url=>{location.href=window.__tnBar?.over?.(url)||url};      // 整页过去；宽屏打开功能页时直接去它最后停的那一页
async function turnTo(url){
 const from=location.pathname,page=url.split(/[?#]/)[0],beside=window.tnSide;if(beside?.takes(page)){if(paneAt(beside.active())!==url)beside.link(url);return true}
 if(!/^\/s\//.test(url)||!window.towerReminderNavigate||!/^\/s(\/[^/]+)?$/.test(from))return false;
 window.towerReminderNavigate(url);
 for(let i=0;i<80&&location.pathname===from;i++)await new Promise(done=>setTimeout(done,100));
 return location.pathname!==from;
}
// 打开会话再接着念（then）：能就地换的，换好了再念，免得他说「这个会话」时还停在旧的；要整页过去的，到那一页再念。
// 不用翻页就当场接着念，中间停一拍都不行：手机会以为轮到听了，把开口要用的通道拆了重建
async function visit(url,say,current,then){
 if(!url||already(url)||window.__tnOpenLater?.(url))return then();
 if(auto.checked&&!outputMuted&&!waitingForWake()&&say)carry({say});turn='thinking';paint();
 const from=Date.now();light(9000);
 const there=await turnTo(url);light(there?Math.max(800,from+LIT_MS-Date.now()):current===question?9000:0);if(current!==question)return;
 if(!there)pass('lit',from);
 turn='';if(there)return then();
 const same=/#/.test(url)&&new URL(url,location.origin).pathname===location.pathname;leap(url);if(same)location.reload();      // 就在这一页、只换里面那一栏：光改 # 页面不会动
}
const speakAs=who=>{if(who&&who!==voice.value){voice.value=who;voice.onchange()}};      // 嘴上说换声音：换好再用新的念这句
// 服务端已经答应的休眠、静音：等的时候他点了球不等了，也照办；后来又问了别的才不算
function settleDown(sent){if(sent.restOnce)restOnce();if(typeof sent.outputMuted==='boolean')setOutputMuted(sent.outputMuted,true,false)}
// 他点了球不等了、回执才到：正说着、正听着新的一句就等它落定，是话就按新的来，只是响声才照办
async function settleLate(sent,nth){
 while(!leaving&&nth===asks&&(turn==='recognizing'||cutter.talking||part||backlog.length))await new Promise(ok=>setTimeout(ok,HALF_LOOK_MS));
 if(!leaving&&nth===asks)settleDown(sent);
}
// prior：他插进来说这句时，还在等哪句的回答。这句前台没搭理（旁人在说话），就接着等那句
let awaited=null,asks=0;      // asks：问到第几句
async function ask(text,heard,prior){
 const lockedPane=state?.pane_id;if(!lockedPane||channel!=='web')return;
 const cut=cutting?unsaid(saying,player.currentTime,player.duration):overtaken?.text;cancelQuestion();freeUntil=0;if(heard)ring();const current=question,nth=++asks;turn='thinking';askedAt=Date.now();hint='';talked();addNote('me',text,true);paint();
 try{
  const sent=await request('/voice/talk',{text,pane_id:lockedPane,voice:voice.value,...viewing(),...(heard&&{heard}),...(cut&&{cut})});if(current!==question){giveBack(sent.ids);settleLate(sent,nth);return}
  if(sent.elsewhere){finish();dropNote(text);yieldEar();return}
  if(sent.handled){
   speakAs(sent.voice);
   settleDown(sent);
   if(sent.tune&&!retune(sent.tune))sent.spoken=sent.full||sent.spoken;
   if(!waitingForWake()&&'wake' in sent)setWay(sent.wake,false);
   finish();keepNote(text);if(sent.spoken)addNote('bot',sent.spoken,MINI?sent.links:false);showPending(sent.pending);
   const keep=!('wake' in sent&&sent.wake),quiet=hushed;
   await visit(sent.open,sent.spoken,current,()=>{
    if(auto.checked&&!outputMuted&&!waitingForWake()&&sent.spoken)speakAsked(sent,keep).then(ok=>{if(!ok&&keep&&quiet===hushed&&current===question&&!turn&&!elsewhere&&!shut&&!waitingForWake()){const ms=followWindow(sent.spoken,true);if(ms)openFor(ms)}});
    else if(keep&&sent.spoken){const ms=followWindow(sent.spoken,true);if(ms)openFor(ms)}
    refresh();
   });return;
  }
  const qs=new URLSearchParams({prompt:text});
  if(sent.pane_id)qs.set('pane_id',sent.pane_id);
  if(sent.after)qs.set('after',sent.after);
  carry({ask:qs.toString(),text,pane:lockedPane});awaitReply(qs,current,prior);
 }catch(error){if(current===question)finish(error.message)}
}
function awaitReply(qs,current,prior,most=180000){
 const deadline=Date.now()+most,was=voice.value;awaited={qs,prior};
 async function check(){
  if(current!==question)return;
  try{
   const reply=await request('/voice/reply?'+qs.toString());if(current!==question)return;
   if(reply.restarting)sayRestart(reply.restarting);
   if(reply.step&&MINI)showStep(reply.step);
   if(shut&&!reply.busy){poll=setTimeout(check,1000);return}      // 上着锁：答案留到解锁再念
   if(reply.turn!=null&&!reply.busy){
    if(hinting()){if(!loading&&Date.now()-hintAt<6000){poll=setTimeout(check,POLL_MS);return}stopAudio()}      // 正说着「稍等」：说完再念，最多等六秒；还没出声就不说了
    const worded=/[\p{L}\p{N}]/u.test(reply.spoken||'');      // 只回标点表示没当成对它说的话
    if(voice.value===was)speakAs(reply.voice);      // 等的时候他自己在设置里另选了：听他的
    if(!waitingForWake()&&'wake' in reply)setWay(reply.wake);
    finish();showPending(reply.pending);
    if(prior&&(!worded||reply.restOnce)&&!reply.pending){turn='thinking';paint();awaitReply(prior.qs,current,prior.prior,6000);return}
    if(reply.restOnce)restOnce();
    if(MINI&&(!reply.pending||window.__tower))worded?addNote('bot',reply.spoken):fold();      // 等确认的有确认框；App 后台那份没有，话写在灵动岛上
    const keep=!('wake' in reply&&reply.wake),quiet=hushed;
    await visit(reply.open,worded&&reply.spoken,current,()=>{
     if(auto.checked&&worded)play(reply.spoken,null,keep,!!reply.restOnce).then(ok=>{if(!ok&&keep&&quiet===hushed&&current===question&&!turn&&!elsewhere&&!shut&&!waitingForWake()){const ms=followWindow(reply.spoken,true);if(ms)openFor(ms)}});
     else if(keep&&worded){const ms=followWindow(reply.spoken,true);if(ms)openFor(ms)}
     refresh();
    });return;
   }
   if(Date.now()>deadline){finish(most<9999?'':'等了三分钟还没回，请看完整记录');return}
   sayWait(reply.step);poll=setTimeout(check,POLL_MS);
  }catch(error){
   if(current!==question)return;
   if(error instanceof TypeError&&Date.now()<deadline){sayWait('',true);poll=setTimeout(check,2000)}   // 连不上（比如服务正在重启）：接着等
   else finish(error.message);
  }
 }
 poll=setTimeout(check,POLL_MS);
}
let slips=0,spoke=0,slipped=0;      // slips：手机连着几句没听成；spoke：说到第几句；slipped：上回没听成的是哪句，同一句提前那次和整句只算一回
// how：这句不用叫小克，或已经叫到了；空的要在这里认，没叫的到这里为止，不发出去
async function recognize(blob,{signal},how){
 let text=null,own=null;const mine=spoke;
 if(onPhone()){
  let got,helped=false;if(how&&ownEar()){({own,got,helped}=await askFirst(blob,signal,how));if(signal.aborted)throw Error('不要了');if(own==='')return {quiet:true}}      // 模型说没人说话，就到这里
  got||=!own&&!helped&&how&&sharp&&macToo()&&await askSharp(blob,signal,how);if(signal.aborted)throw Error('不要了');if(got)return got;
  try{text=own||await writeOnPhone(blob,signal);if(!own)slips=0}
  catch(error){if(!signal.aborted){if(slipped!==mine){slipped=mine;slips++}if(error.late||slips>1){dictation='';slips=0}toast('手机听写没成，这句交给电脑')}}   // 只这一句；卡死了、或连着两句都不行，才先用电脑，下次开麦再试手机
  if(signal.aborted)throw Error('不要了');
  if(text==='')return {quiet:true};
  if(text!==null&&!(text=addressed(text,how)))return {quiet:true,hailed:text===''};      // null：手机没听成，下面交给电脑
 }
 const res=text?await fetch('/voice/heard',{...postOptions({text,...(own&&{model})}),signal})
  :await fetch('/voice/transcribe',{method:'POST',headers:{...headers,'Content-Type':blob.type,...(!how&&{'X-Voice-Wake':'1'})},body:blob,signal});
 const data=await res.json();if(!(res.ok&&(data.ok&&data.text||data.quiet)))throw data;
 if(!text&&data.text&&how){const rest=addressed(data.text,how);if(!rest)return {quiet:true,hailed:true};data.text=rest}return data;
}
// 先用手机模型听。隔一分钟没听过，系统多半已把它清出内存，重新装要两三秒：等一秒没回就让电脑一起听，谁先听成用谁。手机真卡死了要记下来，好歇半分钟
async function askFirst(blob,signal,how){
 if(Date.now()-modelAt<60000||!sharp||!macToo())return {own:await askModel(blob,signal)};
 const own=new AbortController(),mac=new AbortController();let won=false,timer;
 signal.addEventListener('abort',()=>{mac.abort();if(!won)own.abort()});      // 话一发出去也算作废：那时已经听成了，手机那路照样要记账
 const mine=askModel(blob,own.signal).then(own=>({own})),soon=await Promise.race([mine,new Promise(ok=>timer=setTimeout(ok,1000))]);clearTimeout(timer);
 if(soon||signal.aborted)return soon||{own:null};
 const theirs=askSharp(blob,mac.signal,how).then(got=>({own:null,got,helped:true})),done=one=>one.own!=null||one.got;
 let first=await Promise.race([mine,theirs]);if(!done(first)){const [a,b]=await Promise.all([mine,theirs]);first=done(a)?a:b}
 won=!signal.aborted;mac.abort();return first;
}
// 电脑没赶上、没听出话来都返回空，由手机接着听；连着两句没赶上就歇半分钟，别句句白等
async function askSharp(blob,signal,how){
 const began=Date.now();let timer;
 try{
  const late=new Promise((_,no)=>timer=setTimeout(()=>no(Error('太久没回')),hearBy(blob)));
  const data=await Promise.race([late,fetch('/voice/transcribe',{method:'POST',headers:{...headers,'Content-Type':blob.type},body:blob,signal}).then(async res=>{const data=await res.json();if(!res.ok&&!data.quiet)throw Error('没听成');return data})]);
  macSlips=0;if(data.elsewhere)return data;if(!data.ok||!data.text||data.unsure||!data.sharp)return null;
  const rest=addressed(data.text,how);return rest?{...data,text:rest}:{quiet:true,hailed:true};
 }catch(error){if(!signal.aborted){slip(error.message,began,false,'mac');if(++macSlips>1){macSlips=0;macRest=Date.now()+30000}}return null}
 finally{clearTimeout(timer)}
}
async function transcribe(clip,ready,how=called){
 if(waitingForWake())how='';else if(part)how||='free';                                  // 接着前半句说的，不用再叫
 const current=++question,controller=upload=ready?.control||new AbortController();turn='recognizing';known=how;doing=clip.raw;paint();
 try{
  let data=await ready?.result;if(data?.quiet&&!data.hailed&&how&&!ready.how)data=null;      // 提前认的时候还没听到叫它，现在算了
  data||=current===question&&await recognize(clip(),controller,how);if(current!==question)return;   // 提前那次没成就整段再来一次
  resumeIfCalled(data);
  if(data.hailed){onlyName(how);return}
  const echo=cutting&&data.text&&echoed(data.text);if(echo==='yes')toast('等它念完再说一遍「确认」');
  if(cutting&&data.text&&!part&&!backlog.length&&!cutter.talking&&nodding(data.text)){turn='';goOn(true);return}
  if(cutting&&(!NATIVE||!player?.over)&&cutFrom!==null&&!waiting&&data.text&&!part&&!backlog.length&&!cutter.talking&&letters(data.text).length>3&&mirrored(data.text,cutFrom,letters(data.text).length>6?.4:.5)){turn='';goOn();return}      // 停错了：整句听完，就是它自己刚念的那句。短的听岔一两个字就占一半，才放宽
  if((data.quiet||echo)&&!data.elsewhere&&(part||backlog.length)){turn='';if(!listenNext())rearm();return}      // 前面还有半句等着
  if(data.quiet||echo){turn='';if(cutting&&!data.elsewhere)goOn();else finish();if(data.elsewhere)yieldEar();return}   // 不是人声，或归别的窗口听：当没听见
  if(clip.torn){keepDraft(whole(data.text));dropPart();finish('前半截没带过来，补全后按回车，或者重说一遍');return}
  if(data.unsure){                                         // 没法确认是不是人声：放进输入框，等用户自己发
   keepDraft(whole(data.text));dropPart();
   finish('没把握听准，核对后按回车发送');return;
  }
  const text=whole(data.text);if(!waiting&&(data.more||backlog.length||cutter.talking)){waitMore(text,data.more?MORE_MS:0);return}      // 没说完，或者又接着说了
  await ask(text,true);
 }catch(error){if(current!==question)return;const why=error.error||'识别服务暂不可用，请再说一遍';if(part)halfLost();else if(backlog.length){toast(why);turn='';listenNext()}else finish(why)}
}
orb.onclick=()=>{
 if(TOAPP&&idle()){toApp();return}
 wake();talked();
 const now=phase();
 if(now==='away'&&yielding()){takeMic();return}
 if(['off','starting','phone'].includes(now))begin(now);else if(now==='speaking')hush();else if(turn)cancelQuestion();
 else if(now==='elsewhere'){claim();setMuted(false)}
 else if(now==='denied')setMuted(false);else if(seen()==='standby')waitingForWake()?setWay(false):openFor(FREE_MS);else if(now!=='gesture'&&now!=='opening')setMuted(!muted);
};
byId('mute').onclick=()=>setMuted(!muted);
byId('typed').onsubmit=event=>{
 event.preventDefault();const box=byId('words'),text=box.value.trim();
 if(text&&state?.running){box.value='';wake();if(elsewhere)takeOver();getReady(true);ask(text)}
};
voice.onchange=()=>{silent=false;stood=0;stopAudio();paint();remember('speaker',voice.value);wakeVoice(true)};
byId('sample').onclick=()=>{if(elsewhere)takeOver();if(!turn)play(voice.selectedOptions?.[0]?.dataset.hello||'你好，我是你的语音助手')};
auto.onchange=()=>{remember('auto',auto.checked?'1':'0');if(!auto.checked)hush()};
function primeSound(){new Audio(URL.createObjectURL(wav(new Float32Array(1600),16000))).load()}   // 浏览器第一次放声音要先启动几秒，先备好
document.addEventListener('pointerdown',()=>{if(sound&&sound.state!=='running'&&ear)wake()});
// 到了就听，当作在这里点了圆钮：App 的锁屏按钮、侧边按钮，和网页版跳过来的都走这里。正听着、说着、念着的不打断
const tapped=orb.onclick;
async function goTalk(){
 for(let i=0;reading&&i<50;i++)await new Promise(done=>setTimeout(done,100));   // 正查着状态：等它查完，不然这次白问
 remember('here','1');talked();if(!listening())setMuted(false);await refresh();
 if(['off','elsewhere','phone'].includes(phase()))tapped();if(byName())openFor(15000);      // 开前台、从电脑接过来要几秒，留够时间直接说
}
const wished=()=>{const until=window.__tnWish;delete window.__tnWish;return Date.now()<until&&!document.hidden};
if(NATIVE){
 window.__tnTalk=()=>{goTalk()};               // 按的时候脚本还没到的，App 先留个 __tnWish（到什么时候为止），脚本到了再听
 window.__tnEarBack=()=>{if(shut)joined=false;shut=false;denied='';syncEar();if(!joined)refresh()};          // 电话挂了、别的 App 用完麦克风、解锁了
 window.__tnVoiceLock=shutUp;
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)denied=''});   // 回到眼前就重新试：打断结束系统不一定会说
}
window.addEventListener('pagehide',()=>{saveHalf();lendEar();leave()});
const pageHold=window.__towerHold;window.__towerHold=()=>!!pageHold?.()||!idle()||yielding()||!!busy||!!waiting||cutter.talking||!!packing||!!part||!!backlog.length||!!overtaken||!!lineup.length||owing();      // 服务端更新了页面要自己换：说着、想着、念着、等下文、等他点头时先别换
function revive(){forget();half=JSON.parse(passed('half'));packing=null;delete headers['X-Voice-Locked'];leaving=own=joined=shut=false;kept=later=null;rival=passed('rival')||'';gave=!!rival;keepIt=false;state=undefined;former=passed('owner');away=left();arrive()}
window.addEventListener('pageshow',event=>{if(event.persisted)revive()});   // 点返回时页面可能原样恢复
'''
