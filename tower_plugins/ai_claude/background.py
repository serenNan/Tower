"""Claude Code 长命令转后台与底栏计数：只读识别，转后台前在 pane 锁内重新核对。"""
import re
import subprocess

import tower_app.features.web.chat.mirror_draft as mirror_draft

ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
RUN = re.compile(r"^\s*(?:[●⏺]\s*)?Running\s+(.+?)\s*[·•]\s*(.+?)\s*$")
DURATION = re.compile(r"(?=\d)(?:(?:\d+h\s*)?(?:\d+m\s*)?(?:\d+(?:\.\d+)?s)?|\d{1,2}:\d{2}(?::\d{2})?)$")
TAIL_ELAPSED = re.compile(r"\s*\(\s*(?:\d+h\s*)?(?:\d+m\s*)?\d+(?:\.\d+)?s\s*\)$")
HINT = re.compile(r"^\s*\(?ctrl\+b to run in background\)?\s*$", re.I)
BLOCK = re.compile(r"^\s*(?:[●⏺❯]|─{8,})")
COMMAND = re.compile(r"^\s*[⎿└]\s*\$\s*(.+)$")
FOOT = re.compile(r"(?:·|←)\s*(\d+)\s+(shells?|(?:local\s+)?agents?)\b")


def parse(screen):
    """同一个 Running 块的时长、后台提示 -> 命令首行；别把历史输出拼成当前提示。"""
    lines = ANSI.sub("", screen or "").splitlines()
    starts = [i for i, line in enumerate(lines) if re.match(r"^\s*(?:[●⏺]\s*)?Running\b", line)]
    if not starts:
        return None
    i = starts[-1]
    head = RUN.match(lines[i])
    elapsed = head[2].rstrip("…").removesuffix("...").strip() if head else ""  # 新版终端的时长后面带省略号
    if not head or not DURATION.fullmatch(elapsed):
        return None
    if any(re.match(r"^\s*[●⏺]", line) for line in lines[i + 1:]):
        return None  # 后面已经有新输出块；底部输入框和横线不算新块。
    command = head[1].rstrip("…").removesuffix("...").strip()
    for line in lines[i + 1:i + 81]:
        if BLOCK.match(line):
            return None
        full = COMMAND.match(line)
        if full:
            command = TAIL_ELAPSED.sub("", full[1].strip())  # 新版终端命令行末尾带「(4m 20s)」
        if HINT.match(line):
            return {"command": command, "elapsed": elapsed} if command else None
    return None


def footer_counts(screen):
    """终端最底下状态行的「· 1 shell」「← 3 agents」→ {shells, agents}；只认最后 4 个非空行，聊天正文里的同样字样不算。"""
    lines = [x for x in ANSI.sub("", screen or "").splitlines() if x.strip()][-4:]
    n = {"shells": 0, "agents": 0}
    for m in FOOT.finditer("\n".join(lines)):
        n["shells" if m[2].startswith("shell") else "agents"] = int(m[1])
    return n if n["shells"] or n["agents"] else None


def footer(pane):
    import tower_app.features.web.core.mirror_approve as appr
    return footer_counts(appr.read_screen(pane["id"], cached=True))


def state(pane):
    if not pane or pane.get("status") != "在跑":
        return None
    import tower_app.features.web.core.mirror_approve as appr
    data = parse(appr.read_screen(pane["id"], cached=True))
    if not data:
        return None
    from tower_app.features.web.core.mirror_mask import display
    return {**data, "command": display(data["command"])}


def run(pane):
    if pane.get("status") != "在跑":
        return 409, "命令已结束"
    import tower_app.features.web.core.mirror_approve as appr
    with mirror_draft.pane_lock(pane["id"]):
        if not parse(appr.read_screen(pane["id"])):
            return 409, "命令已结束"
        try:
            result = subprocess.run(["herdr", "pane", "send-keys", pane["id"], "ctrl+b"], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return 502, "herdr 没响应"
        if result.returncode != 0:
            return 502, "发送失败"
        appr.invalidate_screen(pane["id"])
        return 202, "已转后台"
