"""会话页右上角的「停放」按钮与一次确认层：确认后才 POST 一次 /s/<pane>/park，取消零请求。

后端合同（.local/handoff/session-handoff-api.md）：`button(pane, eligible) -> str`；202 只表示受理，
不表示已停放。按钮在 DOM 里靠 document 级事件委托活着，切会话换 main 内容后仍然可用（脚本不随片段重跑）。
CSS / JS 由 mirror_nav 一并带进每个页面（会话页与停放页共用一份）。
"""
import html

E = html.escape

# 窄屏 / 竖屏（同 mirror_sessions_ui 的窄屏断点）只有这枚按钮收进「···」菜单：
# 那时 .head 被抽成浮在导航条上的动作层（pointer-events:none），单摆出来点不到
CSS = """.pkw{display:inline-flex;align-items:center;flex:none;min-width:0}
.pkbtn{flex:none;width:34px;height:30px;padding:0;justify-content:center;border:0;background:none;color:var(--faint)}
.pkbtn:hover{background:none;color:var(--fg)}
.pkbtn svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.pkbtn[data-pk-state=blocked]{color:var(--faint);cursor:not-allowed;pointer-events:none}.pkbtn[data-pk-state=blocked]:hover{color:var(--faint)}
.pkw[data-pk-state=blocked]{cursor:not-allowed}
.pktip{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:9999;max-width:86vw;padding:9px 14px;border-radius:10px;font-size:13px;line-height:1.45;color:#fff;background:#2a2a33;box-shadow:0 6px 22px rgba(0,0,0,.28);pointer-events:none}
@media (prefers-color-scheme:dark){.pktip{background:#3a3a44}}
@media (orientation:portrait),(max-width:820px){.pkw{display:none}}
.pk-cfm{position:fixed;inset:0;z-index:60;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(0,0,0,.45)}
.pk-cfm[hidden]{display:none}
.pk-cfm-box{width:min(430px,100%);max-height:calc(100dvh - 48px);overflow:auto;padding:16px 16px 14px;border:1px solid var(--line);border-radius:14px;background:var(--bg);color:var(--fg);box-shadow:0 12px 40px #0003;box-sizing:border-box}
.pk-cfm-box h3{margin:0 0 10px;font:600 var(--fz-t)/1.4 var(--sans)}
.pk-cfm-box p{margin:0 0 8px;font-size:var(--fz-s);color:var(--mute);line-height:1.6}
.pk-cfm-box .pk-never{color:var(--fg)}
.pk-cfm-box .pk-note{padding:8px 10px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--old);overflow-wrap:anywhere}
.pk-cfm-err{min-height:18px;margin:2px 0 10px;font-size:var(--fz-s);color:var(--old);overflow-wrap:anywhere}
.pk-cfm-err[data-ok="1"]{color:var(--run)}.pk-cfm-err a{color:var(--done)}
.pk-cfm-row{display:flex;justify-content:flex-end;gap:8px}
.pk-cfm-hub{display:flex;gap:14px;margin:2px 0 10px;font-size:var(--fz-s);color:var(--fg)}
.pk-cfm-hub label{display:inline-flex;align-items:center;gap:6px;cursor:pointer}
.pk-cfm-row button{min-height:36px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--fg);font:inherit;font-size:var(--fz-s);cursor:pointer}
.pk-cfm-row .pk-ok{border:1px solid var(--btn-line,var(--fg));background:var(--fg);color:var(--bg);font-weight:600}
.pk-cfm-row button:disabled{opacity:.55}"""

# 归档盒（盖子 + 盒身 + 把手），不再画成两竖线：那个太像「暂停」。
_ICON = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 5h17v4h-17zM5 9v9.5a1.5 1.5 0 0 0 1.5 1.5h11a1.5 1.5 0 0 0 1.5-1.5V9M10 13h4"/></svg>')

