"""mirror_decide.py — 讲解页「拍板填空」前端（给 mirror_docs_ui 用，和批注共用 /annot 存储，kind=decide）。
两处入口：① 阅读页正文上方「在等你」卡片（父页面，会话有 awaiting 才有，可折叠，序号 0，q 是 awaiting 原文）；
② 讲解页里的 <div class="decide" data-q="问题" data-opts="选项甲|选项乙"></div>（data-opts 可省；带 data-inline 表示问题正文里已有，卡片不再重复）——iframe load 后在运行时 DOM 里渲染成卡片，不改原文件，
序号 = 页面上第几个 .decide（从 1 起），定位 = data-q 文本 + 序号。选项是可取消的单选胶囊，下面「补充说明」；自动保存（防抖，失焦立刻存）。
已交给 / 已完成的卡片锁定只读，带「重新打开」。入口 window.Decide.attach({A, api, doc, E, toast, aw})，由 mirror_annot 在 attach 时调；Annot.paint 末尾调 Decide.paint。"""
import json
import tower_app.features.web.chat.mirror_awaiting as awaiting

MAIN = awaiting.JS + r"""
(function(){
var C=null,top=null,tm={},MEM={},ST={draft:"草稿",sent:"已交给 · 等改",done:"已完成 ✓"};
// 折叠状态按会话条目 pane 记：localStorage 键 tn-dc-<pane>，值 "1"=展开 / "0"=折叠，宽屏默认展开、手机默认折叠。pane 关闭后不复用，同条目重启/换文档保持；无 pane 就不记，默认展开、不串别的文档。
// 只有用户点折/展按钮才写偏好；滚动自动收起、focus 临时展开只动 DOM，不改偏好、不落盘。localStorage 不可用时用按 pane 的内存 MEM 兜底（无 pane 不记），免得重 attach 或重绘把手动选择冲掉。
function pk(){return C&&C.A&&C.A.pane?String(C.A.pane):""}
function sk(){var k=pk();return k?"tn-dc-"+k:""}
function memget(){var k=pk();return k&&MEM.hasOwnProperty(k)?MEM[k]:null}
function memset(v){var k=pk();if(k)MEM[k]=v}
function hasChoice(){var k=sk();if(k)try{if(localStorage.getItem(k)!=null)return true}catch(e){}return memget()!==null}
function fl(){var k=sk();if(k)try{var v=localStorage.getItem(k);if(v!=null)return v==="1"}catch(e){}var m=memget();return m!==null?m:(typeof innerWidth!=="number"||innerWidth>=900)}  // 没选过：宽屏默认展开，手机（<900）默认折成一行，不压正文
function setfl(v){memset(v);var k=sk();if(k)try{localStorage.setItem(k,v?"1":"0")}catch(e){}}
function sp(d){var o=[];if(top)o.push({idx:0,q:top.q,opts:[],top:1,host:document.getElementById("dc-top"),d:document});
if(d)[].slice.call(d.querySelectorAll(".decide")).forEach(function(el,i){var q=(el.dataset.q||"").trim().slice(0,600)||"（未写问题）",os=(el.dataset.opts||"").split("|").map(function(x){return x.trim().slice(0,100)}).filter(Boolean).slice(0,12);o.push({idx:i+1,q:q,opts:os,host:el,d:d})});return o.filter(function(s){return s.host})}
function item(s){return C.A.items.find(function(x){return x.kind==="decide"&&x.idx===s.idx&&(s.idx===0||x.text===s.q)})}
function body(s,it){var E=C.E,lk=it&&it.state!=="draft",h="";
if(s.host.dataset.inline!==undefined)h+=lk?'<div class="dc-q"><i class="dc-st st-'+it.state+'">'+ST[it.state]+"</i></div>":"";  // 问题已经写在正文里（md 讲解页的待拍卡）
else if(!s.top)h+='<div class="dc-q"><span>❓</span><b>'+E(s.q)+"</b>"+(lk?'<i class="dc-st st-'+it.state+'">'+ST[it.state]+"</i>":"")+"</div>";
if(s.opts.length)h+='<div class="dc-opts">'+s.opts.map(function(o){return'<button type="button" class="dc-o'+(it&&it.pick===o?" on":"")+'" data-dc="opt" data-v="'+E(o)+'"'+(lk?" disabled":"")+">"+E(o)+"</button>"}).join("")+"</div>";
h+='<textarea class="dc-t" rows="2" maxlength="2000" placeholder="'+(s.top?"写你的决定…":"补充说明…")+'"'+(lk?" readonly":"")+">"+E(it?it.note:"")+"</textarea>";
return h+(lk?'<div class="dc-lk"><button type="button" class="dc-re" data-dc="redo" data-id="'+it.id+'">重新打开</button></div>':"")}
function shell(s,it){var st=it?it.state:"draft",c=s.host.querySelector(".dc-card");if(c&&c.dataset.st===st&&(c.dataset.hyd||!C.A.loaded))return;
var E=C.E,at='data-idx="'+s.idx+'" data-st="'+st+'"'+(C.A.loaded?' data-hyd="1"':"");
if(s.top){var parts=awaitingSplit(top.raw),summary=parts.length?parts[0]+" · 等 "+parts.length+" 件":top.raw,full=parts.length?awaitingHTML(parts,E):E(top.raw);var tag=it?'<i class="dc-st st-'+st+'">'+ST[st]+"</i>":"",o=fl();s.host.className="dc-top";
s.host.innerHTML='<div class="dc-card'+(o?" open":"")+'" '+at+'><button type="button" class="dc-hd" data-dc="fold"><b>在等你</b><span class="dc-sm">'+E(summary)+"</span>"+tag+"<em>"+(o?"收起":"展开")+'</em></button><div class="dc-bd"><div class="dc-full">'+full+"</div>"+body(s,it)+"</div></div>";return}
s.host.innerHTML='<div class="dc-card" '+at+">"+body(s,it)+"</div>"}
function css(d){if(d.getElementById("dc-css"))return;var e=d.createElement("style");e.id="dc-css";e.textContent=window.DC_CSS;d.head.appendChild(e)}
function paint(){if(!C)return;var d=C.doc();d=d&&d.body?d:null;if(d)css(d);sp(d).forEach(function(s){shell(s,item(s))})}
function spec(card){var i=+card.dataset.idx;return sp(C.doc()).find(function(s){return s.idx===i&&s.host.contains(card)})}
function flush(card){var s=spec(card);if(!s)return;clearTimeout(tm[s.idx]);var p=card.querySelector(".dc-o.on"),t=card.querySelector(".dc-t");
C.api({op:"decide",kind:"decide",q:s.q,idx:s.idx,pick:p?p.dataset.v:"",note:t.value.trim()}).catch(function(e){C.toast("没存上："+(e.message||"网络不通"))})}
function soon(card){var i=card.dataset.idx;clearTimeout(tm[i]);tm[i]=setTimeout(function(){flush(card)},700)}
function onClick(e){var b=e.target.closest&&e.target.closest("[data-dc]");if(!b)return;var a=b.dataset.dc,card=b.closest(".dc-card");
if(a==="fold"){var o=!card.classList.contains("open");setfl(o);card.classList.toggle("open",o);var e=b.querySelector("em");if(e)e.textContent=o?"收起":"展开"}
else if(a==="opt"){var on=b.classList.contains("on");[].forEach.call(card.querySelectorAll(".dc-o"),function(x){x.classList.remove("on")});if(!on)b.classList.add("on");flush(card)}
else if(a==="redo")C.api({op:"redo",id:+b.dataset.id}).catch(function(x){C.toast(x.message)})}
function bind(r){r.addEventListener("click",onClick);r.addEventListener("input",function(e){var c=e.target.closest&&e.target.closest(".dc-card");if(c&&e.target.classList.contains("dc-t"))soon(c)});
r.addEventListener("focusout",function(e){var c=e.target.closest&&e.target.closest(".dc-card");if(c&&e.target.classList.contains("dc-t")&&c.dataset.st==="draft")flush(c)})}
window.Decide={attach:function(o){C=o;var h=document.getElementById("dc-top");var raw=String(o.aw||"").trim();top=raw&&h&&!/^(无[。]?|none)$/i.test(raw)?{q:raw.slice(0,600),raw:raw}:null;if(h){if(!top)h.innerHTML="";bind(h)};var d=o.doc();if(d&&d.body){bind(d.body);
// 往下读超过 60px 自动收起顶部卡片，正在里面打字时不收
d.defaultView.addEventListener("scroll",function(){var c=h&&h.querySelector(".dc-card.open");if(!c||d.defaultView.scrollY<60||c.contains(document.activeElement)||hasChoice())return;c.classList.remove("open");var e=c.querySelector("em");if(e)e.textContent="展开"},{passive:true})}paint()},paint:paint,
focus:function(it){if(!C)return false;var s=sp(C.doc()).find(function(x){return x.idx===it.idx&&(x.idx===0||x.q===it.text)});if(!s)return false;
if(s.top){var c=s.host.querySelector(".dc-card");if(c&&!c.classList.contains("open")){c.classList.add("open");var em=c.querySelector("em");if(em)em.textContent="收起"}}
var t=s.host.querySelector(".dc-t");s.host.scrollIntoView({block:"center",behavior:"smooth"});if(t&&!t.readOnly)setTimeout(function(){t.focus({preventScroll:true})},300);return true}}})();
"""

