"""各主页面的语音圆钮：不进语音页也能对话。装在影子树里，元素编号和样式不与所在页面冲突。
收音、识别、问答、播报都用语音页那一套，这里只有圆钮、贴着它的文字框和它们的位置。圆钮一直在，框只在有人说话、要用户管的时候才有。"""
import hashlib
import json

from .mirror_voice_audio_ui import JS as AUDIO_JS
from .mirror_voice_away import JS as AWAY_JS
from .mirror_voice_box import CSS as BOX_CSS, JS as BOX_JS, REACH
from .mirror_voice_core import BASE_JS, STATE_JS, VOICES
from .mirror_voice_css import ORB, TELL
from .mirror_voice_ear import JS as EAR_JS
from .mirror_voice_glide import JS as GLIDE_JS
from .mirror_voice_look import HALO, NOTE_COLORS, NOTE_DOUBLE, NOTE_SINGLE, REST_MARK, when
from .mirror_voice_menu import CSS as MENU_CSS, HTML as MENU, JS as MENU_JS, MARK
from .mirror_voice_place import JS as PLACE_JS
from .mirror_voice_size import DEFAULT

TELLING = when(TELL, '#tell')+'{display:flex;flex-direction:column;gap:2px;font-size:15px}'

# 壳不占位置，圆钮和文字框各自对着屏幕定位：别给壳加 translate，会把两样一起带走。
# 用户拖过就待在他放的地方，见 mirror_voice_place.py；没拖过的，电脑上每一页都在顶栏正中，手机上每一页都在右下角同一个点，翻页、滚动都不动：124 刚好在各页输入栏、底栏、看板「工作总管」之上，「提问导航」挪到它上面；#floor 量出这条线
CSS = ''':host{all:initial;display:contents;--orb:var(--orb-size,'''+str(DEFAULT)+'''px);--base:18px;--fill:color-mix(in srgb,var(--fg) 7%,transparent);color:var(--fg);font:14px/1.5 var(--sans)}
@media(max-width:899px){:host{--base:calc(env(safe-area-inset-bottom) + 134px)}}
[hidden]{display:none!important}
'''+ORB+'''
#orb{position:fixed;z-index:37;right:0;bottom:0;translate:calc(-1 * var(--x,18px)) calc(-1 * var(--y,var(--base)));width:var(--orb);height:var(--orb);touch-action:none;-webkit-user-select:none;user-select:none;--halo:0 4px 14px '''+HALO+'''}
'''+':host([desk]) #orb{z-index:61;top:0;bottom:auto;left:0;right:auto;translate:calc(var(--mid) - 50%) var(--t)}'+'''
/* 手机上选了小的，能点的地方还是 44 */
@media(max-width:899px){#orb:before{content:"";position:absolute;inset:min(0px,(var(--orb) - 44px)/2)}}
#floor{position:fixed;bottom:var(--base);height:env(safe-area-inset-top);visibility:hidden}
:focus-visible{outline:2px solid var(--done);outline-offset:2px}
p{margin:0;overflow-wrap:anywhere;white-space:pre-line}p:empty,small:empty,output:empty{display:none}
#bubble>*{flex:none}#mine,#answer{flex:0 1 auto;min-height:1.5em}
#mine,#answer,#confirmText{touch-action:pan-y;overscroll-behavior:contain;overflow:auto}#mine,#answer{font-size:17px}#answer{max-height:40vh}#mine{max-height:30vh}#mine:has(+#answer:not(:empty)){color:var(--mute);font-size:14px}
#tell{display:none}'''+TELLING+'''#tell small{color:var(--mute)}small,output{font-size:14px;color:var(--mute)}output{display:block}
#confirm{display:grid;grid-template:auto minmax(24px,1fr) auto/1fr 1fr;gap:8px;flex:0 1 auto;min-height:0;margin:4px 0 2px}#why,#confirmText{grid-column:1/-1}#confirmText{box-sizing:border-box;max-height:30vh;padding:10px 14px;border-radius:14px;background:var(--fill);font-size:15px}
button{font:inherit;color:inherit}#confirm button{min-height:44px;padding:0 18px;border:0;border-radius:22px;background:var(--fill);font-size:15px;cursor:pointer}#confirm .primary{background:var(--acc);color:var(--acc-fg);font-weight:600}
#jumps{display:flex;flex-wrap:wrap;justify-content:center;gap:8px;margin-top:4px}#jumps[hidden]{display:none}
#jumps button{display:inline-flex;align-items:center;justify-content:center;gap:5px;min-height:40px;max-width:100%;padding:0 14px;border:0;border-radius:20px;background:var(--fill);color:var(--fg);font-size:14px;font-weight:500;cursor:pointer;line-height:1.2}
#bar{align-self:stretch;height:3px;margin-top:4px;border-radius:2px;background:var(--fill);overflow:hidden}#bar i{display:block;height:100%;border-radius:2px;background:var(--acc);transform-origin:0 50%;animation:drain 9s linear forwards}#bar[still] i{animation-play-state:paused}@keyframes drain{to{transform:scaleX(0)}}
#bubble[jump]{cursor:pointer}@media(hover:hover){#bubble[jump]:hover #answer{color:var(--acc)}}
#jumps button span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:18em}
#jumps button svg{width:13px;height:13px;flex:none;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
@media(min-width:900px){#confirm{grid-template-columns:1fr auto auto}#reject{grid-column:2}#confirm button{min-height:34px}#confirm button:hover{filter:brightness(1.06)}#jumps{justify-content:flex-end}#jumps button{min-height:32px;height:32px;padding:0 12px;font-size:13px}#jumps button:hover{filter:brightness(1.06)}}
@media(max-height:440px){#confirm{grid-template:auto minmax(40px,1fr)/1fr auto auto;margin:0}#confirmText{grid-column:1}#reject{grid-column:2}#confirm button{align-self:center}}      /* 手机横过来：按钮挪到话的右边 */
'''+BOX_CSS+MENU_CSS+'''::slotted([hidden]){display:none!important}'''

