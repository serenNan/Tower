"""「在等你」每条：点整行回复，末尾两个极简无框图标按钮（并进 mirror_ui_awbtn 的 JS）：
完成（✓）：自己已经办完了，当场划掉、不给会话发话；原地留几秒「已完成 · 撤销」再收起。键和作废规则见 awaiting_done。
解释（?）：点一下就把这条连同固定问法发出去，走浮层回车那条「只发这一条」的链路，草稿、附件、待发列表不动。
服务端没给 awdone（分享页访客）就两个都不出。"""
# 整行是「回复」的点按区（悬停淡底提示），末尾「完成」「解释」用极简无框线性图标，去掉多余边框和独立行占位
ACT_CSS = """
.aw .aw-tap{position:relative;isolation:isolate;cursor:pointer}
.aw .aw-tap::before{content:"";position:absolute;z-index:-1;inset:2px -8px;border-radius:8px}
.aw .aw-tap:active:not(:has(button:active,a:active))::before{background:color-mix(in srgb,var(--fg) 7%,transparent)}
@media(hover:hover){.aw .aw-tap:hover:not(:has(button:hover,a:hover))::before{background:color-mix(in srgb,var(--fg) 4%,transparent)}}
.aw .aw-tap>.awbtn-label:focus-visible,.aw .aw-tap .aw-head>.awbtn-label:focus-visible{outline:2px solid var(--you);outline-offset:2px;border-radius:6px}
.aw .awbtn-controls .awbtn-acts{display:inline-flex;flex:none;align-items:center;gap:2px;margin:0 var(--orb-gap,0px) 0 auto}
.aw .awbtn-controls .awbtn-acts button{display:inline-flex;align-items:center;justify-content:center;min-height:28px;padding:0;border:0;border-radius:var(--r-sm,8px);background:transparent;color:var(--faint);font-size:12.5px;font-weight:500;white-space:nowrap;cursor:pointer;transition:background-color .12s,color .12s}
.aw .awbtn-controls .awbtn-acts button::before{content:none}
.aw .awbtn-controls .awbtn-acts button.awbtn-ic{width:28px;height:28px;min-height:28px;padding:0;font-size:0}
.aw .awbtn-controls .awbtn-acts button.awbtn-ic svg{width:15px;height:15px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.aw .awbtn-controls .awbtn-acts button.awbtn-back{width:auto;padding:0 6px;color:var(--you)}
.aw .awbtn-controls .awbtn-acts .awbtn-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.aw .awbtn-controls .awbtn-acts button:hover:not(:disabled){background:transparent;color:var(--faint)}
@media(hover:hover){.aw .awbtn-controls .awbtn-acts button:hover:not(:disabled){background:color-mix(in srgb,var(--fg) 8%,transparent);color:var(--fg)}
.aw .awbtn-controls .awbtn-acts button.awbtn-done:hover:not(:disabled){background:color-mix(in srgb,var(--run) 14%,transparent);color:var(--run)}
.aw .awbtn-controls .awbtn-acts button.awbtn-ask:hover:not(:disabled){background:color-mix(in srgb,var(--oth) 14%,transparent);color:var(--oth)}}
.aw .awbtn-controls .awbtn-acts button:active:not(:disabled){background:color-mix(in srgb,var(--fg) 10%,transparent);color:var(--fg)}
.aw .awbtn-controls .awbtn-acts button:disabled{opacity:.38;cursor:default}
.aw .aw-ticked.awbtn-sent{opacity:1}.aw .aw-ticked .awbtn-label{color:var(--faint)}
/* 没有选项的那条（你做）双端都把极简图标放到文字右侧同行，不再单独占一行；用 :where 压低优先级，不盖过收起/已回复隐藏规则 */
.tpa .awbtn-row:where(:not(.aw-answered)):where(.aw-ticked,:has(>.awbtn-controls>.awbtn-acts:only-child)){display:flex!important;flex-wrap:wrap;align-items:flex-start;gap:4px 8px}
.tpa .awbtn-row:where(:not(.aw-answered)):where(.aw-ticked,:has(>.awbtn-controls>.awbtn-acts:only-child))>:is(.awbtn-label,.aw-head){flex:1 1 180px;width:auto;min-width:0}
.tpa .awbtn-row:where(:not(.aw-answered)):where(.aw-ticked,:has(>.awbtn-controls>.awbtn-acts:only-child))>.aw-note{order:1;flex-basis:100%;margin-top:0}
.tpa .awbtn-row:where(:not(.aw-answered)):where(.aw-ticked,:has(>.awbtn-controls>.awbtn-acts:only-child))>.awbtn-controls{flex:none;margin:-2px 0 0 auto}
@media(max-width:600px),(pointer:coarse){.aw .awbtn-controls .awbtn-acts{gap:0}.aw .awbtn-controls .awbtn-acts button.awbtn-ic{width:40px;height:40px;min-height:40px;margin:-4px 0}.aw .awbtn-controls .awbtn-acts button.awbtn-ic svg{width:17px;height:17px}.aw .awbtn-controls .awbtn-acts button.awbtn-back{min-height:40px;padding:0 10px;font-size:13px}}
@media(max-width:600px){.aw .awbtn-controls{gap:6px}.aw .awbtn-controls button:not(.awbtn-other):not(.awbtn-undo):not(.awbtn-ic):not(.awbtn-back){padding:0 11px}}
"""

