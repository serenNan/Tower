"""会话页右上角的「一键接管」按钮与一次确认层：确认后才 POST 一次 /s/<pane>/handover。

后端合同：`button(pane, state) -> str`；202 只表示受理，真正的接管在后台跑，进度靠
`/handover/<uuid>/status` 轮询。按钮靠 document 级事件委托活着（切会话换 main 内容后仍可用，
页面脚本不随片段重跑），CSS / JS 由 mirror_nav 一并带进每个页面。

与停放按钮的分工：停停放的是「先停、等总管恢复」；一键接管是「原地换新会话接续，不经人工中转」，
所以要先把「旧会话写交接 → 新会话确认读完 → 原地继承 → 自动关旧窗」这件事在确认层里讲清楚，
不能只给一个图标让人猜。
"""
import html

E = html.escape

# 双循环箭头：接管是「原地换人接着干」，不是归档、不是停
_ICON = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.5 8.5A8.5 8.5 0 0 0 5.6 6.3L3.5 8.4'
         'M3.5 8.4V4M3.5 8.4H8M3.5 15.5a8.5 8.5 0 0 0 14.9 2.2l2.1-2.1M20.5 15.5V20M20.5 15.5H16"/></svg>')

CSS = """.how{display:inline-flex;align-items:center;flex:none;min-width:0}
.hobtn{flex:none;width:34px;height:30px;padding:0;justify-content:center;border:0;background:none;color:var(--faint)}
.hobtn:hover{background:none;color:var(--fg)}
.hobtn svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.hobtn[data-ho-state=blocked]{color:var(--faint);cursor:not-allowed}.hobtn[data-ho-state=blocked]:hover{color:var(--faint)}
@media (orientation:portrait),(max-width:820px){.how{display:none}}
.ho-cfm{position:fixed;inset:0;z-index:61;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(0,0,0,.45)}
.ho-cfm[hidden]{display:none}
.ho-cfm-box{width:min(470px,100%);max-height:calc(100dvh - 48px);overflow:auto;padding:16px 16px 14px;border:1px solid var(--line);border-radius:14px;background:var(--bg);color:var(--fg);box-shadow:0 12px 40px #0003;box-sizing:border-box}
.ho-cfm-box h3{margin:0 0 10px;font:600 var(--fz-t)/1.4 var(--sans)}
.ho-cfm-box p{margin:0 0 8px;font-size:var(--fz-s);color:var(--mute);line-height:1.6}
.ho-cfm-box .ho-never{color:var(--fg)}
.ho-kv{margin:0 0 10px;font-size:var(--fz-s);color:var(--fg);line-height:1.7;overflow-wrap:anywhere}
.ho-kv b{color:var(--mute);font-weight:400}
.ho-cfm-err{min-height:18px;margin:2px 0 10px;font-size:var(--fz-s);color:var(--old);overflow-wrap:anywhere}
.ho-cfm-err[data-ok="1"]{color:var(--run)}.ho-cfm-err a{color:var(--done)}
.ho-cfm-row{display:flex;justify-content:flex-end;gap:8px}
.ho-cfm-hub{display:flex;gap:14px;margin:2px 0 10px;font-size:var(--fz-s);color:var(--fg)}
.ho-cfm-hub label{display:inline-flex;align-items:center;gap:6px;cursor:pointer}
.ho-cfm-row button,.ho-go{min-height:36px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--fg);font:inherit;font-size:var(--fz-s);cursor:pointer}
.ho-cfm-row .ho-ok{border:1px solid var(--btn-line,var(--fg));background:var(--fg);color:var(--bg);font-weight:600}
.ho-cfm-row button:disabled{opacity:.55}
.ho-steps{margin:0 0 10px;padding:0;list-style:none;font-size:var(--fz-s);color:var(--mute);line-height:1.8}
.ho-steps li[data-on="1"]{color:var(--run)}.ho-steps li[data-on="2"]{color:var(--old)}"""

