"""Claude Code 派出的 subagent：记录在主 transcript 同级的 <sid>/subagents/agent-<id>.jsonl 与 .meta.json。"""
import json
import os
import re
import time
from pathlib import Path

from tower_app.features.web.core.mirror_transcript import _tail_lines


def _display(text):
    from tower_app.features.web.core.mirror_mask import display
    return display(text)


def _ago(ts, now):
    from tower_app.features.web.home.mirror_summary import ago
    return ago(ts, now)

ID = re.compile(r"a[0-9a-f]{6,40}")
RUN_SEC, MAX = 300, 20
CACHE_SEC = 10
COLOR = {"在跑": "#1f9d55", "完成": "#2f6fdb", "已停": "#8b8d98"}
_run_cache = {}
CACHE_MAX, CACHE_KEEP = 200, 3600


def agent_dir(main_path):
    """主 transcript 路径 -> subagents 目录 Path；没有返回 None。"""
    if not main_path:
        return None
    d = Path(main_path).with_suffix("") / "subagents"
    return d if d.is_dir() else None


def agent_file(main_path, aid):
    d = agent_dir(main_path)
    if not d or not ID.fullmatch(aid or ""):
        return None
    try:
        f = (d / f"agent-{aid}.jsonl").resolve(strict=True)
    except OSError:
        return None
    return f if f.parent == d.resolve() and f.is_file() else None


def _meta(f):
    try:
        m = json.loads(f.read_text(encoding="utf-8"))
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def _prune(now):
    gone = [k for k, (_, _, ts) in _run_cache.items() if now - ts > CACHE_KEEP or not os.path.isdir(k)]
    for k in gone:
        _run_cache.pop(k, None)
    for k, _v in sorted(_run_cache.items(), key=lambda kv: kv[1][2])[:max(0, len(_run_cache) - CACHE_MAX)]:
        _run_cache.pop(k, None)


def running(main_path, now=None):
    d = agent_dir(main_path)
    if not d:
        return []
    now = time.time() if now is None else now
    key = str(d)
    hit = _run_cache.get(key)
    try:
        dm = d.stat().st_mtime
    except OSError:
        _run_cache.pop(key, None)
        return []
    if hit and hit[0] == dm and now - hit[2] < CACHE_SEC:
        return list(hit[1])
    try:
        files = [(f, f.stat()) for f in d.iterdir()
                 if f.name.startswith("agent-") and f.name.endswith(".jsonl") and f.is_file()]
    except OSError:
        _run_cache.pop(key, None)
        return []
    out = []
    for f, st in files:
        aid = f.name[6:-6]
        if not ID.fullmatch(aid) or now - st.st_mtime >= RUN_SEC:
            continue
        m = _meta(f.with_name(f"agent-{aid}.meta.json"))
        if m.get("finished") is True or not m:
            continue
        out.append(dict(id=aid, model=_display(str(m.get("model") or "")), desc=_display(str(m.get("description") or m.get("agentType") or ""))[:60], mt=st.st_mtime))
    out.sort(key=lambda a: -a["mt"])
    _run_cache[key] = (dm, out, now)
    _prune(now)
    return list(out)


def _async_ack(o):
    r = o.get("toolUseResult")
    return isinstance(r, dict) and (r.get("isAsync") is True or r.get("status") == "async_launched")


def _done_ids(main_path):
    ids = set()
    try:
        lines = _tail_lines(main_path)[0]
    except OSError:
        return ids
    for ln in lines:
        if b'"tool_result"' not in ln:
            continue
        try:
            o = json.loads(ln)
            c = (o.get("message") or {}).get("content")
        except (ValueError, AttributeError):
            continue
        if o.get("type") == "user" and isinstance(c, list) and not _async_ack(o):
            ids.update(b.get("tool_use_id") for b in c if isinstance(b, dict) and b.get("type") == "tool_result")
    return ids


def _info(f, aid, done, now):
    meta, st = _meta(f.with_name(f"agent-{aid}.meta.json")), f.stat()
    tid = meta.get("toolUseId")
    fin = meta.get("finished") is True or bool(tid and tid in done)
    status = "完成" if fin else "在跑" if now - st.st_mtime < RUN_SEC else "已停"
    step = None
    if status == "在跑":
        try:
            import tower_app.features.web.chat.mirror_activity as mirror_activity
            step = mirror_activity.last_step(_tail_lines(str(f), 128 * 1024)[0])
        except OSError:
            pass
    return dict(id=aid, desc=_display(str(meta.get("description") or meta.get("agentType") or aid))[:80], model=_display(str(meta.get("model") or "")),
                status=status, color=COLOR[status], step=step, mt=st.st_mtime, ago=_ago(st.st_mtime, now))


def list_agents(main_path, now=None):
    d = agent_dir(main_path)
    if not d:
        return None
    now, done, out = now or time.time(), _done_ids(main_path), []
    for f in d.glob("agent-*.jsonl"):
        aid = f.name[6:-6]
        if ID.fullmatch(aid) and f.is_file() and not f.is_symlink():
            out.append(_info(f, aid, done, now))
    out.sort(key=lambda a: (a["status"] != "在跑", -a["mt"]))
    return out[:MAX]


def get(main_path, aid, now=None):
    f = agent_file(main_path, aid)
    return _info(f, aid, _done_ids(main_path), now or time.time()) if f else None


def tool_map(main_path):
    d = agent_dir(main_path)
    out = {}
    for f in (d.glob("agent-*.meta.json") if d else []):
        m, aid = _meta(f), f.name[6:-10]
        if m.get("toolUseId") and ID.fullmatch(aid) and not f.is_symlink():
            out[m["toolUseId"]] = (aid, str(m.get("model") or ""))
    return out
