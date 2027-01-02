"""指挥页的接口：看聊天、说话、确认派发、管排队、原地拍板。"""
import functools
import json
import re
import threading
import time
import uuid

from tower_app.features.web.chat import mirror_md
from tower_app.features.web.core import fail_log
from tower_app.plugin_api import JSON, Refused, Reply
from tower_plugins.command import brain, page as command_page, roster, runner, store
from tower_plugins.hub_answer import deliver, questions

SHOWN = 80
SCOPES = ("all", "work", "personal")
SHOWS = {"wait": "谁在等我决定", "all": "汇总全部进度"}
_ID = re.compile(r"[A-Za-z0-9_-]{12,80}")


def page(ask):
    return Reply(command_page.html(ask.csrf))


def _json(data, status=200):
    return Reply(json.dumps(data, ensure_ascii=False), status, JSON)


def _told(run):
    """正常的拒绝（条件不满足）把原因回给页面。"""
    @functools.wraps(run)
    def call(ask):
        try:
            return run(ask)
        except Refused as why:
            return _json({"error": str(why)}, 409)
    return call


def _body(ask, **kinds):
    """字段正好是这几个、类型对得上才收。"""
    data = ask.data
    if not isinstance(data, dict) or set(data) != set(kinds) or not all(type(data[k]) is t for k, t in kinds.items()):
        raise Refused("请求字段无效")
    return data


@_told
def feed(ask):
    data, rows = store.load(), roster.rows()
    msgs = [{k: v for k, v in m.items() if k != "full"} for m in data["msgs"][-SHOWN:]]
    queue = [{k: i[k] for k in ("id", "key", "name", "text", "state", "now")} | {"why": i.get("why", "")} for i in data["queue"]]
    return _json({"online": rows is not None, "rows": rows or [], "msgs": msgs, "queue": queue})


@_told
def detail(ask):
    """?msg= 取那次回报的全文；?key= 取会话眼下的任务清单和最后一条回复。"""
    want = (ask.query.get("msg") or [""])[0]
    msg = store.find(store.load()["msgs"], int(want)) if want.isdecimal() else None
    if msg:
        return _json({"html": mirror_md.render(msg.get("full") or msg["text"]), "plan": {}})
    pane = (roster.panes() or {}).get((ask.query.get("key") or [""])[0])
    if not pane:
        return _json({"error": "这个会话已经关掉了"}, 404)
    return _json({"html": mirror_md.render(roster.mask(roster.said(pane))[:runner.FULL]), "plan": roster.plan(pane)})


def _about(key):
    """正在追问的会话：任务清单加最后一条回复，给模型看。"""
    pane = (roster.panes() or {}).get(key)
    if not pane:
        return ""
    steps = "；".join(f"{name}：{'、'.join(items[:6])}" for name, items in roster.plan(pane).items() if items)
    return roster.mask(f"{steps}\n最后一条回复：{roster.said(pane)}")


def _think(mid, text, focus, scope, past):
    began, out = time.monotonic(), {}
    try:
        rows = roster.rows()
        if rows is None:
            raise brain.Trouble("会话名单这会儿读不到，稍后点「再试一次」。")
        seen = [r for r in roster.scoped(rows, scope)]
        seen += [r for r in rows if r["key"] == focus and r not in seen]  # 正在追问的那条不受分类限制
        got = brain.think(text, seen, past, focus, _about(focus) if focus else "")
        names = {r["key"]: r["name"] for r in rows}
        out = {"state": "open" if got["sends"] else "done", "text": got["say"] or "准备这样派：", "cards": got["cards"],
               "plan": [{"id": uuid.uuid4().hex, "name": names[s["key"]], "state": "open", **s} for s in got["sends"]]}
    except brain.Trouble as why:
        out = {"state": "failed", "text": str(why)}
    except Exception:  # noqa: BLE001 想的线程不能悄悄没了，页面会一直转
        fail_log.note()
        out = {"state": "failed", "text": "出了点岔子，点「再试一次」。"}
    with store.edit() as data:
        msg = store.find(data["msgs"], mid)
        if msg and msg["state"] == "thinking":
            msg.update(out)
    store.log(mid, "think", state=out["state"], sends=len(out.get("plan") or []), ms=int((time.monotonic() - began) * 1000))


