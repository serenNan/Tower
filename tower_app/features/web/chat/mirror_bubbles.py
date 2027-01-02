"""公开对话条目的气泡渲染：默认摘要和按需完整内容入口。"""
import html
import tower_app.features.sessions.ai as ai
from tower_app.features.web.chat.mirror_send_receipts import match_key
from datetime import datetime
from urllib.parse import quote

import tower_app.features.web.chat.mirror_chat_hl as mirror_chat_hl
import tower_app.features.web.home.stage_bar as stage_bar
import tower_app.features.web.core.mirror_plugins as mirror_plugins
import tower_app.features.sessions.launch.mirror_filecard as mirror_filecard
import tower_app.features.web.chat.mirror_chat_img as mirror_chat_img
import tower_app.features.web.chat.mirror_img as mirror_img
import tower_app.features.web.chat.mirror_img_size as mirror_img_size
import tower_app.features.web.chat.mirror_md as mirror_md
import tower_app.features.web.chat.mirror_widget as mirror_widget
import tower_app.features.web.chat.mirror_notes as mirror_notes
import tower_app.features.web.chat.mirror_srcpill as mirror_srcpill
import tower_app.features.web.chat.mirror_ui_peer as mirror_ui_peer
from tower_app.features.web.chat import session_files
import tower_app.features.web.chat.mirror_awaiting as mirror_awaiting
import tower_app.features.web.chat.mirror_subagents as mirror_subagents
import tower_app.features.web.chat.mirror_tools_html as mirror_tools_html
from tower_app.features.web.core.mirror_mask import display, raw_key
from tower_app.features.web.core.mirror_transcript import transcript_path

from tower_app.features.web.chat import mirror_turn_changes
from tower_app.features.web.core import mirror_plugins, small_img

CUT = 4000
FOLD_CHARS, FOLD_LINES = 600, 12

# 别的 agent 直发（msg.py say）的消息在会话流里怎么显示：默认只占一行弱化文字，点一下展开全文。
# "hide" 完全不显示；"card" 常开整张卡（不折叠）。只影响显示，「你」的轮次计数和状态判定不变。
PEER_MSG_MODE = "fold"
PEER_SUMMARY = 90  # 折叠那一行里摘要最多几个字


def _stamp(ts):
    """ISO 时间戳 -> 本地「MM-DD HH:MM」；解析不了返回空。"""
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%m-%d %H:%M")
    except (ValueError, AttributeError):
        return ""


def message_id(role, text, ts, stable_id=None, source_id=None):
    return source_id or (mirror_img.bid("opencode", stable_id, "") if stable_id else mirror_img.bid(role, text, ts))


def user_ids(messages, pane):
    if messages is None:
        return None
    return [message_id(m[0], m[2], m[3],
                       m[5] if len(m) > 5 and ai.apart(pane) else None,
                       m[6].get("id") if len(m) > 6 and isinstance(m[6], dict) else None)
            for m in messages if m[0] == "me"]


def _shots(base, bid, imgs, looks):
    """消息里的截图 -> 一排缩略图；looks 是每张图的宽高属性（mirror_img_size），缺了就不留位置。"""
    one = "".join(f'<a class="shot" href="{base}/{bid}/{n}"><img{looks[n] if n < len(looks) else ""} loading="lazy" src="{base}/{bid}/{n}?{small_img.QUERY}" alt="截图"></a>'
                  for n in range(imgs))
    return f'<div class="shots" data-n="{imgs}">{one}</div>' if one else ""


