"""启动机器人、给在线的机器人换工具：每次由用户选工具、模型、档位、目录，起会话走核心现成流程。"""
import json
import re
import threading
import uuid

import tower_app.features.web.chat.mirror_sessions as mirror_sessions
from tower_app.features.sessions.launch import mirror_new_session as new_session, tool_args
from tower_app.features.web.core import mirror_plugins as plugins, session_meta
from tower_app.features.sessions import session_live
from . import memo, snapshot, store

_LOCK = threading.Lock()
_PANE = re.compile(r"^w[A-Za-z0-9]+:p[A-Za-z0-9]+$")


class Refused(Exception):
    """条件不满足，文字直接给用户看。"""

    def __init__(self, text, status=409):
        super().__init__(text)
        self.status = status


def options():
    code, body = new_session.options()
    data = json.loads(body)
    if code != 200:
        raise Refused(data.get("error") or "读不到可用的工具", code)
    return {
        "tools": [{"key": t["key"], "name": t["name"], "note": t.get("note") or "", "models": tool_args.models(t["key"])} for t in data["tools"]],
        "places": [{"workspace": p["workspace"], "cwd": p["cwd"], "label": p["label"]} for p in data["locations"]],
        "last": store.last_launches(),
    }


def _args(tool, model, effort):
    try:
        return tool_args.args(tool, model, effort)
    except ValueError as error:
        raise Refused(str(error), 400) from error


def _prompt(bot, old=None):
    lines = [f"你是常驻机器人「{bot['name']}」。"]
    if bot.get("role"):
        lines.append(f"职责：{bot['role']}。")
    if rules := memo.rules_text(bot["id"]):
        lines.append(rules)
    if old:
        lines.append(f"你接替的是窗口 {old['pane']} 里的 {old['agent']} 会话。先运行 `herdr pane read {old['pane']} --source recent --lines 200` "
                     "看最近聊到哪，用三句话说清进展，再等我安排。只看，不要动那个旧窗口。")
    else:
        lines.append("先用一句话报到，然后等我安排，不要自行开工。")
    return "\n".join(lines)


def _bot(bot_id):
    groups = mirror_sessions.sessions(force=True)  # 动手前要看这一刻的忙闲，不用两秒内的旧快照
    if groups is not None:
        mirror_sessions._enrich(groups)
    data = snapshot.snapshot(groups) if groups is not None else None
    if data is None:
        raise Refused("会话服务暂不可用", 503)
    bot = next((b for b in data["bots"] if b["id"] == bot_id), None)
    if not bot:
        raise Refused("没有这个机器人", 404)
    return bot


def _owned(bot):
    """这个窗口归别的插件管（如管家的专用会话）：换了会断掉它的绑定。认不清也当有主。"""
    sid = str((session_live.pane_agent(bot["pane"]) or {}).get("session") or "")
    got = plugins.ask("handover.claim", bot["pane"], sid, bot["agent"], default={}, off=True)
    return not isinstance(got, dict) or bool(got.get("owner"))


def _check(bot, tool, swap, seen_pane, daily):
    if bot["name"] in snapshot.SELF_RUN:
        raise Refused(snapshot.SELF_RUN[bot["name"]])
    if bot["name"] in daily and (swap or tool != "claude"):
        raise Refused("它每天早上自动交接重启，那套流程只认 Claude，不能用别的工具")
    if not swap:
        panes = new_session._run("pane", "list").get("panes") or []
        if bot["pane"] or any(p.get("agent") and str(p.get("label") or "").strip() == bot["name"] for p in panes if isinstance(p, dict)):
            raise Refused("它已经启动了，刷新一下就能看到")
        return
    if not bot["pane"] or not _PANE.match(bot["pane"]) or bot["pane"] != seen_pane:
        raise Refused("它的窗口刚变过，请刷新后重试")
    if bot["boss"]:
        raise Refused("总管手上有台账和任务线，不能直接换工具，请让它走交接")
    if bot["state"] == "sleeping":
        raise Refused("先唤醒再换工具")
    if bot["state"] == "running":
        raise Refused("它正在干活，等这一轮结束或先停止再换")
    if bot["agent"] == tool:
        raise Refused("已经是这个工具了；只换模型或档位，用输入框下面的菜单")
    if _owned(bot):
        raise Refused("它绑在管家页面上，请到管家页面里换")


def _label(pane, name):
    new_session._run("pane", "rename", pane, name)


