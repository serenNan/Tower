"""mirror_themes.py — 外观主题与自定义样式片段引擎（类似 Obsidian）。

目录：
- 自带主题：tower_themes/<id>/（随仓库分发）
- 用户主题：.local/themes/<id>/（同名覆盖自带主题；通过 TOWER_THEMES_DIR 可重定向）
- 样式片段：.local/themes/snippets/*.css（每个单独开关，叠在任意主题上）

安全铁律：
- 只有样式没有代码：禁止 @import、外站 url(http/https/...)、javascript:/data:text/html、
  SVG 内嵌脚本、expression/behavior/-moz-binding、</style>/<script 闭合标签注入。
- 严格路径隔离：只允许读取主题文件夹内部文件，拒绝 ../、反斜杠、NUL 与指向外部的软链。
- 任何主题/片段损坏或触发安全拦截，只停用它自己并在设置页说明原因，不影响默认外观。

性能：
- 按 (文件路径, mtime_ns, size) 做进程内缓存并缓存 gzip 字节；改完文件刷新即生效，不用重启。
- 只加载当前选中的主题；带 ?v=<etag> 返回 immutable 强缓存，不带 ?v= 走 ETag 304 协商。
"""
import base64
import gzip
import hashlib
import json
import os
import re
import threading
from pathlib import Path
from urllib.parse import unquote

import tower_app.features.web.core.mirror_docs as docs
from tower_app.features.web.core import fail_log, safe_save

_REPO_ROOT = Path(__file__).resolve().parents[4]
_THEME_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
_SNIPPET_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")
_COLOR_VAL = re.compile(r"^(?:#[0-9a-fA-F]{3,8}|(?:rgb|rgba|hsl|hsla)\([^;{}<>]{1,60}\))$")

ASSET_TYPES = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".avif": "image/avif",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
}

MAX_CSS_BYTES = 2 * 1024 * 1024
MAX_ASSET_BYTES = 10 * 1024 * 1024
CACHE_IMMUTABLE = "private, max-age=31536000, immutable"
CACHE_REVALIDATE = "private, no-cache"

_TAG_BREAK = re.compile(r"</\s*(?:style|script)\b|<\s*script\b", re.I)
_SVG_BAD = re.compile(r"<\s*script\b|javascript\s*:|on[a-z]+\s*=|<\s*foreignobject\b", re.I)
_DATA_SAFE = re.compile(r"^data:(?:image/(?:png|jpeg|jpg|webp|gif|avif|svg\+xml)|font/(?:woff2?|ttf|otf))(?:\s*;[^,]*)?,", re.I)
_URL_FUNCS = frozenset(("url", "src", "image", "image-set", "-webkit-image-set"))
_URL_ARG_FUNCS = re.compile(r"(?:url|src|type|calc|(?:-webkit-)?(?:repeating-)?(?:linear|radial|conic)-gradient)")
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")

_lock = threading.Lock()
_css_cache = {}  # (path_str, mtime_ns, size) -> (etag, raw_bytes, gzip_bytes, ok, reason)


def builtin_dir():
    env = os.environ.get("TOWER_BUILTIN_THEMES_DIR")
    return Path(env) if env else _REPO_ROOT / "tower_themes"


def user_dir():
    env = os.environ.get("TOWER_THEMES_DIR")
    return Path(env) if env else docs.main_repo() / ".local" / "themes"


def snippets_dir():
    env = os.environ.get("TOWER_SNIPPETS_DIR")
    return Path(env) if env else user_dir() / "snippets"


def _snippets_state_file():
    return snippets_dir() / "snippets.json"


def reset_cache():
    with _lock:
        _css_cache.clear()


def _has_bad_unicode(text):
    if not isinstance(text, str) or "\x00" in text:
        return True
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False


def _safe_utf8(text):
    if not isinstance(text, str):
        return ""
    return text.encode("utf-8", "replace").decode("utf-8").replace("\x00", "")


def _is_ident_start(ch):
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch == "_" or ord(ch) >= 0x80


