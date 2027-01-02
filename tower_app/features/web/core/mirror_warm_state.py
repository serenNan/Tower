"""mirror_warm_state.py — 重启交接：旧服务还在跑时，另起进程用新代码把公用缓存读热存盘，新服务启动直接接着用。

不做的话，重启瞬间多个页面同时重连，各自整份重读上百 MB 的会话记录，互相拖到 7–10 秒。
存的都是「按文件签名校验」的解析结果：文件变了读的时候自然重读或只读新增。代码变了、太旧、文件不归自己，一律不用。
只有 restart_mirror.py 会存（另起进程调 main()）；服务启动时 load()，失败只影响快慢。"""
import hashlib
import importlib
import os
import pickle
import threading
import time
from pathlib import Path

from tower_app.features.web.core import mirror_plugins, safe_save
import tower_app.features.web.core.mirror_preview as mirror_preview
import tower_app.features.web.core.mirror_docs as docs

MAX_AGE = 180  # 秒：存盘到启动正常几秒，超过说明不是这次重启存的
AUTHORS_WAIT = 15  # 秒
MESSAGES = 14  # 预先解析最近动过的这么多条会话的对话
# (模块, 缓存变量)；都是原地更新的 dict，键或值里带文件签名
CACHES = (("tower_app.features.web.home.line_bg", "_cache"),
          ("tower_app.features.web.home.line_bg", "_codex_cache"),
          ("tower_app.features.sessions.runtimes.mirror_codex_proofs", "_CACHE"),
          ("tower_app.features.web.chat.mirror_msgcache", "_MC"),
          ("tower_app.features.web.chat.mirror_askq", "_PENDING"),
          ("tower_app.features.web.core.mirror_locate", "_TP"),  # 时刻用 monotonic，同一次开机内跨进程可比
          ("tower_app.features.web.chat.mirror_materials", "_SCANNED"),
          ("tower_app.features.web.chat.mirror_materials", "_MATCHES"))


def _all_caches():
    extra = [pair for _, pairs in mirror_plugins.ask_all("warm.caches") for pair in (pairs or ())]
    return (*CACHES, *extra)


def path():
    return Path(os.environ.get("TOWER_WARM_STATE") or docs.main_repo() / ".local" / "mirror-warm.pickle")


def _code():
    """全部网页源码的指纹：任何一处改了，存下的对象结构都可能对不上。"""
    root, h = Path(__file__).resolve().parents[4], hashlib.sha256()
    for base in (root / "tower_app", root / "skills/central-hub/scripts"):
        for f in sorted(base.rglob("*.py")):
            st = f.stat()
            h.update(f"{f}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def _crons():
    import tower_app.features.web.chat.mirror_crons as crons
    return crons


def collect(sess):
    """把公用缓存读热（会慢几秒，只在独立进程里调）。"""
    groups = sess.sessions() or []
    sess.page(None, None)
    recent = []
    for p in (p for _, ps in groups for p in ps):
        src = sess.transcript_path(p)
        sess._crons(src)
        try:
            recent.append((os.stat(src).st_mtime, src))
        except (OSError, TypeError):  # 分页段落链、还没落盘的会话
            continue
    for _, src in sorted(recent, reverse=True)[:MESSAGES]:
        sess._messages(src)
    mirror_plugins.ask_all("warm.wait", AUTHORS_WAIT)


def dump(sess):
    """-> 写出的字节数；先写临时文件再换名，只有自己可读。"""
    collect(sess)
    state = {f"{m}:{v}": dict(getattr(importlib.import_module(m), v)) for m, v in _all_caches()}
    data = pickle.dumps({"code": _code(), "at": time.time(), "caches": state, "sessions": sess._SESSION_CACHE[1],
                         "crons": {k: s["rec"] for k, s in _crons()._CACHE.items() if s["rec"]}})
    safe_save.write(path(), data, mode=0o600)
    return len(data)


def _trusted(p):
    st = os.lstat(p)
    return os.path.isfile(p) and not os.path.islink(p) and st.st_uid == os.getuid() and not st.st_mode & 0o022


def load(sess, log=print):
    """服务启动时调 -> 是否用上；用完即删，下次意外重启不会捡到旧的。"""
    if mirror_preview.active() and not os.environ.get("TOWER_WARM_STATE"):
        return False  # 预览副本不许拿走（用完即删）线上重启要用的那份
    p = path()
    try:
        if not _trusted(p):
            return log(f"[warm] {p.name} 属主或权限不对，不用") or False
        data = p.read_bytes()
        p.unlink()
        state = pickle.loads(data)
        age = time.time() - state["at"]
        if state["code"] != _code() or not 0 <= age <= MAX_AGE:
            return log(f"[warm] 代码已变或太旧（{age:.0f} 秒），不用") or False
        for m, v in _all_caches():
            if f"{m}:{v}" in state["caches"]:
                getattr(importlib.import_module(m), v).update(state["caches"][f"{m}:{v}"])
        _crons()._CACHE.update({k: {"lock": threading.Lock(), "rec": r} for k, r in state["crons"].items()})
        if state["sessions"] is not None:
            sess._SESSION_CACHE = time.monotonic() - 60, state["sessions"]  # 算过期：首屏先用，同时后台刷新
    except FileNotFoundError:
        return False
    except Exception as e:  # noqa: BLE001 只影响快慢，不挡启动
        log(f"[warm] 读不了：{e!r}")
        return False
    log(f"[warm] 已接上重启前读好的缓存（{len(data) // 1024}KB，{age:.0f} 秒前）")
    return True


def main():
    started = time.time()
    import tower_app.features.web.chat.mirror_sessions as sess
    print(f"[warm] 存好 {dump(sess) // 1024}KB，用时 {time.time() - started:.1f} 秒", flush=True)
