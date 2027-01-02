"""机器状态圆点、弹窗与电脑侧栏「机器」按钮的样式、DOM 与脚本。"""
from tower_app.features.web.core import mirror_icons
from tower_plugins.machine.mirror_perf_smart_ui import CSS as PERF_SMART_CSS, JS as PERF_SMART_JS, PANEL as PERF_PANEL

_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="%s"/></svg>'
SCREEN = mirror_icons.path("monitor")

DOCK_BTN = (
    '<button type="button" class="tn-more" id="tnMon" data-level="stale" aria-haspopup="dialog" '
    'aria-expanded="false" aria-label="机器状态" title="机器状态">' + _SVG % SCREEN + '<span>机器</span></button>'
)

# 圆圈只在左边竖条那种排法露面：在竖条最底（设置下方留 36px），会话页跟随右栏或输入区，都不压内容；电脑五格和手机底栏把它收进「机器」「全部」。
# 展开详情在手机抽屉之上，设置和确认弹层之下。
CSS = """.tn-perf{position:fixed;left:16px;bottom:2px;width:32px;height:32px;z-index:42;color:var(--mute);font:12px/1.5 var(--sans);text-align:left}
.tn-perf>summary{display:grid;place-items:center;width:32px;height:32px;padding:0;border:0;border-radius:50%;list-style:none;cursor:pointer;background:none}
.tn-perf>summary::-webkit-details-marker{display:none}
.tn-perf>summary:focus-visible{outline:2px solid var(--run);outline-offset:2px}
.tn-perf-dot{display:grid;place-items:center;width:10px;height:10px;border-radius:50%;background:color-mix(in srgb,var(--run) 35%,var(--faint));font:750 14px/1 var(--sans)}
.tn-perf[data-level=warning] .tn-perf-dot{width:12px;height:12px;background:var(--wait)}
.tn-perf[data-level=critical] .tn-perf-dot{width:20px;height:20px;background:var(--old);color:var(--old-fg,#fff);box-shadow:0 0 0 3px color-mix(in srgb,var(--old) 25%,transparent)}
.tn-perf[data-level=stale] .tn-perf-dot{background:none;border:2px solid var(--faint)}
.tn-perf-panel{position:absolute;left:0;bottom:40px;box-sizing:border-box;width:min(450px,calc(100vw - 88px));max-height:min(calc(100dvh - 120px - env(safe-area-inset-bottom)),calc(100dvh - var(--tn-perf-bottom,0px) - 56px));overflow:auto;overscroll-behavior:contain;padding:12px 14px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--mute);box-shadow:0 -8px 30px #0003;white-space:normal}
.tn-perf-panel p{margin:5px 0}
.tn-perf-panel .tn-perf-status{font-weight:650;color:var(--fg)}.tn-perf[data-level=critical] .tn-perf-status{color:var(--old)}
.tn-perf-panel .tn-perf-pressure{font-size:14px;font-weight:700;color:var(--fg)}.tn-perf-panel dd.tn-perf-pressure{display:flex;align-items:center;justify-content:flex-end;gap:6px}
.tn-perf .tn-perf-panel .tn-perf-pressure-dot{width:8px;height:8px;box-shadow:none}
.tn-perf-panel small{display:block;margin-top:8px;color:var(--faint)}
.tn-perf-cert-warn{color:var(--old);font-weight:650}
body.tn-perf-below .tn-perf,body.tn-perf-rail .tn-perf{left:auto;right:var(--tn-perf-right,8px);bottom:var(--tn-perf-bottom,8px)}
body.tn-perf-below .tn-perf-panel,body.tn-perf-rail .tn-perf-panel{left:auto;right:0;width:min(450px,calc(100vw - var(--tn-perf-right,8px) - 8px))}
body.tn-perf-below .say{margin-bottom:calc(40px + env(safe-area-inset-bottom))}
body.tn-perf-rail #rail{padding-bottom:calc(48px + env(safe-area-inset-bottom))}
@media (min-width:1100px) and (orientation:landscape){body.nofr .tn-perf{display:none}
body.nofr.tn-perf-below .say{margin-bottom:calc(10px + env(safe-area-inset-bottom))}}""" + PERF_SMART_CSS

