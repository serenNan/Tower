"""会话最新回复的「在等你」快捷拍板：点选项/回复… 只加入待发列表（mirror_ui_pending），随下一次发送一起发出；已选的行显示「已选」并可取消。
卡片头、摘要、无需操作、全部按建议、⌘↵ 在 mirror_ui_awcard；推荐项/无需操作的判定在 mirror_ui_awrec；「完成」「解释」在 mirror_ui_awact；清单换了编号时找回同一件在 mirror_ui_awfollow；只露最近一份清单在 mirror_ui_awhist；本文件的 JS/CSS 末尾已把它们并进来。"""
from tower_app.features.web.chat.mirror_ui_awact import ACT_CSS, ACT_JS
from tower_app.features.web.chat.mirror_ui_awcard import CARD_CSS, CARD_JS
from tower_app.features.web.chat.mirror_ui_awfollow import FOLLOW_JS
from tower_app.features.web.chat.mirror_ui_awhist import HIST_CSS, HIST_JS
from tower_app.features.web.chat.mirror_ui_awrec import REC_JS

AWBTN_CSS = """.b.ai>.in .awbtn-row{display:flex;align-items:center;flex-wrap:wrap;gap:6px 10px;padding:3px 0}
.awbtn-label{flex:1;min-width:120px}.awbtn-controls{display:inline-flex;flex:none;flex-wrap:wrap;gap:6px;align-items:center}
.awbtn-controls button{min-height:28px;padding:1px 12px;border:1px solid var(--line);border-radius:999px;background:var(--sunk);color:var(--fg);font:inherit;font-size:13px}
.awbtn-controls button.rec{border-color:color-mix(in srgb,var(--run) 50%,transparent);color:var(--run)}
.awbtn-controls button:disabled{opacity:.55;cursor:wait}.awbtn-sent{opacity:.55}.awbtn-sent .awbtn-label{text-decoration:line-through}.aw .awbtn-status{font-size:12px;color:var(--mute)}
.awbtn-controls button[data-k]::before{content:attr(data-k);color:var(--mute)}
.aw .awfold{margin-left:auto;flex:none;border:0;background:none;color:var(--you);font:inherit;font-size:12px;font-weight:650;padding:2px 6px;cursor:pointer;border-radius:6px}
.aw .awfold:focus-visible{outline:2px solid var(--you);outline-offset:2px}
.aw:has(>.awfold){display:flex;flex-wrap:wrap}
.aw:has(>.awfold)>b{flex:1;min-width:0}
.aw:has(>.awfold)>ol,.aw:has(>.awfold)>span{flex-basis:100%}
.aw.fold>ol,.aw.fold>span{display:none!important}
.aw.aw-answered,.aw .aw-answered{display:none!important}
@media(max-width:600px){.awbtn-controls button{min-height:36px}}
"""

