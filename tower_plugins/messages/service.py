"""身份绑定的跨客户端收发；提交、读取和 ACK 是不同事实。

send_message 默认直发（打一条命令进对方终端，不进 messages 表、离线即丢）；
同一 sender + 幂等键 24 小时内只真发一次（落盘 direct_keys 表）。
环境变量 TOWER_MSG_LEGACY=1 时回退整条旧路径（入库 + 投递桥 + 状态机）。
"""
import hashlib
import logging
import os
import time
import uuid
from datetime import datetime, timezone

from tower_plugins.messages.say import deliver, envelope
from tower_app.features.web.core import fail_log
from tower_app.mcp_identity import RUNTIMES
SNAPSHOT_TTL = 5
DUP_SESSION = "同一 session 对应多个会话，拒绝歧义路由"

log = logging.getLogger(__name__)


UNBOUND_HELP = ("本 MCP 进程还没绑定会话身份：{reason}。原因：宿主启动 MCP 时没传会话 id，"
                "且按 HERDR_PANE_ID 也没找到唯一已发现会话（新会话 sid 常在首轮后才出现）。"
                "怎么办：稍等片刻再调一次；仍不行就在 MCP 配置里加 --session <sid> 或环境变量 "
                "TOWER_AGENT_SESSION，OpenCode 可用 opencode -s <sid> 启动。")


