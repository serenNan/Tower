"""mirror_ui_git_explain.py — 改动面板「人话解读」前端卡片：一键把红绿 diff 翻译成业务规则变化与隐患，
点任意一条直接带进引用框/输入框追问 AI。所有选择器带 .tg- 前缀、颜色全用公共主题变量。"""

EXPLAIN_CSS = r"""
.tg-exp-btn{display:inline-flex;align-items:center;gap:4px;min-height:30px;padding:0 7px;border:1px solid var(--line);border-radius:8px;background:color-mix(in srgb,var(--fg) 4%,var(--card));color:var(--fg);font-size:var(--fz-xs);font-weight:500;cursor:pointer;white-space:nowrap}
.tg-exp-btn:hover{background:color-mix(in srgb,var(--fg) 9%,var(--card))}
.tg-exp-btn.is-on{border-color:color-mix(in srgb,var(--acc) 45%,var(--line));background:color-mix(in srgb,var(--acc) 10%,var(--card));color:var(--acc)}
.tg-exp-btn svg{flex:none;width:13px;height:13px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.tg-exp{margin:8px 0 10px;padding:10px 12px;border:1px solid var(--line);border-radius:12px;background:color-mix(in srgb,var(--fg) 2.5%,var(--card));font-size:var(--fz-xs);line-height:1.5;color:var(--fg)}
.tg-exp-hd{display:flex;align-items:center;gap:6px;margin-bottom:6px}
.tg-exp-hd b{flex:1;min-width:0;font-size:var(--fz-s);font-weight:600;overflow-wrap:anywhere}
.tg-exp-hd .tg-btn{flex:none;min-height:30px;padding:0 8px}
.tg-exp-sec{margin-top:8px;padding-top:7px;border-top:1px solid color-mix(in srgb,var(--line) 70%,transparent)}
.tg-exp-cap{margin-bottom:5px;color:var(--mute);font-size:var(--fz-xs);font-weight:600}
.tg-exp-item{display:flex;align-items:flex-start;gap:8px;width:100%;padding:6px 7px;margin:2px 0;border:0;border-radius:8px;background:transparent;color:inherit;text-align:left;cursor:pointer;transition:background .12s}
.tg-exp-item:hover{background:color-mix(in srgb,var(--fg) 5.5%,transparent)}
.tg-exp-item:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.tg-exp-num{flex:none;min-width:16px;color:var(--mute);font-weight:600;font-variant-numeric:tabular-nums}
.tg-exp-dot{flex:none;width:7px;height:7px;margin-top:5px;border-radius:50%;background:var(--wait)}
.tg-exp-dot.info{background:var(--done)}
.tg-exp-body{flex:1;min-width:0;overflow-wrap:anywhere}
.tg-exp-body strong{display:block;font-weight:600;color:var(--fg)}
.tg-exp-ba{margin-top:2px;color:var(--mute)}
.tg-exp-ba em{font-style:normal;color:var(--fg)}
.tg-exp-ask{flex:none;align-self:center;padding:2px 6px;border-radius:6px;background:color-mix(in srgb,var(--acc) 10%,transparent);color:var(--acc);font-size:11px;font-weight:500;opacity:.75}
.tg-exp-item:hover .tg-exp-ask{opacity:1}
.tg-exp-foot{margin-top:6px;color:var(--mute);font-size:11px}
.tg-exp-err{color:var(--old);margin:4px 0}
@media (max-width:899px),(pointer:coarse){.tg-exp-btn,.tg-exp-hd .tg-btn{min-height:40px;padding:0 12px}.tg-exp-item{min-height:40px;padding:8px}}
"""

