"""mirror_table_export.py — 对话表格导出 CSV 后端落盘与访达定位。

本机访问（Mac 桌面端 WKWebView / 127.0.0.1 / 本机局域网直连，且无代理/公网隧道头）直接带 UTF-8 BOM
落盘到 ~/Downloads/（重名自动加序号不覆盖）并自动在访达中定位显示（open -R）；也支持手动再次点
「在访达中显示」（仅限本机来源 + 本次导出白名单文件）。
手机端、局域网其他设备或公网隧道/反代访问一律返回 mode="download" 走前端下载，绝不落盘、绝不弹访达。
"""
import json
import os
import re
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from tower_app.features.web.core import mirror_tunnel_auth as tunnel_auth

BODY_MAX = 2 * 1024 * 1024
_NAME_BAD_RE = re.compile(r"[^\w\u4e00-\u9fff-]+")
_PROXY_HEADERS = ("X-Forwarded-For", "X-Real-IP", "Forwarded", "CF-Connecting-IP", "True-Client-IP")
_LOCK = threading.Lock()
_EXPORTED = deque(maxlen=100)


def downloads_dir():
    """运行时读取导出目录（默认 ~/Downloads，可用 TOWER_DOWNLOADS_DIR 覆盖便于测试隔离）。"""
    override = os.environ.get("TOWER_DOWNLOADS_DIR")
    p = Path(override).expanduser() if override else (Path.home() / "Downloads")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _norm_ip(ip):
    s = (ip or "").strip().lower()
    return s[7:] if s.startswith("::ffff:") else s


def is_local_client(client_ip, headers=None, server_ip=None):
    """判断请求是否来自本机 Mac 直连：拒绝公网隧道/反代转发，仅放行回环或 client_ip == server_ip。"""
    if headers is not None:
        if tunnel_auth.is_public_request(headers):
            return False
        for h in _PROXY_HEADERS:
            if headers.get(h):
                return False
    cip = _norm_ip(client_ip)
    if not cip:
        return False
    if cip in ("127.0.0.1", "::1"):
        return True
    sip = _norm_ip(server_ip)
    return bool(sip and cip == sip)


def _safe_stem(raw_name):
    name = (raw_name or "").strip()
    if name.lower().endswith(".csv"):
        name = name[:-4]
    name = _NAME_BAD_RE.sub("-", name).strip("-_")[:60]
    return name or ("tower-table-" + time.strftime("%Y%m%d-%H%M%S"))


def _write_unique_csv(directory, stem, content):
    raw_bytes = ("\ufeff" + content).encode("utf-8")
    for idx in range(1, 1000):
        fname = f"{stem}.csv" if idx == 1 else f"{stem}-{idx}.csv"
        target = directory / fname
        try:
            fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
        with os.fdopen(fd, "wb") as f:
            f.write(raw_bytes)
        return fname, target
    raise OSError("导出目录同名文件过多")


def _display_path(full_path):
    try:
        rel = full_path.resolve().relative_to(Path.home().resolve())
        return "~/" + rel.as_posix()
    except ValueError:
        return str(full_path)


def _spawn_reveal(target, runner=None):
    spawn = runner or (lambda cmd: subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    spawn(["open", "-R", str(target)])


def export_csv(data, is_local, auto_reveal=True, runner=None):
    """处理 POST /table/export -> (status_code, json_str)。本机落盘后自动在访达定位，远程绝不触碰本机访达。"""
    if not isinstance(data, dict) or not isinstance(data.get("csv"), str):
        return 400, json.dumps({"ok": False, "error": "缺少表格内容"}, ensure_ascii=False)
    csv_text = data["csv"]
    if not csv_text.strip():
        return 400, json.dumps({"ok": False, "error": "表格内容为空"}, ensure_ascii=False)
    stem = _safe_stem(data.get("filename") if isinstance(data.get("filename"), str) else "")
    if not is_local:
        return 200, json.dumps({"ok": True, "mode": "download", "name": f"{stem}.csv"}, ensure_ascii=False)
    try:
        fname, full = _write_unique_csv(downloads_dir(), stem, csv_text)
    except OSError as exc:
        return 500, json.dumps({"ok": False, "error": f"保存失败：{exc}"}, ensure_ascii=False)
    with _LOCK:
        _EXPORTED.append(fname)
    revealed = False
    if auto_reveal and os.environ.get("TOWER_TABLE_NO_AUTO_REVEAL") != "1":
        try:
            _spawn_reveal(full, runner=runner)
            revealed = True
        except OSError:
            revealed = False
    return 200, json.dumps(
        {
            "ok": True,
            "mode": "saved",
            "name": fname,
            "path": str(full),
            "display_path": _display_path(full),
            "revealed": revealed,
        },
        ensure_ascii=False,
    )


def reveal_csv(data, is_local=True, runner=None):
    """处理 POST /table/reveal（仅限本机来源 + 白名单内刚导出的 .csv 文件）。"""
    if not is_local:
        return 403, "仅本机支持在访达中显示"
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        return 400, "参数格式不对"
    name = data["name"].strip()
    if not name or "/" in name or "\\" in name or ".." in name or not name.endswith(".csv"):
        return 400, "非法文件名"
    with _LOCK:
        allowed = name in _EXPORTED
    if not allowed:
        return 403, "文件不在本次导出记录中"
    base = downloads_dir().resolve()
    target = (base / name).resolve()
    if target.parent != base or not target.is_file():
        return 404, "文件不存在"
    try:
        _spawn_reveal(target, runner=runner)
    except OSError:
        return 500, "无法打开访达"
    return 200, "ok"
