"""会话页「···」菜单里的「关闭会话」与一次确认层：先 GET 取目标身份，确认时才 POST。

两种会话共用这一个入口，分流在后端（`mirror_close_target`）：普通会话关掉当前窗口、保留聊天记录；
任务线只发一条固定收尾指令，由它自己按 close-line 协议找上级复核。前端不做判断，只把 GET 拿到的
身份原样带回 POST，让后端复核——切换会话、pane 被复用、台账行改过，都会在确认那一步被拒。

和停放按钮同一套纪律：DOM 里常驻、靠 document 级事件委托活着（切会话换掉 `.main` 后脚本不重跑），
确认层挂在顶栏末尾，按钮在窄屏顶栏照常可用（`···` 菜单本身在窄屏不会被藏）。
"""
import html

E = html.escape

# 菜单项与确认层；窄屏媒体查询里只允许「隐藏代理项」这种既有规则，不能藏这一项
CSS = """.clmenu{color:var(--old)}
.cl-cfm{pointer-events:auto;position:fixed;inset:0;z-index:61;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(0,0,0,.45)}
.cl-cfm[hidden]{display:none}
.cl-box{width:min(430px,100%);max-height:calc(100dvh - 48px);overflow:auto;padding:16px 16px 14px;border:1px solid var(--line);border-radius:14px;background:var(--bg);color:var(--fg);box-shadow:0 12px 40px #0003;box-sizing:border-box}
.cl-box h3{margin:0 0 10px;font:600 var(--fz-t)/1.4 var(--sans)}
.cl-box p{margin:0 0 8px;font-size:var(--fz-s);color:var(--mute);line-height:1.6}
.cl-box .cl-what{color:var(--fg);overflow-wrap:anywhere}
.cl-err{min-height:18px;margin:2px 0 10px;font-size:var(--fz-s);color:var(--old);overflow-wrap:anywhere}
.cl-err[data-ok="1"]{color:var(--run)}
.cl-row{display:flex;justify-content:flex-end;gap:8px}
.cl-row button{min-height:36px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--fg);font:inherit;font-size:var(--fz-s);cursor:pointer}
.cl-row .cl-ok{border:1px solid var(--btn-line,var(--fg));background:var(--fg);color:var(--bg);font-weight:600}
.cl-row button:disabled{opacity:.55}"""

