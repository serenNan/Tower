"""mirror_transcript_parse.py — transcript 的对话、图片与工具条目解析。"""
import html

from tower_app.features.sessions.bgtasks import timeline
import tower_app.features.web.chat.mirror_branch as mirror_branch
import tower_app.features.web.chat.mirror_img as mirror_img
from tower_app.features.web.chat import mirror_turn_changes
import tower_app.features.web.chat.mirror_subagents as mirror_subagents
import tower_app.features.web.chat.mirror_tools as mirror_tools
from tower_app.features.web.core.mirror_transcript import TOOL_ID, _classify, _entry, _secs, _texts, answers, fmt_dur

IDLE_NOTICE = "Compacted while idle"  # 空闲压缩后 CLI 追加的英文提示（informational notice）


def _msg_items(out, e, starts=None, source=None, attach=False):
    """一条 user/assistant 消息 -> 追加文字、图片、派 subagent 小卡片、选择题回答条目。starts：tool_use id -> 启动时间戳（算后台命令用时）。

    peer 条目带第 5 项发送方 pane 号（'' 表示旧格式没带），其余角色照旧 5 项。"""
    n0 = len(out)
    if e[0] == "assistant" and isinstance(e[1], list):
        for b in e[1]:
            if isinstance(b, dict) and b.get("type") == "thinking" and b.get("_agy") and isinstance(b.get("thinking"), str) and b["thinking"].strip():
                out.append(("think", "", b["thinking"].strip(), e[2] or "", []))
    for t in _texts(e[0], e[1]):
        c = _classify(e[0], t)
        if c and c[0] == "bg":  # 后台命令：用启动那条 Bash 的时间戳算用时
            tid = TOOL_ID.search(t)
            s = _secs((starts or {}).get(tid.group(1)), e[2]) if tid and e[2] else None
            c = (*c[:2], c[2] + (f" · 用时 {fmt_dur(s)}" if s is not None else ""))
        if c and c[2] and (source or not out or out[-1][:3] != c[:3]):
            # 同一条 user 消息里图片块在文字块之前：文字直接并入前面的纯图「你」气泡，不再拆成两条
            if (attach and e[0] == "user" and c[0] == "me" and len(out) == n0 and out
                    and out[-1][0] == "me" and not out[-1][2] and out[-1][4] and out[-1][3] == (e[2] or "")):
                prev = out[-1]
                out[-1] = ("me", c[1], c[2], prev[3], prev[4], *prev[5:])
                continue
            out.append((*c[:3], e[2] or "", [], c[3] if len(c) > 3 else ""))
    if e[0] == "user":
        out += [("ans", "", a, e[2] or "", []) for a in answers(e[1])]
    imgs = mirror_img.extract(e[1])
    tool = any(isinstance(b, dict) and b.get("type") == "tool_result" for b in e[1])
    if imgs and len(out) > n0:
        out[-1][4].extend(imgs)
    elif (attach and imgs and not tool and out and out[-1][0] == ("me" if e[0] == "user" else "ai")
          and out[-1][3] == (e[2] or "")):
        out[-1][4].extend(imgs)
    elif imgs and not (out and out[-1][3] == (e[2] or "") and out[-1][4] == imgs):  # 只有图的消息（截图、tool_result 里的图）
        out.append(("me" if e[0] == "user" and not tool else "ai", "", "", e[2] or "", imgs))
    if e[0] == "assistant":  # 派 subagent 的调用：主对话流里显示成小卡片（who 带 model 和 tool_use id，渲染时对 agentId）
        out += [x for x in (("agent", f"{m}\0{i}", d, e[2] or "", []) for d, m, i in mirror_subagents.calls(e[1]))
                if not any(o[:2] == x[:2] for o in out[-20:])]  # 同一次调用记两次只留一张
    if source:
        for i in range(n0, len(out)):
            row = out[i]
            src = {"id": mirror_img.bid("source", f"{source}:{i - n0}", "")}
            # peer 行多一项发送方 pane，塞完仍是 7 项：前 6 项 + 源 id
            out[i] = (*row[:6], src) if len(row) > 5 else (*row, None, src)

def _bg_text(o):
    """与 Claude 完成通知同一种写法：命令 · 退出码 N · 用时。渲染时会先反转义一次，这里先转好。"""
    parts = [html.escape(o["label"], quote=False)] if o["label"] else []
    if o["code"] is not None:
        parts.append(f"退出码 {o['code']}")
    if o["secs"] is not None:
        parts.append(f"用时 {fmt_dur(o['secs'])}")
    return " · ".join(parts) or "后台命令"

