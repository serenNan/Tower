"""整条线 Bark：只管台账线，按 line_status 判停没停，再看 AWAITING 里有没有要用户做的事。
手机：线内任一成员开了就推。桌面：默认推，组长关了整条线不推，成员关了只少它自己的。
线里任一 pane 弹权限框/选择题立刻推；整条线停下、有要用户做的事立刻推，后台还在跑也推（同样的事在用户再开口之前只推一次）。
没有要用户做的事：活全干完才推一次「做完了」。后台指令、子代理还没跑完，或正文说还没部完、还在排队（live.unfinished），都不推，
等满 live.LONG 秒还没动静才提醒一次可能卡住；AWAITING 写明在等部署台、等测试这类的一直不推，没写 AWAITING 的照推。
AWAITING 里写了「请求关线」的不推（用户已经说了关），同样满 live.LONG 秒还没关掉才提醒一次。
台账 quadrant=q4「稍后」的不推。常驻台/总管仍归 mirror_bark 按开关的旧链。
同一次停下只推一次：指纹是整条线最后一条回复的时间，有新回复再停下才会变（文件被改写、敲斜杠命令、关掉执行者都不算）；去重表落盘，重启不重推。
看板起来头 RECENT 秒里第一次见到、且早就停着的线只登记不推（部署/重启时不一次性推一批）；重启空档里刚停下的、启动后新出现的照推。
手机没发出去会重试，见 mirror_bark_deliver。"""
import os
from datetime import datetime

import tower_plugins.notify.mirror_bark_deliver as deliver
import tower_plugins.notify.mirror_bark_event as ev
import tower_plugins.notify.mirror_bark_live as live
import tower_plugins.notify.mirror_bark_store as store
import tower_plugins.notify.mirror_desktop_notify as desktop
import tower_plugins.notify.mirror_notify_inbox as inbox
import tower_app.features.web.chat.awaiting_done as awaiting_done
import tower_app.features.web.home.line_status as ls


RECENT = 90
SETTLE = 30   # 秒；停下了但记录显示又有新的一轮：等这么久还没跑起来才算真停
_boot = []       # 第一次读到会话的时间
_SEEN = set()   # 启动头 RECENT 秒内已经见过的 pane
_latest = {}  # 组长 pane -> 见过的最后回复时间；(组长 pane, "asked") -> 用户最后开口的时间
_done = {}    # (组长 pane, 事件类型) -> 已了结的事件指纹：停着的线每轮都会再判一次，去重表挤掉旧条目后不能又推


def _newest(key, times):
    best = max([_latest.get(key, ""), *filter(None, times)])
    if best:
        _latest[key] = best
    return best


def _stamp(root, members):
    """整条线最后一条回复的时间；谁都没回复过给 None（不推）。只增不减：最后回复的执行者被关掉后不退回旧值。"""
    times = [ev.replied_at(p) for p in members]
    unread = str(int(ls.info(root).get("since_wall") or 0)) if None in times else None  # 读不到会话记录的客户端用停下的时间
    return _newest(root, times) or unread


def _awaiting(pane):
    """这一轮 AWAITING 的各件。先认正文：状态文件是停下后才写的，机器忙时可能还是上一轮的；读不到正文才用它。"""
    text = ev.turn_text(pane)[0]
    if text:
        return ev.own_state(text)["items"]
    st = ev.status_of(pane.get("sid") or "") or {}
    items = st.get("awaiting_items")
    if isinstance(items, list) and any(isinstance(item, str) and item.strip() for item in items):
        return [item.strip() for item in items if isinstance(item, str) and item.strip()]
    return [text] if (text := str(st.get("awaiting") or "").strip()) else []


def _stopped(root, members, asks, items):
    """整条线停下的事件；谁都没回复过给 None。"""
    key = _stamp(root["id"], members)
    body = "待你指示：" + asks[0] if asks else "做完了，点开看结果" if items else "待你指示：已完成当前步骤"
    return key and ev.Event(root.get("sid") or "", "待你指示", key, body[:200])


def _same_ask(root, asks):
    """「用户上次开口之后，要他做的还是这几件」的记号：后台任务每跑完一个会话就醒一次，不能每醒一次推一遍。"""
    asked = _newest((root["id"], "asked"), [live.asked_at(root)])
    return ev.Event(root.get("sid") or "", "要做的事", f"{asked} {'；'.join(asks)}", "")


