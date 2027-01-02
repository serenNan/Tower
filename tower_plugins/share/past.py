"""past.py — 换过工具的分享：把之前会话里的对话接在新会话前面，客户看到的还是一场对话；交接时系统和两边助手的来回不给客户看。
接在哪：看到新会话的「刚被接管」那一段就说明到头了，前面接旧会话。翻旧页、看图、看全文同理往前找。哪些算交接来回由 trace.py 按整份记录定。"""
import hashlib
import json
from urllib.parse import parse_qs

from . import masking, switch, trace

LEAVE, ENTER, ACK, is_prompt = trace.LEAVE, trace.ENTER, trace.ACK, trace.is_prompt
TAIL = 30  # 接在前面的旧对话先给这么多，再早的往上翻
NOTE = "已换新助手接着处理，之前的对话都在"


_SIDE = ("act", "chg", "plan", "goals", "subs", "todo", "sleep", "mat", "docs", "arts", "docbody")  # 对话以外的栏目：讲的是交接就整栏不给
_BLANK = {"goals": "", "mat": ""}
_WORDS = ("交接书", "交接文档", "交接正文", "接管")  # 助手自己写的状态里才会这么说；文件名、正文不按字面猜


def _side(key, val):
    """成品、文档逐项去掉交接文件；任务和状态讲的是交接就整栏不给。"""
    if isinstance(val, list):
        return [x for x in val if not trace.leaks(json.dumps(x, ensure_ascii=False))]
    text = json.dumps(val, ensure_ascii=False)
    told = trace.leaks(text) or key == "sleep" and ("交接" in text or "接管" in text) or key in ("act", "plan", "goals") and any(w in text for w in _WORDS)
    return _BLANK.get(key) if told else val


def tidy(msgs):
    """只凭这一页去掉交接来回 -> (留下的, 是否看到了会话开头)。"""
    rows = [(i, "ai" if (r := masking.role(m.get("html") or "")) == "ai" else r, m.get("html") or "", m) for i, m in enumerate(msgs)]
    marks = trace.mark(rows, False)
    return [m for i, m in enumerate(msgs) if not marks[i][0]], any(v[0] == "in" for v in marks.values())


def _clean(msgs, marks):
    """按整份记录的标记去掉交接来回，再按这一页补一遍 -> (留下的, 是否看到了会话开头, 是否从写交接的中间开始)。"""
    whys = trace.why([m.get("id") for m in msgs], marks)
    kept, start = tidy([m for m, w in zip(msgs, whys) if not w])
    return kept, start or "in" in whys, bool(whys) and whys[0] == "out"


def _now(share, pane):
    """现在这个会话的标记；没换过工具的分享不用读整份记录。"""
    chain = switch.past(share)
    if not chain and not share.get("swap"):
        return {}
    return trace.spans(pane, entered=bool(chain), left=bool(share.get("swap")), locked=switch.busy(share), run=str(share.get("swap") or ""))


def _was(share, chain, i):
    return trace.spans(_pane(share, chain[i]), entered=i > 0, left=True, locked=True)


def _pane(share, one):
    return {"id": share["pane_id"], "agent": one["agent"], "sid": one["sid"], "cwd": one.get("cwd") or "", "status": "空闲"}


def _draw(pane, items):
    import tower_app.features.web.chat.mirror_feed_delta as delta
    import tower_app.features.web.chat.mirror_sessions as sess
    return delta.messages(sess._bubbles(items, pane))


def _tail(pane, marks, entered):
    """这个会话最后一段给客户看的对话 -> (消息, 是否已经到它的开头)。"""
    rows = [r for r in trace.read(pane, [trace.LEAVE] + [trace.ENTER] * entered) if not marks.get(r[0], ("",))[0]]
    return _draw(pane, [r[3] for r in rows[-TAIL:]]), len(rows) <= TAIL and any(v[0] == "in" for v in marks.values())


def _note(one):
    key = hashlib.sha1(("note:" + one["sid"]).encode()).hexdigest()[:12]
    return [{"id": key, "v": "1", "html": f'<div class="b note" data-id="{key}" data-v="1">{NOTE}</div>'}] if one.get("note") else []


def _until(share, chain):
    """这几段旧会话的尾巴，接到能接的地方为止。"""
    if not chain:
        return []
    i = len(chain) - 1
    pane, marks = _pane(share, chain[i]), _was(share, chain, i)
    key = ("tail", pane["id"], pane["sid"], i, trace._stamp(pane))
    got = trace._get(key) if key[-1] else None
    if not got:
        got = _tail(pane, marks, i > 0)
        if key[-1]:
            trace._keep(key, got)
    return (_until(share, chain[:-1]) if got[1] else []) + got[0] + _note(chain[i])


def stitch(data, share, query="", pane=None):
    """访客要的对话 JSON：去掉交接来回；看到会话开头就在前面接上旧会话；要的那条在旧会话里就去旧会话翻。"""
    if share.get("past") or share.get("swap"):
        data = {k: _side(k, v) if k in _SIDE and v else v for k, v in data.items()}
    if not isinstance(data.get("msgs"), list):
        if isinstance(data.get("questions"), list):
            return {**data, "questions": [q for q in data["questions"] if not is_prompt(str(q.get("text") or ""))]}
        return data
    chain, before = switch.past(share), (parse_qs(query).get("before") or [""])[0]
    if data.get("error") and before and chain:
        found = _older(share, chain, before, (parse_qs(query).get("until") or [None])[0])
        if found:
            return found
    marks = _now(share, pane) if pane else {}
    kept, start, middle = _clean(data["msgs"], marks)
    onward = "after" in parse_qs(query)  # 往后翻的一页，前面不接东西
    front = _until(share, chain) if start and not onward else []
    if middle and not before and not onward:  # 整个窗口都被写交接占了：把之前的对话补回来，别让客户看到空白
        own, top = _tail(pane, marks, bool(chain))
        have = {m["id"] for m in kept}
        front = (_until(share, chain) if top else []) + [m for m in own if m["id"] not in have]
    return _join(data, kept, front, before)


def _join(data, kept, front, before):
    out = {**data, "msgs": front + kept}
    if len(out["msgs"]) != len(data["msgs"]) or front or "order" in data:
        out["order"] = [m["id"] for m in out["msgs"]]
    if front and before:
        out["more"] = True
    return out


def _older(share, chain, before, until):
    import tower_app.features.web.chat.mirror_history as history
    import tower_app.features.web.chat.mirror_sessions as sess
    for i in range(len(chain) - 1, -1, -1):
        pane = _pane(share, chain[i])
        data = history.page(sess.transcript_path(pane), pane, before, True, until=until)
        if not data.get("error"):
            kept, start, _ = _clean(data["msgs"], _was(share, chain, i))
            return _join(data, kept, _until(share, chain[:i]) if start else [], before)
    return None


def content(share, query):
    """旧会话里某条消息的全文 -> JSON 文本或 None。"""
    import tower_app.features.web.chat.mirror_content_api as api
    for one in reversed(switch.past(share)):
        code, body, _ = api.get(_pane(share, one), "/content?" + query)
        if code == 200:
            return body
    return None


def image(share, ref, n):
    """旧会话里某条消息的第 n 张图 -> (类型, 字节) 或 None。"""
    import tower_app.features.web.chat.mirror_sessions as sess
    for one in reversed(switch.past(share)):
        code, mime, raw = sess.image(_pane(share, one), ref, int(n))
        if code == 200:
            return mime, raw
    return None
