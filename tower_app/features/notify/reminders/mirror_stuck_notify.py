"""卡住状态由 mirror_summary / mirror_stuck 检测，并由看板标红；不通知总管。"""


def start():
    """兼容镜像服务的启动入口，不启动通知线程或轮询。"""
