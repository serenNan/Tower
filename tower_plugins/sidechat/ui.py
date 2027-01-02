"""ui.py — 旁聊插件前端界面（Scheme A · Alma 右侧分屏多标签、划词叠胶囊引用与一键带回主会话）。"""
from tower_app.features.web.core import mirror_icons as icons

ICON_SVG = icons.svg("message-circle-dashed")


def button():
    return (
        '<button type="button" class="pill ico sch-open-btn" id="schOpenBtn" '
        'aria-label="旁聊" title="旁聊（不污染主会话）" aria-expanded="false">'
        + ICON_SVG
        + "</button>"
    )


CSS = """.sch-panel[hidden]{display:none!important}
html:has(>body>.sch-panel:not([hidden]))>tower-voice{visibility:hidden}
.sch-panel{position:fixed;top:0;right:0;bottom:0;z-index:2147483050;width:min(400px,42vw);max-width:100vw;display:flex;flex-direction:column;background:var(--bg);color:var(--fg);border-left:1px solid var(--line);box-shadow:-10px 0 34px rgba(0,0,0,.18);font:var(--fz)/1.5 var(--sans)}
.sch-hd{flex:none;display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:48px;padding:0 10px 0 14px;border-bottom:1px solid var(--line);background:var(--sunk)}
.sch-hd-t{display:inline-flex;align-items:center;gap:7px;font-weight:600;font-size:var(--fz);min-width:0}
.sch-hd-t svg{width:17px;height:17px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.sch-hd-sub{font-size:11px;font-weight:500;color:var(--mute);white-space:nowrap}
.sch-hd-acts{display:inline-flex;align-items:center;gap:4px}
.sch-hbtn{display:inline-flex;align-items:center;justify-content:center;min-height:30px;padding:0 9px;border:1px solid transparent;border-radius:var(--r-sm);background:transparent;color:var(--mute);font:500 var(--fz-xs)/1 var(--sans);cursor:pointer;white-space:nowrap}
.sch-hbtn:hover{background:var(--sel);color:var(--fg)}
.sch-hbtn.sch-x{min-width:30px;padding:0;font-size:20px;line-height:1}
.sch-tabs-bar{flex:none;display:flex;align-items:center;gap:4px;padding:6px 8px;border-bottom:1px solid var(--line);background:color-mix(in srgb,var(--sunk) 55%,var(--bg));overflow-x:auto;scrollbar-width:none}
.sch-tabs-bar::-webkit-scrollbar{display:none}
.sch-tabs{display:flex;align-items:center;gap:4px;min-width:0}
.sch-tab{flex:none;display:inline-flex;align-items:center;gap:4px;min-height:28px;max-width:136px;padding:0 8px;border:1px solid transparent;border-radius:var(--r-sm);background:transparent;color:var(--mute);font:500 var(--fz-xs)/1 var(--sans);cursor:pointer}
.sch-tab:hover{background:var(--sel);color:var(--fg)}
.sch-tab[aria-selected=true]{background:var(--card);color:var(--fg);border-color:var(--line);font-weight:600}
.sch-tab-n{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sch-tab-x{border:0;background:none;color:var(--mute);padding:0 2px;font-size:13px;line-height:1;cursor:pointer;border-radius:4px}
.sch-tab-x:hover{background:var(--sel);color:var(--fg)}
.sch-tab-add{flex:none;display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border:1px dashed var(--line);border-radius:var(--r-sm);background:transparent;color:var(--mute);font-size:16px;cursor:pointer}
.sch-tab-add:hover{background:var(--sel);color:var(--fg)}
.sch-body{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;padding:12px;display:flex;flex-direction:column;gap:10px}
.sch-empty{margin:auto 0;text-align:center;color:var(--mute);font-size:var(--fz-s);padding:20px 12px;line-height:1.6}
.sch-empty b{display:block;color:var(--fg);margin-bottom:4px;font-size:var(--fz)}
.sch-msg{display:flex;flex-direction:column;gap:6px;max-width:100%;color:var(--fg)}
.sch-msg.me{align-self:flex-end;max-width:88%;padding:8px 12px;border-radius:12px;background:var(--fg);color:var(--bg);font-size:var(--fz-s);white-space:pre-wrap;overflow-wrap:anywhere}
.sch-msg.ai{align-self:stretch;padding:10px 12px;border-radius:12px;background:var(--card);color:var(--fg);border:1px solid var(--line);font-size:var(--fz-s)}
.sch-msg.err{border-color:var(--old);color:var(--old)}
.sch-msg-txt{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.58}
.sch-msg-cites{display:flex;flex-direction:column;gap:4px;margin-bottom:2px}
.sch-mc{padding:4px 8px;border-left:2px solid var(--line);border-radius:4px;background:color-mix(in srgb,var(--sunk) 70%,transparent);font-size:var(--fz-xs);color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sch-msg.me .sch-mc{border-left-color:color-mix(in srgb,var(--bg) 50%,transparent);background:color-mix(in srgb,var(--bg) 14%,transparent);color:inherit;opacity:.85}
.sch-msg-foot{display:flex;align-items:center;justify-content:space-between;gap:6px;padding-top:7px;border-top:1px solid var(--line)}
.sch-msg-meta{font-size:11px;color:var(--mute);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sch-msg-btns{display:inline-flex;align-items:center;gap:6px;flex:none}
.sch-abtn{display:inline-flex;align-items:center;gap:4px;min-height:26px;padding:0 9px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--sunk);color:var(--fg);font:500 var(--fz-xs)/1 var(--sans);cursor:pointer;white-space:nowrap}
.sch-abtn:hover{background:var(--sel)}
.sch-abtn.ok{border-color:var(--run);color:var(--run)}
.sch-cites{flex:none;display:flex;flex-wrap:wrap;gap:5px;padding:7px 10px 0;max-height:92px;overflow-y:auto}
.sch-cites:empty{display:none}
.sch-chip{display:inline-flex;align-items:center;gap:5px;max-width:100%;padding:3px 7px;border:1px solid var(--line);border-radius:7px;background:var(--sunk);color:var(--fg);font-size:var(--fz-xs)}
.sch-chip span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:250px}
.sch-chip button{border:0;background:none;color:var(--mute);cursor:pointer;padding:0 2px;font-size:14px;line-height:1}
.sch-chip button:hover{color:var(--fg)}
.sch-comp{flex:none;display:flex;flex-direction:column;gap:6px;padding:8px 10px 10px;border-top:1px solid var(--line);background:var(--card)}
.sch-row{display:flex;align-items:flex-end;gap:8px}
.sch-ta{flex:1;min-width:0;min-height:38px;max-height:120px;box-sizing:border-box;padding:8px 10px;border:1px solid var(--line);border-radius:10px;background:var(--sunk);color:var(--fg);font:var(--fz-s)/1.45 var(--sans);resize:none;outline:none}
.sch-ta:focus{border-color:var(--fg);background:var(--bg)}
.sch-send{flex:none;min-height:36px;padding:0 14px;border:0;border-radius:10px;background:var(--fg);color:var(--bg);font:600 var(--fz-s)/1 var(--sans);cursor:pointer;white-space:nowrap}
.sch-send:disabled{opacity:.5;cursor:wait}
.sch-foot{display:flex;align-items:center;justify-content:space-between;font-size:11px;color:var(--mute)}
.sch-qbtn{position:fixed;z-index:81;display:inline-flex;align-items:center;gap:5px;min-height:44px;padding:0 13px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--fg);box-shadow:var(--sh);font:600 14px/1 var(--sans);white-space:nowrap;cursor:pointer;user-select:none;-webkit-user-select:none;touch-action:manipulation}
.sch-qbtn:hover{background:var(--sel)}
.sch-qbtn[hidden]{display:none}
.sch-qbtn svg{width:15px;height:15px;flex:none;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.sch-open-btn[aria-expanded=true]{background:var(--sel)!important;color:var(--fg)!important}
@media (max-width:899px){
.sch-panel{top:auto;left:0;right:0;bottom:0;width:100%;height:min(78dvh,640px);border-left:0;border-top:1px solid var(--line);border-radius:16px 16px 0 0;box-shadow:0 -10px 32px rgba(0,0,0,.28);padding-bottom:env(safe-area-inset-bottom)}
.sch-hbtn,.sch-tab,.sch-tab-add,.sch-abtn,.sch-send{min-height:40px}
.sch-hbtn.sch-x{min-width:40px}
.sch-tab-add{width:40px}}"""

