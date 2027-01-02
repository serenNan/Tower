"""停放页交互：只在确认层里点「确定」才发修改请求。

Tower.app 的 WKWebView 没实现 JS 确认框（window.confirm 恒返回 false），点了按钮请求根本发不出去，
所以恢复 / 删除 / 确认并关闭统一走页面内的一个确认层：文案在层里、取消零请求、确定才 POST 一次，
发请求期间确定键禁用。层挂在列表容器外面（见 mirror_park_page.page），15 秒整块重绘列表也冲不掉它。
"""
JS = """<script>(function(){var g=typeof window!=="undefined"?window:globalThis;if(g.__pkPage)return;g.__pkPage=1;
var root=document.getElementById("pk-list"),sum=document.getElementById("pk-sum"),btn=document.getElementById("pk-refresh");
var cfm=document.getElementById("pk-confirm-park");
var tok=document.body.dataset.csrf||"",timer=null,busy=false,ctl=null,last=root?root.innerHTML:"",pending=null,sending=false;
var ACTIONS={resume:{title:"恢复这条会话？",ok:"确认恢复",text:"确认恢复这条会话？系统将按原模型新开会话，编号重新分配。"},
delete:{title:"删除这条停放？",ok:"确认删除",text:"确认删除？将删除交接文档、停放记录和作业文件；不删除会话原始记录和 worktree；不可撤销。"},
confirm:{title:"确认并关闭这个会话？",ok:"确认关闭",text:"请先查看交接文档。确认并关闭这个会话？"}};
function pkSet(node,text,ok){if(!node)return;node.textContent=text||"";node.setAttribute("data-ok",ok?"1":"0")}
function pkErrFor(id){return document.querySelector('.pk-row[data-park-id="'+id+'"] [data-pk-error]')}
function cfmEl(sel){return cfm&&cfm.querySelector?cfm.querySelector(sel):null}
function cfmState(on){var ok=cfmEl(".pk-ok");if(!ok)return;ok.disabled=!!on;
if(on)ok.textContent="提交中…";else ok.textContent=(pending&&ACTIONS[pending.action]||{ok:"确定"}).ok}
function cfmOpen(action,id,button){
if(!cfm||!ACTIONS[action]||!id)return;
pending={action:action,id:id,button:button||null};
cfm.setAttribute("data-action",action);
var t=cfmEl("[data-pk-cfm-title]"),p=cfmEl("[data-pk-cfm-text]"),e=cfmEl("[data-pk-cfm-err]");
if(t)t.textContent=ACTIONS[action].title;if(p)p.textContent=ACTIONS[action].text;if(e){e.textContent="";e.setAttribute("data-ok","0")}
cfmState(false);cfm.hidden=false;
var c=cfmEl(".pk-cancel");if(c&&c.focus)c.focus()}
function cfmClose(){if(cfm)cfm.hidden=true;pending=null;sending=false;cfmState(false)}
function pkDoc(id){
var box=document.querySelector('.pk-row[data-park-id="'+id+'"] .pk-doc');if(!box)return;
var open=box.hidden;box.hidden=!open;var b=document.querySelector('[data-pk-doc="'+id+'"]');if(b)b.setAttribute("aria-expanded",open?"true":"false");
if(!open||box.dataset.loaded)return;box.dataset.loaded="1";
var url=box.dataset.docUrl||"/parking/"+encodeURIComponent(id)+"/doc";
fetch(url,{credentials:"same-origin",cache:"no-store"}).then(function(r){
if(!r.ok)throw Error(r.status===404?"这条停放的交接文档读不到":"读交接文档失败（"+r.status+"）");return r.text()})
.then(function(t){var pre=document.createElement("pre");pre.textContent=t;box.replaceChildren(pre)})
.catch(function(e){box.dataset.loaded="";var p=document.createElement("p");p.className="pk-doc-load";
 p.textContent=(e&&e.message)||"读不到文档正文；交接文档归上级定稿，看状态和原因即可";box.replaceChildren(p)})}
// 错误响应体不一定是 JSON（403 可能是纯文本 bad token）：解析失败按空对象走，原因落到状态码上
function pkWhy(r,d){if(d&&(d.reason||d.error))return d.reason||d.error;return "请求失败（"+r.status+"）"}
function pkSend(){
if(!pending||sending)return;
sending=true;
var id=pending.id,action=pending.action,button=pending.button,err=pkErrFor(id),said=cfmEl("[data-pk-cfm-err]"),payload={confirm:true};
if(action==="confirm"){payload.generation=button&&button.dataset.generation;payload.body_sha256=button&&button.dataset.bodySha256}
cfmState(true);pkSet(err,"");pkSet(said,"");
fetch("/parking/"+encodeURIComponent(id)+"/"+action,{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify(payload)})
.then(function(r){return r.json().catch(function(){return{}}).then(function(d){if(!r.ok)throw Error(pkWhy(r,d));return d})})
.then(function(){cfmClose();
if(action==="resume"){if(button){button.disabled=true;button.textContent="等待总管恢复"}
pkSet(err,"已把恢复请求交给总管，它会重新分配编号并起新会话；这里显示新编号后就能进入。",true)}
pkPoll()})
.catch(function(e){sending=false;cfmState(false);pkSet(said,(e&&e.message)||"网络不通，请再试一次")})}
function pkStatus(id,button){
if(button)button.disabled=true;
fetch("/parking/"+encodeURIComponent(id)+"/status",{credentials:"same-origin",cache:"no-store"}).then(function(r){
return r.json().catch(function(){return{}}).then(function(d){if(!r.ok)throw Error(d&&(d.reason||d.error)||"查不到这条的状态");return d})})
.then(function(d){var err=pkErrFor(id);var st=d&&d.status||"";
if(d&&d.restored&&d.restored.task_id)pkSet(err,"已恢复为 #"+d.restored.task_id+(d.restored.pane?"，可以进新会话":"")+"。",true);
else pkSet(err,st==="awaiting_manager"?"还在等总管恢复。":"当前："+(d&&d.stage||st||"未知"),true)})
.catch(function(e){pkSet(pkErrFor(id),e.message||"查询失败")})
.finally(function(){if(button)button.disabled=false})}
function pkPaint(d){
if(!d)return;if(typeof d.html==="string"&&d.html!==last){last=d.html;var y=window.scrollY;root.innerHTML=d.html;window.scrollTo(0,y)}
var nb=sum&&d.total!==undefined?sum.querySelector("b"):null;if(nb)nb.textContent=d.total}
function pkPoll(){  // 只在页面可见时轮询；离开就停
clearTimeout(timer);if(document.hidden||busy)return;busy=true;if(ctl)ctl.abort();ctl=typeof AbortController==="function"?new AbortController():null;
fetch("/parking/m",{credentials:"same-origin",cache:"no-store",signal:ctl&&ctl.signal}).then(function(r){if(!r.ok)throw Error(r.status);return r.json()})
.then(pkPaint).catch(function(){if(btn)btn.textContent="刷新失败，点这里重试"})
.finally(function(){busy=false;if(!document.hidden)timer=setTimeout(pkPoll,15000)})}
document.addEventListener("click",function(e){var t=e.target;if(!t||!t.closest)return;
var okB=t.closest("#pk-confirm-park .pk-ok");if(okB){pkSend();return}
var cancelB=t.closest("#pk-confirm-park .pk-cancel");if(cancelB){cfmClose();return}
if(cfm&&t===cfm){cfmClose();return}
var doc=t.closest("[data-pk-doc]");if(doc){pkDoc(doc.dataset.pkDoc);return}
var res=t.closest("[data-pk-resume]");if(res){cfmOpen("resume",res.dataset.pkResume,res);return}
var del=t.closest("[data-pk-delete]");if(del){cfmOpen("delete",del.dataset.pkDelete,del);return}
var cf=t.closest("[data-pk-confirm]");if(cf){cfmOpen("confirm",cf.dataset.pkConfirm,cf);return}
var st=t.closest("[data-pk-refresh]");if(st){pkStatus(st.dataset.pkRefresh,st);return}});
document.addEventListener("keydown",function(e){if(!cfm||cfm.hidden)return;
if(e.key==="Escape"&&!e.isComposing){cfmClose();e.preventDefault()}});
if(btn)btn.addEventListener("click",function(){btn.textContent="刷新";last="";pkPoll()});
document.addEventListener("visibilitychange",function(){clearTimeout(timer);if(!document.hidden)pkPoll()});
var _hasFocus=false;
(function(){try{var sp=new URLSearchParams(location.search),fid=sp.get("focus")||"";
if(!fid||!/^[0-9a-f-]+$/i.test(fid))return;
var row=document.querySelector('.pk-row[data-park-id="'+fid+'"]');if(!row)return;
_hasFocus=true;
row.style.outline="2px solid var(--you)";row.style.outlineOffset="2px";
setTimeout(function(){row.style.outline="";row.style.outlineOffset=""},3200);
if(row.scrollIntoView)row.scrollIntoView({block:"center",behavior:"smooth"});
pkDoc(fid)}catch(e){}})();
if(_hasFocus)timer=setTimeout(pkPoll,15000);else pkPoll()})()</script>"""
