"""mirror_goal_card.py — 会话页右栏「任务」卡：这条会话要交付的几件大事（goal MCP 写，只读展示）。
数据：goal_store 里「台账线 id+created」或会话 id 对应的文件；台账只用来找 key（调用方已读过的那条线，不再读盘）。
feed 的 d.goals 是整块 HTML，没变化时 delta 不回传；首屏放进 <template id="goalbox">，rail() 把它拼在任务卡后面。
只读、无动画；颜色全用全站已有变量：终极目标 --acc（主强调色，随皮肤/深浅主题）/ 进行中 --wait / 等你操作 --ask（紫，比终极目标浅）/ 等别人 --oth（蓝，同「后台运行中」）/ 完成 --run / 未完成 --faint。"""
import html
import re
import sys
import time
import traceback

from tower_plugins.task_list import goal_store, mirror_recap
from tower_app.features.web.chat import mirror_ui_todopanel as tp

E = html.escape
EMPTY = "还没列任务"
LOG_EVERY = 300  # 同一种错误最多每 5 分钟记一行，免得每次 feed 都刷
_LOGGED = {}


def _read(pane, line):
    """线 key 有内容用线 key；没有再看会话 id 那份（线是后开的、或 MCP 当时没对上线）。"""
    line = line or goal_store.find_line(pane.get("id"), pane.get("sid"))  # 跟 MCP 同一套找线（pane 或 session）
    keys = ([goal_store.line_key(line)] if line else []) + ([pane["sid"]] if pane.get("sid") else [])
    for key in keys:
        try:
            got = goal_store.read(key)
        except ValueError:
            continue
        if got["updated"] is not None:
            return got
    return None


_AGENT_PREFIX = re.compile(r"^【(DS|Codex|Claude|OpenCode|agy) · ([^】]+)】(.+)$")
_AGENT_KIND = {"DS": "pi", "Codex": "codex", "Claude": "claude", "OpenCode": "opencode", "agy": "agy"}
_ASSIGNEE_KINDS = frozenset(_AGENT_KIND.values())


def _assignee(g):
    """任务字典里的执行者快照 {pane,name,kind}；形状不对或 kind 不认识当没有。pane 不展示。"""
    a = g.get("assignee")
    if not isinstance(a, dict):
        return None
    kind, name, pane = a.get("kind"), a.get("name"), a.get("pane")
    if not isinstance(kind, str) or kind not in _ASSIGNEE_KINDS:
        return None
    if not isinstance(name, str) or not name.strip():
        return None
    if not isinstance(pane, str) or not pane.strip():
        return None
    return kind, name


def _title(g):
    """任务标题：有执行者快照用快照（先剥掉旧前缀），下一行图标 + 小号次色名称；没有快照按旧前缀兼容。"""
    text = g["title"]
    m = _AGENT_PREFIX.match(text)
    assigned = _assignee(g)
    if assigned:
        kind, name = assigned
        body = m.group(3) if m else text
    elif m:
        kind, name, body = _AGENT_KIND[m.group(1)], m.group(2), m.group(3)
    else:
        return f'<span>{E(text)}</span>'
    return (f'<span class="gtx"><span class="gtb">{E(body)}</span>'
            f'<span class="gmeta"><i class="dot" data-k="{kind}" role="img" aria-label="{kind}"></i>'
            f'<span class="gname">{E(name)}</span></span></span>')


def _item(g):
    state, mark, tip = (("dn", "✓", "已完成") if g.get("done_at") else
                        (("wt wu", "●", "等你操作") if goal_store.waits_on_user(g) else ("wt", "●", "等别人")) if g.get("waiting") else
                        ("ing", "●", "进行中") if g.get("doing") else ("td", "○", "未完成"))
    note = f'<em>{tip}{" · " + E(g["wait_note"]) if g.get("wait_note") else ""}</em>' if state.startswith("wt") else ""
    return f'<li class="{state}" title="{tip} · 点一下放进输入框"><i>{mark}</i>{_title(g)}{note}</li>'


