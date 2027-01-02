"""访客助手下载页：GET /share/_helper/download（说明页）、/share/_helper/download/<mac|windows|mac-update|huifang>（安装包/更新包），
以及 /share/_helper/update/<target>/<arch>/<当前版本>（小软件程序内更新：有新版回地址和签名，没有回 204）。

公开、免登录（访客还没装小软件时就要能下）；只发 `.local/dist/` 里最新的两个安装包，路径不来自请求，
所以没有目录穿越。目录可用 TOWER_HELPER_DIST 覆盖（测试用）。"""
import hashlib
import html
import json
import os
import re
from pathlib import Path
from urllib.parse import quote

from tower_app import local_config

PREFIX = "/share/_helper/download"
KINDS = {"mac": ("*.dmg", "Mac（Apple 芯片）", "application/x-apple-diskimage"),
         "windows": ("*-setup.exe", "Windows（64 位）", "application/vnd.microsoft.portable-executable")}
PORTABLE_KINDS = {"mac-portable": ("*-portable.zip", "Mac 免安装便携版（Apple 芯片）", "application/zip"),
                  "windows-portable": ("*-portable.exe", "Windows 免安装便携版（64 位单文件）", "application/vnd.microsoft.portable-executable")}
UPDATES = {("darwin", "aarch64"): ("mac-update", "*.app.tar.gz", "application/gzip"),
           ("windows", "x86_64"): ("windows", "*-setup.exe", None)}
FILES = {**KINDS, **PORTABLE_KINDS, "mac-update": ("*.app.tar.gz", "", "application/gzip"),
         "huifang": ("huifang-update.json", "", "application/json")}  # 回访助手的签名更新文件，客户的黑窗口程序定时来取
UPDATE_PREFIX = "/share/_helper/update/"
VER = re.compile(r"_(\d+)\.(\d+)\.(\d+)_")
_sums = {}  # 路径 -> ((mtime_ns, size), sha256)


def dist_dir():
    return Path(os.environ.get("TOWER_HELPER_DIST") or local_config.env_file().parent / "dist")


def pick(kind):
    """该平台最新的安装包，没有返回 None。"""
    pat = FILES[kind][0]
    files = [p for p in dist_dir().glob(pat) if p.is_file()]
    return max(files, key=lambda p: p.stat().st_mtime_ns) if files else None


def sha256(p):
    st = p.stat()
    sig = (st.st_mtime_ns, st.st_size)
    got = _sums.get(str(p))
    if got and got[0] == sig:
        return got[1]
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    _sums[str(p)] = (sig, h.hexdigest())
    return _sums[str(p)][1]


STEPS = {"mac": "打开下载的 .dmg，把「Tower 访客助手」拖进「应用程序」。第一次打开如果提示「无法验证开发者」："
                "在「应用程序」里右键它选「打开」，再点「打开」；或到「系统设置 → 隐私与安全性」里点「仍要打开」。",
         "windows": "双击运行安装程序。如果出现蓝色的「Windows 已保护你的电脑」，点「更多信息」再点「仍要运行」。"
                    "装好后不用手动打开，回到分享页点「用访客助手连接」即可。",
         "mac-portable": "免安装便携版：解压后直接双击运行（首次如提示未验证开发者，右键选「打开」），在分享页点「用访客助手连接」并复制配对码粘贴即可；关闭窗口即断开并清理临时数据。",
         "windows-portable": "免安装便携版：下载单文件直接双击运行（如出现蓝屏提示点「更多信息 → 仍要运行」），在分享页点「用访客助手连接」并复制配对码粘贴即可；关闭窗口即断开并清理临时数据。"}


def _section(kind, label):
    p = pick(kind)
    if not p:
        return None
    mb = p.stat().st_size / (1 << 20)
    return (f"<section><h2>{label}</h2><p><a href=\"{PREFIX}/{kind}\">下载 {html.escape(p.name)}</a>（{mb:.0f} MB）</p>"
            f"<p>{STEPS[kind]}</p><p class=s>校验值 SHA-256：<code>{sha256(p)}</code></p></section>")


