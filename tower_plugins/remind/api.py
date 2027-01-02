"""提醒插件启停：启动或停止后台到点检测线程。"""
from tower_plugins.remind import mirror_remind


def start():
    mirror_remind.start()


def stop():
    mirror_remind.stop()