def _peer(who, text, bid, peer_pane, base, imgs, full, pane="", looks=(), ts=""):
    """别的 agent 发来的消息：一行「编号 名字 首行… 时间」，默认折叠，不占对话流版面。"""
    mode = PEER_MSG_MODE if PEER_MSG_MODE in ("fold", "hide", "card") else "fold"
    if mode == "hide":
        return bid, ""
    text = display(text)
    go = "" if base else f'<button type="button" class="who go" data-from="{html.escape(who)}">去这个会话</button>'  # 子任务页没有左栏，跳不了
    shots = ""
    if imgs:
        base = base or mirror_img.url(pane)  # 图片路由：/s/<pane>/img/<id>/<n>
        shots = _shots(base, bid, imgs, looks)
    rendered = mirror_md.render(text[:CUT] + ("…" if len(text) > CUT else ""), chat=True).replace(mirror_awaiting.EMPTY, "")
    name = html.escape(who)
    who_html = (f'<span class="pa" aria-hidden="true">{html.escape(mirror_ui_peer.letter(who))}</span>'
                f'<b class="who" data-from="{name}" title="来自 {name}{"（" + html.escape(peer_pane) + "）" if peer_pane else ""}，点一下去这个会话">{name}</b>')
    pane_html = f'<span class="pp">{html.escape(peer_pane)}</span>' if peer_pane else ""  # 不显示，点名字跳会话时按它找
    at = _stamp(ts)
    time_html = f'<span class="pt" title="{at}">{at[-5:]}</span>' if at else ""
    root = f'<div class="b peer pline c{mirror_ui_peer.tint(who)}" data-id="{bid}"'
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    brief = first if len(first) <= PEER_SUMMARY else first[:PEER_SUMMARY] + "…"
    content = f' data-content-ref="{bid}"' if full and len(text) > CUT else ""  # 只有正文被截断才给「查看完整正文」
    # 外层不带 fold 类：`<details>` 自己管折/展，.fold .in 的 max-height 会把展开后的正文裁掉
    if mode == "card":
        return bid, (f'{root}{content}><div class="pmh">{who_html}{pane_html}{time_html}</div>'
                     f'<div class="in">{rendered}</div>{go}{shots}</div>')
    return bid, (f'{root}{content}><details class="pmd">'
                 f'<summary>{who_html}{pane_html}<span class="ps">{html.escape(brief)}</span>{time_html}</summary>'
                 f'<div class="in">{rendered}</div>{go}</details>{shots}</div>')


def _bubble(role, who, text, ts="", imgs=0, pane="", base=None, stable_id=None, docs=False, source_id=None, full=False, peer_pane="", *, looks=(), turn_changes=None, workspace_changes=None, reply_render=mirror_md.render):
    """-> (id, 气泡 HTML)；id = sha1(时间戳+角色+文字) 前 12 位，同输入同 id（用原文算，遮码不影响 id）。"""
    bid = message_id(role, text, ts, stable_id, source_id)
    if role in ("done", "ans", "bg", "compact", "think"):
        return bid, mirror_notes.render(role, who, text, ts, bid)
    if role == "peer":  # 别的 agent 发来的：一行折叠，走单独的画法
        return _peer(who, text, bid, peer_pane, base, imgs, full, pane, looks, ts)
    fold = role != "ai" and (len(text) > FOLD_CHARS or text.count("\n") + 1 > FOLD_LINES)  # 助手回复不折叠，同 Claude/ChatGPT App
    send_key = match_key(text)
    raw = raw_key(text)
    proof = (f' data-send-text="{html.escape(text, quote=True)}" data-send-at="{html.escape(ts or "", quote=True)}"'
             if role == "me" and len(text.encode("utf-8")) <= 16 * 1024 else "")
    text = display(text)
    guest = role == "me" and text.startswith(("[外部访客]", "[外部访客·沙箱"))
    if guest:
        text = text.split("]", 1)[1].lstrip(" ")
    via = mirror_plugins.ask("chat.said", text, safe=True) if role == "me" and not guest else None  # 插件替用户发的：换掉行首记号，标出是谁代发
    text = via["text"] if via else text
    keep_doc = stage_bar.is_page if docs and role == "ai" and mirror_plugins.ask("docs.reader_url", "x", safe=True) else None
    text, attachments = session_files.attachments(text, keep_doc) if role in ("ai", "me") else (text, "")
    has_widget = (role == "ai" and "```tower-widget" in text
                  and len(text.encode("utf-8", "replace")) <= mirror_widget.MAX_BYTES)
    cut = len(text) > CUT and not has_widget
    hidden = cut and "AWAITING" in text[CUT - 8:]  # 清单写在截掉的那段里（往前多看 8 个字：这个词可能正好跨在截断点上），页面上看不见
    if cut:
        text = text[:CUT] + ("…（摘要，可查看完整内容）" if full else "…（来源摘要）")
    label = ""  # 转发块（peer）在 _peer 里单独画；这里只有「你」或「访客」的气泡
    tm = _stamp(ts) if role == "me" else ""
    if role == "me":  # 用户气泡带「你 / 访客 · 时间」小字
        sender = "访客" if guest else "你"
        said = " · " + via["sender"] if via else ""
        label = f'<div class="wm">{via["icon"] if via else ""}{sender}{said}{" · " + html.escape(who) if who else ""}{" · " + tm if tm else ""}</div>'
    at = "" if tm else _stamp(ts)
    tattr = f' data-t="{tm}"' if tm else f' data-at="{at}"' if at else ""  # data-t 只给用户气泡（提问导航靠它认）；AI 的时间另放
    more = '<button type="button" class="more">展开全文</button>' if fold else ""
    raw = f' data-raw="{html.escape(raw)}" data-send-key="{send_key}"' if role == "me" else ""  # 页面据此换掉乐观气泡
    base = base or mirror_img.url(pane)  # subagent 页传 /s/<pane>/a/<id>/img
    shots = _shots(base, bid, imgs, looks)
    render = reply_render if role == "ai" else mirror_md.render
    rendered = (render(text, chat=True, widgets=True) if role == "ai" and render is mirror_md.render
                else render(mirror_srcpill.mark(text) if role == "me" else text, chat=True))  # 正文路径不再变可点元素：打开 worktree 走顶栏按钮
    awend = ' data-awend="1"' if role == "ai" and (hidden or mirror_awaiting.EMPTY in rendered) else ""  # 这条回复说没有事等用户了，或清单看不见：页面都当上一份清单已经了结
    rendered = rendered.replace(mirror_awaiting.EMPTY, "")  # 标记只挂在气泡上，正文里不留：多一个元素会撑出空隙
    rendered = mirror_chat_img.preview(rendered)  # 白名单目录里真实存在的本地图片 -> 缩略图（点开 #lb 看大图）
    if role == "me":
        rendered = mirror_srcpill.pills(rendered)  # 行首〔等你〕/〔引用〕/〔任务〕 -> 小胶囊
    if role == "ai":
        if docs:
            rendered = mirror_plugins.ask("docs.doclink_cards", rendered, "/s/" + quote(pane, safe=""), default=rendered, safe=True)
        rendered = mirror_filecard.cards(rendered)  # 本机真实存在的 Word/Excel/PPT/PDF/CSV 路径 -> 文件卡片
        rendered = mirror_widget.file_cards(rendered)  # .local/widgets/*.html -> 内嵌交互卡片
        rendered = mirror_chat_hl.highlight(rendered)
    content = f' data-content-ref="{bid}"' if full and cut and role in ("me", "ai") else ""  # 同上：没被截断就不出入口
    changes = mirror_turn_changes.reply_changes(turn_changes, workspace_changes)
    return bid, (f'<div class="b {role}{" guest" if guest else ""}{" " + via["cls"] if via else ""}{" fold" if fold else ""}" data-id="{bid}"{raw}{proof}{tattr}{awend}{content}>{label}'
                 f'<div class="in">{rendered}{attachments}{shots}</div>{more}{changes}</div>')


