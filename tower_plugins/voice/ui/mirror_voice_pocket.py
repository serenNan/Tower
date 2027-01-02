"""锁屏或切走后，手机 App 在自己的进程里接着跑的那份语音脚本：和网页是同一套，外面包一层没有页面的壳。
App 只给四样：发请求（http）、定时（later）、收音听写那些消息（post）、放一段声音（sound），都从 __tnBack 回话。"""
import json

from . import mirror_voice_ball as ball
from .mirror_voice_audio_ui import JS as AUDIO_JS
from .mirror_voice_away import SETTLE_JS
from .mirror_voice_core import BASE_JS, STATE_JS
from .mirror_voice_ear import JS as EAR_JS

SHELL = r'''
const window=globalThis,app=globalThis.__tower,handed=JSON.parse(app.given);      // handed：网页交过来的窗口编号、口令、选择和手上的事
let calls=0;const waits=new Map(),timers=new Map();
window.__tnBack=(id,failed,data)=>{const wait=waits.get(id);waits.delete(id);if(wait)failed?wait[1](Error(failed)):wait[0](data)};
window.__tnTick=id=>{const timer=timers.get(id);if(!timer)return;if(timer.every)app.later(id,timer.every);else timers.delete(id);timer.run()};
const call=(name,...args)=>new Promise((ok,fail)=>{waits.set(++calls,[ok,fail]);app[name](calls,...args)});
const setTimeout=(run,ms=0)=>{timers.set(++calls,{run});app.later(calls,ms);return calls},clearTimeout=id=>timers.delete(id);
const setInterval=(run,ms)=>{timers.set(++calls,{run,every:ms});app.later(calls,ms);return calls};
const queueMicrotask=run=>Promise.resolve().then(run);
const ABC='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/',CODE=Object.fromEntries([...ABC].map((char,at)=>[char,at]));
function btoa(raw){
 let out='';
 for(let i=0;i<raw.length;i+=3){
  const bits=raw.charCodeAt(i)<<16|(raw.charCodeAt(i+1)||0)<<8|(raw.charCodeAt(i+2)||0);
  out+=ABC[bits>>18]+ABC[bits>>12&63]+(i+1<raw.length?ABC[bits>>6&63]:'=')+(i+2<raw.length?ABC[bits&63]:'=');
 }
 return out;
}
function atob(text){
 let out='',bits=0,size=0;
 for(const char of text){const value=CODE[char];if(value===undefined)continue;bits=(bits<<6|value)&0xffffff;size+=6;if(size>=8){size-=8;out+=String.fromCharCode(bits>>size&255)}}
 return out;
}
const bytes=raw=>Uint8Array.from(raw,char=>char.charCodeAt(0));
class Blob{constructor(parts,{type=''}={}){this.type=type;this.data=parts[0] instanceof ArrayBuffer?parts[0]:parts[0].buffer;this.size=this.data.byteLength}async arrayBuffer(){return this.data}}
class URLSearchParams{
 constructor(from={}){this.rows=typeof from==='string'?from.split('&').filter(Boolean).map(pair=>pair.split('=').map(part=>decodeURIComponent(part.replace(/\+/g,' ')))):Object.entries(from)}
 set(key,value){this.rows=[...this.rows.filter(row=>row[0]!==key),[key,value]]}
 toString(){return this.rows.map(row=>row.map(encodeURIComponent).join('=')).join('&')}
}
class AbortController{constructor(){const run=[];this.signal={aborted:false,run,addEventListener:(_,fn)=>run.push(fn)}}abort(){if(this.signal.aborted)return;this.signal.aborted=true;for(const fn of this.signal.run)fn()}}
async function fetch(path,{method='GET',headers={},body,signal}={}){
 const clip=body instanceof Blob?base64(new Uint8Array(await body.arrayBuffer())):'';
 const stopped=new Promise((_,fail)=>signal?.addEventListener('abort',()=>fail(Error('取消'))));
 let got;try{got=await Promise.race([call('http',method,path,JSON.stringify(headers),clip?'':body||'',clip),stopped])}catch(error){throw signal?.aborted?error:new TypeError(error.message)}
 return {ok:got.status>=200&&got.status<300,status:got.status,json:async()=>JSON.parse(got.text),blob:async()=>new Blob([bytes(atob(got.data)).buffer],{type:got.type})};
}
const box=store=>({getItem:key=>store[key]??null,setItem:(key,value)=>{store[key]=String(value)},removeItem:key=>{delete store[key]}});
const localStorage=box(handed.kept),sessionStorage=box(handed.passes),navigator={userAgent:'TowerApp pocket',maxTouchPoints:0},parts={};
const blank=()=>({dataset:{},style:{setProperty(){}},classList:{toggle(){}},value:'',textContent:'',hidden:false,checked:true,addEventListener(){},setAttribute(){}});
const byId=id=>parts[id]||=blank(),main=blank(),token=handed.token,MINI=true;window.__tnMe=handed.page;
const document={hidden:false,hasFocus:()=>true,querySelectorAll:()=>[],addEventListener(){}},location={pathname:handed.path,href:''};
window.isSecureContext=true;window.addEventListener=()=>{};window.webkit={messageHandlers:{towerVoice:{postMessage:body=>call('post',JSON.stringify(body))}}};
const dress=now=>{main.dataset.phase=now},nothing=()=>{},show=nothing,keepNote=nothing,showLog=nothing,draw=nothing,begin=nothing,phoneText=()=>'';
// 灵动岛和锁屏卡上的一问一答；没当成对它说的就撤下来，派出去的结果和上一问无关，只留结果
// 岛什么时候开、什么时候收：他一开口就开，他在说、它在想、在念都留着，中间不缩；都停了才收
// pop：要它开着，还开着的 App 只换字；false 是收起来；不给就是只换字。stay：至少还要开几秒，App 多留一截，脚本万一停了岛也会自己收
let asked='',said='',page='',brewing=false,aloud=false;      // page：回答长，岛上只放得下三行，眼下显示的是从哪句起的；brewing：声音正在合成；aloud：这段答案念出声了
const showWords=how=>call('post',JSON.stringify({op:'words',asked,said:page,...how})).catch(nothing);
function words(mine,reply,pop,from=reply){
 if(pop)flipLater();if(reply!==said)aloud=false;
 if(mine===asked&&reply===said&&!pop)return;asked=mine;said=reply;page=from;turnIsland(pop);
}
let resting=0,restAt=0,watching=0;      // resting：眼下这样再过多久就收，0 是先不收；restAt：从几时算起
function turnIsland(pop){
 showWords({pop,...(pop&&{stay:player?Math.ceil(player.duration)+5:60})});
 if(pop!==undefined){clearTimeout(watching);resting=0;if(pop)watching=setTimeout(watch,500)}
}
// 停了两秒收；想了十二秒还没想好也先收，出声时再开；没念出声、只能看字的，按字数多留一会儿
function watch(){
 if(player)aloud=true;
 const now=main.dataset.phase,next=before||cutting||now==='speaking'?0:now==='thinking'?12000:aloud||!said?2000:Math.min(15000,3000+said.length*120);
 if(next!==resting){resting=next;restAt=Date.now()}
 if(next&&!onset&&now!=='recognizing'&&Date.now()-restAt>=next)turnIsland(false);else watching=setTimeout(watch,500);      // 刚出声、正在听写的先等等，免得收了又弹；只是响声，过后照收
}
// 出声的那一刻要它开着，写的就是正念的；声音合不出来的，也开着给他看字。中途取消的、只是应一声「稍等」的不弹
function openAloud(){
 const was=brewing,text=saying||said;brewing=!!loading;
 if(was&&!brewing&&text&&text!==hint&&(player||silent))words(text===said?asked:'',text,true);
}
// 念得久：隔几秒翻到正念的那句，念完换回整段，长按还看得全。有响声停下来的先不翻
const FLIP_MS=5000;let flipping=0;
function flipLater(){clearTimeout(flipping);flipping=setTimeout(flip,FLIP_MS)}
function flip(){
 const rest=player&&!player.paused&&!hinting()&&unsaid(saying,player.currentTime,player.duration);
 if(!rest&&!before&&!cutting){if(page!==said)flipping=setTimeout(()=>{page=said;showWords()},FLIP_MS);return}
 if(guessed&&waited++){giveUp();return flipLater()}      // 撤下后也要记得换回整段
 flipLater();if(rest&&rest!==page){page=rest;showWords()}
}
// 正说着的字也报上去：一秒最多一次，太密系统会拦；话长了留最后几句。没听成话就换回上一问一答
let before=null,opened=false,hearingNow='',pace=0;      // before：他正说着，岛上原来写的是什么；opened：这一句已经叫它开过
function showLive(text){
 hearingNow=text;
 if(text){guessed=false;if(!before){before=[asked,said,page];opened=false}if(!pace)sayLive();return}
 queueMicrotask(()=>{if(before&&!hearingNow){const [mine,reply,from]=before;words(mine,reply,player&&!player.paused?undefined:false,from);before=null}});      // 紧接着就要写定稿的不用还原，免得空一下
}
function sayLive(){
 pace=before?setTimeout(sayLive,1000):0;if(!before)return;
 words(hearingNow.length>60?'…'+hearingNow.slice(-59):hearingNow,'',!opened||undefined);opened=true;
}
// 手机听写慢时头几个字要两三秒才出来：连着出声半秒多就先展开，字到了再填。猜错一回（只是响声）下次就多等一会儿，听成一句再放回来：吵的地方不老是弹，长话也不用等到出字才展开
// 十秒还没字就撤下；念着时停下来听的不猜，岛上还是正念的答案
const ONSET_MS=[600,1500,3000,6000];let onset=0,guessed=false,fooled=0,waited=0;
const giveUp=()=>{guessed=false;if(main.dataset.phase!=='muted')fooled++;showLive('')};
function openNow(){
 onset=0;if(before||main.dataset.phase!=='hearing')return;
 if(!cutter.sofar){onset=setTimeout(openNow,200);return}      // 正好停顿：也可能只是咳了一声，再等等看
 before=[asked,said,page];opened=guessed=true;waited=0;words('……','',true);
}
function openEarly(){
 const now=main.dataset.phase;
 if(now==='hearing'){if(!before&&!onset&&!cutting)onset=setTimeout(openNow,ONSET_MS[Math.min(fooled,3)]);return}
 clearTimeout(onset);onset=0;if(guessed)queueMicrotask(()=>{if(guessed&&before&&!['hearing','recognizing'].includes(main.dataset.phase))giveUp()});      // 说完到开始听写之间会闪一下「在听」，不算
}
// 边说边写没赶上的，听出来那一刻展开一次；again：离开前就问了的，接手时补写上去，他这会儿没开口
// 上回声音就没合出来的，派出去的结果不会再念：直接展开给他看字；选了「问了才念」的不弹
function addNote(role,text,temp,again){
 const shown=again||before&&opened;before=null;guessed=false;if(role==='me')fooled=0;
 role==='me'?words(text,'',!shown||undefined):role==='news'?words('',text,silent&&state.tell!==false||undefined):words(asked,text);
}
const fold=()=>{before=null;words('','',false)},dropNote=fold,resetLog=fold;
// 网页放声音的那几个用法，换成让 App 放
const URL={createObjectURL:blob=>blob,revokeObjectURL(){}};
class Audio{
 constructor(blob){this.src=blob;this.paused=true;this.at=0;this.duration=0}
 get currentTime(){return this.paused?this.at:Math.min(this.duration,(Date.now()-this.since)/1000)}
 load(){}
 async play(){
  this.paused=false;this.since=Date.now();
  const {length}=await call('sound',base64(new Uint8Array(await this.src.arrayBuffer())));
  if(this.paused)return;this.since=Date.now();this.duration=length;window.__tnSoundEnd=()=>{if(!this.paused){this.paused=true;this.at=length;this.onended?.()}};
 }
 pause(){if(this.paused)return;this.at=this.currentTime;this.paused=true;app.quiet()}
}
'''

