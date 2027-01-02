"""hooks-agy 条目：Antigravity（agy）的 hooks.json 形状与其余宿主不同，单独适配。

agy 的形状是「组名 -> 事件 -> handler 列表」，handler 直接是 {type, command, timeout}：

    {"tower-board": {"Stop": [{"type": "command", "command": "…", "timeout": 10}]}}

其他宿主是「事件 -> 组列表（组里再套 hooks）」。所以不能复用 setup_hooks。
判据：命令里带我方脚本路径（marker），只认这一组，别人的组（clawd、orca-status）原样保留。"""
from . import setup_base as base
from . import setup_files as files

def _entries(conf):
    """item 的 entries -> {事件: [handler]}；handler 用 base.command_of 生成。"""
    return conf.get("entries") or []


def _owned(group, item, cmd=None):
    """这一组是不是我们加的：组内任一 handler 的命令带我们的脚本路径 / marker。"""
    if not isinstance(group, dict):
        return False
    marks = [m for m in (item.get("script"), item.get("marker"), cmd) if m]
    for handlers in group.values():
        for hook in handlers if isinstance(handlers, list) else []:
            if not isinstance(hook, dict):
                continue
            command = str(hook.get("command") or "")
            if any(mark in command for mark in marks):
                return True
    return False


def apply(host, item, conf, values, dry_run):
    path = files.expand(conf["file"])
    data = files.read_json(path)
    changes = []
    for entry_cfg in _entries(conf):
        event = entry_cfg["event"]
        cmd = base.command_of(item, entry_cfg, values)
        name = conf.get("group") or item["id"]
        group = data.get(name)
        handlers = group.get(event) if isinstance(group, dict) else None
        if any(_owned({event: [h]}, item, cmd) for h in (handlers if isinstance(handlers, list) else [])):
            continue
        changes.append(f"{host}: {name}.{event}")
        if not dry_run:
            if not isinstance(group, dict):
                group = {}
            prev = handlers if isinstance(handlers, list) else []
            group[event] = [*prev, {"type": "command", "command": cmd, "timeout": conf.get("timeout", 10)}]
            data[name] = group
    if changes and not dry_run:
        files.backup(path)
        files.write_json(path, data)
    return changes, []


def remove(host, item, conf, dry_run):
    path = files.expand(conf["file"])
    data = files.read_json(path)
    changes = []
    name = conf.get("group") or item["id"]
    group = data.get(name)
    if not isinstance(group, dict):
        return [], []
    for entry_cfg in _entries(conf):
        event = entry_cfg["event"]
        handlers = group.get(event)
        if not isinstance(handlers, list):
            continue
        kept = [h for h in handlers if not _owned({event: [h]}, item)]
        if len(kept) == len(handlers):
            continue
        changes.append(f"{host}: {name}.{event}")
        if kept:
            group[event] = kept
        else:
            group.pop(event, None)
    if changes and not dry_run:
        files.backup(path)
        if group:
            data[name] = group
        else:
            data.pop(name, None)
        files.write_json(path, data)
    return changes, []


def state(host, item, conf):
    return installed(host, item, conf)


def installed(host, item, conf):
    """-> (全都装了没, 已装几条/共几条)。"""
    try:
        data = files.read_json(conf["file"])
    except files.ConfigError:
        return False, f"0/{len(_entries(conf))}"
    name = conf.get("group") or item["id"]
    group = data.get(name)
    total = len(_entries(conf))
    hit = 0
    for entry_cfg in _entries(conf):
        handlers = group.get(entry_cfg["event"]) if isinstance(group, dict) else None
        if any(_owned({entry_cfg["event"]: [h]}, item) for h in (handlers if isinstance(handlers, list) else [])):
            hit += 1
    return hit == total, f"{hit}/{total}"
