"""OpenCode 只读适配：真实 sid 的 SQLite 消息、上下文与插件余额缓存。"""
import hashlib, json, math, os, re, sqlite3, time
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import tower_app.features.web.chat.mirror_tools as mirror_tools
from tower_app.features.sessions import local_models
from tower_app.features.sessions.local_models import read as _json, stat as _stat
from tower_app.features.web.core.mirror_mask import display

PREFIX = "opencode:"
SID = re.compile(r"ses_[A-Za-z0-9_]+\Z")
_TOLD = re.compile(r"\n\n<system-reminder>\n（Tower(?:(?!</system-reminder>).)*</system-reminder>\s*\Z", re.S)  # 守卫钩子附在末尾的那段


class _Unavailable(Exception):
    """读取失败不能进入成功结果缓存。"""


def _root(kind):
    override = os.environ.get("TOWER_OPENCODE_" + kind.upper())
    fallback = "~/.local/share" if kind == "data" else "~/.cache"
    return Path(override) if override else Path(os.environ.get("XDG_" + kind.upper() + "_HOME") or os.path.expanduser(fallback)) / "opencode"


def source(pane):
    sid = pane.get("sid")
    return PREFIX + sid if pane.get("agent") == "opencode" and isinstance(sid, str) and SID.fullmatch(sid) else None


def _sid(path):
    sid = path[len(PREFIX):] if isinstance(path, str) and path.startswith(PREFIX) else ""
    return sid if SID.fullmatch(sid) else None


def _signature():
    db = _root("data") / "opencode.db"
    return db, (_stat(db), _stat(Path(str(db) + "-wal")))


def _object(raw):
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else {}
    except (TypeError, ValueError):
        return {}


def _read(db, signature, sid, limit):
    if not signature[0]:
        raise _Unavailable
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as c:
            c.execute("PRAGMA query_only=ON")
            c.execute("BEGIN")
            rows = c.execute("SELECT id,time_created,data FROM message WHERE session_id=? ORDER BY time_created DESC,id DESC LIMIT ?", (sid, limit)).fetchall()
            parts = {}
            if rows:
                ids = [r[0] for r in rows]
                sql = "SELECT id,message_id,data FROM part WHERE message_id IN (" + ",".join("?" for _ in ids) + ") ORDER BY time_created,id"
                for pid, mid, raw in c.execute(sql, ids):
                    parts.setdefault(mid, []).append((pid, _object(raw)))
            return list(reversed(rows)), parts
    except (sqlite3.Error, OSError, ValueError):
        raise _Unavailable from None


@lru_cache(maxsize=128)
def _latest(db, signature, sid):
    if not signature[0]:
        raise _Unavailable
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as c:
            c.execute("PRAGMA query_only=ON")
            row = c.execute("SELECT data FROM message WHERE session_id=? AND json_valid(data) AND json_extract(data,'$.role')='assistant' AND json_extract(data,'$.time.completed') IS NOT NULL ORDER BY time_created DESC,id DESC LIMIT 1", (sid,)).fetchone()
            return _object(row[0]) if row else {}
    except (sqlite3.Error, OSError, ValueError):
        raise _Unavailable from None


def _time(ms):
    try:
        return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        return ""


def _tool(part):
    name = str(part.get("tool") or "tool")
    state = part.get("state") if isinstance(part.get("state"), dict) else {}
    inp = state.get("input") if isinstance(state.get("input"), dict) else {}
    normalized = {"bash": "Bash", "read": "Read", "edit": "Edit", "write": "Write", "grep": "Grep", "glob": "Glob"}.get(name, name)
    if inp.get("filePath"):
        inp = dict(inp, file_path=inp["filePath"])
    title = state.get("title") if isinstance(state.get("title"), str) else ""
    if normalized == "Bash" and not inp.get("description"):
        inp = dict(inp, description=title or inp.get("command") or "")  # OpenCode 不给 bash 描述，用标题或命令当摘要
    status = state.get("status")
    block = {"content": state.get("error") or state.get("output") or "", "is_error": status == "error"} if status in ("completed", "error") else None
    tool = mirror_tools._claude({"id": part.get("callID") or "", "name": normalized, "input": inp}, {part.get("callID"): (block, None)})
    if title and tool.get("kind") not in ("bash", "todo") and (not tool.get("arg") or tool["arg"] == normalized):
        tool["arg"] = mirror_tools._one(title, 120)  # 参数里认不出摘要时用 provider 给的标题
    tool.pop("_ev", None)
    return tool


def messages(path, limit=80):
    sid = _sid(path)
    db, sig = _signature()
    try:
        return _converted(db.resolve(), sig, sid, max(1, min(500, limit))) if sid else None
    except _Unavailable:
        return None


@lru_cache(maxsize=128)
def _converted(db, signature, sid, limit):
    snap = _read(db, signature, sid, limit)
    out = mirror_tools.Ms()
    rows, parts = snap
    for mid, at, raw in rows:
        role = _object(raw).get("role")
        if role not in ("user", "assistant"):
            continue
        for pid, p in parts.get(mid, []):
            kind = p.get("type")
            if kind in ("text", "reasoning") and isinstance(p.get("text"), str) and p["text"].strip():
                stable = "oc-" + hashlib.sha1(f"{PREFIX}{sid}\0{pid}".encode()).hexdigest()[:16]
                shown = _TOLD.sub("", p["text"]).strip() if role == "user" else p["text"].strip()  # 守卫钩子附带的幕后说明不是用户说的
                if not shown:
                    continue
                out.append(("me" if role == "user" else "think" if kind == "reasoning" else "ai", "", display(shown)[:4000], _time(at), [], stable))
            elif kind == "tool" and role == "assistant":
                out.add_tools([_tool(p)], _time(at))
    return mirror_tools.Ms(out[-limit:])


