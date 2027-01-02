"""mirror_push.py — 手动开启的 Bark 推送（`--push`，默认关）：会话等确认、真等用户、整任务完成时推到手机，
点开直达该会话的对话页（mode=app 走 towermirror:// 进 App，web 走网页）。

「该不该推、是不是同一件」与 mirror_bark 共用 mirror_bark_event（同一事件指纹、同一份去重表），
所以两条链同时开也只推一次。本模块只管自己的开关：`--push` 默认关、每会话 60 秒冷却、
正文最多前 40 字。跑在 mirror_server 进程里的后台线程，首轮只记状态不推。
key 复用 tg_bark（.local/bark.env），没 key 不推。
"""
import threading, time

from tower_app.features.web.core import fail_log
import tower_app.features.web.core.mirror_approve as appr
import tower_plugins.notify.mirror_bark_event as ev
import tower_app.features.web.chat.mirror_sessions as sess
from tower_plugins.notify import tg_bark
from tower_app.features.web.core.mirror_mask import mask

EVERY = 10
QUIET = 60  # 同一会话 60 秒内只推一次，防状态抖动刷屏
WAIT, DONE, RUN = "等确认", "做完", "在跑"   # 旧常量保留给调用方与测试
BODY = 40  # 推送正文最多取前 40 字


def changes(prev, groups):
    """上一轮 {pane: 状态} + 本轮 sessions() -> (新 {pane: 状态}, [(pane dict, 等确认|做完)])。"""
    now, hits = {}, []
    for _, ps in groups:
        for p in ps:
            now[p["id"]] = s = p["status"]
            old = prev.get(p["id"])
            if s == WAIT and old not in (None, WAIT):
                hits.append((p, WAIT))
            elif s == DONE and old == RUN:
                hits.append((p, DONE))
    return now, hits


def wait_text(pane):
    """等确认的推送正文：权限框是工具加命令，选择题是问题，各取前 40 字并打码；读不到返回空串。"""
    try:
        c = appr.card(pane)
    except Exception:
        fail_log.note()
        return ""
    c = c or {}
    return " ".join((f"{c['tool']} {c['cmd']}" if c.get("cmd") else c.get("q", "")).split())[:BODY]


def send(pane, kind, base, mode="app", text=""):
    """按事件类型发一条；kind 取事件 kind（approval / 等用户 / 待合 / 卡住 / 完成），旧常量也认。"""
    import urllib.parse
    from urllib.parse import quote
    key = tg_bark.key_for('chat')
    if not key:
        return
    text = mask(" ".join(text.split()))[:BODY]
    if kind in ("approval", WAIT):
        body, level = text or "等你确认，点开处理", "timeSensitive"
    elif kind in ("完成", DONE):
        body, level = text or "做完了", "active"
    else:
        body, level = f"等你拍板：{text or '点开会话'}", "timeSensitive"
    path = f"/s/{pane['id']}"
    url = f"towermirror://open?path={quote(path, safe='')}" if mode == "app" else f"{base}/s/{quote(pane['id'], safe='')}"
    q = urllib.parse.urlencode({"url": url, "group": "Tower会话", "level": level})
    try:
        with tg_bark._urlopen(f"https://api.day.app/{key}/{quote(pane['name'], safe='')}/{quote(body, safe='')}?{q}", 3) as r:
            r.read()
    except Exception as e:
        print(f"[mirror] bark 推送失败: {type(e).__name__}", flush=True)


def tick(state, base, mode="app", groups=None, sendfn=None, now=None):
    """一轮：看所有会话，够格且没推过的才推。state = {"prev": 上轮状态, "last": 各会话上次推送时间}。"""
    now = time.time() if now is None else now
    sendfn = send if sendfn is None else sendfn
    groups = sess.sessions() if groups is None else groups
    if groups is None:
        return state
    nowmap, _ = changes(state["prev"], groups)
    for _, ps in groups:
        for p in ps:
            if not p.get("sid"):
                continue
            if now - state["last"].get(p["id"], 0) < QUIET:
                continue
            try:
                event = ev.pick(p)
            except Exception as error:
                print(f"[mirror] push 判定失败: {type(error).__name__}", flush=True)
                continue
            if event is None or not ev.claim(event, now):
                continue
            state["last"][p["id"]] = now
            sendfn(p, event.kind, base, mode, wait_text(p) if event.kind == "approval" else event.body)
    state["prev"] = nowmap
    return state


_STOP = None


def loop(base, every=EVERY, mode="app", stop_event=None):
    state = {"prev": {}, "last": {}}   # 首轮 prev 为空：没有「旧状态」就不算变化，不推
    while stop_event is None or not stop_event.is_set():
        try:
            tick(state, base, mode)
        except Exception as exc:
            print(f"[mirror] push 检测失败: {type(exc).__name__}", flush=True)
        if stop_event is not None:
            stop_event.wait(every)
        else:
            time.sleep(every)


def start(base, mode="app"):
    global _STOP
    _STOP = threading.Event()
    threading.Thread(target=loop, args=(base, EVERY, mode, _STOP), daemon=True).start()


def stop():
    global _STOP
    if _STOP is not None:
        _STOP.set()
    _STOP = None