class MessageService:
    def __init__(self, session_id, store, transport, resolver=None):
        """session_id 可为空：此时每次工具调用前用 resolver 解析；解析来的身份掉线后会重新解析。"""
        self._session_id = session_id
        self._resolver = None if session_id is not None else resolver  # 显式给的身份永不改绑
        self._live = None
        self._dup_names = frozenset()
        self._dup_sids = frozenset()  # 当前快照里对应多个 pane 的 session：不进 live，只在调用者/收件人是它时才报错
        self._dup_logged = frozenset()
        self.store = store
        self.transport = transport

    @property
    def session_id(self):
        if self._session_id is None and self._resolver is not None:
            try:
                self._session_id = self._resolver()
            except ValueError as error:
                raise PermissionError(UNBOUND_HELP.format(reason=error)) from error
        return self._session_id

    @property
    def declared(self):
        """启动时显式给的会话号；靠 pane 认出来的返回 None。"""
        return self._session_id if self._resolver is None else None

    def _rebind(self, live):
        """会话 /resume 后 id 会变：解析来的身份不在线时重新解析一次，解析不出就保持原样。"""
        if self._resolver is None or self._session_id is None or self._session_id in live:
            return
        try:
            self._session_id = self._resolver()
        except ValueError:
            pass

    def _snapshot(self, required=True):
        """required=False 是只读工具：几秒内刚发现过、且本会话在其中，就复用，不再起发现子进程。"""
        if (not required and self._live and time.monotonic() - self._live[0] < SNAPSHOT_TTL
                and self._session_id in self._live[1]):
            return self._live[1]
        rows = self.transport.snapshot()
        if rows is None:
            if required:
                raise ValueError("会话发现不可用；没有注销持久身份，请稍后再试")
            return None
        self._pane_snapshot = [r for r in rows if r.get("runtime") in RUNTIMES]
        pane_ids = [r.get("pane") for r in self._pane_snapshot if r.get("pane")]
        # pane 重复只让 pane 类工具拒绝（见 agent_pane_parents.unique_panes），收发照常。
        self._pane_duplicated = len(pane_ids) != len(set(pane_ids))
        seen, panes_of = {}, {}
        for row in rows:
            if row.get("session_id") and row.get("runtime") in RUNTIMES:
                seen[row["session_id"]] = {**row, "name": row.get("name") or row["session_id"]}
                panes_of.setdefault(row["session_id"], []).append(row.get("pane"))
        self._dup_sids = frozenset(s for s, ps in panes_of.items() if len(ps) > 1)
        self._dup_names = frozenset(r["name"] for r in rows if r.get("session_id") in self._dup_sids and r.get("name"))
        if self._dup_sids != self._dup_logged:  # 集合变了才写，不在每次调用里刷屏
            for sid in sorted(self._dup_sids - self._dup_logged):
                log.warning("session %s 同时出现在多个 pane %s，已从路由里剔除（只影响它自己）", sid, panes_of[sid])
            self._dup_logged = self._dup_sids
        live = {s: r for s, r in seen.items() if s not in self._dup_sids}
        self.store.sync_agents(live.values())
        if not self._pane_duplicated:
            self.store.invalidate_pane_parents(self._pane_snapshot)
        self._live = (time.monotonic(), live)
        self._rebind(live)
        return live

    def _caller(self, live=None, require_live=False):
        if require_live and self.session_id in self._dup_sids:
            raise ValueError(DUP_SESSION)
        caller = self.store.agent(self.session_id)
        if caller is None or (require_live and self.session_id not in (live or {})):
            raise PermissionError("调用身份尚未由当前会话发现验证")
        return caller

    def _resolve(self, target, live):
        """完整 sid 直达；按名字时在线会话优先，只有在线也重名（或全离线且重名）才算歧义。"""
        if not isinstance(target, str) or not target.strip():
            raise ValueError("收件人不能为空")
        if target in self._dup_sids:  # 重复 session 没进 live 也没同步进库，按完整 id 直接拒
            raise ValueError(DUP_SESSION)
        by_id = self.store.agent(target)
        if by_id:
            return self._not_dup(by_id)
        matches = [a for a in self.store.agents() if target in (a["name"], a["display_name"])]
        online = [a for a in matches if a["session_id"] in live]
        matches = online or matches
        if not matches and target in self._dup_names:
            raise ValueError(DUP_SESSION)
        if len(matches) != 1:
            raise ValueError("收件人不存在或名称不唯一（%s）；请用完整 session id"
                             % ("在线同名" if len(online) > 1 else "无在线匹配"))
        return self._not_dup(matches[0])

    def _not_dup(self, agent):
        if agent["session_id"] in self._dup_sids:
            raise ValueError(DUP_SESSION)
        return agent

    def list_agents(self, include_offline=False):
        """默认只列在线会话；include_offline=True 时连离线登记一起列。"""
        if not isinstance(include_offline, bool):
            raise ValueError("include_offline 须为布尔值")
        live = self._snapshot()
        self._caller(live, require_live=True)
        parents = {r["child_session"]: r["parent_session"] for r in self.store.parents()}
        return [{**a, "online": a["session_id"] in live, "parent": parents.get(a["session_id"]),
                 "status": live.get(a["session_id"], {}).get("status", "offline")}
                for a in self.store.agents()
                if include_offline or a["session_id"] in live]

    def register_agent(self, name):
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise ValueError("别名须为 1 到 120 字")
        if any(ord(c) < 32 for c in name):
            raise ValueError("别名不能包含控制字符")
        if name.lstrip().startswith(("!", "/")):
            raise ValueError("别名不能以 ! 或 / 开头（信封以别名开头，会被投递桥当命令前缀拒掉）")
        live = self._snapshot()
        self._caller(live, require_live=True)
        return self.store.register(self.session_id, name.strip(), live.keys())

    @staticmethod
    def _short_sid(session_id):
        """信封只放后 8 位，够区分同名会话又不占太多字符。"""
        return str(session_id)[-8:]

    @classmethod
    def _envelope(cls, message_id, sender, text):
        name = sender["name"]
        return (f"{name}（{sender['runtime']} …{cls._short_sid(sender['session_id'])}）发来消息：\n"
                f"{text}\n"
                f"— 回复用 reply_message(message_id=\"{message_id}\")；"
                f"不用回复就 acknowledge_message 确认收到")

    def _send_legacy(self, to, text, key, reply_to=None, thread_id=None):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("消息不能为空")
        if not isinstance(key, str) or not key.strip() or len(key) > 200:
            raise ValueError("须提供 1 到 200 字的幂等键")
        live = self._snapshot()
        sender = self._caller(live, require_live=True)
        recipient = self._resolve(to, live)
        if sender["runtime"] == recipient["runtime"] == "claude":
            raise ValueError("Claude 会话之间请用原生 SendMessage")
        if len(self._envelope("0" * 32, sender, text)) > 4000:
            raise ValueError("消息连同投递标记超过 4000 字")
        message, created = self.store.create_message(
            self.session_id, recipient["session_id"], text, key, reply_to, thread_id)
        if not created or recipient["session_id"] not in live:
            return message
        if self.store.claim_delivery(message["id"]):
            try:
                result = self.transport.deliver(live[recipient["session_id"]],
                                                self._envelope(message["id"], sender, text))
                status = result.get("status", "unknown")
                if status not in {"queued", "submitted", "unknown", "failed"}:
                    status = "unknown"
                detail = str(result.get("detail", ""))[:1000]
            except Exception:
                fail_log.note()
                status, detail = "unknown", "投递异常，无法确认是否提交；请勿自动重发"
            self.store.set_delivery(message["id"], status, detail)
        return self.store.message(message["id"])

    def _direct_key(self, key):
        """查直发幂等记录；查不了只记日志（宁可重发，也别丢消息）。"""
        try:
            return self.store.direct_key(self.session_id, key)
        except Exception as error:
            log.warning("直发幂等查询失败：%s", error)
            return None

    def _record_direct(self, key, message_id, recipient, digest):
        """写下幂等记录并返回该键生效的 id；写不进（库锁等）就用本次 id，不影响发送结果。"""
        try:
            return self.store.record_direct(self.session_id, key, message_id, recipient, digest)
        except Exception as error:
            log.warning("直发幂等记录失败：%s", error)
            return message_id

    def _send_direct(self, to, text, key, reply_to=None, thread_id=None):
        """直发：只把信封打进对方终端，返回字段保持旧形状供 auto_notify 等调用方使用。

        同 sender 同幂等键 24 小时内只真发一次（落盘 direct_keys，不进 messages 表）：
        同内容回首次那条的形状且不重发，内容/收件人变了报冲突；只在确定送到后才记下。
        """
        if not isinstance(text, str) or not text.strip():
            raise ValueError("消息不能为空")
        if not isinstance(key, str) or not key.strip() or len(key) > 200:
            raise ValueError("须提供 1 到 200 字的幂等键")
        live = self._snapshot()
        sender = self._caller(live, require_live=True)
        recipient = self._resolve(to, live)
        if sender["runtime"] == recipient["runtime"] == "claude":
            raise ValueError("Claude 会话之间请用原生 SendMessage")
        if len(envelope(sender["name"], text, sender.get("pane", ""))) > 4000:
            raise ValueError("消息连同投递标记超过 4000 字")
        digest = hashlib.sha256(f"{recipient['session_id']}\0{text}".encode("utf-8")).hexdigest()
        previous = self._direct_key(key)
        if previous is not None:
            if previous["recipient"] != recipient["session_id"] or previous["text_sha"] != digest:
                raise ValueError("幂等键已用于不同收件人或不同内容")
            return {"id": previous["message_id"], "sender": sender["session_id"],
                    "recipient": recipient["session_id"], "text": text,
                    "thread_id": previous["message_id"], "reply_to": reply_to,
                    "idempotency_key": key, "delivery": "submitted",
                    "detail": "直发（幂等命中，未重发）",
                    "created_at": datetime.fromtimestamp(previous["created_at"], timezone.utc).isoformat(),
                    "read_at": None, "ack_at": None}
        message_id = uuid.uuid4().hex
        pane = (recipient.get("pane") or "").strip()
        if not pane:  # 收件人没有 pane 就没地方投：按 failed 返回，不进 deliver（它会抛）
            ok, error = False, "收件人没有可用 pane（可能已离线）"
        else:
            ok, error = deliver(pane, sender.get("pane", ""), sender["name"], text)
        if ok:
            message_id = self._record_direct(key, message_id, recipient["session_id"], digest)
        return {"id": message_id, "sender": sender["session_id"],
                "recipient": recipient["session_id"], "text": text,
                "thread_id": message_id, "reply_to": reply_to, "idempotency_key": key,
                "delivery": "submitted" if ok else "failed",
                "detail": "直发" if ok else str(error).splitlines()[0][:1000],
                "created_at": datetime.now(timezone.utc).isoformat(),
                "read_at": None, "ack_at": None}

    def send_message(self, to, text, idempotency_key):
        """默认直发；TOWER_MSG_LEGACY=1 回退旧路径（开关每次调用现读，便于会话内切换）。"""
        if os.environ.get("TOWER_MSG_LEGACY") == "1":
            return self._send_legacy(to, text, idempotency_key)
        return self._send_direct(to, text, idempotency_key)

    def reply_message(self, message_id, text, idempotency_key):
        """只回库里的旧消息；直发消息没有 message_id，只能按 pane 发。"""
        try:
            original = self.get_message_status(message_id)
        except ValueError as error:
            raise ValueError(f"直发消息无 message_id，请用 `msg.py say <对方 pane> \"<正文>\"` 回复"
                             f"（{error}）") from error
        if original["recipient"] != self.session_id:
            raise PermissionError("只有原收件人可以回复该消息")
        reply = self._send_legacy(original["sender"], text, idempotency_key,
                                  original["id"], original["thread_id"])
        self.store.acknowledge(original["id"], self.session_id)  # 回复即确认收到
        return reply

    def resolve_delivery(self, message_id, status):
        """发件方核对过终端后，把卡在 unknown 的消息标成 submitted 或 failed。"""
        if status not in {"submitted", "failed"}:
            raise ValueError("status 只能是 submitted 或 failed")
        self._snapshot(required=False)
        self._caller()
        return self.store.resolve_delivery(message_id, self.session_id, status)

    def get_inbox(self, limit=50, mark_read=True, unread_only=True, include_delivered=False):
        """默认只取未读且未成功注入终端（delivery≠submitted）的消息；已注入的内容对方已在终端看到。"""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("limit 须为 1 到 200 的整数")
        if not all(isinstance(v, bool) for v in (mark_read, unread_only, include_delivered)):
            raise ValueError("mark_read、unread_only 和 include_delivered 须为布尔值")
        self._snapshot(required=False)
        self._caller()
        return self.store.inbox(self.session_id, limit, mark_read, unread_only, include_delivered)

    def acknowledge_message(self, message_id):
        self._snapshot(required=False)
        self._caller()
        return self.store.acknowledge(message_id, self.session_id)

    def set_parent(self, parent):
        """把本会话登记到某个已发现会话下；child 固定为自己，不能替别人登记。"""
        if not isinstance(parent, str) or not parent.strip():
            raise ValueError("父会话不能为空")
        live = self._snapshot()
        self._caller(live, require_live=True)
        from tower_plugins.messages.pane_parents import unique_panes
        panes = unique_panes(self)
        if self.session_id not in live:
            raise ValueError("本会话不在当前发现结果中，不能登记父子关系")
        if parent == self.session_id:
            raise ValueError("不能把自己登记为自己的父")
        if parent not in live:
            raise ValueError("父会话不在当前发现结果中")
        return self.store.replace_parent_if_free(self.session_id, parent, live.keys(), panes)

    def clear_parent(self):
        """删除显式登记，父关系回落到自动检测。"""
        self._snapshot(required=False)
        self._caller()
        return self.store.clear_parent(self.session_id) > 0

    def get_parent(self):
        self._snapshot(required=False)
        self._caller()
        row = self.store.parent_of(self.session_id)
        return dict(row) if row else None

    def get_message_status(self, message_id):
        self._snapshot(required=False)
        self._caller()
        message = self.store.message(message_id)
        if self.session_id not in (message["sender"], message["recipient"]):
            raise PermissionError("只有消息参与者可以查看该消息")
        return message

    def list_panes(self):
        from tower_plugins.messages.pane_parents import list_panes
        return list_panes(self)

    def set_pane_parent(self, child_pane, parent=None):
        from tower_plugins.messages.pane_parents import set_parent
        return set_parent(self, child_pane, parent)

    def get_pane_parent(self, child_pane):
        from tower_plugins.messages.pane_parents import get_parent
        return get_parent(self, child_pane)

    def clear_pane_parent(self, child_pane):
        from tower_plugins.messages.pane_parents import clear_parent
        return clear_parent(self, child_pane)
