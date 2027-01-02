"""休眠资格判定：黑名单、运行中/等确认、后台任务/子执行者、未发草稿、前台查看、停放中一律不睡。"""
import time

from tower_app.features.sessions import session_ready
from tower_plugins.sleep import sleep_store as store

SUPPORTED_RUNTIMES = frozenset({"claude", "codex", "agy", "pi"})
WOKE_REST = 600  # 刚叫醒的十分钟内不自动睡
IDLE_DISPLAY = frozenset({"空闲", "做完", "idle", "done"})


def _has_draft(pane):
    agent = pane.get("agent")
    pid = pane.get("id") or pane.get("pane_id")
    if not pid or agent not in ("claude", "codex"):
        return False
    import tower_app.features.web.core.mirror_approve as appr
    screen = appr.read_screen(pid, cached=True)
    if not screen:
        return False
    from tower_app.features.sessions import ai
    read = ai.fact(agent, "input_text")
    return bool((read(screen) or "").strip()) if read else True  # 接入插件没开就看不出有没有草稿：当有，不睡


def _has_background(pane):
    import tower_app.features.web.chat.mirror_background as bg
    import tower_app.features.web.home.line_bg as line_bg
    counts = bg.footer(pane)
    if counts and counts.get("shells"):
        return True
    pending = line_bg.pending(pane) or {}
    shells = (pending.get("shells") or 0) - (pending.get("monitors") or 0)
    if shells > 0 or (pending.get("agents") or 0) > 0:
        return True
    # Claude Code 底栏「← N agents」是历史子代理切换提示，不代表仍在跑；真在跑由 line_bg.pending 与 _has_active_children 把关
    if (pane.get("agent") or "").strip() == "claude":
        return False
    return bool(counts and counts.get("agents"))


def _has_active_children(pane, all_panes):
    pid = pane.get("id") or pane.get("pane_id")
    if not pid:
        return False
    subs = pane.get("builtin_subs") or ()
    if any(isinstance(s, dict) and s.get("status") not in IDLE_DISPLAY and s.get("status") != store.SLEEP_STATUS for s in subs):
        return True
    for other in all_panes or ():
        if other.get("owner") == pid and other.get("id") != pid:
            if other.get("status") not in IDLE_DISPLAY and other.get("status") != store.SLEEP_STATUS:
                return True
    return False


def _is_parking(pane):
    pid = pane.get("id") or pane.get("pane_id")
    if not pid:
        return False
    from tower_app.features.web.core import mirror_plugins
    # 停放关着也要问：在途作业还在跑；读不出来照抛，宁可不睡也不误睡
    rows = mirror_plugins.ask("session.parked_status", pid, default=(), off=True) or []
    done = {"done", "closed", "deleted", "failed", "cancelled", "parked", "restored"}
    return any(isinstance(r, dict) and r.get("origin_pane") == pid and r.get("status") not in done for r in rows)


def _is_waiting_ask(pane):
    import tower_app.features.web.core.mirror_approve as appr
    return bool(appr.waiting_ask(pane))


def can_sleep(pane, *, now=None, last_active=None, viewed_panes=(), all_panes=(), cfg=None, manual=False, ignore_viewed=False):
    """判定单条会话当前能否休眠（或弹出建议休眠） -> (ok, reason)。"""
    cfg = store.get_config() if cfg is None else cfg
    if not isinstance(pane, dict):
        return False, "会话信息无效"
    pid = pane.get("id") or pane.get("pane_id") or ""
    if not pid:
        return False, "缺少窗格编号"
    if store.load_snapshot(pid):
        return False, "会话已在休眠中"
    if not manual and not cfg.get("enabled", True):
        return False, "闲置休眠建议已关闭"
    if not manual and store.is_blacklisted(pane, cfg):
        return False, "在免休眠黑名单中"
    if not manual and session_ready.woke_within(pid, WOKE_REST):
        return False, "刚叫醒，先不睡"
    agent = (pane.get("agent") or "").strip()
    if agent not in SUPPORTED_RUNTIMES:
        return False, f"暂不支持 {agent or '未知'} 运行时无损休眠"
    if not (pane.get("sid") or "").strip():
        return False, "会话号未就绪，暂不能无损恢复"
    status = pane.get("status") or ""
    if status not in IDLE_DISPLAY:
        return False, f"当前状态为「{status or '运行中'}」，不能休眠"
    if not manual and not ignore_viewed and pid in set(viewed_panes or ()):
        return False, "正在查看此会话，暂不自动休眠"
    if _is_parking(pane):
        return False, "会话正在停放流程中"
    if _is_waiting_ask(pane):
        return False, "会话正在等待审批或回答"
    if _has_background(pane):
        return False, "有后台命令或子任务在运行"
    if _has_active_children(pane, all_panes):
        return False, "有活跃子执行者在运行"
    if _has_draft(pane):
        return False, "输入框里有未发出的文字"
    if not manual:
        cur = time.time() if now is None else float(now)
        threshold = int(cfg.get("idle_minutes", store.DEFAULT_IDLE_MINUTES)) * 60
        ref = last_active if last_active is not None else cur
        if cur - float(ref) < threshold:
            return False, "尚未达到闲置时长"
    return True, ""


def can_suggest(pane, *, now=None, last_active=None, all_panes=(), cfg=None):
    """判定单条会话是否应弹出「建议休眠」按钮（正在查看的闲置会话也允许提示）。"""
    return can_sleep(
        pane, now=now, last_active=last_active,
        all_panes=all_panes, cfg=cfg, manual=False, ignore_viewed=True,
    )
