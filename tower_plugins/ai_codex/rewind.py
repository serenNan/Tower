"""mirror_rewind_codex.py — 终端 Codex（非桌面）的 rewind：走它自己的 TUI（Browsing transcript），不借 Claude 解析。

屏幕样本 /tmp/rewind-probe/samples/codex-*.txt（codex-cli 0.169.0，实测）：
- 空 composer 连按两次 esc 进入浏览；状态栏 `Browsing transcript · ↑↓/jk scroll · ←→/hl prompts · ⌃t details · ↵ rewind · esc back`
- 列表就是对话本身：用户消息行 `› `，助手回复 `• `；`←`/`h` 上一个 prompt，`→`/`l` 下一个
- 选中态是整行 ANSI 反色（`\\x1b[7m` + 背景色），只能用 `herdr pane read <pid> --format ansi` 读到；
  --source visible 的纯文本里没有高亮，所以**不能用可见条数猜全局下标**（长会话会选错消息）
- 做法：读 ANSI 认出当前选中的 prompt 原文 → 向旧走到头、再向新走到底，每一步都读屏复核身份 →
  目标全文唯一匹配才按 `↵`；认不出、对不上、键没生效一律 409，不盲按确认
- `↵` 后屏幕出现 `• Conversation reverted to this point. File changes are unchanged.` 才算成功
- `esc` 退出浏览，对话不变
"""
import json
import re
import subprocess
import time

import tower_app.features.web.chat.mirror_draft as mirror_draft
from tower_plugins.ai_codex import switch as mirror_model_codex

BAR = "Browsing transcript"
REVERTED = re.compile(r"^\s*•\s+Conversation\s+reverted\s+to\s+this\s+point\.\s+File\s+changes\s+are\s+unchanged\.\s*$", re.M)
NARROW_BARS = {"Browsing · esc", "Browsing · esc back", "Browsing · ↵ rewind · esc back",
               "Browsing · ↑↓/jk ←→/hl · ↵ rewind · esc",
               "Browsing · ↑↓/jk ←→/hl · ⌃t details · ↵ rewind · esc back"}
PROMPT = re.compile(r"^\s*›\s+(\S.*)$")
PLACEHOLDER = "Ask Codex to do anything"
ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")
MAX_STEPS = 200  # 单向遍历上限；超了说明认不出会话结构，直接 409，不硬猜


def _strip(s):
    return ANSI.sub("", s or "")


def browsing(screen):
    """屏幕是不是 transcript 浏览模式（以底部状态栏为准，不凭列表形状猜）。带不带 ANSI 都认。"""
    lines = _strip(screen).rstrip().splitlines()
    footer = lines[-1].strip() if lines else ''
    if footer in NARROW_BARS:
        return selected(screen) is not None
    return (footer.startswith((BAR + ' · ', 'Browsing · ')) and '←→/hl prompts' in footer
            and '↵ rewind' in footer and footer.endswith('esc back'))


def reverted(screen):
    return not browsing(screen) and bool(REVERTED.search(_strip(screen)))


def prompts(screen):
    """浏览屏 -> 用户消息列表（屏幕顺序，旧到新）；不是浏览模式或无条目返回 None。
    `sel` 直接取该行自己的 ANSI 反色，不靠文本配对。"""
    if not browsing(screen):
        return None
    out = []
    for ln in (screen or "").splitlines():
        m = PROMPT.match(_strip(ln).rstrip())
        if not m or m.group(1).strip() == PLACEHOLDER:
            continue
        out.append({"i": len(out), "text": m.group(1).strip(), "sel": "\x1b[7m" in ln, "cur": False})
    return out or None


def selected(screen):
    """当前被反色选中的 prompt 原文；认不出（没反色行 / 反色行不是 prompt）返回 None。"""
    for ln in (screen or "").splitlines():
        if "\x1b[7m" not in ln:
            continue
        m = PROMPT.match(_strip(ln).rstrip())
        if m and m.group(1).strip() != PLACEHOLDER:
            return m.group(1).strip()
    return None


