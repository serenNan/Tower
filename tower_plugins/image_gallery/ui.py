"""ui.py — 会话图片前端：顶栏按钮、居中浮窗（手机从底部升起）、看大图窗口里的「全部图片」「跳回原处」。"""
import json

from tower_app.features.web.core import mirror_icons as icons


def button():
    return ('<button type="button" class="pill ico ig-open" id="igOpenBtn" aria-label="会话图片" title="会话图片" '
            f'aria-haspopup="dialog" aria-expanded="false" hidden>{icons.svg("images")}'
            '<span class="ig-badge" id="igBadge" hidden>0</span></button>')


def menu_item():
    """电脑端顶栏放不下时，「···」菜单里的替身；放得下或手机上（另有大格子）不显示。"""
    return f'<button type="button" class="mi ig-mi">{icons.svg("images")}<span class="mt">会话图片</span></button>'


CSS = r"""
@keyframes ig-in{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
.ig-open{position:relative}
.ig-open[hidden]{display:none!important}
.menu .pop .ig-mi{display:none;align-items:center;gap:10px}
.ig-mi svg{width:18px;height:18px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
:where(html.desktop-toolbar) .head.ig-tight #igOpenBtn{display:none}
:where(html.desktop-toolbar) .head.ig-tight:has(#igOpenBtn:not([hidden])) .menu .pop .ig-mi{display:flex}
.ig-badge{
  position:absolute;top:1px;right:1px;min-width:15px;height:15px;padding:0 4px;border-radius:999px;
  background:var(--mute);color:var(--bg);font:700 10px/15px var(--sans);text-align:center;font-variant-numeric:tabular-nums;pointer-events:none;
}
.ig-badge[hidden]{display:none!important}
.ig-veil{position:fixed;inset:0;z-index:950;display:flex;align-items:center;justify-content:center;padding:24px;background:rgba(0,0,0,.42)}
.ig-veil[hidden]{display:none!important}
.ig-win{
  display:flex;flex-direction:column;width:min(760px,100%);max-height:min(760px,100%);overflow:hidden;
  border:1px solid var(--line);border-radius:var(--r-md,12px);background:var(--card);color:var(--fg);
  box-shadow:0 12px 32px rgba(0,0,0,.2);font:400 var(--fz-s,13px)/1.45 var(--sans);animation:ig-in .16s ease-out;
}
.ig-hd{flex:none;display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px 8px 8px 16px;border-bottom:1px solid var(--line)}
.ig-hd b{margin-right:auto;font-size:var(--fz-m,14px);white-space:nowrap}
.ig-hd b span{margin-left:6px;color:var(--mute);font-size:var(--fz-s,13px);font-weight:400}
.ig-seg{display:inline-flex;gap:2px;padding:3px;border-radius:var(--r-sm,8px);background:var(--sunk)}
.ig-seg button{height:28px;padding:0 11px;border:0;border-radius:6px;background:none;color:var(--mute);font:inherit;white-space:nowrap;cursor:pointer}
.ig-seg button:hover{color:var(--fg)}
.ig-seg button[aria-pressed="true"]{background:var(--card);color:var(--fg);font-weight:600;box-shadow:0 0 0 1px var(--line)}
.ig-x{display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;padding:0;border:0;border-radius:var(--r-sm,8px);background:none;color:var(--mute);cursor:pointer}
.ig-x:hover{background:var(--sunk);color:var(--fg)}
.ig-win svg{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.ig-body{flex:1;min-height:0;overflow-y:auto;padding:2px 16px 16px;overscroll-behavior:contain}
.ig-day{margin:14px 0 8px;color:var(--mute);font-size:var(--fz-xs,12px)}
.ig-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.ig-c{position:relative;aspect-ratio:4/3}
.ig-p{display:block;width:100%;height:100%;padding:0;overflow:hidden;border:1px solid var(--line);border-radius:var(--r-sm,8px);background:var(--sunk);color:var(--mute);font:inherit;cursor:zoom-in}
.ig-p img{display:block;width:100%;height:100%;object-fit:cover}
.ig-p:hover{border-color:var(--mute)}
.ig-c.gone .ig-p{cursor:default}
.ig-win button:focus-visible{outline:2px solid var(--fg);outline-offset:1px}
.ig-go{position:absolute;right:6px;bottom:6px;display:inline-flex;align-items:center;gap:4px;height:28px;padding:0 9px;border:0;border-radius:6px;background:rgba(20,20,22,.74);color:#fff;font:500 var(--fz-xs,12px)/1 var(--sans);cursor:pointer}
.ig-go:hover{background:rgba(20,20,22,.92)}
.ig-go svg{width:13px;height:13px}
.ig-tm{position:absolute;left:6px;top:6px;padding:2px 6px;border-radius:5px;background:rgba(20,20,22,.6);color:#fff;font-size:11px;line-height:1.4;pointer-events:none}
@media (hover:hover) and (pointer:fine){
  .ig-go,.ig-tm{opacity:0;transition:opacity .12s}
  .ig-c:hover :is(.ig-go,.ig-tm),.ig-c:focus-within :is(.ig-go,.ig-tm){opacity:1}
}
.ig-none{padding:48px 0;text-align:center;color:var(--mute)}
.ig-more{margin:16px 0 0;text-align:center;color:var(--mute);font-size:var(--fz-xs,12px)}
html body .chat>.b.ig-flash{border-radius:var(--r,12px);box-shadow:0 0 0 2px var(--fg)!important}
@media (max-width:600px),(pointer:coarse){
  .ig-seg button{height:40px;padding:0 14px}.ig-x{width:40px;height:40px}.ig-go{height:40px;padding:0 12px}
}
@media (max-width:600px){
  .ig-veil{padding:0;align-items:flex-end}
  .ig-win{width:100%;height:86%;max-height:none;border-width:1px 0 0;border-radius:16px 16px 0 0}
  .ig-seg{order:3;width:100%}.ig-seg button{flex:1;padding:0 4px}
  .ig-body{padding:2px 12px calc(16px + env(safe-area-inset-bottom))}
  .ig-grid{grid-template-columns:repeat(3,1fr);gap:6px}
  .ig-go,.ig-tm{display:none}
  .ig-hd{padding:8px 12px}.ig-hd .ig-x{margin-right:-8px}
}
:root:has(.ig-veil:not([hidden])) tower-voice{visibility:hidden}  /* 语音圆钮挂在页面最上层，会压住图片 */
@media (prefers-reduced-motion:reduce){.ig-win{animation:none}}
"""

