"""用哪支麦克风：设置里列出这台电脑的全部麦克风，挑一支、当场试有没有声音。
挑的记在 tower.voice.mic（{id,name}，空的跟着系统）；上次收音用的哪支、当时有哪些记在 tower.voice.mics，设置里不开麦克风也认得出名字。
手机 App 走原生收音，没得挑，这一栏不出。"""

CHANNEL = 'tower.voice.mic'      # 试的时候叫各处的语音助手先放开麦克风，免得它把「喂喂」当成跟它说话
HOLD_MS = 2500                   # 每秒喊一声「还在试」，这么久没听见就当试完了：试到一半页面关了也不会一直不听

# 触发音量：设置、语音页、收音三处同一把尺。10 到 100 按人耳的感觉分（每格响同样的倍数），20 是默认 0.01，拉满 0.4 要凑近大声说。
# 老的一把尺（tower.voice.gate）不再认，从默认重新选：调高后收音不再自动放大，照搬老数字可能突然叫不应
GATE_JS = r'''
const gateLevel=v=>.01*Math.pow(40,(v-20)/80),gateSpot=level=>level>0?Math.max(10,Math.min(100,20+80*Math.log(level/.01)/Math.log(40))):10;
const gateVal=()=>{
 let v=0;try{v=Number(localStorage.getItem('tower.voice.gateAt'))}catch(e){}
 return v>=10&&v<=100?v:20;
};
const gateLeast=()=>gateLevel(gateVal()),gateHigh=()=>gateVal()>20;
const gateText=v=>v===20?'默认':v<20?v+'（灵敏）':v>=60?v+'（只听近处）':String(v);
'''

# 收音和设置两边共用
SHARED = GATE_JS+r'''
const MIC_WANT={echoCancellation:true,noiseSuppression:true,autoGainControl:true,channelCount:1};      // 念着时也要听他插嘴：让系统把电脑自己放的声音消掉
const MIC_TRY={echoCancellation:false,noiseSuppression:false,autoGainControl:true,channelCount:1};     // 检测时不放音，关掉降噪与消回声，免得把轻声试音吃掉
const MIC_GATE={...MIC_WANT,autoGainControl:false};      // 调高了触发音量：别让系统把远处的小声自动放大，不然远近一样响，门槛分不出来
const micSaved=key=>{try{return JSON.parse(localStorage.getItem('tower.voice.'+key))||null}catch(e){return null}};
const micKeep=(key,value)=>{try{localStorage.setItem('tower.voice.'+key,JSON.stringify(value))}catch(e){}};
const micLine=window.BroadcastChannel&&new BroadcastChannel('CHANNEL');
// 没拿到权限时浏览器不给名字，那样的不算
async function micList(){
 const all=await navigator.mediaDevices?.enumerateDevices?.()||[];
 return all.filter(one=>one.kind==='audioinput'&&one.label&&one.deviceId&&!['default','communications'].includes(one.deviceId)).map(one=>({id:one.deviceId,name:one.label}));
}
const micName=stream=>stream.getTracks()[0].label||'';
// 挑过的先按编号开；编号会变，再按名字找一回；真没插上才用系统的
async function openMic(want=gateHigh()?MIC_GATE:MIC_WANT){
 const pick=micSaved('mic'),get=id=>navigator.mediaDevices.getUserMedia({audio:id?{...want,deviceId:{exact:id}}:want});
 const gone=error=>{if(!['OverconstrainedError','NotFoundError'].includes(error.name))throw error};
 if(!pick?.id)return get();
 try{return await get(pick.id)}catch(e){gone(e)}
 const stream=await get(),same=(await micList().catch(()=>[])).find(one=>one.name===pick.name&&one.id!==pick.id);
 if(!same)return stream;
 stream.getTracks().forEach(track=>track.stop());
 try{const found=await get(same.id);micKeep('mic',same);return found}catch(e){gone(e);return get()}
}
function micError(error){
 if(['NotAllowedError','PermissionDeniedError'].includes(error.name))return '未获得麦克风权限，请在系统设置→隐私与安全性→麦克风里允许 Tower 或浏览器';
 if(error.name==='NotFoundError')return '未检测到可用麦克风';
 return '无法录音，请检查麦克风后重试';
}
'''.replace('CHANNEL', CHANNEL)

