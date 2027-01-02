"""mirror_img_size.py — 只读图片开头几个字节量出宽高，写进 <img> 的 --iw/--ih，图没加载前就按成品大小留好位置。

样式在 mirror_ui_kit 的 .shot img：量不出宽高就不写，页面退回「加载完才知道多大」的老样子。
"""
import base64
import binascii
import struct

HEAD, DEEP = 4096, 256 * 1024  # 先读一小段；JPEG 的宽高可能排在缩略图、色彩配置后面，找不到再多读
SOF = {*range(0xC0, 0xD0)} - {0xC4, 0xC8, 0xCC}


def _turned(exif):
    """EXIF 方向 5–8（手机竖拍）-> True：浏览器会转 90 度显示，宽高要对调。"""
    order = {b"II": "<", b"MM": ">"}.get(exif[:2])
    if not order:
        return False
    at = struct.unpack_from(order + "I", exif, 4)[0]
    for i in range(struct.unpack_from(order + "H", exif, at)[0]):
        tag, _, _, value = struct.unpack_from(order + "HHIH", exif, at + 2 + i * 12)
        if tag == 0x0112:
            return 5 <= value <= 8
    return False


def _jpeg(b):
    at, turned = 2, False
    while at + 9 <= len(b) and b[at] == 0xFF:
        mark, size = b[at + 1], int.from_bytes(b[at + 2:at + 4], "big")
        if mark == 0xFF:  # 段间填充，一次跳过：坏图整片都是它时逐个走太慢
            at = len(b) - len(b[at:].lstrip(b"\xff")) - 1
            continue
        if mark in SOF:
            h, w = struct.unpack_from(">HH", b, at + 5)
            return (h, w) if turned else (w, h)
        if mark == 0xE1 and b[at + 4:at + 10] == b"Exif\0\0":
            try:
                turned = _turned(b[at + 10:at + 2 + size])
            except struct.error:  # 方向信息残缺：当没转过，宽高照量
                pass
        at += 2 + size
    return None


def _webp(b):
    kind = b[12:16]
    if kind == b"VP8X":
        return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
    if kind == b"VP8L":
        bits = int.from_bytes(b[21:25], "little")
        return 1 + (bits & 0x3FFF), 1 + (bits >> 14 & 0x3FFF)
    if kind == b"VP8 ":
        w, h = struct.unpack_from("<HH", b, 26)
        return w & 0x3FFF, h & 0x3FFF
    return None


def size(b):
    """图片开头的字节 -> (宽, 高)；认不出或字节不够返回 None。"""
    try:
        if b.startswith(b"\x89PNG\r\n\x1a\n"):
            got = struct.unpack_from(">II", b, 16) if b[12:16] == b"IHDR" else None
        elif b.startswith((b"GIF87a", b"GIF89a")):
            got = struct.unpack_from("<HH", b, 6)
        elif b.startswith(b"RIFF") and b[8:12] == b"WEBP":
            got = _webp(b) if len(b) >= 30 else None
        else:
            got = _jpeg(b) if b.startswith(b"\xff\xd8\xff") else None
    except struct.error:
        return None
    return got if got and all(got) else None


def _style(read):
    """read(n) 给出开头 n 个字节 -> 可直接拼进 <img 后面的属性文字，量不出为空串。"""
    head = read(HEAD)
    got = size(head)
    if not got and head.startswith(b"\xff\xd8\xff") and len(head) >= HEAD:
        got = size(read(DEEP))
    return f' style="--iw:{got[0]};--ih:{got[1]}"' if got else ""


def style_b64(data):
    """会话记录里的 base64 文本。"""
    try:
        return _style(lambda n: base64.b64decode(data[:(n + 2) // 3 * 4]))
    except (binascii.Error, ValueError):
        return ""


def style_stream(stream):
    """已经打开的文件；读完停在哪不管，调用方自己 seek。"""
    def read(n):
        stream.seek(0)
        return stream.read(n)
    return _style(read)
