"""hooks 条目：合并进宿主的 hooks JSON，只认命令里带我方脚本路径的组。"""
from . import setup_base as base
from . import setup_files as files


def _hooks_of(data, key):
    """-> (hooks dict, 需不需要改 structure)。不是 dict 就当空的，别炸。"""
    hooks = data.get(key)
    return (hooks if isinstance(hooks, dict) else {}), not isinstance(hooks, dict)


def _groups(hooks, event):
    """某事件的 hook 组列表；值是 null / 不是列表都当空列表。"""
    groups = hooks.get(event)
    return groups if isinstance(groups, list) else []


def hook_matches(group, item, cmd=None):
    """这条组是不是我们加的：命令里带我们的脚本路径 / marker（或与期望命令一致）。"""
    if not isinstance(group, dict):
        return False
    marks = [m for m in (item.get("script"), item.get("marker"), cmd) if m]
    for hook in group.get("hooks") or []:
        if not isinstance(hook, dict):
            continue
        command = str(hook.get("command") or "")
        if any(mark in command for mark in marks):
            return True
    return False


def apply(host, item, conf, values, dry_run):
    path = files.expand(conf["file"])
    data = files.read_json(path)
    key = conf["key"]
    hooks, broken = _hooks_of(data, key)
    changes = []
    for entry_cfg in conf["entries"]:
        event = entry_cfg["event"]
        cmd = base.command_of(item, entry_cfg, values)
        groups = _groups(hooks, event)
        if any(hook_matches(g, item, cmd) for g in groups):
            continue
        group = {"hooks": [{"type": "command", "command": cmd, "timeout": conf.get("timeout", 10)}]}
        if entry_cfg.get("matcher"):
            group = {"matcher": entry_cfg["matcher"], **group}
        changes.append(f"{host}: {key}.{event}")
        if not dry_run:
            hooks[event] = [*groups, group]
    if changes and not dry_run:
        files.backup(path)
        if broken:  # 原来是 null / 列表：换成 dict 才能放我们的组
            data[key] = hooks
        files.write_json(path, data)
    return changes, []


def remove(host, item, conf, dry_run):
    path = files.expand(conf["file"])
    data = files.read_json(path)
    key = conf["key"]
    hooks, _ = _hooks_of(data, key)
    changes, notes = [], []
    for event, groups in list(hooks.items()):
        if not isinstance(groups, list):
            continue
        kept = [g for g in groups if not hook_matches(g, item)]
        if len(kept) == len(groups):
            continue
        changes.append(f"{host}: {key}.{event}")
        if kept:
            hooks[event] = kept
        else:
            hooks.pop(event)
    if changes and not dry_run:
        files.backup(path)
        data[key] = hooks
        files.write_json(path, data)
    return changes, notes


def state(host, item, conf):
    return installed(host, item, conf)


def installed(host, item, conf):
    """-> (全都装了没, 已经装了几条/共几条)。"""
    try:
        data = files.read_json(conf["file"])
    except files.ConfigError:
        return False, f"0/{len(conf['entries'])}"
    hooks, _ = _hooks_of(data, conf["key"])
    total = len(conf["entries"])
    hit = sum(1 for entry_cfg in conf["entries"]
              if any(hook_matches(g, item) for g in _groups(hooks, entry_cfg["event"])))
    return hit == total, f"{hit}/{total}"


def trust_state(item, conf):
    """Codex 要进 `/hooks` 信任过才生效。

    `config.toml` 里 `[hooks.state."<文件>:<蛇形事件>:<组序号>:0"]` 的 `trusted_hash`
    是 Codex 自己按它内部算法算的命令摘要——我们没法本地复算出「当前这条还没变」，
    所以这里只区分「登记过 / 没登记」：
    - 没登记 -> pending（装完就要去信任）
    - 登记了 -> recorded（可能还是旧命令的摘要，一律让用户进 /hooks 确认）
    """
    if not conf.get("trust_file"):
        return "n/a"
    try:
        state = files.read_toml(conf["trust_file"]).get("hooks", {}).get("state") or {}
        hooks, _ = _hooks_of(files.read_json(conf["file"]), conf["key"])
    except files.ConfigError:
        return "unknown"
    if not isinstance(state, dict) or not state:
        return "pending"
    path = files.expand(conf["file"])
    keys = [f"{path}:{base.snake(cfg['event'])}:{index}:0"
            for cfg in conf["entries"]
            for index, group in enumerate(_groups(hooks, cfg["event"]))
            if hook_matches(group, item)]
    if not keys:
        return "pending"
    return "recorded" if all(key in state for key in keys) else "pending"