def _is_ident_char(ch):
    return _is_ident_start(ch) or ("0" <= ch <= "9") or ch == "-"


def _consume_escape(s, i):
    """消费 CSS 转义序列（s[i] == '\\' 且下一个字符非换行）-> (decoded_char, next_i)。"""
    n = len(s)
    i += 1
    if i >= n:
        return "\ufffd", i
    if s[i] in _HEX_CHARS:
        start = i
        while i < n and i - start < 6 and s[i] in _HEX_CHARS:
            i += 1
        cp = int(s[start:i], 16)
        if i < n and s[i] in (" ", "\t", "\n"):
            i += 1
        if cp == 0 or 0xD800 <= cp <= 0xDFFF or cp > 0x10FFFF:
            return "\ufffd", i
        return chr(cp), i
    return s[i], i + 1


def _would_start_ident(s, i):
    n = len(s)
    if i >= n:
        return False
    ch = s[i]
    if _is_ident_start(ch):
        return True
    if ch == "-":
        if i + 1 >= n:
            return False
        nxt = s[i + 1]
        return _is_ident_start(nxt) or nxt == "-" or (nxt == "\\" and i + 2 < n and s[i + 2] != "\n")
    if ch == "\\":
        return i + 1 < n and s[i + 1] != "\n"
    return False


def _consume_ident(s, i):
    n = len(s)
    buf = []
    while i < n:
        ch = s[i]
        if _is_ident_char(ch):
            buf.append(ch)
            i += 1
        elif ch == "\\" and i + 1 < n and s[i + 1] != "\n":
            c, i = _consume_escape(s, i)
            buf.append(c)
        else:
            break
    return "".join(buf), i


def _consume_string(s, i, quote):
    n = len(s)
    i += 1
    buf = []
    while i < n:
        ch = s[i]
        if ch == quote:
            i += 1
            break
        if ch == "\n":
            break
        if ch == "\\":
            if i + 1 >= n:
                i += 1
                break
            if s[i + 1] == "\n":
                i += 2
                continue
            c, i = _consume_escape(s, i)
            buf.append(c)
        else:
            buf.append(ch)
            i += 1
    return "".join(buf), i


def _consume_url(s, i):
    """消费无引号 url(...) 的内容（调用时已跳过前导空白）-> (val, next_i)。"""
    n = len(s)
    buf = []
    while i < n:
        ch = s[i]
        if ch == ")":
            i += 1
            break
        if ch in (" ", "\t", "\n"):
            while i < n and s[i] in (" ", "\t", "\n"):
                i += 1
            if i < n and s[i] == ")":
                i += 1
                break
            # bad-url: 消费到 ) 或 EOF，避免后续残留被误判或绕过
            while i < n and s[i] != ")":
                if s[i] == "\\" and i + 1 < n and s[i + 1] != "\n":
                    c, i = _consume_escape(s, i)
                    buf.append(c)
                else:
                    buf.append(s[i])
                    i += 1
            if i < n and s[i] == ")":
                i += 1
            break
        if ch == "\\" and i + 1 < n and s[i + 1] != "\n":
            c, i = _consume_escape(s, i)
            buf.append(c)
        else:
            buf.append(ch)
            i += 1
    return "".join(buf), i


