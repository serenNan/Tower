"""mirror_ver_store.py — 讲解页的旧版存档，供「改动对比」拿来比。
目录 .local/docs-versions/（$TOWER_DOCS_VERSIONS 可改），每份文件一个子目录（真实路径的散列）：meta.json 记 last 用过的最大编号和 list 各版的 n 编号、at 存下的时刻、mt 文件修改时间、seen 用户真看到它的时刻（0 = 还没看），n.gz 是压缩后的原文。
只留用户真看过的版：页面一打开就先把现在的内容存成最新一版，页面脚本确认有人在看才 see() 记成看过；没看过的最新版直接被下一次改动顶掉（挂着自动刷新改十遍也只占一版），看过的绝不覆盖。编号只增不重用。
上限：每份 KEEP 版、共 DOCS 份、总共 TOTAL 字节，超了先删最久没更新的；单份原文超过 MAX 字节不存。写入加独立 .lock 的 flock，存完在 .local/docs-versions.log 记一行（不记正文）。"""
import fcntl, gzip, hashlib, json, os, shutil, time, zlib
from pathlib import Path

from tower_app.features.web.core import fail_log, safe_save
import tower_app.features.web.core.mirror_docs as docs

KEEP, DOCS, MAX, TOTAL, LOG_MAX = 8, 400, 8 * 1024 * 1024, 300 * 1024 * 1024, 1024 * 1024


def root():
    return Path(os.environ.get("TOWER_DOCS_VERSIONS") or docs.main_repo() / ".local" / "docs-versions")


def _dir(real):
    return root() / hashlib.sha256(os.path.realpath(real).encode()).hexdigest()[:20]


def _meta(real):
    try:
        d = json.loads((_dir(real) / "meta.json").read_text(encoding="utf-8"))
        return d if isinstance(d["list"], list) and isinstance(d["last"], int) else {"last": 0, "list": []}
    except (OSError, ValueError, TypeError, KeyError):
        return {"last": 0, "list": []}


def listing(real):
    """[{n, at, mt, seen}] 从旧到新；没存过或坏了就是空。"""
    return [x for x in _meta(real)["list"] if isinstance(x, dict) and all(isinstance(x.get(k), (int, float)) for k in ("n", "at", "mt", "seen"))]


def read(real, n):
    """第 n 版原文字节；没有返回 None。"""
    if not any(x["n"] == n for x in listing(real)):
        return None
    try:
        return gzip.decompress((_dir(real) / f"{n}.gz").read_bytes())
    except (OSError, EOFError, zlib.error):
        fail_log.note()
        return None


def _log(line):
    p = root().with_name(root().name + ".log")
    if p.exists() and p.stat().st_size > LOG_MAX:
        os.replace(p, p.with_name(p.name + ".1"))
    with open(p, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


def record(real, now=None):
    """存下这份文件现在的内容（和最新一版一样就不动）-> listing()。存不了只记失败，不影响看页面。"""
    now, d = now or time.time(), _dir(real)
    try:
        st = os.stat(real)
        if st.st_size > MAX:
            return listing(real)
        d.mkdir(parents=True, exist_ok=True)
        with open(d / ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            data, vs = Path(real).read_bytes(), listing(real)
            if vs and read(real, vs[-1]["n"]) == data:
                return vs
            stale = [vs.pop()] if vs and not vs[-1]["seen"] else []  # 最新那版没人看过：换掉它
            n = _meta(real)["last"]
            if not (stale and vs and read(real, vs[-1]["n"]) == data):  # 改了又改回看过的那版：不另存
                n += 1
                safe_save.write(d / f"{n}.gz", gzip.compress(data, 6))
                vs.append({"n": n, "at": now, "mt": st.st_mtime, "seen": 0})
            drop, vs = stale + vs[:-KEEP], vs[-KEEP:]
            safe_save.write(d / "meta.json", json.dumps({"last": n, "list": vs}))
            for x in drop:
                (d / f"{x['n']}.gz").unlink(missing_ok=True)
        _log(f"run={d.name} | step={'replace' if stale else 'save'} | n={n} | bytes={len(data)}")
        _prune()
        return vs
    except OSError:
        fail_log.note()
        return listing(real)


def see(real, n, now=None):
    """用户真看到了第 n 版。编号不在了（看的时候文件又改了、已被顶掉）就当没这回事。"""
    d = _dir(real)
    if not any(x["n"] == n and not x["seen"] for x in listing(real)):
        return
    try:
        with open(d / ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            safe_save.write(d / "meta.json", json.dumps({"last": _meta(real)["last"], "list": [{**x, "seen": x["seen"] or (now or time.time())} if x["n"] == n else x for x in listing(real)]}))
    except OSError:
        fail_log.note()


def _prune():
    ds = sorted((x for x in root().iterdir() if x.is_dir()), key=lambda x: x.stat().st_mtime, reverse=True)
    left = TOTAL
    for i, x in enumerate(ds):
        left -= sum(f.stat().st_size for f in x.glob("*.gz"))
        if i >= DOCS or left < 0 and i:  # 刚存的这份不删
            shutil.rmtree(x, ignore_errors=True)
            _log(f"run={x.name} | step=prune")