JS = "\n// ---- 会话图片插件 ----\n(function(){\nif(window.tnImageGallery)return;\nvar IC=" + json.dumps(
    {k: icons.svg(v) for k, v in {"all": "images", "go": "corner-up-left", "x": "x"}.items()}) + r""";
var fails=0,items=[],partial=false,known={},who="all",veil=null,seq=0,jumpSeq=0,timer=0,flashT=0,sayT=0,flashed=null,overViewer=false,ro=null;
function tok(){
  if(typeof f!=="undefined"&&f&&f.dataset&&f.dataset.tok)return f.dataset.tok;
  return document.body&&document.body.dataset.csrf||"";
}
function usable(){var m=$("main");return !!(m&&!m.inert&&tok()&&!window.__shareInit&&typeof P==="string"&&P&&$("chat")&&$("igOpenBtn"))}
function key(u){try{var x=new URL(u,location.href);return x.pathname+x.search}catch(e){return String(u||"")}}
function find(cur){var k=key(cur&&cur.src);for(var i=0;i<items.length;i++)if(key(items[i].src)===k)return items[i];return null}
function isOpen(){return !!(veil&&!veil.hidden)}
function viewing(){var l=document.querySelector(".lb");return !!(l&&!l.hidden)}
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e}
function btn(cls,icon,text,label,run){
  var b=el("button",cls);b.type="button";b.innerHTML=icon||"";
  if(text)b.appendChild(el("span","",text));
  b.title=label;b.setAttribute("aria-label",label);b.addEventListener("click",run);return b;
}
function topbar(){
  var b=$("igOpenBtn"),n=$("igBadge");if(!b)return;
  b.hidden=!items.length;b.setAttribute("aria-expanded",isOpen()?"true":"false");
  if(n){n.textContent=items.length>99?"99+":String(items.length);n.hidden=!items.length}
  fit();
}
// 顶栏太挤、会话名快没地方了就收进「···」；收起后会多出一个按钮的宽，放回时把这份算进去，免得来回跳
function fit(){
  var b=$("igOpenBtn"),h=b&&b.closest(".head"),t=h&&h.querySelector(".hl");if(!t||b.hidden)return;
  var tight=h.classList.contains("ig-tight");
  h.classList.toggle("ig-tight",t.clientWidth-(tight?40:0)<200);
}
function day(t){
  var d=String(t||"").slice(0,5),now=new Date();
  function md(x){return ("0"+(x.getMonth()+1)).slice(-2)+"-"+("0"+x.getDate()).slice(-2)}
  if(!/^\d\d-\d\d$/.test(d))return "时间不详";
  if(d===md(now))return "今天";
  if(d===md(new Date(now.getFullYear(),now.getMonth(),now.getDate()-1)))return "昨天";
  return +d.slice(0,2)+" 月 "+ +d.slice(3)+" 日";
}
function cell(it,at,list){
  var c=el("div","ig-c"),img=el("img"),from=it.who==="me"?"我发的":"AI 给的",name=it.cap||from+"图片";
  var p=btn("ig-p","","","看大图："+name,function(){
    if(c.classList.contains("gone")||!window.tnViewer)return;
    window.tnViewer.open(list.map(function(x){return {src:x.src,alt:x.cap,cap:x.cap||(x.who==="me"?"我发的":"AI 给的")+" · "+x.t}}),at);
  });
  p.title=name;img.loading="lazy";img.decoding="async";img.alt=name;
  img.addEventListener("error",function(){c.classList.add("gone");p.textContent="图片已不在"});
  img.src=it.src+"?s=1";p.appendChild(img);c.appendChild(p);
  if(it.t)c.appendChild(el("span","ig-tm",it.t.slice(6)));
  c.appendChild(btn("ig-go",IC.go,"跳回原处","跳回原处",function(){jump(it.id)}));
  return c;
}
function paint(){
  if(!veil)return;
  var list=items.filter(function(x){return who==="all"||x.who===who}),body=veil.querySelector(".ig-body"),last="",grid=null;
  veil.querySelector(".ig-hd b span").textContent=list.length+" 张";
  veil.querySelectorAll(".ig-seg button").forEach(function(b){b.setAttribute("aria-pressed",b.dataset.who===who?"true":"false")});
  body.textContent="";
  list.forEach(function(it,i){
    var d=day(it.t);
    if(d!==last||!grid){last=d;body.appendChild(el("div","ig-day",d));grid=el("div","ig-grid");body.appendChild(grid)}
    grid.appendChild(cell(it,i,list));
  });
  if(!list.length)body.appendChild(el("div","ig-none",who==="me"?"你还没在这条会话里发过图":who==="ai"?"AI 还没给过图":"还没有图片"));
  else if(partial)body.appendChild(el("p","ig-more","这里只列较近的图片，更早的在对话里往上翻"));
}
function build(){
  if(veil&&veil.isConnected)return;
  veil=el("div","ig-veil");veil.hidden=true;
  var w=el("div","ig-win"),h=el("div","ig-hd"),b=el("b","","会话图片"),s=el("div","ig-seg");
  w.setAttribute("role","dialog");w.setAttribute("aria-modal","true");w.setAttribute("aria-label","会话图片");
  b.appendChild(el("span"));h.appendChild(b);
  [["all","全部"],["me","我发的"],["ai","AI 给的"]].forEach(function(o){
    var x=el("button","",o[1]);x.type="button";x.dataset.who=o[0];
    x.addEventListener("click",function(){who=o[0];paint();veil.querySelector(".ig-body").scrollTop=0});s.appendChild(x);
  });
  h.appendChild(s);h.appendChild(btn("ig-x",IC.x,"","关闭",close));
  w.appendChild(h);w.appendChild(el("div","ig-body"));veil.appendChild(w);
  // 大图还开着时点空白，只收大图，列表留着
  veil.addEventListener("mousedown",function(){overViewer=viewing()},true);
  veil.addEventListener("click",function(e){if(e.target===veil&&!overViewer)close();overViewer=false});
  document.body.appendChild(veil);
}
function open(){
  if(!usable()||!items.length)return;
  build();who="all";paint();veil.hidden=false;veil.querySelector(".ig-body").scrollTop=0;
  topbar();veil.querySelector(".ig-x").focus({preventScroll:true});load();
}
function close(){
  if(!isOpen())return;
  var back=veil.contains(document.activeElement);
  veil.hidden=true;topbar();
  if(back&&$("igOpenBtn"))$("igOpenBtn").focus({preventScroll:true});
}
function bubble(id){return $("chat")&&$("chat").querySelector('[data-id="'+CSS.escape(id)+'"]')}
function flash(n){
  n.querySelectorAll("details").forEach(function(d){d.open=true});
  if(flashed)flashed.classList.remove("ig-flash");
  flashed=n;n.classList.add("ig-flash");clearTimeout(flashT);
  flashT=setTimeout(function(){n.classList.remove("ig-flash")},1800);
  if(typeof stick!=="undefined")stick=false;
  (n.querySelector("a.shot")||n).scrollIntoView({block:"center",behavior:"auto"});
}
function say(text,keep){
  var s=$("saymsg");if(!s)return;
  s.textContent=text;clearTimeout(sayT);
  if(!keep)sayT=setTimeout(function(){if(s.textContent===text)s.textContent=""},3200);
}
function jump(id){
  if(window.tnViewer)window.tnViewer.close();
  close();
  var pane=P,mine=++jumpSeq,tries=0;
  (function go(){
    if(mine!==jumpSeq||P!==pane)return;
    var n=bubble(id);if(n)return flash(n);
    if(typeof loadUntil!=="function")return;
    if(typeof loading!=="undefined"&&loading){if(tries++<250)setTimeout(go,80);else say("还在加载旧消息，请稍后再点一次");return}
    var done=false;
    say("正在往前翻，找那条消息…",true);
    loadUntil(id,function(found){
      done=true;
      if(mine!==jumpSeq||P!==pane)return;
      var m=found||bubble(id);if(m){say("");return flash(m)}
      say("没找到那条消息，可能太早或已被撤回");
    });
    // 翻旧消息中途出错时不会回话，页面另有重试提示：这里只负责把「正在找」收掉
    (function wait(){if(done||mine!==jumpSeq)return;if(P===pane&&typeof loading!=="undefined"&&loading)setTimeout(wait,400);else say("")})();
  })();
}
function load(){
  if(!usable())return;
  var pane=P,mine=++seq;
  fetch("/image-gallery/list",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok()},body:JSON.stringify({pane:pane})})
  .then(function(r){return r.ok?r.json():null}).then(function(d){
    if(mine!==seq||P!==pane)return;
    if(!d||!d.ok)return again();
    fails=0;
    var same=JSON.stringify(items)===JSON.stringify(d.items);
    items=d.items;partial=!!d.partial;items.forEach(function(x){known[key(x.src)]=1});
    topbar();if(isOpen()&&!same)paint();
  }).catch(function(){if(mine===seq&&P===pane)again()});
}
function again(){if(++fails<=3){clearTimeout(timer);timer=setTimeout(load,8000*fails)}}
// 对话里冒出清单里没有的图才重新取，平时不发请求
function watch(){
  if(!usable())return;
  topbar();
  var fresh=false;
  $("chat").querySelectorAll("a.shot").forEach(function(a){var k=key(a.getAttribute("href"));if(!known[k]){known[k]=1;fresh=true}});
  if(fresh){clearTimeout(timer);timer=setTimeout(load,600)}
}
function mount(){
  if(isOpen())close();
  clearTimeout(timer);seq++;jumpSeq++;fails=0;items=[];known={};partial=false;
  topbar();if(!usable())return;
  var b=$("igOpenBtn");
  if(!b._ig){b._ig=1;b.addEventListener("click",function(){if(isOpen())close();else open()})}
  var mi=document.querySelector(".head .ig-mi"),head=b.closest(".head");
  if(mi&&!mi._ig){mi._ig=1;mi.addEventListener("click",function(){var m=mi.closest("details");if(m)m.open=false;open()})}
  if(ro)ro.disconnect();
  if(head&&typeof ResizeObserver==="function"){ro=new ResizeObserver(fit);ro.observe(head)}
  timer=setTimeout(load,1200);  // 让会话正文先出来
}
window.addEventListener("keydown",function(e){
  if(e.key!=="Escape"||e.isComposing||e.keyCode===229||!isOpen()||viewing()||document.querySelector("dialog[open],.pal:not([hidden])"))return;
  e.preventDefault();e.stopImmediatePropagation();close();
},true);
(window.tnViewerActs=window.tnViewerActs||[]).push(
  {icon:IC.all,label:"全部图片",show:function(){return usable()&&items.length>1&&!isOpen()},run:function(){window.tnViewer.close();open()}},
  {icon:IC.go,label:"跳回原处",show:function(cur){return usable()&&!!find(cur)},run:function(cur){var it=find(cur);if(it)jump(it.id)}});
hooks.push(watch);mounts.push(mount);
window.tnImageGallery={open:open,close:close,isOpen:isOpen,count:function(){return items.length}};
})();
"""
