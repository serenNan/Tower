"""ui.py — 会话内全历史搜索悬浮轻搜条（方案 A：⌘F / 顶栏放大镜打开，命中高亮定位，折叠内容自动展开）。"""
from tower_app.features.web.core import mirror_icons as icons

SEARCH_SVG = icons.svg("search")
UP_SVG = icons.svg("chevron-up")
DOWN_SVG = icons.svg("chevron-down")
CLOSE_SVG = icons.svg("x")


def button():
    return (
        '<button type="button" class="pill ico cs-open-btn" id="csOpenBtn" '
        'aria-label="搜索本会话" title="搜索本会话（⌘F）">'
        + SEARCH_SVG
        + "</button>"
    )


CSS = r"""
@keyframes cs-in{from{opacity:0;transform:translate(-50%,-4px)}to{opacity:1;transform:translate(-50%,0)}}
.cs-bar[hidden]{display:none!important}
.cs-bar{
  position:absolute;top:54px;left:50%;transform:translateX(-50%);z-index:46;
  width:min(560px,calc(100% - 24px));
  background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:var(--r-md,12px);
  box-shadow:0 12px 32px rgba(0,0,0,.16),0 2px 8px rgba(0,0,0,.07);
  padding:7px 8px;font:400 var(--fz-s,13px)/1.4 var(--sans);
  animation:cs-in .16s cubic-bezier(.22,1,.36,1);
}
.cs-row{display:flex;align-items:center;gap:6px;flex-wrap:nowrap}
.cs-iw{
  flex:1;min-width:0;display:flex;align-items:center;gap:7px;height:32px;padding:0 9px;
  border-radius:var(--r-sm,8px);background:var(--sunk);border:1px solid transparent;
}
.cs-iw:focus-within{border-color:color-mix(in srgb,var(--acc) 55%,var(--line));background:var(--card)}
.cs-iw svg{width:14px;height:14px;flex:none;color:var(--faint);fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.cs-iw input{
  flex:1;min-width:0;border:0;outline:0;background:transparent;color:var(--fg);
  font:400 var(--fz-s,13px)/1.4 var(--sans);
}
.cs-iw input::placeholder{color:var(--faint)}
.cs-cnt{flex:none;font-size:var(--fz-xs,12px);color:var(--mute);font-variant-numeric:tabular-nums;white-space:nowrap}
.cs-cnt.zero{color:var(--old)}
.cs-fs{display:inline-flex;align-items:center;gap:2px;flex:none}
.cs-fb{
  height:26px;padding:0 8px;border:0;border-radius:6px;background:transparent;color:var(--mute);
  font:500 var(--fz-xs,12px)/1 var(--sans);cursor:pointer;white-space:nowrap;
}
.cs-fb:hover{color:var(--fg);background:var(--sunk)}
.cs-fb.on{background:var(--acc-soft,var(--sel));color:var(--acc)}
.cs-nav{display:inline-flex;align-items:center;gap:2px;flex:none}
.cs-ib{
  display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;padding:0;margin:0;
  border:0;border-radius:var(--r-sm,8px);background:transparent;color:var(--mute);cursor:pointer;flex:none;
}
.cs-ib:hover{background:var(--sel,var(--sunk));color:var(--fg)}
.cs-ib:disabled{opacity:.35;cursor:default}
.cs-ib:focus-visible,.cs-fb:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.cs-ib svg{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
mark.cs-hl{
  background:color-mix(in srgb,var(--wait,#eab308) 32%,transparent);color:inherit;
  padding:0 2px;border-radius:3px;
}
mark.cs-hl.cur{
  background:color-mix(in srgb,var(--wait,#eab308) 62%,transparent);color:var(--fg);
  box-shadow:0 0 0 1px color-mix(in srgb,var(--wait,#eab308) 85%,transparent);
}
.chat>.b.cs-focus{
  border-radius:var(--r,12px);
  box-shadow:0 0 0 2px color-mix(in srgb,var(--acc) 72%,transparent),0 0 12px color-mix(in srgb,var(--acc) 22%,transparent);
}
@media (prefers-reduced-motion:reduce){.cs-bar{animation:none!important}}
@media (max-width:640px){
  .cs-bar{width:calc(100% - 16px);padding:7px}
  .cs-row{flex-wrap:wrap}
  .cs-iw{flex:1 1 100%;height:38px}
  .cs-fs{margin-right:auto}
}
@media (max-width:899px),(pointer:coarse){
  .cs-ib{width:40px;height:40px;border-radius:10px}
  .cs-fb{height:40px;min-height:40px;padding:0 11px}
  .cs-iw input{font-size:16px}
}
"""

