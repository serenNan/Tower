from html import escape

from tower_app.features.web.core import mirror_nav, mirror_settings
from tower_app.features.web.core.ui_theme import TOKENS
from .mirror_voice_audio_ui import JS as AUDIO_JS
from .mirror_voice_away import JS as AWAY_JS
from .mirror_voice_core import BASE_JS, STATE_JS, VOICES
from .mirror_voice_css import CSS, DESK_SPEAKER, MIC, SPEAKER
from .mirror_voice_ear import JS as EAR_JS
from .mirror_voice_glide import JS as GLIDE_JS
from .mirror_voice_look import REST_MARK
from .mirror_voice_log import JS as LOG_JS
from .mirror_voice_tune_ui import PANEL_JS as PACE_JS, ROW as PACE_ROW
from .mirror_voice_rules_ui import JS as RULES_JS, ROW as RULES_ROW, sheet as rules_sheet
from .mirror_voice_style_ui import JS as STYLE_JS, ROW as STYLE_ROW, sheet as style_sheet

SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="%s"/></svg>'
CLOSE = SVG % 'M6 6l12 12M18 6L6 18'

BODY = '''<main class="voice" data-phase="off">
<header><button class="ico" id="history" aria-label="对话记录" title="对话记录" aria-expanded="false" aria-controls="past">'''+SVG % 'M5 6h14M5 12h14M5 18h9'+'''</button>
<button class="ico" id="gear" aria-label="语音设置" title="语音设置" aria-expanded="false" aria-controls="panel">'''+SVG % 'M4 7h9M19 7h1M4 17h1M11 17h9M13 7a3 3 0 106 0 3 3 0 10-6 0M5 17a3 3 0 106 0 3 3 0 10-6 0'+'''</button></header>
<section class="stage" id="stage" aria-label="当前对话"><button id="orb" aria-label="语音助手"><span class="ball" id="ball"></span>'''+REST_MARK+'''</button>
<p id="mine"></p><p id="answer" aria-live="polite" tabindex="0"></p>
<div id="confirm" role="alertdialog" aria-labelledby="confirmText" hidden><small id="why"></small><p id="confirmText"></p>
<button id="reject">取消</button><button class="primary" id="accept">确认发送</button></div></section>
<div class="status" id="status" role="status"><b id="phase"></b><small id="hint"></small><small id="draft"></small></div>
<div class="mute-bar" id="muteBar" role="group" aria-label="播报静音"><button type="button" id="muteHere" aria-pressed="false">'''+SPEAKER+'''<span>静音播报</span></button><button type="button" id="muteDesk" aria-pressed="false" hidden>'''+DESK_SPEAKER+'''<span>静音电脑</span></button></div>
<div class="phoneOnly" id="phoneDock" hidden><button class="primary" data-op="call" id="call" disabled>打给我</button><button data-op="hangup">挂断</button></div>
<form id="typed" hidden><input type="text" id="words" placeholder="也可以打字，回车发送" aria-label="打字提问" autocomplete="off" enterkeyhint="send"></form>
<footer class="ctl" id="ctl" hidden><button id="mute" aria-pressed="false">'''+MIC+'''<span>静音</span></button>
<button id="type" aria-expanded="false" aria-controls="typed">'''+SVG % 'M5 6h14a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2zM7 10h.01M11 10h.01M15 10h.01M8 14h8'+'''<span>打字</span></button>
<button id="end" data-op="stop">'''+CLOSE+'''<span>结束</span></button></footer>
<div class="launch" id="launch"><button class="primary" id="begin" hidden data-op="start">开始对话</button></div>
<div class="sheet" id="past" role="group" aria-label="对话记录" hidden><div class="top"><b>对话记录</b><button class="ico" id="shutPast" aria-label="关闭记录">'''+CLOSE+'''</button></div>
<section id="log" role="log" aria-label="这次的对话"></section><a class="more" href="/voice/log">查看语音对话日记</a></div>
<div class="sheet" id="panel" role="group" aria-label="语音设置" hidden>
<div class="top"><b>语音设置</b><button class="ico" id="shut" aria-label="关闭设置">'''+CLOSE+'''</button></div>
<div class="grp"><h4>声音与播报</h4><div class="card">
<div class="row"><span>声音</span><div class="ctrl"><select id="voice" aria-label="声音">'''+VOICES+'''</select><button id="sample">试听</button></div><small id="voiceNote"></small></div>
'''+PACE_ROW+'''
<div class="row"><span>自动播报</span><label class="sw"><input id="auto" type="checkbox" checked><i></i></label></div>
<div class="row"><span>说完响一声</span><label class="sw"><input id="cue" type="checkbox" checked><i></i></label></div>
<div class="row"><span>主动播报</span><div class="channels four" role="group" aria-label="主动播报"><button id="tellAsk" aria-pressed="false">问了才念</button><button id="tellSent" aria-pressed="true">派过的</button><button id="tellWait" aria-pressed="false">等我的</button><button id="tellAll" aria-pressed="false">全部</button></div><small id="tellNote"></small></div>
</div></div>
<div class="grp"><h4>收音与唤醒</h4><div class="card">
<div class="row" id="micRow"><span>麦克风</span><div class="ctrl"><b id="micNow"></b><button id="micPick">挑选、检测</button></div></div>
<div class="row"><span>怎么开口</span><div class="channels" role="group" aria-label="怎么开口"><button id="wayFree" aria-pressed="true">直接说</button><button id="wayName" aria-pressed="false">先叫「小克」</button></div><small id="wayNote"></small></div>
<div class="row"><span>放歌/通话时防误触发</span><label class="sw"><input id="mediaGuard" type="checkbox"><i></i></label><small>检测到电脑在放歌或通话外放时，自动临时切为先叫「小克」或「小白」，声音停后恢复</small></div>
<div class="row" id="giveWayRow"><span>用别的语音输入法时让出</span><label class="sw"><input id="giveWay" type="checkbox"><i></i></label><small>电脑上别的输入法在听写时，这里先不听，它用完自动接着听</small></div>
<div class="row"><span>触发音量</span><input id="gate" type="range" min="10" max="100" step="5" value="20" aria-label="触发音量阈值"><b id="gateNote">默认</b><button id="gateTry">实测音量</button><button id="gateBack" disabled>恢复默认</button><small id="gateHint">越往右要说得越大声才理你，挡旁人说话往右调</small></div>
<div class="row" id="dictate" hidden><span>听写</span><div class="channels" role="group" aria-label="听写"><button id="byBoth" aria-pressed="true">自动</button><button id="byPhone" aria-pressed="false">手机</button><button id="byMac" aria-pressed="false">电脑</button></div><small id="dictateNote"></small></div>
<div class="row" id="hear" hidden><span>电脑识别</span><div class="channels" role="group" aria-label="电脑识别放在哪"><button id="hearWindows" aria-pressed="true">Windows</button><button id="hearMac" aria-pressed="false">Mac</button></div><small id="hearNote"></small></div>
</div></div>
<div class="grp"><h4>定制与高级</h4><div class="card">
'''+STYLE_ROW+RULES_ROW+'''
<div class="row"><span>通道</span><div class="channels" role="group" aria-label="通道"><button id="web" aria-pressed="true">网页</button><button id="phone" aria-pressed="false">Telegram 电话</button></div></div>
<div class="row" id="phoneSet" hidden><span>电话</span><div class="ctrl"><button data-op="mode" id="mode" disabled>模式未知</button><button data-op="speak" id="speak" disabled>播报未知</button></div></div>
<div class="row"><span>前台</span><div class="ctrl"><button id="power" data-op="start">开始对话</button><a id="full" target="_blank" rel="noopener" hidden>看完整记录</a></div></div>
<details id="sessions"><summary>能用语音管的会话</summary><div id="rows"></div></details>
</div></div></div>
'''+style_sheet(SVG % 'M14 6l-6 6 6 6', CLOSE)+rules_sheet(SVG % 'M14 6l-6 6 6 6', CLOSE)+'''
<output id="notice" aria-live="polite"></output></main>'''

