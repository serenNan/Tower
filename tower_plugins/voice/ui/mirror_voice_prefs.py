"""看板全局设置「语音」页签里的常用语音偏好：声音、播报开关、语速、开口方式、主动播报。
与独立语音页共用同一套 localStorage 键和 /voice/news 接口，改完派发 tower.voice.prefs 事件让小球与语音页实时同步。"""
from tower_plugins.voice.talk.voice_tune import RANGE
from .mirror_voice_core import VOICES
from .mirror_voice_mics import GATE_JS

LOW, HIGH = RANGE['pace']

PANEL = (
    '<div id="voicePrefs">'
    '<div class="vp-group"><h4>声音与播报</h4><div class="vp-card">'
    f'<div class="vp-row"><span class="vp-label">声音</span><div class="vp-ctrl"><select data-vp="speaker" aria-label="声音">{VOICES}</select></div></div>'
    '<div class="vp-row"><span class="vp-label">自动播报</span><label class="vp-sw"><input type="checkbox" data-vp="auto" checked><i></i></label></div>'
    '<div class="vp-row"><span class="vp-label">说完响一声</span><label class="vp-sw"><input type="checkbox" data-vp="cue" checked><i></i></label></div>'
    f'<div class="vp-row vp-col"><div class="vp-head"><span class="vp-label">语速</span><div class="vp-ctrl"><b class="vp-val" data-vp-pace>正常</b><button type="button" class="vp-btn" data-vp-pace-reset disabled>恢复正常</button></div></div>'
    f'<input class="vp-range" type="range" data-vp="pace" min="{LOW}" max="{HIGH}" step="5" value="0" aria-label="语速"></div>'
    '<div class="vp-row vp-col"><div class="vp-head"><span class="vp-label">主动播报</span></div>'
    '<div class="vp-seg four" role="group" aria-label="主动播报">'
    '<button type="button" data-vp-scope="ask" aria-pressed="false">问了才念</button>'
    '<button type="button" data-vp-scope="sent" aria-pressed="true">派过的</button>'
    '<button type="button" data-vp-scope="wait" aria-pressed="false">等我的</button>'
    '<button type="button" data-vp-scope="all" aria-pressed="false">全部</button></div>'
    '<small class="vp-note" data-vp-scope-note></small></div>'
    '</div></div>'
    '<div class="vp-group"><h4>怎么开口</h4><div class="vp-card">'
    '<div class="vp-row vp-col"><div class="vp-head"><span class="vp-label">触发方式</span>'
    '<div class="vp-seg" role="group" aria-label="怎么开口">'
    '<button type="button" data-vp-wake="" aria-pressed="true">直接说</button>'
    '<button type="button" data-vp-wake="1" aria-pressed="false">先叫「小克」</button></div></div>'
    '<small class="vp-note" data-vp-wake-note></small></div>'
    '<div class="vp-row vp-col"><div class="vp-head"><span class="vp-label">放歌/通话时防误触发</span>'
    '<label class="vp-sw"><input type="checkbox" data-vp="mediaGuard"><i></i></label></div>'
    '<small class="vp-note">检测到电脑在放歌或通话外放时，自动临时切为先叫「小克」或「小白」，声音停后恢复</small></div>'
    '<div class="vp-row vp-col"><div class="vp-head"><span class="vp-label">用别的语音输入法时让出</span>'
    '<label class="vp-sw"><input type="checkbox" data-vp="giveWay" checked><i></i></label></div>'
    '<small class="vp-note">电脑上别的输入法在听写时，这里先不听，它用完自动接着听</small></div>'
    '<div class="vp-row vp-col"><div class="vp-head"><span class="vp-label">触发音量阈值</span>'
    '<div class="vp-ctrl"><b class="vp-val" data-vp-gate>默认</b><button type="button" class="vp-btn" data-vp-gate-try>边说边调</button><button type="button" class="vp-btn" data-vp-gate-reset disabled>恢复默认</button></div></div>'
    '<div class="vp-gate"><span class="vp-gate-track" aria-hidden="true"><i class="vp-meter-fill" data-vp-meter></i></span>'
    '<input type="range" data-vp="gate" min="10" max="100" step="5" value="20" aria-label="触发音量阈值"></div>'
    '<div class="vp-gate-foot"><small class="vp-note" data-vp-gate-note></small><em class="vp-meter-tag" data-vp-tag></em></div></div>'
    '</div></div>'
    '</div>'
)