# 输入框留在影子树外面：页面的快捷键和「打字自动进输入框」靠目标元素认输入框，隔着影子树认不出来
TYPED = ('<form slot="typed" hidden style="margin:0"><input type="text" aria-label="核对听到的话，回车发送" autocomplete="off" style="width:100%;box-sizing:border-box;min-height:40px;'
         'margin:0;padding:6px 12px;border:1px solid var(--line);border-radius:20px;background:var(--bg);color:var(--fg);font:16px/1.4 var(--sans)"></form>')

BODY = '''<main data-phase="off"><i id="floor"></i><section id="bubble" hidden><span class="ball" id="bead" aria-hidden="true"><i></i></span><p id="mine"></p><p id="answer" aria-live="polite"></p><div id="jumps" hidden></div><small id="step" role="status"></small>
<div id="confirm" role="alertdialog" aria-labelledby="confirmText" hidden><small id="why"></small><p id="confirmText"></p><button id="reject">取消</button><button class="primary" id="accept">确认发送</button></div>
<slot name="typed"></slot>
<div id="tell" role="status"><span id="phase"></span><small id="hint"></small></div><small id="draft"></small><output id="notice" aria-live="polite"></output><div id="bar" aria-hidden="true" hidden></div></section>
<button id="orb" part="orb" aria-label="语音助手"><span class="beat-halo" id="beatHalo" aria-hidden="true"></span><span class="ball" id="ball"></span>'''+REST_MARK+'''<span class="beat-notes" id="beatNotes" aria-hidden="true"></span></button>
'''+MENU+'''
<span hidden><button id="mute"></button><button id="sample"></button><select id="voice">'''+VOICES+'''</select><input id="auto" type="checkbox" checked><input id="cue" type="checkbox" checked></span></main>'''

