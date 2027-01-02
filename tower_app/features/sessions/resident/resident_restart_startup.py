"""mods 选择框的精确识别与拒绝；只在启动/提示被该框阻塞时使用。"""
import re

from tower_app.features.sessions.resident.resident_restart_runtime import IDLE_STATES

QUESTION = "Turn on the mods Claude writes in this session?"
LABELS = {1: "How does this work?", 2: "Turn them on", 3: "Not now"}
NOT_NOW = 3
MOVES = {1: 2, 2: 1, 3: 0}
BLOCKED_STATES = frozenset({"blocked", "unknown"})
BORDERS = "│|╭╮╰╯─┌┐└┘▏▕ \t"
FOOTER = ("enter to select", "↑/↓ to navigate")  # 按小写比：2.1.357 起页脚改了大小写和顺序
OPTION = re.compile(r"^(?:❯\s*)?([1-9])\.\s*(\S.*)$")
IDENTITY = ("name", "pane", "session", "cwd")


def start_target(command):
    """只接受 herdr agent start 形态，返回 (name, pane)。"""
    try:
        if command[:3] != ["herdr", "agent", "start"]:
            return None
        index = command.index("--pane")
        name, pane = command[3], command[index + 1]
    except (IndexError, ValueError):
        return None
    return (name, pane) if name and pane else None


def _clean(line):
    return line.strip(BORDERS)


def _question_hits(lines):
    """问句允许终端折行；返回去重后的 (起行, 止行)。"""
    hits = {}
    for start in range(len(lines)):
        text = ""
        for end in range(start, min(start + 4, len(lines))):
            text = f"{text} {_clean(lines[end])}".strip()
            if text == QUESTION:
                hits[end] = max(start, hits.get(end, start))
                break
            if not QUESTION.startswith(text):
                break
    return sorted((start, end) for end, start in hits.items())


def _inside_fence(lines, start):
    """只看问句之前；更早已闭合的代码块不影响判断。"""
    opened = False
    for line in lines[:start]:
        if _clean(line).startswith(("```", "~~~")):
            opened = not opened
    return opened


def _fence_after(lines, footer):
    """首行非空若是围栏，说明问句可能处在屏外开启的引用块里。"""
    for line in lines[footer + 1:]:
        text = _clean(line)
        if text:
            return text.startswith(("```", "~~~"))
    return False


def _footer(lines, question_end):
    """导航标记必须在问句之后，且位于屏幕底部，避免把引用历史当活跃框。"""
    for end in range(question_end + 1, min(question_end + 41, len(lines))):
        text = _clean(lines[end]).lower()
        if all(marker in text for marker in FOOTER):
            tail = [i for i, line in enumerate(lines) if _clean(line)][-6:]
            return end if end in tail else None
    return None


def _options(lines):
    found = {}
    for line in lines:
        match = OPTION.match(_clean(line))
        if not match:
            continue
        number, label = int(match.group(1)), match.group(2).strip()
        if number in found:
            return None
        found[number] = (label, _clean(line).startswith("❯"))
    for number, label in LABELS.items():
        if found.get(number, ("", False))[0] != label:
            return None
    marked = [number for number, (_, selected) in found.items() if selected]
    return marked[0] if len(marked) == 1 and marked[0] in LABELS else None


def read_mods(system, pane):
    """问句/选项/唯一选中/导航标记齐全，且不在引用区，才返回选中项。"""
    lines = system.read_pane(pane).splitlines()
    hits = _question_hits(lines)
    if len(hits) != 1:
        return None
    start, question_end = hits[0]
    footer = _footer(lines, question_end)
    if footer is None or _inside_fence(lines, start) or _fence_after(lines, footer):
        return None
    if any(_clean(line).startswith(">") for line in lines[start:footer + 1]):
        return None
    marked = [line for line in lines[question_end + 1:footer]
              if _clean(line).startswith("❯")]
    if len(marked) != 1:
        return None
    # 选项框之后若还有输入符，说明当前活跃的是另一个框或普通输入。
    if any(_clean(line).startswith("❯") for line in lines[footer + 1:]):
        return None
    selected = _options(lines[question_end + 1:footer])
    return None if selected is None else {"selected": selected}