def _ordered_message(out, acc, o, e, starts, side, tools, seen):
    """按源块依次输出，工具结果仍由全窗口 Acc 配对；源 uuid/块号稳定去重。"""
    role, content, ts = e
    blocks = content if isinstance(content, list) else [content]
    for i, block in enumerate(blocks):
        source = f'{o["uuid"]}:{i}' if o.get("uuid") else None
        if source and source in seen:
            continue
        if source:
            seen.add(source)
        part = [block] if isinstance(content, list) else block
        _msg_items(out, (role, part, ts), starts, source, attach=i > 0)
        if tools and isinstance(block, dict) and block.get("type") == "tool_use":
            message = dict(o.get("message") or {}, content=[block])
            out.add_tools(acc.take(dict(o, message=message), side), ts, o.get("uuid") or id(o))


def _compact_fold(o, out, after):
    """压缩那一组（boundary、摘要、重新附带的文件、空闲压缩提示）折成一行 ("compact", 触发方式, "上下文已压缩", ts)。
    -> 这行 o 是否已被吃掉；after：boundary 之后、第一条真消息之前，这段里的附件都是压缩带回来的，不画。"""
    t, st = o.get("type"), o.get("subtype")
    if t == "system" and st == "compact_boundary":
        trig = (o.get("compactMetadata") or {}).get("trigger")
        out.append(("compact", "manual" if trig == "manual" else "", "上下文已压缩", o.get("timestamp") or "", []))
        return True
    if t == "system" and st == "informational" and str(o.get("content")).startswith(IDLE_NOTICE):
        for i in range(len(out) - 1, max(len(out) - 4, -1), -1):
            if out[i][0] == "compact":
                out[i] = ("compact", "idle", *out[i][2:])
                break
        return True
    return t == "attachment" and after


def _fold_thinks(out):
    """同一轮（相邻用户消息/正文回复之间）的多次 agy 思考合为一条，锚在首条位置以保持 source_id 稳定。"""
    if not any(r[0] == "think" for r in out):
        return
    folded, cur, segs = [], None, []
    for row in out:
        role = row[0]
        if role in ("me", "peer", "compact", "done") or (role == "ai" and row[2]):
            cur, segs = None, []
            folded.append(row)
        elif role == "think":
            if cur is None:
                cur = len(folded)
                segs = [(row[2], row[3])]
                folded.append(row)
            else:
                segs.append((row[2], row[3]))
                base = folded[cur]
                folded[cur] = ("think", list(segs), "\n\n".join(t for t, _ in segs), base[3], base[4], *base[5:])
        else:
            folded.append(row)
    out[:] = folded


def _parse(lines, side=False, whole=True, tools=True):
    return _parse_objs(mirror_tools.objs(lines, notes=True), side, whole, tools)


def _parse_objs(objs, side=False, whole=True, tools=True):
    """同 _parse，入参是已经解开的记录。"""
    objs = mirror_branch.current(objs, side)
    acc, out = mirror_tools.Acc(objs if tools else []), mirror_tools.Ms()
    starts, seen, after = {}, set(), False
    for o in objs:
        if not side and not o.get("isSidechain"):
            if o.get("type") == "system" and o.get("subtype") == "compact_boundary":
                after = True
            elif o.get("type") in ("user", "assistant") and not o.get("isCompactSummary"):
                after = False
            if _compact_fold(o, out, after):
                continue
        e = _entry(o, side)
        if e and e[0] == "assistant" and isinstance(e[1], list):
            starts.update({b["id"]: e[2] for b in e[1] if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id")})
        if e and e[0] in ("user", "assistant"):
            _ordered_message(out, acc, o, e, starts, side, tools, seen)
        elif o.get("type") == timeline.ROW:
            out.append(("bg", o["state"], _bg_text(o), o["timestamp"], []))
        elif not side and o.get("type") == "system" and o.get("subtype") == "turn_duration" and o.get("durationMs") is not None:
            out.append(("done", "", str(round(o["durationMs"] / 1000)), o.get("timestamp") or "", []))
        if tools:
            out.add_tools(acc.take(o, side), o.get("timestamp"), o.get("uuid") or id(o))
    _fold_thinks(out)
    if tools:
        mirror_turn_changes.attach(out)
    out.ov = acc.overview(whole) if tools else None
    return out