# 收音这边：记下用的是哪支，插拔时换过去，设置里在试时让开
EAR_JS = SHARED+r'''
let micHeld=0,micStale=false;      // micStale：正打开时又换了一支，打开的那支作废
const micBusy=()=>Date.now()<micHeld;      // 设置里正在试麦克风
async function noteMic(name){
 const all=await micList(),pick=micSaved('mic'),last=micSaved('mics');
 if(name)micKeep('mics',{now:name,all});
 if(name&&last?.now&&last.now!==name)toast(pick&&pick.name!==name?`没找到「${pick.name}」，先用「${name}」听`:`现在用「${name}」听`);
}
// 没打开（不是没权限）：换麦克风那一下常会落空，十秒内每秒再试；还不行才说没打开，等下次插拔再来。返回真就是还会再试
let micLost=false,micSince=0,micTimer=0,micTurned=0;      // micLost：上回没打开；micSince：这一串从什么时候起；micTurned：最近一次插拔
const micNote=why=>request('/voice/note',{what:'mic',why,at:0}).catch(()=>{});
function micAgain(error){
 if(NATIVE||['NotAllowedError','PermissionDeniedError','SecurityError'].includes(error.name))return false;
 const now=Date.now();if(!micSince){micSince=now;micNote('没打开'+String(error.name).replace(/\W/g,'').slice(0,17))}
 micLost=true;clearTimeout(micTimer);
 if(now-micSince>=10000){micSince=0;micNote('试了十秒还没打开');return false}
 micTimer=setTimeout(()=>{if(listening())syncEar();else micSince=0},1000);return true;      // 中途静音、让出去了：下回从头数
}
function micFine(){if(micLost)micNote('又打开了');micLost=false;micSince=0;clearTimeout(micTimer)}
// 开着却收不到声音：一段都不来、系统标了没声、或刚插拔过而来的全是零，连着两回就重开。平时全是零不算，屋里静、降噪也会这样
let micDull=0;      // 连着重开了几回都没用：越等越久，别来回折腾
function guardEar(one,track,swap){
 let misses=0,hush=0,fine=0,told=false;one.frames=one.sounds=0;
 const look=()=>{
  if(ear!==one)return;
  if(yielding())misses=0;      // 正让着：这时重开会掐断输入法
  else if(sound.state!=='running'){misses=0;wake()}
  else if(turn!=='recognizing'){
   const dead=!one.frames||track.muted||!one.sounds&&Date.now()-micTurned<15000;
   if(one.frames)hush=one.sounds?0:hush+1;if(hush===5&&!told){told=true;micNote('开着但一直没声')}      // 只记一笔：别的软件占着、屋里太静都会这样，重开没用
   if(!dead){misses=0;if(++fine===10)micDull=0}      // 稳稳听了一阵才算好了：时好时坏的照样越等越久
   else if(fine=0,++misses>1){micDull++;micNote(!one.frames?'一段都没来重开':track.muted?'系统标了没声重开':'插拔后没声重开');swap();return}
  }
  one.frames=one.sounds=0;setTimeout(look,wait());
 },wait=()=>Math.min(60000,2200*2**micDull);
 setTimeout(look,wait());
}
// 插上或拔掉了一支：挑过的那支回来了就换过去；没挑过的重开一次，跟上系统
function watchMics(swap){
 if(NATIVE)return;
 let had='',timer=0;const ids=async()=>(await micList()).map(one=>one.id).sort().join();
 const look=async()=>{
  const all=await micList(),now=all.map(one=>one.id).sort().join(),pick=micSaved('mic');if(!ear){if(micLost)swap();return}if(now===had)return;
  if(cutter.talking||turn==='recognizing'){timer=setTimeout(look,1000);return}      // 话说到一半，说完再换
  had=now;const here=all.some(one=>one.id===pick?.id||one.name===pick?.name);
  if(!pick||here!==(ear.mic===pick.name))swap();else noteMic(ear.mic);
 };
 watchMics.seen=async()=>{had=await ids()};
 navigator.mediaDevices?.addEventListener?.('devicechange',()=>{micTurned=Date.now();clearTimeout(timer);timer=setTimeout(look,500)});      // 插一次会连着报几下
 if(micLine)micLine.onmessage=({data})=>{
  const was=micBusy();micHeld=data?.testing?Date.now()+HOLD:0;
  if(data?.testing){if(!was)swap();clearTimeout(watchMics.back);watchMics.back=setTimeout(()=>{if(!micBusy())syncEar()},HOLD+50)}else swap();
 };
}
'''.replace('HOLD', str(HOLD_MS))

