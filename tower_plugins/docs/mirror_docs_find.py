"""mirror_docs_find.py — 阅读器内的页内查找：API 是不依赖阅读器的纯 DOM 脚本（TnFind.run/step/clear 作用在传入的 document 上，
Playwright 测试直接注入它），BAR_JS 管查找条（开关、输入、上下跳）；命中在折叠块里会先展开。"""

API = r"""
var TnFind=(function(){
function sty(d){if(d.getElementById("fnd-css"))return;var s=d.createElement("style");s.id="fnd-css";
s.textContent="mark.fnd{background:#fde047;color:#111;border-radius:2px;padding:0 1px}mark.fnd.cur{background:#f97316;color:#fff;outline:2px solid #f97316}";d.head.appendChild(s)}
function hold(d,on){try{var v=d.defaultView.tnDv;if(v)v.hold(on)}catch(e){}}  // 改动对比的标注会把字切碎、还夹着划掉的旧字：查的时候先收起，关掉再标回来
function wipe(d){[].slice.call(d.querySelectorAll("mark.fnd")).forEach(function(m){var p=m.parentNode;p.replaceChild(d.createTextNode(m.textContent),m);p.normalize()})}
function clear(d){wipe(d);hold(d,false)}
function run(d,q){wipe(d);var n=0;q=String(q||"");hold(d,!!q);if(!q||!d.body)return 0;sty(d);var lq=q.toLowerCase(),w=d.createTreeWalker(d.body,4),a=[],x;
while(x=w.nextNode()){var p=x.parentElement;if(p&&!p.closest("script,style,noscript,textarea,mark.fnd")&&x.nodeValue.toLowerCase().indexOf(lq)>=0)a.push(x)}
a.forEach(function(t){var s=t.nodeValue,l=s.toLowerCase(),i=0,j,f=d.createDocumentFragment();
while((j=l.indexOf(lq,i))>=0){if(j>i)f.appendChild(d.createTextNode(s.slice(i,j)));var m=d.createElement("mark");m.className="fnd";m.textContent=s.slice(j,j+q.length);f.appendChild(m);i=j+q.length;n++}
if(i<s.length)f.appendChild(d.createTextNode(s.slice(i)));t.parentNode.replaceChild(f,t)});
if(n)step(d,0);return n}
function step(d,k){var ms=[].slice.call(d.querySelectorAll("mark.fnd"));if(!ms.length)return 0;var c=ms.findIndex(function(m){return m.classList.contains("cur")});
var i=c<0?0:(c+k+ms.length)%ms.length;if(c>=0)ms[c].classList.remove("cur");var m=ms[i];m.classList.add("cur");
for(var e=m;e;e=e.parentElement)if(e.tagName==="DETAILS")e.open=true;m.scrollIntoView({block:"center"});return i+1}
function isKey(e){if(typeof window!=='undefined'&&window.towerKeys&&e)return window.towerKeys.action(e)==='find';return !!e&&!!(e.metaKey||e.ctrlKey)&&!e.altKey&&!e.shiftKey&&!e.isComposing&&String(e.key||"").toLowerCase()==="f"}
return{run:run,step:step,clear:clear,isKey:isKey}})();
"""

CSS = """.fndb{width:auto!important;padding:0 10px;font-size:13px;font-weight:600;color:var(--fg)!important}
.fnd-bar{display:flex;align-items:center;gap:6px;padding:6px 10px;border-bottom:1px solid var(--line);background:var(--bg)}
.fnd-bar input{flex:1;min-width:0;height:34px;border:0;border-radius:8px;background:var(--sunk);padding:0 10px;outline:0;font-size:16px;color:var(--fg)}
.fnd-bar button{flex:none;height:34px;min-width:34px;padding:0 8px;border:1px solid var(--line);border-radius:8px;background:var(--card);font-size:13px;font-weight:600}
.fnd-bar .fc{flex:none;min-width:3.2em;text-align:center;font-size:12.5px;color:var(--mute);font-variant-numeric:tabular-nums}"""
