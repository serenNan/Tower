"""mirror_ui_openset.py — 设置弹层第四页「打开方式」：一行一条规则（后缀列表 → 打开方式 [→ App]），可增删、改后立即保存。

读写的就是服务端同一份 `.local/open-with.json`（GET/POST /open-config，格式与 id 说明见 OPEN_WITH.md），不进 localStorage；
所以 AI 直接改文件、这里改页面，两边看到的是同一份，打开设置页时每次重新读。校验在服务端（mirror_open_with.save），不合法的原因原样显示在页底。
选「指定 App」时下面出一排本机已装 App 的图标（来自 /open-config 的 apps，按 /Applications 实际检测，图标取自 .app 包）。"""

PANEL = ('<div class="ows" id="owSet"><h4>打开方式</h4>'
         '<p class="ows-tip">不同后缀用不同方式打开；文件卡片、顶栏打开钮、讲解页和链接都按这里。后缀用逗号分隔，<code>url</code> 代表网址，<code>*</code> 代表其余。从上往下匹配，第一条命中的生效。</p>'
         '<div class="ows-rows" id="owRows"><div class="ows-load soft-wait">加载中…</div></div>'
         '<div class="ows-act"><button type="button" id="owAdd">添加规则</button><button type="button" id="owReset">恢复默认</button><span id="owMsg" role="status"></span></div></div>')

CSS = """.ows-tip{margin:0 0 12px;font-size:12.5px;line-height:1.6;color:var(--mute)}.ows-tip code{font:12px var(--mono,monospace);background:var(--sunk);padding:0 4px;border-radius:4px}
.ows-rows{display:flex;flex-direction:column;gap:8px}.ows-load{font-size:13px;color:var(--mute)}
.ows-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px;border:1px solid var(--line);border-radius:10px;background:var(--card)}
.ows-row input,.ows-row select{height:34px;padding:0 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);font:14px var(--sans)}
.ows-ext{flex:1 1 160px;min-width:0}.ows-how{flex:none}
.ows-del{flex:none;margin-left:auto;width:30px;height:30px;border:0;border-radius:8px;background:none;color:var(--mute);font-size:18px;cursor:pointer}.ows-del:hover{background:var(--sunk);color:var(--fg)}
.ows-apps{flex:1 0 100%;display:flex;flex-wrap:wrap;gap:6px;padding-top:2px}
.ows-apps button{display:inline-flex;align-items:center;gap:6px;height:34px;padding:0 10px 0 6px;border:1px solid var(--line);border-radius:9px;background:var(--bg);color:var(--fg);font:13px var(--sans);cursor:pointer}
.ows-apps button[aria-pressed=true]{border-color:var(--fg);background:var(--sunk)}.ows-apps img{width:22px;height:22px;object-fit:contain}
.ows-act{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:12px}
.ows-act button{height:34px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--fg);font:600 13px var(--sans);cursor:pointer}.ows-act button:hover{background:var(--sunk)}
.ows-row.ows-bad{border-color:#d33;box-shadow:0 0 0 1px #d33 inset}
#owMsg{font-size:12.5px;color:var(--mute)}#owMsg.bad{color:#d33}"""