AWBTN_JS = r"""
var awStates=Object.create(null);
function awBubbles(){return c?Array.from(c.children).filter(function(b){return b.classList.contains("b")&&b.classList.contains("ai")}):[]}
function awLatest(){var a=awBubbles();return a[a.length-1]||null}
// 一张回复的「在等你」卡：最新一轮那张被待办卡片搬进了 #tpa（tpAw），搬走后仍在气泡里找不到，这里补上
function awCards(bubble){var a=Array.from(bubble.querySelectorAll(".aw")),host=document.getElementById&&document.getElementById("tpa")
if(host&&bubble===awLatest())Array.from(host.querySelectorAll(".aw")).forEach(function(x){if((!x.tpHome||bubble.contains?.(x.tpHome)||x.tpHome===bubble)&&a.indexOf(x)<0)a.push(x)})
return a}
function awNumber(text){var m=/^\s*([1-9]\d*)(?:\.(?!\d)|[、）)])\s*\S/.exec(text);
if(m)return m[1];m=/^\s*([①-⑨])\s*\S/.exec(text);return m?String("①②③④⑤⑥⑦⑧⑨".indexOf(m[1])+1):null}
function awElement(tag,cls,text){var x=document.createElement(tag);x.className=cls;if(text)x.textContent=text;return x}
function awClear(row){var x=row.querySelector(".awbtn-controls");if(x)x.remove();row.querySelectorAll(".aw-nl-opt").forEach(function(n){n.classList.remove("aw-nl-opt");n.classList.remove("rec");n.onclick=null;n.onkeydown=null;n.removeAttribute("role");n.removeAttribute("tabindex");n.removeAttribute("data-opt-k")});row.classList.remove("aw-note-choices");row.classList.remove("awbtn-row");row.classList.remove("awbtn-sent");row.classList.remove("aw-ticked");row.classList.remove("aw-tap");row.onclick=row.onpointerdown=null;row._awKey=null;row._awRec=null}
// 快捷回答的选项按提的问题定，认不出就不给选项（点整行自己写），不硬凑做/不做。顺序：我写的 [甲|乙] → 「甲／乙」→ 「甲，还是乙」→ 「选 A、B 还是 C」→ 「去不去」「同意吗」→ 批/合/部/做 → 无
var AWYN={"同意":["同意","不同意"],"可以":["可以","不行"],"行":["行","不行"],"好":["好","不用"]};
function awTrim(x){return x.trim()}
function awBare(x){return/^[A-D]$/.test(x)}
function awShort(p){return p.length>=2&&p.length<=4&&p.every(function(x){return x.length>=1&&x.length<=24&&!/[吗？?]$/.test(x)})}
function awStem(x){x=x.replace(/\s*[（(]建议[^）)]*[）)]/g,"").replace(/[「」]/g,"").replace(/\s+/g," ").trim();  // 题干外面还要套一层「」，里面的去掉，不然回过了认不出来
return x.length>24?x.slice(0,24)+"…":x}
function awOpts(raw){var m=/\[([^\[\]|]+(?:\|[^\[\]|]+)+)\]/.exec(raw);
if(m)return{cut:m[0],stem:raw.replace(m[0],"").replace(/^\s*(?:[1-9]\d*[.、）)]|[①-⑨])\s*/,""),opts:m[1].split("|").map(awTrim).filter(Boolean).slice(0,4)};
var t=raw.replace(/^\s*(?:[1-9]\d*[.、）)]|[①-⑨])\s*/,""),i=Math.max(t.lastIndexOf("："),t.lastIndexOf(":")),q=i<0?t:t.slice(i+1),p;
// 「你做：…」是让用户去干一件事，不从句子里猜选项；只认说「合」/说「部」和「确认……要不要」
m=/^[\s*_]*你做[*_]*[\s：:]+([\s\S]*)$/.exec(t);if(m){q=m[1];
m=/说「?([合部])(?=[」\s，,。.；;、或就才]|$)/.exec(q);if(m)return{opts:[m[1],"先不"+m[1]]};
m=/^确认[\s\S]*?(\S)不\1/.exec(q);return{opts:m?[m[1],"不"+m[1]]:[]}}
p=q.split(/\s*[／\/]\s*/).map(awTrim).filter(Boolean);if(awShort(p)&&!p.some(awBare))return{stem:i<0?t:t.slice(0,i),opts:p};
m=/(?:^|[^A-Za-z])([A-D](?:\s*(?:[、,，\/／]|还是|或)\s*[A-D])+)(?![A-Za-z])/.exec(q);if(m)return{opts:m[1].match(/[A-D]/g)};
p=q.split(/[，,、]?\s*还是\s*/).map(awTrim).filter(Boolean);if(awShort(p))return{stem:i<0?t:t.slice(0,i),opts:p};
m=/(\S)不\1/.exec(q);if(m)return{opts:[m[1],"不"+m[1]]};
m=/(同意|可以|行|好)吗/.exec(q);if(m)return{opts:AWYN[m[1]]};
if(/待合|说「?合/.test(q))return{opts:["合","先不合"]};
if(/部署|说「?部/.test(q))return{opts:["部","先不部"]};
if(/批(?!量|次|注|打印|处理)|确认|授权/.test(q))return{opts:["同意","不同意"]};
if(/做/.test(q))return{opts:["做","不做"]};
return{opts:[]}}
function awLabel(choice,i,lettered){var m=/^([A-D])(?:[.、）):：]\s*|\s+|(?=[（(]))(\S[\s\S]*)$/.exec(choice),k;
if(m)return{k:m[1],text:m[2],say:"选 "+m[1]+"，"+m[2]};
if(awBare(choice))return{k:"",text:choice+".",say:"选 "+choice};
k=lettered?String.fromCharCode(65+i):"";return{k:k,text:choice,say:k?"选 "+k+"，"+choice:choice}}
function awHead(row){return"第"+row.dataset.n+"条"+(row.dataset.stem?"「"+row.dataset.stem+"」":"")+"："}
function awRowText(row){var l=row.querySelector(".awbtn-label");if(l)return l.textContent;
return Array.from(row.childNodes).filter(function(n){return !(n.classList&&(n.classList.contains("aw-det-btn")||n.classList.contains("aw-note")))}).map(function(n){return n.textContent}).join("")}
function awBindDet(row){var btn=row.querySelector(".aw-det-btn"),note=row.querySelector(".aw-note");if(!btn||!note)return;
if(!row.querySelector(".aw-head")){var head=awElement("div","aw-head"),label=row.querySelector(".awbtn-label");
if(!label){label=awElement("span","awbtn-label");Array.from(row.childNodes).forEach(function(ch){if(ch!==btn&&ch!==note&&!(ch.classList&&ch.classList.contains("awbtn-controls")))label.appendChild(ch)})}
head.appendChild(label);head.appendChild(btn);row.insertBefore(head,note)}
// 原项自带说明默认展开：看不懂「在等你」多半是因为说明藏在详情里；展开过一次后按钮仍可收起，不算「没有说明」
if(!btn._awDet){btn._awDet=true;if(note.hidden){note.hidden=false;btn.setAttribute("aria-expanded","true")}
btn.onclick=function(e){if(e&&e.preventDefault)e.preventDefault();var open=note.hidden;note.hidden=!open;btn.setAttribute("aria-expanded",open?"true":"false")}}}
function awSentAfter(bubble){var map=new Map();
for(var reply=bubble.nextSibling;reply;reply=reply.nextSibling){
if(!reply.classList)continue;
if(reply.classList.contains("ai"))break;
if(!reply.classList.contains("me")||["pend","guest","rwcut"].some(function(kind){return reply.classList.contains(kind)}))continue;
var lines=(reply.dataset.sendText||"").split(/\r?\n/);
for(var index=0;index<lines.length;index++){
var match=/^〔等你〕(第\d+条「[^」]+」：)(\S.*)$/.exec(lines[index]);if(!match)break;
map.set(match[1],{message:match[1]+match[2]})}}
return map}
function awNoteKey(s){return String(s||"").replace(/\s*[（(][^）)]*[）)]/g,"").replace(/^[A-D][.、）):：\s]+/,"").replace(/\s+/g,"").trim().toLowerCase()}
function awBareLetter(s){var m=/^([A-D])\.?$/i.exec(String(s||"").replace(/\s*[（(][^）)]*[）)]/g,"").trim());return m?m[1].toLowerCase():""}
function awBindNoteOpts(row,bubble,n,label,labs,rec,state){
if(state||!labs.length)return;
var hits=Object.create(null),hitCount=0;
row.querySelectorAll(".aw-nl").forEach(function(nl){
var txt=(nl.textContent||"").trim(),idx=txt.search(/[：:]/);
if(idx<=0)return;
var head=txt.slice(0,idx).trim(),hk=awNoteKey(head),hl=awBareLetter(head),hit=-1;
for(var i=0;i<labs.length;i++){
  var lk=awNoteKey(labs[i].text),ll=(labs[i].k||awBareLetter(labs[i].text)||"").toLowerCase();
  if((hk&&lk&&hk===lk)||(hl&&ll&&hl===ll)){hit=i;break}
}
if(hit<0)return;
if(!hits[hit]){hits[hit]=1;hitCount++}
var lab=labs[hit];
nl.classList.add("aw-nl-opt");
if(lab.k)nl.setAttribute("data-opt-k",lab.k+".");
if(hit===rec)nl.classList.add("rec");
nl.setAttribute("role","button");nl.setAttribute("tabindex","0");
nl.onclick=function(e){if(e&&e.preventDefault)e.preventDefault();if(e&&e.stopPropagation)e.stopPropagation();pdAddAw(bubble.dataset.id,n,awHead(row),label.textContent.trim(),lab.say)};
nl.onkeydown=function(e){if((e.key==="Enter"||e.key===" ")&&!(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)){e.preventDefault();nl.onclick(e)}};
});
if(hitCount===labs.length&&hitCount>=2)row.classList.add("aw-note-choices")}
function awRow(row,bubble,active,sentMap){var label=row.querySelector(".awbtn-label"),n=row.dataset.n||awNumber(awRowText(row));if(!n)return;
var key=JSON.stringify([P,bubble.dataset.id,n]),state=awStates[key];
if(!active&&!state&&!sentMap.size)return;
awBindDet(row);label=row.querySelector(".awbtn-label");
if(!label){label=awElement("span","awbtn-label");while(row.firstChild)label.appendChild(row.firstChild);row.appendChild(label)}
if(!row.dataset.opts){var o=awOpts(label.textContent);if(o.cut)label.innerHTML=label.innerHTML.replace(o.cut,"").trim();row.dataset.opts=JSON.stringify(o.opts);row.dataset.stem=awStem(o.stem||label.textContent.replace(/^\s*(?:[1-9]\d*[.、）)]|[①-⑨])\s*/,""))}
row.dataset.n=n;var answer=sentMap.get(awHead(row));
if(answer){state=answer;row.classList.add("aw-answered")}
if(!active&&(!state||state.pending))return;
if(active&&!state&&awTicked(row)===2){row.classList.add("aw-answered");return}
row._awKey=key;row.classList.add("awbtn-row");
var controls=awElement("span","awbtn-controls");row.appendChild(controls);
if(active&&!state&&awTicked(row)===1){awUndoRow(row,controls);return}
if(state&&!state.pending){row.classList.add("awbtn-sent");controls.appendChild(awElement("span","awbtn-status","已发「"+state.message+"」"));return}
var pk=active?pdFind(bubble.dataset.id,n):null;
if(pk){controls.appendChild(awElement("span","awbtn-status","已选「"+pk.reply+"」"));var un=awElement("button","awbtn-undo","取消");un.type="button";un.onclick=function(e){e.preventDefault();pdRemove(pk.id)};controls.appendChild(un);return}
var os=JSON.parse(row.dataset.opts).map(awUnmark),raw=JSON.parse(row.dataset.opts),lettered=os.length>2||os.some(function(x){return awBare(x)||/^[A-D][.、）):：\s]/.test(x)}),labs=os.map(function(x,i){return awLabel(x,i,lettered)}),rec=awRecIndex(label.textContent,raw,labs);  // 推荐项只认写明的说法，对不上就都不标
os.forEach(function(choice,i){var lab=labs[i],button=awElement("button",i===rec?"rec":"",lab.text);button.dataset.k=lab.k&&lab.k+". ";button.type="button";button.disabled=!!state;
button.onclick=function(e){e.preventDefault();pdAddAw(bubble.dataset.id,n,awHead(row),label.textContent.trim(),lab.say)};controls.appendChild(button);
if(i===rec&&!state)row._awRec={bid:bubble.dataset.id,n:n,head:awHead(row),text:label.textContent.trim(),say:lab.say,btn:button}});
if(active&&!state)awBindNoteOpts(row,bubble,n,label,labs,rec,state);
var other=awElement("button","awbtn-other","回复…");other.type="button";other.disabled=!!state;
function reply(at){var q=label.textContent.trim(),a={bid:bubble.dataset.id,n:n,head:awHead(row),text:q};  // 带 aw：浮层里回车直接发送，Shift+回车加入待发（引用条，不发送）
pdOpen({quote:q,value:"",must:true,aw:a,anchor:at.getBoundingClientRect(),onOk:function(v){var x=awNow(a);pdAddAw(x.bid,x.n,x.head,x.text,v)}})}
other.onclick=function(e){e.preventDefault();reply(other)};
if(active&&!state){awTap(row,label,reply);if(awActs(row,controls,bubble,label))return}
controls.appendChild(other)}  // 点整行就能回；没有「完成」「解释」的（分享页访客）才另放「回复…」

var awFoldMem={};
function awFoldKey(){return P?"tn-caw-"+P:""}
function awFoldPref(){var k=awFoldKey();if(!k)return false;if(k in awFoldMem)return awFoldMem[k];try{return localStorage.getItem(k)==="1"}catch(e){}return false}
function awFoldSave(v){var k=awFoldKey();if(k){awFoldMem[k]=v;try{localStorage.setItem(k,v?"1":"0")}catch(e){}}}  // 存储不可用时 awFoldMem 按 pane 兜底
function awFoldHas(){var k=awFoldKey();if(!k)return false;if(k in awFoldMem)return true;try{return localStorage.getItem(k)!==null}catch(e){}return false}
function awFoldWant(card){if(card.classList.contains("aw-old"))return card.dataset.awOldOpen!=="1";return awFoldHas()?awFoldPref():card.dataset.awnone==="1"}  // 历史轮次卡只认自己点没点开，不跟当前卡的偏好；当前卡没手动选过时，全是「无需操作」的卡片也默认收起
function awFoldApply(card,fold){card.classList.toggle("fold",fold);var b=card.querySelector(".awfold");if(b){b.setAttribute("aria-expanded",fold?"false":"true");b.textContent=fold?"展开":"收起"}}
function awFoldCards(){return c?c.querySelectorAll(".aw"):[]}  // 当前页所有在等你卡
function awFoldSync(fold){awFoldCards().forEach(function(card){if(!card.classList.contains("aw-old"))awFoldApply(card,fold)})}  // 改偏好立刻同步当前这份清单的卡，不等 poll；历史卡不跟
function awFold(card){if(!card||!card.querySelector("b"))return;var b=card.querySelector(".awfold");
if(!b){b=awElement("button","awfold","收起");b.type="button";b.dataset.awfold="1";var h=card.querySelector("b");card.insertBefore(b,h&&h.nextSibling)}
b.onclick=function(e){if(e&&e.preventDefault)e.preventDefault();if(e&&e.stopPropagation)e.stopPropagation();
var pin=typeof gap==="function"&&gap()<=80,top0=card.getBoundingClientRect?card.getBoundingClientRect().top:null,f=!card.classList.contains("fold");
if(card.classList.contains("aw-old")){card.dataset.awOldOpen=f?"0":"1";awFoldApply(card,f)}
else{awFoldSave(f);awFoldSync(f)}
if(c&&top0!==null&&card.getBoundingClientRect){var dy=card.getBoundingClientRect().top-top0;if(dy)c.scrollTop+=dy}
if(pin&&!f&&typeof down==="function"){var cb=c&&c.getBoundingClientRect&&c.getBoundingClientRect().bottom,kb=card.getBoundingClientRect&&card.getBoundingClientRect().bottom;if(!cb||!kb||kb>cb)down(false)}};  // 无论预存/动态都重绑，幂等；展开/收起同会话全部卡时锚住当前卡防跳滚
awFoldApply(card,awFoldWant(card))}
// 重画会先清掉选项按钮再画，内容短的那一瞬浏览器会把位置往上拽：画完放回动手前的位置，本来停在最底的补到底。
function awRefresh(){if(!c)return;if(typeof gap!=="function")return awDraw();var g0=gap(),t0=c.scrollTop;awDraw();if(g0>1){if(c.scrollTop!==t0)c.scrollTop=t0}else if(gap()>g0+1)down(false)}
function awDraw(){c.querySelectorAll(".awbtn-row").forEach(awClear);
var latest=awLatest(),lat=latest?awCards(latest):[];
awFoldCards().forEach(function(card){card.classList.toggle("aw-old",!!(latest&&lat.indexOf(card)<0));awItems(card).forEach(awBindDet);awMark(card);awFold(card)});  // 折展与详情不依赖回复表单：先给所有卡标历史态+套偏好+按钮
if(f&&t)awBubbles().forEach(function(bubble){if(!bubble.dataset.id)return;var cards=awCards(bubble);if(!cards.length)return;
var sentMap=awSentAfter(bubble);cards.forEach(function(card){var rows=awItems(card);
rows.forEach(function(row){row.classList.remove("aw-answered");if(card.tpHome)awClear(row);if(!row.classList.contains("awnone"))awRow(row,bubble,bubble===latest,sentMap)});
card.classList.toggle("aw-answered",rows.length>0&&rows.every(function(row){return row.classList.contains("aw-answered")}));
if(card.tpHome)awCardHead(card,bubble===latest?latest:null)})});
awFoldCards().forEach(function(card){awCardHead(card,f&&t&&lat.indexOf(card)>=0?latest:null)});awHist();awUntap();awHints()}
mounts.push(awRefresh);hooks.push(awRefresh);
"""
AWBTN_CSS += CARD_CSS + ACT_CSS + HIST_CSS
AWBTN_JS = REC_JS + CARD_JS + ACT_JS + FOLLOW_JS + HIST_JS + AWBTN_JS