@_told
def say(ask):
    """用户说的一句：先记下，再到后台去想，刷新也不丢。retry 是没答上来的那条，沿用原话重想。"""
    body = _body(ask, id=str, text=str, focus=str, scope=str, retry=int)
    text = body["text"].strip()
    if not _ID.fullmatch(body["id"]) or body["scope"] not in SCOPES or len(text) > brain.TEXT_MAX or not text and not body["retry"]:
        raise Refused("先写一句话，最多四千字")
    with store.edit() as data:
        if any(m.get("rid") == body["id"] for m in data["msgs"]):  # 网络重试：已经收下了
            return _json({"ok": True})
        if body["retry"]:
            msg = store.find(data["msgs"], body["retry"])
            mine = store.find(data["msgs"], msg.get("re", 0)) if msg and msg.get("state") == "failed" else None
            if not mine:
                raise Refused("这条已经不用再试了")
            text, focus = mine["text"], mine.get("focus", "")
            msg.update(state="thinking", at=int(time.time()), text="", rid=body["id"])
        else:
            focus = body["focus"]
            mine = store.add(data, "me", text=text, rid=body["id"], focus=focus)
            msg = store.add(data, "chief", state="thinking", text="", re=mine["id"])
        past = [dict(m) for m in data["msgs"] if m["id"] < mine["id"]]
        mid = msg["id"]
    runner.start()
    threading.Thread(target=_think, args=(mid, text, focus, body["scope"], past), daemon=True, name="command-think").start()
    return _json({"ok": True})


@_told
def show(ask):
    """两个常用的看法，不用模型。"""
    body = _body(ask, kind=str, scope=str)
    if body["kind"] not in SHOWS or body["scope"] not in SCOPES:
        raise Refused("请求字段无效")
    rows = roster.rows()
    if rows is None:
        raise Refused("会话名单这会儿读不到，稍后再试")
    rows = roster.scoped(rows, body["scope"])
    tones = [r["tone"] for r in rows]
    waits, runs = tones.count("wait"), tones.count("run")
    if body["kind"] == "wait":
        rows = [r for r in rows if r["tone"] == "wait"]
        text = f"有 {waits} 个会话停着等你：" if waits else "现在没有会话在等你决定。"
    else:
        rows = [r for r in rows if r["tone"] != "idle"]
        text = f"{waits} 个等你，{runs} 个在跑，{tones.count('done')} 个刚做完，{tones.count('idle')} 个空闲。"
    with store.edit() as data:
        store.add(data, "me", text=SHOWS[body["kind"]])
        store.add(data, "chief", state="done", text=text, cards=[r["key"] for r in rows])
    return _json({"ok": True})


def _asked(keys, panes):
    """用户点下去的这一刻，这几条会话各在问哪一轮。"""
    return {k: roster.asked(panes.get(k)) for k in keys}


