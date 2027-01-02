"""ui.py — 总管输入框上方「下属在问」：收起是一行，点开逐条答。
一条会话只问一件：点了选项即进入 3 秒可撤回倒计时（悬停可暂停）；问了几件：选好后一起送。
点任意可写题整行直接接管底部主输入框回复（复用语音/贴图/润色/常用词），发完自动切回总管。"""
import html
import json

from tower_app.features.web.core import mirror_icons as icons


def bar(pane):
    return f'<section class="ha" id="haBar" data-pane="{html.escape(pane, quote=True)}" aria-label="下属在问" hidden></section>'


CSS = """
.ha{margin:4px var(--col) 6px;box-sizing:border-box;font-size:var(--fz-s);color:var(--fg)}
.ha[hidden]{display:none}.ha *{box-sizing:border-box}
.ha-t0{--ht:var(--acc)}.ha-t1{--ht:var(--you)}.ha-t2{--ht:var(--done)}.ha-t3{--ht:var(--ask)}
.ha-card{border-radius:14px;background:color-mix(in srgb,var(--fg) 3.5%,var(--card));box-shadow:0 0 0 .5px var(--line),0 1px 3px rgba(0,0,0,.04);overflow:hidden}
.ha-hd{display:flex;align-items:center;gap:8px;width:100%;min-height:38px;padding:0 8px 0 14px;border-bottom:.5px solid color-mix(in srgb,var(--line) 70%,transparent);color:var(--fg);font:400 var(--fz-s)/1.4 var(--sans)}
.ha-hdl{display:inline-flex;align-items:center;gap:7px;min-width:0;border:0;padding:0;background:none;color:inherit;cursor:pointer;font:inherit;text-align:left}
.ha-hdl b{min-width:0;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ha-cnt{flex:none;display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;padding:0 6px;border-radius:99px;background:color-mix(in srgb,var(--fg) 9%,transparent);color:var(--mute);font-size:11px;font-weight:600;font-variant-numeric:tabular-nums}
.ha-avs{display:inline-flex;align-items:center;padding-left:2px}
.ha-avb{position:relative;display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;padding:0;margin-left:-6px;border-radius:50%;border:2px solid var(--card);background:color-mix(in srgb,var(--ht) 20%,var(--card));color:var(--ht);font:700 10.5px/1 var(--sans);cursor:pointer;transition:transform .14s,margin .14s,opacity .14s}
.ha-avb:first-child{margin-left:0}
.ha-avs:hover .ha-avb:not(:first-child){margin-left:-2px}
.ha-avb:hover{transform:translateY(-1px) scale(1.06);z-index:4}
.ha-avb[aria-pressed=true]{z-index:5;background:var(--ht);color:var(--bg);transform:scale(1.08)}
.ha-avs.flt .ha-avb[aria-pressed=false]{opacity:.42}
.ha-sp{flex:1;min-width:0}
.ha-tog{flex:none;display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;padding:0;border:0;border-radius:var(--r-sm);background:transparent;color:var(--mute);cursor:pointer}
.ha-tog:hover{background:color-mix(in srgb,var(--fg) 7%,transparent);color:var(--fg)}
.ha-tog svg{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round;transition:transform .15s}
.ha-tog[aria-expanded=false] svg{transform:rotate(-90deg)}
.ha-ls{max-height:min(44vh,380px);overflow-y:auto;overscroll-behavior:contain}
.ha-g+.ha-g{border-top:.5px solid var(--line)}
.ha-gh{display:flex;align-items:center;gap:8px;min-height:32px;padding:8px 10px 2px 14px}
.ha-av{flex:none;display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:50%;background:color-mix(in srgb,var(--ht) 18%,transparent);color:var(--ht);font:700 10.5px/1 var(--sans)}
.ha-gh b{flex:1;min-width:0;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ha-tag{flex:none;color:var(--mute);font-size:var(--fz-xs)}.ha-tag.w{color:var(--wait)}
.ha-rows{padding:3px 6px 6px}
.ha-q{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;padding:8px 8px;border-radius:9px;transition:background .12s}
.ha-q+.ha-q{border-top:.5px solid color-mix(in srgb,var(--line) 55%,transparent)}
.ha-q.can-wr{cursor:pointer}
.ha-q.can-wr:hover{background:color-mix(in srgb,var(--fg) 4.5%,transparent)}
.ha-q.on{background:color-mix(in srgb,var(--acc) 8%,transparent)}
.ha-qb{flex:1;min-width:0}
.ha-ql{display:flex;align-items:baseline;gap:8px;min-width:0}
.ha-num{flex:none;min-width:14px;color:var(--mute);opacity:.65;font-size:12px;font-weight:600;font-variant-numeric:tabular-nums}
.ha-q.on .ha-num{color:var(--acc);opacity:1}
.ha-tx{line-height:1.45;font-weight:500;overflow-wrap:anywhere}
.ha-nt{margin-top:3px;padding-left:22px;color:var(--mute);font-size:var(--fz-xs);line-height:1.5;overflow-wrap:anywhere}
.ha-rf{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:7px 0 2px;padding-left:22px}.ha-rf>small{flex:0 0 100%;color:var(--mute);font-size:var(--fz-xs)}
.ha-rc{display:inline-flex;align-items:center;gap:6px;min-width:0;max-width:min(100%,300px);height:30px;padding:0 10px;border:.5px solid var(--line);border-radius:var(--r-sm);background:var(--card);color:var(--fg);font:500 var(--fz-xs)/1.3 var(--sans);cursor:pointer}
.ha-rc:hover{background:color-mix(in srgb,var(--fg) 7%,var(--card))}.ha-rc:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.ha-rc span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ha-rc svg{flex:none;width:14px;height:14px;fill:none;stroke:var(--mute);stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.ha-rc.im{width:64px;height:48px;padding:0;overflow:hidden}.ha-rc.im img{width:100%;height:100%;object-fit:cover;display:block}
.ha-op{display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:6px;flex-shrink:0;padding-top:1px}
.ha-b{display:inline-flex;align-items:center;justify-content:center;gap:5px;min-height:30px;max-width:100%;padding:0 11px;border:.5px solid color-mix(in srgb,var(--line) 88%,transparent);border-radius:8px;background:color-mix(in srgb,var(--fg) 3.5%,var(--card));color:var(--fg);font:500 var(--fz-xs)/1.3 var(--sans);text-align:center;overflow-wrap:anywhere;cursor:pointer;transition:background .12s,border-color .12s,color .12s}
.ha-b:hover:not(:disabled){background:color-mix(in srgb,var(--fg) 8.5%,var(--card));border-color:color-mix(in srgb,var(--fg) 18%,var(--line))}
.ha-b.rec{background:color-mix(in srgb,var(--acc) 12%,var(--card));border-color:color-mix(in srgb,var(--acc) 42%,var(--line));color:var(--acc);font-weight:600}
.ha-b.rec:hover:not(:disabled){background:color-mix(in srgb,var(--acc) 19%,var(--card));border-color:color-mix(in srgb,var(--acc) 62%,var(--line))}
.ha-b.ha-todo{background:color-mix(in srgb,var(--run) 11%,var(--card));border-color:color-mix(in srgb,var(--run) 40%,var(--line));color:color-mix(in srgb,var(--run) 82%,var(--fg));font-weight:500}
.ha-b.ha-todo:hover:not(:disabled){background:color-mix(in srgb,var(--run) 18%,var(--card));border-color:color-mix(in srgb,var(--run) 58%,var(--line))}
.ha-b.pri{background:color-mix(in srgb,var(--acc) 90%,var(--card));border-color:transparent;color:var(--acc-fg,#fff);font-weight:600}
.ha-b.pri:hover:not(:disabled){background:var(--acc)}
.ha-b.pri:disabled{background:transparent;color:var(--mute);border-color:color-mix(in srgb,var(--line) 75%,transparent);font-weight:500;opacity:.65}
.ha-b[aria-pressed=true],.ha-b[aria-pressed=true]:hover:not(:disabled),.ha-b.rec[aria-pressed=true],.ha-b.rec[aria-pressed=true]:hover:not(:disabled){background:var(--acc);border-color:transparent;color:var(--acc-fg,#fff);font-weight:600}
.ha-b.ha-todo[aria-pressed=true],.ha-b.ha-todo[aria-pressed=true]:hover:not(:disabled){background:var(--run);border-color:transparent;color:#fff;font-weight:600}
.ha-rec{padding:1px 5px;border-radius:99px;background:color-mix(in srgb,currentColor 14%,transparent);font-size:10.5px;line-height:1.25;font-weight:600}
.ha-b.pri .ha-rec,.ha-b[aria-pressed=true] .ha-rec{background:color-mix(in srgb,currentColor 20%,transparent)}
.ha-chk{display:inline-flex;align-items:center;justify-content:center}
.ha-b svg{flex:none;width:13px;height:13px;fill:none;stroke:currentColor;stroke-width:2.1;stroke-linecap:round;stroke-linejoin:round}
.ha-b:disabled{opacity:.45;cursor:default}
.ha-b.see{flex:none;min-height:26px;border:0;background:transparent;color:var(--mute);padding:0 7px;font-size:var(--fz-xs);font-weight:400}
.ha-b.see:hover{background:color-mix(in srgb,var(--fg) 7%,transparent);color:var(--fg)}
.ha-tbar{display:flex;align-items:center;gap:8px;margin:4px var(--col) 4px;padding:6px 10px 6px 13px;border:.5px solid color-mix(in srgb,var(--acc) 36%,var(--line));border-radius:11px;background:color-mix(in srgb,var(--acc) 10%,var(--card));color:var(--fg);font-size:var(--fz-xs);box-sizing:border-box}
.ha-tbar i{flex:none;width:7px;height:7px;border-radius:50%;background:var(--acc)}
.ha-tbar span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ha-tbar b{color:var(--acc);font-weight:600}
.ha-tbar button{flex:none;min-height:26px;padding:0 9px;border:.5px solid var(--line);border-radius:7px;background:var(--card);color:var(--fg);font:500 var(--fz-xs)/1 var(--sans);cursor:pointer}
.ha-tbar button:hover{background:var(--sel)}
#say.ha-targeting{border-color:color-mix(in srgb,var(--acc) 72%,var(--line))!important;box-shadow:0 0 0 2px color-mix(in srgb,var(--acc) 16%,transparent)!important}
#say.ha-targeting button[type=submit]{width:auto!important;min-width:40px;padding:0 12px!important;border-radius:99px!important;background:var(--acc)!important;color:var(--acc-fg,#fff)!important;display:inline-flex;align-items:center;justify-content:center;font:600 12.5px/1 var(--sans)}
#say.ha-targeting button[type=submit] svg{display:none}
#say.ha-targeting button[type=submit]::after{content:attr(data-ha-send);white-space:nowrap}
.ha :is(button,input):focus-visible,.ha-tbar button:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.ha-st{position:relative;overflow:hidden;background:color-mix(in srgb,var(--fg) 4.5%,var(--card))}
.ha-st-in{display:flex;align-items:center;gap:9px;min-height:42px;padding:8px 12px 10px 14px;color:var(--fg);font-size:var(--fz-s)}
.ha-st-ic{flex:none;width:16px;height:16px;display:inline-flex;align-items:center;justify-content:center;color:var(--acc)}
.ha-st.ok .ha-st-ic{color:var(--run)}.ha-st.bad .ha-st-ic{color:var(--old)}
.ha-st-ic svg{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.ha-st-tx{flex:1;min-width:0;overflow-wrap:anywhere;line-height:1.4}
.ha-st-sub{margin-left:6px;color:var(--mute);font-size:var(--fz-xs)}
.ha-st-bar{height:2px;width:100%;background:color-mix(in srgb,var(--line) 65%,transparent)}
.ha-st-bar i{display:block;height:100%;background:var(--acc);transition:width .1s linear}
.ha-st.ok .ha-st-bar i{background:var(--run)}.ha-st.bad .ha-st-bar i{background:var(--old)}
.ha-toast{position:fixed;left:50%;bottom:20px;transform:translateX(-50%);z-index:2147483000;max-width:min(520px,calc(100% - 28px));padding:9px 14px;border-radius:var(--r-md);background:var(--fg);color:var(--bg);font:500 var(--fz-s)/1.4 var(--sans);box-shadow:0 8px 24px rgba(0,0,0,.22)}
.ha-toast.bad{background:var(--old);color:#fff}
.ha-ft{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:7px 14px 9px;border-top:.5px solid color-mix(in srgb,var(--line) 65%,transparent);color:var(--mute);font-size:var(--fz-xs)}
@keyframes haSpin{to{transform:rotate(360deg)}}
.ha-spin{animation:haSpin .9s linear infinite}
@media (max-width:820px),(pointer:coarse){.ha-hd{min-height:44px}.ha-q{flex-direction:column;align-items:stretch;gap:8px}.ha-op{justify-content:flex-start}.ha-b,.ha-b.see,.ha-hdl,.ha-tbar button,.ha-tog{min-height:40px}.ha-avb{width:40px;height:40px;margin-left:-10px;font-size:12px}.ha-rc{height:40px}.ha-rc.im{width:72px;height:54px}}
"""

