#!/usr/bin/env python3
"""旧位置转接：已装到 ~/.claude/settings.json 等处的守卫钩子仍按此路径调用。
插件目录被删（或仅剩 __pycache__）时退回只依赖标准库的内置兜底：
- 访客/沙箱轮或状态不可读：按各程序认得的格式拒绝工具与访客消息；
- 确定是主人发的消息：解除非常驻（sticky=False）的访客状态，常驻沙箱不解除；
- 确定非访客轮：静默放行并退 0。"""
import json
import os
import re
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[5]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_SID = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
_DENY_MSG = "沙箱分享：分享插件缺失，守卫已拒绝本次操作"


def _state_dir():
    env = os.environ.get("TOWER_SHARE_GUARD_DIR")
    if env:
        return Path(env)
    return Path(str(_ROOT).split("/.claude/worktrees/")[0]) / ".local" / "share-guard"


def _deny(agent, event):
    if agent == "agy":
        if event == "prompt":
            return {"injectSteps": [{"errorMessage": {"userMessage": _DENY_MSG}}], "terminationBehavior": "terminate"}
        return {"decision": "deny", "reason": _DENY_MSG}
    if event == "prompt":
        return {"decision": "block", "reason": _DENY_MSG}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": _DENY_MSG}}


def _is_guest_turn(sid, sticky):
    if sticky:
        return True
    if not _SID.match(sid):
        return False
    try:
        return (_state_dir() / f"{sid}.json").exists()
    except OSError:
        return True


_STALE = 1800


def _write_state(f, st):
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)


def _disarm_owner(sid, sticky, busy=False):
    """确定是主人发话：解除非 sticky 且已结束的访客状态；进行中记 pending_disarm 拒到本轮结束，常驻或判断不了的不解除。"""
    if sticky or not _SID.match(sid):
        return
    f = _state_dir() / f"{sid}.json"
    try:
        raw = f.read_text(encoding="utf-8")
    except OSError:
        return
    try:
        st = json.loads(raw)
    except ValueError:
        return
    if not isinstance(st, dict) or st.get("sticky"):
        return
    if "active_at" in st and st["active_at"] is not None:
        act = st["active_at"]
        if isinstance(act, bool) or not isinstance(act, (int, float)):
            return  # 字段异常判断不了：偏严不解除
        if time.time() - act < _STALE:
            busy = True
    if busy:
        try:
            _write_state(f, {**st, "pending_disarm": True})
        except OSError:
            pass
        return
    try:
        f.unlink()
    except OSError:
        pass


def _turn_end(sid, sticky):
    """本轮结束（stop）：有待解除的非 sticky 状态就此解除，否则清掉 active_at。"""
    if sticky or not _SID.match(sid):
        return
    f = _state_dir() / f"{sid}.json"
    try:
        st = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(st, dict) or st.get("sticky"):
        return
    if st.get("pending_disarm"):
        try:
            f.unlink()
        except OSError:
            pass
    elif "active_at" in st:
        try:
            _write_state(f, {k: v for k, v in st.items() if k != "active_at"})
        except OSError:
            pass


def _fallback_main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    agent = argv[argv.index("--agent") + 1] if "--agent" in argv[:-1] else "claude"
    event = argv[0] if argv else ""
    try:
        d = json.load(sys.stdin)
    except ValueError:
        d = {}
    if not isinstance(d, dict):
        d = {}
    sticky = bool(os.environ.get("TOWER_SHARE_GUARD_STICKY"))
    sid = str((d.get("conversationId") if agent == "agy" else d.get("session_id")) or d.get("conversationId") or d.get("session_id") or "")
    out = None
    if event == "tool" and _is_guest_turn(sid, sticky):
        out = _deny(agent, "tool")
    elif event == "prompt":
        raw_text = d.get("lastUserInput") if agent == "agy" else d.get("prompt")
        text = raw_text if isinstance(raw_text, str) else ""
        if sticky or "[外部访客·沙箱" in text:
            out = _deny(agent, "prompt")
        elif text.strip() and not text.lstrip().startswith("[外部访客] "):
            busy = bool(d.get("invocationNum")) if agent == "agy" else bool(d.get("busy"))
            _disarm_owner(sid, sticky, busy=busy)
    elif event == "stop":
        _turn_end(sid, sticky)
    if out:
        print(json.dumps(out, ensure_ascii=False))
    return 0


try:
    from tower_plugins.share.guard import hook as _real  # noqa: E402
except ImportError:
    main = _fallback_main
else:
    main = _real.main
    if __name__ != "__main__":
        sys.modules[__name__] = _real

if __name__ == "__main__":
    sys.exit(main())