def _progress(plan):
    """清单进度段：有清单就是「完成 2/4 · 正在：…」一行 + 可展开的整份清单；没有清单但有可靠动作时只画那一行动作。
    行内容走 mirror_ui_todopanel 的纯函数（同一份清单在两张卡里长得一样），只是这里自己排进右栏的卡。
    todo.partial = 只回放出了最近几步，那份 total 不是全量 → 不写分母，改「部分步骤」。"""
    plan = plan or {}
    todo = plan.get("todo") or {}
    items = tp.items_of(plan)
    done = todo.get("done")
    if done is None:
        done = sum(1 for i in items if i.get("status") == "completed")
    cur = str(todo.get("cur") or "")
    if not cur:
        cur = next((str(i.get("activeForm") or i.get("text") or "") for i in items
                    if i.get("status") == "in_progress"), "")
    head = ""
    if items:
        if todo.get("partial"):  # 只回放出了最近几步：分母不可信，只报完成了多少
            head = f"完成 {done} · 部分步骤"
        else:
            head = f"完成 {done}/{todo.get('total') or len(items)}"
        if cur:
            head += f" · 正在：{E(cur)}"
        rows = "".join(tp.row(i, plan.get("owners") or {}) for i in items)
        return (f'<div class="gp"><button type="button" class="gph" aria-expanded="false" title="展开/收起清单">'
                f'<span class="gptx">{head}</span><i>›</i></button><div class="gpl">{rows}</div></div>')
    act = plan.get("act") or {}
    k, v = str(act.get("k") or ""), str(act.get("v") or "")
    st, nx = str(todo.get("status") or ""), str(todo.get("next") or "")
    # 动作行只构造一次：cur / act.k / act.v 三者任一有字就出（只有 v 也算），现状两行要拼在它下面
    head = f"正在：{E(cur)}" if cur else ""
    txt = head or E(k)
    av = f'<span class="gav">{E(v)}</span>' if v else ""
    line = f'<div class="gp gact"><span class="gptx">{txt}</span>{" " + av if av else ""}</div>' if (txt or av) else ""
    if st or nx:  # 有「现状/下一步」：按它们本来的名分列出来，不画成已执行；动作行在上，两行在下
        note = "".join(f'<div class="tpn-row {"tpn-s" if key == "status" else "tpn-n"}">'
                       f'<span class="tpn-k">{lab}</span><span class="tpn-x">{E(val)}</span></div>'
                       for key, lab, val in (("status", "现状", st), ("next", "下一步", nx)) if val)
        if line:
            return line + f'<div class="gpn">{note}</div>'
        return f'<div class="gp gact gpn-only"><div class="gpn">{note}</div></div>'
    return line


def _card(pane, line, plan=None):
    got = _read(pane, line) or {}
    rows = [f'<div class="gm" title="终极目标">{E(got["main"])}</div>'] if got.get("main") else []
    prog = _progress(plan)
    if prog:
        rows.insert(0, prog)
    goals = got.get("goals") or []
    todo, done = [g for g in goals if not g.get("done_at")], [g for g in goals if g.get("done_at")]
    if todo:
        rows.append('<ul class="gl">' + "".join(_item(g) for g in todo) + "</ul>")
    if done:  # 已完成的归到最下面一组，默认收起；展开状态由前端 body.gdopen 管（按会话记），HTML 不带状态
        rows.append(f'<div class="gd"><div class="gdh" role="button" tabindex="0" title="展开/收起已完成的任务"><i>▸</i><span>已完成 {len(done)} 件</span></div>'
                    '<ul class="gl gdl">' + "".join(_item(g) for g in done) + "</ul></div>")
    if got.get("main") or goals:
        rows.append(mirror_recap.render(got))
    return '<div class="rc gc"><h4>任务</h4>' + ("".join(rows) or f'<div class="ge">{EMPTY}</div>') + "</div>"


def render(pane, line, plan=None):
    """-> 卡片 HTML；一件都没写、也没有清单时给「还没列任务」。
    plan 就是 feed 的 d.plan（四端同源）；不传 = 只看阶段任务（老调用方行为不变）。
    卡片自己出任何错都只让卡片为空，绝不拖垮整条会话的 feed。"""
    try:
        return _card(pane, line, plan)
    except Exception as e:  # noqa: BLE001 坏文件/读盘异常：宁可不显示，但记一行（限频），真 bug 不至于静默
        _log(e)
        return ""


