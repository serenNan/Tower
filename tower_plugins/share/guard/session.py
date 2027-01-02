"""单开沙箱会话：建分享时另起一个常驻访客轮的同类会话（Claude / Pi / OpenCode / Antigravity / Codex），分享绑定到它；撤销/过期时关掉。

工作目录：原会话项目若是 git 仓库，开一个独立 worktree（share-<编号> 分支，撤销后保留给主人看）；否则用 ~/.tower-share/sandbox/<编号> 空目录（不放 Tower/.local：那里沙箱整块拒读）。
新会话带 TOWER_SHARE_GUARD_STICKY 环境变量起，守卫对它每条消息、每个工具都按访客轮处理；起之前先写好常驻状态，第一条消息前也受限。
日志 .local/share-sandbox.log：运行号、步骤、命令与退出码（不记消息内容）。"""
import json
import os
import secrets
import shlex
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from . import state

CLAUDE = os.path.expanduser("~/.local/bin/claude")
BIN_PATH = os.pathsep.join([os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"])
BINS = {"claude": "claude", "pi": "pi", "opencode": "opencode", "agy": "agy", "codex": "codex"}


def _bin(agent):
    return CLAUDE if agent == "claude" and os.access(CLAUDE, os.X_OK) else shutil.which(BINS.get(agent, ""), path=BIN_PATH) if agent in BINS else None


def launch_cmd(agent, exe, tag, sid, title):
    """新会话的启动命令；Claude、Pi 能预先指定会话号，其余等起来后从会话列表取。"""
    env = f"env TOWER_SHARE_GUARD_STICKY={tag} {shlex.quote(exe)}"
    name = shlex.quote(("访客沙箱 " + title)[:40])
    return {"claude": f"{env} --session-id {sid} --permission-mode acceptEdits -n {name}",
            "pi": f"{env} --session-id {sid}",
            "agy": f"{env} --dangerously-skip-permissions"}.get(agent, env)


def _log(run, step, detail=""):
    try:
        f = state.main_root() / ".local" / "share-sandbox.log"
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "a") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{run}\t{step}\t{str(detail)[:300]}\n")
    except OSError:
        pass


def _run(run, args, cwd=None, timeout=60):
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        _log(run, "cmd", f"{args[:3]} {type(e).__name__}")
        return None
    _log(run, "cmd", f"{' '.join(args[:4])} -> {r.returncode} {r.stderr.strip()[:200] if r.returncode else ''}")
    return r


def workdir(run, cwd, tag):
    """-> (目录, 说明)；git 项目开 worktree，否则空目录。"""
    top = _run(run, ["git", "-C", cwd, "rev-parse", "--show-toplevel"]) if cwd and os.path.isdir(cwd) else None
    if top and top.returncode == 0 and top.stdout.strip():
        root = top.stdout.strip()
        dest = os.path.join(root, ".claude", "worktrees", f"share-{tag}")
        r = _run(run, ["git", "-C", root, "worktree", "add", "-q", dest, "-b", f"share-{tag}"], timeout=120)
        if r and r.returncode == 0:
            return dest, f"worktree share-{tag}"
    d = state.work_base() / "sandbox" / tag
    d.mkdir(parents=True, exist_ok=True)
    return str(d), "空目录"


def _herdr(run, *args):
    r = _run(run, ["herdr", *args], timeout=30)
    if not r or r.returncode:
        return None
    try:
        return json.loads(r.stdout or "{}").get("result")
    except ValueError:
        return {}


def spawn(pane, title, *, find_pane=None):
    """-> 新会话的 pane 字典（id/agent/sid/title/cwd），失败返回中文原因。"""
    run, tag, sid = secrets.token_hex(3), secrets.token_hex(4), str(uuid.uuid4())
    agent = pane.get("agent") or ""
    _log(run, "spawn", f"from {pane.get('id')} {agent}")
    exe = _bin(agent)
    if not exe:
        return "本机找不到这类会话的程序，没法单开沙箱会话"
    known = agent in ("claude", "pi")  # 能预先指定会话号：起之前就写好常驻状态
    wd, how = workdir(run, pane.get("cwd") or "", tag)
    if known:
        state.arm(sid, wd, sticky=True, share=tag)
    args = ["tab", "create", "--cwd", wd, "--no-focus", "--label", f"访客沙箱 {title}"[:40]]
    if pane.get("workspace_id"):
        args[2:2] = ["--workspace", pane["workspace_id"]]
    res = _herdr(run, *args) or {}
    rp = res.get("root_pane")
    new = rp.get("pane_id") if isinstance(rp, dict) else rp
    tab = res.get("tab", {}).get("tab_id") if isinstance(res.get("tab"), dict) else res.get("tab")
    if not new:
        state.drop(sid)
        return "没能新开终端标签页"
    cmd = launch_cmd(agent, exe, tag, sid, title)
    if _herdr(run, "pane", "run", new, cmd) is None:
        _herdr(run, "tab", "close", tab) if tab else None
        state.drop(sid)
        return "新会话没能启动"
    if not known:
        sid = wait_sid(find_pane, new) or ""
    if not sid or not wait_seen(sid):  # 新会话没加载到守卫（或卡在启动确认）：常驻访客轮没人拦，不能交给访客
        _log(run, "fail", f"{new} 守卫未生效")
        _herdr(run, "pane", "close", new)
        state.drop(sid) if sid else None
        return "新会话里沙箱守卫没生效，已关掉；先在本机确认守卫已装好" + ("（Codex 要先在 /hooks 里信任新钩子）" if agent == "codex" else "")
    _log(run, "ok", f"{new} {agent} {how}")
    return {"id": new, "agent": agent, "sid": sid, "title": title, "cwd": wd, "tab": tab or ""}


def wait_sid(find_pane, pane_id, timeout=30.0):
    """会话号要等程序起来、Tower 认出它之后才有。"""
    end = time.time() + timeout
    while find_pane and time.time() < end:
        p = find_pane(pane_id) or {}
        if p.get("sid"):
            return p["sid"]
        time.sleep(1)
    return None


def wait_seen(sid, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        if state.guard_seen(sid):
            return True
        time.sleep(0.5)
    return state.guard_seen(sid)


def close(share):
    """撤销/过期：关掉单开的沙箱会话并清状态；worktree 保留。"""
    p = (share or {}).get("pane_id") or ""
    if not p:
        return
    run = secrets.token_hex(3)
    _log(run, "close", p)
    _herdr(run, "pane", "close", p)
    sid = str(share.get("session_identity", "")).split(":", 1)[-1]
    if sid:
        state.drop(sid)
        for f in (state.state_dir() / f"{sid}.srt.json",):
            try:
                Path(f).unlink()
            except (FileNotFoundError, ValueError):
                pass
