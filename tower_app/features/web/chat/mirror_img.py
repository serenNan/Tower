"""mirror_img.py — transcript 里的图片：从消息 content 取 base64 图片块（含 tool_result 里的、codex 的 data URL），
页面只放 /s/<pane>/img/<msg-id>/<n> 链接。画页面时顺手记住刚读到的图，请求来了直接给；记不得了才从 transcript 重取。"""
import base64, binascii, hashlib, re, threading
from collections import OrderedDict
from urllib.parse import quote

OK = ("image/png", "image/jpeg", "image/gif", "image/webp")
MAX = 10 * 1024 * 1024
KEEP = 48 * 1024 * 1024  # 最多记住这么多（按 base64 长度算），超了先忘最久没用的
_seen, _guard = OrderedDict(), threading.Lock()
DATA_URL = re.compile(r"^data:([\w/+.-]+);base64,(.*)$", re.S)


def bid(role, text, ts):
    """消息 id：sha1(时间戳+角色+文字) 前 12 位，同输入同 id。"""
    return hashlib.sha1(f"{ts}\x00{role}\x00{text}".encode()).hexdigest()[:12]


def extract(content):
    """content 块列表 -> [(media_type, base64 文本)]，只收白名单类型。"""
    out = []
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "image" and isinstance(b.get("source"), dict) and b["source"].get("type") == "base64":
            media, data = b["source"].get("media_type"), b["source"].get("data")
        elif b.get("type") == "input_image" and isinstance(b.get("image_url"), str):
            m = DATA_URL.match(b["image_url"])
            media, data = (m.group(1), m.group(2)) if m else (None, None)
        elif b.get("type") == "tool_result":
            out += extract(b.get("content"))
            continue
        else:
            continue
        if media in OK and isinstance(data, str) and data:
            out.append((media, data))
    return out


def url(pane_id):
    """这个会话截图链接的前半段；子会话页另有自己的一段。"""
    return f'/s/{quote(pane_id, safe="")}/img'


def remember(base, sid, msg_id, imgs):
    """画气泡时记住这条消息的图。会话在跑时记录一直在涨，不记的话每张图都要把整份记录重读重解析。"""
    size = sum(len(data) for _, data in imgs)
    if not size or size > KEEP:
        return
    with _guard:
        _seen[(base, sid, msg_id)] = imgs, size
        _seen.move_to_end((base, sid, msg_id))
        while sum(s for _, s in _seen.values()) > KEEP:
            _seen.popitem(last=False)


def recall(base, sid, msg_id, n):
    """记得这张图就返回同 pick 的结果，不记得返回 None。"""
    with _guard:
        hit = _seen.get((base, sid, msg_id))
        if not hit or not 0 <= n < len(hit[0]):
            return None
        _seen.move_to_end((base, sid, msg_id))
    return pick([("", "", "", "", hit[0], None, {"id": msg_id})], msg_id, n)


def pick(msgs, msg_id, n):
    """[(role, who, text, ts, imgs)] -> (状态码, media_type, 字节)；找不到 404，超 10MB 或解码失败 413/404。"""
    for item in msgs:
        role, _, text, ts, imgs = item[:5]
        source = item[6].get("id") if len(item) > 6 and isinstance(item[6], dict) else None
        if (source or bid(role, text, ts)) == msg_id:
            if not 0 <= n < len(imgs):
                break
            media, data = imgs[n]
            if len(data) * 3 // 4 > MAX:
                return 413, "", b""
            try:
                return 200, media, base64.b64decode(data, validate=True)
            except (binascii.Error, ValueError):
                return 404, "", b""
    return 404, "", b""
