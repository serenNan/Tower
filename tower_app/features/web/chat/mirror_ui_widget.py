"""mirror_ui_widget.py — 聊天气泡内嵌交互卡片前端样式与桥接脚本：
- Alma 真机极简风格（极细边框、极简标题行、线条图标、自动随主题换色）
- 高度自适应（ResizeObserver -> postMessage）
- 页内大窗放大（带关闭按钮、点空白和 Esc 关闭）
- sendPrompt 回调桥（复用现有提交链路，无损保留草稿、附件与待发列表；访客只读页禁用）
"""

WIDGET_CSS = r"""
.twg{margin:.55em 0 .85em;border:1px solid var(--line);border-radius:12px;background:color-mix(in srgb,var(--card) 82%,transparent);overflow:hidden}
.twg-h{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:36px;padding:4px 8px 4px 12px;border-bottom:1px solid var(--line);background:transparent}
.twg.folded .twg-h{border-bottom:0}
.twg-t{font-size:12.5px;font-weight:600;color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.twg-acts{display:inline-flex;align-items:center;gap:2px;flex:none}
.twg-btn{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;padding:0;border:0;border-radius:7px;background:none;color:var(--mute);cursor:pointer;transition:background-color .12s,color .12s}
.twg-btn svg{width:15px;height:15px;stroke:currentColor;fill:none;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}
@media(hover:hover){.twg-btn:hover{background:color-mix(in srgb,var(--fg) 7%,transparent);color:var(--fg)}}
.twg-btn:active{background:color-mix(in srgb,var(--fg) 12%,transparent);color:var(--fg)}
.twg.folded .twg-fold svg{transform:rotate(-90deg)}
.twg-b{display:block;width:100%}
.twg.folded .twg-b{display:none}
.twg-fr{display:block;width:100%;height:140px;border:0;background:transparent}
.twg-ov{position:fixed;inset:0;z-index:960;display:flex;align-items:center;justify-content:center;padding:24px;background:rgba(15,23,42,.52);backdrop-filter:blur(3px)}
.twg-ov[hidden]{display:none}
.twg-dlg{display:flex;flex-direction:column;width:min(920px,96vw);height:min(84vh,780px);border:1px solid var(--line);border-radius:14px;background:var(--card);box-shadow:0 20px 50px rgba(0,0,0,.28);overflow:hidden}
.twg-dlg .twg-h{min-height:42px;padding:6px 10px 6px 16px}
.twg-dlg .twg-fr{flex:1;height:100%!important}
@media(max-width:600px),(pointer:coarse){
  .twg-btn{width:40px;height:40px}
  .twg-ov{padding:10px}
  .twg-dlg{width:100%;height:88vh}
}
"""

