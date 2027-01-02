"""mirror_question_index.py — 提问目录用的瘦身记录：整份会话只在第一次读，之后只读新增的那段。

每来一条新消息页面就要一次提问目录，会话记录可达几百 MB；整份读进来再切行、解析，会占住整个看板进程好几秒。
这里逐行读，只留判定「哪些是用户的提问、哪一问回了在等你卡、哪支被撤回」要用的字段，再交给同一个解析器，
所以结果跟整份解析一致。只认 Claude 的记录；Codex 段落链、pi、agy、opencode 仍走原来的读法。"""
import hashlib
import json
import sys
import threading

import tower_app.features.web.core.mirror_follow as follow
import tower_app.features.web.chat.mirror_branch as mirror_branch

_KEEP = ("type", "subtype", "uuid", "parentUuid", "sessionId", "isMeta", "isCompactSummary", "timestamp")
_SHARED = {"type", "subtype", "uuid", "parentUuid", "sessionId"}  # 上一行的 uuid 就是下一行的 parentUuid，会话号每行都一样：只存一份
_CARD = "AWAITING"  # AI 正文里只有带这个标头的才可能是在等你卡，其余不影响目录
_NIL = {}  # 占位：块的序号参与条目 id，丢掉的块也要占住位置
_NO_TEXT = {r: {"role": r, "content": []} for r in ("user", "assistant")}  # 整条都与目录无关（多数行）：共用一份
_CACHE_MAX = 8
_CACHE, _LOCK = {}, threading.Lock()


class _Rows(list):
    """只追加、条目不再改：接着读时浅拷一份就够，不必逐条深拷。"""

    def __deepcopy__(self, memo):
        return _Rows(self)


def _image(block):
    """图片只留个能区分的短替身（目录只要张数）。"""
    src = block.get("source")
    if not isinstance(src, dict) or not isinstance(src.get("data"), str) or not src["data"]:
        return block
    return {"type": "image", "source": dict(src, data=hashlib.sha1(src["data"].encode()).hexdigest())}


def _block(role, b):
    if not isinstance(b, dict):
        return _NIL
    if b.get("type") == "image":
        return _image(b)
    text = b.get("text") if b.get("type") == "text" else b.get("thinking") if b.get("type") == "thinking" else None
    if isinstance(text, str) and (role == "user" or _CARD in text):
        return b
    return _NIL  # 工具调用、工具结果、普通回答


def _content(role, c):
    return [_block(role, b) for b in c] if isinstance(c, list) else c


def _message(role, c):
    got = _content(role, c)
    if role in _NO_TEXT and isinstance(got, list) and all(b is _NIL for b in got):
        return _NO_TEXT[role]
    return {"role": role, "content": got}


def slim(o):
    """一行记录 -> 只留判定用得到的字段；与目录无关的返回 None。"""
    kind = o.get("type")
    if kind not in mirror_branch.CHAIN or o.get("isSidechain"):
        return None
    out = {k: sys.intern(o[k]) if k in _SHARED and type(o[k]) is str else o[k] for k in _KEEP if k in o}
    if kind in ("user", "assistant"):
        m = o.get("message") if isinstance(o.get("message"), dict) else {}
        role = m.get("role") or kind
        out["message"] = _message(role, [] if o.get("isCompactSummary") else m.get("content"))
    elif kind == "attachment":
        a = o.get("attachment") if isinstance(o.get("attachment"), dict) else {}
        out["attachment"] = {"type": a.get("type")}
        if a.get("type") == "queued_command":
            out["attachment"]["prompt"] = _content("user", a.get("prompt"))
    elif isinstance(o.get("content"), str) and _CARD in o["content"]:  # 系统提示也会画成 AI 正文
        out.update(content=o["content"], level=o.get("level"))
    return out


def _feed(rows, lines):
    for ln in lines:
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        got = slim(o) if isinstance(o, dict) else None
        if got is not None:
            rows.append(got)


def rows(path):
    """-> 瘦身后的记录列表（调用方只读）；记录长大只读新增部分，并发同一路径只有一个在读。读不了抛 OSError。"""
    key = str(path)
    with _LOCK:
        slot = _CACHE.pop(key, None) or {"lock": threading.Lock(), "rec": None}
        _CACHE[key] = slot  # 移到最近位置
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
    with slot["lock"]:
        slot["rec"] = follow.advance(path, slot["rec"], _Rows, _feed)
        return slot["rec"].view
