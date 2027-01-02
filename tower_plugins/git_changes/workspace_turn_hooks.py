"""独立工作树轮次的开始/结束钩子及只读结果索引。"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from contextlib import closing
from datetime import datetime

from tower_app.features.web.core import fail_log
from tower_app import local_config
from tower_plugins.git_changes import workspace_dirty_snapshot as snapshot
from tower_app.features.web.core.mirror_transcript import _classify, _entry, _texts


def _db():
    return Path(os.environ.get("TOWER_TURN_CACHE") or local_config.env_file().parent / "turn-capture") / "turns.db"


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def reply_key(stamp, text):
    try:
        stamp = str(round(datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() * 1000))
    except (ValueError, AttributeError, OverflowError):
        pass
    return _digest(f"{stamp}\0{text.strip()}")


def _reply(path, offset, expected):
    with open(path, "rb") as f:
        end = f.seek(0, 2)
        if end <= offset:
            return None
        start = max(offset, end - 1024 * 1024)
        f.seek(start)
        if start > offset:
            f.readline(1024 * 1024)
        for line in reversed(f.read(1024 * 1024).splitlines()):
            try:
                obj = json.loads(line)
                entry = _entry(obj) if isinstance(obj, dict) else None
            except (ValueError, TypeError, AttributeError):
                continue
            if not entry:
                continue
            if entry[0] == "user" and any(_classify("user", t) for t in _texts(*entry[:2])):
                break
            if entry[0] == "assistant":
                for text in reversed(_texts(*entry[:2])):
                    part = _classify("assistant", text)
                    if part and (not expected or part[2] == expected.strip()):
                        return reply_key(entry[2], part[2])
    return None


def _schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS active(sid TEXT PRIMARY KEY,root TEXT,head TEXT,src TEXT,
      off INTEGER, token TEXT, started REAL, files TEXT);
    CREATE INDEX IF NOT EXISTS by_root ON active(root);
    CREATE TABLE IF NOT EXISTS result(sid TEXT,key TEXT,at REAL,data TEXT,PRIMARY KEY(sid,key));
    """)


def handle(action, data):
    sid = data.get("session_id")
    src = data.get("transcript_path")
    if action not in ("start", "stop") or not isinstance(sid, str) or not sid or not isinstance(src, str) or not src:
        return
    path = _db()
    root = snapshot.linked_root(data.get("cwd")) if action == "start" else None
    if (action == "start" and not root) or (action == "stop" and not path.exists()):
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    token = str(data.get("turn_id") or "")
    now = time.time()
    with closing(sqlite3.connect(path, timeout=8)) as db, db:
        _schema(db)
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM active WHERE started < ?", (now-86400,))
        if action == "start":
            db.execute("DELETE FROM result WHERE at < ?", (now-30*86400,))
            owner = db.execute("SELECT token FROM active WHERE sid=?", (sid,)).fetchone()
            if token and owner == (token,):
                return
            db.execute("DELETE FROM active WHERE sid=?", (sid,))
            overlap = db.execute("SELECT 1 FROM active WHERE root=?", (str(root),)).fetchone()
            if overlap:
                db.execute("UPDATE active SET files=NULL WHERE root=?", (str(root),))
            head = snapshot.git(root, "rev-parse", "--verify", "HEAD").decode().strip()
            off = os.path.getsize(src) if os.path.isfile(src) else 0
            files = None if overlap else json.dumps(snapshot.dirty(root, head), ensure_ascii=False)
            db.execute("INSERT INTO active VALUES(?,?,?,?,?,?,?,?)",
                       (sid, str(root), head, src, off, token, now, files))
            return
        row = db.execute("SELECT root,head,src,off,token,files FROM active WHERE sid=?", (sid,)).fetchone()
        if not row or (token and row[4] and row[4] != token):
            return
        db.execute("DELETE FROM active WHERE sid=?", (sid,))
        if row[2] != src or row[5] is None:
            return
        root = Path(row[0])
        if snapshot.linked_root(data.get("cwd")) != root:
            return
        key = _reply(src, row[3], data.get("last_assistant_message"))
        if key:
            changes = snapshot.finish(root, row[1], json.loads(row[5]))
            if changes:
                db.execute("INSERT OR REPLACE INTO result VALUES(?,?,?,?)",
                           (sid, key, now, json.dumps(changes, ensure_ascii=False)))
                db.execute("DELETE FROM result WHERE sid=? AND rowid NOT IN "
                           "(SELECT rowid FROM result WHERE sid=? ORDER BY at DESC LIMIT 100)", (sid, sid))


def for_session(sid, keys=None):
    path = _db()
    if not sid or not path.exists() or keys == []:
        return {}
    query = "SELECT key,data FROM result WHERE sid=?"
    args = [sid]
    if keys:
        query += " AND key IN (" + ",".join("?" for _ in keys) + ")"
        args.extend(keys)
    try:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=.15)) as db:
            return {k: json.loads(v) for k, v in db.execute(query, args)}
    except (sqlite3.Error, ValueError):
        fail_log.note()
        return {}