JS = '''<script>(()=>{
const byId=id=>document.getElementById(id), main=document.querySelector('main.voice');
const token=document.body.dataset.csrf,MINI=false;
'''+BASE_JS+GLIDE_JS+EAR_JS+AUDIO_JS+LOG_JS+STATE_JS+AWAY_JS+PACE_JS+'''
const talkHold=window.__towerHold;window.__towerHold=()=>talkHold()||!!byId('words').value||!!document.querySelector('.sheet:not([hidden])');      // 打着字、开着设置、翻着记录也先别换
const phoneText=()=>!state.online?'电话桥离线':state.listening?'正在等你来电':'还没准备好接听';
let fell=false;
function draw(data){
 if(window.__tnBall)window.__tnBall.layoutReady=true;      // 首次状态和对话在同一轮同步绘制，外壳下一帧再量落点
 const {online,running,pane_id,wake:woken,speak}=data;
 if(running)remember('starting',0);
 if(data.crashed&&!fell)toast('上次意外退出了，再点一次就能重开');fell=!!data.crashed;
 showChannel();showTell();showDictation();showHear();showWay();showVoice();showPace();showGate();showMic();showMuteBar();
 const power=byId('power');power.textContent=running?'关闭前台':'开始对话';power.dataset.op=running?'stop':'start';power.disabled=false;byId('begin').disabled=false;
 byId('call').disabled=!running||!online||!data.listening;byId('mode').disabled=woken==null;byId('speak').disabled=speak==null;
 byId('mode').textContent=woken==null?'模式未知':woken?'切到实时对话':'切到唤醒模式';
 byId('speak').textContent=speak==null?'播报未知':speak?'关播报':'开播报';
 byId('full').hidden=!running;if(running)byId('full').href='/s/'+encodeURIComponent(pane_id);
}
// 只有手机 App 能选在哪听写；电脑和浏览器一直用电脑听写
const DICTATION={own:'先用手机上的模型听，没听成再交给电脑',ready:'电脑听得准，先用电脑；没回就用手机',local:'在手机上听写，声音不出手机',plain:'在手机上听写',installing:'手机正在下载中文听写，先用电脑',old:'手机系统太旧，用电脑听写'};
function showDictation(){
 const way=recall('dictate'),mac=way==='mac',local=way==='phone';byId('dictate').hidden=!NATIVE;
 byId('byBoth').setAttribute('aria-pressed',String(!mac&&!local));
 byId('byPhone').setAttribute('aria-pressed',String(local));byId('byMac').setAttribute('aria-pressed',String(mac));
 byId('dictateNote').textContent=mac?'':DICTATION[dictation==='ready'?local?'local':model?'own':sharp?'ready':'plain':dictation]||'';
}
function showHear(){
 const at=state?.hear;byId('hear').hidden=!at;byId('hearWindows').setAttribute('aria-pressed',String(at==='windows'));byId('hearMac').setAttribute('aria-pressed',String(at==='mac'));
 byId('hearNote').textContent=at==='mac'?'说话时占这台 Mac 约 1 GB 内存':'Windows 没开机时先用 Mac';
}
for(const [name,where] of [['hearWindows','windows'],['hearMac','mac']])byId(name).onclick=async()=>{
 if(!busy)version++;
 try{await request('/voice/hear',{where});if(state)state.hear=where;showHear()}catch(error){toast(error.message)}
};
function showMic(){byId('micRow').hidden=!!NATIVE||!canRecord;byId('micNow').textContent=micSaved('mics')?.now||micSaved('mic')?.name||'跟随系统'}
byId('micPick').onclick=()=>{showSheet('');window.__tnMicSet?.()};
function showVoice(){byId('voiceNote').textContent=voice.selectedOptions?.[0]?.dataset.about||''}
voice.addEventListener('change',showVoice);
function showGate(){
 const v=gateVal(),txt=gateText(v);
 byId('gate').value=v;byId('gate').setAttribute('aria-valuetext',txt);byId('gateNote').textContent=txt;byId('gateBack').disabled=v===20;byId('gateTry').hidden=!!NATIVE||!canRecord;
}
byId('gate').oninput=()=>{remember('gateAt',Number(byId('gate').value)||20);window.dispatchEvent(new Event('tower.voice.prefs'))};
byId('gateTry').onclick=()=>{showSheet('');window.__tnMicSet?.();setTimeout(()=>window.__tnMicTest?.(),60)};
byId('gateBack').onclick=()=>{remember('gateAt',20);window.dispatchEvent(new Event('tower.voice.prefs'))};
window.addEventListener('tower.voice.prefs',()=>{showVoice();showWay();showPace();showGate()});
window.addEventListener('storage',e=>{if(e.key==='tower.voice.gateAt')showGate();else if(e.key==='tower.voice.mediaGuard'||e.key==='tower.voice.mediaAt')showWay()});
function showWay(){
 const on=manualByName()&&!waitingForWake();byId('wayFree').setAttribute('aria-pressed',String(!manualByName()&&!waitingForWake()));byId('wayName').setAttribute('aria-pressed',String(on));
 byId('mediaGuard').checked=mediaGuardOn();byId('giveWay').checked=recall('giveWay')!=='0';byId('giveWayRow').hidden=!!NATIVE;
 byId('wayNote').textContent=waitingForWake()?'已休眠，叫一次「小克」或「小白」恢复实时对话':on?'没叫的不理，念着时也只有叫「小克」或「小白」能打断':mediaGuarding()?'检测到放歌或通话，已临时切为先叫「小克」或「小白」':'开口就算，念着时说话会打断它';
}
byId('giveWay').onchange=()=>{remember('giveWay',byId('giveWay').checked?'1':'0');window.dispatchEvent(new Event('tower.voice.prefs'))};
byId('mediaGuard').onchange=()=>{remember('mediaGuard',byId('mediaGuard').checked?'1':'0');showWay();paint();window.dispatchEvent(new Event('tower.voice.prefs'))};
for(const [name,on] of [['wayFree',false],['wayName',true]])byId(name).onclick=()=>{setWay(on);showWay()};
for(const [name,value] of [['byBoth',''],['byPhone','phone'],['byMac','mac']])byId(name).onclick=()=>{remember('dictate',value);showDictation()};
const SCOPES={ask:['tellAsk','有结果先留着，你问「有结果没」才念'],sent:['tellSent','用语音派过话的会话，停下来念一次结果'],wait:['tellWait','派过话的照念；个人会话停下来等你拍板、等你做事时也念'],all:['tellAll','派过话的照念；个人会话做完了、出岔子了也念，途中的小步骤不念']};
const scope=()=>state?.scope||(state?.tell===false?'ask':'sent');
function showTell(){for(const [name,[id,note]] of Object.entries(SCOPES)){byId(id).setAttribute('aria-pressed',String(name===scope()));if(name===scope())byId('tellNote').textContent=note}}
for(const [name,[id]] of Object.entries(SCOPES))byId(id).onclick=async()=>{
 if(!busy)version++;if(name==='ask'&&telling&&loading)stopAudio();   // 正要主动念的停下，还回去
 try{await request('/voice/news',{tell:name});if(state)Object.assign(state,{scope:name,tell:name!=='ask'});showTell()}catch(error){toast(error.message)}
};
function showChannel(){
 const web=channel==='web',running=!!state?.running;
 for(const name of ['web','phone']){byId(name).disabled=!!busy;byId(name).setAttribute('aria-pressed',String(channel===name))}
 byId('launch').hidden=running;byId('begin').hidden=!state||starting();      // 正在开时按钮藏起来，位置还占着，球不挪
 byId('ctl').hidden=!running;
 byId('type').hidden=!web;byId('typed').hidden=!running||!web||!typing;
 byId('phoneDock').hidden=!running||web;byId('phoneSet').hidden=web;
}
// 打字框平时不占地方：点「打字」才出来；有话要他核对时自己出来，每段只弹一次
let typing=false,offered='';
function showTyped(on){typing=on;byId('type').setAttribute('aria-expanded',String(on));showChannel()}
byId('type').onclick=()=>{showTyped(!typing);if(typing)byId('words').focus()};
function showMuteBar(){
 const desk=isDesk(),here=byId('muteHere'),remote=byId('muteDesk');
 here.setAttribute('aria-pressed',String(outputMuted));
 label(here).textContent=desk?(outputMuted?'播报已静音':'静音播报'):(outputMuted?'本机已静音':'静音本机');
 remote.hidden=desk;remote.disabled=muteBusy;
 remote.setAttribute('aria-pressed',String(deskMuted));
 label(remote).textContent=deskMuted?'电脑已静音':'静音电脑';
}
byId('muteHere').onclick=()=>{const next=!outputMuted;setOutputMuted(next);toast(isDesk()?(next?'已静音播报':'已取消静音'):(next?'已静音本机播报':'已取消本机静音'))};
byId('muteDesk').onclick=()=>setDeskMuted(!deskMuted);
let askedFor='';
function afterPaint(title){
 showWay();showMuteBar();
 if(waiting&&askedFor!==waiting.id){askedFor=waiting.id;showSheet('')}      // 有事要他点头：开着的面板让开
 orb.title=title;const why=askWhy(byId('answer').textContent);      // 要发的话下面写全了，上面只留为什么要问
 byId('why').textContent=whyNow()||(waiting?.mac?'要点这个吗？':'这句要发吗？');byId('answer').hidden=byId('mine').hidden=!!why;byId('stage').classList.toggle('asks',!!waiting);
 if(guess&&byId('words').value===guess&&offered!==guess){offered=guess;showTyped(true)}
}
async function switchTo(name){
 if(busy||name===channel)return;
 cancelQuestion();
 if(!state?.running){channel=name;showChannel();return}
 busy='switch';const current=++version;showChannel();syncEar();toast('正在切换通道…');
 try{
  await request('/voice/stop',{});if(current!==version)return;
  channel=name;
  await request('/voice/start',{channel:name});
  if(current===version)toast(name==='web'?'已切换到网页':'已切换到 Telegram 电话');
 }catch(error){if(current===version)toast(error.message)}finally{
  if(current===version){busy=false;await refresh()}
 }
}
for(const name of ['web','phone'])byId(name).onclick=()=>switchTo(name);
main.addEventListener('click',async event=>{
 const button=event.target.closest('[data-op]');if(!button)return;
 if(busy&&!(busy==='call'&&button.dataset.op==='hangup'))return;
 const action=button.dataset.op;
 if(TOAPP&&action==='start'){toApp();return}
 if(busy==='call')byId('call').textContent='打给我';
 busy=action;const current=++version,said=label(button);button.disabled=true;const old=said.textContent;
 if(action==='stop')cancelQuestion();
 if(action==='start')remember('starting',Date.now());    // 没等开好就换页：别的页面的圆钮接着等
 if(action==='start'&&channel==='web'){muted=chosenMute();denied='';if(elsewhere)claim();wake();wakeVoice(true)}   // 趁这次点击拿到声音权限；自己点过静音的不替他打开
 showChannel();syncEar();
 said.textContent=action==='call'?'等待接听…':action==='start'?'正在叫醒前台，约 20 秒…':action==='stop'?'正在关…':'处理中…';
 try{
  const body=action==='mode'?{wake:!state.wake}:action==='speak'?{on:!state.speak}:{};
  if(action==='start')body.channel=channel;
  await request('/voice/'+action,body);if(current===version&&action==='call')toast('电话已接通');
  if(action==='start')remember('starting',Date.now()-50000);      // 开好了，等状态读回来（最多再等 10 秒）：别先闪一下「开始对话」
 }catch(error){if(action==='start')remember('starting',0);if(current===version)toast(error.message)}finally{
  if(current===version){busy=false;button.disabled=false;said.textContent=old;talked();showChannel();refresh()}
 }
});
// 设置、记录、风格、规则是同一种面板：一次只开一个，点外面、按 Esc 都收起；点到的按钮照常生效
const SHEETS={gear:'panel',history:'past',style:'styles',rules:'ruleBook'},opened=()=>Object.keys(SHEETS).find(name=>!byId(SHEETS[name]).hidden);
function showSheet(which){for(const name in SHEETS){byId(SHEETS[name]).hidden=name!==which;byId(name).setAttribute('aria-expanded',String(name===which))}}
for(const name in SHEETS)byId(name).onclick=()=>{showSheet(opened()===name?'':name);if(name==='history')byId('past').scrollTop=byId('past').scrollHeight};
byId('shut').onclick=byId('shutPast').onclick=()=>showSheet('');
document.addEventListener('click',event=>{const name=opened();if(name&&!event.composedPath().some(one=>SHEETS[one.id]||Object.values(SHEETS).includes(one.id)))showSheet('')});
document.addEventListener('keydown',event=>{const name=event.key==='Escape'&&!event.isComposing&&event.keyCode!==229&&opened();      // 正用输入法选字时的 Esc 是取消选字
 if(name==='rules'&&ruleOpen())ruleBack();else if(name){showSheet(name==='style'||name==='rules'?'gear':'');byId(name).focus()}});
'''+STYLE_JS+RULES_JS+'''byId('sessions').ontoggle=async event=>{
 if(!event.target.open)return;const rows=byId('rows');rows.textContent='正在读取…';
 try{const data=await request('/voice/summary');rows.textContent=data.sessions.length?'':'暂无活跃会话';
 for(const row of data.sessions){const item=document.createElement('article');
 item.textContent=[row.id&&!row.title.startsWith('#')?'#'+row.id:'',row.title,row.status,row.awaiting].filter(Boolean).join(' · ');rows.append(item)}
 }catch(error){rows.textContent=error.message}
};
async function arrive(){
 if(document.hidden)return leaveScreen();
 if(packing)return;                // 交给 App 的还没还回来
 talked();recallChoices();const mine=takeOver();if(state)syncEar();await mine;await refresh();
}
function begin(now){if(now==='off')byId('begin').click()}      // 关着的时候点球就是开
primeSound();showMuteBar();appear();
// 出字、要确认、换行，球都会换地方：滑过去
if(typeof ResizeObserver==='function'){const watch=new ResizeObserver(()=>glide());for(const id of ['stage','orb','mine','answer','confirm'])watch.observe(byId(id))}
document.addEventListener('visibilitychange',arrive);setInterval(()=>{holdOn();chase();rest();refresh()},5000);arrive().then(()=>{if(wished())goTalk()});
})()</script>'''


def page(tok):
    return mirror_settings.inject('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            '<title>语音助手 · Tower</title><link rel="expect" href="#orb" blocking="render"><style>'+TOKENS+mirror_nav.CSS+CSS+'</style></head>'
            f'<body class="tn-pad" data-csrf="{escape(tok, quote=True)}">'
            +mirror_nav.head('/voice')+BODY+JS+'</body></html>')
