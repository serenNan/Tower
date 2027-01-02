"""told.py — 用户绕过总管直接答了下属，总管得知道，免得又去转一遍。

答完只在这里记一笔：不给总管发消息，不叫醒它，网页上也不出现。下次有人跟总管说话时，
现成的全局守卫钩子（share/guard/hook.py）取走，当幕后上下文带给它，取一次就清。钩子每条消息都跑，这里只用标准库。"""
import contextlib
import fcntl
import os
import re
import time
from pathlib import Path

KEEP = 24 * 3600  # 隔天的不再带：总管早就从下属那边看到了
LINES = 20
LINE = 300
HEAD = "（Tower：用户已经在网页上直接答了下属，下面这些都已送到对方，不用再转，也不用专门回应这一条。以下是题目和答案原文，只供知悉："
_SID = re.compile(r"^[A-Za-z0-9_-]{8,80}$")


def _file(sid):
    root = Path(str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0])
    log = os.environ.get("TOWER_HUB_ANSWER_LOG")
    return (Path(log).parent if log else root / ".local") / "hub-answer" / sid


@contextlib.contextmanager
def _locked(folder):
    with open(folder / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _cut(text):
    text = " ".join(text.split())
    return text if len(text) <= LINE else text[:LINE] + "…（已截短）"


def _sweep(folder):
    """总管换代、关掉后没人来取的，过期就删：里面有答案原文。"""
    for old in folder.iterdir():
        if _SID.match(old.name) and time.time() - old.stat().st_mtime > KEEP:
            old.unlink(missing_ok=True)


def note(sid, name, said):
    """总管会话号、下属名、[每道题答了什么]。"""
    if not _SID.match(str(sid or "")):
        return False
    path = _file(sid)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _locked(path.parent):
        _sweep(path.parent)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8", errors="replace") as out:
            out.writelines(f"{int(time.time())}\t{_cut(f'{name}：{x}')}\n" for x in said)
    return True


def take(sid):
    """取走攒下的，没有给空串。绝大多数消息在第一步就返回。"""
    if not _SID.match(str(sid or "")):
        return ""
    path = _file(sid)
    if not path.is_file():
        return ""
    with _locked(path.parent):
        try:
            rows = [line.partition("\t") for line in path.read_text(encoding="utf-8").splitlines()]
            path.unlink()
        except FileNotFoundError:  # 同时来了两条消息，另一条先取走了
            return ""
    fresh = [text for at, _, text in rows if at.isdigit() and time.time() - int(at) < KEEP]
    more = len(fresh) - LINES
    return "\n".join([HEAD, *([f"（更早的 {more} 条略，也都送到了）"] if more > 0 else []), *fresh[-LINES:], "）"]) if fresh else ""
