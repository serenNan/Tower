"""mirror_ui_input.py — 对话页输入框对齐终端 claude 的本地交互：↑↓ 翻历史、/ 指令面板（筛选/Tab/回车；开头打顿号也算）、
/model /clear /exit 发送前确认、! 开头拦截。INP_JS 并进 mirror_sessions_ui.JS 的闭包（共用 f / t / P / mounts）。
Esc 关面板走 window.tnEsc（mirror_keys 在输入框 Esc 时先问它）。"""
import json

from tower_app.features.web.chat.mirror_slash import DANGER

INP_CSS = """.slp{list-style:none;margin:6px __COL__ 0;padding:4px;max-height:min(40vh,320px);overflow-y:auto;background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--sh)}
.slp[hidden]{display:none}.slp li{display:flex;gap:10px;align-items:baseline;padding:8px 12px;border-radius:9px;cursor:pointer;font-size:14px}
.slp li b{flex:none;font-family:var(--mono);font-weight:600}.slp li.px b{font-family:inherit}.slp li .d{flex:1;min-width:0;color:var(--mute);font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.slp li .k{flex:none;color:var(--faint);font-size:11.5px}.slp li .dg{flex:none;color:var(--old);font-size:11.5px;font-weight:600}
.slp li[aria-selected=true]{background:var(--sel)}.slp .no{color:var(--mute);cursor:default}"""

