"""mirror_queue_take.py — 从 AI 手里取回一条排队消息（POST /s/<pane>/queue-take）。

各家只会把整批退回自己的输入框：先对账，按一次键，核实退回了哪几条，清空输入框，其余按原顺序补排，只交还点中的那条。
怎么读队伍、怎么算退回由各家接入插件的 QUEUE 登记；没登记的不支持。原文只在内存里过手，日志不写内容。"""
import json
import re
import subprocess
import sys
import threading
import time
from collections import OrderedDict

import tower_app.features.web.core.mirror_mask as mirror_mask
import tower_app.features.sessions.herdr_cli as pb
import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_draft as mirror_draft
import tower_app.features.web.chat.mirror_send as mirror_send
from tower_app.features.web.core import fail_log
from tower_app.features.web.chat.mirror_queue_screen import squash

STEP, WAIT = 0.1, 3.0  # 按键后多久看一次、最多等多久
SETTLE = 0.6  # 退回记录可能分几次写：没有全部交代去向时，多久没新增才算齐
STUCK_FOR = 3600
KEEP, KEEP_MAX = 600, 64  # 同一编号重复请求多久内返回第一次的结果
IMAGE = re.compile(r"\[Image #\d+\]")
FILES = re.compile(r"(?:\n|^)[ \t]*\[附 \d+ 个文件\]\n([\s\S]*)$")
GONE = "来不及改了，AI 已经读走这条"
LOST_TRACK = "没查到这条的去向，可能已被 AI 读走，请到终端核对，别急着重发"
LEFT = "排队的原文还留在终端输入框里，请先到终端发出或删掉，再回来操作"
MAYBE = "终端里排的这条可能已经排上，别急着重发："
_stuck = {}  # pane -> (时刻, 会话编号)：退回的字还在终端输入框，这期间不许再往里写
_done = OrderedDict()  # 请求编号 -> (时刻, 会话身份, 结果)


def _log(pane_id, rid, step, **more):
    extra = " ".join(f"{k}={v}" for k, v in more.items())
    print(f"[queue-take] {pane_id} {rid[:20]} {step} {extra}".rstrip(), file=sys.stderr)


def _screen(pane_id):
    return pb._herdr("pane", "read", pane_id, "--source", "visible", "--ansi")