WIDGET_JS = r"""
if(!window.__tnWidget){window.__tnWidget=1;
var twgLast=0,twgOv=null;
function twgThemePayload(){
  var cs=getComputedStyle(document.documentElement);
  function g(k,fb){var v=(cs.getPropertyValue(k)||"").trim();return v||fb}
  var bg=g("--bg","#ffffff"),fg=g("--fg","#1a1a1a"),card=g("--card",bg),
      line=g("--line","#e2e8f0"),mute=g("--mute","#64748b"),
      acc=g("--acc",g("--you","#7299a0")),accFg=g("--acc-fg","#ffffff"),sunk=g("--sunk","#f1f5f9");
  var dark=false;
  var m=/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/.exec(bg);
  if(m){dark=(0.299*+m[1]+0.587*+m[2]+0.114*+m[3])<128}
  else if(bg.charAt(0)==="#"&&(bg.length===4||bg.length>=7)){
    var h=bg.length===4?(bg[1]+bg[1]+bg[2]+bg[2]+bg[3]+bg[3]):bg.slice(1,7);
    var r=parseInt(h.slice(0,2),16),gn=parseInt(h.slice(2,4),16),b=parseInt(h.slice(4,6),16);
    dark=(0.299*r+0.587*gn+0.114*b)<128;
  }else if(matchMedia&&matchMedia("(prefers-color-scheme:dark)").matches){dark=true}
  return {type:"twg-theme",dark:dark,vars:{
    "--background":"transparent","--foreground":fg,"--card":card,"--card-foreground":fg,
    "--primary":acc,"--primary-foreground":accFg,"--secondary":sunk,"--secondary-foreground":fg,
    "--muted":sunk,"--muted-foreground":mute,"--border":line,"--input":line,"--ring":acc,
    "--chart-1":"#e07a5f","--chart-2":"#3d9ea0","--chart-3":dark?"#61afef":"#2d5f6e",
    "--chart-4":"#d4a843","--chart-5":dark?"#98c379":"#c98a4f"
  }};
}
function twgSyncOne(fr){
  if(!fr||!fr.contentWindow)return;
  try{fr.contentWindow.postMessage(twgThemePayload(),"*")}catch(e){}
}
var TWGH={};  // 卡片 -> 上次量好的高度：再打开时先按它留好位置，内容回来不把下面的话往下推
mounts.push(function(){document.querySelectorAll(".twg[data-wid]").forEach(function(b){var fr=b.querySelector(".twg-fr"),h=TWGH[b.dataset.wid];if(fr&&h)fr.style.height=h})});
function twgSyncAll(){document.querySelectorAll(".twg-fr").forEach(twgSyncOne)}
function twgFindFrame(src,wid){
  var list=document.querySelectorAll('.twg[data-wid="'+wid+'"] .twg-fr, .twg-dlg[data-wid="'+wid+'"] .twg-fr');
  for(var i=0;i<list.length;i++){if(list[i].contentWindow===src)return list[i]}
  return null;
}
function twgSend(text){
  var now=Date.now();
  if(now-twgLast<1200)return;
  var msg=String(text||"").trim().slice(0,2000);
  if(!msg)return;
  if(typeof f==="undefined"||!f||typeof t==="undefined"||!t||f.dataset.canSend==="0"){
    if(typeof note!=="undefined"&&note)note.textContent=(f&&f.dataset.sendReason)||"当前页面不可发送";
    return;
  }
  if(typeof esBusy!=="undefined"&&esBusy){
    if(typeof note!=="undefined"&&note)note.textContent="正在确认打断，请稍后再点";
    return;
  }
  twgLast=now;
  var draft=t.value,files=typeof atts!=="undefined"?atts.slice():null,
      rest=typeof pdItems==="function"?pdItems().slice():null;
  if(typeof pdSet==="function")pdSet([]);
  if(files)atts.length=0;
  t.value=msg;
  if(typeof ready==="function")ready();
  f.requestSubmit();
  if(typeof pdSet==="function"&&rest)pdSet(rest);
  t.value=draft;
  if(files){atts.length=0;for(var i=0;i<files.length;i++)atts.push(files[i]);if(typeof cards==="function")cards()}
  if(typeof inFire==="function")inFire();else if(typeof ready==="function")ready();
}
window.addEventListener("message",function(e){
  var d=e.data;
  if(!d||typeof d.wid!=="string"||!/^[0-9a-f]{12}$/.test(d.wid))return;
  var fr=twgFindFrame(e.source,d.wid);
  if(!fr)return;
  if(d.type==="twg-ready"){twgSyncOne(fr);return}
  if(d.type==="twg-size"){
    if(fr.closest(".twg-dlg"))return;
    var h=Number(d.h);
    if(h>0)fr.style.height=TWGH[d.wid]=Math.max(48,Math.min(720,Math.ceil(h)+4))+"px";
    return;
  }
  if(d.type==="twg-esc"){twgCloseModal();return}
  if(d.type==="twg-prompt"){twgSend(d.text)}
});
function twgCloseModal(){if(twgOv){twgOv.hidden=true;twgOv.innerHTML=""}}
function twgOpenModal(box){
  var fr=box.querySelector(".twg-fr");if(!fr)return;
  if(!twgOv){
    twgOv=document.createElement("div");twgOv.className="twg-ov";twgOv.hidden=true;
    twgOv.addEventListener("click",function(e){if(e.target===twgOv)twgCloseModal()});
    document.body.appendChild(twgOv);
  }
  var title=box.dataset.title||"交互卡片",wid=box.dataset.wid||"";
  twgOv.innerHTML="";
  var dlg=document.createElement("div");dlg.className="twg-dlg";dlg.dataset.wid=wid;
  var h=document.createElement("div");h.className="twg-h";
  var sp=document.createElement("span");sp.className="twg-t";sp.textContent=title;
  var cb=document.createElement("button");cb.type="button";cb.className="twg-btn";cb.setAttribute("aria-label","关闭");cb.title="关闭";
  cb.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';
  cb.onclick=twgCloseModal;
  h.appendChild(sp);h.appendChild(cb);
  var nf=document.createElement("iframe");nf.className="twg-fr";nf.setAttribute("sandbox","allow-scripts");
  nf.setAttribute("referrerpolicy","no-referrer");nf.title=title;nf.src=fr.getAttribute("src")||"";
  dlg.appendChild(h);dlg.appendChild(nf);twgOv.appendChild(dlg);twgOv.hidden=false;cb.focus();
}
document.addEventListener("click",function(e){
  var fold=e.target.closest&&e.target.closest(".twg-fold");
  if(fold){var b=fold.closest(".twg");if(b)b.classList.toggle("folded");return}
  var exp=e.target.closest&&e.target.closest(".twg-exp");
  if(exp){var b2=exp.closest(".twg");if(b2)twgOpenModal(b2)}
});
window.addEventListener("keydown",function(e){if(e.key==="Escape"&&twgOv&&!twgOv.hidden){e.preventDefault();e.stopPropagation();e.stopImmediatePropagation();twgCloseModal()}},true);
if(typeof MutationObserver==="function"){
  new MutationObserver(twgSyncAll).observe(document.documentElement,{attributes:true,attributeFilter:["class","style","data-theme"]});
  if(document.head)new MutationObserver(twgSyncAll).observe(document.head,{childList:true});
}
if(typeof matchMedia==="function"){
  var mq=matchMedia("(prefers-color-scheme:dark)");
  if(mq.addEventListener)mq.addEventListener("change",twgSyncAll);
}
}
"""
