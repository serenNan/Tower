"""Codex 会话 rollout 里的派活证据：item_completed/CommandExecution 一条记录同时带命令和输出，增量读，与 Claude 证据同一套缓存。"""
import json

import tower_app.features.sessions.runtimes.mirror_codex_proofs as base


def _command(item):
    """CommandExecution 的 command 是 argv 数组，真实 shell 命令是最后一项（/bin/zsh -lc <cmd>）。"""
    command = item.get('command')
    return command[-1] if isinstance(command, list) and command and isinstance(command[-1], str) else None


def consume(state, line, names):
    if b'agent_started' not in line:
        return
    try:
        obj = json.loads(line)
    except (ValueError, UnicodeError):
        return
    payload = obj.get('payload') if isinstance(obj, dict) else None
    item = payload.get('item') if isinstance(payload, dict) and payload.get('type') == 'item_completed' else None
    if not isinstance(item, dict) or item.get('type') != 'CommandExecution' or item.get('exit_code') not in (0, None):
        return
    started = names(_command(item))
    if started:
        state.proofs.extend(base.started(item.get('aggregated_output'), started))


def read(path, names, tail):
    return base.read(path, names, tail, consume)
