"""feed 消息版本与有界字段摘要；未知或有歧义的 token 保守回完整数据。"""
import hashlib, json, re, threading
from collections import OrderedDict

_CACHE, _LIMIT = OrderedDict(), 128  # (pane, token) -> 字段摘要；None 表示该 token 已有歧义
_LOCK = threading.Lock()
_ROOT = re.compile(r"\A(<div\b)([^>]*)(>)")
_VERSION = re.compile(r'\sdata-v="[^"]*"')


def messages(bs):
    """只替换气泡根的 data-v，先移除旧版本再算指纹，重复调用仍幂等。"""
    out = []
    for bid, markup in bs or []:
        root = _ROOT.match(markup)
        attrs = _VERSION.sub("", root[2]) if root else ""
        clean = root[1] + attrs + root[3] + markup[root.end():] if root else markup
        version = hashlib.sha1(clean.encode()).hexdigest()[:12]
        if root:
            markup = root[1] + attrs + f' data-v="{version}">' + markup[root.end():]
        out.append({"id": bid, "html": markup, "v": version})
    return out


def pack(pane, data, since=None):
    """保留原 token/hold 语义；摘要从不持有可变回包，token 碰撞一直禁用到淘汰。"""
    key = (pane, data["tok"])
    hashes = {k: hashlib.sha1(json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
              for k, v in data.items() if k != "tok"}
    with _LOCK:
        previous = _CACHE.get((pane, since)) if since else None
        if key in _CACHE and _CACHE[key] != hashes:
            _CACHE[key] = None
        elif key not in _CACHE:
            _CACHE[key] = hashes
        ambiguous = _CACHE[key] is None
        _CACHE.move_to_end(key)
        while len(_CACHE) > _LIMIT:
            _CACHE.popitem(last=False)
        if not since or previous is None or ambiguous:
            return data
        return {"tok": data["tok"], **{k: v for k, v in data.items() if k != "tok" and previous.get(k) != hashes[k]}}
