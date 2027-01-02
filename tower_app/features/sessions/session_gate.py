"""往会话里送话前先叫醒它；会话睡着时，在它的终端里放一个守门脚本，打进来的字不会当命令跑。"""
import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

from tower_app.features.sessions import session_wake

GATE = Path(__file__).with_name("asleep.sh")
PROMPTS = ("❯", "$", "%", "#", "➜", ">")
KEYS = re.compile(r"\x1b(?:\[[0-9;?]*[A-Za-z~]|O.)|[\x00-\x08\x0b-\x1f]")  # 方向键之类，不是字


def process_info(pane, run=subprocess.run):
    """终端里此刻在跑什么；问不出来返回 None。"""
    try:
        r = session_wake._herdr(["pane", "process-info", "--pane", pane], timeout=10, run=run)
        info = json.loads(r.stdout)["result"]["process_info"] if r.returncode == 0 else None
        return info if isinstance(info, dict) else None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def at_shell(info):
    return bool(info and info.get("shell_pid")) and info.get("foreground_process_group_id") == info["shell_pid"]


def gated(info):
    return any(GATE.name in " ".join(p.get("argv") or ()) for p in (info or {}).get("foreground_processes") or ())


def _untouched(pane, run):
    """命令行上什么都没打：最后一行就停在提示符上。认不出的提示符当成打了字。"""
    try:
        r = session_wake._herdr(["pane", "read", pane, "--source", "visible"], timeout=10, run=run)
    except (OSError, subprocess.SubprocessError):
        return False
    lines = [line.rstrip() for line in r.stdout.splitlines() if line.strip()] if r.returncode == 0 else []
    # 提示符只该有一个：「demo % echo a >」也以提示符的字结尾，但那是打了一半的命令
    return bool(lines) and lines[-1].endswith(PROMPTS) and sum(map(lines[-1].count, PROMPTS)) == 1


def shut(pane, run=subprocess.run, sleep_fn=time.sleep, tries=1, careful=False):
    """放上守门脚本并记下它守着哪个命令行 -> 守住了没有；终端里还跑着别的就不动。

    助手刚退出时命令行要过一会儿才空，多问几次（tries）。careful：可能有人正用着这个命令行，打了字就不放。
    """
    for left in range(tries, 0, -1):
        info = process_info(pane, run)
        if gated(info) or at_shell(info) or left == 1:
            break
        sleep_fn(0.3)
    if not gated(info):
        if not at_shell(info) or careful and not _untouched(pane, run):
            return False
        root = Path(__file__).resolve().parents[3]
        try:
            if not careful:
                session_wake._herdr(["pane", "send-keys", pane, "ctrl+u"], timeout=5, run=run)
            r = session_wake._herdr(["pane", "run", pane, " " + shlex.join(["/bin/bash", str(GATE), pane, sys.executable, str(root)])], timeout=10, run=run)
        except (OSError, subprocess.SubprocessError):
            return False
        if r.returncode != 0:
            return False
    session_wake.note_gate(pane, info["shell_pid"])
    return True


def leave(pane, run=subprocess.run, sleep_fn=time.sleep):
    """要起助手了：让守门脚本走开，等终端回到命令行。"""
    info = process_info(pane, run)
    if not gated(info):
        return
    session_wake._herdr(["pane", "send-keys", pane, "ctrl+c"], timeout=5, run=run)
    for _ in range(20):
        if at_shell(process_info(pane, run)):
            return
        sleep_fn(0.15)


def _live(name, asleep, run):
    """有没有另一个醒着的会话就叫这个名字。"""
    try:
        got = json.loads(session_wake._herdr(["agent", "get", name], timeout=10, run=run).stdout)
        return got["result"]["agent"]["pane_id"] != asleep
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return False


def _find(target, run):
    """收件人对应哪个睡着、或正在睡下去的窗格；都不是返回空。同名的醒着就给醒着的。"""
    notes = {**session_wake.list_pending(), **session_wake.list_sleeping()}
    if target in notes:
        return target
    hit = next((pid for pid, n in notes.items() if target and target in (n.get("name"), n.get("agent_name"))), "")
    return "" if hit and _live(target, hit, run) else hit


