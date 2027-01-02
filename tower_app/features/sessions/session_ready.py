"""叫醒以后能不能收话：会话接上了没有、话真进去了没有；另记它刚醒的时刻、查它原来的权限模式。"""
import json
import mmap
import os
import subprocess
import time

from tower_app.features.sessions import session_wake

READY_SECONDS = 30.0  # 进程起来后，等会话接上最多这么久；冷启动时十来秒才接上
BOX_SECONDS = 5.0     # 会话号有了，再等输入框画出来
LAND_SECONDS = 12.0   # 刚醒时发的话，等它进会话
POLL = 0.3
WOKE_KEEP = 86400
MOVING = ("working", "blocked")
MODES = frozenset({"default", "plan", "acceptEdits", "bypassPermissions", "auto", "dontAsk"})


def _reader(runtime):
    from tower_app.features.sessions import ai
    return ai.fact(runtime, "input_text")


def _box(pane_id, read, run):
    """输入框里的字；没画出来、停在选单上都是 None。"""
    try:
        r = session_wake._herdr(["pane", "read", pane_id, "--source", "visible"], timeout=10, run=run)
        return read(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def wait(pane_id, runtime, info=None, run=subprocess.run):
    """等到能收话 -> (窗格最后的样子, 还不能收的原因)。

    进程在、状态写着空闲都不算：会话没接上时打的字会没掉。停在确认框上的先放行，送话那头自己会等。
    Claude 起来就报会话号，没报就是没接上；别的工具不一定报，看得见输入框也算。
    """
    from tower_app.features.web.home.mirror_session_discovery import session_id  # 它也要用 session_wake，放这里免得互相等
    read, cur, seen = _reader(runtime), info or {}, None
    end = time.monotonic() + READY_SECONDS
    while True:
        seen = seen or (cur if cur.get("agent") else None)
        if cur.get("agent") and (cur.get("agent_status") == "blocked" or session_id(cur)):
            break
        if cur.get("agent") and runtime != "claude" and read and _box(pane_id, read, run) is not None:
            return cur, ""
        if time.monotonic() >= end:
            if not seen:
                return cur, "助手没起来，请稍后重试或到终端查看"
            return (cur, "") if runtime != "claude" and not read else (cur, "助手起来了，但会话号一直没认出来，可能停在选单上；这时发话会丢，到终端看一眼再发")
        time.sleep(POLL)
        cur = session_wake._pane_info(pane_id, run=run) or {}
    end = time.monotonic() + BOX_SECONDS
    while read and cur.get("agent_status") != "blocked" and _box(pane_id, read, run) is None and time.monotonic() < end:
        time.sleep(POLL)
    return cur, ""


def _woke_path(pane_id):
    return session_wake.root() / "woke" / session_wake._safe_id(pane_id)


def note_woke(pane_id):
    """记下刚叫醒：不靠休眠插件的闲置计时，插件没记上也睡不掉它。"""
    path = _woke_path(pane_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.iterdir():
            if time.time() - old.stat().st_mtime > WOKE_KEEP:
                old.unlink(missing_ok=True)
        path.touch()
    except OSError as exc:
        session_wake.log_event("-", "woke_note_fail", f"pane={pane_id}", error=str(exc))


def woke_within(pane_id, seconds):
    try:
        return time.time() - _woke_path(pane_id).stat().st_mtime < seconds
    except OSError:
        return False


def _record(info):
    from tower_app.features.web.core.mirror_transcript import transcript_path
    from tower_app.features.web.home.mirror_session_discovery import session_id
    return transcript_path({"id": info.get("pane_id"), "agent": info.get("agent"), "sid": session_id(info), "cwd": info.get("cwd")})


def before(pane_id, run=subprocess.run):
    """发之前它什么样：聊天记录写到哪、在不在跑。后面只认这之后新出现的，旧话里有同样的字不算。"""
    info = session_wake._pane_info(pane_id, run=run) or {}
    try:
        path = _record(info)
        size = os.path.getsize(path) if path else 0
    except Exception:  # noqa: BLE001 找不到记录就只看状态
        path, size = None, 0
    return {"status": info.get("agent_status"), "path": path, "size": size, "agent": info.get("agent")}


def _has(mark, text):
    """发了以后新写进聊天记录的行里有没有这段话。"""
    want = json.dumps(text.strip()[:200], ensure_ascii=False)[1:-1].encode()
    try:
        with open(mark["path"], "rb") as fh:
            fh.seek(mark["size"])
            rows = [line for line in fh.read().splitlines() if want in line]
    except (OSError, TypeError):
        return False
    return any(mark["agent"] != "claude" or _spoken(line) for line in rows)


def _spoken(line):
    """这一行是收到的话：直接收下的、排着队的；工具结果不算。"""
    try:
        row = json.loads(line)
    except ValueError:
        return False
    return isinstance(row, dict) and row.get("type") in ("user", "queue-operation", "attachment") and "toolUseResult" not in row


def landed(pane_id, text, mark, run=subprocess.run):
    """刚醒时发的话真进去了没有：它从闲着动起来了，或聊天记录里新出现了。命令成功只说明字打进了终端。"""
    end = time.monotonic() + LAND_SECONDS
    while True:
        info = session_wake._pane_info(pane_id, run=run) or {}
        if mark["status"] not in MOVING and info.get("agent_status") in MOVING or _has(mark, text):
            return True
        if time.monotonic() >= end:
            session_wake.log_event("-", "not_landed", f"pane={pane_id} status={info.get('agent_status')} chars={len(text)}")
            return False
        time.sleep(POLL)


def recorded_mode(path):
    """Claude 每说一句、退出时都会把权限模式写进聊天记录；取最后一次。没有、认不得返回空。"""
    try:
        with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            at = len(buf)
            while (at := buf.rfind(b'"permissionMode"', 0, at)) >= 0:
                start, end = buf.rfind(b"\n", 0, at) + 1, buf.find(b"\n", at)
                try:
                    row = json.loads(buf[start:end if end >= 0 else len(buf)])
                except ValueError:
                    row = {}
                if isinstance(row, dict) and row.get("type") in ("permission-mode", "user") and row.get("permissionMode"):
                    return row["permissionMode"] if row["permissionMode"] in MODES else ""
                at = start  # 工具结果、正文里提到的不算
    except (OSError, ValueError, TypeError):
        pass
    return ""
