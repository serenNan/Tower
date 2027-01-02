"""mirror_chat_img_roots.py — 聊天图片「可读根」注册表与统一校验：渲染缩略图（mirror_chat_img.preview）和
/i/<根名>/<相对路径> 读字节（mirror_chat_img.get）只经这里判定，加根只改这一处，路由和前端都不用动。

根三类，名字稳定、直接进 URL：
- docs 栏目根（tower/dock/kehu/lingdao/companies/daily，含各自 worktree 来源）：取 mirror_docs.roots()，
  定位与逃根校验复用 docs.locate / docs.split；
- up：手机上传目录（mirror_upload.upload_dir()）；
- 机器本地产物根：tmp=/private/tmp、vartmp=/private/var/tmp、usertmp=$TMPDIR（调用时读环境），
  用 TOWER_CHAT_IMG_ROOTS（JSON {根名: 绝对路径}，传 {} 即关闭）覆盖。

根内文件一律过同一套校验：真实路径不逃根、后缀命中图片白名单、普通文件、路径段不以 . 或 _ 开头
（/tmp 是 /private/tmp 的软链，realpath 后自动归到 tmp），再按开头几个字节确认真是图片。

信任边界：机器本地产物根多一道「属主是当前用户」——/private/tmp、/private/var/tmp 是 0o777 全员可写，
只有属主校验能挡住别的账号丢进来的文件。同一个账号下的进程、脚本、agent 本来就在信任边界内（它们能直
接读本机任何可读文件），不靠这里再拦；要缩到更窄的子目录（比如只认 /private/tmp/claude-501），设
TOWER_CHAT_IMG_ROOTS 覆盖即可，不用改代码。栏目根与上传目录是本人目录树，不要求属主（代建、从别处
拷入的合法文档照样能看）。不合格的路径不渲染、GET 回 404；新增根只加一条注册项。
"""
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from urllib.parse import quote

import tower_app.features.web.chat.mirror_upload as uploads
import tower_app.features.web.core.mirror_docs as docs

EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif")
MAX = 20 * 1024 * 1024
MAGIC = {b"\x89PNG\r\n\x1a\n": (".png",), b"\xff\xd8\xff": (".jpg", ".jpeg"),
         b"GIF87a": (".gif",), b"GIF89a": (".gif",), b"RIFF": (".webp",)}  # 改写/硬链成 .png 的非图片在这里被挡住
SCRATCH_ENV = "TOWER_CHAT_IMG_ROOTS"  # JSON {根名: 绝对路径}；不设用下面三条默认，设成 {} 则全关
SCRATCH = (("tmp", "/private/tmp"), ("vartmp", "/private/var/tmp"), ("usertmp", ""))  # usertmp 空串 -> $TMPDIR
NAME = re.compile(r"[a-z]{1,20}")  # 根名进 URL，只认小写短名


def _scratch():
    """机器本地产物根 -> {根名: Path}；环境变量给了就只认它（给 {} 等于关掉）。"""
    raw = os.environ.get(SCRATCH_ENV)
    if raw is None:
        return {n: Path(p or os.environ.get("TMPDIR") or tempfile.gettempdir()) for n, p in SCRATCH}
    try:
        spec = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(spec, dict):
        return {}
    return {str(k): Path(v) for k, v in spec.items() if isinstance(v, (str, os.PathLike)) and str(v)}


def roots():
    """根名 -> ("docs", 栏目名) | ("up", 上传目录) | ("scratch", 本机目录)；每次调用重算。
    根名要进 URL，只放行小写短名；pinned 是收藏栏 id 定位、不是路径，一律不进注册表。"""
    out = {n: ("docs", n) for n in docs.roots() if n != "pinned" and NAME.fullmatch(n)}
    out["up"] = ("up", Path(uploads.upload_dir()))
    out["assets"] = ("up", docs.main_repo() / ".local" / "素材")
    out["shots"] = ("up", Path.home() / "Desktop" / "截屏录屏")
    for name, path in _scratch().items():
        if NAME.fullmatch(name) and name not in out:
            out[name] = ("scratch", path)
    return out


def _hidden(parts):
    return any(not p or p.startswith((".", "_")) for p in parts)


def _sniff(real):
    """开头几个字节是不是真图片：只看头，不读全文（渲染时每个候选都要过这道）。"""
    try:
        with open(real, "rb") as f:
            head = f.read(12)
    except OSError:
        return False
    return any(head.startswith(k) and os.path.splitext(real)[1].lower() in v for k, v in MAGIC.items())


def _attrs(real, owner=False):
    """真实路径可公开：普通文件、后缀是图片、内容也是图片；owner=True 时还要求属主是当前用户（全员可写目录）。"""
    if not real or os.path.splitext(real)[1].lower() not in EXTS:
        return False
    try:
        st = os.stat(real)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and (st.st_uid == os.getuid() or not owner) and _sniff(real)


def _dir_real(base, rel, owner=False):
    """目录根 + 相对路径 -> 根内真实图片路径；逃根、藏点、非图片（及 owner 时的属主不符）都返回 None。"""
    if not rel or "\0" in rel or rel.startswith("/") or _hidden(rel.split("/")):
        return None
    real = os.path.realpath(os.path.join(base, rel))
    if not real.startswith(base + os.sep) or _hidden(os.path.relpath(real, base).split(os.sep)):
        return None
    return real if _attrs(real, owner) else None


def locate(name, rel):
    """根名 + 已 unquote 的相对路径 -> 真实图片路径；根不存在、不在根内、不是图片都返回 None。"""
    entry = roots().get(name)
    if entry is None or not rel:
        return None
    kind, value = entry
    if kind == "docs":
        real = docs.locate(value, rel)
        return real if _attrs(real) else None
    return _dir_real(os.path.realpath(value), rel, owner=kind == "scratch")


def split(path):
    """绝对路径 -> (根名, 相对路径)；先按 docs 栏目（含 worktree 来源），再按目录根（更具体的根优先）。"""
    real = os.path.realpath(path)
    if not _attrs(real):
        return None
    s = docs.split(path)
    if s and s[0] in roots():  # 只认注册表里的根名（pinned、环境里的大写栏目名都不行）
        return s
    all_roots = roots()
    pairs = [(n, os.path.realpath(v)) for n, (k, v) in all_roots.items() if k != "docs"]
    for name, base in sorted(pairs, key=lambda kv: len(kv[1]), reverse=True):  # 嵌套根取最长（最具体）
        if not real.startswith(base + os.sep):
            continue
        rel = os.path.relpath(real, base)
        if _hidden(rel.split(os.sep)) or not _attrs(real, all_roots[name][0] == "scratch"):
            return None
        return name, rel.replace(os.sep, "/")
    return None


def url(name, rel):
    return f"/i/{name}/" + "/".join(quote(part, safe="") for part in rel.split("/"))
