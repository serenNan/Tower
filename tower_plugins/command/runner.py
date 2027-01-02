"""runner.py — 后台把排队的指令发出去、盯着回报。
先落盘「正在发」再动手，所以两个进程不会重发，中途断了也只会变成「结果不明」。同一会话逐条来：上一条有了回报才发下一条。"""
import hashlib
import threading
import time

import tower_app.features.sessions.session_gate as session_gate
import tower_app.features.web.chat.mirror_send_receipts as receipt
import tower_app.features.web.chat.mirror_sessions as sessions
from tower_app.features.web.core import background, fail_log, mirror_preview
from tower_app.features.web.core.mirror_mask import mask
from tower_plugins.command import roster, store
from tower_plugins.hub_answer import questions

GAP, GONE, QUIET, CALM = 3, 60, 600, 2  # 秒：每轮间隔、会话消失多久算关了、多久没动静要说一声；CALM 是连着几轮停着才算说完
FULL = 4000
EARLY = "\n\n（这条是你提问之前就排好的，不是对你刚才那个问题的回答。）"
UNSURE = "结果没确认，可能已经送到，请到原会话看一下，别直接重发"
_turn, _guard = threading.Lock(), threading.Lock()
_stop = None


def sha(text):
    return hashlib.sha1((text or "").encode()).hexdigest()[:12] if text else ""


def watch(data, key, pane, before):
    data["watch"] = [w for w in data["watch"] if w["key"] != key]
    data["watch"].append({"id": f"{key[:12]}-{time.time_ns()}", "key": key, "name": mask(str(pane.get("name") or pane["id"])),
                          "at": time.time(), "before": before, "calm": 0, "asked": False})


def _ready(data, item, panes, now):
    """这一条现在能不能发；顺手记下会话不见了多久。"""
    if item["state"] != "queued":
        return False
    pane = panes.get(item["key"])
    if not pane:
        item.setdefault("gone", now)
        if now - item["gone"] > GONE:
            item.update(state="failed", why="这个会话关掉了或换了新的")
            store.mark(data, item, "failed")
        return False
    item.pop("gone", None)
    first = next(i for i in data["queue"] if i["key"] == item["key"])
    if pane["status"] == roster.BLOCKED:
        return False
    if item["now"]:
        return True
    return first is item and pane["status"] != roster.BUSY and not any(w["key"] == item["key"] for w in data["watch"])


def _pick(panes):
    now = time.time()
    with store.edit() as data:
        store.settle(data, now)
        for item in data["queue"]:
            if _ready(data, item, panes, now):
                item.update(state="sending", since=now, tries=item["tries"] + 1)
                item.pop("why", None)
                store.mark(data, item, "sending")
                return dict(item)
    return None


def _deliver(item, pane):
    """-> (状态码, 说明)。"""
    if mirror_preview.active() and not mirror_preview.send_live():  # 预览演练：流程照走，不写终端
        return 202, ""
    if pane.get("sleeping"):  # 发送入口也会叫醒，但叫不醒时它只说「结果没确认」；这里先叫，没叫醒就是确定没发
        ok, why, _ = session_gate.ensure_awake(pane["id"])
        if not ok:
            return 409, mask(why)
    asked = roster.asked(pane)
    text = item["text"] + (EARLY if asked and asked != item["asked"] else "")  # 用户排这条时还没见过这个问题
    code, why, _ = receipt.dispatch(sessions, pane, text, f"cmd-{item['id']}-{item['tries']}", item["key"])
    return code, why


def _send(item, pane):
    code, why, before = 500, "", ""
    try:
        before = sha(questions.last_reply(pane))
        code, why = _deliver(item, pane)
    except Exception:  # noqa: BLE001 说不准送没送到：记成结果不明，不重发
        fail_log.note()
    with store.edit() as data:
        kept = store.find(data["queue"], item["id"])
        if code in (200, 202):
            data["queue"] = [i for i in data["queue"] if i["id"] != item["id"]]
            watch(data, item["key"], pane, before)
            store.mark(data, item, "sent")
        elif kept:
            kept.update(state="failed" if code < 500 else "unknown", why=why if code < 500 else UNSURE)
            store.mark(data, item, kept["state"])
    store.log(item["id"], "sent", pane=pane["id"], code=code, tries=item["tries"], jump=item["now"])


def _report(data, one, kind, text="", full=""):
    store.add(data, "report", kind=kind, key=one["key"], name=one["name"], text=text, full=mask(full)[:FULL])
    store.log(one["id"], "report", kind=kind)


def _look(panes):
    """盯着派出去的：说完了、停下来问了、没动静，各记一张卡。"""
    now = time.time()
    with store.edit() as data:
        left = []
        for one in data["watch"]:
            pane = panes.get(one["key"])
            if pane:
                one.pop("gone", None)
            if not pane:
                one.setdefault("gone", now)
                if now - one["gone"] > GONE:
                    _report(data, one, "gone", "这个会话关掉了或换了新的，没等到它回话。")
                    continue
            elif pane["status"] == roster.BUSY:
                one.update(calm=0, asked=False)
            elif pane["status"] == roster.BLOCKED:
                if not one["asked"]:
                    one["asked"] = True
                    _report(data, one, "ask", "停下来问你，答了才接着干。")
            else:
                said = questions.last_reply(pane)
                one["calm"] = one["calm"] + 1 if said and sha(said) != one["before"] else 0
                if one["calm"] >= CALM:
                    whole = roster.said(pane)
                    _report(data, one, "reply", roster.brief(whole), whole)
                    continue
                if now - one["at"] > QUIET and not one["calm"]:
                    _report(data, one, "quiet", "送到十分钟了还没见它回话，去看一下？")
                    continue
            left.append(one)
        data["watch"] = left


def step():
    with _turn:
        data = store.load()
        if not data["queue"] and not data["watch"] and not any(m.get("state") == "thinking" for m in data["msgs"][-20:]):
            return
        panes = roster.panes()
        if panes is None:  # 会话服务读不到：什么都不动，下一轮再看
            return
        if data["watch"]:
            _look(panes)
        while item := _pick(panes):
            _send(item, panes[item["key"]])


def start():
    global _stop
    with _guard:
        if _stop is None:
            _stop = threading.Event()
            background.every(step, GAP, name="command-runner", stop_event=_stop)


def stop():
    global _stop
    with _guard:
        if _stop is not None:
            _stop.set()
            _stop = None


def kick():
    """有新活：马上跑一轮，不等下一次。预览里后台不自己开，第一次用到时在这里开。"""
    start()

    def once():
        try:
            step()
        except Exception:  # noqa: BLE001 定时那轮会再试
            fail_log.note()
    threading.Thread(target=once, daemon=True, name="command-kick").start()