@_told
def plan(ask):
    """确认或放弃一份派发清单。确认过的再确认一次不会重派。"""
    body = _body(ask, msg=int, go=bool, items=dict)
    panes = roster.panes() if body["go"] else {}
    if panes is None:
        raise Refused("会话名单这会儿读不到，先没派，稍后再确认")
    seen = _asked([i["key"] for i in (store.find(store.load()["msgs"], body["msg"]) or {}).get("plan") or []], panes)
    with store.edit() as data:
        msg = store.find(data["msgs"], body["msg"])
        if not msg or not msg.get("plan"):
            raise Refused("这份清单已经不在了")
        if msg["state"] != "open":
            return _json({"ok": True})
        picked = [(i, body["items"].get(i["id"])) for i in msg["plan"]]
        if body["go"]:
            if any(t is not None and (not isinstance(t, str) or not 0 < len(t.strip()) <= brain.TEXT_MAX) for _, t in picked):
                raise Refused("每条都要有内容，最多四千字")
            if not any(t for _, t in picked):
                raise Refused("一条都没留，直接点「不派了」就行")
            if len(data["queue"]) + len(picked) > store.QUEUE_MAX:
                raise Refused("排队的太多了，先撤回几条")
        for item, text in picked:
            if not body["go"] or text is None:
                item["state"] = "dropped"
                continue
            item.update(text=text.strip(), state="queued")
            data["queue"].append({"id": item["id"], "msg": msg["id"], "key": item["key"], "name": item["name"], "text": item["text"], "state": "queued",
                                  "now": False, "asked": seen.get(item["key"], ""), "tries": 0, "since": time.time()})
        msg["state"] = "sent" if body["go"] else "dropped"
    store.log(body["msg"], "plan", go=body["go"], count=len(body["items"]))
    if body["go"]:
        runner.kick()
    return _json({"ok": True})


@_told
def queue(ask):
    """排队的一条：jump 立即插队，retry 没发成的再发，drop 撤回。结果不明的只能收掉，不能再发。"""
    body = _body(ask, id=str, act=str)
    old = store.find(store.load()["queue"], body["id"])
    seen = _asked([old["key"]], roster.panes() or {}) if old and body["act"] in ("jump", "retry") else {}
    with store.edit() as data:
        item = store.find(data["queue"], body["id"])
        if not item:
            raise Refused("这条已经发出去或撤回了")
        if item["state"] == "sending":
            raise Refused("正在发，来不及改了")
        if body["act"] == "drop":
            data["queue"].remove(item)
            store.mark(data, item, "unknown" if item["state"] == "unknown" else "dropped")
        elif body["act"] == "jump" and item["state"] == "queued":
            item.update(now=True, asked=seen.get(item["key"], ""))
        elif body["act"] == "retry" and item["state"] == "failed":
            item.update(state="queued", why="", asked=seen.get(item["key"], ""))
            item.pop("gone", None)
            store.mark(data, item, "queued")
        else:
            raise Refused("这条现在不能这样做")
    store.log(body["id"], "queue", act=body["act"])
    runner.kick()
    return _json({"ok": True})


@_told
def answer(ask):
    """在卡片上拍板：送之前重读一遍对方的问题，变了就不送。"""
    body = _body(ask, id=str, key=str, turn=str, show=str, answers=list)
    shaped = deliver.parse({"id": body["id"], "boss": "-", "pane": "-", "identity": body["key"], "turn": body["turn"], "answers": body["answers"]})
    if not shaped:
        raise Refused("请求字段无效")
    pane = (roster.panes() or {}).get(body["key"])
    keys = [a["key"] for a in body["answers"]]
    now = questions.read(pane, fresh=True) if pane else None
    if (not now or now["turn"] != body["turn"] or not set(keys) <= {a["key"] for a in now["asks"]}
            or not questions.claim(pane, now["turn"], keys)):
        raise Refused(deliver.CHANGED)
    code, why, before = 500, "", runner.sha(questions.last_reply(pane))
    try:
        code, why = deliver._put(body["id"], pane, now, body["answers"])
    finally:
        if 400 <= code < 500:
            questions.release(pane, now["turn"], keys)
        store.log(body["id"], "answer", pane=pane["id"], code=code)
    if code not in (200, 202):
        raise Refused((why or "没送出去") if code < 500 else deliver.UNSURE)
    with store.edit() as data:
        store.add(data, "me", text=body["show"].strip()[:600], to=now["name"], rid=body["id"])
        runner.watch(data, body["key"], pane, before)
    runner.start()
    return _json({"ok": True})


@_told
def clear(ask):
    """清空聊天；排队的和正在盯的照旧。"""
    _body(ask)
    with store.edit() as data:
        data["msgs"] = []
    return _json({"ok": True})