def _log(e):
    key, now = (type(e).__name__, str(e)), time.monotonic()
    if key in _LOGGED and now - _LOGGED[key] < LOG_EVERY:
        return
    if len(_LOGGED) > 256:
        _LOGGED.clear()
    _LOGGED[key] = now
    where = traceback.extract_tb(e.__traceback__)[-1] if e.__traceback__ else None
    at = f" @ {where.filename.rsplit('/', 1)[-1]}:{where.lineno}" if where else ""
    print(f"[goal] 任务卡渲染出错，卡片留空: {key[0]}: {key[1]}{at}", file=sys.stderr, flush=True)


def box(goals_html):
    return f'<template id="goalbox">{goals_html or ""}</template>'


CSS = """.gc>div,.gc>ul{margin:2px 10px 6px;line-height:1.5;font-size:13px;overflow-wrap:anywhere}
.gc .gm{color:var(--acc);font-weight:700}.gc .ge{color:var(--faint)}
.gc .gl{list-style:none;padding:0}.gc .gl li{display:flex;gap:6px;cursor:pointer;border-radius:6px;padding:1px 4px;margin:0 -4px}.gc .gl li:hover{background:color-mix(in srgb,var(--fg) 10%,var(--card))}.gc .gl li:active{background:color-mix(in srgb,var(--fg) 18%,var(--card))}.gc .gl i{flex:none;font-style:normal;width:1em;text-align:center}.gc .gl .gtx{display:flex;flex-direction:column;flex:1;min-width:0}.gc .gl .gtx>.gmeta{display:flex;align-items:center;gap:4px;min-width:0}.gc .gl .gmeta>.dot[data-k]{display:block;width:1em;height:1em;margin:2px 0 0;background-color:currentColor;transition:none;pointer-events:none}.gc .gl .gname{font-size:var(--fz-xs);color:var(--mute);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.gc .gdh{display:flex;gap:6px;cursor:pointer;user-select:none;color:var(--faint);border-radius:6px;padding:1px 4px;margin:0 -4px}.gc .gdh:hover{background:color-mix(in srgb,var(--fg) 10%,var(--card))}.gc .gdh i{flex:none;font-style:normal;width:1em;text-align:center}
.gc .gdl{display:none;margin:2px 0 0}body.gdopen .gc .gdl{display:block}body.gdopen .gc .gdh i{display:inline-block;transform:rotate(90deg)}
/* 清单进度段（数据来自 feed 的 d.plan）：一行「完成 2/4 · 正在：…」，点整行展开整份清单、再点收起；
   展开状态按会话记在 localStorage（body.gpopen 驱动，右栏卡和窄屏弹层共用，重画 HTML 也不丢）。 */
.gc .gp{margin:2px 10px 6px;line-height:1.5;font-size:13px;overflow-wrap:anywhere}
.gc .gph{display:flex;align-items:center;gap:6px;width:100%;padding:1px 4px;margin:0 -4px;border:0;border-radius:6px;background:none;color:var(--fg);font:inherit;font-size:13px;line-height:1.5;text-align:left;cursor:pointer}
.gc .gph:hover{background:color-mix(in srgb,var(--fg) 10%,var(--card))}.gc .gph:focus-visible{outline:2px solid var(--you);outline-offset:2px}
.gc .gph i{flex:none;margin-left:auto;font-style:normal;color:var(--faint);transition:transform .15s}
.gc .gph .gav{color:var(--mute)}
.gc .gpl{display:none;margin:2px 0 0}body.gpopen .gc .gpl{display:block}body.gpopen .gc .gph i{display:inline-block;transform:rotate(90deg)}
.gc .gp .ri{display:flex;align-items:flex-start;gap:6px;min-height:24px;line-height:24px;color:var(--fg)}
.gc .gp .ri .mk{flex:none;width:12px;height:12px;margin-top:6px;border-radius:50%;border:1px solid var(--faint);box-sizing:border-box;position:relative}
.gc .gp .ri.pending .mk{border-style:dashed;opacity:.6}
.gc .gp .ri.completed{color:var(--faint)}.gc .gp .ri.completed .mk{border:0;background:var(--faint)}
.gc .gp .ri.completed .mk::after{content:"";position:absolute;left:3px;top:1px;width:3px;height:6px;border:solid var(--card);border-width:0 1.5px 1.5px 0;transform:rotate(45deg)}
.gc .gp .ri.in_progress .mk{border-color:var(--you);border-right-color:transparent;animation:tp-spin .9s linear infinite}
@media (prefers-reduced-motion:reduce){.gc .gp .ri.in_progress .mk{animation:none;border-color:var(--acc)}}
/* 「现状」「下一步」两行：只有问答没有清单时也会出现，所以右栏自己也要有样式（同 todopanel 的口径：左标签 + 正文） */
.gc .gpn{margin:2px 10px 6px}
.gc .gpn .tpn-row{display:flex;align-items:flex-start;gap:10px;min-height:24px;font-size:13px;line-height:1.42;color:var(--fg);overflow-wrap:anywhere}
.gc .gpn .tpn-k{flex:none;min-width:3.4em;font-weight:650}.gc .gpn .tpn-s .tpn-k{color:var(--acc)}.gc .gpn .tpn-n .tpn-k{color:var(--you)}
.gc .td{color:var(--faint)}.gc .ing{color:var(--wait)}.gc .wt{color:var(--oth);flex-wrap:wrap}.gc .wt.wu{color:var(--ask)}.gc .gl .wt>span{flex:1 1 0;min-width:0}.gc .wt em{flex:0 0 100%;padding-left:calc(1em + 6px);font-style:normal;font-size:12px;opacity:.85}.gc .dn{color:var(--run);opacity:.75}""" + mirror_recap.CSS