UI_JS = r'''
const phoneText=()=>'电话通道',bubble=byId('bubble'),EDGE=18;
let passive=true,rounds=0;                 // 这台设备没开过语音：不查状态、不开麦克风，等用户点
const asleep=()=>out()||(passive&&=recall('here')!=='1');   // 在别的页面开过了，回到这页也跟着醒
let tapAt=0,backAt=0,folding=0,checkBy=0,over=0,spot=null;
const hovering=()=>Date.now()-over<15000;      // over：鼠标上次在框里动是几时。框收起、小窗变小时收不到「离开」，停着不动太久也不算还在看
// 没话可看就不弹空框
const bare=()=>!waiting&&!byId('words').value&&!TELL.includes(main.dataset.phase)&&['mine','answer','draft','notice'].every(id=>!byId(id).textContent);
let cause='',opens=[];          // 这次谁让它弹的；半分钟里弹过几次
function show(ms=6000,by='提示'){cause=by;byId('bar').hidden=true;if(bubble.hidden)over=0;bubble.hidden=bare();clearTimeout(folding);folding=setTimeout(fold,ms)}
// 会话结果带一条细线：走完就收。鼠标在框里动、正在念、等他点头时停住，过后接着走。线自己动（交给显卡），这里只管停和走
const BAR_MS=9000;let barLeft=0,barAt=0;
function countDown(){const bar=byId('bar');if(bubble.hidden)return;bar.hidden=false;bar.textContent='';bar.append(document.createElement('i'));barLeft=BAR_MS;barAt=Date.now();clearTimeout(folding);tickBar()}
function tickBar(){
 const still=!!(waiting||covered||hovering()||speaking()),now=Date.now();if(!byId('bar').still)barLeft-=now-barAt;barAt=now;byId('bar').still=still;byId('bar').toggleAttribute?.('still',still);
 if(barLeft<=0)fold();else folding=setTimeout(tickBar,200);
}
function fold(){
 if(byId('step').textContent&&shooed!==question)return show(3000);      // 还在干活
 const left=byId('words').value?checkBy-Date.now():0;if(left>0)return show(left);      // 有字等他核对：到点前谁也别收
 if(waiting||hovering()||speaking()||document.activeElement===byId('words'))return show(3000);
 bubble.hidden=true;byId('words').value='';byId('typed').hidden=true;setJumps();
}
// 在想时动手了：写一句正在干嘛，写到答完；这一问里他收起过就不再弹
let shooed=-1;
function showStep(text){const line=byId('step');if(line.textContent===text)return;line.textContent=text;if(shooed!==question)show(6000,'正在干活')}
// 用户自己收起：等他点头的事不能藏起来
function putAway(){if(waiting)return;shooed=question;clearTimeout(folding);byId('words').value='';byId('typed').hidden=bubble.hidden=true;setJumps()}
// 播报会话完成或停下时能跳过去：只有一个就点框（jumpTo），好几个才摆按钮让他挑
let jumpTo='';
const JUMP_ICON='<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M5 11L11 5M6 5h5v5"/></svg>';
const safeJump=url=>typeof url==='string'&&/^\/s\/[^/\\?#]+$/.test(url)&&!url.includes('..')&&url!=='/s/.';
function openJump(url){
 putAway();
 if(window.__tnOpenLater?.(url))return;
 if(already(url))return;
 turnTo(url).then(ok=>{if(!ok)leap(url)});
}
const canJump=()=>bubble.toggleAttribute?.('jump',!!jumpTo&&!covered);
function setJumps(links){
 const box=byId('jumps');if(!box)return false;
 const valid=(Array.isArray(links)?links:[]).filter(one=>one&&safeJump(one.url));
 jumpTo=valid.length===1?valid[0].url:'';canJump();
 box.textContent='';box.hidden=valid.length<2;
 if(box.hidden)return !!jumpTo;
 for(const one of valid){
  const btn=document.createElement('button');btn.type='button';
  const label=document.createElement('span');label.textContent=one.title||'去看看';
  btn.append(label);btn.insertAdjacentHTML?.('beforeend',JUMP_ICON);
  btn.onclick=event=>{event?.stopPropagation?.();openJump(one.url)};
  box.append(btn);
 }
 return true;
}
// 用户说的话边说边显示，答完接在下面；没当成对它说的就收起来
let covered=null;                          // 被正在说的这句盖住的上一问一答、气泡原来开没开；没说成就还原
function showLive(text){
 const mine=byId('mine'),answer=byId('answer');
 if(text){
  if(!covered){covered=[mine.textContent,answer.textContent,bubble.hidden];answer.textContent='';canJump()}
  mine.textContent=text;show(6000,'边听边显示');mine.scrollTop=mine.scrollHeight;
 }else if(covered){
  let shut;[mine.textContent,answer.textContent,shut]=covered;covered=null;canJump();
  if(shut&&!waiting&&!hovering()&&!byId('words').value)bubble.hidden=true;
 }
}
function addNote(role,text,links){
 if(role==='me'){setJumps();byId('mine').textContent=text;byId('answer').textContent='';show(6000,'用户的话');return}
 const hasJumps=setJumps(links);byId('answer').textContent=text;if(covered){covered[1]=text;covered[2]=false}
 show(hasJumps?9000:6000,role==='news'?'会话结果':'回答');if(role==='news')countDown();
}
function keepNote(){}
function dropNote(){byId('mine').textContent=''}
function resetLog(){setJumps();byId('mine').textContent=byId('answer').textContent=''}
function showLog(){}
function draw(data){if(data.running)remember('starting',0);swapBuild(data.build)}
// 悬浮的那颗从不翻页，服务端更新了要自己换上；闲着才换，同一版只换一次
function swapBuild(build){
 const mine=window.__tnFloat?.build;if(!mine||!build||build===mine||recall('built')===build)return;
 if(!idle()||yielding()||busy||waiting||cutter.talking||!bubble.hidden||!menu.hidden||Date.now()-tapAt<10000)return;
 remember('built',build);location.reload();
}
const BEAT_BUSY=new Set(['hearing','thinking','starting','recognizing','speaking']);
const BEAT_SVGS=['''+json.dumps(NOTE_SINGLE)+''','''+json.dumps(NOTE_DOUBLE)+'''];
const BEAT_COLORS='''+json.dumps(NOTE_COLORS)+''';
let beatTarget=0,beatVal=0,beatVel=0,beatPrev=0,beatRaf=0,beatLast=0,beatSpawnAt=-1e9,beatSeq=0;
const beatPool=[];
function beatSlots(){
 const box=byId('beatNotes');if(!box||beatPool.length)return beatPool;
 for(let i=0;i<5;i++){
  const el=document.createElement('span');el.className='bnote';
  el.style.color=BEAT_COLORS[i%BEAT_COLORS.length];
  el.innerHTML=BEAT_SVGS[i%3===0?1:0];
  box.append?.(el);
  beatPool.push({el,active:false,age:0,life:1.35,sx:0,sy:0,dx:0,dy:0,sway:0,rot:0,size:1});
 }
 return beatPool;
}
function spawnBeatNote(strength,now){
 if(window.__tnFloat?.nativeNotes)return;
 const slot=beatSlots().find(one=>!one.active);if(!slot)return;
 beatSpawnAt=now;
 const side=beatSeq%2===0?1:-1;
 const size=orb.offsetWidth||48;
 const r=Math.max(20,size*0.56);
 const tightTop=(orb.getBoundingClientRect?.().top??size)<size*0.9;
 const angle=tightTop?(Math.PI/2-side*(0.45+(beatSeq%4)*0.32)):(side*(0.45+(beatSeq%4)*0.34)-Math.PI/2);
 const dy=tightTop?(14+strength*14):-(16+strength*15);
 beatSeq++;
 Object.assign(slot,{active:true,age:0,life:1.6,sx:Math.cos(angle)*r,sy:Math.sin(angle)*r,
  dx:side*(14+strength*15),dy,sway:side*5,rot:side*16,size:0.8+strength*0.24});
}
function clearBallBeat(){
 delete main.dataset.beat;main.style?.removeProperty?.('--beat');
 const halo=byId('beatHalo');if(halo?.style){halo.style.opacity='0';halo.style.transform=''}
}
function stopBeatNow(){
 beatTarget=beatVal=beatVel=beatPrev=0;
 if(beatRaf&&typeof cancelAnimationFrame==='function')cancelAnimationFrame(beatRaf);
 beatRaf=0;clearBallBeat();
 for(const p of beatPool){p.active=false;if(p.el.style)p.el.style.opacity='0'}
}
function stepBeat(now){
 beatRaf=0;
 if(calm?.matches){stopBeatNow();return}
 const dt=Math.min(0.05,Math.max(0.008,(now-beatLast)/1000));beatLast=now;
 const acc=(beatTarget-beatVal)*145-beatVel*15.5;beatVel+=acc*dt;beatVal=Math.max(0,beatVal+beatVel*dt);
 const playing=beatTarget>0.01,busy=BEAT_BUSY.has(main.dataset.phase);
 let anyNote=false;
 for(const p of beatPool){
  if(!p.active)continue;
  p.age+=dt*(playing?1:2.4);const u=p.age/p.life;
  if(u>=1){p.active=false;if(p.el.style)p.el.style.opacity='0';continue}
  anyNote=true;
  const ease=1-Math.pow(1-u,2.2),alpha=u<0.2?(u/0.2):Math.pow(1-(u-0.2)/0.8,1.4);
  const x=p.sx+p.dx*ease+Math.sin(u*Math.PI*2)*p.sway,y=p.sy+p.dy*ease;
  const sc=p.size*(0.65+0.42*Math.sin(Math.min(1,u*1.4)*Math.PI/2)),rot=Math.sin(u*Math.PI*1.5)*p.rot;
  if(p.el.style){p.el.style.opacity=(alpha*0.92).toFixed(3);p.el.style.transform=`translate(${x.toFixed(1)}px,${y.toFixed(1)}px) scale(${sc.toFixed(3)}) rotate(${rot.toFixed(1)}deg)`}
 }
 if(!playing&&beatVal<0.008&&Math.abs(beatVel)<0.02&&!anyNote){stopBeatNow();return}
 if(busy){
  clearBallBeat();
 }else{
  main.dataset.beat='1';main.style?.setProperty?.('--beat',Math.min(1,beatVal).toFixed(3));
  const halo=byId('beatHalo');
  if(halo?.style){halo.style.opacity=(playing?0.18+beatVal*0.4:beatVal*0.35).toFixed(3);halo.style.transform=`scale(${(0.95+beatVal*0.32).toFixed(3)})`}
 }
 if(typeof requestAnimationFrame==='function')beatRaf=requestAnimationFrame(stepBeat);
}
function setBeat(level){
 const v=Math.min(1,Math.max(0,Number(level)||0));
 if(calm?.matches){stopBeatNow();return}
 const now=typeof performance!=='undefined'?performance.now():Date.now(),busy=BEAT_BUSY.has(main.dataset.phase);
 beatTarget=v>0.01?v:0;
 if(beatTarget>0){
  if(!busy)main.dataset.beat='1';else clearBallBeat();
  if((v-beatPrev>=0.07&&now-beatSpawnAt>=260)||now-beatSpawnAt>=640)spawnBeatNote(v,now);
  if(!beatRaf){beatLast=now;if(typeof requestAnimationFrame==='function')beatRaf=requestAnimationFrame(stepBeat);else if(!busy)main.style?.setProperty?.('--beat',v.toFixed(3))}
 }else if(!beatRaf&&(main.dataset.beat||beatPool.some(p=>p.active))){
  stopBeatNow();
 }
 beatPrev=v;
}
window.__tnBeat=level=>{markMediaAudio(level);setBeat(level)};
function afterPaint(label){
 if(BEAT_BUSY.has(main.dataset.phase))clearBallBeat();
 if(main.dataset.phase!=='thinking')byId('step').textContent='';
 const unsure=!!byId('words').value;if(unsure&&byId('typed').hidden){checkBy=Date.now()+15000;show(15000)}byId('typed').hidden=!unsure;main.dataset.typing=unsure?'1':'';
 orb.title=bead.title=label;
 const why=askWhy(byId('answer').textContent);byId('answer').hidden=!!why;byId('why').textContent=whyNow()||(waiting?waiting.mac?'要点这个吗？':'这句要发吗？':'');      // 要发的话下面写全了，上面只留为什么要问
 if(waiting||Date.now()-tapAt<3000&&TELL.includes(main.dataset.phase)&&bubble.hidden)show();else if(bare())bubble.hidden=true;
 if((away||window.__tnFloat&&document.hidden)&&own&&idle()&&recall('resting')!==me)remember('resting',me);   // 人走了（悬浮的那颗收起来也算）、也答完了：用户走到哪个窗口就让给哪个
}
async function begin(now){
 if(busy)return;
 if(now==='phone'){location.href='/voice';return}
 if(passive){
  passive=false;await refresh();
  if(state?.running){if(channel==='web'){claim();setMuted(false)}return}
 }
 busy='start';remember('starting',Date.now());setMuted(false);wakeVoice(true);
 try{await request('/voice/start',{channel:'web'})}catch(error){toast(error.message)}
 busy=false;remember('starting',0);talked();await refresh();paint();
}
// 不在的时候，别的窗口可能改过静音和声音；太久没人说话也在这里算
function catchUp(){
 recallChoices();muted=chosenMute();
 lastTalk=Number(recall('talk'));if(!lastTalk)talked();
 if(Date.now()-lastTalk>idleMs())muted=true;
}
async function arrive(){
 if(document.hidden)return leaveScreen();
 if(window.__tnFloat&&recall('resting')===me)remember('resting','');
 if(packing)return;                // 交给 App 的还没还回来
 dock();if(asleep()){paint();return}
 catchUp();version++;vacant=1;      // 刚回到眼前：看到空着就接，不用等第二次
 await refresh();await pickOver();
}
// 悬浮的那颗和页面里那颗交接：页面让出来时，把上一页（多半是语音页）占着的、没念完的都转给悬浮的；悬浮的没了，页面从它那儿接
function handOver(){if(!out())return;if(former)remember('resting',former);const item=idle()&&passed('carry');if(item)remember('carry',item)}      // 正念着、等着的自己做完，不转，免得两边各念一遍
async function pickOver(){if((window.__tnFloat||!out())&&!document.hidden&&recall('carry')){await refresh();if(recall('carry'))resume()}}
if(window.__tnFloat){remember('float',me);window.addEventListener('storage',event=>{if(event.key==='tower.voice.carry')pickOver()})}else handOver();
// 焦点去了别的软件就不收音，窗口还看得见也一样（悬浮在外面的那颗就是给别的软件上用的，不算）；已经问了的照常答完。手机上看得见就算在用，切走由 visibilitychange 管
function goAway(){if(NATIVE||window.__tnFloat||away||document.hasFocus())return;away=true;if(!passive)syncEar()}
function comeBack(){
 if(!away||out())return;away=false;if(recall('resting')===me)remember('resting','');
 if(asleep())return;catchUp();if(listening())backAt=Date.now();vacant=1;version++;paint();refresh();      // 先查清轮到谁听，再开麦克风；离开前发出的查询作废
}
// 手机上平时不动，要点「允许」的卡片、多出来的按钮条、长高的输入框压到了才往上让，嵌在页面里的会话也算
const BARS=new Set(['say','act','atts','anbar','modelbar','bgrun','sublist','qtBar','haBar']);
const RIVALS='#appr,#cfm,#say,#act,#atts,#anbar,#modelbar,#bgrun,#sublist,#qtBar,#haBar';
// 输入框上面冒出「转后台」、确认卡这类按钮时对话区会变矮：当场让开，不等下一轮
const room=typeof ResizeObserver==='function'?new ResizeObserver(()=>dock()):null;let rooms=[],chats=[];      // rooms：盯着大小的；chats：这一页和小窗里的对话区
function heed(chats){if(!room||chats.length===rooms.length&&chats.every((one,i)=>one===rooms[i]))return;room.disconnect();rooms=chats;for(const one of chats)room.observe(one)}
function rivals(moved){
 const phone=innerWidth<900,at=(item,x=0,y=0,own=true)=>{const {left,right,top,bottom,width,height}=item.getBoundingClientRect();return {left:x+left,right:x+right,top:y+top,bottom:y+bottom,width,height,card:item.id==='appr'||item.id==='cfm',bar:own&&BARS.has(item.id)}};
 const boxes=[...document.querySelectorAll(RIVALS)].map(item=>at(item));chats=[document.getElementById('chat')];
 for(const frame of document.querySelectorAll('iframe')){
  let inside;try{inside=frame.contentDocument}catch{}
  if(!inside)continue;
  const edge=frame.getBoundingClientRect();if(!edge.width)continue;chats.push(inside.getElementById?.('chat'));
  for(const item of inside.querySelectorAll(RIVALS))boxes.push(at(item,edge.left,edge.top,!!moved));
  const nest=phone&&!moved?SIZE+4+'px':'',root=inside.documentElement?.style;      // 管家页的输入框高，手机上圆钮落在它右上角：让字绕开
  if(root&&root.getPropertyValue('--orb-in')!==nest)root.setProperty('--orb-in',nest);
 }
 chats=chats.filter(Boolean);heed(phone?chats:[topBar(),document.querySelector('.tn-wl')].filter(Boolean));
 return boxes.sort((a,b)=>b.bottom-a.bottom);
}
// 圆钮压在「在等你」小按钮那一条上时，让小按钮往左挪开（右栏开着就不用挪）
function makeWay(){
 for(const chat of chats){
  const line=[...chat.querySelectorAll?.('#tpa .awbtn-controls')||[]].map(one=>one.getBoundingClientRect()).find(one=>one.width);if(!line)continue;
  const frame=chat.ownerDocument?.defaultView?.frameElement?.getBoundingClientRect().left||0,over=spot?Math.ceil(frame+line.right-(innerWidth-spot.right-SIZE)+4):0;
  const want=over>0&&over<=SIZE*2?over+'px':'';if(chat.style.getPropertyValue('--orb-gap')!==want)chat.style.setProperty('--orb-gap',want);
 }
}
const HALF=()=>SIZE/2+10,WIDE=222;         // 小球连两边留白的一半；展开的框连边距的一半
function clear(x,y){
 const item=document.elementsFromPoint?.(x,y).find(one=>!host.contains(one)&&!root.contains(one));if(!item)return true;      // 苹果内核会把影子树里的球自己也报上来
 if(item.closest('button,a,input,select,textarea,[role=button],[role=tab],svg,img,iframe'))return false;
 for(const node of item.childNodes){
  if(node.nodeType!==3||!node.nodeValue.trim())continue;
  const range=document.createRange();range.selectNodeContents(node);if([...range.getClientRects()].some(box=>box.left<=x&&x<=box.right&&box.top<=y&&y<=box.bottom))return false;
 }
 return true;
}
const ROOMY=747,TOOLS=341;                 // 对话区比 ROOMY 窄，右边那排按钮（TOOLS 宽）就占到正中间了。不看球多大，免得调大小时忽然换地方：放得下就在正中，碰到按钮了往左边长
// 从这一段的正中往两边找最近的空处，整排没空返回 null
function vacancy(left,width,top){
 const half=HALF(),low=Math.max(left+half,WIDE),high=Math.min(left+width-half,innerWidth-WIDE),middle=Math.round(Math.min(Math.max(left+width/2,WIDE),innerWidth-WIDE));
 const free=x=>x>=low&&x<=high&&[0,-half,half,-half/2,half/2].every(by=>clear(x+by,top+SIZE/2));
 for(let step=0;step<=width/2;step+=8){const x=[middle+step,middle-step].find(free);if(x!==undefined)return x}
 return null;
}
// 每页一个固定的位置，只在窗口、栏位变了或换了页面时定一次。会话页钉死在对话正中（对话窄、球又大时靠左一点），标题太长按 --orb-cut 自己缩短；别的页面顶栏中间本来就空着，也放中间；管家页中间是三个标签，放在标签右边
const ASIDE=()=>94+SIZE/2;                 // 管家页：标签最右边离正中约 72，再留出小球和空隙
const topBar=()=>['#chat','#main','.st-center','header.bar'].map(one=>document.querySelector(one)).find(one=>one?.getBoundingClientRect().width)||document.body;
let nook=null;                             // 上次在格子标题栏里找到的空处
function seat(){
 const area=topBar(),box=area.getBoundingClientRect(),left=box.left,talk=area.id==='chat',width=(area.className==='st-center'?innerWidth:box.right)-left;      // 管家页切到健康、理财时右边多一栏：照旧按到窗口右边算，来回切不挪
 const bar=Math.round(byId('floor').getBoundingClientRect().height),top=bar+Math.max(5,Math.ceil((SIZE-44)*.42)+5,24-SIZE/2),middle=Math.round(Math.min(Math.max(left+width/2,WIDE),innerWidth-WIDE));
 let x=talk?width<ROOMY?null:Math.min(middle,Math.floor(box.right-TOOLS-HALF())):middle+(area.className==='st-center'?ASIDE():0);const title=talk&&x!==null&&document.querySelector('.head>.hl'),root=document.documentElement.style;
 if(title)root.setProperty('--orb-cut',Math.round(x-HALF()-title.getBoundingClientRect().left)+'px');else root.removeProperty('--orb-cut');
 const pane=x===null&&document.querySelector('.sp-in')?.getBoundingClientRect?.();      // 右边开着功能格时对话变窄：放进格子的标题栏，别落到对话的字上
 if(pane&&pane.width)x=nook=menu.hidden?vacancy(pane.left,pane.width,top):nook;      // 开着菜单调大小时先不换地方，收了菜单再找
 const under=()=>{shove(0);return Math.max(bar+52,Math.round(document.querySelector('.tn-wl:not([hidden])')?.getBoundingClientRect().bottom||0)+12)};      // 掉登录提醒条也在那儿，排到它下面；先让它回到原位再量
 pin(x??middle,x===null?under():top,x===null);
}
function lay(){
 tellView();if(out()){document.documentElement.style.removeProperty('--orb-cut');return}
 if(grab&&dragged)return;       // 正拖着，别拽回去
 let bottom=Math.round(innerHeight-byId('floor').getBoundingClientRect().bottom);const phone=innerWidth<900,at=placed(),boxes=rivals(at);
 host.toggleAttribute('desk',!phone);if(!phone){at?put(at):seat();spot=null;return makeWay()}
 let right=EDGE;if(at){put(at);({right,bottom}=spot)}
 for(const box of boxes){
  if(!box.card&&!box.bar)continue;
  if(!box.width||!box.height||box.height>innerHeight/2&&!box.card)continue;      // 竖着的导航不算；授权卡再高也得让，按钮都在它下半截
  if(box.right>innerWidth-right-SIZE&&box.left<innerWidth-right&&innerHeight-box.bottom<bottom+SIZE)bottom=Math.max(bottom,innerHeight-box.top+12);
 }
 move(right,bottom);raise(boxes);makeWay();
}
// 摆好再滑过去。正拖着、正拖滑条的不滑；悬浮的那颗位置归外壳
function dock(){lay();if(out()||grab&&dragged)return;glide(!!window.__tnFloat||!menu.hidden,bubble);keepSpot()}
// 手机：离右边、底边多远。别伸进状态栏；最低到底部导航上面（默认那条线往下 58），不然盖住一格
function move(right,bottom){
 const floor=(grab&&dragged&&grab.floor)||byId('floor').getBoundingClientRect(),low=Math.max(8,Math.round(innerHeight-floor.bottom)-58);
 spot={right:within(right,8,innerWidth-SIZE-8),bottom:within(bottom,low,innerHeight-SIZE-8-floor.height)};
 host.style.setProperty('--x',spot.right+'px');host.style.setProperty('--y',spot.bottom+'px');aim(innerWidth-spot.right-SIZE/2,innerHeight-spot.bottom-SIZE);
}
// 手机：框比球宽、比球高，会压到球碰不到的输入框、按钮条、「允许」卡片；键盘弹着时球在键盘后面。让开这些，上下哪边宽就往哪边长，球不动
function raise(boxes){
 const view=window.visualViewport,gap=Math.round(SIZE*REACH),zoomed=!view||view.scale>=1.2,roof=zoomed?0:Math.round(view.offsetTop),shown=zoomed?innerHeight:Math.round(roof+view.height),ball=innerHeight-spot.bottom,top=ball-SIZE;
 let above=Math.min(ball-gap,shown<innerHeight?shown-8:ball),below=shown<innerHeight?shown-8:innerHeight;
 for(const box of boxes)if(box.width&&box.height&&(box.card||box.height<innerHeight/2)){
  if(box.top<above&&box.bottom>above-SIZE)above=Math.round(box.top)-8;
  if(box.top>=ball)below=Math.min(below,Math.round(box.top)-8);
 }
 const up=above-Math.max(roof,byId('floor').getBoundingClientRect().height)>below-top-gap;host.toggleAttribute('up',up);
 host.style.setProperty('--lift',(up?ball-above:innerHeight-below)+'px');host.style.setProperty('--roof',roof+'px');
}
// 半分钟里弹了五次，记一条是谁弹的，好查为什么没完没了
let seenOpen=false;
function watchOpen(){
 if(bubble.hidden!==seenOpen)return;seenOpen=!bubble.hidden;unfold();      // 收着时又写一遍收起，不算
 if(!seenOpen)return;
 opens=[...opens.filter(([at])=>Date.now()-at<30000),[Date.now(),cause]];if(opens.length<5)return;
 const by={};for(const [,one] of opens)by[one]=(by[one]||0)+1;opens=[];
 request('/voice/note',{what:'flap',why:Object.entries(by).sort((a,b)=>b[1]-a[1])[0].join(''),at:0}).catch(()=>{});
}
if(typeof MutationObserver==='function')new MutationObserver(watchOpen).observe(bubble,{attributes:true,attributeFilter:['hidden']});
orb.onclick=()=>{tapAt=Date.now();if(Date.now()-backAt>600)tapped()};
for(const kind of ['pointerenter','pointermove'])bubble.addEventListener(kind,()=>{over=Date.now()});bubble.addEventListener('pointerleave',()=>{over=0});
// 手机上在框上划一下就收起；字多要滚着看的，滚到头了再划才收
let pressed=null;
bubble.addEventListener('touchstart',event=>{
 const box=event.composedPath().find(one=>['mine','answer','confirmText'].includes(one.id));
 pressed={y:event.touches[0].clientY,up:!box||box.scrollTop+box.clientHeight>=box.scrollHeight-1,down:!box||box.scrollTop<=0};
},{passive:true});
bubble.addEventListener('touchmove',event=>{
 const by=pressed?event.touches[0].clientY-pressed.y:0;if(Math.abs(by)<4||!(by<0?pressed.up:pressed.down))return;      // 手抖一下还是点
 if(event.cancelable)event.preventDefault();if(Math.abs(by)>28){pressed=null;putAway()}      // 拦下来，不然浏览器当成滚动，划到一半就断
},{passive:false});
// 框开着时字变多了，接着长，不是一下跳大
let tall=0,wide=0;
if(room)new ResizeObserver(()=>{
 const had=[wide,tall];tall=bubble.offsetHeight;wide=bubble.offsetWidth;
 if(!calm?.matches)stretch(had);
}).observe(bubble);
for(const ms of [500,1000,1500,2000,3000,4000])setTimeout(dock,ms);   // 输入栏、跳转按钮刚打开时还在长高
window.addEventListener('blur',()=>setTimeout(goAway,0));window.addEventListener('focus',comeBack);document.addEventListener('pointerdown',comeBack,true);   // 点进页面里的小窗也会 blur，等一拍再看
window.addEventListener('resize',dock);for(const kind of ['resize','scroll'])window.visualViewport?.addEventListener(kind,()=>{if(innerWidth<900)dock()});      // 手机上键盘弹出、收起，弹着时又滚了一下
document.addEventListener('load',event=>{if(event.target.tagName==='IFRAME')dock()},true);
if(typeof MutationObserver==='function'&&document.getElementById('main'))new MutationObserver(()=>dock()).observe(document.getElementById('main'),{childList:true});      // 切会话是整块换掉里面的内容
if(typeof MutationObserver==='function')new MutationObserver(()=>{const tip=document.querySelector('.tn-wl');if(tip&&innerWidth>=900&&!rooms.includes(tip))dock()}).observe(document.body,{childList:true});      // 掉登录提醒冒出来：收起、再出来由盯大小的那个管
document.addEventListener('visibilitychange',()=>{tellView();arrive()});
// 悬浮的那颗出来了：这里马上让出来，正念着、等着的先做完；它收起来了：这里接着用
window.addEventListener('tower-ball-out',()=>{
 if(!out()){away=!document.hasFocus();if(recall('float'))remember('resting',recall('float'));dock();return arrive()}
 handOver();
 if(!away){away=true;if(own&&idle())remember('resting',me);if(!passive){syncEar();leaveScreen()}}
 dock();paint();
});
setInterval(()=>{if(document.hidden)return holdOn();chase();if(out()){tellView();if(idle())return}if(innerWidth<900)dock();if(passive)return;if(document.hasFocus())comeBack();rest();if(!state||state.running||starting()||++rounds%6===0)refresh().then(pickOver)},5000);   // 没开就半分钟看一次
// 从网页版点过来的，当作在这里点了圆钮：到了就听，上着锁就等解锁。口令用完就从地址里去掉，刷新不会又打开麦克风
const code=NATIVE&&new URLSearchParams(location.search).get('voice');
if(code){const at=new URL(location.href);at.searchParams.delete('voice');history.replaceState(history.state,'',at)}
const invited=()=>!!code&&!!token&&[0,1].some(ago=>passcode(minute()-ago)===code);
const pickUp=async()=>{if(invited())return goTalk()};      // 过了很久才解锁：不算数了
// 顶着的那颗在哪，就从哪接过来
const stand=window.__tnBall?.stand;
if(stand){const {left,top,width}=stand.getBoundingClientRect();resting=[left+width/2,top+width/2,width];screenful=innerWidth+'x'+innerHeight}else appear();
const landed=arrive(),swap=()=>{stand?.remove();orb.style.visibility='';if(window.__tnTap){window.__tnTap=0;orb.click()}};
if(stand){orb.style.visibility='hidden';window.__tnBall.land(swap)}else swap();
landed.then(async()=>{
 if(wished())return goTalk();
 if(!invited())return;
 const {locked}=await NATIVE.postMessage({op:'phase',phase:tone(phase()),talk:false,muted}).catch(()=>({}));if(!locked)return pickUp();
 const back=window.__tnEarBack;window.__tnEarBack=()=>{window.__tnEarBack=back;back();pickUp()};
});
'''.replace('REACH', str(REACH))