EXPLAIN_JS = r"""
var TG_EXP={open:false,busy:false,key:"",sha:"",seq:0,data:null,err:""};
var TG_EXP_IC='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l1.9 4.7L19 9.5l-4.2 3.1 1.4 5L12 14.8 7.8 17.6l1.4-5L5 9.5l5.1-1.8z"/></svg>';
function tgExpScopeKey(sha){return (P||"")+"|"+(TG.wtv||"")+"|"+(sha||"worktree")}
function tgExpReset(){TG_EXP={open:false,busy:false,key:"",sha:"",seq:TG_EXP.seq+1,data:null,err:""}}
function tgExpBtnHtml(act,sha){
  var active=TG_EXP.open&&TG_EXP.sha===(sha||"");
  return '<button type="button" class="tg-exp-btn'+(active?" is-on":"")+'" data-tgact="'+act+'" title="把代码改动翻译成业务大白话与隐患清单">'+TG_EXP_IC+'<span>人话解读</span></button>';
}
function tgExpFetch(sha,force){
  var targetSha=sha||"",key=tgExpScopeKey(targetSha),sameKey=TG_EXP.key===key;
  if(!force&&TG_EXP.open&&sameKey){
    if(TG_EXP.busy)return;
    TG_EXP.open=false;tgExpRepaint(targetSha);return;
  }
  if(!sameKey){TG_EXP.data=null;TG_EXP.err=""}
  TG_EXP.open=true;TG_EXP.sha=targetSha;TG_EXP.key=key;
  if(!force&&sameKey&&TG_EXP.data&&!TG_EXP.err){tgExpRepaint(targetSha);return}
  if(!force&&sameKey&&TG_EXP.busy){tgExpRepaint(targetSha);return}
  var reqSeq=++TG_EXP.seq;
  TG_EXP.busy=true;TG_EXP.err="";if(force)TG_EXP.data=null;
  tgExpRepaint(targetSha);
  var q="/git-explain?pane="+encodeURIComponent(P)+(TG.wtv?"&wt="+encodeURIComponent(TG.wtv):"")+(targetSha?"&sha="+encodeURIComponent(targetSha):"")+(force?"&force=1":"");
  fetch(q,{credentials:"same-origin"}).then(function(r){return r.json().catch(function(){return{ok:false,error:"返回格式异常"}})}).then(function(d){
    if(TG_EXP.key!==key||TG_EXP.seq!==reqSeq)return;
    TG_EXP.busy=false;
    if(!d||!d.ok){TG_EXP.err=(d&&d.error)||"解读失败，请重试";TG_EXP.data=null}
    else{TG_EXP.data=d;TG_EXP.err=""}
    tgExpRepaint(targetSha);
  }).catch(function(){
    if(TG_EXP.key!==key||TG_EXP.seq!==reqSeq)return;
    TG_EXP.busy=false;TG_EXP.err="网络或服务暂不可用，请重试";TG_EXP.data=null;
    tgExpRepaint(targetSha);
  });
}
function tgExpRepaint(sha){if(sha)tgWorkRender();else tgPaint()}
function tgExpCardHtml(sha){
  var targetSha=sha||"";
  if(!TG_EXP.open||TG_EXP.sha!==targetSha||TG_EXP.key!==tgExpScopeKey(targetSha))return "";
  var reAct=targetSha?"explain-commit-re":"explain-re";
  var h='<div class="tg-exp" role="region" aria-label="人话版改动解读">';
  h+='<div class="tg-exp-hd"><b>'+(TG_EXP.busy?"正在用人话解读本次改动…":esc((TG_EXP.data&&TG_EXP.data.summary)||"本次改动解读"))+'</b>';
  if(!TG_EXP.busy)h+='<button type="button" class="tg-btn" data-tgact="'+reAct+'" title="重新解读">重解</button>';
  h+='<button type="button" class="tg-btn" data-tgact="explain-close" aria-label="收起解读">收起</button></div>';
  if(TG_EXP.busy){return h+'<div class="tg-em">正在提炼业务规则变化与边界隐患…</div></div>'}
  if(TG_EXP.err){return h+'<div class="tg-exp-err">'+esc(TG_EXP.err)+'</div></div>'}
  var d=TG_EXP.data;if(!d)return "";
  if(d.empty){return h+'<div class="tg-exp-foot">当前工作区没有可解读的未提交改动。</div></div>'}
  var chgs=d.changes||[],risks=d.risks||[];
  if(chgs.length){
    h+='<div class="tg-exp-sec"><div class="tg-exp-cap">规则怎么变了（点任意一条追问）</div>';
    chgs.forEach(function(c,i){
      var ba=(c.before?"原来："+c.before+" → ":"")+(c.after?"现在："+c.after:"");
      var q="关于改动「"+c.title+"」"+(ba?"（"+ba+"）":"");
      h+='<button type="button" class="tg-exp-item" data-tgask="'+esc(q)+'"><span class="tg-exp-num">'+(i+1)+'</span><span class="tg-exp-body"><strong>'+esc(c.title)+'</strong>'
        +(ba?'<div class="tg-exp-ba">'+(c.before?esc("原来："+c.before)+" → ":"")+'<em>'+esc(c.after?"现在："+c.after:"")+'</em></div>':"")
        +'</span><span class="tg-exp-ask">追问</span></button>';
    });
    h+='</div>';
  }
  if(risks.length){
    h+='<div class="tg-exp-sec"><div class="tg-exp-cap">要注意的隐患（点任意一条追问）</div>';
    risks.forEach(function(r){
      var q="关于隐患「"+r.title+"」："+(r.detail||"");
      h+='<button type="button" class="tg-exp-item" data-tgask="'+esc(q)+'"><span class="tg-exp-dot'+(r.level==="info"?" info":"")+'"></span><span class="tg-exp-body"><strong>'+esc(r.title)+'</strong>'
        +(r.detail?'<div class="tg-exp-ba">'+esc(r.detail)+'</div>':"")
        +'</span><span class="tg-exp-ask">追问</span></button>';
    });
    h+='</div>';
  }
  h+='<div class="tg-exp-foot">'+(d.cached?"已命中缓存 · ":"")+(d.truncated?"改动较大，已截取核心部分 · ":"")+'点任意条目直接追问 AI</div></div>';
  return h;
}
function tgExpAsk(text,btnEl){
  if(!text)return;
  if(typeof pdOpen==="function"&&typeof pdAddQuote==="function"){
    var rect=btnEl&&btnEl.getBoundingClientRect?btnEl.getBoundingClientRect():null;
    pdOpen({quote:text,value:"",anchor:rect,onOk:function(v){pdAddQuote(text,v)}});
    return;
  }
  var tx=$("txt");if(!tx)return;
  if(typeof setView==="function"&&view&&view()!=="chat")setView("chat");
  tx.value=(tx.value?tx.value+"\n":"")+text+"\n请确认并处理：";
  if(typeof grow==="function")grow();
  if(tx.focus)tx.focus();
}
document.addEventListener("click",function(e){
  var b=e.target&&e.target.closest&&e.target.closest("[data-tgask]");
  if(!b)return;
  e.preventDefault();
  tgExpAsk(b.dataset.tgask||"",b);
});
"""
