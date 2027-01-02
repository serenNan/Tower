"""会话中已出现的上传件和交付件。只按签名和受限目录逐级打开普通文件。"""
import hashlib
import hmac
import html
import os
import re
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from tower_app.features.web.chat import mirror_img_size
from tower_app.features.web.core import fail_log
from tower_app.features.sessions.launch.mirror_open_with import FILE_EXTS, ext_of
from tower_app.features.web.chat.mirror_upload import upload_dir
from tower_app.features.web.core.mirror_docs import locate, main_repo, split, to_url

PREFIX = "/session-file/"
SHARE_ICON = ('<svg aria-hidden="true" viewBox="0 0 24 24"><path fill="currentColor" '
              'd="m13 3 9 8-9 8v-5c-5 0-8 2-11 6 1-8 4-12 11-13z"/></svg>')


def _roots():
    return {"uploads": upload_dir(), "handoff": main_repo() / ".local/handoff",
            "delivery": Path.home() / "Desktop/发客户", "exports": Path.home() / "Projects/1-freelance/交付"}


def read_key():
    keyfile = Path(os.environ.get("TOWER_MIRROR_KEY_FILE") or main_repo() / ".local/ipad-mirror.key")
    try:
        return keyfile.read_text().strip()
    except OSError:
        return ""


def _signature(key, resource, version):
    return hmac.new(key.encode(), f"session-file-v1\0{resource}\0{version}".encode(), hashlib.sha256).hexdigest()


@contextmanager
def _open(root, relative):
    parts = relative.split("/")
    if any(not p or p.startswith(".") or any(ord(c) < 32 for c in p) for p in parts):
        raise ValueError("invalid path")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    with ExitStack() as stack:
        fd = os.open(root, flags | os.O_DIRECTORY)
        stack.callback(os.close, fd)
        for part in parts[:-1]:
            fd = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
            stack.callback(os.close, fd)
        filefd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd)
        stack.callback(os.close, filefd)
        st = os.fstat(filefd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("not a regular file")
        with os.fdopen(filefd, "rb", closefd=False) as stream:
            yield stream, st


def _name(group, relative):
    name = relative.rsplit("/", 1)[-1]
    if group == "uploads" and re.fullmatch(r"\d{8}/[^/]+", relative):
        name = re.sub(r"^(?:[1-9]\d{0,4}-)?\d{6}-", "", name) or name
    return name


def _image_type(stream):
    head = stream.read(12)
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    return ""


def describe(resource):
    """"group/相对路径" -> {path, size, mt}；组不在白名单、逃根、非普通文件都返回 None（与签名下载同一套逐级打开）。"""
    group, _, rel = resource.partition("/")
    root = _roots().get(group)
    if root is None:
        return None
    try:
        with _open(root, rel) as (_, st):
            return {"path": str(root / rel), "size": st.st_size, "mt": st.st_mtime}
    except (OSError, ValueError):
        return None


def link(resource):
    """"group/相对路径" -> 文件当前版本的签名下载地址；不合规矩的一律 None。"""
    group, _, rel = resource.partition("/")
    root, key = _roots().get(group), read_key()
    if root is None or not key:
        return None
    try:
        with _open(root, rel) as (_, st):
            version = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    except (OSError, ValueError):
        return None
    return PREFIX + _signature(key, resource, version) + "/" + quote(resource, safe="/")


def _size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}".removesuffix(".0") + " " + unit
        n /= 1024


def _reader(path):
    """能在 Tower 阅读页直接看的 .html/.md（有没有「讲解页」标记都算）-> /docs/r?doc=<栏目/相对路径>；否则 None（走签名下载）。"""
    if ext_of(path) not in ("html", "htm", "md") or not to_url(path):
        return None  # 不在讲解栏目体系内：阅读页打不开，仍给下载
    col, rel = split(path)
    if not locate(col, rel):
        return None
    from tower_app.features.web.core import mirror_plugins
    return mirror_plugins.ask("docs.reader_url", col + "/" + rel, safe=True)


def _ak(path):
    ext = ext_of(path)
    if ext in ("md", "html", "htm"):
        return "doc"
    if ext in ("doc", "docx"):
        return "word"
    if ext in ("xls", "xlsx", "csv"):
        return "excel"
    if ext in ("ppt", "pptx"):
        return "ppt"
    if ext == "pdf":
        return "pdf"
    return "file"


