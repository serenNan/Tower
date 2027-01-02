"""休眠与无损原地唤醒执行器：安全退出释放内存，原窗格带原模型/档位/会话号恢复。"""
import json
import mmap
import os
import re
import subprocess
import time
import uuid

import tower_app.features.sessions.session_wake as session_wake
from tower_app.features.sessions import session_gate
import tower_app.features.web.chat.mirror_draft as mirror_draft
from tower_plugins.sleep import sleep_guard as guard
from tower_plugins.sleep import sleep_store as store

EXIT_WAIT_SECONDS = 18.0
WAKE_TIMEOUT_MS = 45000


def _herdr(args, *, timeout=20, run=subprocess.run):
    return run(["herdr", *args], capture_output=True, text=True, timeout=timeout)


def _stderr_head(res):
    raw = (getattr(res, "stderr", None) or getattr(res, "stdout", None) or "").strip()
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()][:3]
    return " | ".join(lines)[:240]


def _herdr_checked(args, *, run_id="", pane_id="", timeout=10, run=subprocess.run):
    try:
        r = _herdr(args, timeout=timeout, run=run)
    except (OSError, subprocess.SubprocessError) as exc:
        if run_id:
            store.log_event(run_id, "herdr_fail", f"pane={pane_id} cmd={' '.join(args[:3])} rc=-1", error=str(exc)[:240])
        return None
    if r.returncode != 0 and run_id:
        store.log_event(
            run_id, "herdr_fail",
            f"pane={pane_id} cmd={' '.join(args[:3])} rc={r.returncode}",
            error=_stderr_head(r) or "nonzero exit",
        )
    return r


def _pane_info(pane_id, run=subprocess.run):
    try:
        r = _herdr(["pane", "get", pane_id], timeout=10, run=run)
        if r.returncode != 0:
            return None
        return json.loads(r.stdout).get("result", {}).get("pane")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def _read_screen(pane_id, run=subprocess.run):
    try:
        r = _herdr(["pane", "read", pane_id, "--source", "visible", "--lines", "40"], timeout=10, run=run)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")


def _valid_model_id(val):
    s = str(val or "").strip()
    return s if s and _MODEL_ID_RE.fullmatch(s) else ""


def _detect_model_effort(pane):
    """直接从会话记录取原始 CLI model ID（绝不用人类展示名）、思考档位与原始会话文件路径。"""
    model = _valid_model_id(pane.get("model"))
    effort = str(pane.get("effort") or "").strip()
    session_path = ""
    try:
        import tower_app.features.web.core.mirror_transcript as tr
        import tower_app.features.web.chat.mirror_ctx as mirror_ctx
        import tower_app.features.web.chat.mirror_effort_note as effort_note
        import tower_app.features.web.chat.mirror_status_fill as status_fill
        path = tr.transcript_path(pane)
        if path:
            session_path = str(path)
        rt = pane.get("agent")
        if rt == "claude" and path:
            _, raw_model, raw_effort, _ = mirror_ctx.latest(path)
            model = model or _valid_model_id(effort_note.pending_model(path) or raw_model)
            effort = effort or str(effort_note.pending(path) or raw_effort or "").strip()
        elif rt == "codex" and path:
            turn, _, _, _ = mirror_ctx._codex_latest(path)
            model = model or _valid_model_id((turn or {}).get("model"))
            effort = effort or str((turn or {}).get("effort") or "").strip()
        else:
            info = status_fill.status_fast(pane, path)
            if isinstance(info, dict):
                model = model or _valid_model_id(info.get("model"))
                effort = effort or str(info.get("effort") or "").strip()
    except Exception:
        pass
    return model, effort, session_path


def _worktree(path):
    """会话此刻在哪个隔离工作区 -> {name, path, existing}；不在就空，写着在却读不全也照样留一笔。Claude 每次进出都在会话记录里写一行，看最后一行。

    必须在发 /exit 之前读：选了保留退出时，它会再写一行「已离开」。
    """
    try:
        with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            at = len(buf)
            while (at := buf.rfind(b"worktree-state", 0, at)) >= 0:
                start, end = buf.rfind(b"\n", 0, at) + 1, buf.find(b"\n", at)
                try:
                    row = json.loads(buf[start:end if end >= 0 else len(buf)])
                except ValueError:
                    row = {}
                if isinstance(row, dict) and row.get("type") == "worktree-state":
                    got = row.get("worktreeSession") or {}
                    if not isinstance(got, dict):
                        return {"name": None, "path": None}
                    return {"name": got.get("worktreeName"), "path": got.get("worktreePath"), "existing": bool(got.get("enteredExisting"))} if got else {}
                at = start  # 正文里提到这个词的不算
    except (OSError, ValueError) as exc:
        store.log_event("-", "worktree_unknown", error=str(exc))
    return {}


