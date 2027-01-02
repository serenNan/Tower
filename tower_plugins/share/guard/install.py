"""全局守卫安装：Claude 钩子幂等写进 ~/.claude/settings.json；Pi、OpenCode、Antigravity、Codex 见 targets.py；并装好沙箱运行器。

用法：python3 -m tower_plugins.share.guard.install install|uninstall|status
写前备份 settings.json；已装则不重复写；钩子命令按仓库现有写法带「脚本在才跑」的保护，仓库搬走也不会卡住会话。"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import srt_cfg, state, targets

MARK = "share/guard/hook.py"
EVENTS = {"SessionStart": ("", "start"), "UserPromptSubmit": ("", "prompt"), "PreToolUse": ("*", "tool"), "Stop": ("", "stop")}


def settings_path():
    return Path.home() / ".claude" / "settings.json"


def _cmd(python, hook, arg):
    return f"if [ -f '{hook}' ]; then '{python}' '{hook}' {arg}; fi"


def _has(entries):
    return any(MARK in (h.get("command") or "") for m in entries for h in m.get("hooks", []))


def apply(settings, python, hook):
    """-> (新设置, 是否改了)。"""
    hooks = settings.setdefault("hooks", {})
    changed = False
    for event, (matcher, arg) in EVENTS.items():
        entries = hooks.setdefault(event, [])
        if not _has(entries):
            entry = {"hooks": [{"type": "command", "command": _cmd(python, hook, arg)}]}
            if matcher:
                entry["matcher"] = matcher
            entries.append(entry)
            changed = True
    return settings, changed


def remove(settings):
    hooks = settings.get("hooks", {})
    changed = False
    for event in EVENTS:
        kept = []
        for m in hooks.get(event, []):
            hs = [h for h in m.get("hooks", []) if MARK not in (h.get("command") or "")]
            changed |= len(hs) != len(m.get("hooks", []))
            if hs:
                kept.append({**m, "hooks": hs})
        if event in hooks:
            hooks[event] = kept
    return settings, changed


def _save(path, data):
    if path.exists():
        shutil.copy2(path, path.with_name(f"{path.name}.bak-share-guard-{time.strftime('%Y%m%d%H%M%S')}"))
    tmp = path.with_suffix(".tmp-share-guard")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


SUPPORTED = ("claude", *targets.TARGETS)


def ready(agent="claude"):
    """-> None（这个程序的守卫与运行器都装好）或中文原因。建沙箱分享前查。"""
    if agent not in SUPPORTED:
        return "这类会话还不支持沙箱"
    if not srt_cfg.srt_cli().is_file() or not srt_cfg.node_bin():
        return "沙箱运行器没装好，先装好再建沙箱分享"
    if agent != "claude":
        why = targets.TARGETS[agent][1]()
        return f"沙箱守卫还没装好（{why}），先装好再建沙箱分享" if why else None
    try:
        hooks = json.loads(settings_path().read_text()).get("hooks", {})
    except (OSError, ValueError):
        hooks = {}
    if not all(_has(hooks.get(e, [])) for e in EVENTS):
        return "沙箱守卫还没装好（全局钩子缺失），先装好再建沙箱分享"
    return None


def share_block(sid, agent="claude"):
    """-> None 或中文原因：沙箱分享能否把访客消息交给会话 sid（建、改、每次投递前都查）。"""
    why = ready(agent)
    if why:
        return why
    if not state.guard_seen(sid):
        hint = "，Codex 还要先在 /hooks 里信任新钩子" if agent == "codex" else ""
        return f"守卫对这个会话还没生效（它在守卫装好前就启动了{hint}）：重开这个会话，或先在里面发一句话，再选沙箱"
    return None


def deliver_block(share):
    """投递前复查：沙箱分享的守卫还在、会话启动时加载过守卫；全权限分享不查。"""
    if (share or {}).get("access", "full") == "full":
        return None
    agent, _, sid = str(share.get("session_identity", "")).partition(":")
    return share_block(sid, agent or "claude")


def ensure_runtime():
    """装沙箱运行器（锁定版本）；已装跳过。-> 是否可用。"""
    if srt_cfg.srt_cli().is_file():
        return True
    d = state.main_root() / "tools" / "share-guard"
    r = subprocess.run(["npm", "ci" if (d / "package-lock.json").exists() else "install", "--no-audit", "--no-fund"],
                       cwd=d, capture_output=True, text=True, timeout=600)
    if r.returncode:
        print(f"npm 退出码 {r.returncode}：{r.stderr.strip()[:300]}", file=sys.stderr)
    return srt_cfg.srt_cli().is_file()


def main(argv=None):
    act = (sys.argv[1:] if argv is None else argv)[:1] or ["status"]
    path = settings_path()
    data = json.loads(path.read_text()) if path.exists() else {}
    hook = str(state.main_root() / "tower_app" / "features" / "web" / "share" / "guard" / "hook.py")
    python = shutil.which("python3", path="/opt/homebrew/bin:/usr/local/bin:/usr/bin") or "/usr/bin/python3"
    if act == ["install"]:
        ok = ensure_runtime()
        data, changed = apply(data, python, hook)
        if changed:
            _save(path, data)
        others = []
        for name, (inst, _, _) in targets.TARGETS.items():
            try:
                others += [name] if inst() else []
            except targets.Unreadable as e:
                print(f"{name} 跳过：{e}", file=sys.stderr)
        print(f"Claude 钩子{'已写入' if changed else '已在'}；新装：{'、'.join(others) or '无'}；"
              f"沙箱运行器{'可用' if ok else '不可用（访客轮命令将一律拒绝）'}")
        return 0 if ok else 1
    if act == ["uninstall"]:
        data, changed = remove(data)
        if changed:
            _save(path, data)
        others = []
        for name, (_, _, rm) in targets.TARGETS.items():
            try:
                others += [name] if rm() else []
            except targets.Unreadable as e:
                print(f"{name} 跳过：{e}", file=sys.stderr)
        print(f"Claude 钩子{'已移除' if changed else '本来就没装'}；另移除：{'、'.join(others) or '无'}")
        return 0
    for agent in SUPPORTED:
        print(f"{agent}：{ready(agent) or '就绪'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
