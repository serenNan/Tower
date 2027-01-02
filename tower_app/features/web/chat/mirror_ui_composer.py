"""mirror_ui_composer.py — 双端统一 Alma 融合风格输入框：单张双层圆角卡片、整宽打字区、无框纯字下排工具栏（含卡片内模型/思考切换）、去双圆环、润色靠发送键、单色高对比发送钮、独立运行条。

通过更高特异性的 #say:not(.st-say-main) 覆写旧单行布局，不破坏历史单测字面断言、访客页与阅读模式，也不依赖任何插件存在。
"""

COMPOSER_CSS = """
/* ---- Alma 融合双端双层卡片输入框 ---- */
#say:not(.st-say-main){
  display:flex;flex-wrap:wrap;align-items:center;gap:6px 2px;
  margin:4px __COL__ 4px;padding:11px 12px 7px 14px;
  border:1px solid var(--line);border-radius:16px;background:var(--card);
  box-shadow:0 4px 20px color-mix(in srgb,var(--fg) 4%,transparent);
  transition:border-color .15s,box-shadow .15s;
}
#say:not(.st-say-main):focus-within{
  border-color:color-mix(in srgb,var(--fg) 22%,var(--line));
  box-shadow:0 6px 24px color-mix(in srgb,var(--fg) 6%,transparent);
}
#say:not(.st-say-main)::before{display:none}
#say:not(.st-say-main) .atts{
  order:-2;flex:0 0 100%;width:100%;margin:0 0 6px;padding:2px 2px 4px;box-sizing:border-box;
}
#say:not(.st-say-main) textarea{
  order:0;flex:0 0 100%;width:100%;min-width:0;min-height:24px;max-height:40vh;
  padding:0 2px 2px;margin:0;border:0;outline:0;background:transparent;
  color:var(--fg);font:var(--fz)/1.5 var(--sans);caret-shape:auto;
}
#say:not(.st-say-main) textarea::placeholder{color:var(--faint)}

/* 下排左端：+ 附件 + 卡片内思考/模型纯文字切换（全无框无底，悬停才显底） */
#say:not(.st-say-main) .plus{
  order:1;margin:0 0 0 -4px;width:30px;height:30px;border-radius:8px;
  border:0;background:transparent;color:var(--mute);
  transition:background-color .12s,color .12s;
}
#say:not(.st-say-main) .plus:hover{background:var(--sunk);color:var(--fg)}
#say:not(.st-say-main) .plus svg{width:17px;height:17px}

#say:not(.st-say-main) .cp-meta{
  order:1;display:inline-flex;align-items:center;gap:2px;min-width:0;
}
#say:not(.st-say-main) .cp-meta[hidden]{display:none}
#say:not(.st-say-main) .cp-btn{
  flex:none;width:auto;height:30px;margin:0;padding:0 8px;border:0;border-radius:8px;
  background:transparent;color:var(--mute);font:400 12.5px/1 var(--sans);
  display:inline-flex;align-items:center;gap:5px;white-space:nowrap;cursor:pointer;
  transition:background-color .12s,color .12s;
}
#say:not(.st-say-main) .cp-btn:hover{background:var(--sunk);color:var(--fg)}
#say:not(.st-say-main) .cp-btn[hidden]{display:none}
#say:not(.st-say-main) .cp-btn svg{width:15px;height:15px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
#say:not(.st-say-main) .cp-btn .cp-chev{width:12px;height:12px;opacity:.65}
#say:not(.st-say-main) .cp-btn.cp-model span{max-width:150px;overflow:hidden;text-overflow:ellipsis}

/* 弹性垫片：将左侧(+/思考/模型)与右侧(进度/上下文/撤销/润色/发送)自然推齐两端 */
#say:not(.st-say-main) .cp-sp{order:2;flex:1 1 0;min-width:4px}

/* 上下文：彻底去绿圆环与绿点，电脑端显示极轻叠层图标 + 百分比，手机端纯数字；保留弹卡与 /compact */
#say:not(.st-say-main) .ctxr{
  order:3;align-self:center;width:auto;height:30px;padding:0 8px;border-radius:8px;
  display:inline-flex;align-items:center;gap:4px;cursor:pointer;
  color:var(--faint);font:500 12px/1 var(--sans);font-variant-numeric:tabular-nums;
  transition:background-color .12s,color .12s;
}
#say:not(.st-say-main) .ctxr[hidden]{display:none}
#say:not(.st-say-main) .ctxr:hover,#say:not(.st-say-main) .ctxr.open{background:var(--sunk);color:var(--fg)}
#say:not(.st-say-main) .ctxr.mid{color:var(--wait)}
#say:not(.st-say-main) .ctxr.hi{color:var(--old)}
#say:not(.st-say-main) .ctxr>svg{display:none}
#say:not(.st-say-main) .ctxr .ctx-v{display:inline-flex;align-items:center;gap:5px;white-space:nowrap}
#say:not(.st-say-main) .ctxr .ctx-ic{
  width:14px;height:14px;flex:none;fill:none;stroke:currentColor;stroke-width:1.75;
  stroke-linecap:round;stroke-linejoin:round;transform:none;
}

/* 发送实心主按钮：Alma 单色高对比（深色白底黑箭头、浅色黑底白箭头；空输入淡灰圆） */
#say:not(.st-say-main) button[type=submit]{
  order:6;align-self:center;width:30px;height:30px;margin:0 0 0 4px;border-radius:50%;
  background:var(--fg);color:var(--bg);
}
#say:not(.st-say-main) button[type=submit]:disabled{background:var(--sunk);color:var(--faint);opacity:1}
#say:not(.st-say-main) button[type=submit] svg{width:15px;height:15px}

/* 卡片正上方独立运行条（AI 运行态才显示，右侧预留给进度预测） */
#act:not([hidden]){
  display:flex;align-items:center;gap:8px;
  margin:0 __COL__ 6px;padding:7px 12px;border:1px solid var(--line);border-radius:12px;
  background:var(--card);font-size:12.5px;
}
#act:not([hidden]) .ak{flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

/* 卡片正上方极轻单行元信息：左 git，右 5h/周额度（替代卡片下方两行厚底栏） */
.cp-top{
  display:flex;align-items:center;justify-content:space-between;gap:10px;
  margin:2px __COL__ 3px;padding:0 6px;font-size:11.5px;line-height:1.4;color:var(--faint);
}
.cp-top[hidden]{display:none}
.cp-top .cp-git{
  font-family:var(--mono);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1 1 auto;
}
.cp-top .cp-git .pj{color:var(--wait)}.cp-top .cp-git .gt{color:var(--faint)}
.cp-top .cp-git .br{color:var(--run)}.cp-top .cp-git .a{color:var(--add-fg)}.cp-top .cp-git .x{color:var(--del-fg)}
.cp-top .cp-top-r{display:inline-flex;align-items:center;gap:10px;flex:none;white-space:nowrap}
.cp-top .cp-quota{display:inline-flex;align-items:center;gap:8px;color:var(--faint)}
.cp-top .cp-quota b{color:var(--mute);font-weight:500}

/* 卡片外旧元信息行：上移到 #cp-top 后隐藏，让卡片优雅落底不再叠两行 */
#gitbar{margin:0 __COL__ 2px;padding:0 6px;font-size:11.5px;color:var(--faint)}
#modelbar{margin:2px __COL__ 0;padding:0 6px;font-size:11.5px;color:var(--faint);gap:10px;min-height:16px}
#modelbar[data-cp-lifted="1"] .mb-cell:nth-child(-n+2){display:none}
#modelbar[data-cp-moved="1"],#stbar[data-cp-moved="1"]{display:none!important}
#say:not(.st-say-main)[data-cp-top="1"]{margin-bottom:calc(10px + env(safe-area-inset-bottom))}
#modelbar .mb-btn{padding:1px 5px;border-radius:6px}
#modelbar .mb-btn:hover{background:var(--sunk);color:var(--fg)}
.stbar{font-size:11.5px;padding:0 6px}

/* 管家阅读模式兜底：避免 iframe load 时序晚挂 .st-say-main 导致卡片内控件露进 3 列网格 */
#say.st-say-main .cp-meta,#say.st-say-main .cp-sp{display:none!important}
.cp-top:has(+ #say.st-say-main){display:none!important}

/* ---- 手机端与触控设备（按钮 ≥40px，卡片内保留模型切换，纯数字上下文，键盘安全区） ---- */
body.kb:has(.own textarea:focus) #say:not(.st-say-main),body.kb:has(.own textarea:focus) .cp-top{display:none}
@media (max-width:899px),(pointer:coarse){
  :root{--col:10px}  /* 与下面输入框的左右外边距一致 */
  #say:not(.st-say-main){
    margin:4px 10px calc(10px + env(safe-area-inset-bottom));
    padding:10px 10px 6px 14px;border-radius:18px;gap:4px 2px;
  }
  html[data-tabs] body #say:not(.st-say-main){margin-bottom:2px}
  html[data-tabs] body #say:not(.st-say-main):not(:has(~:is(.stbar:not([data-cp-moved="1"]),.bgf,.sublist):not([hidden]))){
    margin-bottom:calc(10px + env(safe-area-inset-bottom));
  }
  html body.kb #say:not(.st-say-main),html[data-tabs] body.kb #say:not(.st-say-main),
  html[data-tabs] body.kb #say:not(.st-say-main):not(:has(~:is(.stbar:not([data-cp-moved="1"]),.bgf,.sublist):not([hidden]))){margin-bottom:8px}
  #say:not(.st-say-main) textarea{font-size:max(calc(16px*var(--ui,1)),var(--fz));min-height:26px;padding:0 2px 2px}
  #say:not(.st-say-main).multi textarea{max-height:calc(var(--composer-limit,40vh) - 47px)}
  #say:not(.st-say-main) .plus{width:40px;height:40px;border-radius:10px;margin-left:-4px}
  #say:not(.st-say-main) .plus svg{width:20px;height:20px}
  #say:not(.st-say-main) .cp-meta{flex:1 1 0;min-width:0;overflow:hidden}
  #say:not(.st-say-main) .cp-meta[hidden]~.cp-sp{display:block}
  #say:not(.st-say-main) .cp-btn{flex:0 1 auto;min-width:0;height:40px;padding:0 6px;border-radius:10px;font-size:12.5px;overflow:hidden}
  #say:not(.st-say-main) .cp-btn.cp-model span{min-width:0;max-width:96px;overflow:hidden;text-overflow:ellipsis}
  #say:not(.st-say-main) .cp-btn.cp-eff{flex:0 0 auto;padding:0 5px;gap:3px}
  #say:not(.st-say-main) .cp-btn.cp-eff .cp-chev{display:none}
  #say:not(.st-say-main) .cp-sp{display:none;flex:1 1 0;min-width:0}
  #say:not(.st-say-main) .ctxr{height:40px;padding:0 8px;border-radius:10px;font-size:12.5px}
  #say:not(.st-say-main) .ctxr .ctx-ic{display:none}
  #say:not(.st-say-main) button[type=submit]{width:40px;height:40px;margin-left:4px}
  #say:not(.st-say-main) button[type=submit] svg{width:18px;height:18px}
  #act:not([hidden]){margin:0 10px 6px}
  #gitbar{margin:0 10px 2px;padding:0 6px}
  .cp-top{margin:2px 12px 2px;padding:0 4px;gap:8px}
  .cp-top .cp-quota{display:none}
}
@media (pointer:coarse) and (min-width:601px) and (max-width:899px) and (orientation:landscape){
  body.kb #say:not(.st-say-main).multi textarea{max-height:calc(var(--composer-limit,40vh) - 60px)}
}
"""