def _build_resume_args(snap):
    """按运行时拼出原生无损恢复参数列表（供 herdr agent start ... -- <args> 使用）。"""
    rt = snap.get("runtime") or ""
    sid = str(snap.get("sid") or "").strip()
    model = str(snap.get("model") or "").strip()
    effort = str(snap.get("effort") or "").strip()
    if not sid:
        raise ValueError("休眠快照缺少会话号，无法恢复")
    if rt == "claude":
        args = ["--resume", sid]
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


STAYS = "检测到未登记后台定时任务，已取消休眠"
TIMED_OUT = "助手还没退出，可能停在确认框上；等它退出后，会自动记成已休眠"


def _exit_agent(pane_id, runtime, cwd, run=subprocess.run, sleep_fn=time.sleep, run_id=""):
    """发送优雅退出指令并等待退回空 shell；遇未知保护框立刻中止，原样保留会话。"""
    if runtime == "claude":
        r = _herdr_checked(["agent", "prompt", pane_id, "/exit"], run_id=run_id, pane_id=pane_id, timeout=10, run=run)
    elif runtime in ("codex", "agy", "pi"):
        r = _herdr_checked(["agent", "prompt", pane_id, "/exit"], run_id=run_id, pane_id=pane_id, timeout=10, run=run)
        if not r or r.returncode != 0:
            r = _herdr_checked(["pane", "send-keys", pane_id, "ctrl+c"], run_id=run_id, pane_id=pane_id, timeout=10, run=run)
    else:
        return False, f"不支持退出运行时 {runtime}"
    if not r or r.returncode != 0:
        return False, "发送退出指令失败"

    from tower_app.features.sessions.resident import resident_restart_exit as r_exit
    from tower_app.features.sessions.resident import resident_restart_tasks as r_tasks

    deadline = time.monotonic() + EXIT_WAIT_SECONDS
    keep_confirmed, misses = False, 0
    while time.monotonic() < deadline:
        info = _pane_info(pane_id, run=run)
        if info is None:  # 问一次没答上不算没了
            misses += 1
            if misses >= 3:
                return False, "窗格已消失"
            sleep_fn(0.6)
            continue
        misses = 0
        if not info.get("agent"):
            return True, ""
        if runtime == "claude":
            scr = _read_screen(pane_id, run=run)
            if r_tasks.has_frame(scr):
                _herdr(["pane", "send-keys", pane_id, "Escape"], timeout=5, run=run)
                return False, STAYS
            if not keep_confirmed and (r_exit.keep_choice(scr) or (cwd and r_exit.keep_frame(scr, cwd))):
                _herdr(["pane", "send-keys", pane_id, "Enter"], timeout=5, run=run)
                keep_confirmed = True
                deadline = time.monotonic() + EXIT_WAIT_SECONDS  # 确认后才真正开始退，重新计时
        sleep_fn(0.6)
    return False, TIMED_OUT


MODES = {"plan mode on": "plan", "accept edits on": "acceptEdits", "bypass permissions on": "bypassPermissions", "auto mode on": "auto", "manual mode on": "default"}


def _identity(pane, run):
    """唤醒后要和睡前一样的：herdr 里的名字、权限模式；还有进程号，别的 Claude 会话按它找过来时认得出。"""
    pid, out = pane.get("id") or pane.get("pane_id"), {}
    try:
        got = json.loads(_herdr(["agent", "get", pid], timeout=10, run=run).stdout)["result"]["agent"]
        out["agent_name"] = got.get("name") or ""
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        pass
    if pane.get("agent") == "claude":
        import tower_app.features.sessions.ai as ai
        read = ai.fact("claude", "mode")
        bar = read(_read_screen(pid, run=run)) if read else None
        text = str(bar["mode"] or "") if bar else None
        # 后面还会跟别的字，如「plan mode on · ← 3 agents」；默认模式写的是 manual mode on，什么都没写是底栏还没画好，不能当默认模式
        mode = next((v for k, v in MODES.items() if (text or "").startswith(k)), None)
        if mode:
            out["permission_mode"] = mode
        info = session_gate.process_info(pid, run) or {}
        out["agent_pid"] = next((p.get("pid") for p in info.get("foreground_processes") or () if os.path.basename((p.get("argv") or [""])[0]) == "claude"), None)
    return out


