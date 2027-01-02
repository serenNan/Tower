"""MCP 条目：JSON 宿主直接改配置；Codex 走 TOML 文本最小编辑（只增删我方那一节）。"""
import json
import os
import re
from pathlib import Path

from . import setup_base as base
from . import setup_files as files
from . import setup_toml as toml_edit

PLACEHOLDER = re.compile(r"\$\{[^}]*\}")  # 未展开的 ${X}：agy 不替换，会原样覆盖进程继承的真值


def _agy_env(env):
    """agy 不展开 ${VAR}：这类 env 项会把本该继承的真值盖成字面量，一律不写（真路径保留）。"""
    return {k: v for k, v in env.items() if not (isinstance(v, str) and PLACEHOLDER.search(v))}


def _resolved_command(server, values):
    """若配置了编译好的轻转发壳且本机可执行，优先用它省去每会话一份 Python 常驻内存。"""
    proxy_bin = server.get("proxy_bin")
    if proxy_bin and os.path.isfile(proxy_bin) and os.access(proxy_bin, os.X_OK):
        return proxy_bin, ["--repo", values["repo"], "--python", values["python"]]
    return server["command"], list(server.get("args", []))


def entry_of(host, server, values):
    """按宿主格式造一条 MCP 条目。"""
    server = files.subst(server, values)
    cmd, args = _resolved_command(server, values)
    if host == "opencode":
        entry = {"type": "local", "command": [cmd, *args],
                 "enabled": True}
        if server.get("env"):
            entry["environment"] = dict(server["env"])
        return entry
    entry = {"command": cmd, "args": args}
    if server.get("env"):
        entry["env"] = dict(server["env"])
    if host in ("pi", "claude") and server.get("description"):
        entry["description"] = server["description"]
    if host == "claude":
        entry["type"] = "stdio"
    if host == "agy":  # agy 的 mcp_config.json 只认 command/args/env，多出来的键会被拒
        entry.pop("description", None)
        entry["disabled"] = False
        if "env" in entry:
            env = _agy_env(entry["env"])
            if env:
                entry["env"] = env
            else:
                entry.pop("env")
    return entry


def target_of(host, item, conf):
    if host == "codex":
        return f"{conf['table']}.{item['server']['name']}"
    return "/".join([*conf["path"], item["server"]["name"]])


# ---- JSON 宿主 --------------------------------------------------------------

def _json_apply(host, item, conf, values, dry_run):
    path = files.expand(conf["file"])
    data = files.read_json(path)
    holder = data
    for key in conf["path"]:
        node = holder.get(key)
        if not isinstance(node, dict):
            node = {}
            holder[key] = node
        holder = node
    name = item["server"]["name"]
    entry = entry_of(host, item["server"], values)
    if holder.get(name) == entry:
        return [], []
    if not dry_run:
        files.backup(path)
        holder[name] = entry
        files.write_json(path, data)
    return [f"{host}: {target_of(host, item, conf)}"], []


def _json_remove(host, item, conf, dry_run):
    path = files.expand(conf["file"])
    data = files.read_json(path)
    holder = data
    for key in conf["path"]:
        holder = holder.get(key) if isinstance(holder, dict) else None
    name = item["server"]["name"]
    entry = holder.get(name) if isinstance(holder, dict) else None
    if not isinstance(entry, dict) or not base.matches(entry, item):
        return [], []
    if not dry_run:
        files.backup(path)
        del holder[name]
        files.write_json(path, data)
    return [f"{host}: {target_of(host, item, conf)}"], []


# ---- Codex（TOML） ----------------------------------------------------------

def toml_wanted(conf, entry):
    """期望的 `[mcp_servers.<name>]` 内容：键 -> TOML 字面量。"""
    wanted = {"command": json.dumps(entry["command"], ensure_ascii=False),
              "args": json.dumps(entry.get("args") or [], ensure_ascii=False)}
    wanted.update({k: v for k, v in (conf.get("toml_keys") or {}).items()})
    return wanted


def _toml_text(path):
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise files.ConfigError(f"{path} 读不了：{exc}") from exc


def _toml_apply(host, item, conf, values, dry_run):
    path = files.expand(conf["file"])
    table = target_of(host, item, conf)
    text = _toml_text(path)
    wanted = toml_wanted(conf, entry_of(host, item["server"], values))
    if toml_edit.matches(text.splitlines(), table, wanted):
        return [], []
    new, changed = toml_edit.upsert(text, table, wanted)
    if changed and not dry_run:
        files.backup(path)
        files.write_text(path, new)
    return ([f"{host}: {table}"], []) if changed else ([], [])


def _toml_remove(host, item, conf, dry_run):
    path = files.expand(conf["file"])
    table = target_of(host, item, conf)
    text = _toml_text(path)
    lines = text.splitlines()
    span = toml_edit.section_range(lines, table)
    if span is None:
        return [], []
    body = "\n".join(lines[span[0]:span[1]])
    if not base.matches({"raw": body}, item):
        return [], [f"{host}: {table} 不是我们装的（里面没有 {item['marker']}），没动"]
    new, changed = toml_edit.drop(text, table)
    if changed and not dry_run:
        files.backup(path)
        files.write_text(path, new)
    return [f"{host}: {table}"], []


# ---- 统一入口 ---------------------------------------------------------------

def apply(host, item, conf, values, dry_run):
    if conf["type"] == "mcp-cli":
        return _toml_apply(host, item, conf, values, dry_run)
    return _json_apply(host, item, conf, values, dry_run)


def remove(host, item, conf, dry_run):
    if conf["type"] == "mcp-cli":
        return _toml_remove(host, item, conf, dry_run)
    return _json_remove(host, item, conf, dry_run)


def state(host, item, conf):
    """-> (是否装好, 指向哪)。"""
    path = files.expand(conf["file"])
    table = target_of(host, item, conf)
    if conf["type"] == "mcp-cli":
        text = _toml_text(path)
        lines = text.splitlines()
        span = toml_edit.section_range(lines, table)
        if span is None:
            return False, ""
        body = "\n".join(lines[span[0]:span[1]])
        if not base.matches({"raw": body}, item):
            return False, ""
        read = toml_edit.read(lines, table)
        command = read.get("command", "").strip('"')
        try:  # args 在 TOML 里是 JSON 字面量，摊开成命令行给人看
            args = " ".join(map(str, json.loads(read.get("args") or "[]")))
        except ValueError:
            args = read.get("args", "")
        return True, f"{command} {args}".strip()
    data = files.read_json(path)
    for key in conf["path"]:
        data = data.get(key) if isinstance(data, dict) else None
    entry = data.get(item["server"]["name"]) if isinstance(data, dict) else None
    if not isinstance(entry, dict) or not base.matches(entry, item):
        return False, ""
    cmd = entry.get("command") or []
    target = " ".join(map(str, cmd)) if host == "opencode" else \
        f"{entry.get('command') or ''} {' '.join(map(str, entry.get('args') or []))}"
    return True, target.strip()
