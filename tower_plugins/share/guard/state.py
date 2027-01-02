"""守卫状态：访客轮开关存在 <主仓库>/.local/share-guard/<Claude 会话号>.json。

判定访客轮只看投递前缀：沙箱档分享投递时用 sandbox_prefix(分享号)（访客改不掉，也不会出现在主人消息里）；
主人发话（不含任何访客前缀）即退出访客轮，常驻状态（单开沙箱会话）除外。"""
import fcntl
import json
import os
import random
import re
import threading
import time
from pathlib import Path

SANDBOX_PREFIX = "[外部访客·沙箱] "  # 投递时实际写成 [外部访客·沙箱 <分享号>] ，见 sandbox_prefix()
GUEST_PREFIX = "[外部访客] "
_SANDBOX = re.compile(r"\[外部访客·沙箱(?: ([0-9a-f]{6,16}))?\] ")


def sandbox_prefix(share_id):
    return f"[外部访客·沙箱 {share_id}] "
_SID = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
_PATH = re.compile(r"(/[^\s'\"<>|`]+)")


def main_root():
    return Path(str(Path(__file__).resolve().parents[3]).split("/.claude/worktrees/")[0])


def state_dir():
    return Path(os.environ.get("TOWER_SHARE_GUARD_DIR") or main_root() / ".local" / "share-guard")


def upload_dir():
    return Path(os.environ.get("TOWER_UPLOAD_DIR") or main_root() / ".local" / "uploads")


def work_base():
    """会话专属临时目录与单开会话空目录的根：放在 Tower 仓库之外（Tower/.local 在沙箱里整块拒读）。"""
    return Path(os.environ.get("TOWER_SHARE_WORK") or Path.home() / ".tower-share")


def parse(prompt):
    """-> (类别, 分享号)：'sandbox' | 'guest' | 'owner'。沙箱前缀出现在任何位置都算（防投递时拼上了主人输入框里的残留文字），分享号取第一处。"""
    p = prompt or ""
    m = _SANDBOX.search(p)
    if m:
        return "sandbox", m.group(1) or ""
    return ("guest" if p.lstrip().startswith(GUEST_PREFIX) else "owner"), ""


def classify(prompt):
    return parse(prompt)[0]


def _file(sid):
    if not _SID.match(sid or ""):
        raise ValueError("bad session id")
    return state_dir() / f"{sid}.json"


def safe_root(cwd):
    """项目根：取真实路径；落在主目录本身或更上层（会把整个主目录开放）时改用该会话专属空目录。"""
    real = os.path.realpath(cwd or "/")
    home = os.path.realpath(os.path.expanduser("~"))
    if real == "/" or home == real or home.startswith(real.rstrip("/") + "/"):
        return ""
    return real


def _upload_reg():
    return state_dir() / "uploads.json"


def record_upload(share_id, path):
    """Tower 收下某条分享的访客上传时登记：守卫只认登记给同一分享的文件，访客写别人的上传路径读不到。path 可为上传接口回包（bytes）。"""
    if isinstance(path, (bytes, bytearray)):
        path = bytes(path).decode("utf-8", "replace")
    path = str(path or "").strip()
    if path.startswith("{"):
        try:
            path = str(json.loads(path).get("path") or "")
        except (ValueError, AttributeError):
            path = ""
    if not path.startswith("/"):
        return
    f = _upload_reg()
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f.with_suffix(".lock"), "w") as lock:  # 一次传好几张图是并发请求：不锁会互相覆盖、漏登记
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            reg = json.loads(f.read_text())
        except (OSError, ValueError):
            reg = {}
        reg = {k: v for k, v in reg.items() if v.get("at", 0) > time.time() - 90 * 86400}
        reg[os.path.realpath(path)] = {"share": share_id, "at": int(time.time())}
        tmp = f.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(reg, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        os.replace(tmp, f)


def upload_owner(path):
    """这个上传文件登记在哪条分享名下；没登记返回空串。"""
    try:
        return (json.loads(_upload_reg().read_text()).get(os.path.realpath(path)) or {}).get("share") or ""
    except (OSError, ValueError):
        return ""


def uploads_in(prompt, share=""):
    """消息正文里出现、且由 Tower 登记为本分享访客上传的文件。"""
    try:
        reg = json.loads(_upload_reg().read_text())
    except (OSError, ValueError):
        return []
    out = []
    for m in _PATH.findall(prompt or ""):
        r = os.path.realpath(m.rstrip(".,;:)）。，"))
        if share and (reg.get(r) or {}).get("share") == share and os.path.isfile(r) and r not in out:
            out.append(r)
    return out


def load(sid):
    """-> None（不在访客轮）| 状态字典；文件坏了返回 {'corrupt': True}，调用方按最严处理。"""
    try:
        f = _file(sid)
    except ValueError:
        return None
    try:
        raw = f.read_text()
    except FileNotFoundError:
        return None
    except Exception:  # noqa: BLE001  读不出（含坏字节）一律按最严
        return {"corrupt": True}
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else {"corrupt": True}
    except ValueError:
        return {"corrupt": True}


def _write(sid, d):
    f = _file(sid)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)


