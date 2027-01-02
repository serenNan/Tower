"""ui.py — 输入框开头打 /（顿号「、」也算）时，常用词排在指令前面：选中填进输入框、不发送；最后一行进管理弹窗。
面板、上下键、回车都是输入框自己的（mirror_ui_input），这里只经 inMore 往里加条目。"""
import json

from tower_app.features.web.core import mirror_icons as icons

CSS = """
.ph-b svg{flex:none;width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.ph-b{display:inline-flex;align-items:center;justify-content:center;gap:5px;flex:none;height:32px;padding:0 13px;border:0;border-radius:var(--r-sm);background:color-mix(in srgb,var(--fg) 8%,var(--card));color:var(--fg);font:500 var(--fz-s)/1 var(--sans);white-space:nowrap;cursor:pointer}
.ph-b:hover:not(:disabled){background:color-mix(in srgb,var(--fg) 14%,var(--card))}.ph-b:disabled{opacity:.5;cursor:default}
.ph-b.pri{background:var(--fg);color:var(--bg);font-weight:600}.ph-b.pri:hover:not(:disabled){background:color-mix(in srgb,var(--fg) 86%,var(--bg))}
.ph-b.ic{width:32px;padding:0}.ph-b.sure{color:var(--old)}
.ph-win :is(button,input,textarea):focus-visible{outline:2px solid var(--fg);outline-offset:1px}
.ph-veil{position:fixed;inset:0;z-index:950;display:flex;align-items:center;justify-content:center;padding:20px;background:rgba(0,0,0,.42)}
html:has(>body>.ph-veil)>tower-voice{visibility:hidden}  /* 语音小球在最上层，会压住字 */
.ph-win{width:min(480px,100%);max-height:100%;overflow-y:auto;padding:16px 18px 18px;box-sizing:border-box;border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card);color:var(--fg);box-shadow:var(--sh);font:400 var(--fz-s)/1.5 var(--sans)}
.ph-t{display:flex;align-items:center;justify-content:space-between;min-height:32px;margin-bottom:4px}.ph-t h3{margin:0;font:600 var(--fz-h)/1.4 var(--sans)}
.ph-r{display:flex;align-items:center;gap:6px;padding:8px 0;border-bottom:1px solid var(--line)}.ph-r div{flex:1;min-width:0}
.ph-r b,.ph-r small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ph-r b{font-weight:600}.ph-r small{color:var(--mute);font-size:var(--fz-xs)}
.ph-f{display:block;margin-top:12px;color:var(--mute);font-size:var(--fz-xs)}
.ph-f :is(input,textarea){display:block;width:100%;margin-top:5px;padding:8px 11px;box-sizing:border-box;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg);color:var(--fg);font:400 var(--fz-s)/1.5 var(--sans);resize:none}
.ph-f textarea{height:130px}.ph-f ::placeholder{color:var(--mute);opacity:1}
.ph-e{min-height:18px;margin-top:8px;color:var(--old);font-size:var(--fz-xs)}.ph-end{display:flex;justify-content:flex-end;gap:8px;margin-top:8px}
.ph-no{padding:16px 0;color:var(--mute)}
@media (max-width:820px),(pointer:coarse){.ph-b{height:40px}.ph-b.ic{width:40px}.ph-f :is(input,textarea){font-size:16px}}
@media (max-width:600px){.ph-veil{padding:0;align-items:flex-end}.ph-win{width:100%;border-width:1px 0 0;border-radius:var(--r-lg) var(--r-lg) 0 0;padding-bottom:calc(16px + env(safe-area-inset-bottom))}.ph-end .ph-b{flex:1}}
"""

_ICONS = json.dumps({"add": icons.svg("plus"), "edit": icons.svg("pencil"), "del": icons.svg("trash-2"), "x": icons.svg("x")})

