"""mirror_notes.py — 对话页里的一行小字条目：轮末用时（done）、选择题回答（ans）、后台命令通知（bg）、上下文已压缩（compact）。"""
import html
from datetime import datetime

from tower_app.features.web.core.mirror_mask import display
from tower_app.features.web.core.mirror_transcript import fmt_dur

BG = {"completed": ("ok", "后台命令完成"), "failed": ("err", "后台命令失败"), "stopped": ("stop", "后台命令已停止"),
      "ended": ("stop", "后台命令已结束")}  # ended：只知道结束了，不知道成败


def _hm(ts):
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except (ValueError, AttributeError):
        return ""


def _think_segs(who, text, ts):
    if isinstance(who, list) and who:
        out = []
        for seg_text, seg_ts in who:
            if isinstance(seg_text, str):
                shown = display(seg_text).strip()
                if shown:
                    out.append((shown, seg_ts or ""))
        if out:
            return out
    shown = display(text).strip()
    return [(shown, ts or "")] if shown else []


def _render_think(who, text, ts, bid):
    segs = _think_segs(who, text, ts)
    if not segs:
        return ""
    last_text = segs[-1][0]
    first_line = next((ln for ln in last_text.splitlines() if ln.strip()), "")
    brief_head = " ".join(first_line.split())[:60]
    brief = brief_head + ("…" if len(last_text) > len(brief_head) else "")
    badge = f'<span class="thkn">{len(segs)} 段</span>' if len(segs) > 1 else ""
    if len(segs) == 1:
        body = f'<div class="thkp">{html.escape(segs[0][0])}</div>'
    else:
        parts = []
        for idx, (seg_text, seg_ts) in enumerate(segs, 1):
            at = _hm(seg_ts)
            head = f"第 {idx} 步" + (f" · {at}" if at else "")
            parts.append(f'<div class="thki"><div class="thkh">{head}</div><div class="thkp">{html.escape(seg_text)}</div></div>')
        body = "".join(parts)
    return (f'<div class="b thk" data-id="{bid}"><div class="thkc" data-k="thk:{bid}">'
            f'<button type="button" class="thksum" data-tog><span class="chev"></span>'
            f'<span class="thkl">思考</span>{badge}<span class="thks">{html.escape(brief)}</span></button>'
            f'<div class="thkb">{body}</div></div></div>')


def render(role, who, text, ts, bid):
    """-> 一行小字 HTML（不进 markdown）；text 过 mask 再转义。"""
    if role == "think":
        return _render_think(who, text, ts, bid)
    e = html.escape(display(text))
    if role == "compact":  # 压缩那一组只留这一行；英文提示、摘要、重新附带的文件都不画
        at = _hm(ts)
        note = {"idle": "（空闲时自动）", "manual": "（手动）"}.get(who, "")
        return f'<div class="b cmpd" data-id="{bid}">上下文已压缩{" · " + at if at else ""}{note}</div>'
    if role == "done":
        at = _hm(ts)
        tail = f'<span class="at"> · {at} 完成</span>' if at else ""
        return f'<div class="b done" data-id="{bid}"><span class="dur">用时 {fmt_dur(int(text or 0))}</span>{tail}</div>'
    if role == "ans":
        q, _, a = e.partition(" → ")
        return f'<div class="b ans" data-id="{bid}"><span class="q">{q}</span> → <b>{a}</b></div>' if a else f'<div class="b ans" data-id="{bid}">{e}</div>'
    cls, label = BG.get(who, BG["completed"])
    # bg 的命令来自 transcript 的 <summary>（XML），里面已是实体（2&gt;&amp;1）；先 unescape 一次再转义，
    # 否则 &gt; 的 & 会被再转义成 &amp;gt;。unescape 后仍统一 escape，<script> 之类依旧只显示字面量。
    cmd = html.escape(html.unescape(display(text)))
    return f'<div class="b bg {cls}" data-id="{bid}"><span class="bgt">{label}</span> {cmd}</div>'
