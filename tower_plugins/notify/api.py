"""通知插件启停：启动或停止 Bark/桌面轮询线程与手动 --push 线程。"""
from tower_plugins.notify import mirror_bark, mirror_push


def start():
    mirror_bark.start()


def stop():
    mirror_bark.stop()
    mirror_push.stop()
