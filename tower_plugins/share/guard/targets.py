"""Claude 以外各程序的守卫安装：Pi（DeepSeek）插件软链、OpenCode 插件登记、Antigravity 与 Codex 的全局钩子。

每个目标三件事：install() -> 是否改了、check() -> None 或中文原因、remove() -> 是否改了。改配置前一律备份。
Codex 的新钩子要主人在 Codex 里 /hooks 信任一次才生效；会话侧用「会话启动/发话时钩子跑过」的标记确认（state.guard_seen）。"""
import json
import os
import shutil
import time
from pathlib import Path


AGENTS_DIR = Path(__file__).resolve().parent / "agents"
GROUP = "tower-share-guard"


def _old_guard_dir():
    return AGENTS_DIR.parents[3] / "tower_app" / "features" / "web" / "share" / "guard"


def _hook():
    """新装一律指向插件外的稳定旧路径，插件目录删掉后兜底仍能拦截。"""
    return str(_old_guard_dir() / "hook.py")


def _hooks():
    cur = _hook()
    if not os.path.isfile(cur):
        return ()
    new = str(AGENTS_DIR.parent / "hook.py")
    return (cur, new) if new != cur and os.path.isfile(new) else (cur,)


def _python():
    return shutil.which("python3", path="/opt/homebrew/bin:/usr/local/bin:/usr/bin") or "/usr/bin/python3"


def _cmd(event, agent, hook=None):
    hook = _hook() if hook is None else hook
    return f"if [ -f '{hook}' ]; then '{_python()}' '{hook}' {event} --agent {agent}; fi"


class Unreadable(Exception):
    """配置文件在、但读不懂（带注释、坏 JSON、没权限）：拒绝改写，免得覆盖掉用户原配置。"""


def _load(path):
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise Unreadable(f"{path} 读不懂（{type(e).__name__}），没有改动") from e
    if not isinstance(data, dict):
        raise Unreadable(f"{path} 不是 JSON 对象，没有改动")
    return data


def _peek(path):
    """只读检查用：读不懂当作没装。"""
    try:
        return _load(path)
    except Unreadable:
        return {}


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_name(f"{path.name}.bak-share-guard-{time.strftime('%Y%m%d%H%M%S')}-{time.time_ns() % 10**6}"))
    tmp = path.with_name(path.name + ".tmp-share-guard")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


# ---- Pi（DeepSeek）：全局插件目录放软链 ----
def _pi_link():
    return Path.home() / ".pi" / "agent" / "extensions" / "tower-share-guard.ts"


def _pi_src():
    return _old_guard_dir() / "agents" / "pi-share-guard.ts"


def _pi_srcs():
    new = AGENTS_DIR / "pi-share-guard.ts"
    return tuple(p for p in (_pi_src(), new) if p.is_file())


def pi_check():
    link = _pi_link()
    real = os.path.realpath(link) if link.is_file() else ""
    return None if real and any(real == os.path.realpath(src) for src in _pi_srcs()) else "Pi 的沙箱插件没装"


def pi_install():
    if not pi_check():
        return False
    link = _pi_link()
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(_pi_src())
    return True


def pi_remove():
    link = _pi_link()
    if link.is_symlink():
        link.unlink()
        return True
    return False


# ---- OpenCode：opencode.json 的 plugin 列表 ----
def _oc_cfg():
    return Path.home() / ".config" / "opencode" / "opencode.json"


def _oc_src():
    return str(_old_guard_dir() / "agents" / "opencode-share-guard.js")


def _oc_srcs():
    new = str(AGENTS_DIR / "opencode-share-guard.js")
    return tuple(p for p in (_oc_src(), new) if os.path.isfile(p))


def opencode_check():
    listed = set(_peek(_oc_cfg()).get("plugin") or [])
    ok = any(src in listed for src in _oc_srcs())
    return None if ok else "OpenCode 的沙箱插件没登记"


