"""提醒 markdown 解析和事务；原有 checkbox 格式不变，sidecar 保存稳定身份与处理状态。"""
import tower_app.features.coordination.ledger.task_id as ids
import datetime as dt
import functools, math, re, time, uuid

import tower_app.features.notify.reminders.mirror_remind_file as files

ROW = re.compile(r"^- \[( |x|X)\] (.+)$")
SUFFIX = re.compile(r"^(.*?) ⏰ (\d{2})-(\d{2}) (\d{2}):(\d{2})(?: · #([0-9]{1,6}|[A-Z]+))?$")
clear_cache = files.clear_cache


def parse(text, now=None):
    return _parse(text, time.time() if now is None else now)


@functools.lru_cache(maxsize=4096)
def _parse(text, now):
    m = SUFFIX.fullmatch(text)
    if not m or not m[1].strip():
        return None
    year = dt.datetime.fromtimestamp(now).year
    candidates = []
    for y in (year - 1, year, year + 1):
        try:
            candidates.append(dt.datetime(y, *map(int, m.group(2, 3, 4, 5))).timestamp())
        except ValueError:
            continue
    if not candidates:
        return None
    try:
        task = ids.normalize(m[6]) if m[6] else None
    except ValueError:
        return None
    return dict(text=m[1], at=min(candidates, key=lambda x: abs(x - now)), task=task)


def timestamp(value):
    if isinstance(value, bool):
        raise ValueError("invalid time")
    if isinstance(value, str):
        value = dt.datetime.fromisoformat(value).timestamp()
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("invalid time")
    dt.datetime.fromtimestamp(value)
    return float(value)


def _content(text, at, task=None):
    text = " ".join(str(text).split())
    if not 0 < len(text) <= 500:
        raise ValueError("invalid text")
    tail = dt.datetime.fromtimestamp(at).strftime("%m-%d %H:%M")
    return f"{text} ⏰ {tail}" + (f" · #{task}" if task else "")


@functools.lru_cache(maxsize=8)
def _rows(raw):
    return [(n, m) for n, line in enumerate(raw.decode("utf-8").splitlines()) if (m := ROW.fullmatch(line))]


def _scan(raw, meta, now):
    remaining, found = list(meta), []
    for idx, (n, m) in enumerate(_rows(raw)):
        if m[1] != " ":
            continue
        rec = next((x for x in remaining if x.get("raw") == m[2] and isinstance(x.get("id"), str)), None)
        info = parse(m[2], rec["at"] if rec else now)
        if info is None:
            continue
        if rec is not None:
            remaining.remove(rec)
        else:
            rec = dict(id=uuid.uuid4().hex, raw=m[2], at=info["at"], created=now, pane="", name=f'#{info["task"]}' if info["task"] else "")
        found.append((rec, n, idx, info))
    meta[:] = [x[0] for x in found]
    return found


def _public(rec, info, now):
    at = rec["at"]
    return dict(id=rec["id"], text=info["text"], at=at, created=rec["created"], pane=rec.get("pane", ""),
                name=rec.get("name", ""), task=info["task"], due=at <= now and rec.get("ack") != at,
                notified=rec.get("notified") == at)


def refresh(now=None):
    now = time.time() if now is None else now
    def fn(raw, meta):
        rows = _scan(raw, meta, now)
        return raw, meta, [_public(rec, info, now) for rec, _, _, info in rows]
    return files.transact(fn)


def details(text):
    now = time.time()
    def fn(raw, meta):
        hit = next((x for x in _scan(raw, meta, now) if x[0]["raw"] == text), None)
        detail = _public(hit[0], hit[3], now) if hit else parse(text, now)
        return raw, meta, detail
    return files.transact(fn)


def _replace(raw, n, content=None, done=None):
    lines = raw.splitlines(keepends=True)
    old = lines[n]
    end = b"\r\n" if old.endswith(b"\r\n") else b"\n" if old.endswith(b"\n") else b""
    if content is None and done is None:
        del lines[n]
    elif done is not None:
        lines[n] = old[:3] + (b"x" if done else b" ") + old[4:]
    else:
        lines[n] = old[:6] + content.encode() + end
    return b"".join(lines)