JS = """<script>(function(){var g=typeof window!=="undefined"?window:globalThis;if(g.__tnPark)return;g.__tnPark=1;
function pkTok(){var b=document.body;return b&&b.dataset&&b.dataset.csrf||""}
function pkBox(){return document.getElementById("pk-confirm")}
function pkBtn(){return document.getElementById("parkbtn")}
function pkErr(msg,ok){var b=pkBox();var e=b&&b.querySelector("[data-pk-error]");if(!e)return;e.textContent=msg||"";e.setAttribute("data-ok",ok?"1":"0")}
// 台账缺归属时确认层里有一组单选；没选就不能确认（后端也会 409，前端先拦住）
function pkNeedHub(){return document.querySelectorAll('input[name="pk-hub"]').length>0}
function pkHub(){var on=document.querySelector('input[name="pk-hub"]:checked');return on&&on.value||""}
var pkBusyFlag=false;
function pkBusy(on){pkBusyFlag=!!on;var b=pkBox();if(!b)return;b.querySelectorAll("button").forEach(function(x){x.disabled=!!on});
var ok=b.querySelector(".pk-ok");if(ok)ok.textContent=on?"停放中…":"确认停放";pkSync()}
function pkSync(){var b=pkBox();var ok=b&&b.querySelector(".pk-ok");if(!ok)return;ok.disabled=pkBusyFlag||(pkNeedHub()&&!pkHub())}
// 不可点时点了必须有反馈：disabled 的 <button> 吞掉点击、手机上也没有 hover，
// 所以把原因临时贴在屏幕下方几秒，而不是让人以为「按了没反应」。
var pkTipEl=null,pkTipTimer=null;
function pkSay(msg){var t=pkTipEl;if(!t){t=document.createElement("div");t.className="pktip";document.body.appendChild(t);pkTipEl=t}
t.textContent=msg||"现在不能停放";clearTimeout(pkTipTimer);
pkTipTimer=setTimeout(function(){if(t&&t.parentNode)t.parentNode.removeChild(t);pkTipEl=null},3600)}
function pkWhy(el){var b=el&&el.closest&&el.closest(".pkw,#parkbtn,[data-pk-more]");
return b&&(b.getAttribute("title")||b.getAttribute("aria-label"))||"现在不能停放"}
function pkBlocked(el){return !!el&&el.getAttribute&&el.getAttribute("data-pk-state")==="blocked"}
// 「认不出后台命令」的提示：不带参数＝现在显示着没有；带文字＝确认时才冒出来的，补到标题下面
function pkNote(msg){var b=pkBox(),n=b&&b.querySelector(".pk-note");if(!msg||!b)return !!n;
if(!n){n=document.createElement("p");n.className="pk-note";n.setAttribute("role","note");b.querySelector("h3").after(n)}n.textContent=msg;return true}
function pkShow(){var b=pkBox();if(!b)return;pkErr("");b.hidden=false;pkSync();var c=b.querySelector(".pk-cancel");if(c&&c.focus)c.focus()}
function pkHide(){var b=pkBox();if(b)b.hidden=true}
function pkLink(parkId){var b=pkBox(),e=b&&b.querySelector("[data-pk-error]");if(!e||!parkId)return;
var a=document.createElement("a");a.href="/parking#"+encodeURIComponent(parkId);a.textContent="看停放进度";e.appendChild(document.createTextNode(" "));e.appendChild(a)}
function pkDone(d){var stage=d&&d.stage?"（阶段："+d.stage+"）":"";
pkErr("已提交，正在停放"+stage+"。文档定稿、窗口关掉之后才会释放编号。",true);pkLink(d&&d.park_id);pkBusy(false);
var ok=pkBox().querySelector(".pk-ok");if(ok)ok.disabled=true;
var btn=pkBtn();if(btn){btn.disabled=true;btn.setAttribute("data-pk-state","blocked")}}
function pkFail(why,res){  // why 是后端 reason 原文，转义靠 textContent
pkErr(why||(res?"保存失败（"+res+"），稍后再点一次":"网络不通，稍后再点一次"));
pkBusy(false)}
function pkPark(pane){  // 只在用户点「确认停放」时发一次，不自动重试
var hub=pkHub();
if(pkNeedHub()&&!hub){pkErr("请选择工作或个人");return}
pkBusy(true);pkErr("");
var payload={confirm:true};if(hub)payload.hub=hub;if(pkNote())payload.seen=true;
fetch("/s/"+encodeURIComponent(pane)+"/park",{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":pkTok()},body:JSON.stringify(payload)})
.then(function(r){return r.json().catch(function(){return{}}).then(function(d){if(!r.ok)throw{reason:d&&(d.reason||d.error),status:r.status,notice:d&&d.notice};return d})})
.then(pkDone).catch(function(e){if(e&&e.notice)pkNote(e.notice);pkFail(e&&e.reason,e&&e.status)})}
document.addEventListener("click",function(e){
var t=e.target;
var hit=t&&t.closest&&t.closest("#parkbtn,[data-pk-more],.pkw[data-pk-state=blocked]");
if(hit){e.preventDefault();
if(pkBlocked(hit)||pkBlocked(pkBtn())){pkSay(pkWhy(hit));return}   // 资格不够：说清原因，不开确认层
pkShow();return}
if(t&&t.closest&&t.closest("#pk-confirm .pk-cancel")){pkHide();return}
if(t&&t.closest&&t.closest("#pk-confirm .pk-ok")){var b=pkBtn();var pane=b&&b.getAttribute("data-pk-pane");
if(pane)pkPark(pane);return}
if(t&&t.closest&&t.closest("#pk-confirm")){if(t===pkBox())pkHide();return}
if(pkBox()&&!pkBox().hidden&&document.body.contains(pkBox()))return});
document.addEventListener("change",function(e){var t=e.target;
if(t&&t.name==="pk-hub"){pkErr("");pkSync()}})
document.addEventListener("keydown",function(e){var b=pkBox();if(!b||b.hidden)return;
if(e.key==="Escape"&&!e.isComposing){pkHide();e.preventDefault()}})})()</script>"""

