"""「在等你」的历史清理（并进 mirror_ui_awbtn 的 JS，共用 awLists/awHas/awFace/awTicked/awElement）：
整段对话只露最近一份清单的卡片，更早的全隐藏（DOM 留着，回复认号还要用）；别的会话和用户自己消息里抄的清单不归这里管。
最近一份比上一份少了、又没在页面上回过或划掉的，在它底下留一行「上轮有 N 件没再列」，点开可看，卡片收起时也留着；再来一份清单就跟着换掉，不累积。
同一件按整句认，换了说法的算没再列：宁可多提示，不替用户判断。"""
from tower_app.features.web.core import mirror_ui_lineicon as lineicon

HIST_CSS = """.aw.aw-gone{display:none!important}
.aw-drop{flex-basis:100%;margin-top:6px;color:var(--mute);font-size:13px}
.aw>.aw-drop{border-top:1px solid var(--line);padding-top:4px}
.aw-drop>button{display:flex;align-items:center;gap:6px;min-height:30px;padding:0 6px 0 0;border:0;border-radius:var(--r-sm,8px);background:none;color:var(--mute);font:inherit;cursor:pointer}
.aw-drop>button::before{__CHEV__;flex:none;transition:transform .12s}
.aw-drop>button[aria-expanded="true"]::before{transform:rotate(90deg)}
.aw-drop>button:hover{color:var(--fg)}
.aw-drop>button:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.aw-drop>div{padding:0 0 4px 20px;line-height:1.5;overflow-wrap:anywhere}
.aw-drop>div[hidden]{display:none}
.aw-drop p{margin:4px 0}
@media(max-width:600px),(pointer:coarse){.aw-drop>button{min-height:40px}}
""".replace("__CHEV__", lineicon.css('<path d="M9 6l6 6-6 6"/>', "14px"))

HIST_JS = r"""
var awDropOpen="";  // 点开的是哪一份提示；气泡被轮询整块换掉后照样保持展开
function awDropTexts(prev,now){return prev?prev.rows.filter(function(r){return!r.classList.contains("awnone")&&!r.classList.contains("aw-answered")&&!r.classList.contains("awbtn-sent")&&!r.dataset.awfin})
.map(function(r){return awStrip(awFace(r).text)}).filter(function(x){return!awHas(now,x).length}):[]}
function awDropBox(texts,key){var box=awElement("div","aw-drop"),btn=awElement("button","","上轮有 "+texts.length+" 件没再列"),list=awElement("div","");
box.dataset.key=key;btn.type="button";texts.forEach(function(x){list.appendChild(awElement("p","",x))});
function show(on){list.hidden=!on;btn.setAttribute("aria-expanded",on?"true":"false")}
btn.onclick=function(e){e.preventDefault();var pin=typeof gap==="function"&&gap()<=80,on=list.hidden;awDropOpen=on?key:"";show(on);if(pin&&on&&typeof down==="function")down(false)};
show(awDropOpen===key);box.appendChild(btn);box.appendChild(list);return box}
function awHist(){var ls=awLists("",2),now=ls[ls.length-1],prev=ls[ls.length-2],texts=now?awDropTexts(prev,now):[],
key=now?JSON.stringify([P,now.b.dataset.id,texts]):"",home=now&&(now.cards.filter(function(x){return!x.classList.contains("aw-answered")}).pop()||now.b.querySelector(".in")||now.b),kept=false;
awFoldCards().forEach(function(x){var b=(x.tpHome||x).closest(".b");x.classList.toggle("aw-gone",!!now&&!!b&&b.classList.contains("ai")&&now.cards.indexOf(x)<0)});
// 划掉的标记下一轮就作废，趁还在时记到行上，免得办完的又被提示
if(now)now.rows.forEach(function(r){if(awTicked(r))r.dataset.awfin="1";else delete r.dataset.awfin});
c.querySelectorAll(".aw-drop").forEach(function(x){if(x.parentNode!==home)x.remove()});
if(home)home.querySelectorAll(".aw-drop").forEach(function(x){if(!kept&&texts.length&&x.dataset.key===key)kept=true;else x.remove()});
if(texts.length&&!kept)home.appendChild(awDropBox(texts,key))}
"""