PANEL = ('<div id="micSet"><h4>麦克风</h4><div class="mic-list" role="radiogroup" aria-label="麦克风"></div>'
         '<div class="mic-try"><button type="button" data-mic-try>检测麦克风</button><span class="mic-bar" aria-hidden="true"><i></i></span></div>'
         '<p class="orb-tip" data-mic-say role="status"></p></div>')

PANEL_CSS = '''#micSet{margin-bottom:24px}.mic-list{display:grid;gap:2px;padding:4px;border-radius:var(--r);background:var(--sunk)}
.mic-list button{display:flex;align-items:center;gap:10px;min-height:34px;padding:4px 10px;border:0;border-radius:var(--r-sm);background:none;color:var(--fg);font:14px var(--sans);text-align:left;cursor:pointer}
.mic-list button:hover{background:var(--sel)}.mic-list button[aria-checked=true]{background:var(--card);font-weight:600}
.mic-list button:before{content:"";flex:none;box-sizing:border-box;width:14px;height:14px;border:1.5px solid var(--mute);border-radius:50%}.mic-list button[aria-checked=true]:before{border:4px solid var(--acc)}
.mic-list span{flex:1;min-width:0;overflow-wrap:anywhere}.mic-list small{flex:none;max-width:50%;color:var(--mute);font-size:12px;font-weight:400;text-align:right}
.mic-try{display:flex;align-items:center;gap:14px;margin-top:12px}.mic-try button{flex:none;min-height:34px;padding:0 14px;border:1px solid var(--line);border-radius:var(--r);background:var(--card);color:var(--fg);font:600 13px var(--sans);cursor:pointer}.mic-try button:hover{background:var(--sel)}
.mic-bar{flex:1;height:8px;overflow:hidden;border-radius:4px;background:var(--sunk)}.mic-bar i{display:block;height:100%;border-radius:4px;background:var(--done);transform:scaleX(0);transform-origin:left;transition:transform 60ms linear}
[data-mic-say]:empty{display:none}
@media(max-width:899px){.mic-list button,.mic-try button{min-height:44px}}'''