def _rename_pane(pane, name, hub=None):
    """窗口、独占的标签页、会话显示名一起改；窗口本身没改成就抛错。"""
    _label(pane, name)
    info = new_session._run("pane", "get", pane).get("pane") or {}
    tab = info.get("tab_id")
    siblings = [p for p in new_session._run("pane", "list").get("panes") or [] if p.get("tab_id") == tab]
    if tab and len(siblings) == 1:
        new_session._run("tab", "rename", tab, name)
    session_meta.update(pane, name=name, group=hub)


def rename(pane, old, new, hub):
    """给在线的机器人改名；中途失败把窗口名改回去，再抛 Refused。"""
    run_id = uuid.uuid4().hex[:8]
    try:
        _rename_pane(pane, new, hub)
    except (OSError, RuntimeError, ValueError) as error:
        store.log_event(run_id, "rename", f"pane={pane} {type(error).__name__}:{str(error)[:120]}", ok=False)
        try:
            _rename_pane(pane, old, hub)
        except (OSError, RuntimeError, ValueError) as again:
            store.log_event(run_id, "rename-back", f"pane={pane} {type(again).__name__}:{str(again)[:120]}", ok=False)
        raise Refused("它的窗口没能改名，这次没有改动，请重试", 502) from None
    store.log_event(run_id, "rename", f"pane={pane}")


def _retire(bot, run_id):
    """旧窗口改名留着，内容都在；不关，用户自己决定。-> 没改成时的说明。"""
    pane, name = bot["pane"], f"#old {bot['name']}（{bot['agent']}）"
    try:
        _rename_pane(pane, name, bot["hub"])
    except (OSError, RuntimeError, ValueError) as error:
        store.log_event(run_id, "retire", f"pane={pane} {type(error).__name__}:{str(error)[:120]}", ok=False)
        return "旧窗口没能全部改名，可能和新的重名，请手动改一下"
    store.log_event(run_id, "retire", f"pane={pane}")
    return ""


def start(body):
    """-> 给页面的结果；条件不满足抛 Refused。"""
    text = {k: str(body.get(k) or "").strip() for k in ("id", "tool", "model", "effort", "workspace", "cwd", "pane")}
    swap = body.get("swap") is True
    if not _LOCK.acquire(blocking=False):
        raise Refused("正在启动另一个机器人，请稍候")
    run_id = uuid.uuid4().hex[:8]
    try:
        return _start(text, swap, run_id)
    except Refused as error:
        store.log_event(run_id, "launch", f"id={text['id']} refused:{error}", ok=False)
        raise
    except (OSError, RuntimeError) as error:
        store.log_event(run_id, "launch", f"id={text['id']} {type(error).__name__}:{str(error)[:120]}", ok=False)
        raise Refused(str(error)[:200] or "启动失败", 502) from None
    finally:
        _LOCK.release()


def _start(text, swap, run_id):
    tool = text["tool"]
    if tool not in {t["key"] for t in new_session.tools()}:
        raise Refused("请选择工具", 400)
    args = _args(tool, text["model"], text["effort"])
    bot = _bot(text["id"])
    daily = plugins.ask("resident.daily_names", default={}, safe=True) or {}
    _check(bot, tool, swap, text["pane"], daily)
    store.log_event(run_id, "launch", f"id={bot['id']} tool={tool} model={text['model']} effort={text['effort']} swap={swap} begin")
    code, raw = new_session.create({"runtime": tool, "workspace": text["workspace"], "cwd": text["cwd"], "name": bot["name"],
                                    "prompt": _prompt(bot, bot if swap else None)}, args, fresh=True)
    made = json.loads(raw)
    if code != 201 or not made.get("pane"):
        raise Refused(made.get("error") or "启动失败", code if code >= 400 else 502)
    note = ""
    try:
        _label(made["pane"], bot["name"])
    except RuntimeError as error:
        store.log_event(run_id, "label", f"pane={made['pane']} {error}", ok=False)
        note = "新窗口没能改名，可能还显示没启动"
    if bot["name"] in daily:  # 每日重启按这个标识找窗口
        try:
            new_session._run("agent", "rename", made["pane"], daily[bot["name"]])
        except RuntimeError as error:
            store.log_event(run_id, "agent-name", f"pane={made['pane']} {error}", ok=False)
            note = "每日重启的标识没挂上，明早不会自动重启它"
    if swap:
        note = _retire(bot, run_id) or note
    store.remember_launch(bot["id"], {k: text[k] for k in ("tool", "model", "effort", "workspace", "cwd")})
    snapshot.invalidate_cache()
    store.log_event(run_id, "launch", f"id={bot['id']} pane={made['pane']} done")
    return {"ok": True, "pane": made["pane"], "note": note}
