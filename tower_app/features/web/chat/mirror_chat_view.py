"""会话对话区 HTML：part 切换直接复用 feed 快照，首次整页仍可按需取数。"""
import html, json, os, re, time

import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_send_receipts as receipt
import tower_app.features.web.home.mirror_list as mirror_list
import tower_app.features.sessions.launch.mirror_macbtn as mirror_macbtn
import tower_app.features.web.chat.mirror_artifacts as mirror_artifacts
import tower_app.features.web.chat.mirror_crons as mirror_crons
import tower_app.features.web.chat.mirror_panel as mirror_panel
import tower_app.features.web.chat.mirror_subagents as mirror_subagents
import tower_app.features.web.chat.mirror_tools_html as mirror_tools_html
import tower_app.features.web.home.mirror_pins as mirror_pins
import tower_app.features.sessions.closeout.mirror_close_button as mirror_close_button
import tower_app.features.sessions.launch.mirror_ui_worktree as mirror_ui_worktree
import tower_app.features.web.core.mirror_ui_morebtn as mirror_ui_morebtn
import tower_app.features.web.chat.mirror_status_line as mirror_status_line
import tower_app.features.web.chat.mirror_ui_background as mirror_ui_background
import tower_app.features.web.chat.mirror_ui_todopanel as mirror_ui_todopanel
from tower_app.features.web.core import mirror_plugins
from tower_app.features.web.core.mirror_transcript import transcript_path
from tower_app.features.web.chat.mirror_sessions_ui import SAY
from tower_app.features.web.chat.mirror_ui_fold import FOLD_BTN_L, FOLD_BTN_R
from tower_app.features.web.chat.mirror_ui_toolbar import MORE_CHEV, pin_button

AGENT_LABEL = {"claude": "Claude", "codex": "Codex", "opencode": "OpenCode", "pi": "Pi", "agy": "Antigravity"}


def _fmt_model_at(at, now):
    try:
        ts = float(at)
        tm = time.localtime(ts)
    except (TypeError, ValueError, OverflowError, OSError):
        return "时间未知"
    same = time.strftime("%Y-%m-%d", tm) == time.strftime("%Y-%m-%d", time.localtime(now))
    return time.strftime("%H:%M" if same else "%m-%d %H:%M", tm)


def model_line(ring, agent="", now=None):
    """输入框下方的实际模型行；只认会话实际记录，不读启动参数。"""
    ring = ring if isinstance(ring, dict) else {}
    model = str(ring.get("model") or "").strip()
    if not model:
        return '<span class="mb-tag">上次调用</span><span class="mb-unknown">实际未知</span>'
    label = AGENT_LABEL.get(agent, agent or "会话")
    effort = str(ring.get("effort") or "").strip() or "档位未知"
    when = _fmt_model_at(ring.get("model_at"), time.time() if now is None else now)
    return (f'<span class="mb-tag">上次调用</span><b class="mb-agent">{html.escape(label)}</b>'
            f'<span class="mb-sep">·</span><b class="mb-model">{html.escape(model)}</b>'
            f'<span class="mb-sep">·</span><b class="mb-effort">{html.escape(effort)}</b>'
            f'<span class="mb-sep">·</span><span class="mb-time">{html.escape(when)}</span>')


