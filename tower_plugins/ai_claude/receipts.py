"""Claude Code 发送回执：复用核心 mirror_send_proof 的排队与读回判定。"""
from tower_app.features.web.chat import mirror_send_proof as proof


def waiting(path, size, key_fn, proved):
    return proof.waiting(path, size, key_fn, proved)


def receipt(path, was, key_fn, empty_key, taken):
    return proof.follow(path, was, key_fn, taken)
