"""mirror_rewind.py — 网页双击 Esc 的 rewind（POST /s/<pane>/rewind {"op": open|pick|act|cancel}）。
屏幕样本见 tests/fixtures/claude_rewind_*.txt（实测）：第一层是消息列表（每条后跟一行代码改动摘要，最后一项 (current)），
第二层是动作菜单（Restore conversation / Summarize from here / Summarize up to here / Never mind）。
每次发键前重新读屏复核；Restore code 类动作不开放（403，不发键）；认不出菜单一律不乱按，只在屏幕确认菜单还开着时发一个 esc。"""
import json
import re
import subprocess
import time

import tower_app.features.web.chat.mirror_draft as mirror_draft
import tower_app.features.web.chat.mirror_branch as mirror_branch
import tower_app.features.web.chat.mirror_undo as mirror_undo
from tower_app.features.web.core.mirror_approve import read_screen

DETAIL = re.compile(r"^(No code changes|\S.*\s\+\d+\s+-\d+|\d+ files? changed.*)$")
# 提示文字各版本不一样：2.1.357 起页脚改小写、前面多了方向键说明，第二层标题去掉了 Confirm you want to
FOOT = re.compile(r"(?:↑/↓ to navigate · )?enter to continue · esc to\b", re.I)  # 从行首认整句：消息原文里也可能有 enter to continue
HEAD = re.compile(r"(?:Confirm you want to restore|Restore) to the point before you sent")
OPT = re.compile(r"^(❯)?\s*(\d)\.\s+(.+?)\s*$")


def _lines(screen):
    return [ln.strip() for ln in (screen or "").splitlines()]


def parse_menu(screen):
    """读屏 -> {"level":"list",items,up,down} / {"level":"action",text,opts,sel}；不是 rewind 菜单返回 None。"""
    ls = _lines(screen)
    if "Rewind" not in ls:
        return None
    rest = ls[ls.index("Rewind") + 1:]
    if any(HEAD.match(x) for x in rest):
        return _action(rest)
    if any(FOOT.match(x) for x in rest):
        return _list(rest)
    return None


def _list(rest):
    start = next((i for i, x in enumerate(rest) if x.startswith("Restore the code")), None)
    end = next(i for i, x in enumerate(rest) if FOOT.match(x))
    if start is None:
        return None
    items, up, down = [], False, False
    for x in (x for x in rest[start + 1:end] if x):
        if x.startswith("↑") and "more" in x:
            up = True
        elif x.startswith("↓") and "more" in x:
            down = True
        else:
            sel = x.startswith("❯")
            x = x.lstrip("❯").strip()
            last = items[-1] if items else None
            if x == "(current)":
                items.append({"text": x, "code": "", "sel": sel, "cur": True})
            elif last and not last["cur"] and not last["code"] and not sel and DETAIL.match(x):
                last["code"] = x
            elif last and not last["cur"] and not last["code"] and not sel:
                last["text"] += "\n" + x  # 长消息折行：详情行出现前都算同一条
            else:
                items.append({"text": x, "code": "", "sel": sel, "cur": False})
    items = [{"i": i, **x} for i, x in enumerate(items)]
    return {"level": "list", "items": items, "up": up, "down": down} if items else None


def _action(rest):
    quote = [x[1:].strip() for x in rest if x.startswith("│")]
    if quote and re.match(r"^\(.*ago\)$", quote[-1]):
        quote.pop()
    opts, sel = [], None
    for x in rest:
        m = OPT.match(x)
        if m:
            opts.append({"n": int(m[2]), "t": m[3], "ok": "code" not in m[3].lower()})
            if m[1]:
                sel = int(m[2])
    return {"level": "action", "text": "\n".join(quote), "opts": opts, "sel": sel} if len(opts) >= 2 and sel else None


