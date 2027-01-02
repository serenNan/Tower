"""分享链接的本机加密存放：让主人之后还能在分享列表里复制链接。

库里除 token 摘要外，再存一份用本机密钥加密的 token（密钥文件与库同目录、仅本人可读）。
只用标准库：HMAC-SHA256 计数器模式生成密钥流异或加密，另用 HMAC 校验完整性并绑定 share_id，
挪到别的分享行上解不开。密钥文件丢了只是旧链接复制不了，链接本身照常可用。"""
import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path

VER = "v1"


def key_path():
    from . import store
    return Path(os.environ.get("TOWER_SHARE_LINK_KEY") or store.db_path().parent / "share-link.key")


def _key(create):
    p = key_path()
    try:
        k = p.read_bytes()
        if len(k) == 32:
            return k
    except FileNotFoundError:
        pass
    if not create:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    k = secrets.token_bytes(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(k)
    return k


def _stream(k, nonce, n):
    out, i = b"", 0
    while len(out) < n:
        out += hmac.new(k, b"ks" + nonce + i.to_bytes(4, "big"), hashlib.sha256).digest()
        i += 1
    return out[:n]


def _tag(k, share_id, nonce, ct):
    return hmac.new(k, b"tag" + share_id.encode() + b"|" + nonce + ct, hashlib.sha256).digest()[:16]


def seal(share_id, token):
    k = _key(True)
    nonce, raw = secrets.token_bytes(16), token.encode()
    ct = bytes(a ^ b for a, b in zip(raw, _stream(k, nonce, len(raw))))
    return VER + ":" + base64.urlsafe_b64encode(nonce + ct + _tag(k, share_id, nonce, ct)).decode()


def unseal(share_id, blob):
    """-> 明文 token；空、密钥缺失、被改动或不属于这个分享都返回 None。"""
    if not blob or not blob.startswith(VER + ":"):
        return None
    k = _key(False)
    try:
        data = base64.urlsafe_b64decode(blob[len(VER) + 1:].encode())
    except ValueError:
        return None
    if not k or len(data) < 33:
        return None
    nonce, ct, tag = data[:16], data[16:-16], data[-16:]
    if not hmac.compare_digest(tag, _tag(k, share_id, nonce, ct)):
        return None
    return bytes(a ^ b for a, b in zip(ct, _stream(k, nonce, len(ct)))).decode(errors="replace")