JS = """<script>(function(){var g=typeof window!=="undefined"?window:globalThis;if(g.__tnHo)return;g.__tnHo=1;
function hoTok(){var b=document.body;return b&&b.dataset&&b.dataset.csrf||""}
function hoBox(){return document.getElementById("ho-confirm")}
function hoBtn(){return document.getElementById("handoverbtn")}
function hoErr(msg,ok){var b=hoBox();var e=b&&b.querySelector("[data-ho-error]");if(!e)return;e.textContent=msg||"";e.setAttribute("data-ok",ok?"1":"0")}
function hoNeedHub(){return document.querySelectorAll('input[name="ho-hub"]').length>0}
function hoHub(){var on=document.querySelector('input[name="ho-hub"]:checked');return on&&on.value||""}
var hoBusyFlag=false,hoTimer=null,hoId="";
function hoBusy(on){hoBusyFlag=!!on;var b=hoBox();if(!b)return;b.querySelectorAll("button").forEach(function(x){x.disabled=!!on});
var ok=b.querySelector(".ho-ok");if(ok)ok.textContent=on?"接管中…":"确认接管";hoSync()}
function hoSync(){var b=hoBox();var ok=b&&b.querySelector(".ho-ok");if(!ok)return;ok.disabled=hoBusyFlag||(hoNeedHub()&&!hoHub())}
function hoShow(){var b=hoBox();if(!b)return;hoErr("");b.hidden=false;hoSync();var c=b.querySelector(".ho-cancel");if(c&&c.focus)c.focus()}
function hoHide(){var b=hoBox();if(b)b.hidden=true}
function hoStop(){if(hoTimer){clearTimeout(hoTimer);hoTimer=null}}
// 阶段进度：done 之后给新会话入口，失败把后端原因原样贴出来（转义靠 textContent）
var STAGE={created:"已受理",awaiting_doc:"等旧会话写交接",launching:"正在起新会话",awaiting_ack:"等新会话读完交接书",
migrating:"正在原地继承置顶/紧急度/提醒",closing:"正在关旧窗口",done:"已接管完成",failed:"接管失败",close_failed:"迁移完成但旧窗口没关掉"};
function hoStage(d){var b=hoBox();if(!b)return;var li=b.querySelectorAll(".ho-steps li");
for(var i=0;i<li.length;i++)li[i].setAttribute("data-on","0");
var k=d&&d.status||"";var node=b.querySelector('.ho-steps li[data-k="'+k+'"]');if(node)node.setAttribute("data-on",(k==="done")?"1":"2")}
function hoLink(url){var b=hoBox(),e=b&&b.querySelector("[data-ho-error]");if(!e||!url)return;
var a=document.createElement("a");a.href=url;a.className="ho-go";a.textContent="进入新会话";
e.appendChild(document.createTextNode(" "));e.appendChild(a)}
function hoPoll(id){hoStop();if(!id)return;hoId=id;
fetch("/handover/"+encodeURIComponent(id)+"/status",{credentials:"same-origin",cache:"no-store"})
.then(function(r){return r.json().catch(function(){return{}}).then(function(d){if(!r.ok)throw{reason:d&&d.reason,status:r.status};return d})})
.then(function(d){var st=d&&d.status||"";hoStage(d);
if(st==="done"){hoErr(d.new_url?"已接管完成，旧窗口已关。":"已接管完成。",true);hoLink(d.new_url);hoBusy(false);
var ok=hoBox().querySelector(".ho-ok");if(ok)ok.disabled=true;var btn=hoBtn();
if(btn){btn.disabled=true;btn.setAttribute("data-ho-state","blocked")}return}
if(st==="failed"||st==="close_failed"){hoErr((d.reason||STAGE[st])+"（再点一次是续跑同一条接管，不会另开新会话）");hoBusy(false);return}
hoErr((STAGE[st]||st||"处理中")+"…",true);hoTimer=setTimeout(function(){hoPoll(hoId)},2000)})
.catch(function(e){hoErr(e&&e.reason||"查不到接管进度，稍后再点一次");hoBusy(false)})}
function hoDone(d){hoErr("已受理，正在接管…",true);hoBusy(false);
var ok=hoBox().querySelector(".ho-ok");if(ok){ok.disabled=true;ok.textContent="接管中…"}
hoPoll(d&&d.handover_id)}
function hoFail(why,res){hoErr(why||(res?"发起失败（"+res+"），稍后再点一次":"网络不通，稍后再点一次"));hoBusy(false)}
function hoStart(pane){  // 只在用户点「确认接管」时发一次，不自动重试
var hub=hoHub();
if(hoNeedHub()&&!hub){hoErr("请选择工作或个人");return}
hoBusy(true);hoErr("");
var payload={confirm:true};if(hub)payload.hub=hub;
fetch("/s/"+encodeURIComponent(pane)+"/handover",{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":hoTok()},body:JSON.stringify(payload)})
.then(function(r){return r.json().catch(function(){return{}}).then(function(d){if(!r.ok)throw{reason:d&&(d.reason||d.error),status:r.status};return d})})
.then(hoDone).catch(function(e){hoFail(e&&e.reason,e&&e.status)})}
document.addEventListener("click",function(e){
var t=e.target;
if(t&&t.closest&&t.closest("#handoverbtn,[data-ho-more]")){e.preventDefault();hoShow();return}
if(t&&t.closest&&t.closest("#ho-confirm .ho-cancel")){hoStop();hoHide();return}
if(t&&t.closest&&t.closest("#ho-confirm .ho-ok")){var b=hoBtn();var pane=b&&b.getAttribute("data-ho-pane");
if(pane)hoStart(pane);return}
if(t&&t.closest&&t.closest("#ho-confirm")){if(t===hoBox()){hoStop();hoHide()}return}});
document.addEventListener("change",function(e){var t=e.target;
if(t&&t.name==="ho-hub"){hoErr("");hoSync()}});
document.addEventListener("keydown",function(e){var b=hoBox();if(!b||b.hidden)return;
if(e.key==="Escape"&&!e.isComposing){hoStop();hoHide();e.preventDefault()}})})()</script>"""