def _keys(pid, *keys):
    try:
        return subprocess.run(["herdr", "pane", "send-keys", pid, *keys], capture_output=True, text=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _guard(pane):
    if not pane:
        return 404, "找不到这个会话"
    if pane.get("agent") != "claude":
        return 403, "只支持 claude 会话"
    return None


def _ok(d):
    return 200, json.dumps(d)


def _wait_menu(pid, level, tries=6):
    for _ in range(tries):
        m = parse_menu(read_screen(pid))
        if m and m["level"] == level:
            return m
        time.sleep(0.35)
    return None


def _move(pid, cur, want, pos):
    """把光标从第 cur 个挪到第 want 个（pos 是可见项顺序），挪不动返回 False。"""
    d = pos.index(want) - pos.index(cur)
    return not d or _keys(pid, *(["down"] * d if d > 0 else ["up"] * -d))


def open_menu(pane):
    bad = _guard(pane)
    if bad:
        return bad
    if pane.get("status") in ("在跑", "等确认"):
        return 409, "会话在跑或在等确认，先停下再双击 Esc"
    pid = pane["id"]
    if not _keys(pid, "esc", "esc"):
        return 502, "发送失败"
    m = _wait_menu(pid, "list")
    if m:
        return _ok(m)
    s = read_screen(pid) or ""
    if "Rewind" in _lines(s) and re.search(r"\besc to (?:cancel|go back)\b", s, re.I):
        _keys(pid, "esc")
    return 409, "没认出 rewind 菜单，请到 Mac 上处理"


def pick(pane, text):
    bad = _guard(pane)
    if bad:
        return bad
    if not isinstance(text, str):
        return 400, "bad request"
    pid = pane["id"]
    m = parse_menu(read_screen(pid))
    if not m or m["level"] != "list":
        return 409, "rewind 菜单已经不在了"
    want = next((x for x in m["items"] if x["text"] == text and not x["cur"]), None)
    cur = next((x for x in m["items"] if x["sel"]), None)
    if not want or not cur:
        return 409, "这条消息已不在菜单里，请重新打开"
    if not _move(pid, cur["i"], want["i"], [x["i"] for x in m["items"]]):
        return 502, "发送失败"
    m2 = parse_menu(read_screen(pid))
    if not (m2 and m2["level"] == "list" and any(x["sel"] and x["text"] == text for x in m2["items"])):
        return 409, "光标没停在这条消息上，没有继续"
    if not _keys(pid, "enter"):
        return 502, "发送失败"
    a = _wait_menu(pid, "action", 4)
    return _ok(a) if a else (409, "没认出下一层菜单，请到 Mac 上处理")


def act(pane, n):
    bad = _guard(pane)
    if bad:
        return bad
    if type(n) is not int or not 1 <= n <= 9:
        return 400, "bad request"
    pid = pane["id"]
    m = parse_menu(read_screen(pid))
    o = next((x for x in m["opts"] if x["n"] == n), None) if m and m["level"] == "action" else None
    if not o:
        return 409, "动作菜单已经不在了"
    if not o["ok"]:
        return 403, "还原代码的动作请到 Mac 上操作"
    if not _move(pid, m["sel"], n, [x["n"] for x in m["opts"]]):
        return 502, "发送失败"
    m2 = parse_menu(read_screen(pid))
    if not (m2 and m2["level"] == "action" and m2["sel"] == n and m2["text"] == m["text"]
            and any(x["n"] == n and x["t"] == o["t"] for x in m2["opts"])):
        return 409, "光标没停在这个动作上，没有继续"
    point = mirror_branch.capture(pane, m["text"]) if o["t"] == "Restore conversation" else None
    if not _keys(pid, "enter"):
        return 502, "发送失败"
    result = _after(pid, o["t"])
    if result[0] == 200:
        mirror_branch.confirm(point)
    return result


def _after(pid, label):
    """确认后：屏幕若还停在菜单 -> 409；输入框里有字（回退到的那条原话）-> 取走并清终端。"""
    box, s = "", None
    for _ in range(4):
        time.sleep(0.4)
        s = read_screen(pid)
        box = mirror_draft.draft_text(s)
        if box:
            break
    if not s:
        return 409, "读不到终端，无法确认是否回退，请到 Mac 上处理"
    if parse_menu(s):
        return 409, "终端还停在菜单里，请到 Mac 上处理"
    if box and not _clear_box(pid):
        return 409, "终端输入框没清掉，请到 Mac 上处理"
    return _ok({"done": True, "text": box, "label": label})


def _clear_box(pid):
    """清草稿后还要有可读屏幕；读取失败不能被当成空输入框。"""
    screens = []

    def read(pid):
        s = read_screen(pid)
        screens.append(s)
        return s

    return (mirror_undo.clear_box(pid, read) and bool(screens and screens[-1])
            and not parse_menu(screens[-1]))


def cancel(pane):
    bad = _guard(pane)
    if bad:
        return bad
    for _ in range(2):
        if not parse_menu(read_screen(pane["id"])):
            break
        _keys(pane["id"], "esc")
        time.sleep(0.3)
    return _ok({"ok": True})
