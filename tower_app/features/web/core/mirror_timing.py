"""mirror_timing.py — 切会话耗时记录：服务端每个页面/首包请求花了多久，加上浏览器报回来的「点下去到换好」总时长。
两者一减就是网络+浏览器的时间，用来判断卡在 Mac 还是卡在网络。写 $TOWER_MIRROR_TIMING 或 <主仓库>/.local/mirror-timing.log，超 2MB 轮转一份 .1。"""
import os, re, threading, time
from pathlib import Path
from urllib.parse import unquote

import tower_app.features.web.core.mirror_docs as docs
from tower_app.features.web.core import mirror_plugins

MAX = 2 * 1024 * 1024
SLOW = 0.3  # 其它请求超过这个秒数也记
WATCH = re.compile(r"^/(s|c|docs|docs/r)?$|^/s/[^/]+(/m)?$")  # 页面和对话首包；长轮询（带 wait=）不记
_lock = threading.Lock()


def path():
    return Path(os.environ.get("TOWER_MIRROR_TIMING") or docs.main_repo() / ".local" / "mirror-timing.log")


def write(line):
    p = path()
    with _lock:
        try:
            if p.exists() and p.stat().st_size > MAX:
                p.replace(p.with_suffix(".log.1"))
            with p.open("a", encoding="utf-8") as f:
                f.write(time.strftime("%m-%d %H:%M:%S ") + line + "\n")
        except OSError:
            pass


def server(target, path_, code, size, secs, ip):
    """服务端一次请求：页面/首包都记，其它慢于 SLOW 的也记；长轮询不记（本来就挂着）。"""
    if "wait=" in target or not (WATCH.match(path_) or secs >= SLOW):
        return
    write(f"srv {secs * 1000:6.0f}ms {code} {size // 1024:4d}KB {ip:15s} {path_}")


def post(path_, code, secs, ip):
    """send/undo/model（换模型、换档位）无论快慢、成功失败都记；只接收路由，不记正文或查询参数。"""
    if mirror_plugins.route("POST", path_):
        write(f"post {secs * 1000:6.0f}ms {code} {path_}")
        return
    m = re.fullmatch(r"/s/(w[0-9A-Za-z]{1,8}(?::|%3A)p[0-9A-Za-z]{1,8})/(send|undo|model)", path_)
    if m:
        write(f"post {secs * 1000:6.0f}ms {code} {ip:15s} pane={unquote(m.group(1))} {path_}")


KINDS = {"s": "切会话", "n": "整页打开", "c": "切会话秒显"}  # c：浏览器里有旧首包，先秒显再等新的


def client(q, ip):
    """浏览器报回的 /t?ms=&p=&w=：w 是哪种切换（s 切会话 / n 整页打开 / c 切会话先秒显旧首包），ms 是点下去到换好。参数不能叫 k（?k= 是旧书签口令，会被 302 跳走）。
    h 只有手机主屏打开的网页带：画面宽x高/屏幕宽x高/整页高，画面比屏幕矮就是底部又空了一截（见 mirror_pwa.FILL；横着拿时屏幕宽高不跟着转，只看竖着的）。"""
    ms, p, k, h = (q.get(x, [""])[0] for x in ("ms", "p", "w", "h"))
    if not re.fullmatch(r"\d{1,6}", ms) or not re.fullmatch(r"[\w%:/.-]{0,120}", p) or k not in ("s", "n", "c"):
        return
    size = f" 画面/屏幕/整页 {h}" if re.fullmatch(r"\d{2,5}x\d{2,5}/\d{2,5}x\d{2,5}/\d{1,6}", h) else ""
    write(f"cli {int(ms):6d}ms {KINDS[k]} {ip:15s} {p}{size}")
