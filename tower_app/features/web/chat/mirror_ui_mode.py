"""mirror_ui_mode.py — Shift+Tab 切权限模式：输入框里 Shift+Tab（或点输入框上方小标签）-> POST /s/<pane>/key shift+tab，
再 GET /s/<pane>/mode 读屏取底栏模式文字回显。Codex 显式选择本线程配置，不发送终端按键。
MODE_JS 并进 mirror_sessions_ui.JS 的闭包（共用 f / t / P / note / inGet / mounts）。"""

MODE_CSS = """.mdl{display:block;flex:0 1 auto;min-width:0;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin:0 0 0 auto;padding:2px 10px;border:1px solid var(--line);border-radius:999px;background:transparent;color:var(--mute);font:inherit;font-size:12px;cursor:pointer}
.mdl[hidden]{display:none}.mdl:hover{background:var(--sel)}.mdl[disabled]{opacity:.5;cursor:default}
#codex-mode{max-height:min(50dvh,420px);overflow-y:auto}#codex-mode .row{flex-direction:column}
#codex-mode .ab{white-space:normal;overflow-wrap:anywhere}"""

MODE_JS = """
// ---- Shift+Tab：切权限模式并回显 ----
var mdB=null,mdData=null,mdBox=null;
var MDK={},MDN=[];  // 会话 -> 上次读到的模式：切回来先照着摆，读到新的再换
function mdKeep(k,d){if(!d||d.label==null){delete MDK[k];return}MDN=MDN.filter(function(x){return x!==k});MDN.push(k);MDK[k]=d;while(MDN.length>60)delete MDK[MDN.shift()]}
function mdSet(d){mdData=d;if(!mdB)return;if(!d||d.label==null){mdB.hidden=true;return}mdB.hidden=false;
var hint=globalThis.towerKeys?.changed('mode')?globalThis.towerKeys.label('mode'):'';
mdB.textContent=(hint||'⇧⇥')+' '+d.label;mdB.title=d.kind==="codex"?"显式选择本线程后续轮次配置，当前模式未确认":(hint||'Shift+Tab')+" 切换权限模式（当前："+d.label+"）"}
globalThis.addEventListener?.('tower-keys',()=>mdSet(mdData));
function mdGet(){var p0=P,k=keepK();inGet("/s/"+encodeURIComponent(p0)+"/mode").then(function(d){mdKeep(k,d);if(p0===P)mdSet(d)})}
function mdNative(){if(mdBox)mdBox.remove();mdBox=document.createElement("div");mdBox.className="cfm";mdBox.id="codex-mode";
var title=document.createElement("p");title.textContent="选择本线程后续轮次配置（当前未确认）";mdBox.appendChild(title);
var row=document.createElement("div"),buttons=[],p0=P,box=mdBox;row.className="row";
function option(label,body){var b=document.createElement("button");b.type="button";b.className="ab sec";b.textContent=label;buttons.push(b);row.appendChild(b);
b.onclick=function(){buttons.forEach(x=>x.disabled=true);fetch("/s/"+encodeURIComponent(p0)+"/mode",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":f.dataset.tok},body:JSON.stringify(body)})
.then(r=>r.text().then(x=>{if(p0===P)note.textContent=x})).catch(()=>{if(p0===P)note.textContent="无法确认设置结果，请到 Codex 核对"}).then(()=>{box.hidden=true;if(p0===P)mdGet()})}}
(mdData&&mdData.profiles||[]).forEach(p=>option(p.label,{profile_id:p.id}));
option("默认协作模式（使用模式默认指令）",{collaboration_mode:"default"});option("计划模式（使用模式默认指令）",{collaboration_mode:"plan"});
var cancel=document.createElement("button");cancel.type="button";cancel.className="ab sec";cancel.textContent="取消";cancel.onclick=()=>{box.hidden=true;if(p0===P)t.focus()};row.appendChild(cancel);mdBox.appendChild(row);
mdBox.addEventListener("keydown",e=>{if(e.key==="Escape"){e.preventDefault();e.stopPropagation();mdBox.hidden=true;t.focus()}});f.parentNode.insertBefore(mdBox,f)}
function mdCycle(){if(f&&f.dataset.codex==="1"){mdNative();return}var p0=P,b=mdB;b.disabled=true;fetch("/s/"+encodeURIComponent(p0)+"/key",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":f.dataset.tok},body:JSON.stringify({key:"shift+tab"})})
.then(function(r){return r.text().then(function(x){if(!r.ok)note.textContent=x})}).catch(function(){note.textContent="切换失败，网络不通"})
.then(function(){setTimeout(function(){b.disabled=false;if(p0===P)mdGet()},500)})}
mounts.push(function(){if(!f||!t)return;mdData=null;mdBox=null;mdB=document.createElement("button");mdB.type="button";mdB.className="mdl";mdB.id="mdl";mdB.hidden=true;$("gitbar").appendChild(mdB);if(MDK[keepK()])mdSet(MDK[keepK()]);
mdB.onclick=function(){mdCycle();t.focus()};
t.addEventListener("keydown",function(e){if((window.towerKeys?window.towerKeys.action(e)==='mode':e.key==="Tab"&&e.shiftKey&&!e.altKey&&!e.metaKey&&!e.ctrlKey&&!e.isComposing&&e.keyCode!==229)&&!mdB.hidden){e.preventDefault();mdCycle()}});mdGet()});"""
