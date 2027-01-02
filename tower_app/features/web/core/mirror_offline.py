"""mirror_offline.py — 网页版「连不上 Mac」提示条：所有镜像页面共用，只在这里出一份。
判定：同源请求连续失败 3 次（网络错误或 5xx，4xx 不算）→ 顶部固定提示条 + 「重试」；任一请求成功立刻隐藏。
重连：显示期间每 3 秒探一次 /mirror/version，成功就隐藏并派发 tn-online（各页自己刷新，不整页 reload）。
另外监听 online（立刻探一次）/ offline（立刻显示）。文案对齐 iOS OfflineView。"""
TEXT = "连不上 Mac · 在家请连家里 Wi‑Fi，在外面请打开 Tailscale"
PROBE = "/mirror/version"

CSS = """.tn-off[hidden]{display:none!important}
.tn-off{position:fixed;left:0;right:0;top:0;z-index:2147483000;display:none;align-items:center;gap:10px;
padding:calc(6px + env(safe-area-inset-top)) 12px 6px;background:var(--card,#1c1b1a);color:var(--fg,#eee);
border-bottom:1px solid var(--line,#333);box-shadow:0 2px 10px rgba(0,0,0,.18);font:13px/1.4 var(--sans,system-ui,sans-serif)}
.tn-off.on{display:flex}
.tn-off-t{flex:1;min-width:0;overflow-wrap:anywhere}
.tn-off-b{flex:none;min-width:44px;min-height:44px;padding:0 12px;border:1px solid var(--line,#444);border-radius:10px;
background:transparent;color:inherit;font:600 13px/1 var(--sans,system-ui,sans-serif);cursor:pointer}
.tn-off-b:active{background:color-mix(in srgb,var(--fg,#eee) 12%,transparent)}"""

# 页面已有顶栏（position:fixed/sticky，z-index 30）时提示条钉在其下方，别盖住返回按钮和标题；
# 无顶栏的页面（如 /quota 顶栏是普通流内元素）钉在 safe-area 顶部。
CONTRAST = """<style>body:has(> .bar, header.bar) .tn-off{top:calc(env(safe-area-inset-top) + 52px)}</style>"""

CSS_HTML = "<style>" + CSS + "</style>"

HTML = f'<div class="tn-off" id="tn-off" role="status" aria-live="polite" hidden><span class="tn-off-t">{TEXT}</span>' \
       '<button type="button" class="tn-off-b" id="tn-off-retry">重试</button></div>'

JS = '<script>' + r"""(function(){if(window.__tnOffline)return;window.__tnOffline=1;
var LIMIT=3,GRACE=5000,GAP=3000,PROBE=__PROBE__,fails=0,downAt=0,shown=false,timer=null,graceT=null,busy=false,bar=null,raw=window.fetch;
function mk(){if(bar)return bar;bar=document.getElementById('tn-off')||document.createElement('div');if(!bar.isConnected){if(bar.parentNode)bar.parentNode.removeChild(bar);document.body.appendChild(bar)}
bar.setAttribute('role','status');bar.setAttribute('aria-live','polite');
var s=document.createElement('span');s.className='tn-off-t';s.textContent=__TEXT__;
var b=document.createElement('button');b.type='button';b.className='tn-off-b';b.id='tn-off-retry';b.textContent='重试';
b.addEventListener('click',probe);bar.textContent='';bar.appendChild(s);bar.appendChild(b);return bar}
function show(){clearTimeout(graceT);graceT=null;if(shown)return;shown=true;mk();bar.hidden=false;bar.classList.add('on');schedule()}
function hide(){clearTimeout(timer);timer=null;clearTimeout(graceT);graceT=null;var had=shown||downAt>0;downAt=0;fails=0;
if(shown){shown=false;if(bar){bar.classList.remove('on');bar.hidden=true}}
if(had)emit('tn-online')}
function emit(name){try{window.dispatchEvent(new Event(name))}catch(e){var ev=document.createEvent('Event');ev.initEvent(name,false,false);window.dispatchEvent(ev)}}
function schedule(){clearTimeout(timer);if(!shown)return;timer=setTimeout(probe,GAP)}
function url(u){try{return new URL(u,location.href)}catch(e){return null}}
function watch(u){var x=url(u);return !!x&&x.origin===location.origin}
function ok(r){return !!(r&&r.ok)}
function noteFail(){
 if(!downAt)downAt=Date.now();fails++;
 if(fails>=LIMIT){
  var left=GRACE-(Date.now()-downAt);
  if(left<=0)show();
  else if(!graceT){graceT=setTimeout(function(){graceT=null;if(downAt&&fails>=LIMIT)probe()},Math.min(1000,left))}
 }
}
function failed(u,e){if(!watch(u))return;if(e&&e.name==='AbortError')return;noteFail()}
function answer(u,st){if(!watch(u))return;if(st>=500)noteFail();else{fails=0;downAt=0;clearTimeout(graceT);graceT=null}}
function probe(){if(busy)return;busy=true;var f=raw?raw(PROBE,{credentials:'same-origin',cache:'no-store'}):null;
if(!f){busy=false;return}
Promise.resolve(f).then(function(r){busy=false;if(ok(r)||r.status<500)hide();else if(downAt&&Date.now()-downAt>=GRACE)show();else if(downAt&&!graceT)graceT=setTimeout(function(){graceT=null;if(downAt)probe()},1000);else if(shown)schedule()})
.catch(function(){busy=false;if(downAt&&Date.now()-downAt>=GRACE)show();else if(downAt&&!graceT)graceT=setTimeout(function(){graceT=null;if(downAt)probe()},1000);else if(shown)schedule()})}
if(typeof raw==='function')window.fetch=function(input,init){
var u=input&&input.url?input.url:String(input),f=raw.call(this,input,init);
Promise.resolve(f).then(function(r){if(ok(r))hide();else answer(u,r.status)}).catch(function(e){failed(u,e)});
return f};
window.addEventListener('online',probe);
window.addEventListener('offline',show);
addEventListener('pageshow',function(){if(navigator.onLine===false)show()});
window.tnOfflineProbe=probe;
setInterval(function(){if(shown&&!busy)probe()},GAP+1000)
})()""" + '</script>'
JS = JS.replace("__PROBE__", repr(PROBE)).replace("__TEXT__", repr(TEXT))
