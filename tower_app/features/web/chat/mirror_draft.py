"""Claude 底部输入框识别：空串=确认空，None=未知；裁切掉上边框也能识别。
发送与撤销共用 pane 锁，防止镜像请求交叉写入终端。
"""
import re
import threading
import time
from weakref import WeakValueDictionary

RULE = re.compile(r"^\s*─{8,}(?: [^─]{1,40} ─+)?\s*$")  # 有会话名时上框嵌着「 名字 」
FOOT = re.compile(r"^\s*(?:\[[^]\n]+\]|[⏵◐◑◒◓])")
PROMPT = re.compile(r"^[❯>]\s?(.*)$")
GHOST = re.compile(r"\x1b\[2m.*?(?:\x1b\[(?:0|22)?m|$)")  # Claude 输入框里灰色的建议/占位字（dim），不是用户打的字
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_locks = WeakValueDictionary()
_undone = {}  # pane -> 最近一次网页撤回的时刻；撤回后终端可能残留原话
# pane -> {"sid","agent","text","at"}：**本页回退**把哪条原文预填进了终端输入框。
# 只有它能证明「输入框里这坨字是回退带来的、可以清」，别人打的草稿一律不算。
_typed = {}
_lock_guard = threading.Lock()
_sent = {}  # pane -> (最近一次本页发进去的原文, 时刻)：忙会话的输入框里挂着它 = 回车还排在渲染后面
IMG_TAG = re.compile(r"\[Image #\d+\]")


def pane_lock(pid):
    with _lock_guard:
        lock = _locks.get(pid)
        if lock is None:
            lock = _locks[pid] = threading.RLock()
        return lock


def mark_undo(pid):
    _undone[pid] = time.time()


def recent_undo(pid, within=600):
    return time.time() - _undone.get(pid, 0) < within


def mark_typed(pid, text, pane=None):
    """登记本页回退预填的原文；绑定 pid + sid/agent，会话换了就自动作废。"""
    reg = {"sid": (pane or {}).get("sid"), "agent": (pane or {}).get("agent"),
           "text": text or "", "at": time.time()}
    with _lock_guard:
        _typed[pid] = reg
    return reg


def typed(pid, pane=None, within=3600):
    """-> 这个 pane 还欠着的那份回退预填（pane 变了或过期就返回 None）。"""
    with _lock_guard:
        reg = _typed.get(pid)
    if not reg or time.time() - reg["at"] > within:
        return None
    if pane is not None and (pane.get("sid") != reg["sid"] or pane.get("agent") != reg["agent"]):
        return None
    return reg


def clear_typed(pid):
    with _lock_guard:
        _typed.pop(pid, None)


def may_clear(pid, box, pane=None):
    """输入框这坨字是不是可以清：只认本页回退登记过的那份原文（含用户在它后面续写的）。
    来源不明一律 False —— 别人没发完的字不能碰。"""
    reg = typed(pid, pane)
    if not reg or not reg["text"] or box is None:
        return False
    want, got = reg["text"].strip(), box.strip()
    return bool(got) and (got == want or got.startswith(want))


def busy(screen):
    """会话正在跑：页脚（最后一条下边框以下）有 esc to interrupt。对话区里的同名字面、弹框画面不算。"""
    lines = [ANSI.sub("", ln) for ln in (screen or "").splitlines()]
    if any(re.search(r"Enter to select|Esc to cancel", ln, re.I) for ln in lines):
        return False
    rules = [i for i, ln in enumerate(lines) if RULE.match(ln)]
    return bool(rules) and any("esc to interrupt" in ln for ln in lines[rules[-1] + 1:])


def mark_sent(pid, text):
    with _lock_guard:
        _sent[pid] = (text or "", time.time())


def attach_norm(text):
    """带附件的消息和它在输入框里的样子对得上：去掉 [Image #N] 占位和路径行（终端把路径换成了占位），再去空白。"""
    lines = [ln for ln in IMG_TAG.sub("", text or "").splitlines() if not ln.strip().startswith("/")]
    return "".join("".join(lines).split())


def own_sent(pid, box, within=180):
    """输入框里的字是不是我们刚发的那条（去掉 [Image #N]、路径行、空白后：两边都≥40 字比前 40 字，否则整段全等）。"""
    with _lock_guard:
        reg = _sent.get(pid)
    if not reg or time.time() - reg[1] > within:
        return False
    a, b = attach_norm(reg[0]), attach_norm(box)
    if not a or not b:
        return False
    if len(a) >= 40 and len(b) >= 40:  # 两边都够长才比前 40 字（长稿/带图稿）；短的必须整段全等，免得半截草稿被当成上一条
        return a[:40] == b[:40]
    return a == b


def msg(name):
    return f"{'总管' if name == '总管' else '这个会话'}在 Mac 终端的输入框里还留着一段没发出的字。请到 Mac 终端里按回车发出，或删掉这段字，再回来发送"


def input_text(screen):
    """只认最后下边框紧邻的 ❯ 输入及缩进续行；缺框/缺提示符/读屏失败返回 None。
    screen 可带 ANSI（--ansi 读屏）：提示符行上灰色的建议字不算草稿。"""
    lines = [ANSI.sub("", GHOST.sub("", ln) if PROMPT.match(ANSI.sub("", ln)) else ln) for ln in (screen or "").splitlines()]
    rules = [i for i, ln in enumerate(lines) if RULE.match(ln)]
    if not rules:
        return None
    end = rules[-1]
    foot = next((ln for ln in lines[end + 1:] if ln.strip()), "")
    if foot and not FOOT.match(foot):
        return None
    start = rules[-2] + 1 if len(rules) > 1 else 0
    prompts = [i for i in range(start, end) if PROMPT.match(lines[i])]
    if len(prompts) != 1:
        return None
    i = prompts[-1]
    # 旧对话也可能有横线；上框被裁切时，用终端状态栏确认这是底部输入区。
    if any(ln.strip() for ln in lines[start:i]) and not FOOT.match(foot):
        return None
    tail = lines[i + 1:end]
    if any(ln.strip() and not ln[:1].isspace() for ln in tail):
        return None
    box = [PROMPT.match(lines[i]).group(1).strip()] + [ln.strip() for ln in tail]
    return "\n".join(ln for ln in box if ln)


def has_draft(screen):
    return bool(input_text(screen))


def draft_text(screen):
    """兼容回退流程；发送和撤销须用 input_text 区分未知与空。"""
    return input_text(screen) or ""