JS = r"""
// ---- 旁聊插件（SideChat）：右侧多标签只读追问 + 划词问旁聊 + 结论一键带回主会话 ----
(function(){
if(window.tnSideChat)return;
var SCH_IC='""" + ICON_SVG + r"""';
var schBox=null,schTabsEl=null,schBody=null,schCitesEl=null,schTa=null,schSendBtn=null,schStEl=null,schQBtn=null;
var schState={tabs:[],active:1,next:2},schPane="",schBusy=false,schCtrl=null,schSelText="",schEscWired=false,schQTimer=0;

function schKey(p){return "tn-sidechat:"+(p||"global")}
function schBlank(id){return {id:id,title:"新旁聊",cites:[],msgs:[]}}
function schLoad(p){
  schPane=p||"";
  var def={tabs:[schBlank(1)],active:1,next:2};
  try{
    var raw=JSON.parse(localStorage.getItem(schKey(schPane))||"null");
    if(raw&&Array.isArray(raw.tabs)&&raw.tabs.length){
      schState={tabs:raw.tabs.slice(0,6),active:raw.active||raw.tabs[0].id,next:raw.next||raw.tabs.length+1};
      return;
    }
  }catch(e){}
  schState=def;
}
function schSave(){
  try{localStorage.setItem(schKey(schPane),JSON.stringify(schState))}catch(e){}
}
function schCur(){
  for(var i=0;i<schState.tabs.length;i++)if(schState.tabs[i].id===schState.active)return schState.tabs[i];
  schState.active=schState.tabs[0].id;return schState.tabs[0];
}
function schIsOpen(){return !!(schBox&&!schBox.hidden)}
function schSyncBtn(){var b=$("schOpenBtn");if(b)b.setAttribute("aria-expanded",schIsOpen()?"true":"false")}
function schMk(){
  if(schBox)return;
  schBox=document.createElement("aside");
  schBox.className="sch-panel";
  schBox.hidden=true;
  schBox.setAttribute("role","dialog");
  schBox.setAttribute("aria-label","旁聊");
  schBox.innerHTML=
    '<div class="sch-hd"><span class="sch-hd-t">'+SCH_IC+'<span>旁聊</span><span class="sch-hd-sub">只读 · 不进主上下文</span></span>'+
    '<span class="sch-hd-acts"><button type="button" class="sch-hbtn" data-sch-act="clear">清空</button>'+
    '<button type="button" class="sch-hbtn sch-x" data-sch-act="close" aria-label="关闭旁聊">×</button></span></div>'+
    '<div class="sch-tabs-bar"><div class="sch-tabs" role="tablist" aria-label="旁聊标签"></div>'+
    '<button type="button" class="sch-tab-add" data-sch-act="new" aria-label="新建旁聊标签" title="新建旁聊标签">+</button></div>'+
    '<div class="sch-body" aria-live="polite"></div>'+
    '<div class="sch-cites"></div>'+
    '<div class="sch-comp"><div class="sch-row"><textarea class="sch-ta" rows="1" placeholder="顺手追问一句（不污染主会话）…"></textarea>'+
    '<button type="button" class="sch-send">问</button></div>'+
    '<div class="sch-foot"><span class="sch-st">自动附带主会话近期上下文</span><span>Enter 发送 · Esc 收起</span></div></div>';
  document.body.appendChild(schBox);
  schTabsEl=schBox.querySelector(".sch-tabs");
  schBody=schBox.querySelector(".sch-body");
  schCitesEl=schBox.querySelector(".sch-cites");
  schTa=schBox.querySelector(".sch-ta");
  schSendBtn=schBox.querySelector(".sch-send");
  schStEl=schBox.querySelector(".sch-st");
  schSendBtn.addEventListener("click",schSubmit);
  schTa.addEventListener("keydown",function(e){
    if(e.isComposing||e.keyCode===229)return;
    if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();schSubmit()}
  });
  schBox.addEventListener("click",function(e){
    var x=e.target&&e.target.closest?e.target.closest(".sch-tab-x"):null;
    if(x){e.stopPropagation();schCloseTab(+x.dataset.schTabx);return}
    var tb=e.target&&e.target.closest?e.target.closest(".sch-tab"):null;
    if(tb){schState.active=+tb.dataset.schTab;schSave();schPaint();return}
    var rc=e.target&&e.target.closest?e.target.closest("[data-sch-rmcite]"):null;
    if(rc){var tab=schCur();tab.cites.splice(+rc.dataset.schRmcite,1);schSave();schPaint();return}
    var br=e.target&&e.target.closest?e.target.closest("[data-sch-bring]"):null;
    if(br){schBring(+br.dataset.schBring,br);return}
    var cp=e.target&&e.target.closest?e.target.closest("[data-sch-copy]"):null;
    if(cp){schCopyMsg(+cp.dataset.schCopy,cp);return}
    var ac=e.target&&e.target.closest?e.target.closest("[data-sch-act]"):null;
    if(!ac)return;
    var a=ac.dataset.schAct;
    if(a==="close")schShut();
    else if(a==="new")schNewTab();
    else if(a==="clear"){var t0=schCur();t0.msgs=[];t0.cites=[];t0.title="新旁聊";schSave();schPaint()}
  });
}
function schPaint(){
  if(!schBox)return;
  var tab=schCur();
  schTabsEl.innerHTML="";
  schState.tabs.forEach(function(tb){
    var b=document.createElement("button");b.type="button";b.className="sch-tab";
    b.setAttribute("role","tab");b.setAttribute("aria-selected",tb.id===tab.id?"true":"false");
    b.dataset.schTab=String(tb.id);
    var nm=document.createElement("span");nm.className="sch-tab-n";nm.textContent=tb.title||"新旁聊";
    b.appendChild(nm);
    if(schState.tabs.length>1){
      var xx=document.createElement("span");xx.className="sch-tab-x";xx.dataset.schTabx=String(tb.id);xx.textContent="×";
      b.appendChild(xx);
    }
    schTabsEl.appendChild(b);
  });
  schBody.innerHTML="";
  if(!tab.msgs.length){
    var em=document.createElement("div");em.className="sch-empty";
    var eb=document.createElement("b");eb.textContent="随时在旁边追问";
    em.appendChild(eb);
    em.appendChild(document.createTextNode("自动参考当前主会话近期记录，不打断也不增加主上下文占用；在对话里划词还能点「问旁聊」直接引用。"));
    schBody.appendChild(em);
  }else{
    tab.msgs.forEach(function(m,idx){
      var d=document.createElement("div");d.className="sch-msg "+(m.role==="user"?"me":m.err?"ai err":"ai");
      if(m.cites&&m.cites.length){
        var cs=document.createElement("div");cs.className="sch-msg-cites";
        m.cites.forEach(function(ct){var ci=document.createElement("div");ci.className="sch-mc";ci.textContent="❝ "+ct;cs.appendChild(ci)});
        d.appendChild(cs);
      }
      var tx=document.createElement("div");tx.className="sch-msg-txt";tx.textContent=m.text;d.appendChild(tx);
      if(m.role==="assistant"&&!m.err){
        var ft=document.createElement("div");ft.className="sch-msg-foot";
        var mt=document.createElement("span");mt.className="sch-msg-meta";mt.textContent=m.model?("模型："+m.model):"只读回答";
        var bs=document.createElement("span");bs.className="sch-msg-btns";
        var b1=document.createElement("button");b1.type="button";b1.className="sch-abtn";b1.dataset.schCopy=String(idx);b1.textContent="复制";
        var b2=document.createElement("button");b2.type="button";b2.className="sch-abtn";b2.dataset.schBring=String(idx);b2.textContent="带回主会话";
        bs.appendChild(b1);bs.appendChild(b2);ft.appendChild(mt);ft.appendChild(bs);d.appendChild(ft);
      }
      schBody.appendChild(d);
    });
  }
  schBody.scrollTop=schBody.scrollHeight;
  schCitesEl.innerHTML="";
  tab.cites.forEach(function(ct,i){
    var ch=document.createElement("span");ch.className="sch-chip";
    var sp=document.createElement("span");sp.textContent="❝ "+ct;
    var rm=document.createElement("button");rm.type="button";rm.dataset.schRmcite=String(i);rm.setAttribute("aria-label","移除引用");rm.textContent="×";
    ch.appendChild(sp);ch.appendChild(rm);schCitesEl.appendChild(ch);
  });
  schSendBtn.disabled=schBusy;
  schSendBtn.textContent=schBusy?"思考中…":"问";
}
function schFlash(btn,txt){if(!btn)return;var o=btn.textContent;btn.classList.add("ok");btn.textContent=txt;setTimeout(function(){btn.classList.remove("ok");btn.textContent=o},1400)}
function schCopyMsg(idx,btn){var m=schCur().msgs[idx];if(!m||typeof tnCopy!=="function")return;tnCopy(m.text).then(function(){schFlash(btn,"✓ 已复制")},function(){})}
function schBring(idx,btn){
  var m=schCur().msgs[idx],ta=$("txt");if(!m||!ta)return;
  var add="【旁聊结论】\n"+m.text;
  ta.value=ta.value?(ta.value.replace(/\s+$/,"")+"\n\n"+add):add;
  if(ta.dispatchEvent)ta.dispatchEvent(new Event("input",{bubbles:true}));
  schFlash(btn,"✓ 已带回");
  if(ta.focus)ta.focus();
}
function schNewTab(){
  if(schState.tabs.length>=6){if(schStEl)schStEl.textContent="最多同时开 6 个旁聊标签";return}
  var id=schState.next++;schState.tabs.push(schBlank(id));schState.active=id;schSave();schPaint();
  if(schTa)schTa.focus();
}
function schCloseTab(id){
  if(schState.tabs.length<=1)return;
  schState.tabs=schState.tabs.filter(function(t){return t.id!==id});
  if(schState.active===id)schState.active=schState.tabs[0].id;
  schSave();schPaint();
}
function schAddCite(text){
  var s=String(text||"").replace(/\r\n?/g,"\n").trim().slice(0,1500);
  if(!s)return;
  schMk();
  var tab=schCur();
  if(tab.cites.indexOf(s)<0&&tab.cites.length<6){tab.cites.push(s);schSave()}
  schPaint();
}
function schOpen(cite){
  schMk();
  if(schPane!==(typeof P==="string"?P:""))schLoad(typeof P==="string"?P:"");
  schBox.hidden=false;schSyncBtn();
  if(cite)schAddCite(cite);else schPaint();
  if(schTa)schTa.focus();
}
function schShut(){
  if(!schIsOpen())return;
  if(schCtrl){try{schCtrl.abort()}catch(e){}schCtrl=null;schBusy=false}
  schBox.hidden=true;schSyncBtn();
}
function schEscHandle(e){
  if(schIsOpen()&&e.key==="Escape"&&!e.isComposing&&e.keyCode!==229){
    if(e.preventDefault)e.preventDefault();
    if(e.stopImmediatePropagation)e.stopImmediatePropagation();
    schShut();return true;
  }
  return false;
}
function schWireEsc(){
  if(schEscWired)return;schEscWired=true;
  var prev=window.tnEsc;
  window.tnEsc=function(e){return schEscHandle(e)||(prev?prev(e):false)};
}
function schSubmit(){
  if(schBusy||!schTa)return;
  var q=schTa.value.trim();if(!q)return;
  var sf=$("say"),tok=sf&&sf.dataset?sf.dataset.tok:"";
  var tab=schCur(),cites=tab.cites.slice(),hist=tab.msgs.filter(function(m){return !m.err}).slice(-10).map(function(m){return{role:m.role,text:m.text}});
  if(!tab.msgs.length)tab.title=q.slice(0,10);
  tab.msgs.push({role:"user",text:q,cites:cites});
  tab.cites=[];
  schTa.value="";schBusy=true;
  if(schStEl)schStEl.textContent="正在参考主会话上下文思考…";
  schSave();schPaint();
  var p0=schPane,tid=tab.id;
  if(schCtrl)try{schCtrl.abort()}catch(e){}
  var ctrl=typeof AbortController==="function"?new AbortController():null;
  schCtrl=ctrl;
  fetch("/sidechat/ask",{method:"POST",credentials:"same-origin",signal:ctrl?ctrl.signal:undefined,
    headers:{"Content-Type":"application/json","X-Board-Token":tok},
    body:JSON.stringify({pane:p0,question:q,cites:cites,history:hist})
  }).then(function(r){return r.json().catch(function(){return{ok:false,error:"返回解析失败（"+r.status+"）"}})}).then(function(d){
    if(schPane!==p0||schCtrl!==ctrl)return;
    schBusy=false;schCtrl=null;
    var target=schState.tabs.filter(function(x){return x.id===tid})[0]||schCur();
    if(d&&d.ok){
      target.msgs.push({role:"assistant",text:d.answer||"",model:d.model||""});
      if(target.msgs.length>24)target.msgs=target.msgs.slice(-24);
      if(schStEl)schStEl.textContent=d.used_context?"已结合主会话上下文回答":"已回答（主会话暂无历史）";
    }else{
      target.msgs.push({role:"assistant",text:(d&&d.error)||"旁聊请求失败",err:true});
      if(schStEl)schStEl.textContent="请求失败，可重试";
    }
    schSave();schPaint();
  }).catch(function(err){
    if(schPane!==p0||schCtrl!==ctrl)return;
    schBusy=false;schCtrl=null;
    if(err&&err.name==="AbortError")return;
    var target=schState.tabs.filter(function(x){return x.id===tid})[0]||schCur();
    target.msgs.push({role:"assistant",text:"旁聊请求中断，请稍后重试",err:true});
    if(schStEl)schStEl.textContent="网络异常";
    schSave();schPaint();
  });
}
// 伴随 Tower 划词「❝ 引用」按钮，在旁边放一个「问旁聊」按钮（避开讲解页批注 .tnannot）
function schHideQ(){clearTimeout(schQTimer);schQTimer=0;if(schQBtn)schQBtn.hidden=true;schSelText=""}
function schUseQ(e){
  if(e&&e.preventDefault)e.preventDefault();
  var pick=schSelText,qb=document.querySelector(".tnquote:not(.tnannot)");
  schHideQ();
  if(window.getSelection)try{window.getSelection().removeAllRanges()}catch(ex){}
  if(qb)qb.hidden=true;
  if(pick)schOpen(pick);
}
function schSyncQ(){
  var qb=document.querySelector(".tnquote:not(.tnannot)"),sf=$("say");
  if(!qb||qb.hidden||!sf||!sf.dataset||!sf.dataset.tok){schHideQ();return}
  var sel=window.getSelection?window.getSelection():null;
  var txt=sel&&!sel.isCollapsed?String(sel.toString()||"").trim():"";
  if(!txt){schHideQ();return}
  scQPos(qb,txt);
}
function scQPos(qb,txt){
  schSelText=txt;
  if(!schQBtn){
    schQBtn=document.createElement("button");schQBtn.type="button";schQBtn.className="sch-qbtn";schQBtn.hidden=true;
    schQBtn.innerHTML=SCH_IC+"<span>问旁聊</span>";
    schQBtn.addEventListener("mousedown",function(e){e.preventDefault()});
    schQBtn.addEventListener("pointerdown",function(e){e.preventDefault()});
    schQBtn.addEventListener("touchend",schUseQ,{passive:false});
    schQBtn.addEventListener("click",schUseQ);
    document.body.appendChild(schQBtn);
  }
  var r=qb.getBoundingClientRect();
  if(!r.width&&!r.height){schHideQ();return}
  schQBtn.hidden=false;
  var w=schQBtn.offsetWidth||96,x=r.right+8;
  if(x+w>window.innerWidth-8)x=Math.max(8,r.left-w-8);
  schQBtn.style.left=x+"px";schQBtn.style.top=r.top+"px";
}
function schQueueQ(ms){clearTimeout(schQTimer);schQTimer=setTimeout(schSyncQ,ms)}
document.addEventListener("click",function(e){
  var b=e.target&&e.target.closest?e.target.closest("#schOpenBtn"):null;
  if(!b)return;
  if(schIsOpen())schShut();else schOpen();
});
document.addEventListener("selectionchange",function(){schQueueQ(150)});
document.addEventListener("pointerdown",function(e){if(schQBtn&&e.target!==schQBtn&&!(e.target.closest&&e.target.closest(".sch-qbtn")))schQueueQ(30)});
document.addEventListener("scroll",function(){if(schQBtn&&!schQBtn.hidden)schSyncQ()},true);
if(typeof window.addEventListener==="function"){
  window.addEventListener("resize",function(){if(schQBtn&&!schQBtn.hidden)schSyncQ()});
  window.addEventListener("keydown",schEscHandle,true);
}
if(window.visualViewport){
  window.visualViewport.addEventListener("resize",function(){if(schQBtn&&!schQBtn.hidden)schSyncQ()});
  window.visualViewport.addEventListener("scroll",function(){if(schQBtn&&!schQBtn.hidden)schSyncQ()});
}
if(typeof hooks!=="undefined"&&hooks.push)hooks.push(schHideQ);
if(typeof mounts!=="undefined"&&mounts.push){
  mounts.push(function(){
    schWireEsc();
    schHideQ();
    if(schCtrl){try{schCtrl.abort()}catch(e){}schCtrl=null;schBusy=false}
    schLoad(typeof P==="string"?P:"");
    schSyncBtn();
    if(schIsOpen())schPaint();
  });
}
window.tnSideChat={open:schOpen,close:schShut,addCite:schAddCite,newTab:schNewTab,isOpen:schIsOpen};
})();
"""