def _tokenize_css(text):
    """按 CSS Syntax Level 3 逐记号扫描，返回 (tokens, stripped_unescaped_text)。"""
    s = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    n = len(s)
    i = 0
    tokens = []
    clean = []
    while i < n:
        ch = s[i]
        if ch == "/" and i + 1 < n and s[i + 1] == "*":
            end = s.find("*/", i + 2)
            i = n if end < 0 else end + 2
            clean.append(" ")
            continue
        if ch in (" ", "\t", "\n"):
            while i < n and s[i] in (" ", "\t", "\n"):
                i += 1
            tokens.append(("WS", " "))
            clean.append(" ")
            continue
        if ch in ('"', "'"):
            val, i = _consume_string(s, i, ch)
            tokens.append(("STRING", val))
            clean.append(val)
            continue
        if ch == "@":
            if _would_start_ident(s, i + 1):
                name, i = _consume_ident(s, i + 1)
                tokens.append(("AT", name.lower()))
                clean.append("@" + name)
            else:
                tokens.append(("DELIM", "@"))
                clean.append("@")
                i += 1
            continue
        if _would_start_ident(s, i):
            name, i = _consume_ident(s, i)
            if i < n and s[i] == "(":
                i += 1
                low = name.lower()
                if low in ("url", "src"):
                    j = i
                    while j < n and s[j] in (" ", "\t", "\n"):
                        j += 1
                    if j < n and s[j] in ('"', "'"):
                        tokens.append(("FUNC", low))
                        clean.append(name + "(")
                        i = j
                    else:
                        val, i = _consume_url(s, j)
                        tokens.append(("URL", val))
                        clean.append(name + "(" + val + ")")
                else:
                    tokens.append(("FUNC", low))
                    clean.append(name + "(")
            else:
                tokens.append(("IDENT", name))
                clean.append(name)
            continue
        if ch in ("(", ")", ":", ";", "{", "}", ","):
            tokens.append((ch, ch))
            clean.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n and s[i + 1] != "\n":
            c, i = _consume_escape(s, i)
            tokens.append(("DELIM", c))
            clean.append(c)
            continue
        tokens.append(("DELIM", ch))
        clean.append(ch)
        i += 1
    return tokens, "".join(clean)


def _check_svg_data_uri(uri):
    _, _, rest = uri.partition(",")
    head = uri[:len(uri) - len(rest)].lower()
    if ";base64" in head:
        try:
            decoded = base64.b64decode(rest, validate=False).decode("utf-8", "ignore")
        except Exception:
            return False, "SVG data URI 无法解码"
    else:
        decoded = unquote(rest)
    if _SVG_BAD.search(decoded):
        return False, "内嵌 SVG 包含脚本或事件属性，已拦截"
    return True, ""


def _check_url(raw_target):
    """白名单校验 CSS 地址：只允许主题目录相对路径（白名单资源扩展名）或图片/字体 data URI。"""
    s = raw_target.strip(" \t\n")
    if not s:
        return True, ""
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in raw_target):
        # 只允许 base64 data URI 数据段里出现换行，协议头和普通路径一律禁止控制字符
        head, sep, rest = s.partition(",")
        low_head = head.lower()
        if not (sep and low_head.startswith("data:") and ";base64" in low_head
                and not any(ord(c) < 0x20 or ord(c) == 0x7f for c in head)
                and not any(ord(c) < 0x20 and c not in ("\n", "\t") or ord(c) == 0x7f for c in rest)):
            return False, f"不允许地址包含控制字符：{s[:60]}"
    if s.startswith("#"):
        return True, ""
    low = s.lower()
    if low.startswith("data:"):
        if not _DATA_SAFE.match(low):
            return False, "只允许图片或字体类的 data URI，已拦截其他类型"
        if low.startswith("data:image/svg+xml"):
            return _check_svg_data_uri(s)
        return True, ""
    if low.startswith("//") or ":" in s.split("/", 1)[0]:
        return False, f"不允许引用外站或危险地址：{s[:60]}"
    clean = s.split("?", 1)[0].split("#", 1)[0]
    decoded = unquote(clean)
    if (not clean or clean.startswith("/") or decoded.startswith("/")
            or "\\" in clean or "\\" in decoded
            or ".." in clean.split("/") or ".." in decoded.split("/")):
        return False, f"不允许越界或绝对路径引用：{s[:60]}"
    ext = Path(decoded).suffix.lower()
    if ext not in ASSET_TYPES:
        return False, f"不允许引用该类型资源：{s[:60]}"
    return True, ""


