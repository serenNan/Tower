"""会话内 AI 创建的定时任务提取：解析 Claude transcript 的 CronCreate / CronDelete 记录，
过滤已取消、已过期的一次性任务和超期周期任务，供右侧「任务」区顶部只读展示。
按路径缓存并增量读：会话每写一行都会让文件变长，整份重读上百 MB 的记录会拖慢所有页面。"""
import datetime as dt
import html
import json
import re
import threading
import time

import tower_app.features.web.core.mirror_follow as follow

_LOCK = threading.Lock()
_CACHE = {}  # 路径 -> {"lock", "rec"}（保留原始时间字段，输出前按 now 过滤）
_CACHE_MAX = 128
_ID_RE = re.compile(r"Scheduled\s+(?:recurring job|one-shot task)\s+([0-9a-f]{4,32})\b", re.I)
_DEL_RE = re.compile(r"Cancelled\s+job\s+([0-9a-f]{4,32})\b", re.I)
_AGY_ID_RE = re.compile(r"task id:\s*(\S+)", re.I)
_AGY_OK = {"RUNNING", "DONE", "SUCCESS", "OK"}
_DOW_MAP = {"0": "周日", "7": "周日", "1": "周一", "2": "周二", "3": "周三", "4": "周四", "5": "周五", "6": "周六",
            "1-5": "工作日", "0,6": "周末", "6,0": "周末", "6-7": "周末"}


def _title(prompt):
    """取 prompt 第一句（冒号/句号/换行前）作简短标题，最多 36 字。"""
    s = " ".join(str(prompt or "").split()).strip()
    if not s:
        return "定时任务"
    m = re.split(r"[：:。！？!?\n]", s, maxsplit=1)[0].strip()
    out = m if 2 <= len(m) <= 36 else s
    return out[:36] + ("…" if len(out) > 36 else "")


def cn_schedule(cron, human="", recurring=True):
    """常见 5 字段 cron -> 自然中文周期（如「工作日 22:42」「每天 22:03」）；不认识的退回 human 或原串。"""
    parts = str(cron or "").split()
    if len(parts) == 5:
        mi, hr, dom, mon, dow = parts
        if mi.startswith("*/") and hr == "*" and dom == "*" and mon == "*" and dow == "*":
            return f"每 {mi[2:]} 分钟"
        if mi.isdigit() and hr.startswith("*/") and dom == "*" and mon == "*" and dow == "*":
            return f"每 {hr[2:]} 小时"
        if mi.isdigit() and hr.isdigit():
            hm = f"{int(hr):02d}:{int(mi):02d}"
            if dom == "*" and mon == "*":
                if dow == "*":
                    return f"每天 {hm}"
                if dow in _DOW_MAP:
                    return f"{_DOW_MAP[dow]} {hm}"
            if dom.isdigit() and mon.isdigit() and dow == "*":
                tag = "（一次）" if not recurring else ""
                return f"{int(mon):02d}-{int(dom):02d} {hm}{tag}"
    return str(human or cron or "").strip()