REST = r'''
let goTo='',ended=false,mutedAt=0;      // mutedAt：在灵动岛上点的静音。后台关了麦克风就开不回来，所以占着、只是不听
headers['X-Voice-Locked']='1';
window.__tnOpenLater=url=>location.pathname=goTo=url;      // 锁着屏翻不了页：先当已经在看它，回来再打开
const wrapUp=()=>JSON.stringify({passes:handed.passes,kept:handed.kept,goTo});
// 不听了：手上的事收好，App 放开麦克风、收掉这份脚本
function finishUp(why){if(ended)return;ended=true;leave();app.over(why,wrapUp())}
function afterPaint(){openAloud();openEarly();if(joined&&!leaving&&!(mutedAt&&main.dataset.phase==='muted')&&['off','phone','elsewhere','denied','muted','away'].includes(main.dataset.phase))finishUp(main.dataset.phase)}
window.__tnPocketEnd=()=>{if(!ended){ended=true;leave()}return wrapUp()};
// 用户回来了：等手上这句落定再还给网页；又走了就接着听
let wraps=0;
window.__tnPocketWrap=async()=>{const mine=++wraps;await settled(8000,()=>mine===wraps);if(mine===wraps)finishUp('back')};
window.__tnPocketStay=()=>{wraps++};
// 灵动岛和锁屏卡上的两个按钮。正念着的，静音不打断，结束就不念了
window.__tnPocketMute=()=>{mutedAt=muted?0:Date.now();setMuted(!muted)};
window.__tnIsland=why=>jot('island',why);      // App 说灵动岛没开成、没更新，记一笔好查
window.__tnPocketOver=()=>{cancelQuestion();setMuted(true);finishUp('ended')};
const look={};if(look.image)call('post',JSON.stringify({op:'look',...look})).catch(nothing);      // 灵动岛上光球的图和动法，服务端照总表现画
lastTalk=Number(recall('talk'))||Date.now();vacant=1;refresh();
setInterval(()=>{if(Date.now()-fresh>90000)finishUp('lost');else if(mutedAt&&Date.now()-mutedAt>IDLE_MS)finishUp('muted');else{rest();refresh()}},5000);      // 一分半连不上就不占着麦克风了
'''

JS = '(()=>{'+SHELL+BASE_JS+EAR_JS+AUDIO_JS+STATE_JS+SETTLE_JS+REST+'})()'


def script():
    """手机每次锁屏来取：带上眼下那颗光球的图和动法。"""
    return JS.replace('const look={};', f'const look={json.dumps(ball.look())};')
