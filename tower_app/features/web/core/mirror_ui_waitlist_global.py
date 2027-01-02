"""「待你指示」圆钮的全页版：所有带 Tower 导航的页面（看板、公司、问题、额度、待办、台账、/task……）都有，位置每页一样：
顶栏最右。有顶栏就排在它末尾；没有就浮在同一个位置，番茄钟胶囊让到它左边；额度页和停放页标题在正文里：宽屏钉在页面同一处、跟着滚走，窄屏页头吸顶、圈跟着固定。
会话页自带原圆钮（chat/mirror_ui_waitlist，数据随长轮询 feed），这里检测到 #main .cw 就不出，避免两颗；?embed=1 / iframe 里不出。
数据：每 10 秒 GET /waitlist/m（只算待你指示，不生成整页 feed），页面隐藏时暂停，切回来立刻补一次；字段同会话页 feed 的 waitlist/wlcount/wlhot/wlidle；mac 菜单栏另用结构化 items/counts/running（没有也不影响本页）。
列表渲染、筛选、⌘U、键盘、改紧急程度都复用 mirror_ui_waitlist 的 CORE 脚本与 LIST_CSS：跳转用 location.href，改标签令牌取 body[data-csrf]（跟 /ledger/tag 同类 POST 一致）。
弹层挂 body 末尾、position:fixed 按圆钮位置算坐标：顶栏有 sticky / 层叠上下文，放进去会被裁或压在内容下面；z-index 低于番茄钟休息遮罩（44）以上、设置弹层（2147483000）以下。
脚本带在 mirror_nav.tabs() 末尾、样式并入 mirror_nav.CSS，跟番茄钟一样每页自动有。"""
import tower_app.features.web.chat.mirror_ui_waitlist as wl

CSS = wl.LIST_CSS + """
.wlg{position:relative;flex:none;z-index:42;margin:0 0 0 4px}
.wlg.none,.wlg[hidden]{display:none}
.wlg[data-at="float"],.wlg[data-at="page"]{position:fixed;top:calc(env(safe-area-inset-top) + 10px);right:12px;margin:0}
.wlg[data-at="page"]{position:absolute}
@media (max-width:899px){.wlg[data-at="page"]{position:fixed}  /* 窄屏额度页的页头吸顶，圈跟着固定 */
body.home .wlg[data-at="bar"]{top:3px}}  /* 会话列表的顶栏矮 6px，补齐后跟别的页一样高 */
.wlg .wl-btn{position:relative;width:26px;height:26px;font-size:12px}
@media (pointer:coarse){.wlg .wl-btn::after{content:"";position:absolute;inset:-9px}}  /* 看着小，手指点得到的范围仍是 44px */
#waitlist.wlg-pop{position:fixed;right:auto;z-index:2147482000}
"""

# 前缀：跳转与令牌；后面接 CORE；再接全页版的挂载 / 轮询
_PRE = """function wlGo(a){location.href=a.getAttribute("href")}
function wlTok(){return document.body&&document.body.dataset.csrf||""}
"""
_TAIL = """WLW.className="wlg none";WL.classList.add("wlg-pop");
function wlgSession(){return !!document.querySelector("#main .cw")}  // 会话页：自带圆钮
function wlgPos(){var r=WLB.getBoundingClientRect(),w=WL.offsetWidth||360;WL.style.top=Math.round(r.bottom+8)+"px";
WL.style.left=Math.max(8,Math.min(Math.round(r.left),innerWidth-w-8))+"px"}
wlOnOpen=wlgPos;
function wlgPlace(){
 if(wlgSession()){wlOpen(false);WLW.remove();WL.remove();return false}
 if(WL.parentNode!==document.body)document.body.appendChild(WL);
 var pomo=document.querySelector(".tn-pomo"),host=pomo&&pomo.dataset.host,bar=host!=="float"&&pomo&&pomo.closest(".bar"),to=bar||document.body;
 if(bar?bar.lastElementChild!==WLW:WLW.parentNode!==to)to.appendChild(WLW);
 WLW.dataset.at=bar?"bar":host==="qh"?"page":"float";
 if(!WL.hidden)wlgPos();return true}
var wlgBusy=false;
function wlgPoll(){if(document.hidden||wlgBusy||!wlgPlace())return;__WL_OFF__wlgBusy=true;
fetch("/waitlist/m",{credentials:"same-origin",cache:"no-store"}).then(function(r){if(!r.ok)throw 0;return r.json()}).then(wlData).catch(function(){}).then(function(){wlgBusy=false})}
function wlgBoot(){wlgPoll();setInterval(wlgPoll,10000);setInterval(function(){if(!document.hidden)wlgPlace()},1000)}
document.addEventListener("visibilitychange",function(){if(!document.hidden)wlgPoll()});
window.addEventListener("resize",function(){if(!WL.hidden)wlgPos();wlgPlace()},{passive:true});
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",wlgBoot,{once:true});else wlgBoot();
"""


def script(on):
    """on=False（停用）：只摆好铃铛挂的位置，不再轮询清单。"""
    return ('<script>(function(){if(window.__tnWlg||self!==top||/[?&]embed=1/.test(location.search))return;window.__tnWlg=1;\n'
            + _PRE + wl.CORE + _TAIL.replace("__WL_OFF__", "" if on else "return;") + '})()</script>')


JS = script(wl.ON)