ACT_JS = r"""
var awD=null,awTicks=Object.create(null),awAsked=Object.create(null),awPosts=Promise.resolve(),AW_UNDO=6000,
AW_WHY="解释一下这条是在说什么：是什么事、为什么要我来、选了会怎样。用大白话讲，先别动手；讲完把这条原样留在「在等你」里。";
// awD：服务端给的已划掉的键（null=没有这项功能）；awTicks：刚在本页点过、服务端还没确认或还在撤销期内的，优先于 awD
function awTickId(row){return P+"|"+row.dataset.ak}
function awTicked(row){if(!awD||!row.dataset.ak)return 0;var s=awTicks[awTickId(row)];
if(s)return s.on?(s.hold?1:2):0;return awD.indexOf(row.dataset.ak)>=0?2:0}  // 0 没划掉，1 刚划掉还能撤销，2 收起
function awPaint(){var pin=typeof gap==="function"&&gap()<=80;awRefresh();if(typeof tpPaint==="function")tpPaint();if(pin&&typeof down==="function")down(false)}
function awSay(x){if(typeof note!=="undefined"&&note)note.textContent=x}
function awTick(row,on){var id=awTickId(row),pane=P,k=row.dataset.ak,s;
function settle(){if(awTicks[id]===s&&s.ok&&!s.hold)delete awTicks[id]}
function put(ticked,ok){var one=s=awTicks[id]={on:ticked,hold:ticked,ok:ok};if(ticked)setTimeout(function(){one.hold=false;settle();awPaint()},AW_UNDO)}
put(on,false);
awPosts=awPosts.then(function(){return fetch("/s/"+encodeURIComponent(pane)+"/aw-done",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":f.dataset.tok},body:JSON.stringify({key:k,on:on})})})
.then(function(r){if(!r.ok)throw r.status;return r.json()}).then(function(d){if(P===pane)awD=d.done;s.ok=true;settle()})
.catch(function(){if(awTicks[id]===s){if(on)delete awTicks[id];else put(true,true)}  // 没撤销成：服务端仍是已划掉，把「撤销」再留几秒，别让整行消失
if(P===pane){awSay(on?"没划掉，请再点一次「完成」":"没撤销成，请再点一次「撤销」");awPaint()}});awPaint()}
function awUndoRow(row,controls){row.classList.add("awbtn-sent");row.classList.add("aw-ticked");controls.appendChild(awElement("span","awbtn-status","已完成"));
var box=awElement("span","awbtn-acts"),un=awElement("button","awbtn-back","撤销");un.type="button";un.onclick=function(e){e.preventDefault();awTick(row,false)};box.appendChild(un);controls.appendChild(box)}
function awAsk(row,label,id){if(ppBlocked()){awSay(ppFail());return}
var q=[label.textContent.trim()].concat(Array.from(row.querySelectorAll(".aw-nl")).map(function(x){return x.textContent.trim()})).join("\n");
if(ppSolo(function(x){return x.kind==="quote"&&x.text===q&&x.reply===AW_WHY},function(){pdAddQuote(q,AW_WHY)})){awAsked[id]=true;awPaint()}else awSay(ppFail())}
// 点整行（按钮、链接除外）弹出回复框；正在选字、或这一下只是点外面收起回复框的，不弹
function awTap(row,label,reply){row.classList.add("aw-tap");awTapped.push(label);
row.onpointerdown=function(){row._awHold=ppOpen()};
row.onclick=function(e){var hold=row._awHold,s=window.getSelection&&window.getSelection();row._awHold=false;
if(hold||e.defaultPrevented||(e.target&&e.target.closest&&e.target.closest("button,a"))||(s&&!s.isCollapsed))return;reply(row)};
label.setAttribute("tabindex","0");label.setAttribute("role","button");label.setAttribute("title","点这一行回复");
label.onkeydown=function(e){if((e.key==="Enter"||e.key===" ")&&e.target===label&&!(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)){e.preventDefault();reply(row)}}}
// 重画完再收：处理完的条目撤掉「点这一行回复」。不能在重画前先撤，浏览器一撤 tabindex 就丢键盘焦点
var awTapped=[];
function awUntap(){awTapped=awTapped.filter(function(l,i,all){if(all.indexOf(l)!==i||!l.isConnected)return false;if(l.closest(".aw-tap"))return true;
l.onkeydown=null;["tabindex","role","title"].forEach(function(k){l.removeAttribute(k)});return false})}
function awSvg(paths){if(typeof document.createElementNS!=="function")return null;
var ns="http://www.w3.org/2000/svg",s=document.createElementNS(ns,"svg");s.setAttribute("viewBox","0 0 24 24");s.setAttribute("aria-hidden","true");
paths.forEach(function(p){var e=document.createElementNS(ns,p[0]);for(var k in p[1])e.setAttribute(k,p[1][k]);s.appendChild(e)});return s}
function awIconBtn(cls,text,paths){var b=awElement("button",cls+" awbtn-ic"),sr=awElement("span","awbtn-sr",text),ic=awSvg(paths);
b.type="button";b.setAttribute("aria-label",text);if(ic)b.appendChild(ic);b.appendChild(sr);return b}
function awActs(row,controls,bubble,label){if(!awD||!row.dataset.ak)return false;
var id=P+"|"+bubble.dataset.id+"|"+row.dataset.ak,
done=awIconBtn("awbtn-done","完成",[["path",{d:"M5 13l4 4L19 7"}]]),
ask=awIconBtn("awbtn-ask",awAsked[id]?"已问":"解释",[["circle",{cx:"12",cy:"12",r:"9"}],["path",{d:"M9.5 9.5a2.5 2.5 0 0 1 5 .5c0 1.6-2.5 2-2.5 3.5"}],["circle",{cx:"12",cy:"17.2",r:".7",fill:"currentColor",stroke:"none"}]]);
done.title="完成：划掉这条，不打扰会话";ask.title=awAsked[id]?"已发问，等回复解释":"解释：让它用大白话讲清楚这条";
ask.disabled=!!awAsked[id];done.onclick=function(e){e.preventDefault();awTick(row,true)};ask.onclick=function(e){e.preventDefault();awAsk(row,label,id)};
var box=awElement("span","awbtn-acts");box.appendChild(done);box.appendChild(ask);controls.appendChild(box);return true}
mounts.push(function(){var w=document.getElementById&&document.getElementById("tpw"),v=w&&w.dataset.awd;awD=typeof v==="string"?v.split(" ").filter(Boolean):null});
hooks.push(function(d){if(d&&Array.isArray(d.awdone))awD=d.awdone});
"""
