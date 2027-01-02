"""mirror_upload.py — 手机发来的附件：POST /s/<pane>/upload，body 是原始字节，文件名在头 X-Filename（URL 编码）。
存到主树 .local/uploads/<YYYYMMDD>/<HHMMSS>-<安全文件名>，返回绝对路径，页面把路径拼进消息正文让会话自己 Read。
校验（Host / Origin / CSRF）由 mirror_server 统一做在前面；这里只管 pane 存在、文件名、落盘（不限大小，按块写盘）。路径调用时才读环境变量。"""
import json, os, re, shutil, time
from pathlib import Path
from urllib.parse import unquote

import tower_app.features.web.core.mirror_docs as docs

CHUNK = 1024 * 1024
RESERVE = 2 * 1024 ** 3  # 不限文件大小，只防写满磁盘：声明的大小超过「剩余空间 - 2GB」就拒绝


def upload_dir():
    return Path(os.environ.get("TOWER_UPLOAD_DIR") or docs.main_repo() / ".local" / "uploads")


def safe_name(raw):
    """去路径（/ \\）、控制字符、开头的点，长度 ≤80（保留扩展名）；空了用 file。"""
    n = re.sub(r"[\x00-\x1f\x7f]", "", (raw or "").replace("\\", "/").split("/")[-1]).strip().lstrip(".").strip()
    if len(n) > 80:
        stem, dot, ext = n.rpartition(".")
        n = (stem[:80 - len(ext) - 1] + "." + ext) if dot and len(ext) < 20 else n[:80]
    return n or "file"


def save(data, raw_name, now=None):
    """落盘 -> 绝对路径字符串；同秒同名加 1-/2- 前缀避免覆盖。"""
    t = time.localtime(now)
    d = upload_dir() / time.strftime("%Y%m%d", t)
    d.mkdir(parents=True, exist_ok=True)
    base = f"{time.strftime('%H%M%S', t)}-{safe_name(raw_name)}"
    p, i = d / base, 0
    while p.exists():
        i += 1
        p = d / f"{i}-{base}"
    p.write_bytes(data)
    return str(p)


class WriteFail(Exception):
    """写盘失败（磁盘满等）；读 body 失败走返回 None。"""


def save_stream(rfile, n, raw_name, now=None):
    """不限大小：按块边读边写，不整个读进内存。读不满 n 字节或读 body 中途出错 -> 删掉半截文件返回 None；
    写盘出错 -> 删掉半截文件抛 WriteFail。任何失败都不留半截文件。"""
    t = time.localtime(now)
    d = upload_dir() / time.strftime("%Y%m%d", t)
    d.mkdir(parents=True, exist_ok=True)
    base = f"{time.strftime('%H%M%S', t)}-{safe_name(raw_name)}"
    p, i = d / base, 0
    while p.exists():
        i += 1
        p = d / f"{i}-{base}"
    got = 0
    try:
        with open(p, "wb") as f:
            while got < n:
                try:
                    b = rfile.read(min(CHUNK, n - got))
                except (OSError, ValueError):  # 连接断开、超时
                    return None
                if not b:
                    return None
                try:
                    f.write(b)
                except OSError as e:
                    raise WriteFail(str(e)) from e
                got += len(b)
        return str(p)
    finally:
        if got != n:
            p.unlink(missing_ok=True)


def handle(headers, rfile, pane_ok):
    """-> (状态码, 说明)；成功说明是 JSON 字符串。pane 不存在先 404，不读 body。"""
    if not pane_ok:
        return 404, "找不到这个会话"
    try:
        n = int(headers.get("Content-Length") or 0)
    except ValueError:
        return 400, "bad request"
    if n <= 0:
        return 400, "文件为空"
    d = upload_dir()
    d.mkdir(parents=True, exist_ok=True)
    if n > shutil.disk_usage(d).free - RESERVE:
        return 507, "磁盘空间不够"  # 一个字节都不读
    try:
        path = save_stream(rfile, n, unquote(headers.get("X-Filename") or ""))
    except WriteFail:
        return 507, "磁盘空间不够或写入失败"
    return (200, json.dumps({"path": path})) if path else (400, "bad request")
