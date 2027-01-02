"""语音小球的大小和右键菜单，跟小球装在同一棵影子树里。
桌面悬浮窗放的也是这颗：它要多加几项，就给 window.__tnVoiceMenu 一个函数，返回 [{text, run}]，每次打开时问一次。"""
from .mirror_voice_size import DEFAULT, HIGH, KEY, LOW, slider

HTML = '<div id="menu" role="menu" aria-label="语音小球" hidden><label><small>大小</small>' + slider('id="knob"') + '</label><div id="picks"></div></div><slot name="mark"></slot>'
# 菜单在影子树里，页面那些「有没有弹层开着」的脚本看不见它，Esc 会停会话、回车会发草稿：开着时在影子树外面亮一个看不见的记号
MARK = '<i slot="mark" role="menu" aria-hidden="true" hidden style="position:fixed;top:0;left:0;width:1px;height:1px"></i>'

CSS = '''
#menu{position:fixed;z-index:62;box-sizing:border-box;min-width:196px;padding:6px;border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card);color:var(--fg);box-shadow:0 8px 24px color-mix(in srgb,#000 24%,#0000);font-size:14px}
#menu button{display:block;box-sizing:border-box;width:100%;min-height:34px;padding:0 10px;border:0;border-radius:var(--r-sm);background:none;text-align:left;cursor:pointer}
#menu button:is(:hover,:focus-visible){background:var(--sunk);outline:0}
#menu label{display:flex;align-items:center;gap:10px;margin-bottom:6px;padding:0 10px 6px;border-bottom:1px solid var(--line)}#menu small{color:var(--mute)}#knob{flex:1;min-width:0;height:34px;margin:0;accent-color:var(--acc);cursor:pointer}
@media(prefers-reduced-motion:no-preference){#menu{transition:opacity .12s}@starting-style{#menu{opacity:0}}}
@media(pointer:coarse){#menu button{min-height:44px}#knob{height:44px}}
'''

JS = f'const LOW={LOW},HIGH={HIGH},USUAL={DEFAULT},RESIZED="{KEY}";'+r'''
let SIZE=USUAL;
const menu=byId('menu'),mark=byId('mark'),knob=byId('knob');let before=null;      // before：打开菜单前光标在哪
function wear(px){SIZE=knob.value=px;document.documentElement.style.setProperty('--orb-size',px+'px')}
function fit(){const want=Math.round(Number(recall('size')));wear(want>=LOW&&want<=HIGH?want:USUAL)}
function resize(px){remember('size',px);window.dispatchEvent(new Event(RESIZED))}
fit();knob.oninput=()=>{knob.focus();resize(Number(knob.value))};      // Safari 拖滑条不给它光标，左右键就接不上
// 设置面板、右键菜单、别的标签页改了大小或位置
function refit(){
 fit();dock();
 const box=document.getElementById('orbSample');if(!box||box.shadowRoot)return;
 box.attachShadow({mode:'open'}).innerHTML='<main data-phase="listening"><button id="orb" style="position:relative;inset:auto"><span class="ball"></span></button><\/main>';
 box.shadowRoot.prepend(root.querySelector('style').cloneNode(true));box.hidden=false;
}
window.addEventListener(RESIZED,refit);window.addEventListener('storage',event=>{if(event.key===RESIZED||event.key==='tower.voice.place')refit()});
function choice(text,run){
 const one=document.createElement('button');one.textContent=text;one.setAttribute('role','menuitem');
 one.onclick=()=>{closeMenu(true);run()};return one;
}
function openSettings(){document.getElementById('tnSet').click();const tab=document.querySelector('#stg .stg-tab[data-cat=voice]');tab?.click();tab?.focus()}      // 光标跟到设置里：留在回复框的话，关设置的那下 Esc 会停会话
function openMenu(){
 const more=[];
 more.push([outputMuted?'取消静音':'静音',()=>setOutputMuted(!outputMuted)]);
 more.push([waitingForWake()?'恢复实时对话':'休眠',()=>waitingForWake()?setWay(false):restOnce()]);
 more.push([manualByName()?'切到实时模式':'切到唤醒模式',()=>{setWay(!manualByName());window.dispatchEvent(new Event('tower.voice.prefs'))}]);
 if(placed()&&!window.__tnFloat)more.push(['放回原处',()=>{remember('place','');dock()}]);
 more.push(['打开语音页',()=>{location.href='/voice'}]);
 if(!NATIVE&&canRecord)more.push(['麦克风：'+(micSaved('mics')?.now||micSaved('mic')?.name||'跟随系统'),()=>{if(window.__tnMicSet&&document.getElementById('tnSet'))window.__tnMicSet();else if(!window.__tnOpenLater?.('/voice#mic'))location.href='/voice#mic'}]);
 if(document.getElementById('tnSet'))more.push(['更多设置',openSettings]);
 for(const {text,run} of window.__tnVoiceMenu?.()||[])more.push([text,run]);
 byId('picks').replaceChildren(...more.map(([text,run])=>choice(text,run)));
 before=root.activeElement||document.activeElement;menu.hidden=mark.hidden=false;
 beside();knob.focus({preventScroll:true});
}
// 放在球旁边，按最大的留空：调大小时看得见球在变，菜单自己不跟着动
function beside(){
 if(menu.hidden)return;const {left,width:ball,top}=orb.getBoundingClientRect(),{width,height}=menu.getBoundingClientRect(),x=left+ball/2,gap=HIGH/2+8;
 menu.style.left=within(x+gap+width+8>innerWidth?x-gap-width:x+gap,8,innerWidth-width-8)+'px';menu.style.top=within(top,8,innerHeight-height-8)+'px';
}
// 自己收的，光标还给刚才打字的地方；点了别处、切走窗口的不抢
function closeMenu(back){if(menu.hidden)return;menu.hidden=mark.hidden=true;dock();if(back===true)before?.focus?.({preventScroll:true})}
for(const skin of [orb,bead]){
 skin.addEventListener('mousedown',event=>{if(event.button||event.ctrlKey)event.preventDefault()});      // 右键别把光标从输入框带走
 skin.addEventListener('contextmenu',event=>{event.preventDefault();if(!menu.hidden){closeMenu(true);return}putAway();openMenu()});
}
document.addEventListener('pointerdown',event=>{const path=event.composedPath();if((event.button===2||event.ctrlKey)&&(path.includes(orb)||path.includes(bead)))return;if(!path.includes(menu))closeMenu(path.includes(orb))},true);
window.addEventListener('blur',closeMenu);window.addEventListener('resize',beside);
// 开着菜单时按键只归菜单：Esc 不能顺手打断会话
window.addEventListener('keydown',event=>{
 if(menu.hidden)return;const step={ArrowDown:1,ArrowUp:-1}[event.key];
 if(event.key==='Escape')closeMenu(true);
 else if(step){const all=[...menu.querySelectorAll('input,button')];all.at((all.indexOf(root.activeElement)+step)%all.length).focus()}
 else return;
 event.preventDefault();event.stopImmediatePropagation();
},true);
'''