def check_css(text):
    """按 CSS 语法逐记号检查样式是否安全 -> (ok: bool, reason: str)。"""
    if not isinstance(text, str):
        return False, "样式内容无效"
    if "\x00" in text:
        return False, "样式包含非法空字节"
    if _has_bad_unicode(text):
        return False, "样式包含非法字符（无效 Unicode）"
    if _TAG_BREAK.search(text):
        return False, "样式包含 </style> 或 <script> 标签，已拦截"
    tokens, clean = _tokenize_css(text)
    if _TAG_BREAK.search(clean):
        return False, "样式包含转义后的闭合/脚本标签，已拦截"
    func_stack = []
    sig_tokens = [tok for tok in tokens if tok[0] != "WS"]
    for idx, (kind, val) in enumerate(sig_tokens):
        if kind == "AT" and val == "import":
            return False, "不允许使用 @import（禁止引用外部样式表）"
        if kind == "FUNC":
            if val == "expression":
                return False, "不允许使用 expression/behavior/-moz-binding"
            if func_stack and func_stack[-1] in _URL_FUNCS and not _URL_ARG_FUNCS.fullmatch(val):
                return False, f"取地址的地方只能直接写地址，不能用 {val[:30]}() 间接取"  # 地址先存进变量再取用，逐记号看不出来
            func_stack.append(val)
            continue
        if kind == "(":
            func_stack.append("")
            continue
        if kind == ")":
            if func_stack:
                func_stack.pop()
            continue
        if kind == "IDENT" and val.lower() in ("behavior", "-moz-binding"):
            if idx + 1 < len(sig_tokens) and sig_tokens[idx + 1][0] == ":":
                return False, "不允许使用 expression/behavior/-moz-binding"
        if kind == "URL":
            ok, reason = _check_url(val)
            if not ok:
                return False, reason
        elif kind == "STRING":
            if func_stack and func_stack[-1] in _URL_FUNCS:
                ok, reason = _check_url(val)
                if not ok:
                    return False, reason
    return True, ""


