"""到点自动休眠（默认关）：手动那套条件之外，再确认睡下去不会丢东西、唤醒后带得回来；任何一项读不出就不睡。"""
import os
import re
import subprocess
import time

from tower_app.features.sessions import ai, session_gate, session_wake
from tower_app.features.sessions.resident.resident_restart_activity import last_activity
from tower_plugins.sleep import sleep_guard as guard
from tower_plugins.sleep import sleep_ops as ops
from tower_plugins.sleep import sleep_store as store

RUNTIMES = frozenset({"claude", "codex", "agy"})  # 别的读不出有没有后台任务
RETRY = 600.0     # 没睡成的隔这么久再试，不占别人的名额
PER_SCAN = 2      # 每轮最多动几个：没退出来的要等二十来秒
# 唤醒时带得回来的启动参数；出现别的就不自动睡。值为真的后面还跟一个值
FLAGS = {"claude": {"--model": 1, "--effort": 1, "--resume": 1, "-r": 1, "-n": 1, "--name": 1, "--worktree": 1, "-w": 1, "--permission-mode": 1,
                    "--dangerously-skip-permissions": 0, "--fork-session": 0},
         "codex": {"-m": 1, "--model": 1, "-c": 1},
         "agy": {"--conversation": 1, "--model": 1, "--effort": 1, "--dangerously-skip-permissions": 0}}
CODEX_KEEP = ("model=", "model_reasoning_effort=")
ACCOUNT = re.compile(r"(?:^| )((?:ANTHROPIC_|OPENAI_|GEMINI_|CLAUDE_CONFIG_DIR|CLAUDE_CODE_USE_|CODEX_HOME)\w*=\S*)")
TAIL = 4 * 1024 * 1024  # 找最后一次活动，最多往回读这么多
_tried = {}  # 窗格 -> 上次没睡成的时刻
_spoke = {}  # 会话记录 -> (文件签名, 最后一次活动)


def _odd_flag(runtime, argv):
    """启动参数里唤醒后带不回来的那一个；都带得回来返回空。"""
    known, skip = FLAGS[runtime], False
    for i, word in enumerate(argv[1:], 1):
        if skip:
            skip = False
            continue
        if word == "--":
            break
        if not word.startswith("-"):
            continue
        name, _, glued = word.partition("=")
        if name not in known:
            return name
        if name == "-c" and not (argv[i + 1] if i + 1 < len(argv) else "").startswith(CODEX_KEEP):
            return name
        skip = bool(known[name]) and not glued
    return ""


