"""Windows 分担测试给核心与机器状态页提供的口子。"""
from tower_plugins.remote_test import win_lane as _win_lane


def enabled():
    return True


def offload(argv, hub, urgent, log):
    return _win_lane.offload(argv, hub=hub, urgent=urgent, log=log)


def offload_view():
    from tower_plugins.remote_test import offload as _offload  # 要看板的搜索路径，tower-test 进程里没有
    return _offload.view()


def offload_action(action, body, run_id, log):
    from tower_plugins.remote_test import offload as _offload, windows_close as _windows_close
    if action in ("offload_on", "offload_off"):
        return _offload.switch(run_id, action == "offload_on", log)
    if action == "offload_limit":
        return _offload.limit(run_id, body.get("limit"), log)
    if action == "win_close":
        return _windows_close.close(run_id, body.get("app"), body.get("force") is True, log)
    return None
