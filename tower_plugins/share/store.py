"""store.py — 分享会话的 SQLite 存储：shares / share_queue / share_events 三张表。
库路径取环境变量 TOWER_SHARE_DB（调用时读），默认 <主仓库>/.local/shared-sessions.sqlite3；查找只用 token 的 sha256，
另存一份本机密钥加密的 token（link_vault）供主人再次复制链接。
每次操作开短连接，写操作在同一事务里完成「检查 + 修改」，并发下待审批队列不会超卖。"""
import contextlib
import hashlib
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from tower_app.features.web.core import fail_log

from . import guest_status

MODES = ("readonly", "interactive")
POLICIES = ("sandbox", "approve", "direct")  # sandbox 只为兼容旧库里的分享，新建/改权限只用 approve / direct
UPDATABLE = {"mode", "exec_policy", "show_tools", "mask_sensitive", "paused", "access", "style"}
ACCESS = ("full", "turn", "session")  # 全权限 / 沙箱·原会话按轮次 / 沙箱·单开会话（见 guard/）
MAX_PENDING = 20  # approve 模式每个分享最多同时挂多少条待审批消息
_mu = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS shares (
  id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, pane_id TEXT NOT NULL, session_identity TEXT NOT NULL,
  title TEXT NOT NULL, mode TEXT NOT NULL, exec_policy TEXT NOT NULL,
  show_tools INTEGER NOT NULL DEFAULT 0, mask_sensitive INTEGER NOT NULL DEFAULT 1,
  max_turns INTEGER NOT NULL DEFAULT 20, turns_used INTEGER NOT NULL DEFAULT 0, rate_limit INTEGER NOT NULL DEFAULT 3,
  expires_at REAL NOT NULL DEFAULT 0, revoked INTEGER NOT NULL DEFAULT 0, paused INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, last_seen_at REAL NOT NULL DEFAULT 0, sandboxed INTEGER NOT NULL DEFAULT 0,
  bridge INTEGER NOT NULL DEFAULT 0, device_hash TEXT NOT NULL DEFAULT '', token_enc TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS share_queue (
  id TEXT PRIMARY KEY, share_id TEXT NOT NULL, text TEXT NOT NULL, status TEXT NOT NULL,
  send_id TEXT NOT NULL, created_at REAL NOT NULL, decided_at REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS share_events (share_id TEXT NOT NULL, ts REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_share_events ON share_events(share_id, ts);
CREATE INDEX IF NOT EXISTS idx_share_queue ON share_queue(share_id, status);
CREATE TABLE IF NOT EXISTS share_chat (
  id INTEGER PRIMARY KEY AUTOINCREMENT, share_id TEXT NOT NULL, sender TEXT NOT NULL,
  text TEXT NOT NULL, img TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_share_chat ON share_chat(share_id, id);
CREATE TABLE IF NOT EXISTS share_bridge_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, share_id TEXT NOT NULL, ts REAL NOT NULL, op TEXT NOT NULL, target TEXT NOT NULL, ok INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_share_bridge_log ON share_bridge_log(share_id, id);
"""


class BridgeConflict(ValueError):
    """这个会话已有一条开启了「连接访客电脑」的分享，不能再建别的分享。"""


def main_root():
    return Path(str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0])


def db_path():
    env = os.environ.get("TOWER_SHARE_DB")
    if env:
        return Path(env)
    return main_root() / ".local" / "shared-sessions.sqlite3"


def _migrate(con):
    """旧库兼容：缺列补上；已下线的 sandbox 策略统一迁为 approve，避免 UI 与投递行为不一致。"""
    cols = {r[1] for r in con.execute("PRAGMA table_info(shares)")}
    for name, ddl in (("sandboxed", "INTEGER NOT NULL DEFAULT 0"), ("bridge", "INTEGER NOT NULL DEFAULT 0"), ("device_hash", "TEXT NOT NULL DEFAULT ''"), ("token_enc", "TEXT NOT NULL DEFAULT ''"), ("access", "TEXT NOT NULL DEFAULT 'full'"), ("origin_pane", "TEXT NOT NULL DEFAULT ''"), ("style", "TEXT NOT NULL DEFAULT ''"), ("past", "TEXT NOT NULL DEFAULT ''"), ("swap", "TEXT NOT NULL DEFAULT ''"), ("swap_note", "INTEGER NOT NULL DEFAULT 0")):
        if name not in cols:
            con.execute(f"ALTER TABLE shares ADD COLUMN {name} {ddl}")
    if "auto" not in {r[1] for r in con.execute("PRAGMA table_info(share_queue)")}:
        con.execute("ALTER TABLE share_queue ADD COLUMN auto INTEGER NOT NULL DEFAULT 0")
    if "img" not in {r[1] for r in con.execute("PRAGMA table_info(share_chat)")}:
        con.execute("ALTER TABLE share_chat ADD COLUMN img TEXT NOT NULL DEFAULT ''")
    con.execute("UPDATE shares SET exec_policy='approve' WHERE exec_policy='sandbox'")


@contextlib.contextmanager
def _tx():
    """串行化的短事务；成功提交，异常回滚。"""
    with _mu:
        p = db_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(p, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            con.executescript(SCHEMA)
            _migrate(con)
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()


def hash_token(token):
    return hashlib.sha256((token or "").encode()).hexdigest()


def _row(r):
    return dict(r) if r is not None else None


def create_share(pane_id, session_identity, title, mode, exec_policy, *, show_tools=False, mask_sensitive=True,
                 expires_hours=24, sandboxed=False, access="full", origin_pane="", style="", now=None):
    """-> (share 字典, 明文 token)；明文 token 只在这里返回一次，库里只有 sha256。"""
    if mode not in MODES or exec_policy not in POLICIES or access not in ACCESS:
        raise ValueError("mode / exec_policy / access 取值无效")
    show_tools = _styled({"style": style, "show_tools": show_tools})["show_tools"]
    now = time.time() if now is None else now
    from . import link_vault
    token, sid = secrets.token_urlsafe(32), secrets.token_hex(6)
    enc = link_vault.seal(sid, token)
    exp = now + float(expires_hours) * 3600 if expires_hours else 0
    with _tx() as con:
        if any(r["bridge"] for r in _active_rows(con, session_identity, now)):
            raise BridgeConflict("这个会话正在开放「连接访客电脑」，先关掉它或撤销那条分享，才能再建新链接")
        con.execute("INSERT INTO shares (id, token_hash, pane_id, session_identity, title, mode, exec_policy, show_tools,"
                    " mask_sensitive, max_turns, rate_limit, expires_at, created_at, sandboxed, token_enc, access, origin_pane, style)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (sid, hash_token(token), pane_id, session_identity, title, mode, exec_policy, int(bool(show_tools)),
                     int(bool(mask_sensitive)), 0, 0, exp, now, int(bool(sandboxed)), enc, access, origin_pane, style))
        return _row(con.execute("SELECT * FROM shares WHERE id=?", (sid,)).fetchone()), token


def _styled(fields):
    """风格和「显示工具」永远一致：给了风格就由它定；只改「显示工具」时清掉风格，按它折算。"""
    style = fields.get("style")
    if style and style not in guest_status.STYLES:
        raise ValueError("style 取值无效")
    if style:
        return {**fields, "show_tools": style == "dev"}
    return {**fields, "style": ""} if "show_tools" in fields else fields


def _active_rows(con, identity, now):
    return con.execute("SELECT * FROM shares WHERE session_identity=? AND revoked=0 AND (expires_at=0 OR expires_at>?)", (identity, now)).fetchall()


def is_active(share, now=None):
    now = time.time() if now is None else now
    return bool(share) and not share["revoked"] and not (share["expires_at"] and share["expires_at"] <= now)


def get_by_token(token, now=None, *, active_only=True):
    """按明文 token 查；默认撤销/过期返回 None。"""
    with _tx() as con:
        share = _row(con.execute("SELECT * FROM shares WHERE token_hash=?", (hash_token(token),)).fetchone())
    return share if share and (not active_only or is_active(share, now)) else None


def get_by_id(share_id):
    with _tx() as con:
        return _row(con.execute("SELECT * FROM shares WHERE id=?", (share_id,)).fetchone())


def list_for_pane(pane_id, now=None):
    """该 pane 下未撤销的分享（含从它单开出去的沙箱会话分享；含已过期的，标 expired 供前端展示）；不含 token。"""
    now = time.time() if now is None else now
    with _tx() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM shares WHERE (pane_id=? OR origin_pane=?) AND revoked=0 ORDER BY created_at DESC", (pane_id, pane_id))]
    for r in rows:
        r.pop("token_hash", None)
        r["token"] = link_token(r)
        r["device_bound"] = bool(r.pop("device_hash", ""))
        r["expired"] = bool(r["expires_at"] and r["expires_at"] <= now)
    return rows


def link_token(row):
    """主人端：解出这条分享的明文 token（旧分享没存、密钥丢失返回 None），并从 row 里去掉密文。"""
    from . import link_vault
    return link_vault.unseal(row["id"], row.pop("token_enc", "") or "")


def update_share(share_id, **fields):
    """只改白名单字段；返回更新后的行，不存在返回 None。"""
    bad = set(fields) - UPDATABLE
    if bad:
        raise ValueError(f"不可修改的字段: {sorted(bad)}")
    if fields.get("mode", "readonly") not in MODES or fields.get("exec_policy", "sandbox") not in POLICIES or fields.get("access", "full") not in ACCESS:
        raise ValueError("mode / exec_policy 取值无效")
    fields = _styled(fields)
    sets = ", ".join(f"{k}=?" for k in fields)
    with _tx() as con:
        if fields.get("mode") == "readonly":  # 改成只读等于收回「连接访客电脑」，改回来也要主人重新打开
            sets += ", bridge=0"
        if fields:
            con.execute(f"UPDATE shares SET {sets} WHERE id=?", (*[int(v) if isinstance(v, bool) else v for v in fields.values()], share_id))
        return _row(con.execute("SELECT * FROM shares WHERE id=?", (share_id,)).fetchone())


def renew(share_id, hours, now=None):
    """期限从现在起重新算（0=永不过期），链接不变；已过期的也能救回。撤销了的、会话已关的单开沙箱返回 None。"""
    now = time.time() if now is None else now
    with _tx() as con:
        row = _row(con.execute("SELECT * FROM shares WHERE id=?", (share_id,)).fetchone())
        if not row or row["revoked"] or (not is_active(row, now) and row["access"] == "session"):
            return None
        if not is_active(row, now) and any(r["bridge"] for r in _active_rows(con, row["session_identity"], now)):
            raise BridgeConflict("这个会话正在另一条分享里开放「连接访客电脑」，先关掉它，才能重新启用这条")
        # 救回来的不自动恢复「连接访客电脑」，要主人重新开
        con.execute("UPDATE shares SET expires_at=?, bridge=? WHERE id=?", (now + float(hours) * 3600 if hours else 0, row["bridge"] if is_active(row, now) else 0, share_id))
        return _row(con.execute("SELECT * FROM shares WHERE id=?", (share_id,)).fetchone())


def revoke_share(share_id):
    """撤销并把待审批消息一并拒绝；返回是否命中。"""
    with _tx() as con:
        n = con.execute("UPDATE shares SET revoked=1 WHERE id=?", (share_id,)).rowcount
        con.execute("UPDATE share_queue SET status='rejected', decided_at=? WHERE share_id=? AND status='pending'", (time.time(), share_id))
    return bool(n)


def touch(share_id, now=None):
    with _tx() as con:
        con.execute("UPDATE shares SET last_seen_at=? WHERE id=?", (time.time() if now is None else now, share_id))


def bind_identity(share_id, identity):
    """沙箱会话刚建时 sid 还没出来（identity 形如 'claude:'）；sid 出现后一次性补上，已绑定的不会被改。"""
    with _tx() as con:
        return bool(con.execute("UPDATE shares SET session_identity=? WHERE id=? AND session_identity LIKE '%:'",
                                (identity, share_id)).rowcount)


def enqueue_message(share_id, text, now=None, auto=0):
    """approve 模式：入待审批队列，返回队列行（含固定的 send_id，同一条重复同意不会重复投递）。
    该分享 pending 已达 MAX_PENDING 时不入队，返回 None（检查与插入同在一个事务里，并发不超卖）。"""
    qid, send_id = secrets.token_hex(6), "sh" + secrets.token_hex(10)
    with _tx() as con:
        if con.execute("SELECT COUNT(*) FROM share_queue WHERE share_id=? AND status='pending'", (share_id,)).fetchone()[0] >= MAX_PENDING:
            return None
        con.execute("INSERT INTO share_queue (id, share_id, text, status, send_id, created_at, auto) VALUES (?,?,?,?,?,?,?)",
                    (qid, share_id, text, "pending", send_id, time.time() if now is None else now, int(auto)))
        return _row(con.execute("SELECT * FROM share_queue WHERE id=?", (qid,)).fetchone())


def list_queue(*, share_id=None, pane_id=None, status="pending"):
    sql, args = "SELECT q.* FROM share_queue q JOIN shares s ON s.id=q.share_id WHERE q.status=?", [status]
    for col, val in (("q.share_id", share_id), ("s.pane_id", pane_id)):
        if val:
            sql, args = sql + f" AND {col}=?", args + [val]
    with _tx() as con:
        return [dict(r) for r in con.execute(sql + " ORDER BY q.created_at", args)]


def get_queue(queue_id):
    with _tx() as con:
        return _row(con.execute("SELECT * FROM share_queue WHERE id=?", (queue_id,)).fetchone())


def decide_queue(queue_id, status, now=None, send_id=None):
    """pending -> approved/rejected，只转一次；返回转移后的行，已决定过/不存在返回 None。
    send_id 给了就必须还是这个号：别人刚投过一次又放回来的（号已换或已锁），拿着旧号的不算数。"""
    if status not in ("approved", "rejected"):
        raise ValueError("status 只能是 approved / rejected")
    with _tx() as con:
        n = con.execute("UPDATE share_queue SET status=?, decided_at=? WHERE id=? AND status='pending' AND send_id=COALESCE(?, send_id)",
                        (status, time.time() if now is None else now, queue_id, send_id)).rowcount
        return _row(con.execute("SELECT * FROM share_queue WHERE id=?", (queue_id,)).fetchone()) if n else None


def count_pending(share_id):
    with _tx() as con:
        return con.execute("SELECT COUNT(*) FROM share_queue WHERE share_id=? AND status='pending'", (share_id,)).fetchone()[0]


def reopen_queue(queue_id, lock=False):
    """同意后投递失败：放回待审批，并换新 send_id（旧号会被回执层当重复请求拦掉）。
    lock=可能已经送到：send_id 置空，之后只能拒绝、不能再投；记在库里，看板重启也认。"""
    with _tx() as con:
        con.execute("UPDATE share_queue SET status='pending', decided_at=0, send_id=? WHERE id=? AND status='approved'",
                    ("" if lock else "sh" + secrets.token_hex(10), queue_id))


GUEST_PREFIX = "[外部访客] "


def guest_prefix(share):
    share = share or {}
    return f"[外部访客·沙箱 {share.get('id', '')}] " if share.get("access", "full") != "full" else GUEST_PREFIX
CHAT_SENDERS = ("owner", "guest")
CHAT_MAX_LEN = 2000
CHAT_IMG_MAX = 10 << 20
_IMG_NAME_RE = re.compile(r"^[0-9a-f]{24}\.(png|jpg|webp|gif)$")
_IMG_MAGIC = ((b"\x89PNG\r\n\x1a\n", "png", "image/png"), (b"\xff\xd8\xff", "jpg", "image/jpeg"),
              (b"GIF87a", "gif", "image/gif"), (b"GIF89a", "gif", "image/gif"))
_IMG_MIME = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}


def _chat_media_dir(share_id):
    return db_path().parent / "share-chat-media" / share_id


def _detect_img(data):
    if not isinstance(data, (bytes, bytearray)) or not (1 <= len(data) <= CHAT_IMG_MAX):
        return None
    for magic, ext, _ in _IMG_MAGIC:
        if data.startswith(magic):
            return ext
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def save_chat_img(share_id, data):
    """校验图片魔数与大小并落盘到按 share_id 隔离的目录 -> 文件名，非法返回 None。"""
    ext = _detect_img(data)
    if not ext or not re.fullmatch(r"[0-9a-f]{12}", share_id or ""):
        return None
    name = f"{secrets.token_hex(12)}.{ext}"
    d = _chat_media_dir(share_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return name


def read_chat_img(share_id, name):
    """按 share_id + 严格文件名白名单读私聊图片 -> (bytes, mime) 或 None。"""
    m = _IMG_NAME_RE.fullmatch(name or "")
    if not m or not re.fullmatch(r"[0-9a-f]{12}", share_id or ""):
        return None
    p = _chat_media_dir(share_id) / name
    try:
        return p.read_bytes(), _IMG_MIME[m[1]]
    except OSError:
        return None


def add_chat(share_id, sender, text="", img="", now=None):
    """写入一条管理员↔访客私聊消息（文字/图片至少一项）；不碰 Agent，不消耗额度。"""
    if sender not in CHAT_SENDERS:
        raise ValueError("sender 只能是 owner / guest")
    clean = (text or "").strip() if isinstance(text, str) else ""
    img = img if isinstance(img, str) and _IMG_NAME_RE.fullmatch(img) else ""
    if not clean and not img:
        raise ValueError("消息不能为空")
    if len(clean) > CHAT_MAX_LEN:
        raise ValueError(f"消息需 1-{CHAT_MAX_LEN} 字")
    ts = time.time() if now is None else now
    with _tx() as con:
        cur = con.execute("INSERT INTO share_chat (share_id, sender, text, img, created_at) VALUES (?,?,?,?,?)",
                          (share_id, sender, clean, img, ts))
        return _row(con.execute("SELECT * FROM share_chat WHERE id=?", (cur.lastrowid,)).fetchone())


def list_chat(share_id, after_id=0, limit=100):
    """返回某分享的私聊消息（按 id 升序）；after_id>0 只取增量，否则取最近 limit 条。"""
    after_id = max(0, int(after_id or 0))
    limit = max(1, min(200, int(limit or 100)))
    with _tx() as con:
        if after_id:
            rows = con.execute("SELECT * FROM share_chat WHERE share_id=? AND id>? ORDER BY id ASC LIMIT ?",
                               (share_id, after_id, limit)).fetchall()
            return [dict(r) for r in rows]
        rows = con.execute("SELECT * FROM share_chat WHERE share_id=? ORDER BY id DESC LIMIT ?",
                           (share_id, limit)).fetchall()
        return [dict(r) for r in reversed(rows)]


def chat_last_ids(share_ids):
    """批量查多个 share_id 的最新私聊消息 id -> {share_id: max_id}。"""
    ids = [s for s in share_ids if isinstance(s, str) and s]
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    with _tx() as con:
        return {r[0]: r[1] for r in con.execute(f"SELECT share_id, MAX(id) FROM share_chat WHERE share_id IN ({marks}) GROUP BY share_id", ids)}


def active_shared_panes(now=None):
    """返回当前有活跃分享链接的 pane_id 集合；库文件不存在直接回空集（只读零建库）。"""
    p = db_path()
    if not p.is_file():
        return set()
    ts = time.time() if now is None else now
    try:
        con = sqlite3.connect(p, timeout=2.0)
        try:
            return {r[0] for r in con.execute("SELECT DISTINCT pane_id FROM shares WHERE revoked=0 AND (expires_at=0 OR expires_at>?)", (ts,))}
        finally:
            con.close()
    except sqlite3.Error:
        fail_log.note()
        return set()


def pane_identity(pane):
    """分享绑定的会话身份：agent:sid；pane 不在或还没 sid 时 sid 段为空。"""
    pane = pane or {}
    return f"{pane.get('agent') or ''}:{pane.get('sid') or ''}"