COMPOSER_JS = r"""
// ---- 卡片内模型 / 思考无框纯文字切换（复用 mirror_ui_model 的 mmOpen / mmRt） ----
var cpSync=function(){};
(function(){
var EFF_SVG='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 18v-4M12 18v-8M18 18V6"/></svg>';
var CHEV_SVG='<svg class="cp-chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';
function cpEnsure(){
  var sf=$("say");if(!sf||sf.classList.contains("st-say-main"))return null;
  var atts=$("atts");if(atts&&atts.parentNode!==sf)sf.insertBefore(atts,sf.firstChild);
  var meta=sf.querySelector(".cp-meta");
  if(!meta){
    meta=document.createElement("div");meta.className="cp-meta";meta.hidden=true;
    meta.innerHTML='<button type="button" class="cp-btn cp-model" hidden title="切换模型"><span></span>'+CHEV_SVG+'</button>'
      +'<button type="button" class="cp-btn cp-eff" hidden title="切换思考档位">'+EFF_SVG+'<span></span>'+CHEV_SVG+'</button>';
    meta.addEventListener("click",function(e){
      var b=e.target.closest&&e.target.closest(".cp-btn");
      if(b&&typeof mmOpen==="function"&&typeof mmRt==="function"&&mmRt())mmOpen(b);
    });
    var plus=sf.querySelector(".plus");
    if(plus&&plus.nextSibling)sf.insertBefore(meta,plus.nextSibling);else sf.appendChild(meta);
  }
  if(!sf.querySelector(".cp-sp")){
    var sp=document.createElement("span");sp.className="cp-sp";sp.setAttribute("aria-hidden","true");
    sf.insertBefore(sp,meta.nextSibling);
  }
  return meta;
}
function cpTopEnsure(){
  var sf=$("say");if(!sf||sf.classList.contains("st-say-main")||window.__shareInit)return null;
  var top=$("cp-top");
  if(!top){
    top=document.createElement("div");top.className="cp-top";top.id="cp-top";top.hidden=true;
    top.innerHTML='<span class="cp-git"></span><span class="cp-top-r"><span class="cp-quota"></span></span>';
    sf.parentNode.insertBefore(top,sf);
    sf.setAttribute("data-cp-top","1");
  }
  return top;
}
function cpTopSync(){
  var top=cpTopEnsure();if(!top)return;
  var st=$("stbar"),mb=$("modelbar"),gEl=top.querySelector(".cp-git"),qEl=top.querySelector(".cp-quota");
  var hasGit=!!(st&&!st.hidden&&st.childNodes.length);
  if(hasGit){
    var gh=st.innerHTML;if(gEl._h!==gh){gEl._h=gh;gEl.innerHTML=gh}
    st.setAttribute("data-cp-moved","1");
  }else{
    if(gEl._h){gEl._h="";gEl.innerHTML=""}
    if(st)st.removeAttribute("data-cp-moved");
  }
  var qParts=[];
  if(mb){
    var cells=[].slice.call(mb.querySelectorAll(".mb-cell"),2);
    cells.forEach(function(c){var t=(c.textContent||"").trim();if(t&&t.indexOf("未知")<0)qParts.push(c.outerHTML)});
    mb.setAttribute("data-cp-moved","1");
  }
  var qh=qParts.join("");
  if(qEl._h!==qh){qEl._h=qh;qEl.innerHTML=qh}
  var hasQuota=qParts.length>0&&!(typeof innerWidth==="number"&&innerWidth<=899);
  if(typeof qplace==="function")qplace();  // 手机上提问导航住在这一行里：没有 git 也要露出来
  top.hidden=!(hasGit||hasQuota||top.querySelector(".qj"));
}
var cpObs=null;
function cpWatch(){
  if(cpObs)cpObs.disconnect();
  var st=$("stbar"),mb=$("modelbar");
  cpTopEnsure();
  if(typeof MutationObserver==="function"){
    cpObs=new MutationObserver(cpTopSync);
    if(st)cpObs.observe(st,{childList:true,subtree:true,attributes:true,attributeFilter:["hidden"]});
    if(mb)cpObs.observe(mb,{childList:true,subtree:true});
  }
  cpTopSync();
}
cpSync=function(sl,rg){
  var meta=cpEnsure();if(!meta)return;
  sl=sl||(typeof LAST==="object"&&LAST&&LAST.status_line)||{};
  rg=rg||(typeof LAST==="object"&&LAST&&LAST.ring)||{};
  var model=String(sl.model||rg.model||"").trim();
  var eff=String(sl.effort||rg.effort||"").trim();
  var eb=meta.querySelector(".cp-eff"),mb=meta.querySelector(".cp-model");
  var rt=sl.runtime,canSwitch=(typeof mmRt==="function"&&!!mmRt())||(!!rt&&typeof MMD==="object"&&!!MMD[rt]&&rt!=="idle"&&!(f&&f.dataset.codex==="1"));
  if(eff&&eff!=="未知"){eb.hidden=false;eb.querySelector("span").textContent=eff;eb.style.cursor=canSwitch?"pointer":"default"}else{eb.hidden=true}
  if(model&&model!=="未知"){mb.hidden=false;mb.querySelector("span").textContent=model;mb.style.cursor=canSwitch?"pointer":"default"}else{mb.hidden=true}
  var show=!(eb.hidden&&mb.hidden);
  meta.hidden=!show;
  var bar=$("modelbar");if(bar){if(show)bar.setAttribute("data-cp-lifted","1");else bar.removeAttribute("data-cp-lifted")}
  cpTopSync();
};
hooks.push(function(d){if("status_line" in d||"ring" in d||"session_git" in d)cpSync(d.status_line,d.ring)});
mounts.push(function(){
  var sl=null,rg=null,b=$("modelbar"),r=$("ctxr");
  try{if(b&&b.dataset.statusLine)sl=JSON.parse(b.dataset.statusLine)}catch(e){}
  try{if(r&&r.dataset.d)rg=JSON.parse(r.dataset.d)}catch(e){}
  cpWatch();
  cpSync(sl,rg);
});
})();
"""