def opencode_install():
    if not opencode_check():
        return False
    data = _load(_oc_cfg())
    data["plugin"] = [p for p in (data.get("plugin") or []) if "opencode-share-guard.js" not in p] + [_oc_src()]
    _save(_oc_cfg(), data)
    return True


def opencode_remove():
    data = _load(_oc_cfg())
    kept = [p for p in (data.get("plugin") or []) if "opencode-share-guard.js" not in p]
    if kept == (data.get("plugin") or []):
        return False
    data["plugin"] = kept
    _save(_oc_cfg(), data)
    return True


# ---- Antigravity：~/.gemini/config/hooks.json 里单独一组 ----
def _agy_cfg():
    return Path.home() / ".gemini" / "config" / "hooks.json"


def _agy_group(hook=None):
    return {"SessionStart": [{"type": "command", "command": _cmd("start", "agy", hook)}],
            "PreInvocation": [{"type": "command", "command": _cmd("prompt", "agy", hook)}],
            "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": _cmd("tool", "agy", hook)}]}],
            "Stop": [{"type": "command", "command": _cmd("stop", "agy", hook)}]}


def agy_check():
    cur = _peek(_agy_cfg()).get(GROUP)
    ok = any(cur == _agy_group(h) for h in _hooks())
    return None if ok else "Antigravity 的沙箱钩子没装"


def agy_install():
    if not agy_check():
        return False
    data = _load(_agy_cfg())
    data[GROUP] = _agy_group()
    _save(_agy_cfg(), data)
    return True


def agy_remove():
    data = _load(_agy_cfg())
    if GROUP not in data:
        return False
    data.pop(GROUP)
    _save(_agy_cfg(), data)
    return True


# ---- Codex：~/.codex/hooks.json（新钩子要在 Codex 里 /hooks 信任一次） ----
CODEX_EVENTS = {"SessionStart": ("", "start"), "UserPromptSubmit": ("", "prompt"), "PreToolUse": ("*", "tool"), "Stop": ("", "stop")}


def _codex_cfg():
    return Path.home() / ".codex" / "hooks.json"


def _codex_has(entries):
    return any("share/guard/hook.py" in (h.get("command") or "") for m in entries for h in m.get("hooks", []))


def _codex_exact(entries, arg, hook=None):
    return any(h.get("command") == _cmd(arg, "codex", hook) for m in entries for h in m.get("hooks", []))


def codex_check():
    hooks = _peek(_codex_cfg()).get("hooks") or {}
    ok = any(all(_codex_exact(hooks.get(e, []), arg, h) for e, (_, arg) in CODEX_EVENTS.items()) for h in _hooks())
    return None if ok else "Codex 的沙箱钩子没装"


def codex_install():
    if not codex_check():
        return False
    data = _load(_codex_cfg())
    hooks = data.setdefault("hooks", {})
    for event, (matcher, arg) in CODEX_EVENTS.items():
        entries = hooks.setdefault(event, [])
        if not _codex_exact(entries, arg):
            for m in entries:  # 旧路径的守卫钩子换掉；同组里用户自己的钩子保留
                m["hooks"] = [h for h in m.get("hooks", []) if "share/guard/hook.py" not in (h.get("command") or "")]
            entries[:] = [m for m in entries if m.get("hooks")]
            entry = {"hooks": [{"type": "command", "command": _cmd(arg, "codex")}]}
            if matcher:
                entry["matcher"] = matcher
            entries.append(entry)
    _save(_codex_cfg(), data)
    return True


def codex_remove():
    data = _load(_codex_cfg())
    hooks, changed = data.get("hooks") or {}, False
    for event in CODEX_EVENTS:
        kept = [m for m in hooks.get(event, []) if not _codex_has([m])]
        changed |= len(kept) != len(hooks.get(event, []))
        if event in hooks:
            hooks[event] = kept
    if changed:
        _save(_codex_cfg(), data)
    return changed


TARGETS = {"pi": (pi_install, pi_check, pi_remove), "opencode": (opencode_install, opencode_check, opencode_remove),
           "agy": (agy_install, agy_check, agy_remove), "codex": (codex_install, codex_check, codex_remove)}