JS = r"""
(function(){var IC=__ICONS__,rows=null,list=[],at=0,win=null,from=null;
function el(t,c,x){var e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e}
function btn(x,c,run,ic,label){var b=el("button","ph-b"+(c?" "+c:""),x);b.type="button";if(ic)b.insertAdjacentHTML("afterbegin",IC[ic]);if(label){b.setAttribute("aria-label",label);b.title=label}b.onclick=function(e){run(b,e)};return b}
function call(path,body){return fetch("/phrases/"+path,body?{method:"POST",credentials:"same-origin",cache:"no-store",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify(body)}:{credentials:"same-origin",cache:"no-store"})
.then(function(r){return r.text().then(function(raw){var d={};try{d=JSON.parse(raw)}catch(e){}if(!r.ok||!d.rows)throw new Error(d.error||(r.status===403?"页面凭证已更新，请刷新后重试":"没办成，请稍后再试"));rows=d.rows;at=Date.now();list=rows.map(function(r){return{name:r.name,desc:r.text.replace(/\s+/g," "),tag:"常用词",pick:function(){put(r.text)}}});return rows})},function(){throw new Error("网络不通，请稍后再试")})}
var more={name:"管理常用词",desc:"新加、修改、删除",pick:function(){put("");call("list").then(manage).catch(function(x){open("常用词",function(w){var e=el("div","ph-e",x.message);e.setAttribute("role","alert");w.appendChild(e)}).querySelector("button").focus({preventScroll:true})})}};
function put(text){t.value=text;t.setSelectionRange(text.length,text.length);t.dispatchEvent(new Event("input",{bubbles:true}));t.focus()}
// 短名对得上的排指令前；只是正文里有的排最后，免得抢了指令的回车
inMore=function(q){if(!rows||Date.now()-at>30000){at=Date.now();call("list").then(function(){if(inOpen())inSync()}).catch(function(){})}
var top=list.filter(function(r){return r.name.toLowerCase().indexOf(q)>=0}),tail=q.length>1?list.filter(function(r){return top.indexOf(r)<0&&r.desc.toLowerCase().indexOf(q)>=0}).map(function(r){return{name:r.name,desc:r.desc,tag:r.tag,pick:r.pick,weak:true}}):[];
if(more.name.indexOf(q)>=0)top=top.concat(more);return{top:top,tail:tail}};
function close(){if(!win)return;win.remove();win=null;if(from&&from.isConnected)from.focus({preventScroll:true});from=null}
function open(title,body){if(!win){from=t;win=el("div","ph-veil");win.onclick=function(e){if(e.target===win)close()};document.body.appendChild(win)}win.textContent="";var w=el("div","ph-win");w.setAttribute("role","dialog");w.setAttribute("aria-modal","true");w.setAttribute("aria-label",title);
var h=el("div","ph-t");h.appendChild(el("h3","",title));h.appendChild(btn("","ic",close,"x","关闭"));w.appendChild(h);body(w);win.appendChild(w);return w}
function manage(){open("常用词",function(w){if(!rows.length)w.appendChild(el("div","ph-no","还没有常用词"));
var e=el("div","ph-e");e.setAttribute("role","alert");rows.forEach(function(r){var x=el("div","ph-r"),d=el("div");d.appendChild(el("b","",r.name));d.appendChild(el("small","",r.text.replace(/\s+/g," ")));x.appendChild(d);x.appendChild(btn("","ic",function(){edit(r)},"edit","修改「"+r.name+"」"));
x.appendChild(btn("","ic",function(b){if(!b.dataset.sure){b.dataset.sure="1";b.className="ph-b sure";b.textContent="确定删除";return}b.disabled=true;call("delete",{id:r.id}).then(function(){if(win)manage()}).catch(function(x){b.disabled=false;e.textContent=x.message})},"del","删除「"+r.name+"」"));w.appendChild(x)});
w.appendChild(e);var end=el("div","ph-end");end.appendChild(btn("新加一条","pri",function(){edit(null)},"add"));w.appendChild(end)}).querySelector(".ph-end button").focus({preventScroll:true})}
function edit(r){open(r?"修改常用词":"新加常用词",function(w){var n=el("input"),b=el("textarea"),f1=el("label","ph-f","短名（选的时候看这个）"),f2=el("label","ph-f","填进输入框的内容"),e=el("div","ph-e");e.setAttribute("role","alert");
n.maxLength=12;n.placeholder="比如：收尾";n.value=r?r.name:"";b.maxLength=4000;b.placeholder="整段话，可以换行";b.value=r?r.text:"";f1.appendChild(n);f2.appendChild(b);w.appendChild(f1);w.appendChild(f2);w.appendChild(e);
function ok(){if(!n.value.trim())return n.focus();if(!b.value.trim())return b.focus();yes.disabled=true;call("save",{id:r?r.id:"",name:n.value,text:b.value}).then(function(){if(win)manage()}).catch(function(x){yes.disabled=false;e.textContent=x.message})}
n.onkeydown=function(ev){if(ev.key==="Enter"&&!ev.isComposing&&ev.keyCode!==229){ev.preventDefault();ok()}};
var end=el("div","ph-end"),yes=btn("保存","pri",ok);end.appendChild(btn("取消","",manage));end.appendChild(yes);w.appendChild(end);setTimeout(function(){n.focus({preventScroll:true})},0)})}
mounts.push(close);
window.addEventListener("keydown",function(e){if(!win)return;if(e.key==="Escape"&&!e.isComposing){e.preventDefault();e.stopImmediatePropagation();close()}
else if(e.key==="Tab"){var q=[].slice.call(win.querySelectorAll("button:not(:disabled),input,textarea")),i=q.indexOf(document.activeElement);e.preventDefault();q[(i+(e.shiftKey?-1:1)+q.length)%q.length].focus()}},true)})();
""".replace("__ICONS__", _ICONS)
