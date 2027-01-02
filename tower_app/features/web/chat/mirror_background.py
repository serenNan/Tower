"""长命令转后台与底栏后台任务计数：终端读屏和转后台由接入插件提供，其余按后台任务账本算。"""
import tower_app.features.sessions.ai as ai
import tower_app.features.web.home.line_bg as line_bg


def footer(pane):
    """输入框下面那行「N 个后台命令」：接入插件提供了 bg_footer 就问它，否则按后台任务映射表算。"""
    if not pane:
        return None
    if ai.can(pane, "bg_footer"):
        return ai.call(pane, "bg_footer", pane)
    if ai.fact(pane, "BG_FOREGROUND", False) and pane.get("status") == "在跑":
        return None  # 稍长的命令都先转后台再等，回合里算它前台
    n = line_bg.pending(pane)
    shells = (n.get("shells") or 0) - (n.get("monitors") or 0)  # 定时提醒另有一栏
    return {"shells": shells, "agents": n.get("agents") or 0} if shells > 0 else None


def state(pane):
    if not pane or not ai.can(pane, "bg_state"):
        return None
    return ai.call(pane, "bg_state", pane)


def background(pane):
    if not pane:
        return 404, "找不到这个会话"
    if not ai.can(pane, "bg_run"):
        return 403, ai.no_stop(pane) if ai.lost(pane) else "这个工具不支持从网页转后台"
    return ai.call(pane, "bg_run", pane)