def _safe_child(root_dir, rel_path):
    """在 root_dir 内安全解析相对路径，防止 ../、反斜杠、NUL 与软链逃逸 -> Path 或 None。"""
    if not rel_path or "\x00" in rel_path or "\\" in rel_path:
        return None
    rel = unquote(rel_path)
    if "\x00" in rel or "\\" in rel or rel.startswith("/"):
        return None
    parts = [p for p in rel.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        return None
    try:
        root_real = root_dir.resolve(strict=True)
        cand = root_dir.joinpath(*parts)
        real = cand.resolve(strict=True)
    except OSError:
        return None
    if not real.is_file():
        return None
    try:
        if not real.is_relative_to(root_real):
            return None
    except AttributeError:
        try:
            real.relative_to(root_real)
        except ValueError:
            return None
    return real


def _read_css_cached(file_path):
    """读取并安全检查 CSS 文件，按 (path, mtime_ns, size) 缓存 -> (etag, raw_bytes, gzip_bytes, ok, reason)。"""
    try:
        st = file_path.stat()
    except OSError:
        return None
    if st.st_size > MAX_CSS_BYTES:
        return "", b"", b"", False, f"样式文件超过 {MAX_CSS_BYTES // 1024}KB 上限"
    key = (str(file_path), st.st_mtime_ns, st.st_size)
    with _lock:
        hit = _css_cache.get(key)
    if hit is not None:
        return hit
    try:
        raw = file_path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return "", b"", b"", False, "theme.css 无法按 UTF-8 读取"
    ok, reason = check_css(text)
    if not ok:
        entry = ("", b"", b"", False, reason)
    else:
        etag = hashlib.sha256(raw).hexdigest()[:16]
        gz = gzip.compress(raw, 6, mtime=0)
        entry = (etag, raw, gz, True, "")
    with _lock:
        if len(_css_cache) > 256:
            _css_cache.clear()
        _css_cache[key] = entry
    return entry


def _clean_preview(raw):
    def _arr(val):
        if not isinstance(val, list) or not (1 <= len(val) <= 6):
            return []
        out = [c.strip() for c in val if isinstance(c, str) and _COLOR_VAL.fullmatch(c.strip())]
        return out if len(out) == len(val) else []
    if isinstance(raw, list):
        arr = _arr(raw)
        return {"light": arr, "dark": arr} if arr else {}
    if isinstance(raw, dict):
        res = {}
        for mode in ("light", "dark"):
            arr = _arr(raw.get(mode))
            if arr:
                res[mode] = arr
        return res
    return {}


def _parse_meta(theme_id, folder, own):
    meta_file = _safe_child(folder, "theme.json")
    if meta_file is None:
        return None, "缺少 theme.json 或文件路径越界"
    css_file = _safe_child(folder, "theme.css")
    if css_file is None:
        return None, "缺少 theme.css 或文件路径越界"
    try:
        data = json.loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "theme.json 解析失败"
    if not isinstance(data, dict):
        return None, "theme.json 必须是 JSON 对象"
    name = data.get("name")
    if not isinstance(name, str) or _has_bad_unicode(name) or not name.strip() or len(name) > 60:
        return None, "theme.json 缺少有效的 name 或包含非法字符"
    author = data.get("author", "")
    if not isinstance(author, str) or _has_bad_unicode(author):
        return None, "theme.json 的 author 包含非法字符"
    if len(author) > 60:
        author = ""
    desc = data.get("description", "")
    if not isinstance(desc, str) or _has_bad_unicode(desc):
        return None, "theme.json 的 description 包含非法字符"
    if len(desc) > 200:
        desc = ""
    note = data.get("note", "")
    if not isinstance(note, str) or _has_bad_unicode(note):
        return None, "theme.json 的 note 包含非法字符"
    if len(note) > 120:
        note = ""
    modes_raw = data.get("modes", ["light", "dark"])
    if isinstance(modes_raw, list):
        modes = [m for m in modes_raw if m in ("light", "dark")]
    else:
        modes = []
    if not modes:
        modes = ["light", "dark"]
    bg_raw = data.get("background", False)
    if bg_raw is True or bg_raw == "both":
        background = "both"
    elif bg_raw in ("light", "dark"):
        background = bg_raw
    else:
        background = ""
    base_raw = data.get("base", "")
    if isinstance(base_raw, str) and base_raw != theme_id and _THEME_ID.fullmatch(base_raw):
        base_theme = base_raw
    else:
        base_theme = ""
    order = data.get("order", 100)
    if not isinstance(order, int):
        order = 100
    cached = _read_css_cached(css_file)
    if cached is None:
        return None, "theme.css 读取失败"
    etag, _, _, ok, reason = cached
    if not ok:
        return None, reason
    return {
        "id": theme_id,
        "name": name.strip(),
        "author": author.strip(),
        "description": desc.strip(),
        "note": note.strip(),
        "modes": modes,
        "background": background,
        "base": base_theme,
        "preview": _clean_preview(data.get("preview")),
        "own": own,
        "etag": etag,
        "order": order,
        "dir": folder,
        "css": css_file,
    }, ""


def _theme_roots(builtin_only=False):
    return ((False, builtin_dir()),) if builtin_only else ((True, user_dir()), (False, builtin_dir()))


def scan(builtin_only=False):
    """扫描用户主题与自带主题 -> (good_list, bad_list)。用户目录优先；同名坏了不回退。"""
    good, bad, seen = [], [], set()
    for own, base in _theme_roots(builtin_only):
        try:
            entries = sorted(base.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir():
                continue
            tid = entry.name
            if tid in ("snippets",) or tid.startswith(".") or tid.startswith("_"):
                continue
            if tid in seen:
                continue
            if tid == "default" or not _THEME_ID.fullmatch(tid):
                bad.append({"id": _safe_utf8(tid), "own": own, "reason": "主题文件夹名不合法（仅限小写字母、数字、-、_，且不能为 default）"})
                seen.add(tid)
                continue
            seen.add(tid)
            meta, why = _parse_meta(tid, entry, own)
            if meta is None:
                bad.append({"id": _safe_utf8(tid), "own": own, "reason": _safe_utf8(why)})
            else:
                good.append(meta)
    good.sort(key=lambda t: (t["own"], t["order"], t["id"]))
    return good, bad


def get_theme(theme_id, builtin_only=False):
    """按 id 获取单个可用主题元数据，不存在/不安全返回 None。"""
    if not theme_id or theme_id == "default" or not _THEME_ID.fullmatch(theme_id):
        return None
    for own, base in _theme_roots(builtin_only):
        folder = base / theme_id
        if folder.is_dir():
            meta, _ = _parse_meta(theme_id, folder, own)
            return meta  # 同名用户主题坏了不回退到自带的
    return None


def get_theme_css(theme_id, builtin_only=False):
    """-> (etag, raw_bytes, gzip_bytes) 或 (None, status, message)。"""
    if not theme_id or theme_id == "default" or not _THEME_ID.fullmatch(theme_id):
        return None, 404, "not found"
    for own, base in _theme_roots(builtin_only):
        folder = base / theme_id
        if not folder.is_dir():
            continue
        css_file = _safe_child(folder, "theme.css")
        if css_file is None:
            return None, 404, "not found"
        cached = _read_css_cached(css_file)
        if cached is None:
            return None, 404, "not found"
        etag, raw, gz, ok, reason = cached
        if not ok:
            return None, 403, reason
        return etag, raw, gz
    return None, 404, "not found"


def get_theme_asset(theme_id, rel_path, builtin_only=False):
    """读取主题目录内图片/字体 -> (etag, raw_bytes, ctype, is_svg) 或 (None, status, message)。"""
    if not theme_id or theme_id == "default" or not _THEME_ID.fullmatch(theme_id):
        return None, 404, "not found", False
    for _, base in _theme_roots(builtin_only):
        folder = base / theme_id
        if not folder.is_dir():
            continue
        real = _safe_child(folder, rel_path)
        if real is None:
            return None, 404, "not found", False
        ext = real.suffix.lower()
        ctype = ASSET_TYPES.get(ext)
        if not ctype:
            return None, 403, "unsupported asset type", False
        try:
            st = real.stat()
            if st.st_size > MAX_ASSET_BYTES:
                return None, 413, "asset too large", False
            raw = real.read_bytes()
        except OSError:
            return None, 404, "not found", False
        if ext == ".svg":
            text = raw.decode("utf-8", "ignore")
            if _SVG_BAD.search(text):
                return None, 403, "SVG 包含脚本或事件属性，已拦截", False
        etag = hashlib.sha256(raw).hexdigest()[:16]
        return etag, raw, ctype, ext == ".svg"
    return None, 404, "not found", False


def load_enabled_snippets():
    """从 .local/themes/snippets/snippets.json 读取启用的片段名集合。"""
    p = _snippets_state_file()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if isinstance(data, dict) and isinstance(data.get("enabled"), list):
        return {str(x) for x in data["enabled"] if isinstance(x, str) and _SNIPPET_NAME.fullmatch(x)}
    return set()


def save_snippet_state(name, enabled):
    """开关一个样式片段 -> (status, payload_dict)。"""
    if not isinstance(name, str) or not _SNIPPET_NAME.fullmatch(name) or not isinstance(enabled, bool):
        return 400, {"error": "参数无效"}
    sdir = snippets_dir()
    real = _safe_child(sdir, name + ".css")
    if real is None:
        return 404, {"error": "样式片段不存在"}
    if enabled:
        cached = _read_css_cached(real)
        if not cached or not cached[3]:
            return 403, {"error": (cached[4] if cached else "读取失败")}
    cur = load_enabled_snippets()
    if enabled:
        cur.add(name)
    else:
        cur.discard(name)
    try:
        sdir.mkdir(parents=True, exist_ok=True)
        safe_save.write(_snippets_state_file(), json.dumps({"enabled": sorted(cur)}, ensure_ascii=False, indent=1))
    except OSError:
        fail_log.note("保存样式片段开关")
        return 500, {"error": "保存失败"}
    return 200, listing()


def scan_snippets():
    """扫描 .local/themes/snippets/*.css -> (good_list, bad_list)。"""
    sdir = snippets_dir()
    enabled = load_enabled_snippets()
    good, bad = [], []
    try:
        files = sorted(sdir.iterdir(), key=lambda p: p.name)
    except OSError:
        return good, bad
    for f in files:
        if f.suffix.lower() != ".css":
            continue
        name = f.stem
        if not _SNIPPET_NAME.fullmatch(name):
            bad.append({"name": _safe_utf8(f.name), "reason": "片段文件名不合法"})
            continue
        real = _safe_child(sdir, f.name)
        if real is None:
            bad.append({"name": _safe_utf8(name), "reason": "文件路径越界或为外部软链"})
            continue
        cached = _read_css_cached(real)
        if cached is None:
            bad.append({"name": _safe_utf8(name), "reason": "无法读取"})
            continue
        etag, _, _, ok, reason = cached
        if not ok:
            bad.append({"name": _safe_utf8(name), "reason": _safe_utf8(reason)})
        else:
            good.append({"name": name, "enabled": name in enabled, "etag": etag})
    return good, bad


def get_snippet_css(name):
    """-> (etag, raw_bytes, gzip_bytes) 或 (None, status, message)。"""
    if not name or not _SNIPPET_NAME.fullmatch(name):
        return None, 404, "not found"
    real = _safe_child(snippets_dir(), name + ".css")
    if real is None:
        return None, 404, "not found"
    cached = _read_css_cached(real)
    if cached is None:
        return None, 404, "not found"
    etag, raw, gz, ok, reason = cached
    if not ok:
        return None, 403, reason
    return etag, raw, gz


def listing(csrf=""):
    """给 GET /themes 返回完整清单。"""
    good, bad = scan()
    snips, bad_snips = scan_snippets()
    return {
        "token": csrf,
        "themes": [
            {
                "id": t["id"],
                "name": t["name"],
                "author": t["author"],
                "description": t["description"],
                "note": t["note"],
                "modes": t["modes"],
                "background": t["background"],
                "base": t.get("base", ""),
                "preview": t["preview"],
                "own": t["own"],
                "etag": t["etag"],
            }
            for t in good
        ],
        "bad": bad,
        "snippets": snips,
        "bad_snippets": bad_snips,
    }


def reply_css(handler, result, has_version):
    """统一输出主题/片段 CSS 响应，支持 ETag 304、gzip 与缓存控制。"""
    if result[0] is None:
        return handler.reply(result[1], result[2], "text/plain; charset=utf-8")
    etag, raw, gz = result
    quoted = f'"{etag}"'
    if (handler.headers.get("If-None-Match") or "").strip() == quoted:
        return handler.reply(304, b"", "text/css; charset=utf-8", extra=[("ETag", quoted), ("Cache-Control", CACHE_IMMUTABLE if has_version else CACHE_REVALIDATE)], inject_ui=False)
    extra = [
        ("ETag", quoted),
        ("Cache-Control", CACHE_IMMUTABLE if has_version else CACHE_REVALIDATE),
        ("Vary", "Accept-Encoding"),
    ]
    if "gzip" in (handler.headers.get("Accept-Encoding") or ""):
        data = gz
        extra.append(("Content-Encoding", "gzip"))
    else:
        data = raw
    return handler.reply(200, data, "text/css; charset=utf-8", extra=extra, inject_ui=False)


def reply_asset(handler, result, has_version):
    """统一输出主题内图片/字体资源，SVG 加 sandbox CSP。"""
    if result[0] is None:
        return handler.reply(result[1], result[2], "text/plain; charset=utf-8")
    etag, raw, ctype, is_svg = result
    quoted = f'"{etag}"'
    if (handler.headers.get("If-None-Match") or "").strip() == quoted:
        return handler.reply(304, b"", ctype, extra=[("ETag", quoted), ("Cache-Control", CACHE_IMMUTABLE if has_version else CACHE_REVALIDATE)], inject_ui=False)
    extra = [
        ("ETag", quoted),
        ("Cache-Control", CACHE_IMMUTABLE if has_version else CACHE_REVALIDATE),
    ]
    csp = "sandbox" if is_svg else "default-src 'none'"
    return handler.reply(200, raw, ctype, extra=extra, csp=csp, inject_ui=False)
