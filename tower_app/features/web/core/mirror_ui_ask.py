"""mirror_ui_ask.py — 看板各页共用的页面自带弹框：代替 confirm() / alert()（Tower App 的网页壳没有实现系统弹窗，点了没反应）。
JS 只定义函数 towerAsk(text, choices)，由各页拼进自己的脚本作用域；动态文字一律 textContent。
text 为 {title, detail, note, link, input}，link 放进只读框并选中，供手动复制；input 给出可改的初始文字，回车等于按主按钮，选了带 value 的那项就返回框里的文字；choices 为 [{label, value, tone}]，没有 value 的那项是「不做」，默认聚焦它，按 Esc 也算选它。
返回 Promise，值是所选项的 value。同时来几个就排队，关掉一个再出下一个；开着时 window.towerAsking 为真，全局快捷键据此让路。管家页带表单、要在框里等结果的确认框另见 mirror_feedback_ui。"""

CSS = """
.tn-ask{box-sizing:border-box;width:min(380px,calc(100vw - 32px));max-height:calc(100dvh - 32px);overflow:auto;padding:22px 20px 20px;border:1px solid var(--line);border-radius:16px;background:var(--card);color:var(--fg);box-shadow:0 14px 40px #0004;overflow-wrap:anywhere;white-space:pre-line}
.tn-ask:focus{outline:0}.tn-ask::backdrop{background:#0008}
.tn-ask h2{margin:0 0 12px;font:650 18px/1.4 var(--sans)}
.tn-ask p{margin:0 0 10px;font-size:15px;line-height:1.5}
.tn-ask input{box-sizing:border-box;width:100%;height:44px;margin:12px 0 0;padding:0 10px;border:1px solid var(--line);border-radius:10px;background:var(--sunk);color:var(--fg);font:14px var(--mono)}
.tn-ask small{display:block;color:var(--mute);font-size:14px;line-height:1.5}
.tn-ask footer{display:flex;gap:12px;margin-top:20px}.tn-ask footer:has(:nth-child(3)){flex-direction:column;gap:8px}
.tn-ask footer button{flex:1 0 auto;min-height:46px;padding:0 12px;border:0;border-radius:12px;background:var(--sel);color:var(--fg);font:600 15px var(--sans);cursor:pointer}
.tn-ask footer [data-tone=main]{background:var(--acc);color:var(--acc-fg)}.tn-ask footer [data-tone=danger]{background:#c23a48;color:#fff}
.tn-ask footer button:focus-visible{outline:2px solid var(--done);outline-offset:2px}
"""

JS = r"""
var askTail=Promise.resolve();
function towerAsk(text,choices){var turn=askTail.then(function(){return askOpen(text,choices)});askTail=turn.catch(function(){});return turn}
function askOpen(text,choices){return new Promise(function(done){
var box=document.createElement("dialog"),row=document.createElement("footer"),picked,safe,link,edit,main;
box.className="tn-ask";box.setAttribute("role","dialog");box.setAttribute("aria-label",text.title);
[["h2",text.title],["p",text.detail],["small",text.note]].forEach(function(part){
if(!part[1])return;var node=document.createElement(part[0]);node.textContent=part[1];box.appendChild(node)});
if(text.link){link=document.createElement("input");link.readOnly=true;link.value=text.link;link.setAttribute("aria-label","链接");box.appendChild(link)}
if(text.input!==undefined){edit=document.createElement("input");edit.value=text.input;edit.maxLength=text.max||200;edit.setAttribute("aria-label",text.title);box.appendChild(edit)}
choices.forEach(function(choice){
var button=document.createElement("button");button.type="button";button.textContent=choice.label;
if(choice.tone)button.dataset.tone=choice.tone;if(choice.value===undefined)safe=button;
if(choice.tone==="main")main=button;
button.onclick=function(){picked=edit&&choice.value!==undefined?edit.value:choice.value;box.close()};row.appendChild(button)});
box.appendChild(row);
/* 弹框开着时按键不往外传：Esc 只关它，不顺带收侧栏、停会话。tabIndex 让点空白处后焦点仍在框里。 */
box.tabIndex=-1;box.onkeydown=function(e){e.stopPropagation();if(edit&&main&&e.target===edit&&e.key==="Enter"&&!e.isComposing&&e.keyCode!==229){e.preventDefault();main.onclick()}};
box.onclose=function(){window.towerAsking=false;box.remove();done(picked)};
document.body.appendChild(box);box.showModal();window.towerAsking=true;if(link||edit){(link||edit).focus();(link||edit).select()}else if(safe)safe.focus()})}
"""
