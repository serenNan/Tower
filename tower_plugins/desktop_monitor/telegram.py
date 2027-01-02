"""Telegram 发送适配器；消息只在请求体中短暂存在。"""
from tower_app.features.web.core import mirror_plugins


def sender(chat_id, thread_id=None):
    if not chat_id:
        raise ValueError("telegram_chat is required")

    def send(event):
        lines = [f"{event.app}: {event.conversation}"]
        if event.sender:
            lines.append(event.sender)
        lines.append(event.preview)
        params = {"chat_id": chat_id, "text": "\n".join(lines)}
        if thread_id is not None:
            params["message_thread_id"] = thread_id
        mirror_plugins.ask("telegram.api", "sendMessage", params)

    return send