_REASON_MAX = 120


UNKNOWN_WHY = "资格未知，暂时不能停放"


def _eligible(eligible):
    """后端 eligible 结构（park_service.eligible）-> (可点, 原因)。

    缺字段一律按不可点：宁可先不给停并写明原因，也不能让人点了才吃 409。
    只有后端明确给 eligible is True 才可点。
    """
    if not isinstance(eligible, dict) or "eligible" not in eligible:
        return False, UNKNOWN_WHY
    if eligible.get("eligible") is True:
        return True, ""
    return False, str(eligible.get("reason") or "现在不能停放")


def button(pane, eligible=None):
    """顶栏图标按钮（排在闹钟与终端之间）+ 一次确认层；pane 是 pane id，eligible 见 park_service.eligible。

    只看图标：不放可见文字、旁边不写原因小字；不可点时 disabled，原因仍留在 title / aria-label 里。
    """
    pane = str(pane or "")
    if not pane:
        return ""
    ok, why = _eligible(eligible)
    why = why[:_REASON_MAX]
    state = "ready" if ok else "blocked"
    tip = why or "停放这个会话：先定稿交接文档，再关窗、释放编号"
    attrs = (f' id="parkbtn" data-pk-pane="{E(pane)}" data-pk-state="{state}"'
             f'{" disabled" if not ok else ""} title="{E(tip)}" aria-label="{E(tip)}"')
    # disabled 的 <button> 在浏览器里不派发鼠标事件，title 提示出不来，点击也被吞掉；
    # 不可点时把原因挂到外层（hover 能看到），并让外层带状态、接住这一下点击去弹提示条，
    # 这样手机上不 hover 也有反馈。可点时外层不带状态，点击照常落到按钮上
    wrap = "" if ok else f' data-pk-state="blocked" title="{E(tip)}"'
    return '<span class="pkw"' + wrap + '><button type="button" class="pill pkbtn"' + attrs + '>' + _ICON + '</button></span>'


def menu_item(pane, eligible=None):
    """窄屏菜单里的同名入口（窄屏顶栏放不下这枚按钮）。"""
    if not str(pane or ""):
        return ""
    ok, why = _eligible(eligible)
    # 窄屏菜单项不加 disabled：disabled 的按钮收不到点击，按下去毫无反应；
    # 用 aria-disabled 表达「现在不能停」，点击时由脚本弹出原因
    return (f'<button type="button" class="mi pkproxy" data-pk-more="{E(str(pane))}" data-pk-state="{"ready" if ok else "blocked"}"'
            f'{" aria-disabled=\"true\"" if not ok else ""} title="{E(why or "停放这个会话")}">停放</button>')


def dialog(eligible=None):
    """一次确认层：hidden 的 fixed 层占 0 布局，挂在顶栏末尾，不夹在图标之间挤开同排尺寸。

    只有后端明确 eligible=True、按钮真可点时才有这层：没资格的会话按钮一直 disabled，
    确认层永远打不开，多印一份只会误导。

    后台命令认不出时（notice）把那句话放在最上面，用户看过再决定。

    台账缺归属（need_hub）时层里多一组「工作 / 个人」单选，未选不能确认：缺 hub 连交接文档都
    写不进去（park_store.REQUIRED），所以必须在这一次动作里问清，事后不补猜。
    """
    ok, _why = _eligible(eligible)
    if not ok:
        return ""
    need_hub = isinstance(eligible, dict) and eligible.get('need_hub') is True
    hub = ('<div class="pk-cfm-hub" role="radiogroup" aria-label="这条线归哪本台账">'
           '<label><input type="radio" name="pk-hub" value="work">工作</label>'
           '<label><input type="radio" name="pk-hub" value="personal">个人</label></div>' if need_hub else '')
    note = str(eligible.get('notice') or '')
    note = f'<p class="pk-note" role="note">{E(note)}</p>' if note else ''
    return ('<div class="pk-cfm" id="pk-confirm" hidden role="dialog" aria-modal="true" aria-labelledby="pk-cfm-t">'
            '<div class="pk-cfm-box"><h3 id="pk-cfm-t">停放这个会话？</h3>'
            + note +
            '<p class="pk-never">会话自己写交接文档并上报，上级确认后关窗口；窗口确认关掉之后才释放编号。</p>'
            '<p>工作目录、未提交的改动和原始会话记录都保留，不会清掉，也不会切分支。</p>'
            '<p>恢复时由总管重新分配编号、用原来的模型新开一个会话读这份文档；这边的聊天记录不会续上。</p>'
            + hub +
            '<div class="pk-cfm-err" data-pk-error role="status"></div>'
            '<div class="pk-cfm-row"><button type="button" class="pk-cancel">取消</button>'
            '<button type="button" class="pk-ok"' + (' disabled' if need_hub else '') + '>确认停放</button></div></div></div>')