CSS = """.dc-card{box-sizing:border-box;margin:14px 0;padding:12px;border:1.5px solid var(--youline,rgba(37,99,235,.45));border-radius:14px;background:var(--yousoft,rgba(37,99,235,.08));color:inherit;font:15px/1.5 -apple-system,"PingFang SC",sans-serif;text-align:left}
.dc-q{display:flex;align-items:baseline;gap:6px;margin-bottom:8px}.dc-q b{flex:1;min-width:0;font-size:16px;overflow-wrap:anywhere}
.dc-st{flex:none;font-style:normal;font-size:12px;font-weight:700;padding:2px 8px;border-radius:999px;background:#ea580c;color:#fff;white-space:nowrap}.dc-st.st-done{background:#16a34a}.dc-st.st-draft{background:#b45309}
.dc-opts{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:8px}
.dc-o,.dc-re{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:0 16px;border-radius:999px;border:1.5px solid var(--line,rgba(127,127,127,.5));background:var(--card,rgba(127,127,127,.12));color:inherit;font:600 14.5px -apple-system,"PingFang SC",sans-serif;cursor:pointer}
.dc-o.on{background:var(--you,#2563eb);border-color:var(--you,#2563eb);color:var(--you-fg,#fff)}.dc-o:disabled{opacity:.75;cursor:default}.dc-o.on:disabled{opacity:1}
.dc-t{display:block;box-sizing:border-box;width:100%;min-height:64px;padding:10px 12px;border:1px solid var(--line,rgba(127,127,127,.5));border-radius:12px;background:var(--card,rgba(127,127,127,.1));color:inherit;font:16px/1.5 -apple-system,"PingFang SC",sans-serif;resize:vertical;outline:0}
.dc-t[readonly]{opacity:.8}.dc-lk{margin-top:8px}
.dc-top{display:block;flex:none;max-width:860px;width:calc(100% - 24px);margin:0 auto 8px;border:1px solid var(--line);border-radius:12px;background:var(--bg);box-shadow:0 -4px 18px rgba(0,0,0,.10)}.dc-top .dc-card{margin:0;padding:0}.dc-top .dc-card.dc-card{padding:0}.dc-hd{display:flex;align-items:center;gap:8px;width:100%;min-height:44px;padding:0 12px;border:0;background:none;color:inherit;text-align:left}
.dc-hd b{flex:none;font-size:14.5px;color:var(--you,#2563eb)}.dc-sm{flex:1;min-width:0;font-size:13px;opacity:.85;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.dc-hd em{flex:none;margin-left:auto;font-style:normal;font-size:12.5px;opacity:.7}
.dc-bd{display:none;max-height:45vh;overflow:auto;padding:0 12px 12px}.dc-card.open .dc-bd{display:block}.dc-card.open .dc-sm{display:none}
.dc-full{margin-bottom:8px;font-size:14px;white-space:pre-wrap;overflow-wrap:anywhere}
.dc-card{margin:8px 0;padding:8px 10px;border-width:1px;border-radius:10px;font-size:14px}.dc-q{margin-bottom:6px}.dc-q b{font-size:14px}
.dc-opts{gap:6px;margin-bottom:6px}.dc-o,.dc-re{min-height:34px;padding:0 12px;font-size:13px}
.dc-t{min-height:0;height:38px;padding:6px 10px;border-radius:8px;resize:none}.dc-t:focus,.dc-t:not(:placeholder-shown){height:72px}"""

CSS += awaiting.CSS

JS = "<script>window.DC_CSS=" + json.dumps(CSS).replace("</", "<\\/") + ";" + MAIN + "</script>"
