"""small_img.py — 对话和画廊里的缩略图：原图一张解开常有 30 MB，摆出来只有巴掌大，浏览器却要整张留着。

用系统自带的 sips 在另一个进程里压一张小的存盘，网页和看板进程都不必碰原图。点开看大图、复制、下载仍走原图地址。
压不了（动图、本来就小、没有 sips、坏图）一律返回 None，由调用方给原图。"""
import contextlib
import hashlib
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from tower_app.features.web.chat import mirror_img_size

QUERY = "s=1"  # 缩略图地址就是原图地址加这个
WIDE, TALL, SLIM = 720, 1440, 360  # 页面上最宽约 320 点，两倍屏够清楚；长图按高收，但不窄过 SLIM
WORTH = .75  # 缩不到这么小就不值得多存一份
KEEP, TIDY_EVERY = 800, 40  # 最多留多少张；每压这么多张清一次
TYPES = {".jpg": "image/jpeg", ".png": "image/png"}
_two, _lock, _made = threading.BoundedSemaphore(2), threading.Lock(), 0  # 首屏会同时要好几张，别一下子起一堆


def _home():
    return Path(__file__).resolve().parents[4] / ".local"


def folder():
    return Path(os.environ.get("TOWER_SMALL_IMG_DIR") or _home() / "small-img")


def _log(step, detail):
    path = Path(os.environ.get("TOWER_SMALL_IMG_LOG") or folder().parent / "small-img.log")
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 256 * 1024:
            path.replace(path.with_suffix(".log.1"))
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%F %T')} | {step} | {detail}\n")


def wanted(query):
    """地址里问号后面那段 -> 要不要缩略图。"""
    return QUERY in (query or "").split("&")


def _moving(b):
    """动图压出来就不动了，留原图。"""
    return b.startswith(b"GIF8") or b[12:16] == b"VP8X" and len(b) > 20 and bool(b[20] & 2) or b.startswith(b"\x89PNG") and b"acTL" in b[:4096]


def _plan(head):
    """图片开头 -> (长边压到多少, 后缀)；不用压返回 None。"""
    got = mirror_img_size.size(head)
    if not got or _moving(head):
        return None
    w, h = got
    scale = min(1, WIDE / w)
    if h * scale > TALL:
        scale = max(TALL / h, min(1, SLIM / w))
    if scale > WORTH:
        return None
    solid = head.startswith(b"\xff\xd8\xff") or head.startswith(b"\x89PNG") and head[25:26] in (b"\0", b"\2") and b"tRNS" not in head
    return max(1, round(max(w, h) * scale)), ".jpg" if solid else ".png"  # 可能带透明的存 PNG，免得垫出底色


def _kept(name):
    for ext, kind in TYPES.items():
        path = folder() / (name + ext)
        with contextlib.suppress(OSError):
            data = path.read_bytes()
            if data:
                with contextlib.suppress(OSError):
                    os.utime(path)  # 清理时先丢最久没用的
                return data, kind
    return None


def _shrink(source, name, side, ext):
    with tempfile.TemporaryDirectory(dir=folder(), prefix=".") as spare:
        made = os.path.join(spare, "small" + ext)
        kind = ["-s", "format", "jpeg", "-s", "formatOptions", "82"] if ext == ".jpg" else ["-s", "format", "png"]
        subprocess.run(["/usr/bin/sips", *kind, "--resampleHeightWidthMax", str(side), source, "--out", made],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=15, check=True)
        with open(made, "rb") as f:
            data = f.read()
        if not data:
            raise OSError("压出来是空的")
        os.replace(made, folder() / (name + ext))
    return data, TYPES[ext]


def _tidy():
    global _made
    with _lock:
        _made += 1
        if (_made - 1) % TIDY_EVERY:
            return
        with contextlib.suppress(OSError):
            mine = [(p.stat().st_mtime, p) for p in folder().iterdir() if p.suffix in TYPES and not p.name.startswith(".")]
            for _, old in sorted(mine, reverse=True)[KEEP:]:
                old.unlink(missing_ok=True)


def _make(name, head, source):
    plan = _plan(head)
    if not plan:
        return None
    try:
        with _two:
            if hit := _kept(name):  # 排队时别人已经压好了
                return hit
            folder().mkdir(parents=True, exist_ok=True)
            got = source(lambda path: _shrink(path, name, *plan))
        _tidy()
        return got
    except (OSError, subprocess.SubprocessError) as e:
        _log("没压成", f"图={name[:12]} 退出码={getattr(e, 'returncode', '-')} {type(e).__name__} {(getattr(e, 'stderr', b'') or b'')[:200]!r}")
        return None


def _name(*parts):
    return hashlib.sha1("\0".join(map(str, parts)).encode()).hexdigest()


def of_file(real):
    """磁盘上的图 -> (字节, 类型) 或 None；原图改过就重压。"""
    try:
        st = os.stat(real)
        name = _name("file", real, st.st_mtime_ns, st.st_size)
        if hit := _kept(name):
            return hit
        with open(real, "rb") as f:
            head = f.read(mirror_img_size.HEAD)
            if head.startswith(b"\xff\xd8\xff") and not mirror_img_size.size(head):
                f.seek(0)
                head = f.read(mirror_img_size.DEEP)
    except OSError:
        return None
    return _make(name, head, lambda run: run(real))


def kept(*key):
    """对话里贴的图：以前压过就直接给，不必再翻会话记录。"""
    return _kept(_name("chat", *key))


def of_bytes(data, *key):
    """对话里贴的图（没有磁盘文件）-> (字节, 类型) 或 None。"""
    def source(run):
        with tempfile.NamedTemporaryFile(dir=folder(), prefix=".") as f:
            f.write(data)
            f.flush()
            return run(f.name)
    return _make(_name("chat", *key), data[:mirror_img_size.DEEP], source)
