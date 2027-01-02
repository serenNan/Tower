"""bridge_store.py — 连接访客电脑的落盘部分：开关、设备绑定、操作记录（只记操作和路径，不记文件内容）。与 store 同一个库、同一把锁。"""
import time

from . import store

BRIDGE_LOG_KEEP = 500


def enable_bridge(share_id, now=None):
    """打开开关；返回不能打开的原因，成功返回空串。检查与修改同在一个事务里。"""
    now = time.time() if now is None else now
    with store._tx() as con:
        s = store._row(con.execute("SELECT * FROM shares WHERE id=?", (share_id,)).fetchone())
        if not store.is_active(s, now):
            return "分享不存在或已失效"
        if s["mode"] != "interactive" or s["paused"]:
            return "只读或已暂停的分享不能连接访客电脑"
        if len(store._active_rows(con, s["session_identity"], now)) > 1:
            return "这个会话还有其他有效分享，先撤销它们，避免别人借 Agent 看到访客的文件"
        con.execute("UPDATE shares SET bridge=1 WHERE id=?", (share_id,))
    return ""


def disable_bridge(share_id):
    with store._tx() as con:
        con.execute("UPDATE shares SET bridge=0 WHERE id=?", (share_id,))


def bind_device(share_id, key):
    """首台确认连接的设备占用链接；已被占用返回 False。"""
    with store._tx() as con:
        return bool(con.execute("UPDATE shares SET device_hash=? WHERE id=? AND device_hash=''", (store.hash_token(key), share_id)).rowcount)


def reset_device(share_id):
    with store._tx() as con:
        con.execute("UPDATE shares SET device_hash='' WHERE id=?", (share_id,))


def bridge_shares(pane_id):
    with store._tx() as con:
        return [dict(r) for r in con.execute("SELECT * FROM shares WHERE pane_id=? AND bridge=1 AND revoked=0", (pane_id,))]


def add_bridge_log(share_id, op, target, ok):
    with store._tx() as con:
        con.execute("INSERT INTO share_bridge_log (share_id, ts, op, target, ok) VALUES (?,?,?,?,?)", (share_id, time.time(), op, target[:400], int(bool(ok))))
        con.execute("DELETE FROM share_bridge_log WHERE share_id=? AND id NOT IN (SELECT id FROM share_bridge_log WHERE share_id=? ORDER BY id DESC LIMIT ?)",
                    (share_id, share_id, BRIDGE_LOG_KEEP))


def bridge_log(share_id, limit=50):
    """最近的操作，新的在前。"""
    with store._tx() as con:
        return [dict(r) for r in con.execute("SELECT ts, op, target, ok FROM share_bridge_log WHERE share_id=? ORDER BY id DESC LIMIT ?", (share_id, limit))]


# 小软件钥匙：只存摘要和到期时间，落盘是为了 Tower 重启后小软件能自动接回，不用访客重新配对
_KEYS = "CREATE TABLE IF NOT EXISTS share_helper_keys (key_hash TEXT PRIMARY KEY, share_id TEXT NOT NULL, expires_at REAL NOT NULL)"


def save_helper_key(key_hash, share_id, expires_at):
    with store._tx() as con:
        con.execute(_KEYS)
        con.execute("DELETE FROM share_helper_keys WHERE expires_at<?", (time.time(),))
        con.execute("INSERT OR REPLACE INTO share_helper_keys VALUES (?,?,?)", (key_hash, share_id, expires_at))


def helper_key_share(key_hash, now):
    with store._tx() as con:
        con.execute(_KEYS)
        r = con.execute("SELECT share_id FROM share_helper_keys WHERE key_hash=? AND expires_at>=?", (key_hash, now)).fetchone()
    return r[0] if r else None


def drop_helper_key(key_hash):
    """作废单枚小软件钥匙（便携版退出时立即吊销）。"""
    with store._tx() as con:
        con.execute(_KEYS)
        con.execute("DELETE FROM share_helper_keys WHERE key_hash=?", (key_hash,))


def drop_helper_keys(share_id=None):
    """作废该分享的全部钥匙；share_id 为 None 时清空（测试用）。"""
    with store._tx() as con:
        con.execute(_KEYS)
        con.execute("DELETE FROM share_helper_keys" + ("" if share_id is None else " WHERE share_id=?"), () if share_id is None else (share_id,))