def scratch(sid):
    d = work_base() / "work" / sid
    d.mkdir(parents=True, exist_ok=True)
    return str(d.resolve())


def arm(sid, cwd, prompt="", sticky=False, share=""):
    """进入访客轮（或常驻）；已在访客轮则合并上传文件，常驻与项目根不被覆盖。"""
    old = load(sid) or {}
    if old.get("corrupt"):
        old = {}
    root = old.get("root") or safe_root(cwd) or scratch(sid)
    share = old.get("share") or share or parse(prompt)[1]
    ups = list(dict.fromkeys((old.get("uploads") or []) + uploads_in(prompt, share)))
    d = {"root": root, "uploads": ups[-50:], "sticky": bool(old.get("sticky") or sticky),
         "share": share, "since": old.get("since") or int(time.time()), "active_at": int(time.time())}
    _write(sid, d)
    return d


STALE = 1800  # 访客轮开始后这么久还没收到「本轮结束」，视作结束事件丢了，主人发话直接恢复


def disarm(sid, defer=False):
    """主人发话：退出访客轮 -> 'now'（已恢复）/ 'later'（访客那轮还在跑，等本轮结束再恢复）/ ''（本来不在访客轮或常驻）。
    defer=True 表示调用方确知会话正忙（如 Pi 的插队消息）；否则看访客轮是否还没收到结束事件。"""
    st = load(sid)
    if not st or st.get("sticky"):
        return ""
    # 只有这个会话的「本轮结束」钩子跑过，才能靠 active_at 推断忙；否则（旧会话、钩子没信任）按已结束处理，免得主人被锁在沙箱里
    busy = not st.get("corrupt") and (defer or (stop_seen(sid) and st.get("active_at") and time.time() - st["active_at"] < STALE))
    if busy:
        _write(sid, {**st, "pending_disarm": True})
        return "later"
    try:
        _file(sid).unlink()
    except FileNotFoundError:
        return ""
    return "now"


def touch(sid, st):
    """访客轮里的工具调用：刷新「还在跑」的时间（超过 60 秒才写，省 I/O）；被上一轮的结束事件清掉了就补回来。"""
    if st.get("corrupt") or st.get("sticky"):
        return
    if not st.get("active_at") or time.time() - st["active_at"] > 60:
        _write(sid, {**st, "active_at": int(time.time())})


def stop_seen(sid):
    return bool(_SID.match(sid or "")) and (state_dir() / "seen" / f"{sid}.stop").exists()


def turn_end(sid):
    """一轮结束（Stop / agent_end / idle）：访客轮标记为不在跑；有待恢复的就此恢复 -> 是否恢复了。"""
    if _SID.match(sid or ""):
        (state_dir() / "seen").mkdir(parents=True, exist_ok=True)
        (state_dir() / "seen" / f"{sid}.stop").touch()
    st = load(sid)
    if not st or st.get("corrupt"):
        return False
    if st.get("pending_disarm") and not st.get("sticky"):
        try:
            _file(sid).unlink()
            return True
        except FileNotFoundError:
            return False
    if st.get("active_at"):
        _write(sid, {k: v for k, v in st.items() if k != "active_at"})
    return False


def mark_seen(sid):
    """钩子在这个会话里跑过（会话启动或有消息进来）：说明它启动时守卫已装好，可以开沙箱分享。"""
    if _SID.match(sid or ""):
        d = state_dir() / "seen"
        d.mkdir(parents=True, exist_ok=True)
        (d / sid).touch()
        if random.random() < 0.01:  # 偶尔清一次 30 天没动过的标记
            for f in d.iterdir():
                try:
                    if time.time() - f.stat().st_mtime > 30 * 86400:
                        f.unlink()
                except OSError:
                    pass


def guard_seen(sid):
    return bool(_SID.match(sid or "")) and (state_dir() / "seen" / sid).exists()


def drop(sid):
    """单开沙箱会话结束：连常驻一起清掉。"""
    try:
        _file(sid).unlink()
    except (FileNotFoundError, ValueError):
        pass


def recent_blocks(sid, n=5):
    """该会话最近被守卫拦下的工具调用（新的在前）：[{at, tool, why}]；只读日志尾部。"""
    f = state_dir().parent / "share-guard.log"
    try:
        with open(f, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 200_000))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for ln in reversed(lines):
        p = ln.split("\t")
        if len(p) >= 6 and p[1] == (sid or "")[:8] and p[2] == "tool" and p[4] == "deny":
            out.append({"at": p[0][5:16], "tool": p[3], "why": p[5]})
            if len(out) >= n:
                break
    return out