def page():
    portable = [s for kind, (_, label, _) in PORTABLE_KINDS.items() if (s := _section(kind, label))]
    rows = []
    if portable:
        rows.append("<section><h2>免安装便携版（推荐临时协作）</h2><p>不用安装，下载运行后粘贴分享页配对码即可连接；关闭窗口即自动断开、吊销钥匙并清理临时文件。</p></section>")
        rows.extend(portable)
    for kind, (_, label, _) in KINDS.items():
        rows.append(_section(kind, label) or f"<section><h2>{label}</h2><p>暂未提供。</p></section>")
    return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>下载 Tower 访客助手</title><style>body{font:15px/1.7 system-ui,sans-serif;max-width:640px;margin:2em auto;padding:0 1em;color:#222}"
            "h2{font-size:17px;margin:1.4em 0 .3em}code{word-break:break-all;font-size:12px}.s{color:#666}</style>"
            "<h1>下载 Tower 访客助手</h1><p>装上后，分享会话里的 AI 才能在你同意后改文件、运行命令或操作软件。"
            "它只碰你选的文件夹，每次写文件、跑命令、打开或操控软件前都会弹框问你；随时可以在小软件里断开，"
            "或按 Ctrl+Alt+Shift+X（Mac 是 ⌘⌥⇧X）紧急停止。</p>" + "".join(rows))


def version_of(p):
    m = VER.search(p.name)
    return tuple(int(x) for x in m.groups()) if m else None


def update_info(target, arch, current, host):
    """-> 给小软件的更新说明字典；没有更新的版本返回 None。只发带签名文件的包。"""
    got = UPDATES.get((target, arch))
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", current or "")
    if not got or not m:
        return None
    p = pick(got[0])
    sig = p and p.with_name(p.name + ".sig")
    ver = p and version_of(p)
    if not p or not sig.is_file() or not ver or ver <= tuple(int(x) for x in m.groups()):
        return None
    notes = dist_dir() / f"notes-{'.'.join(map(str, ver))}.txt"
    return {"version": ".".join(map(str, ver)), "notes": notes.read_text(encoding="utf-8").strip()[:500] if notes.is_file() else "修复与改进",
            "url": f"https://{host}{PREFIX}/{got[0]}", "signature": sig.read_text(encoding="utf-8").strip()}


def handle(h, path, send, host_ok):
    """命中下载路由返回 True（已回复）；否则 False 交给原路由。send(h, code, body, ctype, csp, extra)。"""
    if path.startswith(UPDATE_PREFIX):
        parts = path[len(UPDATE_PREFIX):].split("/")
        info = update_info(*parts, (h.headers.get("Host") or "").split(",")[0].strip()) if host_ok and len(parts) == 3 else None
        if info:
            send(h, 200, json.dumps(info, ensure_ascii=False), "application/json; charset=utf-8")
        else:
            h.send_response(204)
            h.end_headers()
        return True
    if not (path == PREFIX or path.startswith(PREFIX + "/")):
        return False
    if not host_ok:
        send(h, 404, "not found", "text/plain; charset=utf-8")
        return True
    if path == PREFIX:
        send(h, 200, page(), "text/html; charset=utf-8", "default-src 'none'; style-src 'unsafe-inline'")
        return True
    kind = path[len(PREFIX) + 1:]
    p = pick(kind) if kind in FILES else None
    if not p:
        send(h, 404, "not found", "text/plain; charset=utf-8")
        return True
    _stream(h, p, FILES[kind][2])
    return True


def _stream(h, p, ctype):
    size = p.stat().st_size
    h.send_response(200)
    for k, v in (("Content-Type", ctype), ("Content-Length", str(size)), ("X-Content-Type-Options", "nosniff"),
                 ("Content-Disposition", f"attachment; filename*=UTF-8''{quote(p.name)}"), ("Cache-Control", "no-store"),
                 ("Referrer-Policy", "no-referrer"), ("X-Robots-Tag", "noindex, nofollow")):
        h.send_header(k, v)
    h.end_headers()
    if h.command == "HEAD":
        return
    try:
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.wfile.write(chunk)
    except (BrokenPipeError, ConnectionResetError):  # 访客取消下载
        pass
