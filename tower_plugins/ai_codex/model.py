"""mirror_codex_model.py — 从 Codex rollout 开头读模型名（turn_context / session_meta 的 model），按路径缓存。"""
import json, threading, time

HEAD, MISS_TTL = 262144, 20  # 只读开头 256KB；没读到的路径 20 秒内不重读
_C, _LOCK = {}, threading.Lock()


def _scan(path):
    try:
        with open(path, "rb") as f:
            data = f.read(HEAD)
    except OSError:
        return ""
    for line in data.split(b"\n"):
        if b'"model"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        p = o.get("payload") if isinstance(o, dict) else None
        if isinstance(p, dict) and o.get("type") in ("turn_context", "session_meta"):
            m = p.get("model") or (p.get("collaboration_mode") or {}).get("settings", {}).get("model")
            if isinstance(m, str) and m:
                return m
    return ""


def model(path):
    """rollout 路径 -> 模型名；读不到返回 ""。"""
    if not path:
        return ""
    hit = _C.get(path)
    if hit and (hit[0] or time.monotonic() - hit[1] < MISS_TTL):
        return hit[0]
    m = _scan(path)
    with _LOCK:
        _C[path] = (m, time.monotonic())
        if len(_C) > 256:
            _C.pop(next(iter(_C)))
    return m