CSS = '''
.vp-group{margin-bottom:20px}
#voicePrefs [hidden]{display:none!important}
.vp-card{border-radius:var(--r);background:var(--sunk);padding:2px 14px}
.vp-row{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:44px;padding:8px 0;border-bottom:1px solid var(--line)}
.vp-row:last-child{border-bottom:0}
.vp-row.vp-col{flex-direction:column;align-items:stretch;gap:8px;padding:10px 0}
.vp-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.vp-label{font-size:14px;color:var(--fg);font-weight:500}
.vp-ctrl{display:flex;align-items:center;gap:8px;margin-left:auto}
.vp-val{font-size:13px;font-weight:500;color:var(--mute);font-variant-numeric:tabular-nums;min-width:3.6em;text-align:right}
.vp-note{color:var(--mute);font-size:12px;line-height:1.5}
#voicePrefs select{min-height:34px;max-width:220px;padding:4px 10px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--card);color:var(--fg);font:13px var(--sans);cursor:pointer}
.vp-btn{min-height:32px;padding:0 12px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--card);color:var(--fg);font:500 13px var(--sans);cursor:pointer}
.vp-btn:hover:not(:disabled){background:var(--sel)}.vp-btn:disabled{opacity:.42;cursor:default}
.vp-range{width:100%;height:30px;margin:0;accent-color:var(--acc);cursor:pointer}
.vp-gate{position:relative;height:34px}
.vp-gate-track{position:absolute;left:0;right:0;top:11px;height:12px;padding:0 3px;box-sizing:border-box;border-radius:6px;background:var(--bg);box-shadow:inset 0 0 0 1px var(--line);overflow:hidden}
.vp-gate input{position:absolute;inset:0;width:100%;height:100%;margin:0;background:none;-webkit-appearance:none;appearance:none;cursor:pointer}
.vp-gate input::-webkit-slider-runnable-track{height:34px;background:none}
.vp-gate input::-webkit-slider-thumb{-webkit-appearance:none;width:6px;height:28px;margin-top:3px;border:0;border-radius:3px;background:var(--acc);box-shadow:0 0 0 2px var(--card)}
.vp-gate input::-moz-range-track{height:34px;background:none}
.vp-gate input::-moz-range-thumb{width:6px;height:28px;border:0;border-radius:3px;background:var(--acc);box-shadow:0 0 0 2px var(--card)}
.vp-gate input:focus-visible{outline:2px solid var(--done);outline-offset:2px;border-radius:var(--r-sm)}
.vp-gate-foot{display:flex;align-items:baseline;justify-content:space-between;gap:12px}
.vp-meter-fill{display:block;height:100%;width:100%;border-radius:4px;background:var(--mute);opacity:.45;transform:scaleX(0);transform-origin:left;transition:transform 60ms linear,background .12s,opacity .12s}
.vp-meter-fill.hit{background:var(--done);opacity:1}
.vp-meter-tag{flex:none;min-width:4em;text-align:right;font-style:normal;font-size:12px;font-weight:500;color:var(--mute)}
.vp-meter-tag.hit{color:var(--done)}
.vp-seg{display:inline-flex;padding:3px;border-radius:var(--r);background:var(--bg);border:1px solid var(--line);gap:2px}
.vp-seg.four{display:flex;width:100%}.vp-seg.four button{flex:1;padding:0 6px}
.vp-seg button{min-height:30px;padding:0 12px;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);font:500 13px var(--sans);cursor:pointer;white-space:nowrap}
.vp-seg button:hover{color:var(--fg)}
.vp-seg button[aria-pressed=true]{background:var(--card);color:var(--fg);box-shadow:0 1px 3px rgba(0,0,0,.14)}
.vp-sw{position:relative;display:inline-flex;align-items:center;cursor:pointer;flex:none}
.vp-sw input{position:absolute;opacity:0;width:1px;height:1px}
.vp-sw i{position:relative;display:block;width:40px;height:24px;border-radius:12px;background:var(--line);transition:background .16s}
.vp-sw i:after{content:"";position:absolute;top:2px;left:2px;width:20px;height:20px;border-radius:50%;background:var(--card);box-shadow:0 1px 3px rgba(0,0,0,.22);transition:transform .16s}
.vp-sw input:checked+i{background:var(--acc)}.vp-sw input:checked+i:after{transform:translateX(16px)}
.vp-sw input:focus-visible+i{outline:2px solid var(--done);outline-offset:2px}
@media(max-width:899px){
 #voicePrefs select,.vp-btn,.vp-seg button{min-height:42px;font-size:14px}
 .vp-range{height:40px}
 .vp-gate{height:44px}.vp-gate-track{top:16px}.vp-gate input::-webkit-slider-runnable-track{height:44px}.vp-gate input::-webkit-slider-thumb{height:34px;margin-top:5px}
 .vp-sw{min-height:44px;padding:0 2px}
}
'''