def _identity(system, name, pane=None):
    """pane 号可换代，只按 agent 名定位；缺字段时抛错并点名。"""
    agent = system.agent(name)
    session = agent.get("agent_session")
    value = session.get("value") if isinstance(session, dict) else None
    if pane is None:
        pane = agent.get("pane_id")
    cwd = agent.get("cwd")
    resolved = agent.get("pane_id")
    if agent.get("name") != name or agent.get("agent") != "claude":
        raise ValueError("常驻台身份不明确：agent 名或类型不符")
    if not isinstance(resolved, str) or not resolved or resolved != pane:
        raise ValueError("常驻台身份不明确：pane 号变动")
    if not isinstance(value, str) or not value:
        raise ValueError("常驻台身份不明确：会话 ID 为空")
    if not isinstance(cwd, str) or not cwd:
        raise ValueError("常驻台身份不明确：工作目录为空")
    return {"name": name, "pane": pane, "session": value,
            "cwd": cwd, "status": agent.get("agent_status"),
            "ready": agent.get("interactive_ready") is True}


def _same(system, identity):
    """恢复完成、发文本前：身份四字段不变且已 idle/done 就绪。"""
    try:
        current = _identity(system, identity["name"], identity["pane"])
    except ValueError:
        return False
    return (current is not None and current["status"] in IDLE_STATES
            and current["ready"]
            and all(current[key] == identity[key] for key in IDENTITY))


def _blocked(system, identity):
    """身份不变且仍阻塞，才说明旧界面仍是当前活跃框。"""
    current = _identity(system, identity["name"], identity["pane"])
    return (current is not None and current["status"] in BLOCKED_STATES
            and all(current[key] == identity[key] for key in IDENTITY))


def _wait_ready(system, identity):
    deadline = system.monotonic() + 30
    while True:
        current = _identity(system, identity["name"], identity["pane"])
        if current is None or any(
                current[key] != identity[key] for key in IDENTITY):
            return False
        if current["status"] in IDLE_STATES and current["ready"]:
            return True
        if system.monotonic() >= deadline:
            return False
        system.sleep(1)


def _wait_not_now(system, identity, pane):
    """导航渲染可能慢一帧；只读轮询到 Not now，不重发按键。"""
    deadline = system.monotonic() + 2
    while True:
        state = read_mods(system, pane)
        if state is None or not _blocked(system, identity):
            return None
        if state["selected"] == NOT_NOW:
            return state
        if system.monotonic() >= deadline:
            return None
        system.sleep(1)


def recover_mods(system, name, pane=None, identity=None):
    """识别到本机 mods 框时只选择 Not now；任何不确定都安全失败。"""
    try:
        if identity is None:
            identity = _identity(system, name, pane)
        if identity["status"] not in BLOCKED_STATES:
            return False
        pane = identity["pane"]
        if not _blocked(system, identity):
            return False
        state = read_mods(system, pane)
        if state is None or state["selected"] not in MOVES:
            return False
        if not _blocked(system, identity):
            return False
        for _ in range(MOVES[state["selected"]]):
            system.call("agent", "send-keys", name, "down")
            if not _blocked(system, identity):
                return False
        state = _wait_not_now(system, identity, pane)
        if state is None:
            return False
        system.call("agent", "send-keys", name, "Enter")
        return _wait_ready(system, identity)
    except (ValueError, TimeoutError):
        return False


def _recover_or_raise(system, identity):
    if not recover_mods(system, identity["name"], identity["pane"], identity):
        raise ValueError("mods 选择框未确认拒绝且就绪，未发送提示")


def prompt_after_startup(system, name, text):
    """未知/阻塞状态先精确拒绝选框，避免把文本投进对话框。"""
    identity = _identity(system, name)
    if identity["status"] in BLOCKED_STATES:
        _recover_or_raise(system, identity)
        if not _same(system, identity):
            raise ValueError("恢复后身份或就绪状态变化，未发送提示")
    try:
        system.call("agent", "prompt", name, text)
    except ValueError as error:
        # 只有 herdr 明确在写入前拒绝，才说明原 prompt 未投递。
        if getattr(error, "code", None) != "agent_blocked":
            raise
        current = _identity(system, name)
        if any(current[key] != identity[key] for key in IDENTITY):
            raise
        _recover_or_raise(system, current)
        if not _same(system, current):
            raise ValueError("恢复后身份或就绪状态变化，未发送提示")
        system.call("agent", "prompt", name, text)