JS = r"""
// 一条问题带的附件 -> 一排小卡的 HTML，没有给空串。点开走产物那套：讲解页电脑上在左边开、手机进阅读页，图片站内放大
window.tnHubRefs=(function(){var IC=__RC__,E=function(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return"&#"+c.charCodeAt(0)+";"})};
function row(list,more){if(!list||!list.length)return"";return list.map(function(x){var d=' data-hr="'+E(JSON.stringify(x))+'" title="'+E(x.title)+'"';
return x.kind==="image"?'<button type="button" class="ha-rc im"'+d+' aria-label="看大图：'+E(x.title)+'"><img src="'+E(x.url)+'" alt="" loading="lazy"></button>'
:'<button type="button" class="ha-rc"'+d+' aria-label="打开：'+E(x.title)+'">'+(IC[x.kind]||IC.file)+"<span>"+E(x.title)+"</span></button>"}).join("")+(more?"<small>还有 "+more+" 个，去原会话看</small>":"")}
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("[data-hr]");if(!b)return;e.preventDefault();var x;try{x=JSON.parse(b.dataset.hr)}catch(_){return}
var d=b.closest("dialog");if(d&&d.open)d.close();
if(x.kind==="image"&&window.tnViewer){var all=[].slice.call(b.parentNode.querySelectorAll(".ha-rc.im"));tnViewer.open(all.map(function(i){return JSON.parse(i.dataset.hr).url}),all.indexOf(b))}else artOpen(x,b)});
return function(q,solo){var a=row(q.refs,q.left),b=row(q.also,q.more);if(!a&&!b)return"";return(a?'<div class="ha-rf">'+a+"</div>":"")+(b?'<div class="ha-rf">'+(solo&&!a?"":"<small>"+(solo?"回复里还有":"这次回复里还有（不只是这一条的）")+"</small>")+b+"</div>":"")}})();
(function(){var DN=__DN__,IC_CLK='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',IC_SPN='<svg class="ha-spin" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a9 9 0 1 1-6.2-8.56"/></svg>',IC_OK='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m9 12 2 2 4-4"/></svg>',IC_ERR='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/></svg>',IC_CHK='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 5 5L20 7"/></svg>';
var KEY="tower-hub-ask-open",PK="tower-hub-ask-pending",HOLD=3000,rows=[],busy={},resuming={},pick={},drawn="",timer=0,asking=0,gen=0,pressing=0,deferDraw=false,toastEl=null,toastT=0,target=null,origPh=null,onlyPane=null,tbarEl=null;
function badgeOf(name){var s=String(name||"").trim(),m=/^#([A-Za-z0-9]{1,2})\b/.exec(s);return m?m[1]:(Array.from(s)[0]||"·")}
function cleanTitle(name){var s=String(name||"").trim();return s.replace(/^#[A-Za-z0-9]{1,3}\s+/,"")||s}
function toneOf(g){var s=String(g.pane||g.name||""),h=0;for(var i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))>>>0;return"ha-t"+(h%4)}
function box(){var b=$("haBar");return b&&b.dataset.pane===P?b:null}
function el(t,c,x){var e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e}
function btn(x,c,run){var b=el("button","ha-b"+(c?" "+c:""),x);b.type="button";b.onclick=run;return b}
function opened(){try{return localStorage.getItem(KEY)==="1"}catch(e){return !!box()&&box().dataset.open==="1"}}
function toggle(){var on=!opened(),b=box();if(b)b.dataset.open=on?"1":"0";try{localStorage.setItem(KEY,on?"1":"0")}catch(e){}draw(true)}
function note(msg,bad){if(!msg)return;if(!toastEl){toastEl=el("div","ha-toast");toastEl.setAttribute("role","status");document.body.appendChild(toastEl)}
toastEl.className="ha-toast"+(bad?" bad":"");toastEl.textContent=msg;toastEl.hidden=false;clearTimeout(toastT);toastT=setTimeout(function(){if(toastEl)toastEl.hidden=true},bad?5500:3200)}
function readPend(){try{var a=JSON.parse(sessionStorage.getItem(PK)||"[]");return Array.isArray(a)?a.filter(function(x){return x&&x.id&&Date.now()-(x.at||0)<120000}):[]}catch(e){return[]}}
function writePend(a){try{if(a.length)sessionStorage.setItem(PK,JSON.stringify(a.slice(-8)));else sessionStorage.removeItem(PK)}catch(e){}}
function savePend(g,w){var a=readPend().filter(function(x){return x.id!==w.id});a.push({id:w.id,boss:w.boss,pane:g.pane,identity:g.identity,turn:g.turn,name:g.name,show:w.list.map(function(x){return"「"+x.show+"」"}).join(""),answers:w.list.map(function(x){return x.body}),at:Date.now()});writePend(a)}
function dropPend(id){writePend(readPend().filter(function(x){return x.id!==id}))}
function sendPayload(payload,leaving){return fetch("/hub-answer/send",{method:"POST",credentials:"same-origin",cache:"no-store",keepalive:!!leaving,headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify(payload)})}
function resumePend(){var list=readPend();if(!list.length)return;
list.forEach(function(it){if(resuming[it.id]||Object.keys(busy).some(function(k){return busy[k].id===it.id}))return;
resuming[it.id]=1;
sendPayload({id:it.id,boss:it.boss,pane:it.pane,identity:it.identity,turn:it.turn,answers:it.answers},false).then(function(r){
return r.text().then(function(raw){delete resuming[it.id];var d={};try{d=JSON.parse(raw)}catch(e){}
dropPend(it.id);
if(r.ok&&d.ok){note("已补发给 "+it.name+"："+it.show,false)}
else if(!(r.status===409&&d.changed)){note("发给 "+it.name+" 没送出："+(d.error||"请到原会话看一下"),true)}})}).catch(function(){delete resuming[it.id]})})}
var DK="tower-hub-ask-draft";try{var dd=JSON.parse(sessionStorage.getItem(DK)||"{}");pick=dd.pick||{}}catch(e){}
function keep(){try{sessionStorage.setItem(DK,JSON.stringify({pick:pick}))}catch(e){}}
function shortName(name){var s=String(name||"").trim();return s.split(/\s+/)[0].slice(0,10)||"下属"}
function dropTbar(){if(tbarEl&&tbarEl.parentNode)tbarEl.parentNode.removeChild(tbarEl);tbarEl=null}
function syncComposer(){var fm=$("say"),tx=$("txt"),sb=fm&&fm.querySelector?fm.querySelector('button[type="submit"]'):null;
if(!fm){dropTbar();return}
if(target&&box()&&target.boss===P){
  if(origPh===null&&tx)origPh=tx.placeholder||"";
  fm.classList.add("ha-targeting");
  var sn=shortName(target.g.name);
  if(tx)tx.placeholder="回复 "+sn+"…（可语音/贴图/润色，发完自动切回总管；Esc 退回）";
  if(sb){sb.setAttribute("data-ha-send","发给 "+sn);sb.setAttribute("aria-label","发给 "+target.g.name)}
  if(!tbarEl){tbarEl=el("div","ha-tbar");tbarEl.id="haTbar"}
  tbarEl.textContent="";tbarEl.appendChild(el("i"));
  var sp=el("span");sp.appendChild(document.createTextNode("正在回复 "));sp.appendChild(el("b","",target.g.name));sp.appendChild(document.createTextNode(" · "+target.r.q));tbarEl.appendChild(sp);
  var ex=el("button","","退回总管");ex.type="button";ex.onclick=function(){clearTarget(false)};tbarEl.appendChild(ex);
  if(fm.parentNode&&fm.parentNode.insertBefore&&tbarEl.nextSibling!==fm)fm.parentNode.insertBefore(tbarEl,fm);
}else{
  dropTbar();
  fm.classList.remove("ha-targeting");
  if(tx&&origPh!==null){tx.placeholder=origPh;origPh=null}
  if(sb){sb.removeAttribute("data-ha-send");sb.setAttribute("aria-label","发送")}
}}
function clearTarget(){if(!target)return;target=null;syncComposer();draw(true)}
function setTarget(g,q){var r=read(g,q);target={g:g,q:q,r:r,id:qid(g,q),boss:P};syncComposer();draw(true);var tx=$("txt");if(tx&&tx.focus)tx.focus()}
function restoreText(v,bossPane){if(P!==bossPane)return;var tx=$("txt");if(tx&&!tx.value&&v){tx.value=v;if(typeof grow==="function")grow()}}
function submitToTarget(v,it,clearFn){
if(!target||!box()||target.boss!==P)return false;
var cur=target,txt=String(v||"").trim(),atts=Array.isArray(it)?it:[];
if(!txt&&!atts.length)return true;
if(cur.g.blocked&&atts.length){note("弹着选择题时暂不支持附图片，请去掉图片后发送或去原会话答",true);return true}
var head=cur.r.head||"第1条：",sendId="ha-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2,10);
if(atts.length){
  clearTarget(true);if(clearFn)clearFn();
  var tok=document.body.dataset.csrf||($("say")&&$("say").dataset&&$("say").dataset.tok)||"";
  var uploadP=typeof up==="function"?up(atts,{textContent:""},cur.g.pane,tok,function(){}):Promise.resolve([]);
  uploadP.then(function(ps){
    var bodyTxt="〔等你〕"+head+(txt||"（见附件）")+(ps&&ps.length?"\n\n[附 "+ps.length+" 个文件]\n"+ps.join("\n"):"");
    return fetch("/s/"+encodeURIComponent(cur.g.pane)+"/send",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok,"X-Send-Id":sendId,"X-Send-Identity":cur.g.identity},body:JSON.stringify({text:bodyTxt})});
  }).then(function(r){
    if(r&&r.status===202){setTimeout(load,800)}
    else{restoreText(txt,cur.boss);note("带附件发给 "+cur.g.name+" 没送出（输入框已切回总管，重发请先重选下属）",true)}
  }).catch(function(){restoreText(txt,cur.boss);note("附件上传失败（输入框已切回总管，重发请先重选下属）",true)});
  return true;
}
var payload={id:sendId,boss:cur.boss,pane:cur.g.pane,identity:cur.g.identity,turn:cur.g.turn,answers:[{key:cur.q.key,head:head,say:txt}]};
var w={id:sendId,boss:cur.boss,list:[{show:txt.slice(0,40),body:payload.answers[0]}]};
savePend(cur.g,w);
clearTarget(true);if(clearFn)clearFn();
sendPayload(payload,false).then(function(r){return r.text().then(function(raw){var d={};try{d=JSON.parse(raw)}catch(e){}
dropPend(sendId);
if(r.ok&&d.ok){setTimeout(load,600)}
else{restoreText(txt,cur.boss);note("发给 "+cur.g.name+" 没送出："+(d.error||"请到原会话看一下")+"（已切回总管）",true)}})})
.catch(function(){restoreText(txt,cur.boss);note("网络断了，发给 "+cur.g.name+" 不确定送到没有（已切回总管）",true)});
return true}
window.tnHubTargetSubmit=submitToTarget;
function gid(g){return g.pane+"|"+g.turn}
function qid(g,q){return gid(g)+"|"+q.key}
function read(g,q){if(g.blocked)return{q:q.text,opts:q.opts.map(function(o){return{t:o.t,d:o.d,pick:o.n,rec:/[（(](?:建议|推荐|Recommended)[）)]/i.test(o.t)}})};
var raw=awStrip(q.text),o=awOpts(raw),os=o.opts.map(awUnmark),let_=os.length>2||os.some(function(x){return awBare(x)||/^[A-D][.、）):：\s]/.test(x)}),labs=os.map(function(x,i){return awLabel(x,i,let_)}),
rec=labs.length?awRecIndex(raw,o.opts,labs):-1,stem=awStem(o.stem||raw);
var opts=labs.map(function(l,i){return{t:(l.k?l.k+". ":"")+l.text,say:l.say,rec:i===rec}});
if(q.todo&&!opts.length)opts=[{t:"做完了",say:"做完了",rec:false,todo:true}];
return{q:(o.stem||raw).replace(/^(?:你拍|你答)[：:\s]*/,""),head:"第"+q.n+"条"+(stem?"「"+stem+"」":"")+"：",opts:opts}}
function answer(g,q){var id=qid(g,q),r=read(g,q),o=r.opts[pick[id]];
if(!o)return null;
return{show:o.t,body:o.pick?{key:q.key,pick:o.pick}:{key:q.key,head:r.head,say:o.say}}}
function ready_(g){return g.asks.map(function(q){return answer(g,q)}).filter(Boolean)}
function post(g,w,leaving){return sendPayload({id:w.id,boss:w.boss,pane:g.pane,identity:g.identity,turn:g.turn,answers:w.list.map(function(a){return a.body})},leaving)}
function stopWait(w){if(w&&w.t){clearInterval(w.t);w.t=0}}
function syncWaitDom(w){if(w._bar)w._bar.style.width=Math.max(0,Math.round(w.left*100/HOLD))+"%";
if(w._sec)w._sec.textContent=Math.max(1,Math.ceil(w.left/1000))+" 秒后送出"}
function start(g){var list=ready_(g),k=gid(g);if(!list.length||busy[k])return;
if(target&&gid(target.g)===k)clearTarget(true);
var w=busy[k]={s:"wait",g:g,boss:P,list:list,left:HOLD,paused:false,id:"ha-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2,10)};savePend(g,w);
w.t=setInterval(function(){if(w.s!=="wait"){stopWait(w);return}if(w.paused)return;w.left=Math.max(0,w.left-100);syncWaitDom(w);if(w.left<=0)go(k)},100);draw(true)}
function undo(k){var w=busy[k];if(!w||w.s!=="wait")return;stopWait(w);dropPend(w.id);delete busy[k];w.g.asks.forEach(function(q){delete pick[qid(w.g,q)]});draw(true)}
function flushWait(leaving){Object.keys(busy).forEach(function(k){if(busy[k]&&busy[k].s==="wait")go(k,leaving)})}
function go(k,leaving){var w=busy[k];if(!w||w.s!=="wait")return;stopWait(w);w.s="send";draw(true);post(w.g,w,leaving).then(function(r){return r.text().then(function(raw){var d={};try{d=JSON.parse(raw)}catch(e){}
dropPend(w.id);
if(r.ok&&d.ok){w.s="ok";setTimeout(function(){delete busy[k];draw(true)},3500)}else{w.s="bad";w.changed=!!d.changed;w.why=d.error||(r.status===403?"页面凭证已更新，请刷新后重试":"没送到，请到原会话看一下");if(!box())note("发给 "+w.g.name+" 没送出："+w.why,true)}draw(true)})})
.catch(function(){w.s="bad";w.why="网络断了，不确定送到没有，请到原会话看一下";if(!box())note("发给 "+w.g.name+" 没送出："+w.why,true);draw(true)})}
function see(g){flushWait(false);var u="/s/"+encodeURIComponent(g.pane);if(!(window.tnSide&&tnSide.open&&tnSide.open(u+"?embed=1",g.name)))location.href=u}
function optBtn(o,cls,run){var b=el("button","ha-b"+(cls?" "+cls:""));b.type="button";b.onclick=run;
if(o.todo){var ic=el("span","ha-chk");ic.innerHTML=IC_CHK;b.appendChild(ic)}
var clean=String(o.t||"").replace(/\s*[（(](?:建议|推荐|Recommended)[）)]\s*$/i,"");
b.appendChild(document.createTextNode(clean||o.t));
if(o.rec)b.appendChild(el("span","ha-rec","建议"));
return b}
function head(g){var h=el("div","ha-gh");h.appendChild(el("span","ha-av",badgeOf(g.name)));h.appendChild(el("b","",cleanTitle(g.name)));if(g.blocked)h.appendChild(el("span","ha-tag w","等确认"));h.appendChild(btn("原会话","see",function(){see(g)}));return h}
function question(g,q,one){var x=el("div","ha-q"),qb=el("div","ha-qb"),ql=el("div","ha-ql"),r=read(g,q),id=qid(g,q),ops=el("div","ha-op");
ql.appendChild(el("span","ha-num",String(q.n||1)));ql.appendChild(el("div","ha-tx",r.q));qb.appendChild(ql);
q.notes.forEach(function(n){qb.appendChild(el("div","ha-nt",n))});r.opts.forEach(function(o){if(o.d)qb.appendChild(el("div","ha-nt",o.t+"："+o.d))});
qb.insertAdjacentHTML("beforeend",tnHubRefs(q,g.asks.length===1));x.appendChild(qb);
if(q.visit){ops.appendChild(btn("去原会话答","pri",function(){see(g)}));x.appendChild(ops);return x}
r.opts.forEach(function(o,i){var cls=o.todo?"ha-todo":(o.rec?(one?"pri":"rec"):"");
var b=optBtn(o,cls,function(){if(one){pick[id]=i;start(g)}else{if(pick[id]===i)delete pick[id];else pick[id]=i;draw(true)}});
if(!one)b.setAttribute("aria-pressed",pick[id]===i?"true":"false");ops.appendChild(b)});
if(!g.blocked||q.free){var isT=!!(target&&target.id===id);
x.className="ha-q can-wr"+(isT?" on":"");
x.title=isT?"正在底部主输入框回复（点击取消）":"点击此行直接用底部主输入框回复";
x.onclick=function(e){if(e&&e.target&&e.target.closest&&e.target.closest("button,a,input,textarea,select,[data-hr]"))return;
var sel=typeof window.getSelection==="function"?String(window.getSelection()||"").trim():"";if(sel)return;
if(target&&target.id===id)clearTarget(false);else setTarget(g,q)}}
if(ops.childNodes.length)x.appendChild(ops);
return x}
function foot(g,host){var b=host&&host.querySelector(".ha-ft button"),s=host&&host.querySelector(".ha-ft span");if(!b)return;var n=ready_(g).length,all=g.asks.length;b.disabled=!n;b.textContent=n?"送出 "+n+" 条":"送出";s.textContent=n?"已选 "+n+"/"+all+" 条":"选好后一起送"}
function statusRow(k,w){w.paused=false;w._bar=null;w._sec=null;
var s=el("div","ha-st"+(w.s==="ok"?" ok":w.s==="bad"?" bad":"")),inn=el("div","ha-st-in"),ic=el("span","ha-st-ic"),tx=el("span","ha-st-tx");
s.setAttribute("role","status");
ic.innerHTML=w.s==="wait"?IC_CLK:w.s==="send"?IC_SPN:w.s==="ok"?IC_OK:IC_ERR;
var said=w.list.map(function(a){return"「"+a.show+"」"}).join("");
tx.appendChild(document.createTextNode(w.s==="wait"?"即将送出 "+said:w.s==="send"?"正在送出…":w.s==="ok"?"已送到 "+said:"没送出："+w.why));
if(w.s==="wait"){var sb=el("span","ha-st-sub",Math.max(1,Math.ceil(w.left/1000))+" 秒后送出");w._sec=sb;tx.appendChild(sb);
s.addEventListener("pointerenter",function(e){if(!e||e.pointerType==="mouse")w.paused=true});
s.addEventListener("pointerleave",function(e){if(!e||e.pointerType==="mouse")w.paused=false})}
inn.appendChild(ic);inn.appendChild(tx);
if(w.s==="wait")inn.appendChild(btn("撤回","",function(){undo(k)}));
if(w.s==="bad")inn.appendChild(btn(w.changed?"看新问题":"知道了","",function(){delete busy[k];draw(true);load()}));
s.appendChild(inn);
var bar=el("div","ha-st-bar"),fill=el("i");w._bar=fill;fill.style.width=(w.s==="wait"?Math.max(0,Math.round(w.left*100/HOLD)):100)+"%";
bar.appendChild(fill);s.appendChild(bar);return s}
function group(g,hideHead){var k=gid(g),w=busy[k],x=el("div","ha-g "+toneOf(g));if(!hideHead)x.appendChild(head(g));if(w){x.appendChild(statusRow(k,w));return x}
var one=g.asks.length===1,rs=el("div","ha-rows");g.asks.forEach(function(q){rs.appendChild(question(g,q,one))});x.appendChild(rs);
if(!one){var t=el("div","ha-ft");t.appendChild(el("span"));t.appendChild(btn("送出","pri",function(){start(g)}));x.appendChild(t);foot(g,x)}return x}
function shown(){var out=rows.slice(),has={};out.forEach(function(g){has[gid(g)]=1});Object.keys(busy).forEach(function(k){if(!has[k]&&busy[k].boss===P)out.unshift(busy[k].g)});return out}
function draw(force){var b=box();if(!b)return;if(!force&&pressing&&Date.now()-pressing<800){deferDraw=true;return}
var list=shown(),key=JSON.stringify(rows);if(!force&&key===drawn&&b.childNodes.length)return;drawn=key;deferDraw=false;
if(!b._haPtr){b._haPtr=1;b.addEventListener("pointerdown",function(){pressing=Date.now()})}
if(onlyPane&&(list.length<2||!list.some(function(g){return g.pane===onlyPane})))onlyPane=null;
var stick=gap()<=80,old=b.querySelector(".ha-ls"),y=old?old.scrollTop:0,on=opened();
b.textContent="";b.hidden=!list.length;
if(list.length){var card=el("div","ha-card"),n=list.reduce(function(s,g){var w=busy[gid(g)];return s+(w&&w.s!=="bad"?0:g.asks.length)},0),multi=list.length>1;
var hd=el("div","ha-hd"+(!multi?" "+toneOf(list[0]):"")),hl=el("button","ha-hdl");hl.type="button";hl.onclick=toggle;
if(!multi){hl.appendChild(el("span","ha-av",badgeOf(list[0].name)));hl.appendChild(el("b","",cleanTitle(list[0].name)));if(n)hl.appendChild(el("span","ha-cnt",String(n)));hd.appendChild(hl);
if(list[0].blocked)hd.appendChild(el("span","ha-tag w","等确认"));hd.appendChild(el("span","ha-sp"));hd.appendChild(btn("原会话","see",function(){see(list[0])}))}
else{hl.appendChild(el("b","",n?"下属在问":"都答完了"));if(n)hl.appendChild(el("span","ha-cnt",String(n)));hd.appendChild(hl);
var avs=el("div","ha-avs"+(onlyPane?" flt":""));
list.forEach(function(g){var ab=el("button","ha-avb "+toneOf(g),badgeOf(g.name));ab.type="button";ab.title=g.name;
ab.setAttribute("aria-pressed",onlyPane===g.pane?"true":"false");
ab.onclick=function(){onlyPane=onlyPane===g.pane?null:g.pane;if(!opened())toggle();else draw(true)};avs.appendChild(ab)});
hd.appendChild(avs);hd.appendChild(el("span","ha-sp"))}
var tg=el("button","ha-tog");tg.type="button";tg.setAttribute("aria-expanded",on?"true":"false");tg.setAttribute("aria-label",on?"收起":"展开");tg.onclick=toggle;tg.insertAdjacentHTML("beforeend",DN);hd.appendChild(tg);
card.appendChild(hd);
if(on){var ls=el("div","ha-ls"),vis=onlyPane?list.filter(function(g){return g.pane===onlyPane}):list;
vis.forEach(function(g){ls.appendChild(group(g,!multi))});card.appendChild(ls);ls.scrollTop=y}
b.appendChild(card)}
syncComposer();
if(stick)down(false)}
function load(){if(!box()||asking&&Date.now()-asking<15000)return;var p=P,g=++gen;asking=Date.now();fetch("/hub-answer/list?pane="+encodeURIComponent(p),{credentials:"same-origin",cache:"no-store"}).then(function(r){return r.ok?r.json():null})
.catch(function(){return null}).then(function(d){if(g!==gen)return;asking=0;if(p!==P||!d)return;rows=d.rows;draw()})}
function tick(){clearTimeout(timer);timer=setTimeout(tick,5000);if(!document.hidden)load()}
mounts.push(function(){if(typeof pdItems==="function"&&pdItems().some(function(x){return x.id==="hub-told"}))pdSet(pdItems().filter(function(x){return x.id!=="hub-told"}));
flushWait(false);
clearTarget(true);onlyPane=null;
gen++;asking=0;rows=[];drawn="";if(box()){draw(true);load()}resumePend()});
function onHaEsc(e){if(!e||e.key!=="Escape"||e.isComposing||e.keyCode===229||!target)return;
if(document.querySelector&&document.querySelector('dialog[open],.tnp:not([hidden])'))return;
e.preventDefault();e.stopImmediatePropagation();clearTarget(false)}
if(!window._haEscWrap){window._haEscWrap=1;var prevEsc=window.tnEsc;window.tnEsc=function(e){if(target){if(e&&e.preventDefault)e.preventDefault();if(e&&e.stopImmediatePropagation)e.stopImmediatePropagation();clearTarget(false);return true}return prevEsc?prevEsc(e):false}}
document.addEventListener("keydown",onHaEsc,true);window.addEventListener("keydown",onHaEsc,true);
var endPress=function(){if(!pressing)return;pressing=0;if(deferDraw){deferDraw=false;setTimeout(function(){draw()},0)}};
window.addEventListener("pointerup",endPress);window.addEventListener("pointercancel",endPress);
window.addEventListener("pagehide",function(){keep();flushWait(true)});
window.addEventListener("pageshow",function(e){if(!e.persisted)return;Object.keys(busy).forEach(function(k){if(busy[k].s==="send")delete busy[k]});draw(true);asking=0;load();resumePend()});
document.addEventListener("visibilitychange",function(){if(!document.hidden)load()});resumePend();tick()})();
""".replace("__DN__", json.dumps(icons.svg("chevron-down"))).replace("__RC__", json.dumps({
    "doc": icons.svg("book-open"), "file": icons.svg("file-text"), "link": icons.svg("link"), "image": icons.svg("image")}))
