"""任务卡底部的会话概要。收起显示登记目标，展开显示目标及阶段结果。"""
import html

NA_GOAL, NA_STAGE = "最初目标未记录", "未登记阶段"
NA_DONE = "还没有已完成的阶段"
CUT, LIST_MAX = 60, 3  # 单项正文、等待说明、每段最多列几件
E = html.escape


def _cut(s, n=CUT):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n] + "…"


def _titles(gs):
    """几件阶段任务的标题合成一截：去重、最多 LIST_MAX 件，多的只报件数。"""
    out = []
    for g in gs:
        t = _cut(g.get("title"))
        if t and t not in out:
            out.append(t)
    more = len(out) - LIST_MAX
    return "、".join(out[:LIST_MAX]) + (f" 等 {len(out)} 件" if more > 0 else "")


def goal(got):
    """最初目标：只有明确登记的 main 才算；没登记就说没记录，不猜。"""
    return _cut((got or {}).get("main")) or NA_GOAL


def stages(got):
    """阶段结果只讲「完成的」：进行中/等待中的状态已在任务清单里，这里再列就同一句说两遍。
    没登记过阶段说未登记；登记了但一件都没做完就说还没做完的；不添上线/成功这类没登记的结论。"""
    goals = [g for g in (got or {}).get("goals") or [] if isinstance(g, dict) and g.get("title")]
    if not goals:
        return NA_STAGE
    done = [g for g in goals if g.get("done_at")]
    if not done:
        return NA_DONE
    return f"已完成 {len(done)} 个阶段：" + _titles(done)


def render(got):
    """由任务卡传入同一会话的登记资料。"""
    rows = "".join(f'<div class="rv-row rv-{k}"><span class="rv-k">{lab}</span><span class="rv-x">{E(v)}</span></div>'
                   for k, lab, v in (("g", "最初目标", goal(got)), ("s", "阶段结果", stages(got))))
    return ('<div class="rv" data-recap="1"><button type="button" class="rvh" aria-expanded="false" '
            'title="展开/收起会话概要"><span class="rvs"><b>会话概要</b><span class="rvt">' + E(goal(got)) +
            '</span></span><i>›</i></button><div class="rvl">' + rows + "</div></div>")


CSS = """/* 会话概要：任务卡最下面那一行，默认收起显示目标，点开看两项；
   展开状态按会话记在 localStorage（body.rcopen 驱动，右栏和窄屏弹层共用，重画 HTML 也不丢） */
.gc .rv{margin:2px 10px 6px;line-height:1.5;font-size:13px;overflow-wrap:anywhere}
.gc .rv:not(:first-of-type){border-top:1px solid color-mix(in srgb,var(--fg) 12%,transparent);padding-top:8px}
.gc .rvh{display:flex;align-items:center;gap:6px;width:100%;padding:1px 4px;margin:0 -4px;border:0;border-radius:6px;background:none;color:var(--fg);font:inherit;font-size:13px;line-height:1.5;text-align:left;cursor:pointer}
.gc .rvh:hover{background:color-mix(in srgb,var(--fg) 10%,var(--card))}.gc .rvh:focus-visible{outline:2px solid var(--you);outline-offset:2px}
.gc .rvh .rvs{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--mute)}
.gc .rvh .rvs b{font-weight:650;color:var(--fg);margin-right:8px}
.gc .rvh .rvt{color:var(--mute)}
.gc .rvh i{flex:none;font-style:normal;color:var(--faint);transition:transform .15s}
.gc .rvl{display:none;margin:8px 0 4px}body.rcopen .gc .rvl{display:block}body.rcopen .gc .rvh .rvt{display:none}
body.rcopen .gc .rvh .rvs{white-space:normal}
body.rcopen .gc .rvh i{display:inline-block;transform:rotate(90deg)}
.gc .rv-row{display:grid;grid-template-columns:minmax(0,1fr);gap:2px;font-size:inherit;line-height:1.6;overflow-wrap:anywhere}
.gc .rv-row+.rv-row{margin-top:12px}.gc .rv-k{font-size:1em;font-weight:700;color:var(--acc)}.gc .rv-x{color:var(--fg)}
@media (prefers-reduced-motion:reduce){.gc .rvh i{transition:none}}"""

JS = r"""
var RCO=false;  // 概要展开与否：按会话记在 localStorage（tn-recap:<pane>），挂 body.rcopen，右栏卡和窄屏弹层共用
function rcApply(){document.body.classList.toggle("rcopen",RCO)
if(!document.querySelectorAll)return
Array.prototype.forEach.call(document.querySelectorAll(".gc .rvh"),function(b){if(b.setAttribute)b.setAttribute("aria-expanded",RCO?"true":"false")})}  // 原生 button 自己也得说开没开（重画 HTML 后重新标上）
function rcPref(){try{return localStorage.getItem("tn-recap:"+P)==="1"}catch(e){return false}}
function rcToggle(){RCO=!RCO;try{localStorage.setItem("tn-recap:"+P,RCO?"1":"0")}catch(e){}rcApply()}
mounts.push(function(){RCO=rcPref();rcApply()});  // 换会话时按新会话的展开偏好重取，旧会话的开着不影响新的
hooks.push(function(d){if(d.goals!==undefined||d.plan!==undefined)rcApply()});  // 轮询重画只换 HTML，不动 body 上的开关，所以展开不会被关掉
var RCRAIL=typeof rail==="function"?rail:null;  // 右栏重画会换掉整块节点（新按钮带默认 aria）：包一层，画完把当前展开状态补回 aria
if(RCRAIL&&!window.__tnRecapRail){window.__tnRecapRail=1;rail=function(){var r=RCRAIL.apply(null,arguments);rcApply();return r}}
document.addEventListener("click",function(e){if(e.target.closest&&e.target.closest(".gc .rvh"))rcToggle()});
document.addEventListener("keydown",function(e){if((e.key==="Enter"||e.key===" ")&&e.target.classList&&e.target.classList.contains("rvh")&&e.target.closest(".gc")){e.preventDefault();rcToggle()}});  // 键盘：Tab 到标题行，Enter/空格展开收起
"""
