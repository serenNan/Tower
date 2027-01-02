"""最小休眠快照读取与原地唤醒（核心保留）：
即使闲置休眠插件被关掉或卸载，已经处于休眠状态的会话仍可在列表看到、打开，并在发消息时自动无损唤醒。
"""
import contextlib
import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from pathlib import Path

import tower_app.features.web.chat.mirror_draft as mirror_draft
from tower_app.features.web.core import safe_save

SLEEP_STATUS = "休眠"
WAKE_TIMEOUT_MS = 45000
_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def root():
    env = (os.environ.get("TOWER_SLEEP_DIR") or "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / ".local" / "sleep"


LOG_MAX_BYTES = 5 * 1024 * 1024


def _log_path():
    env = (os.environ.get("TOWER_SLEEP_LOG") or "").strip()
    return Path(env) if env else root().parent / "session-sleep.log"


def log_event(run_id, step, detail="", *, rc=None, error=""):
    """写一行结构化休眠日志，超 5MB 自动轮转，不写用户消息全文或令牌。"""
    p = _log_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size >= LOG_MAX_BYTES:
            p.replace(p.with_suffix(".log.1"))
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        parts = [ts, f"run={run_id}", f"step={step}"]
        if detail:
            parts.append(str(detail)[:240])
        if rc is not None:
            parts.append(f"rc={rc}")
        if error:
            parts.append(f"err={str(error)[:200]}")
        with p.open("a", encoding="utf-8") as fh:
            fh.write(" | ".join(parts) + "\n")
    except OSError:
        pass


def _touch(pane_id):
    """唤醒成功就刷新闲置计时，免得刚叫醒又被睡掉；休眠插件没开就没人记。"""
    from tower_app.features.web.core import mirror_plugins
    mirror_plugins.ask("session.activity_touch", pane_id, safe=True)


def _safe_id(pane_id):
    return _SAFE.sub("_", str(pane_id or "").strip()) or "unknown"


def _snap_path(pane_id):
    return root() / "panes" / f"{_safe_id(pane_id)}.json"


def _read_json(path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def load_snapshot(pane_id):
    data = _read_json(_snap_path(pane_id), {})
    return data if data.get("pane_id") == str(pane_id) else None


@contextlib.contextmanager
def turn(pane_id):
    """睡下去和叫醒轮着来：看板、发消息的命令、Telegram 是不同的进程，只靠进程里的锁管不住。

    网页发送先拿着进程里的锁才来叫醒，所以一律先拿它再拿文件锁，免得互相等。
    """
    path = root() / "locks" / f"{_safe_id(pane_id)}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with mirror_draft.pane_lock(pane_id), path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def note_gate(pane_id, shell):
    """记下守门脚本放在哪个命令行里；会话已经醒了就不记。"""
    snap = load_snapshot(pane_id)
    if snap and snap.get("gate_shell") != shell:
        safe_save.write(_snap_path(pane_id), json.dumps(dict(snap, gate_shell=shell), ensure_ascii=False, indent=2) + "\n")


def clear_snapshot(pane_id):
    try:
        _snap_path(pane_id).unlink()
        return True
    except FileNotFoundError:
        return False


def list_sleeping():
    folder = root() / "panes"
    if not folder.is_dir():
        return {}
    out = {}
    for p in folder.glob("*.json"):
        data = _read_json(p, {})
        pid = data.get("pane_id")
        if pid:
            out[pid] = data
    return out


PENDING_HOURS = 24
BUSY_SECONDS = 3
_BUSY_SINCE = {}  # 窗格 -> 从什么时候起一直在干活


def _pending_path(pane_id):
    return root() / "pending" / f"{_safe_id(pane_id)}.json"


def save_pending(pane_id, snap):
    """发退出指令前先记一笔「正要休眠」：等超时了也留着，助手随后真退出时凭它补成休眠。"""
    p = _pending_path(pane_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    safe_save.write(p, json.dumps(dict(snap, pane_id=str(pane_id)), ensure_ascii=False, indent=2) + "\n")


def clear_pending(pane_id):
    _pending_path(pane_id).unlink(missing_ok=True)


def list_pending():
    out = {}
    for p in (root() / "pending").glob("*.json"):
        data = _read_json(p, {})
        if data.get("pane_id"):
            out[data["pane_id"]] = data
    return out


def settle_pending(snap, *, agent, sid, status, now=None):
    """对账：刚点过休眠的窗格现在怎样了。已退回空 shell -> 补记休眠并返回快照；其余返回 None。

    助手还在就先留着（多半停在退出确认框上）；它换了会话或又干起活来，说明用户不睡了，作废。
    补记后预记录也先留着：助手只是一时没认出来时，快照会被列表清掉，下次还能再补；唤醒时一并删。
    """
    pid, now = snap["pane_id"], time.time() if now is None else now
    age = now - float(snap.get("slept_at") or 0)
    if age > PENDING_HOURS * 3600:
        clear_pending(pid)
        return None
    if not agent and not sid:
        _BUSY_SINCE.pop(pid, None)
        got = load_snapshot(pid)
        if got:
            return got
        done = {k: v for k, v in snap.items() if k != "timed_out"}
        p = _snap_path(pid)
        p.parent.mkdir(parents=True, exist_ok=True)
        safe_save.write(p, json.dumps(done, ensure_ascii=False, indent=2) + "\n")
        log_event("-", "sleep_settled", f"pane={pid} sid={snap.get('sid')} 助手已退出，补记休眠")
        return done
    # 看板中途重启过就没人标超时，过了两分钟一样算；退出途中会闪一下「在跑」，持续几秒才算真在干活
    waited = snap.get("timed_out") or age > 120
    busy = waited and status == "working" and now - _BUSY_SINCE.setdefault(pid, now) >= BUSY_SECONDS
    if status != "working":
        _BUSY_SINCE.pop(pid, None)
    if busy or (sid and sid != snap.get("sid")):
        _BUSY_SINCE.pop(pid, None)
        clear_pending(pid)
    return None


def waking(snap):
    """正在叫醒、会话号还没认出来；没叫成的一分钟后不再算。"""
    return 0 <= time.time() - float((snap or {}).get("waking_at") or 0) < 60


def find_snapshot_by_target(target):
    """按 pane_id 或会话名称反查休眠快照（供 msg.py say 按名字唤醒用）。"""
    t = str(target or "").strip()
    if not t:
        return None
    direct = load_snapshot(t)
    if direct:
        return direct
    for snap in list_sleeping().values():
        if snap.get("name") == t or snap.get("agent_name") == t:
            return snap
    return None


def _herdr(args, *, timeout=20, run=subprocess.run):
    return run(["herdr", *args], capture_output=True, text=True, timeout=timeout)


def _pane_info(pane_id, run=subprocess.run):
    try:
        r = _herdr(["pane", "get", pane_id], timeout=10, run=run)
        if r.returncode != 0:
            return None
        return json.loads(r.stdout).get("result", {}).get("pane")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def build_resume_args(snap):
    """按运行时拼出原生无损恢复参数列表（供 herdr agent start ... -- <args> 使用）。"""
    rt = snap.get("runtime") or ""
    sid = str(snap.get("sid") or "").strip()
    model = str(snap.get("model") or "").strip()
    effort = str(snap.get("effort") or "").strip()
    if not sid:
        raise ValueError("休眠快照缺少会话号，无法恢复")
    if rt == "claude":
        args = ["--resume", sid]
        from tower_app.features.sessions import session_ready  # 它要用本模块，放这里免得互相等
        # 睡前没看清的，按它自己记录里的来；不猜成默认模式，否则醒来步步要确认
        if mode := snap.get("permission_mode") or session_ready.recorded_mode(snap.get("session_path")):
            args += ["--permission-mode", str(mode)]
        if model:
            args += ["--model", model]
        if effort:
            args += ["--effort", effort]
        return args
    if rt == "codex":
        args = ["resume", sid]
        if model:
            args += ["-c", f"model={model}"]
        if effort:
            args += ["-c", f"model_reasoning_effort={effort}"]
        return args
    if rt == "agy":
        args = ["--conversation", sid, "--dangerously-skip-permissions"]
        if model:
            args += ["--model", model]
        if effort:
            args += ["--effort", effort]
        return args
    if rt == "pi":
        target = str(snap.get("session_path") or "").strip() or sid
        args = ["--session", target]
        if model:
            args += ["--model", model]
        if effort:
            args += ["--thinking", effort]
        return args
    raise ValueError(f"不支持唤醒运行时：{rt}")


STRAY_GUARD = Path(__file__).with_name("rule_guards") / "stray_guard.py"
STRAYED = "已唤醒，但没回到原来的隔离工作区："
_TREE_NAME = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")


def strayed(message):
    """唤醒成功但没回到原工作区。"""
    return str(message or "").startswith(STRAYED)


def stray_args(pane_id, snap, lost):
    """没能带它回原工作区时随唤醒挂上的参数：主人的消息照常送，它第一次要动手时会被拦一下，叫它先回去。

    只写一段提示不够，它会不理；挂在这一条会话上的检查才一定看得到。
    """
    tree = snap.get("worktree")
    path = str(tree.get("path") or "") if isinstance(tree, dict) else ""
    mark = root() / "stray" / _safe_id(pane_id)
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text("", encoding="utf-8")
    cmd = shlex.join([sys.executable, str(STRAY_GUARD), str(mark), path or "（位置没读清）", lost]) + " || true"  # 脚本没了 python 会退出 2，那等于把它的动作全拦死
    hook = {"matcher": "Edit|Write|NotebookEdit|Bash", "hooks": [{"type": "command", "command": cmd, "timeout": 10}]}
    return ["--settings", json.dumps({"hooks": {"PreToolUse": [hook]}}, ensure_ascii=False)]


def _repo_of(cwd):
    here = Path(os.path.realpath(cwd or "/"))
    return next((d for d in (here, *here.parents) if (d / ".git").exists()), None)


def worktree_args(snap, cwd):
    """休眠前在隔离工作区里的，唤醒时带回去 -> (参数, 回不去的原因)。

    拿不准就不带：那里不是现成的工作区时，Claude 会按这个名字另建一个、还会把同名分支重置掉；名字不合规它干脆起不来。
    """
    tree = snap.get("worktree")
    if not tree or snap.get("runtime") != "claude":
        return [], ""
    try:
        name, path = str(tree["name"]), Path(tree["path"])
        if not (path / ".git").is_file():
            return [], "它已经不在了"
        if tree.get("existing"):  # 用 --worktree 带回去就算它自己建的，没改动时一退出会连分支删掉
            return [], "它不是这个会话自己建的，要让会话自己再进一次"
        root = path.parents[2]
        if (path.parts[-3:-1] != (".claude", "worktrees") or path.name != name.replace("/", "+")
                or len(name) > 64 or not _TREE_NAME.fullmatch(name) or {".", ".."} & set(name.split("/"))):
            return [], "它的位置或名字没法自动带回"
        here = _repo_of(cwd)
        if here == Path(os.path.realpath(path)):  # 窗口本来就开在里面
            return [], ""
        if here != Path(os.path.realpath(root)):
            return [], "窗口现在不在那个仓库里"
        return ["--worktree", name], ""
    except (KeyError, TypeError, IndexError, AttributeError, OSError):
        return [], "没读清它在哪"


def would_stray(pane_id):
    """睡着、而且叫醒了也回不到原工作区：访客发来的话不该去叫醒它，等主人处理。"""
    snap = load_snapshot(pane_id) or list_pending().get(str(pane_id))  # 正在睡下去的也算；没退成、还醒着的不算
    if not snap or snap.get("timed_out") or not snap.get("worktree"):
        return False
    return bool(worktree_args(snap, (_pane_info(pane_id) or snap).get("cwd"))[1])  # 按窗口此刻的目录判，和真叫醒时一样


def _agent_label(snap, own=True):
    """睡前在 herdr 里叫什么就还叫什么，别处按名字找得到；没有就按窗格编一个（^[a-z][a-z0-9_-]{0,31}$）。"""
    if own and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", str(snap.get("agent_name") or "")):
        return snap["agent_name"]
    raw = re.sub(r"[^a-z0-9_-]+", "-", str(snap.get("pane_id") or "").lower()).strip("-_")
    label = f"wake-{raw}" if raw else "wake-pane"
    return label[:32].rstrip("-_") or "wake-pane"


def wake_pane(target, *, timeout_ms=WAKE_TIMEOUT_MS, run=subprocess.run, log_fn=None, on_wake=None):
    """按 pane_id 或会话名原地唤醒休眠会话 -> (ok, message, pane_id)。无休眠快照视为已醒；正在睡下去的等它睡完再叫。"""
    target = str(target or "").strip()
    pid = (find_snapshot_by_target(target) or list_pending().get(target) or {}).get("pane_id")
    if not pid:
        return True, "already_awake", target
    from tower_app.features.sessions import session_gate  # 它要用本模块，放这里免得互相等
    with turn(pid):
        held = session_gate.gated(session_gate.process_info(pid, run))
        got = _wake(pid, timeout_ms, run, log_fn, on_wake)
        if not got[0]:  # 没叫起来：守门的刚让开，放回去，免得接着打的字当命令跑
            session_gate.shut(pid, run=run, tries=5, careful=not held)
        return got


def _wake(pid, timeout_ms, run, log_fn, on_wake):
    from tower_app.features.sessions import session_gate, session_ready
    run_id = uuid.uuid4().hex[:8]
    _log = log_fn or log_event
    on_wake = on_wake or _touch
    snap, info = load_snapshot(pid), _pane_info(pid, run=run)
    if not snap and info and not info.get("agent") and (late := list_pending().get(pid)):
        snap = settle_pending(late, agent="", sid="", status="")  # 当时没等到它退出，后来退了，列表还没来得及补记
    if not snap:
        return True, "already_awake", pid
    if info is None:
        clear_snapshot(pid)
        clear_pending(pid)
        msg = f"原窗格 {pid} 已关闭，无法唤醒"
        _log(run_id, "wake_fail", f"pane={pid}", error=msg)
        return False, msg, pid
    if info.get("agent"):
        info, why = session_ready.wait(pid, info["agent"], info, run)  # 上一次叫起来了、会话还没接上的，也得等
        if why:
            _log(run_id, "wake_no_sid", f"pane={pid} status={info.get('agent_status')}", error=why)
            return False, why, pid
        session_ready.note_woke(pid)
        clear_snapshot(pid)
        clear_pending(pid)
        on_wake(pid)
        return True, "already_awake", pid
    try:
        resume_args = build_resume_args(snap)
        tree_args, lost = worktree_args(snap, info.get("cwd"))
        resume_args += tree_args
        if lost:
            resume_args += stray_args(pid, snap, lost)
    except (ValueError, OSError) as exc:
        _log(run_id, "wake_fail", f"pane={pid}", error=str(exc))
        return False, str(exc), pid
    cmd = ["agent", "start", _agent_label(snap), "--kind", snap["runtime"],
           "--pane", pid, "--timeout", str(timeout_ms), "--", *resume_args]
    _log(run_id, "wake_start", f"pane={pid} rt={snap['runtime']} sid={snap['sid']}")
    # 助手起来到认出会话号有一两秒空档：记下正在叫醒，列表这期间仍按休眠那条显示，页面不会闪成「未就绪」
    safe_save.write(_snap_path(pid), json.dumps(dict(load_snapshot(pid) or snap, waking_at=time.time()), ensure_ascii=False, indent=2) + "\n")
    try:
        session_gate.leave(pid, run=run)
        r = _herdr(cmd, timeout=max(30, timeout_ms // 1000 + 10), run=run)
        if r.returncode != 0 and "agent_name_taken" in (r.stderr or "") + (r.stdout or ""):  # 睡着时名字给别的会话用了
            cmd[2] = _agent_label(snap, own=False)
            r = _herdr(cmd, timeout=max(30, timeout_ms // 1000 + 10), run=run)
    except (OSError, subprocess.SubprocessError) as exc:
        msg = f"唤醒命令异常：{exc}"
        _log(run_id, "wake_fail", f"pane={pid}", error=msg)
        return False, msg, pid
    # 起来就停在确认框上的，herdr 也报错；助手在，就是醒了
    if r.returncode != 0 and not ("agent_not_ready" in (r.stderr or "") + (r.stdout or "") and (_pane_info(pid, run=run) or {}).get("agent")):
        err = (r.stderr or r.stdout or "").strip().splitlines()
        msg = f"唤醒失败（退出码 {r.returncode}）：{err[0] if err else 'herdr 未就绪'}"
        _log(run_id, "wake_fail", f"pane={pid}", rc=r.returncode, error=msg)
        return False, msg, pid
    session_ready.note_woke(pid)  # 等它接上之前就记：列表一认出会话号就不算休眠了，别人这时发来的话也要核实送没送到
    cur, why = session_ready.wait(pid, snap["runtime"], _pane_info(pid, run=run), run)
    if why:  # 快照留着：话没送，下次发话还会先等它接上
        _log(run_id, "wake_no_sid" if cur.get("agent") else "wake_fail", f"pane={pid} status={cur.get('agent_status')}", error=why)
        return False, why, pid
    session_ready.note_woke(pid)  # 接上用了多久都从这时重新算
    clear_pending(pid)
    clear_snapshot(pid)
    on_wake(pid)
    _log(run_id, "wake_done", f"pane={pid} rt={snap['runtime']} worktree={' '.join(tree_args[1:]) or '-'}", error=lost)
    return True, f"{STRAYED}{lost}。它动手前会先提醒它回去" if lost else "已唤醒", pid
