"""飞书消息查询与受控发送：官方 lark-cli 优先，未登录时只读自动回退桌面无障碍；发送强制二次确认。"""
from .cli_client import FeishuError, auth_status
from .sender import execute_send, prepare_send, resolve_target
from .service import chat_messages, format_spoken, overview, search_messages, status

__all__ = [
    'FeishuError', 'auth_status', 'status', 'overview', 'chat_messages',
    'search_messages', 'format_spoken', 'resolve_target', 'prepare_send', 'execute_send',
]
