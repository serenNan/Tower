"""mirror_seen.py — 讲解页「读过」记录：.local/docs-seen.json（$TOWER_DOCS_SEEN 可改路径），内容 {"<栏目>/<相对路径>": 读过的时刻}。
每次 /f/ 打开 html 就写；文件修改时间晚于读过时刻算没读。写入加独立 .lock 文件的 flock（不锁数据文件本身），临时文件 + os.replace 原子换。"""
import fcntl, json, os, time
from pathlib import Path

from tower_app.features.web.core import fail_log, safe_save
import tower_app.features.web.core.mirror_docs as docs

KEEP = 3000


def path():
    return Path(os.environ.get("TOWER_DOCS_SEEN") or docs.main_repo() / ".local" / "docs-seen.json")


def load():
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def mark(key, now=None):
    """记下 key 刚被读过；写失败（磁盘、权限）不影响页面。"""
    p = path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p.with_name(p.name + ".lock"), "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            d = load()
            d[key] = now or time.time()
            if len(d) > KEEP:
                d = dict(sorted(d.items(), key=lambda kv: kv[1])[-KEEP:])
            safe_save.write(p, json.dumps(d, ensure_ascii=False))
    except OSError:
        fail_log.note()


def unread(key, mtime, seen):
    """seen 是 load() 的结果（调用方一次读好，别每份文件读一遍）。"""
    t = seen.get(key)
    return not isinstance(t, (int, float)) or mtime > t
