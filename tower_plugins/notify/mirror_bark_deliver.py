"""认领一条事件并发出去，两条 Bark 链共用。手机没发出去就把登记改成「等重试」，隔 10 秒、1 分钟、5 分钟各再试一次，还不行才放弃。
重试靠调用方下一轮再把同一事件递进来：事件已经不成立（用户处理了、又开跑了）就不会补推旧事。
失败次数和重试时间跟登记一起落盘，看板重启后接着试；发到一半进程没了，过 HOLD 秒也会重来。桌面通知只在第一次弹，重试只补手机。
读响应超时分不清对方收没收到，也按失败重试：宁可重复一条，不能丢。"""
import tower_plugins.notify.mirror_bark_event as ev

RETRY_AFTER = (10, 60, 300)
HOLD = 60


def unsent(event):
    """这条事件认领过但还没了结 -> 已失败次数；没登记过或已了结 -> None。"""
    seen = []
    ev.update(event, lambda old: seen.append(old))   # 只读：append 返回 None，不改登记
    return seen[0].get("fails", 0) if isinstance(seen[0], dict) else None


def push(event, now, desktop=None, phone=None):
    """desktop()/phone() 是对应通道的发送动作，没开的传 None；phone() 只有返回 False 才算失败。
    -> True 这件事已了结（发了、早发过或放弃），False 还没发出去，下一轮再递进来。"""
    if not ev.claim(event, now, hold=HOLD):
        return unsent(event) is None
    fails = unsent(event) or 0
    if desktop and not fails:
        try:
            desktop()
        except Exception as exc:   # 桌面出错不连累手机
            print(f"[mirror] 桌面通知失败: {type(exc).__name__}", flush=True)
    if phone is None or phone() is not False:
        ev.update(event, lambda old: now)
        return True
    if fails >= len(RETRY_AFTER):
        ev.update(event, lambda old: now)
        print(f"[mirror] Bark 推送连续失败 {fails + 1} 次，放弃 {event.fp[:8]}", flush=True)
        return True
    wait = RETRY_AFTER[fails]
    ev.update(event, lambda old: {"at": now, "fails": fails + 1, "due": now + wait})
    print(f"[mirror] Bark 推送失败，{wait} 秒后重试 {event.fp[:8]}", flush=True)
    return False
