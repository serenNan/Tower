"""mirror_agent_page.py — subagent 只读页 GET /s/<pane>/a/<id>（对话气泡 + 5 秒轮询）和它的 JSON /s/<pane>/a/<id>/m。
没有输入框、停止、确认；复用对话页的 CSS/JS（JS 按 #main 的 data-feed 取数据）。"""
import html
from urllib.parse import quote

import tower_app.features.web.chat.mirror_img as mirror_img
import tower_app.features.web.core.mirror_nav as mirror_nav
import tower_app.features.web.core.mirror_settings as mirror_settings
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.web.chat.mirror_subagents as sa
import tower_app.features.web.core.mirror_wait as mirror_wait
import tower_app.features.web.chat.mirror_ui_model as ui_model
from tower_app.features.web.chat.mirror_sessions_ui import CSS, JS

BRIEF = 160  # 任务书（第一条 user 消息）超过这个字数就折叠


def _fold_brief(msgs, bubbles):
    """第一条是较长的任务书时强制折叠。"""
    if bubbles and msgs and msgs[0][0] == "me" and len(msgs[0][2]) > BRIEF and ' fold"' not in bubbles[0][1].split(">", 1)[0]:
        i, h = bubbles[0]
        h = h.replace('class="b me"', 'class="b me fold"', 1)
        bubbles[0] = (i, h[:-6] + '<button type="button" class="more">展开全文</button></div>')
    return bubbles


def _base(pane, aid):
    return f'/s/{quote(pane["id"], safe="")}/a/{aid}/img'


def _bubbles(f, pane, aid):
    ms = sess._messages(str(f), 80, True) or []
    return _fold_brief(ms[:1] if len(ms) < 80 else [], sess._bubbles(ms, pane, True, _base(pane, aid)))  # 不足 80 条说明第一条就是任务书


def _data(pane, aid):
    path = sess.transcript_path(pane)
    info, f = sa.get(path, aid), sa.agent_file(path, aid)
    return (path, info, f) if info and f else (path, None, None)


def feed(pane, aid, before=None):
    """-> JSON 数据；找不到这个 subagent 返回 None。"""
    path, info, f = _data(pane, aid)
    if not info:
        return None
    if before:
        return sess._older(str(f), pane, before, side=True, base=_base(pane, aid))
    tok = mirror_wait.token(pane, aid=aid)
    return {"tok": tok, "msgs": [{"id": i, "html": h} for i, h in _bubbles(f, pane, aid)], "status": info["status"], "color": info["color"],
            "act": info["step"]}


def image(pane, aid, msg_id, n):
    """subagent 记录里的截图 -> (状态码, media_type, 字节)；校验同主路由（id 正则、不出 subagents 目录由 agent_file 管，白名单与 10MB 由 pick 管）。"""
    if hit := mirror_img.recall(_base(pane, aid), pane.get("sid"), msg_id, n):
        return hit
    f = sa.agent_file(sess.transcript_path(pane), aid)
    return mirror_img.pick((sess._messages(str(f), 600, True) if f else None) or [], msg_id, n)


def page(pane, aid):
    path, info, f = _data(pane, aid)
    if not info:
        return None
    body = "".join(h for _, h in _bubbles(f, pane, aid)) or '<div class="hint">（还没有对话文字）</div>'
    pid, back = html.escape(pane["id"]), "/s/" + quote(pane["id"], safe="")
    feed_url = f'{back}/a/{aid}/m'
    head = (f'<div class="hl"><span class="dot" style="background:{info["color"]}"></span><b class="nm">{html.escape(info["desc"])}</b>'
            f'<span class="meta"><span id="st">{info["status"]}</span>{" · " + html.escape(info["model"]) if info["model"] else ""}</span></div>')
    return mirror_settings.inject(
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">'
        f'<title>Subagent</title><style>{CSS}</style></head><body>'
        f'<header class="bar">{mirror_nav.head("/s", back)}<b class="ttl2">{html.escape(info["desc"])}</b></header>'
        f'<div class="wrap"><div class="main" id="main" data-pid="{pid}" data-feed="{feed_url}"><div class="head">{head}</div>'
        f'<div class="chat" id="chat">{body}</div><button type="button" class="latest" id="latest">↓ 最新</button>'
        '<div class="act" id="act" hidden><span class="spin"></span><span class="ak"></span><code class="av"></code></div></div></div>'
        f'<div class="scrim" id="scrim"></div>{ui_model.fill(JS)}</body></html>')