JS = r"""<script>(function(){if(window.__tnOws)return;window.__tnOws=1;
var D=null,busy=0;  /* D = /open-config 的返回：{config, default, hows, apps}；每次打开设置页都重新读，文件被人/AI 改过也跟得上 */
function $(i){return document.getElementById(i)}
function say(t,bad){var m=$("owMsg");if(m){m.textContent=t||"";m.className=bad?"bad":""}}
function el(tag,cls,txt){var e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=txt;return e}
function row(r){var w=el("div","ows-row"),x=el("input","ows-ext"),s=el("select","ows-how"),d=el("button","ows-del","×");
x.value=(r.ext||[]).join(", ");x.placeholder="后缀，逗号分隔";x.setAttribute("aria-label","后缀");
D.hows.forEach(function(h){var o=el("option",null,h.label);o.value=h.id;if(h.id===r.how)o.selected=true;s.appendChild(o)});s.setAttribute("aria-label","打开方式");
d.type="button";d.title="删除这条规则";d.setAttribute("aria-label","删除这条规则");w.appendChild(x);w.appendChild(s);w.appendChild(d);w.dataset.app=r.app||"";appPick(w);return w}
function appPick(w){var old=w.querySelector(".ows-apps");if(old)old.remove();if(w.querySelector(".ows-how").value!=="app")return;
var box=el("div","ows-apps");box.setAttribute("role","group");box.setAttribute("aria-label","指定 App");
D.apps.forEach(function(a){var b=el("button");b.type="button";b.dataset.app=a.id;b.setAttribute("aria-pressed",String(a.id===w.dataset.app));
var i=el("img");i.src="/open-app-icon/"+a.id+".png?s=64";i.alt="";b.appendChild(i);b.appendChild(document.createTextNode(a.name));box.appendChild(b)});
if(!D.apps.length)box.textContent="本机没检测到可选 App";w.appendChild(box)}
function render(){var c=$("owRows");if(!c||!D)return;c.textContent="";D.config.rules.forEach(function(r){c.appendChild(row(r))})}
function collect(){var out=[],bad=0;document.querySelectorAll("#owRows .ows-row").forEach(function(w){
var exts=w.querySelector(".ows-ext").value.split(/[,，\s]+/).map(function(s){return s.trim()}).filter(Boolean),how=w.querySelector(".ows-how").value,
miss=!exts.length?"后缀还没填":how==="app"&&!w.dataset.app?"还没选 App":"";
w.classList.toggle("ows-bad",!!miss);w.title=miss;  /* 半成品行不丢也不存：标红，整页不保存，直到修好 */
if(miss){bad++;return}var r={ext:exts,how:how};if(how==="app")r.app=w.dataset.app;out.push(r)});return{rules:out,bad:bad}}
function put(body,okMsg){say("保存中…");fetch("/open-config",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify(body)})
.then(function(r){return r.text().then(function(t){return{ok:r.ok,s:r.status,t:t}})})
.then(function(d){if(d.ok){D.config=JSON.parse(d.t);say(okMsg||"已保存");if(okMsg)render()}else say("没保存（"+d.s+"）："+d.t,true)})
.catch(function(){say("没保存：网络断了",true)})}
function save(){var b=collect();if(b.bad){say("有 "+b.bad+" 行没填完（已标红），修好后才会保存",true);return}if(!b.rules.length){say("至少保留一条规则",true);return}put({version:1,rules:b.rules})}
function load(){fetch("/open-config",{credentials:"same-origin"}).then(function(r){return r.ok?r.json():Promise.reject()}).then(function(d){D=d;render();say("")})
.catch(function(){var c=$("owRows");if(c)c.textContent="读不到配置（服务没连上？）"})}
document.addEventListener("click",function(e){var t=e.target;if(!t.closest)return;
if(t.closest("#tnSet")||t.closest("#stg button[data-cat=open]")){load();return}
if(!t.closest("#owSet"))return;
if(t.closest("#owAdd")){var c=$("owRows");if(D&&c){c.appendChild(row({ext:[],how:"system"}));c.lastChild.querySelector(".ows-ext").focus()}return}
if(t.closest("#owReset")){if(D)put(D.default,"已恢复默认");return}
var d=t.closest(".ows-del");if(d){if(document.querySelectorAll("#owRows .ows-row").length<=1){say("至少保留一条规则，不能全删",true);return}d.closest(".ows-row").remove();save();return}
var b=t.closest(".ows-apps button");if(b){var w=b.closest(".ows-row");w.dataset.app=b.dataset.app;appPick(w);save()}});
document.addEventListener("change",function(e){var t=e.target;if(!t.closest||!t.closest("#owSet"))return;
if(t.classList.contains("ows-how"))appPick(t.closest(".ows-row"));save()});
})()</script>"""