def _read_ansi(pid):
    """带反色属性的整屏；读不到返回 None。"""
    try:
        r = subprocess.run(["herdr", "pane", "read", pid, "--format", "ansi", "--source", "visible"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _keys(pid, *keys):
    try:
        return subprocess.run(["herdr", "pane", "send-keys", pid, *keys], capture_output=True, text=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _wait(pid, pred, tries=6):
    for _ in range(tries):
        s = _read_ansi(pid)
        if pred(s):
            return s
        time.sleep(0.35)
    return None


def _move(pid, key):
    """按一次方向键 → ("moved"|"same"|"lost", 新的选中原文)。
    same = 两次按键后选中原文都没变（到列表一端或键没生效）。"""
    s = _read_ansi(pid)
    if not browsing(s):
        return "lost", None
    before = selected(s)
    if before is None:
        return "lost", None
    for _ in range(2):  # 键偶尔丢，同一个键最多补一次
        if not _keys(pid, key):
            return "lost", None
        for delay in (0, 0.05, 0.15, 0.35, 0.85):
            if delay:
                time.sleep(delay)
            nxt = _read_ansi(pid)
            if not browsing(nxt):
                return "lost", None
            now = selected(nxt)
            if now is None:
                return "lost", None
            if now != before:
                return "moved", now
    return "same", before


def open_menu(pane):
    if pane.get("status") in ("在跑", "等确认"):
        return 409, "会话在跑或在等确认，先停下再按 Esc"
    pid = pane["id"]
    with mirror_draft.pane_lock(pid):
        before = _read_ansi(pid)
        if browsing(before):
            return 409, "终端已经打开回退列表，请先退出列表"
        draft = mirror_model_codex.input_text(before)
        if draft is None:
            return 409, "无法确认终端输入框状态，未回退"
        if draft:
            return 409, "终端输入框里有草稿，请先保存或移走草稿再回退"
        if not _keys(pid, "esc", "esc"):
            return 502, "发送失败"
        s = _wait(pid, browsing)
        items = prompts(s)
        if items:
            return 200, json.dumps({"level": "list", "kind": "codex", "items": items, "up": False, "down": False})
        if browsing(_read_ansi(pid)):
            _keys(pid, "esc")
        return 409, "没认出 Codex 的回退浏览，请到终端处理"


def pick(pane, key, limit=MAX_STEPS):
    """按原文回退。全程用 ANSI 选中态逐键复核，不按可见条数推下标。"""
    if not isinstance(key, str) or not key:
        return 400, "bad request"
    target = key.strip()
    pid = pane["id"]
    with mirror_draft.pane_lock(pid):
        s = _read_ansi(pid)
        if not browsing(s):
            return 409, "回退浏览已经不在了"
        cur = selected(s)
        if cur is None:
            return 409, "读不到 Codex 的选中行（选中态只在 ANSI 反色里），请到终端处理"

        back = [cur]  # 当前 -> 最旧
        for _ in range(limit):
            st, txt = _move(pid, "left")
            if st == "lost":
                return 409, "移动过程中退出了回退浏览，没有确认"
            if st == "same":
                break
            back.append(txt)
        else:
            return 409, "会话太长，向旧走不到头，请到终端处理"

        # 现在停在最旧一条，向新走到底；途中用「向旧走时记下的顺序」逐步核对身份
        order = list(reversed(back))
        seen = [order[0]]
        for _ in range(limit):
            st, txt = _move(pid, "right")
            if st == "lost":
                return 409, "移动过程中退出了回退浏览，没有确认"
            if st == "same":
                break
            if len(seen) < len(order) and txt != order[len(seen)]:
                return 409, "按键后的选中行和预期不一致，请到终端核对"
            seen.append(txt)
        else:
            return 409, "会话太长，向新走不到头，请到终端处理"

        # 「走不动」有两种：真的只有一条，或方向键被吞了。屏上还有别的 prompt 就说明是后者
        n_vis = len(prompts(_read_ansi(pid)) or [])
        if len(seen) == 1 and n_vis > 1:
            return 409, "方向键没生效，没能遍历对话，未确认，请到终端处理"

        hits = [i for i, t in enumerate(seen) if t == target]
        if not hits:
            return 409, "这条消息不在当前对话分支里，请到终端处理"
        if len(hits) > 1:
            return 409, "这条消息在对话里出现不止一次，无法确定选哪条，请到终端处理"

        # 从最旧一条往新移到目标，逐键核对落在预期的原文上
        for i in range(len(seen) - 1, hits[0], -1):
            st, txt = _move(pid, "left")
            if st != "moved" or txt != seen[i - 1]:
                return 409, "移到目标时选中行对不上，未确认，请到终端处理"

        s = _read_ansi(pid)
        if not browsing(s) or selected(s) != target:
            return 409, "没能确认选中就是目标消息，未确认，请到终端处理"
        if prompts(s) and sum(1 for x in prompts(s) if x["sel"]) != 1:
            return 409, "屏幕上同时有多条被选中，未确认，请到终端处理"
        if not _keys(pid, "enter"):
            return 502, "发送失败"
        if not _wait(pid, reverted):
            return 409, "没看到回退确认，请到终端核对"
        return 200, json.dumps({"done": True, "text": target, "label": "Restore conversation"})


def cancel(pane):
    pid = pane["id"]
    with mirror_draft.pane_lock(pid):
        if browsing(_read_ansi(pid)):
            _keys(pid, "esc")
    return 200, json.dumps({"ok": True})