JS = (
    """
// ---- 会话内全历史搜索插件（方案 A：顶部居中悬浮轻搜条 + ⌘F + 自动拉历史/展开折叠项高亮定位） ----
(function(){
if(window.tnChatSearch)return;
var CS_IC_S='"""
    + SEARCH_SVG
    + """',CS_IC_U='"""
    + UP_SVG
    + """',CS_IC_D='"""
    + DOWN_SVG
    + """',CS_IC_X='"""
    + CLOSE_SVG
    + """';
var csBar=null,csInp=null,csCnt=null,csPrev=null,csNext=null,csRo=null;
var csScope="all",csQuery="",csHits=[],csTotal=0,csIdx=-1,csTrunc=false;
var csDebT=0,csCtrl=null,csSeq=0,csJumpSeq=0,csFocusEl=null,csFocusT=0;

function csTok(){
  if(typeof f!=="undefined"&&f&&f.dataset&&f.dataset.tok)return f.dataset.tok;
  if(typeof document!=="undefined"&&document.body&&document.body.dataset&&document.body.dataset.csrf)return document.body.dataset.csrf;
  return "";
}
function csCanUse(){
  var m=$("main");
  if(!m||m.inert)return false;
  return !!(csTok()&&!window.__shareInit&&typeof P==="string"&&P&&$("chat"));
}
function csHasTopOverlay(){
  if(typeof document==="undefined"||!document.querySelector)return false;
  return !!document.querySelector('dialog[open],#lb:not([hidden]),#cfm:not([hidden]),#icf:not([hidden]),.pdpop:not([hidden]),.pal:not([hidden]),.tn-vw-win:not([hidden]),.stg.open');
}
function csIsOpen(){return !!(csBar&&!csBar.hidden)}
function csClearMarks(){
  if(csFocusEl&&csFocusEl.classList)csFocusEl.classList.remove("cs-focus");
  csFocusEl=null;clearTimeout(csFocusT);csFocusT=0;
  var ch=$("chat");
  if(!ch||!ch.querySelectorAll)return;
  var ms=ch.querySelectorAll("mark.cs-hl");
  var parents=new Set();
  for(var i=0;i<ms.length;i++){
    var m=ms[i],p=m.parentNode;
    if(!p)continue;
    p.replaceChild(document.createTextNode(m.textContent||""),m);
    parents.add(p);
  }
  parents.forEach(function(p){try{p.normalize()}catch(e){}});
}
function csTokens(q){
  return String(q||"").trim().split(/\\s+/).filter(Boolean).map(function(s){return s.toLowerCase()});
}
function csFindBubble(id){
  var ch=$("chat");
  if(!ch||!id)return null;
  if(typeof CSS!=="undefined"&&CSS.escape){
    var hit=ch.querySelector('[data-id="'+CSS.escape(id)+'"]');
    if(hit)return hit;
  }
  var all=ch.querySelectorAll("[data-id]");
  for(var i=0;i<all.length;i++){if(all[i].dataset&&all[i].dataset.id===id)return all[i]}
  return null;
}
function csUnfoldForHit(el,toks){
  if(!el)return;
  var keepInp=(typeof document!=="undefined"&&csInp&&document.activeElement===csInp);
  // 1) 若在折叠的工具轮次里（同轮可夹 .ai/.thk/.agent，仅遇 .me/.done 才停），点击对应 .tool-summary 展开整轮
  if(el.classList&&(el.classList.contains("tool-hidden")||el.classList.contains("tool-closed"))){
    var btn=el.querySelector&&el.querySelector('.tool-summary[aria-expanded="false"]');
    if(!btn){
      var nx=el.nextElementSibling;
      while(nx&&!(nx.classList&&(nx.classList.contains("me")||nx.classList.contains("done")))){
        btn=nx.querySelector&&nx.querySelector('.tool-summary[aria-expanded="false"]');
        if(btn)break;
        nx=nx.nextElementSibling;
      }
    }
    if(!btn){
      var pv=el.previousElementSibling;
      while(pv&&!(pv.classList&&(pv.classList.contains("me")||pv.classList.contains("done")))){
        btn=pv.querySelector&&pv.querySelector('.tool-summary[aria-expanded="false"]');
        if(btn)break;
        pv=pv.previousElementSibling;
      }
    }
    if(btn&&typeof btn.click==="function")btn.click();
    if(keepInp&&csInp&&typeof csInp.focus==="function"){
      try{csInp.focus({preventScroll:true})}catch(e){csInp.focus()}
    }
  }
  // 2) 展开折叠工具组、命中的单条工具明细以及 .det 全文输出（pre.f）
  var grps=el.querySelectorAll?el.querySelectorAll(".grp:not(.open)"):[];
  for(var i=0;i<grps.length;i++)grps[i].classList.add("open");
  var items=el.querySelectorAll?el.querySelectorAll(".t"):[];
  for(var j=0;j<items.length;j++){
    var it=items[j],txt=String(it.textContent||"").toLowerCase();
    if(toks.some(function(tk){return txt.indexOf(tk)>=0})){
      if(it.classList)it.classList.add("open");
      var det=it.querySelector&&it.querySelector(".det");
      if(det&&det.classList&&!det.classList.contains("all")){
        var preF=det.querySelector("pre.f");
        if(preF){
          var fTxt=String(preF.textContent||"").toLowerCase();
          if(toks.some(function(tk){return fTxt.indexOf(tk)>=0})){
            det.classList.add("all");
            var allBtn=det.querySelector("[data-all]");
            if(allBtn)allBtn.textContent="收起";
          }
        }
      }
    }
  }
  // 3) 展开折叠的 <details>（如 peer 气泡 <details class="pmd">）
  var dets=el.querySelectorAll?el.querySelectorAll("details"):[];
  for(var d=0;d<dets.length;d++){
    var dt=dets[d],dTxt=String(dt.textContent||"").toLowerCase();
    if(!dt.open&&toks.some(function(tk){return dTxt.indexOf(tk)>=0}))dt.open=true;
  }
  // 4) 若是折叠的长消息气泡，展开全文
  if(el.classList&&!el.classList.contains("open")&&el.querySelector&&el.querySelector(".more")){
    el.classList.add("open");
    if(typeof more==="function"){try{more(el)}catch(e){}}
  }
}
function csHighlightIn(el,toks){
  if(!el||!toks.length||typeof document.createTreeWalker!=="function")return null;
  var skipTag={SCRIPT:1,STYLE:1,SVG:1,BUTTON:1,TEXTAREA:1,INPUT:1};
  var walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT,null);
  var nodes=[],nd;
  while((nd=walker.nextNode())){
    if(!nd.nodeValue||!nd.parentNode)continue;
    var p=nd.parentNode,bad=false;
    while(p&&p!==el){
      if(skipTag[p.tagName]||(p.classList&&(p.classList.contains("tool-summary")||p.classList.contains("cs-hl")))){bad=true;break}
      if(p.tagName==="PRE"&&p.classList&&p.parentNode&&p.parentNode.classList&&p.parentNode.classList.contains("det")){
        var isAll=p.parentNode.classList.contains("all");
        if((isAll&&p.classList.contains("s"))||(!isAll&&p.classList.contains("f"))){bad=true;break}
      }
      p=p.parentNode;
    }
    if(!bad)nodes.push(nd);
  }
  var firstMark=null,marks=0;
  for(var i=0;i<nodes.length&&marks<40;i++){
    var tn=nodes[i],raw=tn.nodeValue,low=raw.toLowerCase();
    var pos=0,frag=null;
    while(marks<40){
      var bestAt=-1,bestLen=0;
      for(var k=0;k<toks.length;k++){
        var at=low.indexOf(toks[k],pos);
        if(at>=0&&(bestAt<0||at<bestAt||(at===bestAt&&toks[k].length>bestLen))){bestAt=at;bestLen=toks[k].length}
      }
      if(bestAt<0)break;
      if(!frag)frag=document.createDocumentFragment();
      if(bestAt>pos)frag.appendChild(document.createTextNode(raw.slice(pos,bestAt)));
      var mk=document.createElement("mark");
      mk.className=firstMark?"cs-hl":"cs-hl cur";
      mk.textContent=raw.slice(bestAt,bestAt+bestLen);
      if(!firstMark)firstMark=mk;
      frag.appendChild(mk);
      marks++;
      pos=bestAt+bestLen;
    }
    if(frag){
      if(pos<raw.length)frag.appendChild(document.createTextNode(raw.slice(pos)));
      if(tn.parentNode)tn.parentNode.replaceChild(frag,tn);
    }
  }
  return firstMark;
}
function csUpdateCount(extra){
  if(!csCnt)return;
  if(extra){csCnt.textContent=extra;csCnt.classList.remove("zero");return}
  var q=csQuery.trim();
  if(!q){csCnt.textContent="";csCnt.classList.remove("zero")}
  else if(!csHits.length){csCnt.textContent="0 条";csCnt.classList.add("zero")}
  else{
    var tail=csTrunc?"（近 "+csHits.length+" / 共 "+csTotal+"）":"";
    csCnt.textContent=(csIdx+1)+" / "+csHits.length+tail;
    csCnt.classList.remove("zero");
  }
  if(csPrev)csPrev.disabled=!csHits.length;
  if(csNext)csNext.disabled=!csHits.length;
}
function csFocusHit(el){
  if(!el)return;
  var toks=csTokens(csQuery);
  csUnfoldForHit(el,toks);
  var mark=csHighlightIn(el,toks);
  if(csFocusEl&&csFocusEl.classList)csFocusEl.classList.remove("cs-focus");
  csFocusEl=el;
  if(el.classList)el.classList.add("cs-focus");
  clearTimeout(csFocusT);
  csFocusT=setTimeout(function(){if(csFocusEl&&csFocusEl.classList)csFocusEl.classList.remove("cs-focus")},1800);
  var target=mark||el;
  if(target&&typeof target.scrollIntoView==="function"){
    try{target.scrollIntoView({block:"center",behavior:"auto"})}catch(e){target.scrollIntoView()}
  }
  if(typeof stick!=="undefined")stick=false;
  if(typeof sync==="function")sync();
}
function csJump(idx){
  if(!csHits.length)return;
  csIdx=((idx%csHits.length)+csHits.length)%csHits.length;
  csUpdateCount();
  csClearMarks();
  var hit=csHits[csIdx],pane0=P,jseq=++csJumpSeq;
  var el=csFindBubble(hit.id);
  if(el){csFocusHit(el);return}
  if(typeof loadUntil==="function"){
    csUpdateCount("定位历史中…");
    var tries=0;
    (function tryLoad(){
      if(jseq!==csJumpSeq||P!==pane0||!csIsOpen())return;
      var curEl=csFindBubble(hit.id);
      if(curEl){csUpdateCount();csFocusHit(curEl);return}
      if(typeof loading!=="undefined"&&loading){
        if(tries++<50){setTimeout(tryLoad,80);return}
        csUpdateCount("未加载到该条");
        return;
      }
      loadUntil(hit.id,function(found){
        if(jseq!==csJumpSeq||P!==pane0||!csIsOpen())return;
        csUpdateCount();
        var node=found||csFindBubble(hit.id);
        if(node)csFocusHit(node);
        else csUpdateCount("未加载到该条");
      });
    })();
  }
}
function csRunQuery(){
  clearTimeout(csDebT);csDebT=0;
  if(!csCanUse())return;
  var q=csQuery.trim();
  if(csCtrl){try{csCtrl.abort()}catch(e){}csCtrl=null}
  csSeq++;
  if(!q){
    csHits=[];csTotal=0;csIdx=-1;csTrunc=false;
    csClearMarks();csUpdateCount();
    return;
  }
  var pane0=P,seq=csSeq;
  var ctrl=typeof AbortController==="function"?new AbortController():null;
  csCtrl=ctrl;
  csUpdateCount("搜索中…");
  fetch("/chat-search/query",{
    method:"POST",
    credentials:"same-origin",
    headers:{"Content-Type":"application/json","X-Board-Token":csTok()},
    signal:ctrl?ctrl.signal:undefined,
    body:JSON.stringify({pane:pane0,q:q,scope:csScope})
  }).then(function(r){
    return r.ok?r.json().catch(function(){return null}):null;
  }).then(function(d){
    if(seq!==csSeq||P!==pane0||!csIsOpen())return;
    csCtrl=null;
    if(!d||!d.ok){csHits=[];csTotal=0;csIdx=-1;csUpdateCount("搜索失败");return}
    csHits=Array.isArray(d.hits)?d.hits:[];
    csTotal=Number(d.total||csHits.length)||0;
    csTrunc=!!d.truncated;
    if(!csHits.length){csIdx=-1;csClearMarks();csUpdateCount();return}
    csJump(csHits.length-1);
  }).catch(function(err){
    if(seq!==csSeq||P!==pane0||!csIsOpen())return;
    csCtrl=null;
    if(!(err&&err.name==="AbortError"))csUpdateCount("搜索失败");
  });
}
function csPos(){
  if(!csBar||!csBar.parentNode)return;
  var host=csBar.parentNode,ch=$("chat");
  var hr=host.getBoundingClientRect();
  var hd=host.querySelector(".head");
  var top=hd?Math.max(52,Math.round(hd.getBoundingClientRect().bottom-hr.top+8)):54;
  var wl=document.querySelector(".tn-wl:not([hidden])");
  if(wl){
    var wr=wl.getBoundingClientRect();
    if(wr.height>0&&wr.bottom>hr.top&&wr.top<hr.top+140){
      top=Math.max(top,Math.round(wr.bottom-hr.top+8));
    }
  }
  csBar.style.top=top+"px";
  if(window.innerWidth<=899||!ch){csBar.style.left="";csBar.style.maxWidth="";return}
  var cr=ch.getBoundingClientRect();
  if(cr.width<=0){csBar.style.left="";csBar.style.maxWidth="";return}
  csBar.style.left=Math.round(cr.left-hr.left+cr.width/2)+"px";
  csBar.style.maxWidth=Math.max(280,Math.round(cr.width-24))+"px";
}
function csEnsureDom(){
  var host=$("main");
  if(!host)return null;
  var exist=host.querySelector("#csBar");
  if(exist){
    csBar=exist;csInp=exist.querySelector("#csInp");csCnt=exist.querySelector(".cs-cnt");
    csPrev=exist.querySelector("#csPrev");csNext=exist.querySelector("#csNext");
    return csBar;
  }
  var box=document.createElement("div");
  box.id="csBar";box.className="cs-bar";box.hidden=true;
  box.setAttribute("role","search");box.setAttribute("aria-label","搜索本会话");
  box.innerHTML='<div class="cs-row">'
    +'<div class="cs-iw">'+CS_IC_S
    +'<input type="text" id="csInp" placeholder="搜索本会话全部历史（⌘F）" autocomplete="off">'
    +'<span class="cs-cnt"></span></div>'
    +'<div class="cs-fs" role="group" aria-label="筛选角色">'
    +'<button type="button" class="cs-fb on" data-cs-sc="all">全部</button>'
    +'<button type="button" class="cs-fb" data-cs-sc="me">我说</button>'
    +'<button type="button" class="cs-fb" data-cs-sc="ai">回复</button>'
    +'</div>'
    +'<div class="cs-nav">'
    +'<button type="button" class="cs-ib" id="csPrev" aria-label="上一条（更早）" title="上一条（Shift+Enter）" disabled>'+CS_IC_U+'</button>'
    +'<button type="button" class="cs-ib" id="csNext" aria-label="下一条（更晚）" title="下一条（Enter）" disabled>'+CS_IC_D+'</button>'
    +'<button type="button" class="cs-ib" id="csClose" aria-label="关闭搜索" title="关闭（Esc）">'+CS_IC_X+'</button>'
    +'</div></div>';
  host.appendChild(box);
  csBar=box;csInp=box.querySelector("#csInp");csCnt=box.querySelector(".cs-cnt");
  csPrev=box.querySelector("#csPrev");csNext=box.querySelector("#csNext");

  csInp.addEventListener("input",function(){
    csQuery=csInp.value;
    clearTimeout(csDebT);
    csDebT=setTimeout(csRunQuery,160);
  });
  csInp.addEventListener("keydown",function(e){
    if(e.isComposing||e.keyCode===229)return;
    if(e.key==="Enter"){
      e.preventDefault();
      if(csDebT){clearTimeout(csDebT);csDebT=0;csRunQuery();return}
      if(csHits.length)csJump(csIdx+(e.shiftKey?-1:1));
    }else if(e.key==="Escape"){
      e.preventDefault();e.stopImmediatePropagation();csClose();
    }
  });
  box.querySelectorAll("[data-cs-sc]").forEach(function(b){
    b.addEventListener("click",function(){
      csScope=b.dataset.csSc||"all";
      box.querySelectorAll("[data-cs-sc]").forEach(function(x){x.classList.toggle("on",x===b)});
      csRunQuery();
    });
  });
  csPrev.addEventListener("click",function(){if(csHits.length)csJump(csIdx-1)});
  csNext.addEventListener("click",function(){if(csHits.length)csJump(csIdx+1)});
  box.querySelector("#csClose").addEventListener("click",csClose);
  return csBar;
}
function csOpen(){
  if(!csCanUse()||!csEnsureDom())return;
  csPos();
  csBar.hidden=false;
  var ob=$("csOpenBtn");if(ob)ob.classList.add("on");
  if(csInp){
    csInp.focus();
    try{csInp.select()}catch(e){}
  }
  if(csQuery.trim()&&!csHits.length)csRunQuery();
}
function csClose(){
  clearTimeout(csDebT);csDebT=0;
  csSeq++;csJumpSeq++;
  if(csCtrl){try{csCtrl.abort()}catch(e){}csCtrl=null}
  csClearMarks();
  if(csBar)csBar.hidden=true;
  var ob=$("csOpenBtn");if(ob)ob.classList.remove("on");
}
function csJumpTo(bid,q){
  if(!bid||!csCanUse()||!csEnsureDom())return;
  csPos();
  csBar.hidden=false;
  var ob=$("csOpenBtn");if(ob)ob.classList.add("on");
  csQuery=String(q||"").trim();
  if(csInp)csInp.value=csQuery;
  csHits=[{id:String(bid),role:"",time:"",folded:false}];
  csTotal=1;csTrunc=false;csIdx=-1;
  csJump(0);
}
function csConsumeUrlJump(){
  if(typeof location==="undefined"||!location.search)return;
  try{
    var sp=new URLSearchParams(location.search);
    var bid=sp.get("csid")||"",q=sp.get("csq")||"";
    if(!bid)return;
    sp.delete("csid");sp.delete("csq");
    var rest=sp.toString();
    if(typeof history!=="undefined"&&history.replaceState){
      history.replaceState(history.state,"",location.pathname+(rest?"?"+rest:"")+location.hash);
    }
    var pane0=typeof P==="string"?P:"";
    setTimeout(function(){if(typeof P==="string"&&P===pane0)csJumpTo(bid,q)},80);
  }catch(e){}
}
function csMount(){
  csClose();
  csQuery="";csHits=[];csTotal=0;csIdx=-1;csTrunc=false;csScope="all";
  if(csRo){try{csRo.disconnect()}catch(e){}csRo=null}
  if(!csCanUse())return;
  csEnsureDom();
  if(csInp)csInp.value="";
  csBar.querySelectorAll("[data-cs-sc]").forEach(function(x){x.classList.toggle("on",x.dataset.csSc==="all")});
  csUpdateCount();
  var ch=$("chat");
  if(ch&&typeof ResizeObserver==="function"){
    csRo=new ResizeObserver(function(){if(csIsOpen())csPos()});
    csRo.observe(ch);
  }
  var ob=$("csOpenBtn");
  if(ob&&!ob._csWired){
    ob._csWired=1;
    ob.addEventListener("click",function(){if(csIsOpen())csClose();else csOpen()});
  }
  if(!window._csEscWrap){
    window._csEscWrap=1;
    var prevEsc=window.tnEsc;
    window.tnEsc=function(e){
      if(e&&(e.isComposing||e.keyCode===229))return prevEsc?prevEsc(e):false;
      if(csIsOpen()){
        if(e&&e.preventDefault)e.preventDefault();
        if(e&&e.stopImmediatePropagation)e.stopImmediatePropagation();
        csClose();
        return true;
      }
      return prevEsc?prevEsc(e):false;
    };
  }
  if(!window._csWinKeys&&typeof window.addEventListener==="function"){
    window._csWinKeys=1;
    window.addEventListener("resize",function(){if(csIsOpen())csPos()});
    window.addEventListener("keydown",function(e){
      if(e.isComposing||e.keyCode===229)return;
      if((e.metaKey||e.ctrlKey)&&!e.altKey&&!e.shiftKey&&String(e.key||"").toLowerCase()==="f"){
        if(!csCanUse())return;
        e.preventDefault();e.stopImmediatePropagation();
        csOpen();
        return;
      }
      if(e.key==="Escape"&&csIsOpen()){
        var inBar=csBar&&csBar.contains&&e.target&&csBar.contains(e.target);
        if(!inBar&&csHasTopOverlay())return;
        e.preventDefault();e.stopImmediatePropagation();csClose();
      }
    },true);
  }
  csConsumeUrlJump();
}
if(typeof hooks!=="undefined"&&Array.isArray(hooks))hooks.push(function(){if(csIsOpen())csPos()});
mounts.push(csMount);
window.tnChatSearchJump=csJumpTo;
window.tnChatSearch={open:csOpen,close:csClose,pos:csPos,isOpen:csIsOpen,jumpTo:csJumpTo,hitCount:function(){return csHits.length}};
})();
"""
)
