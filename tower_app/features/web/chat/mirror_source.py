"""公开记录的只读源索引：只缓存偏移和身份，不缓存大正文/图片。"""
import hashlib
import json
import os
import threading
from collections import OrderedDict

import tower_app.features.web.core.step_rows as agy_parse
import tower_app.features.web.chat.mirror_branch as mirror_branch
import tower_app.features.web.chat.mirror_img as mirror_img
from tower_app.features.web.chat.mirror_transcript_parse import _parse

_CACHE, _LOCK = OrderedDict(), threading.Lock()


def item_id(m):
    if len(m) > 6 and isinstance(m[6], dict) and m[6].get("id"):
        return m[6]["id"]
    return mirror_img.bid(m[0], m[2], m[3])


def revision(path):
    st = os.stat(path)
    return hashlib.sha256(f"{st.st_ino}:{st.st_size}:{st.st_mtime_ns}:{mirror_branch.REVISION}".encode()).hexdigest()[:24]


def _positions(path):
    positions, nodes = [], []
    with open(path, "rb") as stream:
        while True:
            offset, line = stream.tell(), stream.readline()
            if not line:
                break
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            positions.append((offset, o.get("uuid")))
            if o.get("type") in mirror_branch.CHAIN and not o.get("isSidechain"):
                n = {k: o[k] for k in ("type", "uuid", "parentUuid", "sessionId", "isMeta") if k in o}
                n["message"] = {"content": "user" if mirror_branch._user(o) else ""}
                if isinstance(o.get("attachment"), dict):
                    n["attachment"] = {"type": o["attachment"].get("type")}
                nodes.append(n)
    retained = mirror_branch.current(nodes)
    gone = {o.get("uuid") for o in nodes} - {o.get("uuid") for o in retained}
    return [offset for offset, uid in positions if uid not in gone]


def read(path, offset):
    with open(path, "rb") as stream:
        stream.seek(offset)
        return stream.readline()


def index(path):
    rev = revision(path)
    key = (path, rev)
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return rev, _CACHE[key]
    out = {"offsets": _positions(path), "text": {}, "images": {}, "calls": {}, "results": {}}
    agy_pending = []
    for offset in out["offsets"]:
        line = read(path, offset)
        o = json.loads(line)
        for m in _parse([line], tools=False):
            if m[0] in ("me", "ai", "peer"):
                if m[2]:
                    out["text"].setdefault(item_id(m), offset)
                if m[4]:
                    out["images"].setdefault(item_id(m), offset)
        if agy_parse.is_record(o):
            src, typ = o.get("source"), o.get("type")
            if src == "MODEL" and typ == "PLANNER_RESPONSE":
                mid = f"agy-{o['step_index']}"
                calls = [tc for tc in o.get("tool_calls") or [] if isinstance(tc, dict)] if isinstance(o.get("tool_calls"), list) else []
                agy_pending = []
                for n, tc in enumerate(calls):
                    tid = f"{mid}:t{n}"
                    raw_name = str(tc.get("name") or "")
                    out["calls"].setdefault(tid, (offset, agy_parse.TOOLS.get(raw_name, raw_name)))
                    agy_pending.append(tid)
            elif src == "MODEL" and typ == "GENERIC":
                calls, agy_pending = agy_pending, []
                if calls and agy_parse._result_text(o.get("content")):
                    out["results"][calls[0]] = offset
            else:
                agy_pending = []
            continue
        if o.get("isSidechain") or o.get("isMeta"):
            continue
        for block in (o.get("message") or {}).get("content", []) if isinstance((o.get("message") or {}).get("content"), list) else []:
            if not isinstance(block, dict):
                continue
            if o.get("type") == "assistant" and block.get("type") == "tool_use" and block.get("id"):
                out["calls"].setdefault(block["id"], (offset, block.get("name")))
            if o.get("type") == "user" and block.get("type") == "tool_result" and block.get("tool_use_id"):
                out["results"][block["tool_use_id"]] = offset
    if revision(path) != rev:
        raise ValueError("source changed")
    with _LOCK:
        _CACHE[key] = out
        _CACHE.move_to_end(key)
        while len(_CACHE) > 4:
            _CACHE.popitem(last=False)
    return rev, out
