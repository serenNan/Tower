"""Codex 附件：独立登记上传归属，再编译原生图片和普通文件引用。"""
import hashlib
import json
from pathlib import Path

import tower_app.features.web.chat.mirror_upload as uploads

IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def _independent(pane):
    if not isinstance(pane, dict):
        return False
    source = pane.get("thread_source")
    native = isinstance(source, dict) and any(k in source for k in ("subAgent", "subagent"))
    return (pane.get("source") == "desktop" and pane.get("agent") == "codex" and
            not pane.get("parent_thread_id") and not native and source not in ("subAgent", "subagent"))


def _checked(path):
    try:
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise ValueError
        root, real = uploads.upload_dir().resolve(), Path(path).resolve(strict=True)
        if root not in real.parents or not real.is_file() or real.relative_to(root).parts[0] == ".codex-owners":
            raise ValueError
        return real
    except (OSError, ValueError, RuntimeError):
        raise ValueError("附件不存在或来源无效，请重新上传") from None


def _version(path):
    st = path.stat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def _owner(path):
    folder = uploads.upload_dir().resolve() / ".codex-owners"
    if folder.is_symlink():
        raise ValueError("附件登记目录无效，请重新上传")
    return folder / (hashlib.sha256(str(path).encode()).hexdigest() + ".json")


def register(pane, path):
    real = _checked(path)
    record = _owner(real)
    record.parent.mkdir(mode=0o700, exist_ok=True)
    with record.open("x", encoding="utf-8") as handle:
        json.dump(dict(pane=pane["id"], path=str(real), version=_version(real)), handle)


def upload(headers, rfile, pane):
    if not pane or not _independent(pane) or pane.get("can_attach") is not True:
        return 403, "此会话不支持上传附件"
    code, body = uploads.handle(headers, rfile, True)
    if code != 200:
        return code, body
    path = json.loads(body)["path"]
    try:
        register(pane, path)
    except (OSError, ValueError):
        Path(path).unlink(missing_ok=True)
        return 507, "附件归属登记失败，请重新上传"
    return code, body


def inputs(pane, text, files):
    if not _independent(pane) or not isinstance(files, (list, tuple)):
        raise ValueError("附件参数或会话无效")
    images, refs = [], []
    for value in files:
        path = _checked(value)
        try:
            record = _owner(path)
            if record.is_symlink():
                raise ValueError
            owner = json.loads(record.read_text(encoding="utf-8"))
            if owner != dict(pane=pane["id"], path=str(path), version=_version(path)):
                raise ValueError
        except (OSError, ValueError):
            raise ValueError("附件不属于此会话或已变化，请重新上传") from None
        if path.suffix.lower() in IMAGES:
            images.append(dict(type="localImage", path=str(path)))
        else:
            refs.append(str(path))
    visible = text.strip()
    if refs:
        visible += ("\n\n" if visible else "") + "[附件文件，请按需读取]\n" + "\n".join(refs)
    if images and not visible:
        visible = "[图片]"  # 纯图片也保留真实文本键，让乐观气泡与正式消息对应。
    return ([dict(type="text", text=visible)] if visible else []) + images
