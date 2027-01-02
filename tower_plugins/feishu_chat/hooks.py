"""飞书消息插件给核心（如语音前台）提供的只读查询与受控发送口子。"""
from tower_plugins.feishu_chat import desktop_reader, sender, service


def dock_unread():
    return desktop_reader.dock_unread()


def overview(limit=8):
    return service.overview(limit=limit)


def search_messages(query, limit=6):
    return service.search_messages(query, limit=limit)


def chat_messages(query, limit=6):
    return service.chat_messages(query, limit=limit)


def format_spoken(result):
    return service.format_spoken(result)


def prepare_send(target, text, identity='user'):
    return sender.prepare_send(target, text, identity=identity)


def execute_send(target_kind, target_id, text, idempotency_key, identity='user', confirmed=False):
    return sender.execute_send(
        target_kind=target_kind,
        target_id=target_id,
        text=text,
        idempotency_key=idempotency_key,
        identity=identity,
        confirmed=confirmed,
    )