_REASON_MAX = 120
UNKNOWN_WHY = '资格未知，暂时不能接管'


def _eligible(state):
    """后端资格结构 -> (可点, 原因)。缺字段一律按不可点：宁可先不给接管并写明原因。"""
    if not isinstance(state, dict) or 'eligible' not in state:
        return False, UNKNOWN_WHY
    if state.get('eligible') is True:
        return True, ''
    return False, str(state.get('reason') or '现在不能接管')


def button(pane, state=None):
    """顶栏图标按钮（紧邻停放钮）+ 一次确认层；只看图标，原因留在 title / aria-label 里。"""
    pane = str(pane or '')
    if not pane:
        return ''
    ok, why = _eligible(state)
    why = why[:_REASON_MAX]
    tip = why or '一键接管：新会话读完交接书后原地继承位置与状态，再自动关掉旧窗口'
    attrs = (f' id="handoverbtn" data-ho-pane="{E(pane)}" data-ho-state="{"ready" if ok else "blocked"}"'
             f'{" disabled" if not ok else ""} title="{E(tip)}" aria-label="{E(tip)}"')
    wrap = '' if ok else f' title="{E(tip)}"'  # disabled 的按钮不派发鼠标事件，原因挂外层才看得到
    return ('<span class="how"' + wrap + '><button type="button" class="pill hobtn"' + attrs + '>'
            + _ICON + '</button></span>')


def menu_item(pane, state=None):
    """窄屏菜单里的同名入口（窄屏顶栏放不下这枚按钮）。"""
    if not str(pane or ''):
        return ''
    ok, why = _eligible(state)
    return (f'<button type="button" class="mi hoproxy" data-ho-more="{E(str(pane))}"'
            f' data-ho-state="{"ready" if ok else "blocked"}"{" disabled" if not ok else ""}'
            f' title="{E(why or "一键接管这个会话")}">一键接管</button>')


def _preview(preview):
    """确认层顶部的事实行：让人在按下之前看清「接的是哪条线、用哪个模型、原窗口在哪」。"""
    if not isinstance(preview, dict):
        return ''
    num = preview.get('task_id')
    head = (f'#{num} {preview.get("title") or ""}' if num else str(preview.get('title') or '')).strip()
    rows = [('会话', head or '（未命名）'), ('目录', str(preview.get('cwd') or '')),
            ('运行时', str(preview.get('runtime') or '') + ' · ' + str(preview.get('model') or '')
             + ((' · ' + str(preview.get('effort'))) if preview.get('effort') else ''))]
    return '<div class="ho-kv">' + ''.join(
        f'<div><b>{E(k)}：</b>{E(v)}</div>' for k, v in rows if v) + '</div>'


_STEPS = (('awaiting_doc', '旧会话写交接正文并提交'), ('launching', '按规定运行时起新会话'),
          ('awaiting_ack', '新会话读完交接书后回执'), ('migrating', '原地继承置顶/紧急度/排序/提醒/父子'),
          ('closing', '关闭旧窗口'), ('done', '完成'))


def dialog(state=None):
    """一次确认层：只有后端明确 eligible=True、按钮真可点时才有。"""
    ok, _why = _eligible(state)
    if not ok:
        return ''
    need_hub = isinstance(state, dict) and state.get('need_hub') is True
    hub = ('<div class="ho-cfm-hub" role="radiogroup" aria-label="这条线归哪本台账">'
           '<label><input type="radio" name="ho-hub" value="work">工作</label>'
           '<label><input type="radio" name="ho-hub" value="personal">个人</label></div>' if need_hub else '')
    steps = ''.join(f'<li data-k="{k}">{E(t)}</li>' for k, t in _STEPS)
    return ('<div class="ho-cfm" id="ho-confirm" hidden role="dialog" aria-modal="true" aria-labelledby="ho-cfm-t">'
            '<div class="ho-cfm-box"><h3 id="ho-cfm-t">一键接管这个会话？</h3>'
            + _preview((state or {}).get('preview')) +
            '<p class="ho-never">旧会话自己写交接正文并提交 → 新会话确认读完交接书 → 原地继承置顶、紧急度、'
            '看板排序、提醒与父子关系 → 自动关闭旧窗口。</p>'
            '<p>工作目录、Git 分支与未提交改动都留在原处，不切分支、不清记录；不需要总管人工中转。</p>'
            '<p>新会话没确认读完就停住：不迁状态、不关旧窗口。</p>'
            + hub +
            '<ul class="ho-steps">' + steps + '</ul>'
            '<div class="ho-cfm-err" data-ho-error role="status"></div>'
            '<div class="ho-cfm-row"><button type="button" class="ho-cancel">取消</button>'
            '<button type="button" class="ho-ok"' + (' disabled' if need_hub else '') + '>确认接管</button></div></div></div>')