def render(pane, tok, data, guest=False):
    """guest=True：分享访客页——只留对话、停止、右栏与资料按钮；停放/接管/终端/提醒/Bark/分享/置顶/关闭/更多菜单一概不渲染。"""
    path, bs = transcript_path(pane), data["msgs"]
    readonly = pane.get("readonly", False)
    codex = pane.get("source") == "desktop"
    plain = ai.apart(pane) or ai.lost(pane)  # 记录不是普通文件：没有逐条操作，「更多」里只留通用几项
    pending = not pane.get("sid")
    lost_why = ai.no_send(pane)
    compose = not pending and not lost_why and bool(tok) and (not readonly or codex and pane.get("send_supported") is True)
    # 标题栏：编号单独只读；改名入口已下线，标题只做展示
    num, _, text = pane["name"].strip().partition(" ")
    if not num.startswith("#"):
        num, text = "", pane["name"].strip()
    name = (f'{mirror_list.dot(pane)}<b class="nm">'
            + (f'<span class="nm-num">{html.escape(num)}</span> ' if num else "")
            + f'<span class="lt-tx">{html.escape(text)}</span></b>')
    try:
        upd = time.strftime("%H:%M", time.localtime(os.path.getmtime(path))) if path else ""
    except OSError:
        upd = ""
    data_btns = "".join(h for _, h in mirror_plugins.ask_all("chat.data_buttons", pane, tok, guest, data) if h)
    head = f'{FOLD_BTN_L}<div class="hl">{name}<span class="meta upd"><span id="st">{pane.get("line_label") or pane["status"]}</span> · {upd} 更新</span></div><div class="acts">'
    if compose:
        running = pane.get("can_stop") is True if codex else pane["status"] == "在跑"
        if not ai.no_stop(pane):
            head += f'<button type="button" class="pill stop" id="stop"{"" if running else " hidden"}><i></i><span>停止</span></button>'
    # 插件的顶栏按钮：给字符串就按 50 排，给 (位次, html) 按位次，负数排在核心按钮前面
    extra = sorted((v if isinstance(v, tuple) else (50, v) for _, v in mirror_plugins.ask_all("chat.buttons", pane, tok, guest) if v), key=lambda x: x[0])
    if tok and not readonly:
        head += mirror_ui_worktree.button(pane["id"])
        if not guest:
            head += "".join(h for rank, h in extra if rank < 0) + data_btns
            if compose:
                head += mirror_macbtn.btn({"pane": pane["id"]}, "", "pill ico", "跳到 Mac 终端里的这个会话", mirror_macbtn.TERM)
    head += "".join(h for rank, h in extra if rank >= 0 or readonly or guest or not tok)
    head += mirror_panel.buttons(pane["id"], data["matdot"], data["hasdoc"], data["docbody"] if tok and not guest else None, data.get("docs") or [])
    if tok and not guest:
        on = pane["id"] in mirror_pins.load()
        head += pin_button(pane["id"], tok, on)
        menu = (mirror_ui_morebtn.items(("term", "lite") if readonly else ()) + (ai.call(pane, "desktop_menu", default="") if (readonly or plain) and codex and compose else "")) + (f'<button type="button" class="mi pinbtn" data-pin="{html.escape(pane["id"])}" data-on="{0 if on else 1}" '
                f'data-tok="{html.escape(tok)}">{"取消置顶" if on else "置顶"}</button>')
        menu += "".join(h for _, h in mirror_plugins.ask_all("chat.menu_items", pane, tok) if h)
        if not readonly:
            menu += mirror_plugins.joined("chat.data_menu_items", pane, tok, data)
            # 关闭会话：身份在点击时现取（GET /s/<pane>/close），这里只放入口；
            # 会话 ID 未就绪时取不到身份，后端必然拒绝，所以先不给入口（只读/待生成会话也不给）
            if not pending:
                menu += mirror_close_button.menu_item(pane["id"])
        head += f'<details class="menu"><summary class="pill ico" aria-label="更多">{MORE_CHEV}{mirror_ui_morebtn.SUMMARY_DOT}</summary>{mirror_ui_morebtn.BACKDROP}<div class="pop">{menu}</div></details>'
    head += FOLD_BTN_R
    head += mirror_plugins.joined("chat.dialogs", pane, tok, guest, data)
    head += mirror_close_button.dialog() if tok and not guest and not readonly and not pending else ""
    hint = "会话 ID 未就绪" if pending else "读不到这条会话的记录" if bs is None else "还没有对话文字"
    body = "".join(m["html"] for m in bs or []) or ('<div class="hint" role="status" id="shLoad">正在加载对话…</div>' if guest else f'<div class="hint" role="status">（{hint}）</div>')
    revision = html.escape(str(data.get("history_rev") or ""))
    fields = {"TOK": html.escape(tok), "RING": html.escape(json.dumps(data["ring"])),
              "MODEL": mirror_status_line.render(data.get("status_line")),
              "MODEL_DATA": html.escape(json.dumps(data.get("status_line") or mirror_status_line.UNKNOWN), quote=True),
              "MODEL_AGENT": html.escape(AGENT_LABEL.get(pane.get("agent"), pane.get("agent") or "会话")),
              "GIT": mirror_plugins.ask("git.badge_html", data["git"], default="", safe=True) or "", "BGRUN": mirror_ui_background.render(data["bgrun"]),
              "FORM_ATTRS": (ai.call(pane, "form_attrs", pane, default="") if codex else "") + mirror_plugins.ask("forecast.form_attrs", pane, guest, default="", safe=True),
              "PLUS_ATTRS": ' hidden disabled' if codex and pane.get("can_attach") is not True else "",
              "SEND_ATTRS": ' disabled' if codex and pane.get("can_send") is not True else "",
              "STOP_HELP": "停止 Codex 当前这一轮，草稿和对话记录保留。" if codex else "会给它发一个 Esc 键，相当于在 Mac 上按一次 Esc。"} if tok else {}
    say = re.sub(r"__(TOK|RING|GIT|BGRUN|FORM_ATTRS|PLUS_ATTRS|SEND_ATTRS|STOP_HELP|MODEL|MODEL_DATA|MODEL_AGENT)__", lambda m: fields[m[1]], SAY) if compose else ""
    attrs = (f' data-send-identity="{receipt.identity(pane)}" data-send-sid="{html.escape(pane.get("sid") or "", quote=True)}"'
             f' data-send-pane="{html.escape(pane["id"], quote=True)}" data-send-runtime="{html.escape(pane.get("agent") or "", quote=True)}"')
    if lost_why and not pending:
        say = (f'<div class="hint" role="status">{html.escape(lost_why)}</div>'
               '<div class="stbar" id="stbar" hidden></div>')
    elif readonly and not compose:
        say = ('<div class="hint" role="status">桌面会话只读，请在原应用中继续对话。</div>'
               '<div class="stbar" id="stbar" hidden></div>')
    notices = "".join(h for _, h in mirror_plugins.ask_all("chat.notice", pane, data, tok, guest) if h)
    tail = "".join(h for _, h in mirror_plugins.ask_all("chat.tail", pane, data, tok, guest) if h)
    return (f'<div class="head{" hm" if tok else ""}">{head}</div></div>{mirror_tools_html.TODO_BOX}<div class="cw"><div class="chat" id="chat"{attrs} data-history-rev="{revision}" data-identity-pending="{1 if pending else 0}">{body}</div>'
            f'<button type="button" class="latest" id="latest">↓ 最新</button>{mirror_ui_todopanel.box(None, awdone=data.get("awdone"))}</div>{notices}{mirror_subagents.block(data["subs"])}{say}{mirror_tools_html.SHEETS if tok else ""}{mirror_panel.sheet(data["mat"], data["codex"], data.get("arts"))}{mirror_crons.box(data.get("crons"))}{tail}')
