"""会话页顶栏「在 Lite 打开 worktree」：一枚图标按钮 + 点击运行时；POST /open-worktree，body 只带 pane id。

工作目录由服务端按 pane 自己查（见 mirror_open_workspace），前端不传 cwd、不传 App 路径。
按钮沿用顶栏 .pill.ico 造型，窄屏按现有 toolbar 规则随其它图标一起显示，另起布局的样式一律不加。
"""
import html

# Lite 四块 logo 的线条版：24 格、1.8 线宽，与顶栏其它图标同一套画法（自绘内联，不依赖系统图标）。
LITE_LOGO = ('<svg viewBox="0 0 24 24" aria-hidden="true">'
             '<rect x="3" y="3" width="7.5" height="7.5" rx="2"/>'
             '<rect x="13.5" y="3" width="7.5" height="7.5" rx="2"/>'
             '<rect x="3" y="13.5" width="7.5" height="7.5" rx="2"/>'
             '<rect x="13.5" y="13.5" width="7.5" height="7.5" rx="2"/></svg>')

CSS = """.wt-btn{border:1px solid transparent!important;border-radius:8px!important;width:34px;padding:0;justify-content:center;flex:none}
.wt-btn svg{width:19px;height:19px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;vertical-align:0}
.wt-btn.busy{opacity:.45;pointer-events:none}
.wttip{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:9999;max-width:86vw;
padding:9px 14px;border-radius:10px;font-size:13px;line-height:1.45;color:#fff;background:#2a2a33;
box-shadow:0 6px 22px rgba(0,0,0,.28);opacity:0;transition:opacity .18s;pointer-events:none}
.wttip.show{opacity:1}
.wttip.bad{background:#8b2f2f}
@media (prefers-color-scheme:dark){.wttip{background:#3a3a44}.wttip.bad{background:#7a2b2b}}"""

# 并进 mirror_sessions_ui.JS 的闭包（共用 $ 等），点击代理挂在 document 上，切会话换内容后照样生效
JS = r"""
/* 「在 Lite 打开 worktree」：只 POST {pane}，工作目录与 Lite 路径都由服务端定 */
var wtTip=null,wtTimer=0,wtBusy=false;
function wtSay(msg,bad){if(!wtTip){wtTip=document.createElement("div");wtTip.className="wttip";document.body.appendChild(wtTip)}
wtTip.textContent=msg;wtTip.classList.toggle("bad",!!bad);wtTip.classList.add("show");
clearTimeout(wtTimer);wtTimer=setTimeout(function(){wtTip.classList.remove("show")},bad?4200:2400)}
document.addEventListener("click",function(e){
var b=e.target.closest&&e.target.closest(".wt-btn");if(!b)return;e.preventDefault();
if(wtBusy)return;var m=document.getElementById("main"),p=m&&m.dataset.pid||"";
if(!p){wtSay("这个页面没拿到会话，刷新一下再点",true);return}
var tok=document.body.dataset.csrf||"";
wtBusy=true;b.classList.add("busy");
fetch("/open-worktree",{method:"POST",credentials:"same-origin",
headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify({pane:p})})
.then(function(r){return r.text().then(function(t){return{ok:r.ok,msg:t}})})
.then(function(d){wtSay(d.ok?d.msg:d.msg||"没能打开 worktree",!d.ok)})
.catch(function(){wtSay("网络断了，没连上 Mac",true)})
.then(function(){wtBusy=false;b.classList.remove("busy")})
});
"""


def button(pane=""):
    """顶栏图标按钮；pane 只写进 data-pane 便于调试，真正提交的 id 由运行时从 #main 取。"""
    attr = f' data-pane="{html.escape(pane, quote=True)}"' if pane else ""
    return ('<button type="button" class="pill ico wt-btn" aria-label="在 Lite 打开本会话 worktree"'
            f' title="在 Lite 打开本会话 worktree"{attr}>' + LITE_LOGO + "</button>")