def _accounts(pid, run):
    r = run(["ps", "eww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=10)
    return set(ACCOUNT.findall(r.stdout)) if r.returncode == 0 and r.stdout.strip() else None


def launch_problem(pane, run=subprocess.run):
    """唤醒后跟现在不一样的地方；看不清也算。"""
    runtime = pane["agent"]
    info = session_gate.process_info(pane["id"], run) or {}
    procs = [p for p in info.get("foreground_processes") or () if p.get("argv") and os.path.basename(p["argv"][0]) == runtime]
    if len(procs) != 1:
        return "看不清它是怎么启动的"
    if odd := _odd_flag(runtime, procs[0]["argv"]):
        return f"启动时带了 {odd}，唤醒后带不回来"
    if runtime == "agy" and "--dangerously-skip-permissions" not in procs[0]["argv"]:
        return "它每步都要批准，唤醒后会变成不用批准"
    try:
        mine, shell = _accounts(procs[0]["pid"], run), _accounts(info["shell_pid"], run)
    except (OSError, subprocess.SubprocessError, KeyError):
        mine = shell = None
    if mine is None or shell is None:
        return "看不清它用的账号"
    return "它单独指定了账号，唤醒后带不回来" if mine - shell else ""


def _transcript(pane):
    from tower_app.features.web.core.mirror_transcript import transcript_path
    return transcript_path(pane)


def _last_spoke(pane, path):
    """记录里最后一次真有活动的时刻；看板停过的话，自己记的闲置时刻会偏旧。

    Claude 空着也会隔一阵补写会话名之类的行，看文件时间会以为它一直没闲着。读不清抛 OSError。
    """
    st = os.stat(path)
    if pane["agent"] != "claude":
        return st.st_mtime
    sig, hit = (st.st_mtime_ns, st.st_size), _spoke.get(path)
    if not hit or hit[0] != sig:
        if len(_spoke) > 200:
            _spoke.clear()
        hit = _spoke[path] = sig, last_activity(path, TAIL)
    if hit[1] is None:
        raise OSError("读不清最后一次活动")
    return hit[1]


def content_problem(pane, path):
    """睡下去会丢的东西。"""
    from tower_app.features.web.chat import mirror_crons
    from tower_app.features.web.core import mirror_approve as appr
    from tower_app.features.web.home import line_bg
    waiting = line_bg.pending(pane)
    if not waiting or any(waiting.get(k) for k in ("shells", "agents", "monitors")):
        return "有后台任务或监视"
    if mirror_crons.collect(path):
        return "有定时任务"
    read = ai.fact(pane["agent"], "input_text")
    typed = read(appr.read_screen(pane["id"])) if read else None
    if typed is None or typed.strip():
        return "输入框里有字，或读不出来"
    if pane["agent"] == "claude" and session_wake.worktree_args({"runtime": "claude", "worktree": ops._worktree(path)}, pane.get("cwd"))[1]:
        return "它在隔离工作区里，唤醒后带不回去"
    return ""


def why_not(pane, act, *, all_panes=(), viewed=(), cfg=None, now=None, run=subprocess.run):
    """-> 不能自动休眠的原因；能睡返回空。便宜的先问，要读屏、查进程的放后面。"""
    cfg = store.get_config() if cfg is None else cfg
    now = time.time() if now is None else now
    if not cfg["auto_enabled"]:
        return "没打开自动休眠"
    if pane.get("agent") not in RUNTIMES:
        return "这种会话不自动休眠"
    if pane.get("owner") or pane.get("readonly"):
        return "是别的会话派出来的"
    last, limit = act.get(pane.get("id")), cfg["auto_hours"] * 3600
    path = _transcript(pane) if last and now - last >= limit else None
    try:
        last = max(last, _last_spoke(pane, path)) if path else None
    except OSError:
        last = None
    if last is None or now - last < limit:
        return "尚未达到闲置时长"
    ok, why = guard.can_sleep(pane, now=now, last_active=last, viewed_panes=viewed, all_panes=all_panes,
                              cfg=dict(cfg, enabled=True, idle_minutes=cfg["auto_hours"] * 60))
    return why if not ok else content_problem(pane, path) or launch_problem(pane, run)


def sweep(panes, viewed=(), *, now=None):
    """让到点的会话休眠，闲得最久的先来 -> 睡成的窗格。"""
    cfg = store.get_config()
    if not cfg["auto_enabled"]:
        return []
    now, act, slept, tried = time.time() if now is None else now, store.get_activity_map(), [], 0
    for pid in [p for p, at in _tried.items() if now - at >= RETRY]:
        del _tried[pid]
    for pane in sorted((p for p in panes if p.get("id") in act), key=lambda p: act[p["id"]]):
        pid = pane["id"]
        if tried >= PER_SCAN:
            break
        if pid in _tried or why_not(pane, act, all_panes=panes, viewed=viewed, cfg=cfg, now=now):
            continue
        tried += 1
        ok, _ = ops.sleep_pane(pane, reason="auto", all_panes=panes, viewed_panes=viewed, last_active=act[pid], confirm=True,
                                recheck=lambda: why_not(pane, store.get_activity_map(), all_panes=panes, viewed=viewed, cfg=cfg, now=now))
        if ok:
            slept.append(pid)
        else:
            _tried[pid] = now
    return slept


def guard_terminals():
    """已经睡着、终端里却没有守门的（以前睡下的、herdr 重开过的），补上。用户自己按 Ctrl+C 走开的不再放回去。"""
    for pid, snap in store.list_sleeping().items():
        info = session_gate.process_info(pid)
        if session_gate.at_shell(info) and snap.get("gate_shell") != info["shell_pid"]:
            with session_wake.turn(pid):  # 正被叫醒的等它完，醒了就不用放
                if store.load_snapshot(pid):
                    session_gate.shut(pid, careful=True)