def _herdr(pane_id, verb, value):
    try:
        r = subprocess.run(["herdr", "pane", verb, pane_id, value], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[queue-take] {pane_id} {verb} 失败：{type(exc).__name__}", file=sys.stderr)
        return False
    if r.returncode:
        print(f"[queue-take] {pane_id} {verb} 退出码 {r.returncode}：{(r.stderr or '')[:200]}", file=sys.stderr)
    return r.returncode == 0


def _clear(pane_id, tool, lines=1):
    """清空输入框：光标可能在第一行也可能在末尾，两头都清；不按 Esc / Ctrl+C，那会打断它干活。"""
    for _ in range(5):
        box = tool.box(_screen(pane_id))
        if box == "":
            return True
        if box is None:  # 多半是重绘的一瞬间，等一下再看
            time.sleep(0.15)
            continue
        n = 2 * max(lines, box.count("\n") + 1) + 4
        if not _herdr(pane_id, "send-text", "\x15" * n + "\x0b" * n):
            return False
        time.sleep(0.15)
    return tool.box(_screen(pane_id)) == ""


def _emptied(pane_id, tool):
    """只等不清：框里可能是刚补排、回车还没消化的那条。"""
    end = time.time() + WAIT
    while tool.box(_screen(pane_id)) != "":
        if time.time() >= end:
            return False
        time.sleep(STEP)
    return True


def _plain(text):
    return mirror_mask.PASTED.sub("", text or "").strip()


def _match(items, rows, texts, key):
    """队伍里的每条对上本页发过的哪一条 -> [(编号或 None, 全文)]；有一条看不全返回 None。"""
    out, left = [], list(rows)
    for text, cut in items:
        shown = squash(_plain(text))
        fit = []
        for row in left:
            whole = squash(texts.get(row["id"]))
            if not cut and key(text) == row["proof"] or whole and (whole.startswith(shown) if cut else whole == shown):
                fit.append(row)
        if cut and len(fit) > 1 and any(row["diagnostic"] != "queued" for row in fit):
            return None  # 开头一样、又有漏记成排队的：分不清是哪条就不动
        hit = fit[0] if fit else None
        if hit is not None:
            left.remove(hit)
        full = texts.get(hit["id"]) if hit is not None else None
        if not full:
            if cut or IMAGE.search(text):
                return None
            full = _plain(text)
        out.append((hit["id"] if hit is not None else None, full))
    return out


def _wait_given(pane_id, tool, path, items, at):
    """-> (退回了哪几条的序号, 是不是每条都有去向)；[] 已被读走；None 认不出。"""
    end, last, since = time.time() + WAIT, None, 0
    while time.time() < end:
        time.sleep(STEP)
        got, whole = tool.given(_screen(pane_id), path, items, at)
        if whole:
            return got, True
        if got != last:
            last, since = got, time.time()
        elif got and time.time() - since >= SETTLE:
            return got, False
    if last:
        return last, False
    screen = _screen(pane_id)
    return ([] if tool.waiting(screen, path) == [] and tool.box(screen) == "" else None), True


def _hold(pane):
    _stuck[pane["id"]] = (time.time(), pane.get("sid"))


def stuck(pane):
    """网页、语音、机器人等走公共发送的入口动手前都问一句（会话间消息、Telegram 直接调终端命令，拦不到）：取回的字还留在输入框里就先别发，免得粘在一起或把原文冲掉。-> 原因或空串。"""
    held = _stuck.get(pane.get("id"))
    if held is None:
        return ""
    tool, sid = ai.fact(pane, "QUEUE"), pane.get("sid")
    if tool is None or time.time() - held[0] > STUCK_FOR or sid and held[1] and sid != held[1] \
            or tool.box(_screen(pane["id"])) == "":
        _stuck.pop(pane["id"], None)
        return ""
    return LEFT


def split(text):
    """发出去的全文 -> (正文, 附件路径)。"""
    m = FILES.search(text)
    if not m:
        return text, []
    return text[:m.start()].rstrip(), [ln.strip() for ln in m[1].splitlines() if ln.strip()]


def _reply(result):
    return 200, json.dumps(result, ensure_ascii=False)


def take(store, api, pane, rid, expected, fresh=None):
    """store 是发送回执模块；fresh() 重新取会话现况，排到锁以后再核一遍。-> (状态码, JSON 或说明)。"""
    if not pane:
        return 404, "找不到这个会话"
    if not pane.get("sid") or expected != store.identity(pane):
        return 409, "会话身份已变化，没有取回"
    tool = ai.fact(pane, "QUEUE")
    if tool is None:
        return 403, "这个工具不支持取回排队消息"
    box, ready = [], threading.Event()

    def answer(res):
        if not box:
            box.append(res)
            ready.set()

    def work():
        try:
            with mirror_draft.pane_lock(pane["id"]):
                old = _done.get(rid)
                if old and old[1] == expected and time.time() - old[0] < KEEP:
                    return answer(_reply(old[2]))
                now = fresh() if fresh else pane
                if not now or store.identity(now) != expected:
                    return answer((409, "会话身份已变化，没有取回"))
                if now.get("status") == "等确认" or mirror_send.prompting(now["id"]):
                    return answer((409, "会话在等确认，请先处理确认框"))
                if why := stuck(now):
                    return answer((409, why))
                with store.moving(now):
                    _take(store, api, now, rid, expected, tool, answer)
        except Exception:
            fail_log.note()
            answer((502, "取回时出错，请到终端核对这几条还在不在"))

    # 核实退回后先把原文交还，其余的接着补排；补排完才放开会话的发送锁，改好再发的那条自然排在后面
    threading.Thread(target=work, name="queue-take").start()
    ready.wait()
    return box[0]


def _take(store, api, pane, rid, expected, tool, answer):
    pid = pane["id"]
    rows, unsure = store.queued(api, pane)
    if rid not in [r["id"] for r in rows]:
        return answer((409, GONE))
    path = api.transcript_path(pane)
    screen = _screen(pid)
    items, draft = tool.waiting(screen, path), tool.box(screen)
    if items is None or draft is None:
        _log(pid, rid, "读不出队伍")
        return answer((409, "现在看不清终端里的排队消息，没有动它，请稍后再试"))
    known = _match(items, rows + unsure, store.texts(), store.proof_key)
    if known is None:
        _log(pid, rid, "有看不全的排队消息", 条数=len(items))
        return answer((409, "队伍里有一条看不到全文的消息，取回会丢字，没有动它"))
    if rid not in [one for one, _ in known]:
        return answer((409, GONE))
    if draft:
        return answer((409, "终端输入框里有没发完的字，请先到终端发出或删掉，再来取回"))
    whole = [(shown, text) for (shown, _), (_, text) in zip(items, known)]  # 队伍里的样子, 全文
    at = tool.mark(screen, path, whole)
    if not _herdr(pid, "send-keys", tool.KEY):
        return answer((502, "终端没响应，没有取回"))
    got, whole_known = _wait_given(pid, tool, path, whole, at)
    if got is None:
        _log(pid, rid, "认不出退回的内容", 条数=len(known))
        _hold(pane)
        store.unsent([one for one, _ in known if one], sure=False)
        return answer((502, "没认出退回的内容。" + LEFT))
    clean = _clear(pid, tool, sum(text.count("\n") + 1 for _, text in known))  # 按键前是空的，框里只会是这次退回或翻出来的字
    if not clean:
        _log(pid, rid, "输入框没清干净，不补排")
        _hold(pane)
    if not whole_known:  # 没查到去向的几条：不当成已读走，也不敢补排，如实标未确认
        store.unsent([one for i, (one, _) in enumerate(known) if one and i not in got], sure=False)
    _return(store, api, pane, rid, expected, tool, answer, [known[i] for i in got], clean, GONE if whole_known else LOST_TRACK)
    _log(pid, rid, "取回" if any(known[i][0] == rid for i in got) else "已被读走", 退回=len(got), 队伍=len(known))


def _return(store, api, pane, rid, expected, tool, answer, back, clean, gone):
    """交还点中的那条，其余按原顺序补排；有一条没排上就停：它结果不明就标未确认，后面没动过的标没发出，不打乱顺序也不粘在一起。"""
    mine = next((text for one, text in back if one == rid), None)
    lost, result = [], None
    if mine is not None:
        body, files = split(mine)
        result = {"text": body, "files": files, "lost": lost, "note": "" if clean else LEFT}
        _done[rid] = (time.time(), expected, result)
        while len(_done) > KEEP_MAX:
            _done.popitem(last=False)
        store.forget(rid)
    reply = _reply(result) if result else (409, gone)
    if all(one for one, _ in back):  # 有终端里直接打的消息就等补排完再答：补不上要把原文一起交还
        answer(reply)
    going, maybe = clean, []
    for one, text in back:
        if one == rid:
            continue
        done = _again(store, api, pane, one, text, expected, tool) if going else "没发"
        going = done == "排上"
        if going:
            continue
        if one:
            store.unsent([one], sure=done == "没发")
        else:
            (lost if done == "没发" else maybe).append(text)
    if maybe and result:
        result["note"] = MAYBE + "\n".join(maybe)
    if not result and (lost or maybe):
        reply = (409, "；".join([gone] + ["另有终端里排的消息没能补排，原文：" + "\n".join(lost)] * bool(lost)
                                + [MAYBE + "\n".join(maybe)] * bool(maybe)))
    answer(_reply(result) if result else reply)


def _again(store, api, pane, one, text, expected, tool):
    """补排一条 -> "排上" / "没发" / "不明"（可能已送达，不能叫人重发）。只在输入框确实空着时写。"""
    if not _emptied(pane["id"], tool):
        _hold(pane)
        return "没发"
    try:
        code = store.requeue(api, pane, one, text)[0] if one else api.send(pane["id"], text, expected=expected)[0]
    except Exception:
        fail_log.note()
        code = 502
    left = not _emptied(pane["id"], tool)  # 忙时回 202 也可能字还没离开输入框：不等它走，补下一条就粘住或冲掉它
    if left:
        _hold(pane)
    if code == 202 and not left:
        return "排上"
    _log(pane["id"], one or "terminal", "补排失败", 状态=code)
    return "没发" if 400 <= code < 500 else "不明"