JS = '''(()=>{if(window.__tnVoiceOn)return;window.__tnVoiceOn=1;
const host=document.createElement('tower-voice'),root=host.attachShadow({mode:'open'});root.innerHTML='''+json.dumps('<style>'+CSS+'</style>'+BODY, ensure_ascii=False)+''';
host.innerHTML='''+json.dumps(TYPED+MARK, ensure_ascii=False)+''';
const outer={typed:host.querySelector('form'),words:host.querySelector('input'),mark:host.querySelector('i')},byId=id=>outer[id]||root.getElementById(id),main=root.querySelector('main'),MINI=true;
const token=document.body.dataset.csrf||document.getElementById('remind-runtime')?.dataset.csrf||'';
document.documentElement.append(host);
'''+BASE_JS+r'''const built=/[?]v=(\w+)/.exec(document.currentScript?.src||'')?.[1];if(built)headers['X-Voice-Build']=built;      // 服务端认得出这一页是不是还跑着旧脚本
'''+GLIDE_JS+EAR_JS+AUDIO_JS+STATE_JS+AWAY_JS+PLACE_JS+MENU_JS+UI_JS+BOX_JS+'})()'

BUILD = hashlib.sha256(JS.encode()).hexdigest()[:12]
URL = '/voice/mini.js?v='+BUILD
# 页面空下来才取脚本，不拖慢打开；取到之前焦点就去了别的软件也要记下，不然会误开麦克风；赶上服务重启没取到就过会儿再取；嵌在别的页面里时不装
LOADER = ('<script>(function(){if(window.__tnVoice||top!==self||location.pathname==="/voice")return;window.__tnVoice=go;window.addEventListener("blur",function(){window.__tnVoiceAway=1});window.addEventListener("focus",function(){window.__tnVoiceAway=0});function go(){var s=document.createElement("script");'
          's.src="'+URL+'";s.onerror=function(){setTimeout(go,10000)};document.head.appendChild(s)}window.requestIdleCallback?window.requestIdleCallback(go,{timeout:3000}):setTimeout(go,800)})()</script>')