def _ts_ms(iso):
    if not isinstance(iso, str) or not iso:
        return 0
    try:
        return int(dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return 0


def _result_text(blk):
    c = blk.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(x.get("text", "") for x in c if isinstance(x, dict) and isinstance(x.get("text"), str))
    return ""


def _fresh():
    return {"pending": {}, "jobs": {}, "agy_pending": []}  # tool_use_id -> ...；agy_pending: [(name, args, ts_ms)]


def _feed_agy(state, o):
    """处理 Antigravity（agy）的 schedule / manage_task(kill) 记录及其相邻 GENERIC 结果。"""
    src, typ = o.get("source"), o.get("type")
    if src not in ("MODEL", "USER_EXPLICIT", "SYSTEM") or not isinstance(o.get("step_index"), int):
        return False
    agy_pending, jobs = state["agy_pending"], state["jobs"]
    ts = _ts_ms(o.get("created_at"))
    if src == "MODEL" and typ == "PLANNER_RESPONSE":
        calls = [tc for tc in (o.get("tool_calls") or []) if isinstance(tc, dict)]
        has = any(tc.get("name") in ("schedule", "manage_task") for tc in calls)
        agy_pending[:] = [(str(tc.get("name") or ""), tc.get("args") if isinstance(tc.get("args"), dict) else {}, ts)
                          for tc in calls] if has else []
        return True
    if src == "MODEL" and typ == "GENERIC":
        if not agy_pending:
            return True
        name, args, created_ms = agy_pending.pop(0)
        st = str(o.get("status") or "").upper()
        if st not in _AGY_OK:
            return True
        if name == "manage_task" and str(args.get("Action") or "").lower() == "kill":
            tid = str(args.get("TaskId") or "").strip()
            if tid:
                jobs.pop(tid, None)
        elif name == "schedule":
            m = _AGY_ID_RE.search(str(o.get("content") or ""))
            if not m:
                return True
            jid = m.group(1)
            cron = str(args.get("CronExpression") or "").strip()
            dur = args.get("DurationSeconds")
            rec = bool(cron)
            base_ms = created_ms or ts
            next_ms = 0 if rec else (base_ms + int(dur) * 1000 if isinstance(dur, (int, float)) and dur > 0 else 0)
            human = "" if rec else (f"{int(dur)} 秒后" if isinstance(dur, (int, float)) and dur > 0 else "")
            jobs[jid] = {
                "id": jid, "title": _title(args.get("Prompt")), "cron": cron, "human": human,
                "recurring": rec, "next_ms": next_ms, "max_age_ms": 30 * 86400 * 1000, "created_ms": base_ms,
            }
        return True
    agy_pending.clear()
    return True


def _feed(state, rows):
    """逐行累加定时任务的创建/取消；rows 是字节行，只有带关键字或在等结果的行才解析。"""
    pending, jobs, agy_pending = state["pending"], state["jobs"], state["agy_pending"]
    for line in rows:
        if (b"CronCreate" not in line and b"CronDelete" not in line
                and b'"schedule"' not in line and b'"manage_task"' not in line
                and not agy_pending
                and not (pending and any(k.encode() in line for k in pending))):
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        if _feed_agy(state, o):
            continue
        content = (o.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        ts = _ts_ms(o.get("timestamp"))
        tur = o.get("toolUseResult") if isinstance(o.get("toolUseResult"), dict) else None
        for b in content:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            if bt == "tool_use" and b.get("name") in ("CronCreate", "CronDelete"):
                tid, inp = b.get("id"), b.get("input")
                if isinstance(tid, str) and isinstance(inp, dict):
                    pending[tid] = (b["name"], inp, ts)
            elif bt == "tool_result" and b.get("tool_use_id") in pending:
                kind, inp, created_ms = pending.pop(b["tool_use_id"])
                if b.get("is_error"):
                    continue
                txt = _result_text(b)
                if kind == "CronDelete":
                    jid = (tur and tur.get("id")) or inp.get("id")
                    if not jid:
                        m = _DEL_RE.search(txt)
                        jid = m[1] if m else None
                    if jid:
                        jobs.pop(str(jid), None)
                else:
                    jid = (tur and tur.get("id")) or ((m := _ID_RE.search(txt)) and m[1])
                    if not jid:
                        continue
                    rec = inp.get("recurring")
                    if tur and "recurring" in tur:
                        rec = bool(tur["recurring"])
                    elif rec is None:
                        rec = "one-shot" not in txt.lower()
                    jobs[str(jid)] = {
                        "id": str(jid),
                        "title": _title(inp.get("prompt")),
                        "cron": str(inp.get("cron") or ""),
                        "human": str((tur and tur.get("humanSchedule")) or ""),
                        "recurring": bool(rec),
                        "next_ms": int((tur and tur.get("nextFireAt")) or 0),
                        "max_age_ms": int((tur and tur.get("maxAgeMs")) or 30 * 86400 * 1000),
                        "created_ms": created_ms or ts,
                    }


def _records(path):
    """-> 去重且扣除 CronDelete 后的原始记录；记录长大只读新增部分，并发同一路径只有一个在读。"""
    key = str(path)
    with _LOCK:
        if len(_CACHE) >= _CACHE_MAX and key not in _CACHE:
            _CACHE.clear()
        slot = _CACHE.setdefault(key, {"lock": threading.Lock(), "rec": None})
    with slot["lock"]:
        slot["rec"] = follow.advance(path, slot["rec"], _fresh, _feed)
        return list(slot["rec"].view["jobs"].values())


def collect(path, *, now=None):
    """transcript 路径 -> 当前会话生效中的定时任务 [{id,title,schedule,cron,recurring,next_at}]。"""
    if not path:
        return []
    try:
        raw = _records(path)
    except OSError:
        return []
    now_ms = int((time.time() if now is None else now) * 1000)
    out = []
    for j in raw:
        if not j["recurring"] and j["next_ms"] and j["next_ms"] < now_ms:
            continue
        if j["recurring"] and j["created_ms"] and j["max_age_ms"] and (j["created_ms"] + j["max_age_ms"] < now_ms):
            continue
        out.append({
            "id": j["id"],
            "title": j["title"],
            "schedule": cn_schedule(j["cron"], j["human"], j["recurring"]),
            "cron": j["cron"],
            "recurring": j["recurring"],
            "next_at": j["next_ms"] // 1000 if j["next_ms"] else 0,
        })
    out.sort(key=lambda x: (0 if x["recurring"] else 1, x["next_at"] or 10**12, x["id"]))
    return out


def box(crons):
    """首屏载体：藏在会话页里，前端 mount 时读，避免等第一轮轮询。"""
    data = html.escape(json.dumps(crons or [], ensure_ascii=False), quote=True)
    return f'<div id="cronsrc" data-crons="{data}" hidden></div>'
