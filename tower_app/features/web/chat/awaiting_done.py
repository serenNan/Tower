"""awaiting_done.py — 「在等你」的「完成」清单：用户在网页上划掉一件，不通知会话。
存 .local/aw-done.json，内容 {会话号: {条目键: 划掉的时刻}}；只存哈希，不存正文。路径调用时读 TOWER_AW_DONE（测试隔离用）。
同一件＝去掉编号、折叠空白后的整句相同：会话下一轮原样再写仍算已完成；哪一轮收尾没列它，标记就作废（keep），再提算新的一件。
作废有两处：写状态文件时（settle）；看板服务后台轮询时按停下来的会话的收尾正文（sweep），管住没有状态文件的 Codex 和收尾没写 AWAITING 的一轮。
写状态文件时按清单过滤，看板、会话列表、语音助手读的就是过滤后的；聊天页拿 marks 的键自己收起。"""
import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path

from tower_app.features.web.chat import awaiting_items
from tower_app.features.web.core import fail_log, safe_save

ROOT = Path(__file__).resolve().parents[4]
TTL, PER_SESSION = 3 * 86400, 40
KEY = re.compile(r"[0-9a-f]{12}")
MARKDOWN = re.compile(r"[`*_]")
_cache = (None, {})  # (路径, 文件修改时刻) -> 整份清单：轮询每轮都读，没变就不重新解析


def path():
    """和状态目录放在一起。目录自己算，不导入 board_status：收尾钩子正是它，单独载入时也不在导入路径里。"""
    status = Path(os.environ.get("TOWER_BOARD_STATUS_DIR") or ROOT / ".local/board-status")
    return Path(os.environ.get("TOWER_AW_DONE") or status.parent / "aw-done.json")


def key(text):
    """加粗、代码这类记号不算进去：页面拿的是原文，手机提醒拿的是去掉记号的，两边得认成同一件。"""
    words = MARKDOWN.sub("", awaiting_items.LINE.sub("", text, count=1)).split()
    return hashlib.sha1(" ".join(words).encode()).hexdigest()[:12]


def _load():
    global _cache
    p = path()
    try:
        sig = str(p), p.stat().st_mtime_ns
        if _cache[0] != sig:
            data = json.loads(p.read_text(encoding="utf-8"))
            _cache = sig, data if isinstance(data, dict) else {}
        return _cache[1]
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        fail_log.note()
        return {}


def marks(sid):
    """这个会话已划掉、还没过期的键。"""
    row = _load().get(sid or "")
    return {k for k, at in row.items() if time.time() - at < TTL} if isinstance(row, dict) else set()


def _update(sid, change):
    """锁内读、改、写；change(该会话的 {键: 时刻}) 返回新的一份。顺手清掉过期的。"""
    p, now = path(), time.time()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_name(p.name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = {s: live for s, row in _load().items() if (live := {k: at for k, at in row.items() if now - at < TTL})}
        row = dict(sorted(change(data.pop(sid, {})).items(), key=lambda kv: -kv[1])[:PER_SESSION])
        safe_save.write(p, json.dumps(data | ({sid: row} if row else {})))


def keep(sid, items):
    """这一轮收尾列了 items：不在里面的标记作废。"""
    keys = {key(x) for item in items for x in _parts(item)}
    if marks(sid) - keys:
        _update(sid, lambda row: {k: at for k, at in row.items() if k in keys})


def _parts(item):
    return awaiting_items.split(item) or [item]  # 「AWAITING: 1. 甲 2. 乙」写在一行时，页面拆成两件，这里也按两件算


def still_open(items, done):
    """去掉已划掉的；一行里写了几件的只去掉那一件。"""
    out = []
    for item in items:
        parts = _parts(item)
        left = [x for x in parts if key(x) not in done]
        if left:
            out.append(item if len(left) == len(parts) else " ".join(left))
    return out


def settle(sid, st, closing=False):
    """写状态文件前：awaiting_items / awaiting 换成没划掉的，原文留在 awaiting_raw（撤销和推送判重用）。
    closing=这次的正文写了 AWAITING，借机作废没再列出的标记。"""
    raw = st.pop("awaiting_raw", None) or st.get("awaiting_items") or []
    if closing:
        keep(sid, raw)
    was_open, left = bool(st.get("awaiting_items")), still_open(raw, marks(sid))
    if left == st.get("awaiting_items") == raw:
        return
    st.update(awaiting_items=left, awaiting="；".join(left)[:80])
    if left != raw:
        st["awaiting_raw"] = raw
    if not left and st.get("state") == "等用户":
        st["state"] = "完成"
    elif left and not was_open and st.get("state") == "完成":
        st["state"] = "等用户"


def mark(sid, k, on):
    """划掉 / 撤销一件，并让状态文件立刻跟上（没有状态文件的会话只记清单）。"""
    import board_status
    _update(sid, lambda row: {**{x: at for x, at in row.items() if x != k}, **({k: time.time()} if on else {})})
    folder = board_status.status_dir()
    file = folder / f"{sid}.json"
    for _ in range(3):  # 会话恰好这时收尾、换了新内容：重读再改，别用旧的盖回去
        try:
            before = file.stat().st_mtime_ns
            st = json.loads(file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        if file.stat().st_mtime_ns == before:
            return board_status.save(folder, sid, st)


def sweep(panes, final_text):
    """后台轮询：停着的会话按收尾正文作废没再列出的标记；没划过东西的会话不读正文。
    final_text(pane) 取不到正文给空串：不动。"""
    import board_status
    touched = _load()
    for pane in panes:
        sid = pane.get("sid")
        if sid in touched and pane.get("status") not in ("在跑", "等确认") and (text := final_text(pane)):
            keep(sid, board_status.parse_awaiting(text))


def stamp(sid):
    """并进聊天页长轮询的 token：别的设备划掉一件，这边立刻跟上。"""
    return ",".join(sorted(marks(sid)))


def post(pane, body):
    """POST /s/<pane>/aw-done：{"key": 条目键, "on": 划掉还是撤销} -> (状态码, JSON)。"""
    if not (isinstance(body, dict) and set(body) == {"key", "on"} and isinstance(body["key"], str)
            and KEY.fullmatch(body["key"]) and isinstance(body["on"], bool)):
        return 400, json.dumps({"error": "bad request"})
    sid = (pane or {}).get("sid")
    if not sid:
        return 404, json.dumps({"error": "找不到这个会话"}, ensure_ascii=False)
    mark(sid, body["key"], body["on"])
    print(f"[aw-done] pane={pane['id']} key={body['key']} on={body['on']}", flush=True)
    return 200, json.dumps({"done": sorted(marks(sid))})