def _bubbles(ms, pane, img=True, base=None, lastg=True, *, reply_render=mirror_md.render):
    """条目 -> [(id, html)]；lastg=False 表示这一页不含最新的工具组（翻旧页），没有「最近一组默认展开」。"""
    tm = mirror_subagents.tool_map(transcript_path(pane)) if any(m[0] == "agent" for m in ms) else {}
    gl = max((i for i, m in enumerate(ms) if m[0] == "tools"), default=-1) if lastg else -1
    wait = pane.get("status") == "等确认"
    full = not base and not ai.can(pane, "chain") and not ai.apart(pane)
    saved = (mirror_plugins.ask("git.turn_workspace_changes", pane, ms, default={}, safe=True) or {}) if not base and pane.get("sid") else {}
    out = [mirror_tools_html.item(m, i == gl, wait and i == gl, full=full) if m[0] == "tools" else mirror_subagents.card(m, pane["id"], tm) if m[0] == "agent"
            else _bubble(*m[:4], len(m[4]) if img else 0, pane["id"], base,
                         m[5] if len(m) > 5 and m[0] != "peer" and ai.apart(pane) else None,
                         docs=True,
                         source_id=m[6].get("id") if len(m) > 6 and isinstance(m[6], dict) else None, full=full,
                         looks=[mirror_img_size.style_b64(data) for _, data in m[4]] if img else (),
                         workspace_changes=saved.get(i),
                         turn_changes=m[6].get("turn_changes") if len(m) > 6 and isinstance(m[6], dict) else None,
                         reply_render=reply_render, peer_pane=m[5] if len(m) > 5 and m[0] == "peer" else "") for i, m in enumerate(ms)]
    if not base and any(m[0] == "ai" for m in ms) and mirror_plugins.ask("chat.no_waitlist", pane, safe=True):
        out = [(bid, mirror_awaiting.put_away(page) if m[0] == "ai" else page) for (bid, page), m in zip(out, ms)]
    if img:
        for (bid, _), m in zip(out, ms):
            if m[0] not in ("tools", "agent") and m[4]:
                mirror_img.remember(base or mirror_img.url(pane["id"]), pane.get("sid"), bid, m[4])
    return out