def _card(url, name, size, image, path, look=""):
    label = html.escape(name, quote=True)
    if image:
        body = f'<a class="sf-photo shot" href="{url}?preview=1"><img{look} loading="lazy" src="{url}?preview=1" alt="{label}"></a>'
    else:
        legacy = f' data-path="{html.escape(path, quote=True)}"' if ext_of(path) in FILE_EXTS else ""
        reader = _reader(path)
        # 在 /steward 的 iframe 里点也要跳到顶层窗口读，否则内嵌子窗口里打不开
        jump = f' target="_top"' if reader else ""
        ak = _ak(path)
        svg = ('<path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>'
               if ak == "doc" else
               '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M16 13H8"/><path d="M16 17H8"/><path d="M10 9H8"/>')
        body = (f'<a class="sf-file" href="{reader or url}"{jump}{legacy}><span class="sf-icon" data-ak="{ak}" aria-hidden="true">'
                f'<svg viewBox="0 0 24 24">{svg}</svg></span>'
                f'<span class="sf-info"><b>{label}</b><small>{_size(size)}</small></span></a>')
    return (f'<div class="session-file">{body}<a class="sf-share" href="{url}?share=1" '
            f'aria-label="分享原文件：{label}" title="分享原文件">'
            f'{SHARE_ICON}</a></div>')


def attachments(text, keep_reference=None):
    if "/" not in text:
        return text, ""
    links = {}
    names = {}
    attempts = 0
    for group, root in _roots().items():
        prefixes = [str(root) + "/"]
        if root.is_relative_to(Path.home()):
            prefixes.append("~/" + str(root.relative_to(Path.home())) + "/")
        for prefix in prefixes:
            if prefix not in text:
                continue
            for match in re.finditer(re.escape(prefix), text):
                if attempts >= 200:
                    break
                # 文件名可以含空格、中文标点和括号，优先尝试最长的真实文件名。
                tail = text[match.end():match.end()+1024].split("\n", 1)[0]
                for end in [len(tail), *reversed([m.start() for m in re.finditer(r"""[\s`"'<>),，。；）\]]""", tail)])]:
                    if attempts >= 200:
                        break
                    attempts += 1
                    rel = tail[:end]
                    try:
                        with _open(root, rel) as (stream, st):
                            image = _image_type(stream)
                            look = mirror_img_size.style_stream(stream) if image else ""
                            version = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
                    except (OSError, ValueError):
                        continue
                    name = _name(group, rel)
                    names[prefix + rel] = name
                    links.setdefault(group + "/" + rel, (name, version, image, match.start(), str(root / rel), look))
                    break
    if not links:
        return text, ""
    key = read_key()
    if not key:
        return text, ""
    out = []
    for resource, (name, version, image, _, path, look) in sorted(links.items(), key=lambda item: item[1][3]):
        url = PREFIX + _signature(key, resource, version) + "/" + quote(resource, safe="/")
        out.append(_card(url, name, version[2], image, path, look))
    lines = []
    fence = None
    for line in text.splitlines():
        delimiter = re.match(r"^\s*(`{3,}|~{3,})", line)
        if delimiter or fence:
            if delimiter:
                if fence is None:
                    fence = delimiter[1]
                elif delimiter[1].startswith(fence):
                    fence = None
            lines.append(line)
            continue
        if re.fullmatch(r"\[(?:附|手机发来) \d+ 个文件\]|\[附件文件，请按需读取\]", line.strip()):
            continue
        value = line.strip().strip("`")
        markdown = re.fullmatch(r"!?\[[^\]]*\]\((.*)\)", value)
        path = markdown[1] if markdown else value
        if path in names and not (keep_reference and keep_reference(path)):
            continue
        lines.append(line)
    return "\n".join(lines), "".join(out)


def cards(text):
    return attachments(text)[1]


def send(handler, path, key):
    sending = False
    try:
        sig, group, raw = path[len(PREFIX):].split("/", 2)
        rel = unquote(raw, errors="strict")
        if not key or not re.fullmatch("[0-9a-f]{64}", sig):
            raise ValueError("bad signature")
        with _open(_roots()[group], rel) as (stream, st):
            version = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
            if not hmac.compare_digest(sig, _signature(key, group + "/" + rel, version)):
                raise ValueError("expired or invalid link")
            size = st.st_size
            preview = urlsplit(handler.path).query == "preview=1"
            mime = _image_type(stream) if preview else "application/octet-stream"
            if not mime:
                raise ValueError("not an inline image")
            stream.seek(0)
            handler.send_response(200)
            handler.send_header("Content-Type", mime)
            handler.send_header("Content-Length", str(size))
            handler.send_header("Cache-Control", "private, no-store")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.send_header("Content-Security-Policy", "sandbox; default-src 'none'")
            handler.send_header("Content-Disposition", ("inline" if preview else "attachment") + "; filename*=UTF-8''" + quote(_name(group, rel), safe=""))
            sending = True
            handler.end_headers()
            if handler.command != "HEAD":
                remaining = size
                while remaining:
                    data = stream.read(min(remaining, 256 * 1024))
                    if not data:
                        handler.close_connection = True
                        break
                    handler.wfile.write(data)
                    remaining -= len(data)
    except (BrokenPipeError, ConnectionResetError):
        return
    except (OSError, ValueError, KeyError, TypeError):
        fail_log.note()
        if sending:
            handler.close_connection = True
        else:
            handler.reply(404, "not found", "text/plain")