JS = """
// 关闭会话：菜单入口只带 pane，身份点击时 GET 拿；确认时 POST 同一组身份由后端重核。
// 这段拼进会话页已有的那段脚本中间（__EXT__），所以自己不带任何脚本标签，首尾都留分号，
// 前后是别的片段时也不会和它们的语句黏连。
;(function(){var g=typeof window!=="undefined"?window:globalThis;if(g.__tnClose)return;g.__tnClose=1;
var cur=null,gen=0,pend="";  // cur=GET 拿到的身份（POST 原样带回）；gen=请求代次；pend=正在取详情的 pane
function clTok(){var b=document.body;return b&&b.dataset&&b.dataset.csrf||""}
function clBox(){return document.getElementById("cl-confirm")}
function clEl(s){var b=clBox();return b&&b.querySelector(s)}
function clMain(){var m=document.getElementById("main");return m&&m.dataset&&m.dataset.pid||""}
function clAlive(n,pane){return n===gen&&clMain()===pane}  // 换会话/关过确认层：旧回包一律丢
function clErr(msg,ok){var e=clEl("[data-cl-error]");if(!e)return;e.textContent=msg||"";e.setAttribute("data-ok",ok?"1":"0")}
function clLabel(){var ok=clEl(".cl-ok");if(ok&&cur)ok.textContent=cur.kind==="task"?"发起收尾":"确认关闭"}
function clBusy(on){var ok=clEl(".cl-ok");if(!ok)return;ok.disabled=!!on;
ok.textContent=on?"处理中…":(cur&&cur.kind==="task"?"发起收尾":"确认关闭")}  // 只动确认键：取消/返回随时可点
function clLock(){var ok=clEl(".cl-ok");if(ok)ok.disabled=true}  // 只锁确认键：取消/返回永远还能点
function clStop(reason){clErr(reason);clLock()}
function clWhat(d){var w=clEl(".cl-what");if(!w)return;
w.textContent=[d.title||d.pane,d.tool].filter(Boolean).join(" · ");
var n=clEl(".cl-note");if(n)n.textContent=d.note||""}
function clShow(pane){var b=clBox();if(!b)return;gen++;pend=pane;cur=null;clErr("");
var w=clEl(".cl-what");if(w)w.textContent="读取会话身份…";var n=clEl(".cl-note");if(n)n.textContent="";
clBusy(true);b.hidden=false;var c=clEl(".cl-cancel");if(c&&c.focus)c.focus()}
function clHide(){var b=clBox();gen++;cur=null;pend="";if(b)b.hidden=true}
function clLoad(pane,n){
fetch("/s/"+encodeURIComponent(pane)+"/close",{method:"GET",credentials:"same-origin",cache:"no-store"})
.then(function(r){return r.json().catch(function(){return{}}).then(function(d){if(!r.ok||!d||d.ok!==true)throw{reason:d&&(d.reason||d.error),status:r.status};return d})})
.then(function(d){if(!clAlive(n,pane)||pend!==pane)return;  // 切走了/关过：不拿旧结果更新当前窗口
cur={kind:d.kind,pane:d.pane,sid:d.sid,task_id:d.task_id||"",created:d.created||""};
clWhat(d);clBusy(false);var ok=clEl(".cl-ok");if(ok)ok.disabled=false})
.catch(function(e){if(!clAlive(n,pane))return;clErr(e&&e.reason||"读不到这个会话，可能已经关掉了");clBusy(false)})}
function clDone(r,d,n,pane){
if(!clAlive(n,pane))return;
if(r===200&&d&&d.kind==="ordinary"){clErr("已关闭，正在回会话列表…",true);
clLock();  // 只锁确认键，取消仍可点
setTimeout(function(){if(clAlive(n,pane))location.href="/s"},400);return}
if(r===202&&d&&d.kind==="task"){clErr(d.note||"已发起收尾，等上级复核后关线",true);clLock()}}  // 已发起：不许再点第二次
function clGo(){
if(!cur){clErr("还没取到会话身份，稍等再点");return}
if(clMain()!==cur.pane){clHide();return}  // SPA 已经切到别的会话：这份身份属于旧窗，一个请求都不发
var pane=cur.pane,n=gen;
clBusy(true);clErr("");
fetch("/s/"+encodeURIComponent(pane)+"/close",{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":clTok()},body:JSON.stringify(cur)})
.then(function(r){return r.json().catch(function(){return{}}).then(function(d){return[r,d||{}]})})
.then(function(p){var r=p[0],d=p[1];if(!clAlive(n,pane))return;
if(r.status===200||r.status===202){clDone(r.status,d,n,pane);return}
if(r.status===409){clStop(d.reason||"这个会话状态已变化，请重新点一次菜单");return}
clErr(d.reason||("关闭失败（"+r.status+"），请到 Mac 上确认窗口是否还在"));clBusy(false)})
.catch(function(){if(!clAlive(n,pane))return;clErr("网络不通或结果未确认，请到 Mac 上确认，不要反复点");clBusy(false)})}
document.addEventListener("click",function(e){var t=e.target;
if(t&&t.closest&&t.closest("[data-close-more]")){e.preventDefault();var m=t.closest("details");if(m)m.open=false;
var pane=t.closest("[data-close-more]").getAttribute("data-close-more");clShow(pane);clLoad(pane,gen);return}
if(t&&t.closest&&t.closest("#cl-confirm .cl-cancel")){clHide();return}
if(t&&t.closest&&t.closest("#cl-confirm .cl-ok")){if(!t.closest(".cl-ok").disabled)clGo();return}
if(t&&t.closest&&t.closest("#cl-confirm")){if(t===clBox())clHide();return}})
document.addEventListener("keydown",function(e){var b=clBox();if(!b||b.hidden)return;
if(e.key==="Escape"&&!e.isComposing){clHide();e.preventDefault()}})})();
"""


def menu_item(pane):
    """`···` 菜单里的入口；身份在点击时 GET 取，不在这里预置。"""
    pane = str(pane or "")
    if not pane:
        return ""
    return (f'<button type="button" class="mi clmenu" data-close-more="{E(pane)}"'
            f' title="关掉这个会话；任务线会先发起收尾，由上级复核后关">关闭会话</button>')


def dialog():
    """一次确认层：内容由 JS 按 GET 结果填，这里只给稳定骨架。"""
    return ('<div class="cl-cfm" id="cl-confirm" hidden role="dialog" aria-modal="true" aria-labelledby="cl-cfm-t">'
            '<div class="cl-box"><h3 id="cl-cfm-t">关闭这个会话？</h3>'
            '<p class="cl-what"></p>'
            '<p class="cl-note"></p>'
            '<div class="cl-err" data-cl-error role="status"></div>'
            '<div class="cl-row"><button type="button" class="cl-cancel">取消</button>'
            '<button type="button" class="cl-ok" disabled>确认关闭</button></div></div></div>')