JS = r"""
var GOALH="",GPO=false;  // 清单展开与否：按会话记在 localStorage（tn-gprog:<pane>），挂 body.gpopen，右栏卡和窄屏弹层共用
function gpApply(){document.body.classList.toggle("gpopen",GPO)
if(!document.querySelectorAll)return
Array.prototype.forEach.call(document.querySelectorAll(".gc .gph"),function(b){if(b.setAttribute)b.setAttribute("aria-expanded",GPO?"true":"false")})}  // 原生 button 自己也得说开没开（重画 HTML 后重新标上）
function gpPref(){try{return localStorage.getItem("tn-gprog:"+P)==="1"}catch(e){return false}}
function gpToggle(){GPO=!GPO;try{localStorage.setItem("tn-gprog:"+P,GPO?"1":"0")}catch(e){}gpApply()}
mounts.push(function(){var t=$("goalbox");GPO=gpPref();gpApply();GOALH=t?t.innerHTML:"";rail()});  // 换会话时按新会话的展开偏好重取，旧会话的开着不影响新的
hooks.push(function(d){if(d.goals===undefined||d.goals===GOALH)return;GOALH=d.goals;rail();gpApply()});  // 重画后把 aria-expanded 重新标上
var GDO=false;  // 「已完成 N 件」展开与否：按会话记在 localStorage，挂 body.gdopen（右栏卡和窄屏弹层共用，重画 HTML 也不丢）
function gdApply(){document.body.classList.toggle("gdopen",GDO)}
mounts.push(function(){try{GDO=localStorage.getItem("tn-gdone:"+P)==="1"}catch(e){GDO=false}gdApply()});
function gdToggle(){GDO=!GDO;try{localStorage.setItem("tn-gdone:"+P,GDO?"1":"0")}catch(x){}gdApply()}
document.addEventListener("click",function(e){if(e.target.closest&&e.target.closest(".gc .gdh"))gdToggle()});
document.addEventListener("keydown",function(e){if((e.key==="Enter"||e.key===" ")&&e.target.classList&&e.target.classList.contains("gdh")&&e.target.closest(".gc")){e.preventDefault();gdToggle()}});  // 键盘：Tab 到组头，Enter/空格展开收起
document.addEventListener("click",function(e){if(e.target.closest&&e.target.closest(".gc .gph"))gpToggle()});  // 点进度行 = 展开/收起整份清单
document.addEventListener("keydown",function(e){if((e.key==="Enter"||e.key===" ")&&e.target.classList&&e.target.classList.contains("gph")&&e.target.closest(".gc")){e.preventDefault();gpToggle()}});
document.addEventListener("click",function(e){var li=e.target.closest&&e.target.closest(".gc .gl li"),s=window.getSelection&&window.getSelection();  // 点任务 = 放进输入框上方小条；正在选字时不抢
if(!li||typeof pdAddTask!=="function"||!t||!t.isConnected||t.disabled||(s&&!s.isCollapsed))return;pdAddTask(((li.querySelector(".gtb")||li.querySelector("span")||li)).textContent)});
"""