def _resting(p, members, info, now):
    """整条线没人在跑（后台任务可能还在）-> (事件, 「同样的事」记号)，不该打扰给 None。"""
    background = p.get("line") != "you"
    if live.busy(p) if background else now - info.get("since_wall", 0) < SETTLE and any(map(live.busy, members)):
        return None   # 刚停下就被用户、别的会话或后台任务叫醒，状态还没跟上
    every = _awaiting(p)
    items = awaiting_done.still_open(every, awaiting_done.marks(p.get("sid")))   # 用户划掉的不再提
    if ev.asks(every) and not items:   # 要办的都划掉了：后台每醒一次都别再叫；没有后台任务的照「做完了」报一次
        event = None if background else _stopped(p, members, [], ["无"])
        return event and (event, None)
    closing = ev.closing(items)
    if asks := [] if closing else ev.asks(items):
        event = _stopped(p, members, asks, items)
        return event and (event, _same_ask(p, ev.asks(every)) if background else None)   # 划掉一件不算换了要做的事
    others = ev.waiting(items)   # 写明在等部署台、等别的会话：回来了会话自己会接着做
    text = ev.turn_text(p)[0] if items and not others else ""
    replied = max(_active_at(m, False) for m in members)
    since = replied or info.get("since_wall") or now if closing else live.unfinished(info.get("bg_last"), replied, text)
    if since is None:
        if others or background and "bg_last" not in info:   # 后者只剩监视器：到点自己收
            return None
        event = _stopped(p, members, asks, items)
        return event and (event, None)
    if now - since < live.LONG:
        return None
    return ev.Event(p.get("sid") or "", "后台运行中", str(since), "等了一个多小时还没动静，可能卡住了"), None


def events(groups, now):
    """返回点击目标、组长 ID、线内成员 ID、事件，和只在后台任务还在跑时才有的「同样的事」记号。"""
    by = {p["id"]: p for _, ps in groups or [] for p in ps}
    members = {}
    for p in by.values():
        members.setdefault(p.get("line_root"), []).append(p)
    out = []
    for p in by.values():
        if p.get("line_root") != p["id"] or not p.get("line_task"):
            continue
        ids = {member['id'] for member in members[p['id']]}
        if p.get("line") == "old":
            t = by.get(ls.info(p["id"]).get("target"), p)
            sid = t.get("sid") or ""
            out.append((t, p['id'], ids, ev.Event(sid, "approval", ev._approval_key(t, ev.status_of(sid) or {}), ev.APPROVAL_BODY), None))
        elif p.get("line_tag") == "later":
            continue
        elif p.get("line") == "you" or p.get("line_bg") == "shell" or ls.info(p["id"]).get("bg") == "agent":
            if found := _resting(p, members[p["id"]], ls.info(p["id"]), now):
                out.append((p, p['id'], ids, *found))
    return out


def _active_at(pane, approval):
    """最后一次有动静的时间，读不到给 0。弹确认框看文件改动时间（Codex 弹框前不一定有新回复），停下看最后回复时间。"""
    try:
        if approval:
            return os.stat(ev.tr.transcript_path(pane)).st_mtime
        return datetime.fromisoformat(ev.replied_at(pane)).timestamp()
    except (OSError, TypeError, ValueError):
        return 0


def _old_news(groups, target, ids, event, now):
    """看板刚起来、头一回见到这条线，而它最后一次动静比启动还早 RECENT 秒以上（或读不到时间）：启动前就停着的，不是新事。
    弹确认框只看弹框的那个会话，同线别人刚写过记录不算。"""
    approval = event.kind == "approval"
    who = {target["id"]} if approval else ids
    if now - _boot[0] >= RECENT or not _SEEN.isdisjoint(who):
        return False
    return _boot[0] - max(_active_at(p, approval) for _, ps in groups for p in ps if p["id"] in who) > RECENT


def tick(groups, notify, now):
    if not groups:   # 刚启动还没读到会话：不算开始
        return
    if not _boot:
        _boot.append(now)
    phone = set(store.enabled())
    muted = set(store.muted())
    for target, root, ids, event, same in events(groups, now):
        to_phone, to_computer = not ids.isdisjoint(phone), muted.isdisjoint((root, target['id']))
        if not (to_phone or to_computer) or _done.get((root, event.kind)) == event.fp:
            continue
        if event.kind == "approval" and live.ghost(target, now):
            continue
        # 早就停着的、同样的事已经推过的：只登记。重启前没发出去、等着重试的不算
        if deliver.unsent(event) is None and (_old_news(groups, target, ids, event, now) or same and not ev.claim(same, now)):
            ev.claim(event, now)
            _done[root, event.kind] = event.fp
            if same and to_computer and target['id'] in live.pulled:   # 会话自己又跑了一轮，这件事你还没看过：放回列表，不再弹
                live.pulled.discard(target['id'])
                inbox.add(target['id'], target['name'], event.kind, event.body, quiet=True)
            continue

        def show():
            live.pulled.discard(target['id'])
            inbox.add(target['id'], target['name'], event.kind, event.body)
            desktop.notify(target['id'], target['name'], event.body)
        if deliver.push(event, now, desktop=show if to_computer else None,
                        phone=(lambda: notify(target['name'], event.body)) if to_phone else None):
            _done[root, event.kind] = event.fp
    if now - _boot[0] < RECENT:
        panes = [p for _, ps in groups for p in ps]
        running = {p.get("line_root") for p in panes if p.get("status") == ls.RUNNING}
        # 没人真在跑却算「在跑」的，是刚读到、还在等交接那几秒：状态没定，不算见过
        _SEEN.update(p["id"] for p in panes if p.get("line") != "run" or p.get("line_bg") or p.get("line_root") in running)