INP_JS = """
// ---- 输入框对齐终端：↑↓ 历史、/ 指令面板、危险指令确认、! 拦截 ----
var inD=%s,inCache={},inH={},inHi=-1,inStash="",inP=null,inC=null,inL=[],inI=0,inPrev="",inMore;  // inMore(筛选字) -> {top,tail}：插件往面板里加的条目 {name,desc,tag,pick}，排在指令前 / 后。插件脚本排在这段前面，这里不能给初值，给了就把它清掉
function inGet(u){return fetch(u,{credentials:"same-origin"}).then(function(r){return r.ok?r.json():null}).catch(function(){return null})}
function inItems(){var p=P,e=inCache[p];if(e&&Date.now()-e.t<60000)return Promise.resolve(e.a);
return inGet("/s/"+encodeURIComponent(p)+"/slash").then(function(d){if(d)inCache[p]={t:Date.now(),a:d.items};return d?d.items:(e?e.a:[])})}
function inFilt(all,q){q=q.toLowerCase();if(!q)return all.slice();var pre=[],sub=[];all.forEach(function(i){var n=i.name.toLowerCase();if(n.indexOf(q)===0)pre.push(i);else if(n.indexOf(q)>0)sub.push(i)});
function by(a,b){return a.name<b.name?-1:a.name>b.name?1:0}return pre.sort(by).concat(sub.sort(by))}
function inOpen(){return !!inP&&!inP.hidden}
function inShut(){if(inP)inP.hidden=true}
function inFire(){t.dispatchEvent(new Event("input",{bubbles:true}))}
function inPaint(){inP.innerHTML="";if(!inL.length){var n=document.createElement("li");n.className="no";n.textContent="没有匹配的指令";inP.appendChild(n);return}
inL.forEach(function(s,i){var li=document.createElement("li"),b=document.createElement("b"),d=document.createElement("span");li.setAttribute("role","option");li.setAttribute("aria-selected",i===inI?"true":"false");
b.textContent=(s.pick?"":"/")+s.name;if(s.pick)li.className="px";d.className="d";d.textContent=s.desc||"";li.appendChild(b);li.appendChild(d);
if(s.pick){if(s.tag){var x=document.createElement("small");x.className="k";x.textContent=s.tag;li.appendChild(x)}}else if(s.danger){var g=document.createElement("em");g.className="dg";g.textContent="发送前确认";li.appendChild(g)}else if(s.kind!=="builtin"){var k=document.createElement("small");k.className="k";k.textContent=s.kind==="skill"?"skill":"自定义";li.appendChild(k)}
li.addEventListener("mousedown",function(e){e.preventDefault();inPick(s)});inP.appendChild(li)});
var c0=inP.children[inI];if(c0&&c0.scrollIntoView)c0.scrollIntoView({block:"nearest"})}
function inPick(s){if(s.pick){inShut();s.pick();return}t.value="/"+s.name+" ";t.setSelectionRange(t.value.length,t.value.length);inShut();inFire();t.focus()}
// 中文输入法下按 / 出来的是顿号：空框里打进去的「、」就当成 /。正在拼字时不动，等它落定；粘贴、删字剩下的「、」是正文，不动
function inSlash(e){if(inPrev||!/^、[^\\s]*$/.test(t.value)||e&&(e.isComposing||e.inputType&&!/^insert(?!From(Paste|Drop|Yank))/.test(e.inputType)))return;var n=t.selectionStart;t.value="/"+t.value.slice(1);t.setSelectionRange(n,n);inFire()}
function inList(all,q){var l=inFilt(all,q),m=inMore?.(q.toLowerCase());if(!m)return l;  // 指令名已经打全的，先认指令
return l.some(function(s){return s.name.toLowerCase()===q.toLowerCase()})?l.concat(m.top,m.tail):m.top.concat(l,m.tail)}
function inSync(e){if(!inP)return;inSlash(e);var m=/^\\/([^\\s]*)$/.exec(t.value);if(!m){inShut();return}var q=m[1],p0=P;
inItems().then(function(all){if(p0!==P||t.value.charAt(0)!=="/"||!/^\\/[^\\s]*$/.test(t.value))return;var q=t.value.slice(1),l=inList(all,q);if(l.length!==inL.length||!inL.every(function(x,i){return x.name===l[i].name&&!x.pick===!l[i].pick&&!x.weak===!l[i].weak}))inI=l.length&&l[0].weak?-1:0;  // weak：只是正文里有，要自己按方向键选，不抢回车
inL=l;inP.hidden=false;inPaint()})}
function inCard(h,s,ok,cb){inC.querySelector("p").textContent=h;inC.querySelector("small").textContent=s;var bs=inC.querySelectorAll("button");bs[0].textContent=ok?"取消":"知道了";bs[1].style.display=ok?"":"none";bs[1].textContent="确认发送";
bs[0].onclick=function(){inC.hidden=true;t.focus()};bs[1].onclick=function(){inC.hidden=true;f.dataset.ok="1";f.requestSubmit()};inC.hidden=false;
if(ok)bs[1].focus();else bs[0].focus()}
var inWARN={model:["发送 /model？","会把模型写进全局设置 settings.json，之后所有新会话的默认模型都会变。"],
clear:["发送 /clear？","会清空这个会话的上下文、开一段新对话；旧对话还能用 /resume 找回。"],exit:["发送 /exit？","会退出这个 claude 会话，进程结束，网页上没法再接着聊。"]};
inWARN.reset=inWARN.new=inWARN.clear;inWARN.quit=inWARN.exit;
window.tnEsc=function(e){if(inC&&!inC.hidden){inC.hidden=true;e.preventDefault();e.stopImmediatePropagation();return true}
if(inOpen()){inShut();e.preventDefault();e.stopImmediatePropagation();return true}return false};
function inHist(go){var p0=P;if(inH[p0])return go(inH[p0]);inGet("/s/"+encodeURIComponent(p0)+"/hist").then(function(d){if(p0!==P)return;inH[p0]=d?d.h:[];go(inH[p0])})}
function inNav(up){inHist(function(h){if(!h.length)return;if(inHi<0){if(!up)return;inStash=t.value;inHi=h.length}
var n=inHi+(up?-1:1);if(n<0)n=0;if(n>=h.length){inHi=-1;t.value=inStash}else{inHi=n;t.value=h[n]}t.setSelectionRange(t.value.length,t.value.length);inFire()})}
mounts.push(function(){if(!f||!t)return;inHi=-1;inStash="";inL=[];inI=0;
inP=document.createElement("ul");inP.className="slp";inP.id="slp";inP.hidden=true;inP.setAttribute("role","listbox");f.parentNode.insertBefore(inP,f);
inC=document.createElement("div");inC.className="cfm";inC.id="icf";inC.hidden=true;inC.innerHTML='<p></p><small></small><div class="row"><button type="button" class="ab sec"></button><button type="button" class="ab danger"></button></div>';f.parentNode.insertBefore(inC,f);
t.addEventListener("beforeinput",function(e){if(!e.isComposing&&!/Composition/.test(e.inputType))inPrev=t.value});t.addEventListener("compositionstart",function(){inPrev=t.value});t.addEventListener("input",inSync);t.addEventListener("compositionend",function(){setTimeout(inSync,0)});t.addEventListener("blur",function(){setTimeout(function(){if(document.activeElement!==t)inShut()},150)});
t.addEventListener("keydown",function(e){if(e.isComposing||e.keyCode===229)return;var k=e.key,mod=e.shiftKey||e.altKey||e.metaKey||e.ctrlKey;
if(inOpen()&&!mod){var s=inL[inI];
if(k==="ArrowDown"||k==="ArrowUp"){if(inL.length){e.preventDefault();e.stopImmediatePropagation();inI=inI<0?(k==="ArrowDown"?0:inL.length-1):(inI+(k==="ArrowDown"?1:inL.length-1))%%inL.length;inPaint()}return}
if(k==="Tab"&&s){e.preventDefault();e.stopImmediatePropagation();inPick(s);return}
if(k==="Enter"){if(s&&(s.pick||t.value.trim()!=="/"+s.name)){e.preventDefault();e.stopImmediatePropagation();inPick(s)}else inShut();return}}
if(mod||(k!=="ArrowUp"&&k!=="ArrowDown")||t.selectionStart!==t.selectionEnd)return;
if(k==="ArrowUp"?t.value.slice(0,t.selectionStart).indexOf("\\n")>=0:t.value.slice(t.selectionEnd).indexOf("\\n")>=0)return;  // 多行：先在行间移光标，到首/末行再翻历史
if(k==="ArrowDown"&&inHi<0)return;e.preventDefault();inNav(k==="ArrowUp")},true);
f.addEventListener("submit",function(e){if(f.dataset.ok){delete f.dataset.ok;inHi=-1;delete inH[P];inShut();return}var v=t.value.trim(),m=/^\\/(\\S+)/.exec(v);
if(f.dataset.codex==="1"){inHi=-1;delete inH[P];inShut();return}
if(v.charAt(0)==="!"){e.preventDefault();e.stopImmediatePropagation();inCard("这条消息没发出去","以 ! 开头的话，终端会当成 shell 命令直接执行，网页不转发。去掉开头的 ! 再发，或到 Mac 上输入。",false);return}
var w=m&&inD.indexOf(m[1].toLowerCase())>=0&&inWARN[m[1].toLowerCase()];if(w){e.preventDefault();e.stopImmediatePropagation();inCard(w[0],w[1],true);return}
inHi=-1;delete inH[P];inShut()},true)});""" % json.dumps(list(DANGER))