HTML = """<details class="tn-perf" id="tn-perf" data-level="stale"><summary aria-controls="tn-perf-panel" aria-label="机器状态：采集停了" title="机器状态：采集停了"><span class="tn-perf-dot" aria-hidden="true"></span></summary>
<div class="tn-perf-bg" aria-hidden="true"></div>""" + PERF_PANEL + """</details>"""

JS = """<script>(function(){if(window.__tnPerf)return;window.__tnPerf=1;window.__tnPollExt=1;
var data=null,timer=null,busy=false,controller=null,resume=false,stopped=false,posRaf=0,lastEsc=null;
var watchedSay=null,watchedRail=null,sayObserver=typeof ResizeObserver==='function'?new ResizeObserver(schedulePosition):null;
function schedulePosition(){if(posRaf)return;var run=function(){posRaf=0;position()};posRaf=typeof requestAnimationFrame==='function'?requestAnimationFrame(run):setTimeout(run,16)}
function strip(){var all=document.querySelectorAll('#tn-perf'),g=Array.from(all).find(function(x){return x.parentNode===document.body})||all[0];
all.forEach(function(x){if(x!==g)x.remove()});if(g&&g.parentNode!==document.body)document.body.appendChild(g);
if(g&&!g.dataset.perfMounted){g.open=false;g.dataset.perfMounted='1';mountTabs(g);g.ontoggle=function(){if(g.open){openPanel();if(busy){resume=true;paint()}else poll()}else{disarm();if(act&&!act.busy)act=null;openPanel();paint()}}}return g}
function position(){var g=strip();if(!g)return;
var where=document.documentElement.dataset||{};if(where.dock!==undefined||where.tabs!==undefined){['below','rail'].forEach(function(n){layoutClass('tn-perf-'+n,false)});return}  // 圆点收进「全部」了，不用给它留地方
var say=document.querySelector('form.say');  // 只认输入区：看板选中的那行也叫 say
// 常驻的任务/改动/资料共用 #rail；#mat 是小屏抽屉，不能作为锚点。
var rail=document.querySelector('#rail'),rect=null;
if(sayObserver&&(say!==watchedSay||rail!==watchedRail)){sayObserver.disconnect();watchedSay=say;watchedRail=rail;if(say)sayObserver.observe(say);if(rail)sayObserver.observe(rail)}
if(rail&&!rail.hidden){var style=getComputedStyle(rail),r=rail.getBoundingClientRect();
if(style.display!=='none'&&style.visibility==='visible'&&r.width>=48&&r.height>=48&&r.left<document.documentElement.clientWidth-40&&r.right>40&&r.top<innerHeight-40&&r.bottom>40)rect=r}
var below=!!(!rect&&say&&say.getClientRects().length);layoutClass('tn-perf-below',below);layoutClass('tn-perf-rail',!!rect);
if(rect){g.style.setProperty('--tn-perf-right',Math.max(8,document.documentElement.clientWidth-rect.right+8)+'px');
g.style.setProperty('--tn-perf-bottom','calc('+Math.max(8,innerHeight-rect.bottom+8)+'px + env(safe-area-inset-bottom))');return}
if(below)g.style.setProperty('--tn-perf-right',(document.documentElement.clientWidth-say.getBoundingClientRect().right)+'px');else g.style.removeProperty('--tn-perf-right');
if(!below){g.style.removeProperty('--tn-perf-bottom');return}
// 输入区下方留 40px，容纳 32px 点击区和上下各 4px；键盘态也保持这段留白。
g.style.setProperty('--tn-perf-bottom','calc(4px + env(safe-area-inset-bottom))')}
function layoutClass(name,on){var c=document.body.classList;if(!c.contains||c.contains(name)!==on)c.toggle(name,on)}
function relevantMutation(r,g,chat){var t=r.target;if(!t||t===g||(g&&g.contains(t)))return false;
if(t.tagName==='TEXTAREA'||t.tagName==='INPUT')return false;
if(chat&&(t===chat||chat.contains(t)))return false;return true}
function watchPosition(){position();if(typeof MutationObserver==='function')new MutationObserver(function(records){
var g=document.querySelector('#tn-perf'),chat=document.getElementById('chat');
if(records.some(function(r){return relevantMutation(r,g,chat)}))schedulePosition()
}).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['class','hidden','style']})}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',watchPosition,{once:true});else watchPosition();
window.addEventListener('resize',schedulePosition);document.addEventListener('transitionend',schedulePosition);
""" + PERF_SMART_JS + """
function mem(n){return n>=1073741824?(n/1073741824).toFixed(1)+'G':Math.round((n||0)/1048576)+'M'}
function node(tag,text){var e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e}
function isStale(){return !data||!data.updated_at||Date.now()/1000-data.updated_at>60||!!data.stale}
function paint(){var g=strip();if(!g)return;position();var stale=isStale();
g.dataset.level=stale?'stale':data.level;
var label=stale?'采集停了':data.headline;
var summary=g.querySelector('summary');summary.setAttribute('aria-label','机器状态：'+label);summary.title='机器状态：'+label;
g.querySelector('summary span').textContent=g.dataset.level==='critical'?'!':'';
if(data)renderPage(g);if(window.tnBar)tnBar.sync()}
function poll(){if(stopped||document.hidden||busy)return;resume=false;clearTimeout(timer);paint();busy=true;var soon=false;controller=new AbortController();var limit=setTimeout(function(){controller.abort()},8000);
var panel=strip();fetch(panel&&panel.open?'/perf.json?budget=1':'/perf.json',{credentials:'same-origin',cache:'no-store',signal:controller.signal}).then(function(r){if(r.status===404){stopped=true;window.__tnPollExt=0;var pg=strip();if(pg){pg.open=false;pg.remove()}var mb=document.getElementById('tnMon');if(mb)mb.remove();['below','rail'].forEach(function(n){layoutClass('tn-perf-'+n,false)});if(window.tnBar)tnBar.sync();if(window.tnNavPollResume)window.tnNavPollResume();return null}if(!r.ok)throw Error(r.status);return r.json()}).then(function(d){if(!d)return;if(!d.test_budget&&data){d.test_budget=data.test_budget;if('offload' in data)d.offload=data.offload}data=d;soon=!!d.offload&&offloadWaiting(d.offload);if(window.tnNavApply)window.tnNavApply(d);paint()}).catch(function(){paint()}).finally(function(){clearTimeout(limit);busy=false;controller=null;if(!stopped&&!document.hidden){if(resume)poll();else timer=setTimeout(poll,panel&&panel.open&&soon?1000:15000)}})}
document.addEventListener('visibilitychange',function(){if(stopped)return;clearTimeout(timer);if(document.hidden){resume=false;if(controller)controller.abort()}else if(busy)resume=true;else poll()});
document.addEventListener('click',function(e){var g=strip();if(!g||!g.open)return;var t=e.target;if(!g.contains(t)||(t&&t.closest&&(t.closest('.tn-perf-bg')||t.closest('.tn-perf-close')))){g.open=false;var s=opener(g);if(s&&t&&t.closest&&t.closest('.tn-perf-close'))s.focus()}});
// 关掉后光标还给打开它的那个钮：圆点收起来时是「机器」，窄到它也藏了就是「全部」
function opener(g){var s=g.querySelector('summary');['tnAll','tnMon'].forEach(function(n){var b=document.getElementById(n);if(b&&b.getClientRects().length)s=b});return s}
function closeOnEscape(e){if(e.key==='Escape'&&!e.isComposing&&e.keyCode!==229){var g=strip();if(e===lastEsc)return true;if(g&&g.open){lastEsc=e;if(armedKey){cancelArmed();return true}g.open=false;opener(g).focus();return true}}return false}
document.addEventListener('keydown',closeOnEscape);
function installEscape(){var previousEsc=window.tnEsc;window.tnEsc=function(e){return closeOnEscape(e)||(previousEsc?previousEsc(e):false)}}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',installEscape,{once:true});else installEscape();
['pageshow','popstate'].forEach(function(event){window.addEventListener(event,function(){var g=strip();if(g)g.open=false})});
poll()})()</script>"""
