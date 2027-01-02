"""语音页和各页面圆钮共用的部分：请求、刷新状态、本机记住的选择。用之前要先有 byId、main、token、MINI。"""
from html import escape

from tower_plugins.voice.talk.cast import CAST, WHERE, by

VOICES = ''.join(f'<optgroup label="{label}">'+''.join(
    f'<option value="{voice}" data-about="{escape(CAST[voice]["about"])}" data-hello="{escape(CAST[voice]["hello"])}">{escape(CAST[voice]["name"])}</option>'
    for voice in by(where))+'</optgroup>' for where, label in WHERE.items())

BASE_JS = r'''
let state,joined=false,reading=false,busy=false,timer,version=0;
function toast(text){clearTimeout(timer);byId('notice').textContent=text;timer=setTimeout(()=>byId('notice').textContent='',4000);if(MINI)show(4000)}
// 网页版跳进 App 时带的口令：看得到本站页面的才算得出，两分钟内有效；外面的链接带个参数混不进来
const minute=()=>Math.floor(Date.now()/6e4);
function passcode(at){
 let a=0xdeadbeef,b=0x41c6ce57;
 for(const char of token+at){const n=char.charCodeAt(0);a=Math.imul(a^n,2654435761);b=Math.imul(b^n,1597334677)}
 a=Math.imul(a^a>>>16,2246822507)^Math.imul(b^b>>>13,3266489909);b=Math.imul(b^b>>>16,2246822507)^Math.imul(a^a>>>13,3266489909);
 return (4294967296*(2097151&b)+(a>>>0)).toString(36);
}
const me=window.__tnMe||Math.random().toString(36).slice(2),headers={'X-Board-Token':token,'X-Voice-Page':me};
function postOptions(body){return {method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify(body)}}
async function request(path,body){
 const opts=body?{...postOptions(body),keepalive:true}:{cache:'no-store',headers};   // 发出后马上换页也要送到
 const response=await fetch(path,opts), data=await response.json();
 if(!response.ok||data.ok===false)throw Error(data.error||data.message||'操作未确认，请先核实');return data;
}
const recall=key=>{try{return localStorage.getItem('tower.voice.'+key)}catch{return null}};
const remember=(key,value)=>{try{localStorage.setItem('tower.voice.'+key,value)}catch{}};
// 只留给同一标签页的下一页，取一次就没了
const pass=(key,value)=>{try{value?sessionStorage.setItem('tower.voice.'+key,value):sessionStorage.removeItem('tower.voice.'+key)}catch{}};
const passed=key=>{try{const value=sessionStorage.getItem('tower.voice.'+key);pass(key);return value}catch{return null}};
'''

STATE_JS = r'''
function render(data){
 if(state&&state.pane_id!==data.pane_id){cancelQuestion();resetLog()}
 if(data.running)channel=data.channel||'phone';
 state=data;syncRemoteMute(data);syncRemoteWake(data);draw(data);voiceDue();showPending(data.pending);showLog(data.log||[]);syncEar();if(data.restarting)sayRestart(data.restarting);tell(data.news);
}
async function refresh(){
 if(document.hidden||reading||busy||leaving)return;reading=true;const current=version,held=claims;
 try{const data=await request('/voice/m'+(MINI?'?mini=1':''));fresh=Date.now();lost=false;
  if(current===version){
   if(held===claims)place(data.active);render(data);
   if(!joined){joined=true;resume()}               // 打开后头一次查到，才知道能不能接上一页；只接一次
  }
 }
 catch(error){if(!MINI)toast(error.message)}finally{reading=false;if(current!==version&&!busy)refresh()}
}
// 换页接续：在等的回答、没念完的话留给同一标签页的下一页，取出即删；过了一分钟不再补。Mac 版 Tower 里由悬浮的那颗接：页面里那颗把它放到 localStorage
function resume(){
 if(turn||speaking()||elsewhere||shut||channel!=='web'||!state?.running)return;
 const over=(window.__tnFloat||MINI&&!out())&&recall('carry');if(over)remember('carry','');
 const item=JSON.parse(over||passed('carry'));
 if(!item||Date.now()-item.at>60000){kept=null;return}      // 过期的连内存里那份也不要，免得换页时又当成刚说的
 if(item.draft){keepDraft(item.draft);paint();return}
 if(item.said){ask(item.said);return}
 if(item.say){if(MINI)addNote('bot',item.say);play(item.say);return}
 if(item.pane!==state.pane_id)return;
 const current=++question;turn='thinking';askedAt=Date.now();addNote('me',item.text,true,true);carry(item);paint();awaitReply(new URLSearchParams(item.ask),current);
}
// 对着手机说「在电脑上打开某某」：看得见的电脑页面每 5 秒报一声自己在、多久前用过，手机开着语音时改成每秒，叫翻就翻。没开过语音的页面也报，不查别的
const DESK=!NATIVE&&!window.__tnFloat&&!!window.matchMedia?.('(hover:hover) and (pointer:fine)').matches;
let chasing=0,usedAt=DESK&&Number(passed('used'))||0;
async function chase(){
 if(!DESK||chasing||document.hidden)return;
 for(chasing=1;!document.hidden;await new Promise(done=>setTimeout(done,1000)))try{
  if(document.hasFocus())usedAt=Date.now();
  const {go,near}=await request('/voice/m?far=1&desk='+Math.min(99999,Math.round((Date.now()-usedAt)/1000)));
  if(go&&!already(go)&&!await turnTo(go)){leap(go);break}
  if(!near)break;
 }catch{break}
 chasing=0;
}
const unseen=()=>fetch('/voice/m?far=1&desk=gone',{headers,keepalive:true}).catch(()=>{});      // 走了、被挡住了马上说一声，别往这里翻
if(DESK){
 document.addEventListener('visibilitychange',()=>document.hidden?unseen():chase());
 window.addEventListener('pagehide',()=>{pass('used',String(usedAt));unseen()});window.addEventListener('pageshow',chase);
 queueMicrotask(chase);                         // 一到就报：刚翻过来接着说下一句也翻得动
}
const holdOn=()=>{if(document.hidden&&!NATIVE&&own&&!leaving&&!idle()){const at=version;fetch('/voice/m?far=1',{headers}).then(r=>r.ok?r.json():null).then(d=>{if(d&&at===version){syncRemoteMute(d);syncRemoteWake(d)}}).catch(()=>{})}};      // 被挡住了，但话还没说完、没念完：报一声还在用，顺带同步远程静音和模式
function leaveScreen(){
 if(handedOver())return;
 if(telling&&loading)stopAudio();if(state)syncEar();   // 结果还没念出声就切走：停下，还回去
 if(own&&idle()&&!leaving){own=false;request('/voice/ear',{page:me,leave:true}).catch(()=>{})}   // 让给看得见的页面；还在等回答、在念就先占着
}
'''
