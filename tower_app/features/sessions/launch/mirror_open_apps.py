"""mirror_open_apps.py — 「用 App 打开」：本机已装 App 的白名单检测、App 图标（取自 .app 包）、按 App 打开的命令。

- App 只认 REGISTRY 里的 id，路径由服务端在 /Applications 等目录里找，前端只传 id，不接受任何路径或名字（防注入）。
- 图标：Info.plist 的 CFBundleIconFile → Resources/<名>.icns → sips 转 png，缓存在 .local/app-icons/（以 icns 的大小和修改时间进文件名，App 升级自动换新）；
  取不到就用系统通用应用图标，再取不到返回 None（路由回 404，前端 onerror 兜底）。
- 打开命令全是列表参数，不经 shell：Finder 定位文件（open -R）；编辑器用 App 包路径打开文件；终端类打开文件所在目录。
- 目录可用 TOWER_OPEN_APP_DIRS（os.pathsep 分隔）、缓存目录可用 TOWER_OPEN_ICON_DIR 覆盖（测试用）。
失败记一行到 stderr（跟 mirror_server 同一份日志）。"""
import hashlib
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import tower_app.features.web.core.mirror_docs as docs

# (id, 显示名, 类型 finder|editor|office|term, .app 文件名)；editor / office 打开方式相同（open -a <包> <文件>），分开只为清单里好读
REGISTRY = (
    ("finder", "Finder", "finder", "Finder.app"),
    ("wps", "WPS Office", "office", "wpsoffice.app"),
    ("lite", "Lite", "editor", "Lite.app"),
    ("vscode", "Visual Studio Code", "editor", "Visual Studio Code.app"),
    ("cursor", "Cursor", "editor", "Cursor.app"),
    ("zed", "Zed", "editor", "Zed.app"),
    ("xcode", "Xcode", "editor", "Xcode.app"),
    ("sublime", "Sublime Text", "editor", "Sublime Text.app"),
    ("typora", "Typora", "editor", "Typora.app"),
    ("textedit", "TextEdit", "editor", "TextEdit.app"),
    ("terminal", "Terminal", "term", "Terminal.app"),
    ("iterm", "iTerm", "term", "iTerm.app"),
    ("ghostty", "Ghostty", "term", "Ghostty.app"),
)
SIZES = (32, 64, 128)
GENERIC = "/System/Library/CoreServices/CoreTypes.bundle/Contents/Resources/GenericApplicationIcon.icns"
_DEFAULT_DIRS = ("/Applications", "~/Applications", "/System/Applications", "/System/Applications/Utilities", "/System/Library/CoreServices")


def _log(msg):
    print(f"[open-apps] {msg}", file=sys.stderr)


def _dirs():
    env = os.environ.get("TOWER_OPEN_APP_DIRS")
    return [os.path.expanduser(d) for d in (env.split(os.pathsep) if env else _DEFAULT_DIRS) if d]


def installed():
    """-> [{"id","name","kind","path"}]，按 REGISTRY 顺序；只含本机真有 .app 包的。"""
    out = []
    for aid, name, kind, bundle in REGISTRY:
        for d in _dirs():
            p = os.path.join(d, bundle)
            if os.path.isdir(p):
                out.append({"id": aid, "name": name, "kind": kind, "path": p})
                break
    return out


def public():
    """给前端的清单：不带本机路径。"""
    return [{k: a[k] for k in ("id", "name", "kind")} for a in installed()]


def find(app_id):
    """id -> installed() 里那一条；不在白名单或没装 -> None。"""
    if not isinstance(app_id, str):
        return None
    return next((a for a in installed() if a["id"] == app_id), None)


def argv(app, real):
    """real 是已经 docs.locate 校验过的真实路径。"""
    if app["kind"] == "finder":
        return ["open", "-R", real]
    if app["kind"] == "term":
        return ["open", "-a", app["path"], os.path.dirname(real)]
    if app["id"] == "lite":
        # Lite 不处理 macOS openDocument 事件，只认 CLI 契约 `lite <workspace> --file <file>`
        return [os.path.join(app["path"], "Contents", "MacOS", "lite"), os.path.dirname(real), "--file", real]
    return ["open", "-a", app["path"], real]


def _icns(app_path):
    try:
        with open(os.path.join(app_path, "Contents", "Info.plist"), "rb") as f:
            name = plistlib.load(f).get("CFBundleIconFile")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    if not isinstance(name, str) or not name or "/" in name:
        return None
    p = os.path.join(app_path, "Contents", "Resources", name if name.endswith(".icns") else name + ".icns")
    return p if os.path.isfile(p) else None


def _sips(src, dst, size):
    try:
        r = subprocess.run(["sips", "-s", "format", "png", "-z", str(size), str(size), src, "--out", dst],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        _log(f"sips 失败 src={src} {e}")
        return False
    if r.returncode != 0:
        _log(f"sips 退出码 {r.returncode} src={src} {(r.stderr or b'')[:200]!r}")
    return r.returncode == 0 and os.path.isfile(dst)


def _cache_dir():
    return Path(os.environ.get("TOWER_OPEN_ICON_DIR") or docs.main_repo() / ".local" / "app-icons")


def _png(src, size, key):
    st = os.stat(src)
    tag = hashlib.sha1(f"{key}|{src}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:12]
    dst = _cache_dir() / f"{key}-{size}-{tag}.png"
    if not dst.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(f".{os.getpid()}.tmp.png")
        ok = _sips(src, str(tmp), size)
        if not ok:
            tmp.unlink(missing_ok=True)
            return None
        os.replace(tmp, dst)
    return dst.read_bytes()


def icon(app_id, size=64):
    """-> png 字节；未知/没装的 App 返回 None。size 只认 SIZES，其余按 64。"""
    app = find(app_id)
    if app is None:
        return None
    size = size if size in SIZES else 64
    for src, key in ((_icns(app["path"]), app_id), (GENERIC, "generic")):
        if src and os.path.isfile(src):
            try:
                png = _png(src, size, key)
            except OSError as e:
                _log(f"图标缓存失败 app={app_id} {e}")
                png = None
            if png:
                return png
    return None


# 文件卡片的类型图标：取 WPS 包里自带的文档图标（后缀 -> icns 文件名）；没装 WPS 返回 None，前端退回简洁通用图标
FILE_ICONS = {"doc": "wps", "docx": "wps", "xls": "et", "xlsx": "et", "csv": "et", "ppt": "wpp", "pptx": "wpp", "pdf": "pdf"}


def file_icon(ext, size=64):
    app = find("wps")
    name = FILE_ICONS.get(ext) if isinstance(ext, str) else None
    if app is None or name is None:
        return None
    src = os.path.join(app["path"], "Contents", "Resources", name + ".icns")
    if not os.path.isfile(src):
        return None
    try:
        return _png(src, size if size in SIZES else 64, "wps-" + name)
    except OSError as e:
        _log(f"文件图标缓存失败 ext={ext} {e}")
        return None