# 设置弹层会话页换页时会换一份新的，每次现找元素
JS = '<script>(()=>{if(window.__tnMics)return;window.__tnMics=1;'+SHARED+r'''
const get=what=>document.querySelector('#micSet '+what),NATIVE=window.webkit?.messageHandlers?.towerVoice;
const usable=!NATIVE&&window.isSecureContext&&navigator.mediaDevices?.getUserMedia;
let known=[],trying=null,round=0;
const say=text=>{const note=get('[data-mic-say]');if(note)note.textContent=text};
function row(name,about,on,pick){
 const one=document.createElement('button'),label=document.createElement('span');one.type='button';one.setAttribute('role','radio');one.setAttribute('aria-checked',String(on));
 label.textContent=name;one.append(label);if(about){const more=document.createElement('small');more.textContent=about;one.append(more)}
 one.onclick=()=>{micKeep('mic',pick);draw();test(trying?.gate)};return one;
}
function draw(){
 const box=get('.mic-list');if(!box)return;const last=micSaved('mics'),pick=micSaved('mic'),all=known.length?known:last?.all||[],now=trying?.name||last?.now||'';
 const mine=pick&&(all.find(one=>one.id===pick.id)||all.find(one=>one.name===pick.name)),rows=[row('跟随系统',!pick&&now?'现在是 '+now:'',!pick,null)];
 for(const one of all)rows.push(row(one.name,'',one===mine,one));
 if(pick&&!mine)rows.push(row(pick.name,'没插上',true,pick));
 box.replaceChildren(...rows);
 get('[data-mic-try]').textContent=trying?'停止检测':'检测麦克风';
}
async function look(){
 const set=document.getElementById('micSet');if(!set)return;set.hidden=!usable;if(!usable)return;
 known=await micList().catch(()=>[]);draw();
 if(!trying)say(known.length||micSaved('mics')?.all?.length?'点一支就换过去，对着它说句话看看':'点「检测麦克风」，列出这台设备的全部麦克风');
}
function stop(words,again){
 round++;const old=trying;trying=null;if(!old)return;
 clearInterval(old.beat);clearInterval(old.hold);old.stream?.getTracks().forEach(track=>track.stop());old.sound.close().catch(()=>{});if(!again)micLine?.postMessage({testing:false});
 const bar=get('.mic-bar i');if(bar)bar.style.transform='';window.dispatchEvent(new CustomEvent('tower.voice.meter',{detail:{level:0,on:false}}));if(words!==undefined)say(words);draw();
}
const watched=()=>{const set=document.getElementById('micSet');return !document.hidden&&!!set?.getClientRects().length};
async function test(gate){      // gate：在调触发音量，收音方式要和真在听时一样
 stop(undefined,true);const mine=++round,one=trying={gate:!!gate,sound:new AudioContext(),stream:null,name:'',beat:0,hold:setInterval(()=>watched()?micLine?.postMessage({testing:true}):stop(''),1000)};      // 趁这次点击拿到声音权限
 micLine?.postMessage({testing:true});window.dispatchEvent(new CustomEvent('tower.voice.meter',{detail:{level:0,on:!!gate}}));draw();say('正在打开…');
 try{
  await new Promise(ok=>setTimeout(ok,300));const stream=mine===round&&await openMic(gate?MIC_GATE:MIC_TRY);      // 等语音助手放开；检测关闭降噪免得压低轻声试音
  if(mine!==round){stream&&stream.getTracks().forEach(track=>track.stop());return}
  one.stream=stream;one.name=micName(stream);known=await micList();if(mine!==round)return;
  const pick=micSaved('mic');if(one.name)micKeep('mics',{now:one.name,all:known});
  const lost=pick&&one.name&&one.name!==pick.name?`「${pick.name}」没插上，正在试「${one.name}」。`:'',meter=one.sound.createAnalyser(),wave=new Float32Array(meter.fftSize=1024);
  one.sound.createMediaStreamSource(stream).connect(meter);one.sound.resume().catch(()=>{});draw();say(lost+'对着它说句话');
  stream.getTracks()[0].onended=()=>{if(mine===round)stop('麦克风断开了')};
  let loud=0,heard=0,count=0;
  one.beat=setInterval(()=>{
   if(!watched()){stop('');return}
   meter.getFloatTimeDomainData(wave);const level=Math.sqrt(wave.reduce((sum,value)=>sum+value*value,0)/wave.length);
   loud=Math.max(Math.min(1,Math.sqrt(level*18)),loud*.75);get('.mic-bar i').style.transform=`scaleX(${loud.toFixed(2)})`;
   if(gate)window.dispatchEvent(new CustomEvent('tower.voice.meter',{detail:{level,on:true}}));
   count++;
   if(level>.005&&++heard===3)say(lost+`听到了，「${one.name||'这支'}」能用`);
   if(heard<3&&count===190)say(lost+'还没听到声音，换一支试试');
   if(count===(heard<3?450:gate?1000:315))stop(heard<3?`没听到声音，「${one.name||'这支'}」可能没在收音，换一支试试`:undefined);
  },40);
 }catch(e){if(mine===round)stop(micError(e))}
}
document.addEventListener('click',event=>{
 const at=event.target.closest?.('#tnSet,#stg [data-cat],[data-mic-try]');if(!at)return;
 if(!at.matches('[data-mic-try]'))setTimeout(look);else if(trying)stop('');else test();
});
navigator.mediaDevices?.addEventListener?.('devicechange',()=>{if(watched())look()});
document.addEventListener('visibilitychange',()=>{if(document.hidden)stop('')});window.addEventListener('pagehide',()=>stop());
// 语音页、小球菜单直接到这一栏；也供触发音量阈值按钮联动开停检测
window.__tnMicTest=()=>{if(usable)trying?.gate?stop(''):test(true)};
window.__tnMicSet=()=>{document.getElementById('tnSet')?.click();const tab=document.querySelector('#stg .stg-tab[data-cat=voice]');tab?.click();tab?.focus()};
const jump=()=>{if(location.hash!=='#mic')return;history.replaceState(history.state,'',location.pathname+location.search);window.__tnMicSet()};jump();window.addEventListener('hashchange',jump);
})()</script>'''
