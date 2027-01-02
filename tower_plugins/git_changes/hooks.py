"""代码改动插件给核心提供的口子（对应 plugin.json 的 provides）。"""
import json
import os
from urllib.parse import parse_qs, urlsplit

from tower_app.features.web.core.mirror_csp import CSP_BOARD, TEXT
from tower_plugins.git_changes import (
    mirror_git,
    mirror_git_changes_api as gitchg_api,
    mirror_git_history_api as gitlog_api,
    mirror_git_pick,
    mirror_git_resolve,
    mirror_ui_git,
    mirror_ui_git_panel,
    workspace_turn_hooks,
)

COL = "max(16px,calc(50% - 380px))"

_BRIDGE_JS = r"""
Object.defineProperty(RAIL_EXT,"ime",{get:function(){return TG.ime},set:function(v){TG.ime=!!v},configurable:true});
Object.defineProperty(RAIL_EXT,"work",{get:function(){return TG.work},set:function(v){TG.work=v},configurable:true});
RAIL_EXT.renderWork=tgWorkRender;
RAIL_EXT.reset=tgReset;
RAIL_EXT.load=loadGit;
RAIL_EXT.wake=tgWake;
RAIL_EXT.showFiles=showFiles;
RAIL_EXT.onFeed=gchg;
RAIL_EXT.railHtml=tgRailHtml;
RAIL_EXT.railSum=tgSum;
RAIL_EXT.railCount=function(){try{var d=tgData();if(!d||tgNotRepo(d))return 0;return tgRows("staged").length+tgRows("unstaged").length+tgRows("untracked").length}catch(e){return 0}};
"""


def chat_css():
    return mirror_ui_git_panel.PANEL_CSS + mirror_ui_git.CSS.replace("__COL__", COL)


def chat_js():
    return mirror_ui_git_panel.PANEL_JS + mirror_ui_git.JS + _BRIDGE_JS


def badge_html(git):
    return mirror_ui_git.badge(git)


def session_badge(pane, path, rows=None):
    if not mirror_git_resolve.is_git_agent(pane):
        return None
    r = mirror_git_resolve.resolve(pane, None, rows)
    return mirror_git_resolve.badge(pane, mirror_git.info(path, r.get("cwd") or ""), rows, r=r)


def info(path, cwd=None):
    return mirror_git.info(path) if cwd is None else mirror_git.info(path, cwd)


def session_info(pane, path):
    return mirror_git.info(path) if mirror_git_resolve.is_git_agent(pane) else None


def warm(pane, path):
    if path and mirror_git_resolve.is_git_agent(pane):
        session_badge(pane, path)


def get_route(handler, path, pane_fn):
    """处理 /s/<pane>/gitchanges... 和 /s/<pane>/gitlog...；命中并回复返回 True。"""
    m = gitchg_api.match(path)
    if m:
        pid, kind, target = m
        if target:
            sig = (parse_qs(urlsplit(handler.path).query).get("sig") or [""])[0]
            target = (target[0], sig or None)
        ok = pane_fn(pid)
        code, body, ctype, headers = gitchg_api.get(
            pid if ok else "", kind, target,
            wt=gitchg_api.wt_param(handler.path.partition("?")[2]),
        )
        handler.reply(code, body, ctype, extra=list((headers or {}).items()), csp=CSP_BOARD)
        return True
    m = gitlog_api.match(handler.path)
    if m:
        handler.reply(*gitlog_api.get(*m, query=handler.path.partition("?")[2]), csp=CSP_BOARD)
        return True
    return False


def post_route(handler, pid, act, pane):
    """处理 POST /s/<pane>/gitwt；命中并回复返回 True。"""
    if act != "gitwt":
        return False
    d = handler._json(8192)
    if not (isinstance(d, dict) and set(d) == {"wt"} and isinstance(d["wt"], str)):
        handler.reply(400, "bad request", TEXT)
        return True
    if not pane or not gitchg_api.save_pick(pid, d["wt"]):
        handler.reply(409, json.dumps({"error": "不是这个仓库的 worktree", "worktree": {}}), "application/json")
        return True
    payload = dict(gitchg_api.worktree(pid))
    payload["saved"] = mirror_git_pick.get(pane.get("sid") or "")
    handler.reply(200, json.dumps(payload), "application/json")
    return True


def session_worktree(pane):
    """供 /open-worktree 解析会话归属的工作目录 -> ('ok', cwd) 或 ('err', (code, msg))。"""
    picked = mirror_git_resolve.picked(pane)
    resolved = mirror_git_resolve.resolve(pane)
    if picked and (resolved.get("source") != "pick" or os.path.realpath(picked) != resolved.get("selected")):
        return "err", (409, "这个会话选择的工作目录已失效，请重新选择 worktree")
    if resolved.get("status") != "recognized":
        return "err", (409, "这个会话的工作目录尚未确定，请先选择 worktree")
    return "ok", resolved.get("cwd")


def turn_workspace_changes(pane, ms):
    """读取本会话各轮次落盘的工作区变化 -> {气泡序号: [diff, ...]}。"""
    keys = {i: workspace_turn_hooks.reply_key(m[3], m[2]) for i, m in enumerate(ms)
            if m[0] == "ai" and m[2] and m[3]}
    if not keys:
        return {}
    saved = workspace_turn_hooks.for_session(pane.get("sid"), list(keys.values()))
    if not saved:
        return {}
    return {i: saved[k] for i, k in keys.items() if k in saved}