def _still_idle(pid, pane, run):
    """列表是几秒前的，动手前直接问 herdr：还是同一个会话、确实闲着。"""
    info = _pane_info(pid, run=run) or {}
    same = info.get("agent") == pane.get("agent") and info.get("agent_status") in ("idle", "done")
    return same, "" if same else "刚才又动起来了"


def sleep_pane(pane, *, manual=False, reason="idle", all_panes=(), viewed_panes=(),
               last_active=None, run=subprocess.run, sleep_fn=time.sleep, confirm=False, recheck=None):
    """把指定会话优雅休眠 -> (ok, message)。confirm：条件已由自动休眠查过，这里只在动手前再问一次是不是真闲着。

    recheck：拿到锁以后按最新情况重判一遍，返回不能睡的原因。等锁的工夫它可能刚被叫醒、刚收了话。
    """
    run_id = uuid.uuid4().hex[:8]
    pid = (pane or {}).get("id") or (pane or {}).get("pane_id") or ""
    if not pid:
        return False, "缺少窗格编号"
    with session_wake.turn(pid):
        ok, why = _still_idle(pid, pane, run) if confirm else guard.can_sleep(
            pane, last_active=last_active, viewed_panes=viewed_panes,
            all_panes=all_panes, manual=manual,
        )
        why = why if not ok else recheck() if recheck else ""
        if why:
            return False, why
        who = _identity(pane, run)
        if confirm and pane.get("agent") == "claude" and "permission_mode" not in who:
            return False, "看不清它的权限模式，唤醒后可能对不上"
        model, effort, session_path = _detect_model_effort(pane)
        snap = {
            "pane_id": pid,
            "runtime": pane.get("agent"),
            "sid": pane.get("sid"),
            "session_path": session_path,
            "cwd": pane.get("cwd") or "",
            "workspace_id": pane.get("workspace_id") or "",
            "tab_id": pane.get("tab_id") or "",
            "name": pane.get("name") or pid,
            "model": model,
            "effort": effort,
            "slept_at": time.time(),
            "reason": reason,
            "worktree": _worktree(session_path) if pane.get("agent") == "claude" and session_path else {},
            **who,
        }
        store.log_event(run_id, "sleep_start", f"pane={pid} rt={snap['runtime']} manual={manual}")
        # 退出彻底成功后再落盘快照，避免退出期间被 2s 巡检误删快照导致会话消失；先留一笔预记录，超时后才退出的由列表对账补记
        session_wake.save_pending(pid, snap)
        exited, err = _exit_agent(pid, snap["runtime"], snap["cwd"], run=run, sleep_fn=sleep_fn, run_id=run_id)
        if not exited:
            if err == STAYS:
                session_wake.clear_pending(pid)
            else:  # 指令可能已经送到，助手随后仍可能退出：留着预记录等对账
                session_wake.save_pending(pid, dict(snap, timed_out=True))
            store.log_event(run_id, "sleep_abort", f"pane={pid}", error=err)
            return False, err
        snap["slept_at"] = time.time()
        store.save_snapshot(pid, snap)
        session_wake.clear_pending(pid)
        # 终端里留个守门的：说明会话睡着了，打进来的字拿去叫醒它，不当命令跑
        if not session_gate.shut(pid, run=run, sleep_fn=sleep_fn, tries=10):
            store.log_event(run_id, "gate_fail", f"pane={pid}")
        store.log_event(run_id, "sleep_done", f"pane={pid} sid={snap['sid']}")
        return True, "已休眠"


_agent_label = session_wake._agent_label  # 名字规则只有核心唤醒那一份


def wake_pane(target, *, timeout_ms=WAKE_TIMEOUT_MS, run=subprocess.run):
    """按 pane_id 或会话名原地唤醒休眠会话 -> (ok, message, pane_id)。无休眠快照视为已醒。"""
    return session_wake.wake_pane(
        target, timeout_ms=timeout_ms, run=run,
        log_fn=store.log_event, on_wake=store.touch_activity,
    )