@lru_cache(maxsize=32)
def _balance_files(folder, sig):
    try:
        return tuple(sorted(folder.glob("deepseek-*.json")))
    except OSError:
        return ()


def _balance_source():
    folder = _root("cache") / "quota-provider-state"
    files = _balance_files(folder, _stat(folder))
    return files[0] if len(files) == 1 else None


def _balance(now):
    path = _balance_source()
    if path is None:
        return None
    d = _json(path, _stat(path))
    at = d.get("timestamp")
    if d.get("version") != 2 or d.get("providerId") != "deepseek" or not isinstance(at, (int, float)) or not math.isfinite(at):
        return None
    result = d.get("result")
    entries = result.get("entries") if isinstance(result, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        accounting = entry.get("accounting")
        if entry.get("kind") != "value" or not isinstance(accounting, dict) or accounting.get("resultType") != "balance":
            continue
        value = entry.get("value")
        if isinstance(value, str) and re.fullmatch(r"[¥￥$]-?\d+(?:\.\d+)?", value.strip()):
            return {"value": value.strip().replace("￥", "¥"), "updated_at": at / 1000, "stale": now - at / 1000 > 300 or at / 1000 > now + 60}
    return None


def _valid(n):
    return isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)


def used_tokens(tokens):
    """上下文口径同 Claude：最后一条 assistant 的 输入+缓存读+缓存写，不含输出
    （输出是这一轮新生成的，下一轮才会进上下文）。total 是三者之和，等于含输出，不能直接用。"""
    if not isinstance(tokens, dict):
        return None
    cache = tokens.get("cache")
    if cache is not None and not isinstance(cache, dict):
        return None  # cache 结构坏了不能当"没报"，否则会低估上下文
    cache = cache or {}
    parts = [tokens.get("input"), cache.get("read"), cache.get("write")]
    # 缺 key 的分量按 0 算（上游可能只给其中几项）；给了值就必须是非负数字，
    # 任一坏值整条给未知，不混着猜出假百分比。
    if not any(p is not None for p in parts):
        return None
    if any(p is not None and not (_valid(p) and p >= 0) for p in parts):
        return None
    return sum(int(p) for p in parts if p is not None)


def _declared_limit(latest):
    """消息里自带的 provider 声明（OpenCode 1.19 起 assistant 消息带 model.limit.context）。"""
    model = latest.get("model")
    if isinstance(model, dict):
        limit = model.get("limit")
        if isinstance(limit, dict) and _valid(limit.get("context")) and limit["context"] > 0:
            return limit["context"]
    return None


def _effort(local, model):
    levels = local.get(model, {}).get("supported_reasoning_levels")
    names = [x.get("effort") for x in levels if isinstance(x, dict) and isinstance(x.get("effort"), str)] if isinstance(levels, list) else []
    return names[-1] if names else ""


def card(pane, path, now=None):
    if not _sid(path):
        return None
    now = time.time() if now is None else now
    db, sig = _signature()
    try:
        latest = _latest(db.resolve(), sig, _sid(path))
    except _Unavailable:
        latest = {}
    provider, model = latest.get("providerID"), latest.get("modelID")
    models = _root("cache") / "models.json"
    catalog = _json(models, _stat(models))
    local = local_models.table()
    try:
        info = catalog[provider]["models"][model]
        label = info.get("name") or model if isinstance(info, dict) else model
    except (KeyError, TypeError):
        info, label = {}, model or ""
    try:
        win = info["limit"]["context"]
    except (KeyError, TypeError):
        win = None
    # 窗口优先级：消息自带声明（当轮实际用的，最新鲜）> models.json > 本机 Magpie 声明表。
    # 三级都取不到就保持未知，不拿别的模型窗口顶替。
    win = _declared_limit(latest) or (win if _valid(win) and win > 0 else None)
    if not (_valid(win) and win > 0):
        declared = local.get(model, {}).get("context_length")
        win = declared if _valid(declared) and declared > 0 else None
    if not local.get(model, {}).get("display_name") or "/" in (label or ""):
        label = local.get(model, {}).get("display_name") or label
    used = used_tokens(latest.get("tokens"))
    pct = min(100, max(0, round(used * 100 / win))) if _valid(used) and _valid(win) and win > 0 else None
    return {"pct": pct, "used": used, "win": win if _valid(win) and win > 0 else None,
            "model": label, "effort": _effort(local, model),
            "balance": _balance(now) if provider == "deepseek" or not provider else None, "git": None}


def stamp(path):
    if not _sid(path):
        return ""
    db, sig = _signature()
    models = _root("cache") / "models.json"
    balance = _balance_source()
    return repr((path, str(db), sig, _stat(models), str(balance), _stat(balance) if balance else None, int(time.time() // 30)))