JS = '<script>(function(){if(window.__tnVoicePrefs)return;window.__tnVoicePrefs=1;'+GATE_JS+'''
var SCOPES={ask:'有结果先留着，你问「有结果没」才念',sent:'用语音派过话的会话，停下来念一次结果',wait:'派过话的照念；个人会话停下来等你拍板或做事时也念',all:'派过话的照念；个人会话做完了、出岔子了也念，途中的小步骤不念'};
var root=function(){return document.querySelector('#stg #voicePrefs')};
var get=function(k){try{return localStorage.getItem('tower.voice.'+k)}catch(e){return null}};
var put=function(k,v){try{localStorage.setItem('tower.voice.'+k,String(v))}catch(e){}window.dispatchEvent(new Event('tower.voice.prefs'))};
var scopeNow='sent',testing=false;
var wakeMem=null;
var canTry=function(){return !window.webkit?.messageHandlers?.towerVoice&&window.isSecureContext&&!!navigator.mediaDevices?.getUserMedia};
function draw(){
 var r=root();if(!r)return;
 var okMic=canTry(),tryBtn=r.querySelector('[data-vp-gate-try]');
 if(tryBtn)tryBtn.hidden=!okMic;
 var sp=r.querySelector('[data-vp="speaker"]');if(sp){sp.value=get('speaker')||'xiaoyi';if(!sp.value)sp.value='xiaoyi'}
 var au=r.querySelector('[data-vp="auto"]');if(au)au.checked=get('auto')!=='0';
 var cu=r.querySelector('[data-vp="cue"]');if(cu)cu.checked=get('cue')!=='0';
 var mg=r.querySelector('[data-vp="mediaGuard"]');if(mg)mg.checked=get('mediaGuard')==='1';
 var gw=r.querySelector('[data-vp="giveWay"]');if(gw){gw.checked=get('giveWay')!=='0';if(window.webkit?.messageHandlers?.towerVoice)gw.closest('.vp-row').style.display='none'}      // 手机 App 用自己的麦克风，用不上
 var p=Number(get('pace'))||0,pr=r.querySelector('[data-vp="pace"]'),pv=r.querySelector('[data-vp-pace]'),pb=r.querySelector('[data-vp-pace-reset]');
 var txt=p?(p>0?'快 ':'慢 ')+Math.abs(p)+'%':'正常';
 if(pr){pr.value=p;pr.setAttribute('aria-valuetext',txt)}
 if(pv)pv.textContent=txt;if(pb)pb.disabled=!p;
 var wk=wakeMem!==null?wakeMem:(get('wake')||''),on=wk==='1'||wk==='once';
 r.querySelectorAll('[data-vp-wake]').forEach(function(b){b.setAttribute('aria-pressed',String((b.dataset.vpWake==='1')===on))});
 var wn=r.querySelector('[data-vp-wake-note]');
 if(wn)wn.textContent=wk==='once'?'已休眠，叫一次「小克」或「小白」恢复实时对话':on?'没叫的不理，念着时也只有叫「小克」或「小白」能打断':'开口就算，念着时说话会打断它';
 var gv=gateVal();
 var gr=r.querySelector('[data-vp="gate"]'),gn=r.querySelector('[data-vp-gate]'),gb=r.querySelector('[data-vp-gate-reset]');
 var gt=gateText(gv);
 if(gr){gr.value=gv;gr.setAttribute('aria-valuetext',gt)}
 if(gn)gn.textContent=gt;if(gb)gb.disabled=gv===20;
 if(!testing)gateNote('越往右要说得越大声才理你'+(okMic?'。点「边说边调」，看着自己的音量放竖条':'，挡旁人说话往右调'));
 drawScope();
}
function gateNote(text){var n=root()?.querySelector('[data-vp-gate-note]');if(n&&n.textContent!==text)n.textContent=text}
function drawScope(){
 var r=root();if(!r)return;
 r.querySelectorAll('[data-vp-scope]').forEach(function(b){b.setAttribute('aria-pressed',String(b.dataset.vpScope===scopeNow))});
 var sn=r.querySelector('[data-vp-scope-note]');if(sn)sn.textContent=SCOPES[scopeNow]||'';
}
function csrf(){
 return document.body.dataset.csrf||document.getElementById('remind-runtime')?.dataset?.csrf||'';
}
function loadScope(){
 var tok=csrf();if(!tok)return;
 fetch('/voice/m?mini=1',{cache:'no-store',headers:{'X-Board-Token':tok}}).then(function(res){return res.ok?res.json():null}).then(function(d){
  if(!d)return;scopeNow=d.scope||(d.tell===false?'ask':'sent');drawScope();
 }).catch(function(){});
}
function setScope(name){
 var tok=csrf(),prev=scopeNow;scopeNow=name;drawScope();
 fetch('/voice/news',{method:'POST',headers:{'X-Board-Token':tok,'Content-Type':'application/json'},body:JSON.stringify({tell:name})})
  .then(function(res){if(!res.ok)throw Error()}).catch(function(){scopeNow=prev;drawScope()});
}
document.addEventListener('change',function(e){
 var t=e.target;if(!t||!t.closest||!t.closest('#stg #voicePrefs'))return;
 var k=t.dataset.vp;if(!k)return;
 if(k==='speaker')put('speaker',t.value);
 else if(k==='auto'||k==='cue'||k==='mediaGuard'||k==='giveWay')put(k,t.checked?'1':'0');
});
document.addEventListener('input',function(e){
 var t=e.target;if(!t||!t.closest||!t.closest('#stg #voicePrefs'))return;
 if(t.dataset.vp==='pace'){put('pace',Number(t.value)||0);draw()}
 else if(t.dataset.vp==='gate'){put('gateAt',Number(t.value)||20);draw()}
});
document.addEventListener('click',function(e){
 var t=e.target;if(!t||!t.closest)return;
 if(t.closest('#tnSet')||t.closest('#stg .stg-tab[data-cat="voice"]')){setTimeout(function(){draw();loadScope()});return}
 if(!t.closest('#stg #voicePrefs'))return;
 var b;
 if(t.closest('[data-vp-pace-reset]')){put('pace',0);draw();return}
 if(t.closest('[data-vp-gate-try]')){window.__tnMicTest&&window.__tnMicTest();return}
 if(t.closest('[data-vp-gate-reset]')){put('gateAt',20);draw();return}
 if((b=t.closest('[data-vp-wake]'))){var w=b.dataset.vpWake;put('wake',w);wakeMem=get('wake')===w?null:w;if(!w)put('mediaAt','0');window.dispatchEvent(new CustomEvent('tower.voice.prefs',{detail:{wake:w}}));draw();return}
 if((b=t.closest('[data-vp-scope]'))){setScope(b.dataset.vpScope);return}
});
// 边说边调：条子是现在的音量，竖条是门槛，同一把尺；连着两下（约 80 毫秒）都超过才算，和真在听时一样
var peak=0,last=0,most=0;
function drawMeter(e){
 var r=root();if(!r)return;
 var d=e&&e.detail||{level:0,on:false},fill=r.querySelector('[data-vp-meter]'),tag=r.querySelector('[data-vp-tag]'),btn=r.querySelector('[data-vp-gate-try]');
 if(btn)btn.textContent=d.on?'停止':'边说边调';
 if(!d.on){testing=false;peak=last=0;if(fill){fill.style.transform='scaleX(0)';fill.classList.remove('hit')}if(tag){tag.textContent='';tag.classList.remove('hit')}
  if(!most)draw();else gateNote('刚才最响到 '+most+'，竖条放在它左边一点');return}
 if(!testing){testing=true;most=0;gateNote('照平时的样子说几句，再让旁人说几句，竖条放在两者中间')}
 var cur=Math.min(d.level,last);last=d.level;peak=Math.max(cur,peak*.8);if(cur>.005)most=Math.max(most,Math.round(gateSpot(cur)));
 var hit=peak>gateLeast();
 if(fill){fill.style.transform='scaleX('+((gateSpot(peak)-10)/90).toFixed(3)+')';fill.classList.toggle('hit',hit)}
 if(tag){tag.textContent=hit?'会理你':'不理';tag.classList.toggle('hit',hit)}
}
window.addEventListener('tower.voice.meter',drawMeter);
window.addEventListener('storage',draw);window.addEventListener('tower.voice.prefs',draw);window.addEventListener('hashchange',function(){if(location.hash==='#settings'){draw();loadScope()}});
draw();if(location.hash==='#settings')loadScope();
})()</script>'''