def _append(raw, line):
    return raw + (b"\n" if raw and not raw.endswith(b"\n") else b"") + line.encode() + b"\n"


def create(text, at, pane=None, now=None):
    now = time.time() if now is None else now
    at, pane = timestamp(at), pane or {}
    content = _content(text, at, pane.get("task"))
    def fn(raw, meta):
        _scan(raw, meta, now)
        rec = dict(id=uuid.uuid4().hex, raw=content, at=at, created=now, pane=pane.get("id", ""), name=pane.get("name", ""))
        meta.append(rec)
        return _append(raw, "- [ ] " + content), meta, _public(rec, parse(content, now), now)
    return files.transact(fn)


def apply(op, rid, *, text=None, at=None, now=None):
    now = time.time() if now is None else now
    def fn(raw, meta):
        hit = next((x for x in _scan(raw, meta, now) if x[0]["id"] == rid), None)
        if hit is None:
            return raw, meta, False
        rec, n, _, info = hit
        if op in ("done", "delete"):
            raw = _replace(raw, n, done=True) if op == "done" else _replace(raw, n)
            meta.remove(rec)
        elif op == "ack":
            if rec["at"] > now or at is not None and timestamp(at) != rec["at"]:
                return raw, meta, False
            rec["ack"] = rec["at"]
        elif op in ("snooze", "update"):
            new_at = now + 600 if op == "snooze" else timestamp(at)
            content = _content(info["text"] if text is None else text, new_at, info["task"])
            raw = _replace(raw, n, content)
            rec.update(raw=content, at=new_at)
            rec.pop("ack", None)
            rec.pop("notified", None)
        else:
            return raw, meta, False
        return raw, meta, True
    return files.transact(fn)


def mark_notified(rid, at, now=None):
    def fn(raw, meta):
        hit = next((x[0] for x in _scan(raw, meta, time.time() if now is None else now) if x[0]["id"] == rid), None)
        if hit is None or hit["at"] != at or hit.get("ack") == at:
            return raw, meta, False
        hit["notified"] = at
        return raw, meta, True
    return files.transact(fn)


def edit_todo(idx, original, text, at="", pane=""):
    """序号+原文CAS；pane为空时保留现有关联，普通待办不产生关联。"""
    now = time.time()
    try:
        at = timestamp(at) if at != "" else ""
    except (ValueError, TypeError, OverflowError, OSError):
        return False
    def fn(raw, meta):
        old = _scan(raw, meta, now)
        rows = _rows(raw)
        if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < len(rows) or rows[idx][1][2] != original:
            return raw, meta, False
        n, _ = rows[idx]
        hit = next((x[0] for x in old if x[2] == idx), None)
        info = parse(original, now)
        clean = " ".join(str(text).split())
        if not 0 < len(clean) <= 500:
            return raw, meta, False
        content = _content(clean, timestamp(at), info["task"] if info else None) if at != "" else clean
        raw = _replace(raw, n, content)
        if hit:
            hit.update(raw=content, at=timestamp(at) if at != "" else hit["at"])
            hit.pop("ack", None)
            hit.pop("notified", None)
        updated = _scan(raw, meta, now)
        if at != "":
            rec = next((x[0] for x in updated if x[2] == idx), None)
            if rec is not None:
                rec["at"] = at
        return raw, meta, True
    return files.transact(fn)


def todo_change(op, idx=None, text="", today=None):
    text = " ".join(str(text or "").split())
    def fn(raw, meta):
        rows = _rows(raw)
        if op == "add":
            if not 0 < len(text) <= 500:
                return raw, meta, False
            if not raw:
                from tower_app.features.web.core import mirror_plugins as plugins
                raw = plugins.ask("todo.head", default="# 待办事项\n\n", safe=True).encode()
            raw = _append(raw, f"- [ ] {text}（{(today or dt.date.today()):%m-%d} 加）")
        elif op in ("done", "undo", "del") and isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(rows) and rows[idx][1][2] == text:
            raw = _replace(raw, rows[idx][0]) if op == "del" else _replace(raw, rows[idx][0], done=op == "done")
        else:
            return raw, meta, False
        _scan(raw, meta, time.time())
        return raw, meta, True
    return files.transact(fn)
