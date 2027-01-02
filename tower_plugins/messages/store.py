"""跨客户端消息与身份持久化；每次操作独立事务，允许多个 MCP 进程共用。"""
import logging
import os
import sqlite3
import subprocess
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path


def database_path():
    override = os.environ.get("TOWER_AGENT_MESSAGES_DB")
    if override:
        return Path(override).expanduser()
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=root,
                            capture_output=True, text=True, timeout=5)
    if result.returncode == 0:
        common = Path(result.stdout.strip())
        root = (root / common).resolve().parent
    return root / ".local" / "agent-messages.sqlite3"


def blank_copy(source, target):
    """照现有的库建一份只有表、没有数据的：换新自检拿它试，旧库升级会不会出错才看得出来。"""
    if not Path(source).exists():
        return
    with closing(sqlite3.connect(Path(source).absolute().as_uri() + "?mode=ro", uri=True, timeout=20)) as old, \
            closing(sqlite3.connect(target)) as new:
        for (sql,) in old.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall():
            new.execute(sql)


log = logging.getLogger(__name__)

DIRECT_KEY_TTL = 24 * 3600


def _now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else database_path()
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS agents (
                    session_id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    display_name TEXT NOT NULL, runtime TEXT NOT NULL,
                    pane TEXT NOT NULL, registered INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY, sender TEXT NOT NULL REFERENCES agents(session_id),
                    recipient TEXT NOT NULL REFERENCES agents(session_id), text TEXT NOT NULL,
                    thread_id TEXT NOT NULL, reply_to TEXT, idempotency_key TEXT NOT NULL,
                    delivery TEXT NOT NULL DEFAULT 'queued', detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL, read_at TEXT, ack_at TEXT,
                    UNIQUE(sender, idempotency_key));
                CREATE INDEX IF NOT EXISTS messages_recipient ON messages(recipient, created_at);
                CREATE TABLE IF NOT EXISTS agent_parents (
                    child_session TEXT PRIMARY KEY, parent_session TEXT NOT NULL,
                    source TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS agent_pane_parents (
                    child_pane TEXT PRIMARY KEY, parent_session TEXT NOT NULL,
                    child_anchor TEXT NOT NULL, parent_anchor TEXT NOT NULL,
                    registered_by TEXT NOT NULL, updated_at TEXT NOT NULL,
                    invalid_reason TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS direct_keys (
                    sender TEXT NOT NULL, key TEXT NOT NULL, message_id TEXT NOT NULL,
                    created_at REAL NOT NULL, recipient TEXT NOT NULL, text_sha TEXT NOT NULL,
                    PRIMARY KEY(sender, key));
            """)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def direct_key(self, sender, key):
        """直发幂等：查该 sender 的该幂等键；没记录（或已过期）返回 None。只读，不写库。"""
        with self._db() as db:
            row = db.execute("SELECT * FROM direct_keys WHERE sender=? AND key=?",
                             (sender, key)).fetchone()
        if not row or row["created_at"] < time.time() - DIRECT_KEY_TTL:
            return None
        return dict(row)

    def record_direct(self, sender, key, message_id, recipient, text_sha):
        """只在明确送到后写，返回该键真正生效的 message_id。

        INSERT OR IGNORE：两个进程同键并发时先写的赢，后来者拿到先写的 id，不能覆盖。
        过期行在写路径清掉，读路径不拿写锁。
        """
        with self._db() as db:
            db.execute("DELETE FROM direct_keys WHERE created_at<?", (time.time() - DIRECT_KEY_TTL,))
            db.execute("INSERT OR IGNORE INTO direct_keys"
                       "(sender,key,message_id,created_at,recipient,text_sha) VALUES(?,?,?,?,?,?)",
                       (sender, key, message_id, time.time(), recipient, text_sha))
            row = db.execute("SELECT message_id FROM direct_keys WHERE sender=? AND key=?",
                             (sender, key)).fetchone()
        return row["message_id"] if row else message_id

    def sync_agents(self, rows):
        rows = list(rows)
        with self._db() as db:
            have = {r["session_id"]: (r["display_name"], r["runtime"], r["pane"]) for r in db.execute(
                "SELECT session_id,display_name,runtime,pane FROM agents")}
            rows = [r for r in rows if not self._runtime_flipped(r, have.get(r["session_id"]))]
            if all(have.get(r["session_id"]) == (r["name"], r["runtime"], r.get("pane", "")) for r in rows):
                return  # 每次工具调用都会同步，没变化就不取写锁
            db.execute("BEGIN IMMEDIATE")
            for row in rows:
                old = db.execute("SELECT runtime FROM agents WHERE session_id=?",
                                 (row["session_id"],)).fetchone()
                if old and self._runtime_flipped(row, (None, old["runtime"], None)):
                    continue  # 事务外读到之后被别的进程抢先登记成别的客户端
                db.execute("""INSERT INTO agents(session_id,name,display_name,runtime,pane)
                    VALUES(?,?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET
                    name=CASE WHEN agents.registered THEN agents.name ELSE excluded.name END,
                    display_name=excluded.display_name,runtime=excluded.runtime,pane=excluded.pane""",
                           (row["session_id"], row["name"], row["name"], row["runtime"], row.get("pane", "")))

    @staticmethod
    def _runtime_flipped(row, have):
        """已登记 session 的客户端类型变了：保持旧身份、跳过该行并告警，不拖累其余会话。"""
        if have and have[1] != row["runtime"]:
            log.warning("session %s 的客户端类型由 %s 变为 %s，保持旧身份、跳过本次同步",
                        row["session_id"], have[1], row["runtime"])
            return True
        return False

    def register(self, session_id, name, live=None):
        """别名只与在线会话（live 给出时）的名字冲突；离线旧身份不占名。任何 sid 都不能当别名。"""
        live = None if live is None else list(live)
        scope = "" if live is None else " AND session_id IN (%s)" % ",".join("?" * len(live))
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            conflicts = db.execute(f"""SELECT session_id FROM agents WHERE session_id<>? AND
                (session_id=? OR ((name=? OR display_name=?){scope}))""",
                                   (session_id, name, name, name, *(live or []))).fetchone()
            if conflicts:
                raise ValueError("名称已被其他会话使用，请使用唯一别名")
            if db.execute("UPDATE agents SET name=?,registered=1 WHERE session_id=?",
                          (name, session_id)).rowcount != 1:
                raise ValueError("未知会话身份")
        return self.agent(session_id)

    def agents(self):
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM agents ORDER BY session_id")]

    def agent(self, session_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM agents WHERE session_id=?", (session_id,)).fetchone()
            return dict(row) if row else None

    def create_message(self, sender, recipient, text, key, reply_to=None, thread_id=None):
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM messages WHERE sender=? AND idempotency_key=?",
                             (sender, key)).fetchone()
            if row:
                if (row["recipient"], row["text"], row["reply_to"]) != (recipient, text, reply_to):
                    raise ValueError("幂等键已用于不同消息内容、收件人或回复关联")
                return dict(row), False
            mid = uuid.uuid4().hex
            db.execute("""INSERT INTO messages
                (id,sender,recipient,text,thread_id,reply_to,idempotency_key,created_at)
                VALUES(?,?,?,?,?,?,?,?)""",
                       (mid, sender, recipient, text, thread_id or mid, reply_to, key, _now()))
            return dict(db.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone()), True

    def message(self, message_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
            if not row:
                raise ValueError("找不到该消息")
            return dict(row)

    def claim_delivery(self, message_id):
        with self._db() as db:
            return db.execute("""UPDATE messages SET delivery='unknown',
                detail='投递尝试已开始；确认前视为未知，勿自动重发' WHERE id=? AND delivery='queued'""",
                              (message_id,)).rowcount == 1

    def set_delivery(self, message_id, status, detail=""):
        if status not in {"queued", "submitted", "unknown", "failed"}:
            raise ValueError("未知投递状态")
        with self._db() as db:
            db.execute("UPDATE messages SET delivery=?,detail=? WHERE id=?", (status, detail, message_id))
        return self.message(message_id)

    def resolve_delivery(self, message_id, sender, status):
        """发件方人工核对卡在 unknown 的消息；已有结论的不再改。"""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT sender,delivery FROM messages WHERE id=?", (message_id,)).fetchone()
            if not row:
                raise ValueError("找不到该消息")
            if row["sender"] != sender:
                raise PermissionError("只有发件方可以核对投递结果")
            if row["delivery"] != "unknown":
                raise ValueError("只有 unknown 的消息需要核对，当前是 %s" % row["delivery"])
            db.execute("UPDATE messages SET delivery=?,detail=? WHERE id=?",
                       (status, "发件方人工核对：" + status, message_id))
        return self.message(message_id)

    def inbox(self, session_id, limit, mark_read, unread_only=True, include_delivered=True):
        """read_at = 收件人经 get_inbox 取走或 ACK 的时间，不是“对方已读”。
        已成功注入终端（delivery='submitted'）的消息不经收件箱也会被看到，故 read_at 常为空；
        include_delivered=False 时未读查询跳过这类消息，历史查询（unread_only=False）始终全返回。"""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            unread = " AND read_at IS NULL" if unread_only else ""
            if unread_only and not include_delivered:
                unread += " AND delivery<>'submitted'"
            order = "ASC" if unread_only else "DESC"
            rows = db.execute("SELECT * FROM messages WHERE recipient=?" + unread +
                              f" ORDER BY created_at {order},id {order} LIMIT ?",
                              (session_id, limit)).fetchall()
            if mark_read:
                stamp = _now()
                db.executemany("UPDATE messages SET read_at=COALESCE(read_at,?) WHERE id=? AND recipient=?",
                               [(stamp, row["id"], session_id) for row in rows])
                return [dict(db.execute("SELECT * FROM messages WHERE id=?", (row["id"],)).fetchone())
                        for row in rows]
            return [dict(r) for r in rows]

    def acknowledge(self, message_id, session_id):
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT recipient FROM messages WHERE id=?", (message_id,)).fetchone()
            if not row:
                raise ValueError("找不到该消息")
            if row["recipient"] != session_id:
                raise PermissionError("只有收件人可以确认消息")
            stamp = _now()
            db.execute("""UPDATE messages SET read_at=COALESCE(read_at,?),
                ack_at=COALESCE(ack_at,?) WHERE id=?""", (stamp, stamp, message_id))
        return self.message(message_id)

    def clear_parent(self, child):
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            return db.execute("DELETE FROM agent_parents WHERE child_session=?", (child,)).rowcount

    def parent_of(self, child):
        with self._db() as db:
            row = db.execute("SELECT * FROM agent_parents WHERE child_session=?", (child,)).fetchone()
            return dict(row) if row else None

    def parents(self):
        with self._db() as db:
            return [dict(r) for r in db.execute(
                "SELECT * FROM agent_parents ORDER BY child_session")]

    def replace_parent_if_free(self, child, parent, live=frozenset(), panes=None):
        """唯一的父子写入口。BEGIN IMMEDIATE 内重读全图 + 校验 + 写，冲突抛 ValueError；
        live 是当前发现到的 session 集合：旧父已不在其中时允许直接替换（离线旧关系失效）。
        自环、成环、未 clear 就换父都在这里统一拒绝，没有绕过校验的公开写方法。"""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = {r["child_session"]: r["parent_session"] for r in db.execute(
                "SELECT child_session,parent_session FROM agent_parents")}
            if parent == child:
                raise ValueError("不能把自己登记为自己的父")
            current = rows.get(child)
            if current == parent:
                pass
            elif current and current in live:
                raise ValueError("已登记父会话 %s；换父请先 clear_parent" % current)
            node, seen = parent, {child}
            while node in rows:
                node = rows[node]
                if node in seen or len(seen) > 64:
                    raise ValueError("父子关系会形成环")  # 沿父链回到 child 本身也算环
                seen.add(node)
            if panes is not None:
                from tower_plugins.messages.pane_parent_store import check_sid_edge
                check_sid_edge(db, child, parent, panes)
            db.execute("""INSERT INTO agent_parents(child_session,parent_session,source,updated_at)
                VALUES(?,?,?,?) ON CONFLICT(child_session) DO UPDATE SET
                parent_session=excluded.parent_session,source=excluded.source,updated_at=excluded.updated_at""",
                       (child, parent, "explicit", _now()))
            return dict(db.execute("SELECT * FROM agent_parents WHERE child_session=?", (child,)).fetchone())

    def pane_parents(self):
        from tower_plugins.messages.pane_parent_store import read
        return read(self)

    def invalidate_pane_parents(self, peers):
        from tower_plugins.messages.pane_parent_store import invalidate
        invalidate(self, peers)
