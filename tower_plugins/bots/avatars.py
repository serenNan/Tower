"""机器人头像：整套风格、单独换、上传的图片。画法在 avatar_art，选了什么记在机器人档案里。"""
import base64
import binascii
import hashlib
import re

from tower_app.features.web.core import mirror_icons as icons, safe_save
from . import avatar_art, store

STYLES = (("bubble", "气泡", "聊天气泡有了表情，和 App 标志一家"), ("planet", "星球", "真实星球贴图加彩色光边，在跑的有月球绕着转"), ("line", "原版图标", "一枚线条图标，最素净"))
IMAGE_MAX = 40 * 1024
_NAME = re.compile(r"[0-9a-f]{16}\.(?:jpg|png|webp)")
MIMES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def folder():
    return store.store_path().with_name("bot-avatars")


def _kind(raw):
    if raw[:3] == b"\xff\xd8\xff":
        return "jpg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return "webp" if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" else ""


def keep_image(data_url):
    """存一张上传的头像 -> 档案里记的 img:文件名；同一张图只存一份。"""
    head, _, body = str(data_url or "").partition(";base64,")
    try:
        raw = base64.b64decode(body, validate=True) if head.startswith("data:image/") else b""
    except (binascii.Error, ValueError):
        raw = b""
    kind = _kind(raw)
    if not kind:
        raise ValueError("这张图用不了，换一张 JPEG、PNG 或 WebP")
    if len(raw) > IMAGE_MAX:
        raise ValueError("图片太大，换一张小一点的")
    name = f"{hashlib.sha256(raw).hexdigest()[:16]}.{kind}"
    path = folder() / name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        safe_save.write(path, raw)
    return "img:" + name


def image_path(name):
    """名字对、文件也在才给，别的一律当没有。"""
    path = folder() / name if _NAME.fullmatch(str(name or "")) else None
    return path if path and path.is_file() else None


def look(bot, style):
    """这个机器人实际用什么：-> (风格, 图片文件名)；图片丢了就跟整套。"""
    own = bot.get("avatar") or ""
    if own.startswith("img:"):
        return ("img", own[4:]) if image_path(own[4:]) else (style, "")
    return own or style, ""


def html(bot, style, state):
    """列表里的一张头像（不含等你数字）；编号按机器人来，内容没变时整段文字也不变。"""
    use, image = look(bot, style)
    if use == "line":
        return use, icons.svg(bot["icon"])
    if use == "img":
        return use, f'<img class="bt-art" src="/bots/avatar?f={image}" alt="" draggable="false">'
    return use, avatar_art.draw(use, bot["icon"], state).replace("QID", f'bq-{bot["id"]}')


def gallery():
    """弹窗里挑头像用的图，一次给全。"""
    return {"styles": [{"id": k, "name": n, "note": s} for k, n, s in STYLES],
            "art": {k: {i: avatar_art.draw(k, i) for i, _ in store.ICON_CHOICES} for k, _, _ in STYLES if k != "line"}}
