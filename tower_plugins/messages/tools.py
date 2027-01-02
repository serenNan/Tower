"""按职责装配 MCP 工具；真实 caller 继续绑定在 service 中，不开放替身身份参数。"""

# Claude Code 默认把 MCP 工具放进延迟加载池；带上这个 meta 就常驻，不用先 ToolSearch。
ALWAYS_LOAD = {"anthropic/alwaysLoad": True}


def identity_tools(server, service):
    @server.tool(meta=ALWAYS_LOAD)
    def list_agents(include_offline: bool = False) -> list[dict]:
        """列出精确身份、别名、客户端与在线状态；发现失败时不注销身份。
        默认只列在线；要找离线会话（如给离线会话留言）传 include_offline=true。"""
        return service.list_agents(include_offline=include_offline)

    @server.tool()
    def register_agent(name: str) -> dict:
        """为本进程绑定的真实会话登记唯一别名；不能注册或冒充别的会话。"""
        return service.register_agent(name)

    @server.tool()
    def set_parent(parent: str) -> dict:
        """把本会话登记到某个已发现会话下；child 固定为本进程绑定的会话，不能替别人登记。"""
        return service.set_parent(parent)

    @server.tool()
    def clear_parent() -> bool:
        """删除本会话的显式父子登记，父关系回落到自动检测。"""
        return service.clear_parent()

    @server.tool()
    def get_parent() -> dict | None:
        """返回本会话当前的显式父登记，没有则返回空。"""
        return service.get_parent()


def delivery_tools(server, service):
    @server.tool(meta=ALWAYS_LOAD)
    def send_message(to: str, text: str, idempotency_key: str) -> dict:
        """按完整 session id 或唯一精确别名发送，直接把信封打进对方终端。
        默认直发：不入库、无回执，对方离线即丢；同一 sender + 同一幂等键 24 小时内只真发一次
        （同内容不重发，detail="直发（幂等命中，未重发）"；内容或收件人变了报冲突）。
        delivery：submitted=命令已打进对方终端（不等于已读）；failed=确定没送到，detail 里有原因。
        返回字段沿用旧形状，但 id 是生成的 uuid（幂等命中时沿用首次那条），之后不能用 reply_message 回复它。"""
        return service.send_message(to, text, idempotency_key)

    @server.tool()
    def resolve_delivery(message_id: str, status: str) -> dict:
        """仅发件方：核对过对方终端后，把 unknown 的消息标成 submitted 或 failed（标 failed 后可重发）。
        直发消息不入库，没有 message_id 可查。"""
        return service.resolve_delivery(message_id, status)

    @server.tool()
    def reply_message(message_id: str, text: str, idempotency_key: str) -> dict:
        """仅对消息库里的旧消息有效：仅原收件人可回复原发送人，沿用线程。
        直发的消息没有 message_id，请改用 `msg.py say <对方 pane> "<正文>"` 回复。"""
        return service.reply_message(message_id, text, idempotency_key)

    @server.tool()
    def get_inbox(limit: int = 50, mark_read: bool = True, unread_only: bool = True,
                  include_delivered: bool = False) -> list[dict]:
        """默认取本会话未读、且未成功注入终端的消息并记已读（read_at=经收件箱取走的时间）；
        include_delivered=true 连已注入终端的一起取，unread_only=false 查全部历史，mark_read=false 不消费。"""
        return service.get_inbox(limit=limit, mark_read=mark_read, unread_only=unread_only,
                                 include_delivered=include_delivered)

    @server.tool(meta=ALWAYS_LOAD)
    def acknowledge_message(message_id: str) -> dict:
        """仅本会话收到的消息可记 ACK（确认收件），不表示业务处理完成。
        直发消息不入库，没有 message_id 可查。"""
        return service.acknowledge_message(message_id)

    @server.tool()
    def get_message_status(message_id: str) -> dict:
        """仅消息参与者可查看；投递、read_at、ack_at 分开返回。
        直发消息不入库，没有 message_id 可查。"""
        return service.get_message_status(message_id)



def pane_tools(server, service):
    @server.tool()
    def list_panes() -> list[dict]:
        """列必要 pane 身份/状态锚点，包含 SID 未就绪项；不返回 transcript 原文。"""
        return service.list_panes()

    @server.tool(meta=ALWAYS_LOAD)
    def set_pane_parent(child_pane: str, parent: str | None = None) -> dict:
        """父本人或显式祖先登记子 pane；parent 是完整 SID，默认本调用身份。"""
        return service.set_pane_parent(child_pane, parent)

    @server.tool()
    def get_pane_parent(child_pane: str) -> dict | None:
        """仅有权限的真实 caller 可读该 pane 的显式登记与失效原因。"""
        return service.get_pane_parent(child_pane)

    @server.tool()
    def clear_pane_parent(child_pane: str) -> bool:
        """有权限的真实 caller 清除 pane 登记，清除后才允许重新登记。"""
        return service.clear_pane_parent(child_pane)

