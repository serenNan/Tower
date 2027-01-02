"""Antigravity CLI（agy）派出的 subagent 只读发现与状态映射。

agy 通过 invoke_subagent 工具派生独立 UUID 会话，日志位于主会话同级 brain 目录下：
  <brain>/<conversationId>/.system_generated/logs/transcript_full.jsonl
主会话 transcript_full.jsonl 中：
  - MODEL/PLANNER_RESPONSE 的 tool_calls 含 invoke_subagent（Role / TypeName / Model）
  - 紧随的 MODEL/GENERIC 正文含 "conversationId": "<uuid>"
  - 结束标记：主会话 SYSTEM/SYSTEM_MESSAGE 含 sender=<uuid>（正常回信）或 with id "<uuid>"（报错/停止）
按 (path, mtime_ns, size) 缓存主会话扫描结果，左栏与轮询热路径不重复全读。"""
import json
import os
import re
import time
from pathlib import Path

from tower_app.features.web.core.mirror_transcript import _tail_lines
from tower_app.features.web.core.step_rows import is_transcript

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
CONV_ID_RE = re.compile(r'"conversationId"\s*:\s*"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"')
SENDER_RE = re.compile(r"\bsender=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b")
SYS_ID_RE = re.compile(r'with id "([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"')
RUN_SEC, MAX = 300, 20
COLOR = {"在跑": "#1f9d55", "完成": "#2f6fdb", "已停": "#8b8d98"}
_SCAN_CACHE = {}  # main_path -> (mtime_ns, size, items_dict, done_set)
_CACHE_MAX = 128


def is_agy(main_path):
    return bool(main_path and is_transcript(str(main_path)))


def _brain_root(main_path):
    """<brain>/<sid>/.system_generated/logs/transcript_full.jsonl -> <brain> Path。"""
    p = Path(main_path)
    return p.parents[3] if len(p.parents) >= 4 else None


def _resolve_sub_log(main_path, aid):
    if not aid or not UUID_RE.fullmatch(aid):
        return None
    root = _brain_root(main_path)
    if not root:
        return None
    try:
        root_real = root.resolve(strict=True)
        cand = (root / aid / ".system_generated" / "logs" / "transcript_full.jsonl").resolve(strict=True)
    except OSError:
        return None
    try:
        cand.relative_to(root_real)
    except ValueError:
        return None
    return cand if cand.is_file() else None


def _scan(main_path):
    """扫描主 agy transcript_full.jsonl -> ({aid: meta_dict}, done_aids_set)；按 (mtime_ns, size) 缓存。"""
    key = str(main_path)
    try:
        st = os.stat(key)
    except OSError:
        _SCAN_CACHE.pop(key, None)
        return {}, set()
    sig = (st.st_mtime_ns, st.st_size)
    hit = _SCAN_CACHE.get(key)
    if hit and hit[0] == sig:
        return hit[1], hit[2]

    items, done = {}, set()
    pending = []  # [(tid, desc, model)]
    try:
        with open(key, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if "invoke_subagent" not in line and "conversationId" not in line and "sender=" not in line and 'with id "' not in line:
                    if pending and '"PLANNER_RESPONSE"' in line:
                        pending = []
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                src, typ = o.get("source"), o.get("type")
                if src == "MODEL" and typ == "PLANNER_RESPONSE":
                    step = o.get("step_index")
                    pending = []
                    for idx, tc in enumerate(o.get("tool_calls") or ()):
                        if isinstance(tc, dict) and tc.get("name") == "invoke_subagent":
                            args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                            desc = str(args.get("Role") or args.get("TypeName") or "subagent").strip()
                            model = str(args.get("Model") or "").strip()
                            if model == "inherit":
                                model = ""
                            pending.append((f"agy-{step}:t{idx}", desc, model))
                elif src == "MODEL" and typ == "GENERIC" and pending:
                    content = o.get("content") or ""
                    cids = CONV_ID_RE.findall(content) if isinstance(content, str) else []
                    for (tid, desc, model), cid in zip(pending, cids):
                        items[cid] = dict(id=cid, tid=tid, desc=desc, model=model)
                    pending = []
                elif src == "SYSTEM" and typ == "SYSTEM_MESSAGE":
                    content = o.get("content") or ""
                    if isinstance(content, str):
                        done.update(SENDER_RE.findall(content))
                        done.update(SYS_ID_RE.findall(content))
    except OSError:
        return {}, set()

    if len(_SCAN_CACHE) >= _CACHE_MAX:
        _SCAN_CACHE.clear()
    _SCAN_CACHE[key] = (sig, items, done)
    return items, done


def agent_file(main_path, aid):
    if not is_agy(main_path):
        return None
    items, _ = _scan(main_path)
    if aid not in items:
        return None
    return _resolve_sub_log(main_path, aid)


def _info(main_path, meta, done, now, *, with_step=True):
    from tower_app.features.web.chat import mirror_activity  # 系统自带的老 Python 跑钩子时导不进这两个，用到才导
    from tower_app.features.web.home.mirror_summary import ago
    aid = meta["id"]
    f = _resolve_sub_log(main_path, aid)
    if not f:
        return None
    try:
        st = f.stat()
    except OSError:
        return None
    fin = aid in done
    status = "完成" if fin else "在跑" if now - st.st_mtime < RUN_SEC else "已停"
    step = None
    if with_step and status == "在跑":
        try:
            step = mirror_activity.last_step(_tail_lines(str(f), 128 * 1024)[0])
        except OSError:
            pass
    return dict(id=aid, desc=meta["desc"][:80], model=meta["model"],
                status=status, color=COLOR[status], step=step, mt=st.st_mtime, ago=ago(st.st_mtime, now))


def running(main_path, now=None):
    if not is_agy(main_path):
        return []
    now = time.time() if now is None else now
    items, done = _scan(main_path)
    out = []
    for meta in items.values():
        if meta["id"] in done:
            continue
        info = _info(main_path, meta, done, now, with_step=False)
        if info and info["status"] == "在跑":
            out.append(dict(id=info["id"], model=info["model"], desc=info["desc"][:60], mt=info["mt"]))
    out.sort(key=lambda a: -a["mt"])
    return out


def list_agents(main_path, now=None):
    if not is_agy(main_path):
        return None
    items, done = _scan(main_path)
    if not items:
        return None
    now = now or time.time()
    out = [info for meta in items.values() if (info := _info(main_path, meta, done, now))]
    out.sort(key=lambda a: (a["status"] != "在跑", -a["mt"]))
    return out[:MAX] or None


def get(main_path, aid, now=None):
    if not is_agy(main_path):
        return None
    items, done = _scan(main_path)
    meta = items.get(aid)
    return _info(main_path, meta, done, now or time.time()) if meta else None


def tool_map(main_path):
    if not is_agy(main_path):
        return {}
    items, _ = _scan(main_path)
    return {m["tid"]: (m["id"], m["model"]) for m in items.values() if _resolve_sub_log(main_path, m["id"])}