def ensure_awake(target, *, run=subprocess.run):
    """送话前叫醒 -> (能不能送, 不能送的原因, 送到哪个窗格)。本来就醒着直接放行。"""
    target = str(target or "").strip()
    pane = _find(target, run)
    if not pane:
        return True, "", target
    ok, why, pane = session_wake.wake_pane(pane, run=run)  # 正在睡下去的，它会等睡完再叫
    if not ok:
        return False, f"自动唤醒失败：{why}", pane
    return True, "", pane


UNSURE = "叫醒了，但没确认话送没送到，去会话里看一眼"


COMMAND = re.compile(r"/[\w:-]+(\s|$)")  # 斜杠命令不进聊天记录，查不了；「/Users/…」这种路径不是


def watch(pane, run=subprocess.run):
    """发之前调用 -> 发成后拿去问 arrived；本来就醒着的不用查，给 None。"""
    from tower_app.features.sessions import session_ready
    return session_ready.before(pane, run) if session_ready.woke_within(pane, 60) else None


def arrived(pane, text, mark, run=subprocess.run):
    """发送命令成功以后问一声：话算不算送到了。"""
    from tower_app.features.sessions import session_ready
    return mark is None or session_ready.landed(pane, text, mark, run)


def _blocked(pane, run=subprocess.run):
    return (session_wake._pane_info(pane, run=run) or {}).get("agent_status") == "blocked"


def deliver(pane, text, run=subprocess.run, sleep_fn=time.sleep):
    """叫醒并把话送进去 -> 没送成的原因；空话只叫醒。"""
    ok, why, pane = ensure_awake(pane, run=run)
    if not ok or not text.strip():
        return why
    for _ in range(300):  # 停在确认框上：这时送字等于替用户选，等它过了再送，最多十分钟
        if not _blocked(pane, run):
            break
        sleep_fn(2)
    else:
        return "它停在确认框上，话没送进去"
    for wait in (1, 3, 0):  # 刚醒时可能还没准备好收话
        try:
            mark = None if COMMAND.match(text.strip()) else watch(pane, run)
            if session_wake._herdr(["agent", "prompt", pane, text], timeout=30, run=run).returncode == 0:
                return "" if arrived(pane, text, mark, run) else UNSURE
        except subprocess.TimeoutExpired:
            return UNSURE  # 可能已经进去了，不重发
        except (OSError, subprocess.SubprocessError):
            pass
        sleep_fn(wait)
    return "叫醒了，但话没送进去"


def _give_back(pane, screen, text, why):
    """没送成的话还给用户 -> 还到哪了。没醒就写回终端；醒了，终端是助手的界面，写了会被盖掉，就放进输入框；都不行、或说不准送没送到（再放一遍会变两份），存成文件。"""
    try:
        if session_wake.load_snapshot(pane) and process_info(pane):
            with open(screen, "w", encoding="utf-8") as tty:
                tty.write(f"\r\n[Tower] {why}\r\n你刚才打的是：\r\n" + text.replace("\n", "\r\n") + "\r\n")
            return "screen"
        info = session_wake._pane_info(pane) or {}
        # 助手不在，这些字会进命令行被执行；停在确认框上，等于替用户选
        if why != UNSURE and info.get("agent") and info.get("agent_status") != "blocked" and \
                session_wake._herdr(["pane", "send-text", pane, text.rstrip("\n")], timeout=10).returncode == 0:
            return "input"
    except (OSError, subprocess.SubprocessError):
        pass
    path = session_wake.root() / f"unsent-{session_wake._safe_id(pane)}-{int(time.time())}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.write_text(text, encoding="utf-8")
    return str(path)


def main(argv=None):
    """守门脚本接到字以后在后台跑：<窗格> <终端设备>，正文走标准输入；正文不进日志。"""
    pane, screen = (sys.argv[1:] if argv is None else argv)[:2]
    text = KEYS.sub("", sys.stdin.read())
    try:
        why = deliver(pane, text)
    except Exception as exc:  # noqa: BLE001 后台跑的，不接住就既没日志也没提示
        why = f"叫醒时出错：{type(exc).__name__}"
    put = ""
    if why:
        try:
            put = _give_back(pane, screen, text, why)
        except (OSError, subprocess.SubprocessError) as exc:
            put = f"没还回去 {type(exc).__name__}"
    session_wake.log_event("-", "typed", f"pane={pane} chars={len(text)} back={put or '-'}", error=why)
    return 1 if why else 0


if __name__ == "__main__":
    raise SystemExit(main())
