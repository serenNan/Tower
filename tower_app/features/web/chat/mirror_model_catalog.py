"""mirror_model_catalog.py — Codex / agy 模型菜单的候选清单：问它们自己的命令行，不手写版本表。

`codex debug models`（JSON，只收 visibility=list）和 `agy models`（每行「编号<TAB>显示名 (档位)」）各要几秒，
所以由看板后台线程每 6 小时采一次，落盘 .local/model-catalog.json（TOWER_MODEL_CATALOG 可改），页面只读这份。
某一家采失败就保留它上次的结果；从没采到过时由调用方用各自模块里的内置清单兜底。日志 .local/model-catalog.log。"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import tower_app.features.sessions.ai as ai
from tower_app.features.web.core import safe_save
import tower_app.features.web.core.mirror_docs as docs
from tower_app.features.web.core.step_rows import EFFORT

EVERY, TIMEOUT, LOG_MAX = 6 * 3600, 60, 200_000
WORD = re.compile(r"[a-z]{2,12}")  # 档位词，同样会拼进命令
SLUG = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")  # 编号会拼进终端命令，只收这种字符
LEVEL_ORDER = ("minimal", "low", "medium", "high", "xhigh", "max", "thinking")
_cache = {}


def path():
    return Path(os.environ.get("TOWER_MODEL_CATALOG") or docs.main_repo() / ".local" / "model-catalog.json")


def _log(run, step, text):
    p = path().with_suffix(".log")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > LOG_MAX:
            os.replace(p, p.with_suffix(".log.1"))
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} run={run} {step} {text}\n")
    except OSError:
        pass


def _sources():
    """工具 -> (列模型的命令, 解析函数)：写了 LIST_COMMAND 的接入插件。"""
    out = {}
    for key in ai.keys():
        own = ai.fact(key, "SWITCH")
        if getattr(own, "LIST_COMMAND", None):
            out[key] = (own.LIST_COMMAND, own.parse_list)
    return out


def _which(name):
    return shutil.which(name, path=os.pathsep.join(
        [os.environ.get("PATH", ""), "/opt/homebrew/bin", os.path.expanduser("~/.local/bin")]))


def _collect(rt, run, cmd, parse):
    """跑一家的命令 -> 候选列表；任何失败写日志并返回 None。"""
    exe = _which(cmd[0])
    if not exe:
        _log(run, rt, "result=没装")
        return None
    env = dict(os.environ, PATH=os.pathsep.join([os.path.dirname(exe), "/opt/homebrew/bin", os.environ.get("PATH", "")]))
    try:
        r = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL, env=env)
        if r.returncode:
            _log(run, rt, f"cmd={' '.join(cmd)} exit={r.returncode} stderr={(r.stderr or '')[:200]!r}，保留上次")
            return None
        got = parse(r.stdout)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as e:
        _log(run, rt, f"cmd={' '.join(cmd)} error={type(e).__name__}: {str(e)[:150]}，保留上次")
        return None
    _log(run, rt, f"cmd={' '.join(cmd)} exit=0 models={len(got)}")
    return got or None


def _load():
    p = path()
    try:
        st = os.stat(p)
        sig = str(p), st.st_mtime_ns, st.st_size
        if _cache.get("sig") != sig:
            d = json.loads(p.read_text(encoding="utf-8"))
            _cache.update(sig=sig, data=d if isinstance(d, dict) else {})
        return _cache["data"]
    except (OSError, ValueError):
        return {}


def _items(rt):
    """这一家采到的原始条目；没采到过或形状不对返回空。"""
    got = _load().get(rt)
    ok = isinstance(got, list) and all(
        isinstance(m, dict) and all(isinstance(m.get(k), str) and m[k] for k in ("id", "label", "arg"))
        and SLUG.fullmatch(m["arg"]) for m in got)
    return got if ok else []


def models(rt, fallback):
    """-> 对话页菜单的候选（不含不分档位的调度类）；没采到过或形状不对就用 fallback。"""
    got = tuple({k: m[k] for k in ("id", "label", "arg")} for m in _items(rt) if m.get("levels") != [])
    return got or tuple(fallback)


def efforts(rt):
    """-> {模型编号: [档位]}；没采到过或旧文件没记的模型不出现。"""
    out = {}
    for m in _items(rt):
        got = m.get("efforts")
        if isinstance(got, list) and got and all(isinstance(w, str) and WORD.fullmatch(w) for w in got):
            out[m["id"]] = got
    return out


def levels(rt):
    """-> ((编号, 显示名, 档位元组, 默认档位), …)，含不分档位的调度类；没采到过或是没记档位的旧文件返回空。"""
    out = []
    for m in _items(rt):
        lv = m.get("levels")
        if not isinstance(lv, list) or not SLUG.fullmatch(m["id"]) or not all(x in EFFORT for x in lv):
            return ()
        lv = tuple(sorted(set(lv), key=LEVEL_ORDER.index))
        out.append((m["id"], m["label"], lv, "medium" if "medium" in lv else (lv[0] if lv else "")))
    return tuple(out)


def refresh():
    run = f"{int(time.time())}-{os.getpid()}"
    data = dict(_load())
    fresh = {rt: got for rt, (cmd, parse) in _sources().items() if (got := _collect(rt, run, cmd, parse))}
    if not fresh:
        return False
    p = path()
    try:
        safe_save.write(p, json.dumps(dict(data, **fresh, at=int(time.time())), ensure_ascii=False))
    except OSError as e:
        _log(run, "write", f"error={type(e).__name__}: {e}")
        return False
    return True


def _loop():
    while True:
        refresh()
        time.sleep(EVERY)


def start():
    """看板进程启动时调一次；预览副本不起。"""
    threading.Thread(target=_loop, name="model-catalog", daemon=True).start()
