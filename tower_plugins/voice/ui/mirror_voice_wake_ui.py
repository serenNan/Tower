"""休眠叫一次后恢复实时；平时有两种说话方式：直接说就回，念着也能插嘴；或者叫了「小克」才理，没叫的话不发、不显示、不打断。叫没叫在本机判断。"""
import json

from tower_plugins.voice.talk.voice_wake import CALL, PLAIN

JS = ''.join(f"const {name}=new RegExp({json.dumps(rule, ensure_ascii=False)},'s');" for name, rule in (('CALL', CALL), ('PLAIN', PLAIN)))+r'''
const FREE_MS=8000,FOLLOW_MS=12000,FOLLOW_ASK_MS=20000,STANDBY_MS=3600000,MEDIA_HOLD_MS=4500,SELF_SPEAK_HOLD_MS=1500,WAKE_RETRY_MS=4500,WAKE_STALE_MS=10000;let freeUntil=0,freeTimer=0,called='',known='',mediaGuardUntil=0,mediaGuardTimer=0,mediaSavedAt=0,selfSpeakUntil=0,selfSpeakTimer=0,wakeMode=recall('wake')||'',wakeBroken=false,wakeBusy=false,wakePending=null,wakeRetry=null,wakeRetryAt=0,wakeGen=0,wakeMigrated=false;      // wakeBroken：本地存储写不进时走内存兜底；wakeRetry：同步失败保留本地选择下轮限频重试；wakeGen：防在途旧请求覆盖新切换；freeUntil：这之前开口不用叫；called：正说着的这句，free 不用叫，named 叫到了，空的是还没叫；known：正在认的那句
const currentWake=()=>wakeBroken?wakeMode:(recall('wake')??wakeMode);
const saveWake=val=>{wakeMode=val;try{localStorage.setItem('tower.voice.wake',val);wakeBroken=localStorage.getItem('tower.voice.wake')!==val}catch{wakeBroken=true}};
const clearWakeRetry=()=>{wakeGen++;wakePending=null;wakeRetry=null;wakeRetryAt=0;remember('wakeRetry','')};
const waitingForWake=()=>currentWake()==='once';
const manualByName=()=>currentWake()==='1';
const mediaGuardOn=()=>recall('mediaGuard')==='1';
const mediaGuarding=()=>{
 if(!mediaGuardOn())return false;
 const now=Date.now();
 return now<mediaGuardUntil||now-(Number(recall('mediaAt'))||0)<MEDIA_HOLD_MS;
};
function scheduleMediaPaint(){
 clearTimeout(mediaGuardTimer);
 mediaGuardTimer=setTimeout(()=>paint(),MEDIA_HOLD_MS+80);
}
function markSelfSpeak(keep=false){
 const now=Date.now();selfSpeakUntil=now+SELF_SPEAK_HOLD_MS;
 remember('speakingAt',String(now));
 clearTimeout(selfSpeakTimer);
 if(keep)selfSpeakTimer=setTimeout(()=>{if(speaking())markSelfSpeak(true)},1000);
}
const selfSpeaking=()=>speaking()||Date.now()<selfSpeakUntil||Date.now()-(Number(recall('speakingAt'))||0)<SELF_SPEAK_HOLD_MS;
function markMediaAudio(level){
 if(!((Number(level)||0)>.01)||!mediaGuardOn()||selfSpeaking())return;
 const now=Date.now(),was=mediaGuarding();
 mediaGuardUntil=now+MEDIA_HOLD_MS;
 if(now-mediaSavedAt>=2000){mediaSavedAt=now;remember('mediaAt',String(now))}
 scheduleMediaPaint();
 if(!was)paint();
}
const byName=()=>waitingForWake()||manualByName()||mediaGuarding();
async function syncDeskWake(value,retrying=false){
 wakePending=value;wakeRetry=null;remember('wakeRetry',String(Date.now()));
 if(wakeBusy)return;
 wakeBusy=true;
 if(!retrying&&!busy)version++;
 let want=value,gen=wakeGen;
 try{
  while(wakePending!==null){
   want=wakePending;wakePending=null;gen=wakeGen;
   try{
    await request('/voice/wake',{wake:want,local:true});
   }catch(error){
    if(gen!==wakeGen)continue;
    wakeRetry=wakePending!==null?wakePending:want;wakeRetryAt=Date.now();wakePending=null;
    remember('wakeRetry',String(wakeRetryAt));
    if(!retrying)toast(error.message);
    return;
   }
   if(gen!==wakeGen)continue;
   if(state)state.desk_wake=want;
  }
  if(gen===wakeGen){wakeRetry=null;wakeRetryAt=0;remember('wakeRetry','');if(!busy)version++}
 }finally{wakeBusy=false}
}
function syncRemoteWake(data){
 if(!data||!('desk_wake' in data)||wakeBusy||wakePending!==null)return;
 if(wakeRetry!==null){
  if(data.desk&&Date.now()-wakeRetryAt>=WAKE_RETRY_MS){const retry=wakeRetry;wakeRetry=null;syncDeskWake(retry,true)}
  return;
 }
 const shared=recall('wakeRetry');
 if(shared){
  const at=Number(shared)||0;
  if(at&&Date.now()-at<WAKE_STALE_MS)return;      // 10 秒内同机别窗在办，不用服务端旧值覆盖
  if(data.desk){remember('wakeRetry',String(Date.now()));syncDeskWake(currentWake(),true)}
  return;
 }
 const now=currentWake();
 if(data.desk_wake===null){
  if(data.desk&&now&&!wakeMigrated){wakeMigrated=true;syncDeskWake(now)}
  return;
 }
 if(typeof data.desk_wake!=='string'||!data.desk||now===data.desk_wake)return;
 saveWake(data.desk_wake);
 if(waitingForWake())settleRest();
 else{freeUntil=0;called='';if(!manualByName()){mediaGuardUntil=0;mediaSavedAt=0;clearTimeout(mediaGuardTimer);remember('mediaAt','0')}talked();syncEar()}
}
// 同一设备的页面共用开口方式。休眠不关麦，也不改播报静音。
function restOnce(sync=true){clearWakeRetry();saveWake('once');settleRest();if(sync&&isDesk())syncDeskWake('once');else if(!busy)version++}
function settleRest(){
 freeUntil=0;called='';known='';hushed++;dropBetween();dropPart();forget();calmDown();
 if(turn==='recognizing')cancelQuestion();
 else if(speaking()||player||cutting)stopAudio();
 talked();syncEar();
}
window.addEventListener('storage',event=>{
 if(event.key==='tower.voice.wake'){if(!busy)version++;wakeGen++;wakePending=null;wakeMode=event.newValue||'';wakeBroken=false;wakeRetry=null;if(waitingForWake())settleRest();else paint();return}
 if(event.key==='tower.voice.mediaAt'){if(event.newValue==='0'){mediaGuardUntil=0;clearTimeout(mediaGuardTimer)}else if(mediaGuarding())scheduleMediaPaint();paint();return}
 if(event.key==='tower.voice.mediaGuard'){if(mediaGuarding())scheduleMediaPaint();else clearTimeout(mediaGuardTimer);paint()}
});
function resumeIfCalled(data){
 if(!waitingForWake()||!data||data.elsewhere||!(data.hailed||data.text&&!data.quiet&&!data.unsure))return;
 clearWakeRetry();saveWake('');freeUntil=0;called='free';talked();paint();if(isDesk())syncDeskWake('');
}
// 不用叫的几种：直接说的方式、刚叫过一声、它刚问完话、有事等点头、前半句还在等下文
const free=()=>!waitingForWake()&&(!byName()||!!waiting||!!part||Date.now()<freeUntil);
const strict=()=>waitingForWake()||byName()&&!waiting&&!(saying&&!mediaGuarding()&&ASKS.test(saying.slice(-40)));      // 念着的时候：等确认或反问时可直接答，其余只有「小克」能打断
function followWindow(text,asked){
 if(!byName()||waitingForWake())return 0;
 if(waiting)return FOLLOW_ASK_MS;
 if(mediaGuarding())return 0;
 if(text&&ASKS.test(text.slice(-40)))return FOLLOW_ASK_MS;
 return asked?FOLLOW_MS:0;
}
const summon=text=>CALL.exec(text)?.[1]??null;
// 半句里：停在「小白」上的先不算，后面可能是「小白菜」
const summonHalf=text=>/[小晓筱][白百柏][^\p{L}\p{N}]*$/u.test(text)?null:summon(text);
// 去掉「小克」剩下的话；只叫了一声是空的，没叫返回 null。直接说的方式一个字不动
function addressed(text,how){
 if(waitingForWake())return summon(text);
 if(!byName())return text;
 return how==='free'?PLAIN.exec(text)?.[1]??text:summon(text)??(how?text:null);
}
const standing=()=>byName()&&!free()&&!(called&&(cutting||cutter.talking))&&!(known&&turn==='recognizing');
// 界面上的状态：等着人叫时，听到别的响动不变样
function seen(){const now=phase();return ['listening','hearing','recognizing'].includes(now)&&standing()?'standby':now}
function openFor(ms){freeUntil=Math.max(freeUntil,Date.now()+ms);clearTimeout(freeTimer);freeTimer=setTimeout(()=>paint(),Math.max(0,freeUntil-Date.now())+50);paint()}
// 叫到了：响一声，亮起来，接下来几秒直接说
function answerCall(){called='named';ring('wake');getReady();paint()}
// 只叫了一声：等他接着说。后面的话说不定已经说完、正说着，都不用再叫
function onlyName(how){
 turn='';if(!how)answerCall();
 dropEarly();called='free';backlog=backlog.map(([clip])=>[clip,null,'free']);
 if(part||backlog.length){if(!listenNext())rearm()}else if(!cutter.talking)finish();
 openFor(FREE_MS);
}
// 念着的时候手机听写用不了：这句说完交给电脑认，叫了小克才停。认回来时已经念完了也照办
let macTurn=null;      // 一句一句认：前一句只叫了一声的，后一句不用再叫
async function askMac(clip){
 const before=macTurn,mine=doubts,quiet=hushed,blob=wav(clip,sound.sampleRate),from=player.currentTime-clip.length/sound.sampleRate,control=new AbortController();let done;macTurn=new Promise(ok=>done=ok);
 try{
  await before;const how=free()?'free':'',data=await recognize(blob,control,how).catch(()=>null);
  if(!data||data.quiet&&!data.hailed||quiet!==hushed||!listening()||turn==='thinking')return;
  const one=[()=>blob,{control,how,result:data},how];if(turn){backlog.push(one);return}
  if(overhear()&&!cutting){cutFrom=mine===doubts?from:null;giveWay('叫了小克')}
  const run=transcribe(...one);if(data.hailed)await run;
 }finally{done()}
}
function setWay(on,sync=true){clearWakeRetry();const val=on?'1':'';saveWake(val);freeUntil=0;called='';if(!on){mediaGuardUntil=0;mediaSavedAt=0;clearTimeout(mediaGuardTimer);remember('mediaAt','0')}talked();syncEar();if(sync&&isDesk())syncDeskWake(val);else if(!busy)version++}
'''
