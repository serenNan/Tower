#!/usr/bin/env python3
"""todo_nudge.py — 多步活没列待办时，干活中提醒一次。

三家宿主（Claude Code / Codex / pi）共用这一份判定：每次工具调用给「本轮」计数
（本轮 = 从最后一条真人输入起）；本轮调过 todo_write 就永不提醒；数到第 3 次仍没调，
就在这次工具结果后附一句提醒，每轮最多一次。计数状态按会话 id 存
$TMPDIR/tower-todo-nudge/<id>.json（TOWER_TODO_NUDGE_DIR 可覆盖），不读 transcript。

用法
- `--event prompt`：真人输入（Claude 的 UserPromptSubmit / pi 的 input），清零计数
- `--event tool`：工具调用后（PostToolUse / pi 的 tool_result），计数并按需吐提醒
- `--host claude|codex`：吐 PostToolUse 的 hookSpecificOutput JSON（两家协议一致）；`--host pi|text`：吐纯文本
- 会话 id / 工具名按 `--session` `--tool` 取，缺了就从 stdin 的 hook JSON 里读

任何异常静默放行（exit 0、无输出），不影响宿主。只用标准库最小面，单次调用 ~20ms。
"""
import json
import os
import re
import sys
import time

WARN_AT = 3            # 第 3 次工具调用时提醒
STALE = 2 * 3600       # 状态超过 2 小时视为上一轮残留，直接清零
TODO_MARK = "todowrite"  # 工具名去掉 _- 再小写后含它就当作已列待办（mcp__tower__todo_write / 旧 mcp__tower-todo__todo_write / TodoWrite 皆中）
MSG = "本轮已多步操作，请用 todo_write 列清单并更新。"


def state_dir():
    """状态目录；每次调用时读环境变量（不在 import 时钉死）。默认固定 /private/tmp/tower-nudge：
    不用 tempfile.gettempdir()（系统 TMPDIR 文件极多时探测很慢，会拖钩子超时）。状态只是 2 小时内的计数，丢了无妨。"""
    return os.environ.get("TOWER_TODO_NUDGE_DIR") or "/private/tmp/tower-nudge"


def safe_name(value):
    """会话 id 当文件名，先卡形状防路径穿越；清完为空就放弃。"""
    text = "".join(c for c in str(value or "") if c.isalnum() or c in "._:-")
    return "" if text in ("", ".", "..") or ".." in text else text[:200]


def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save(path, state):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def step(state, event, tool):
    """推进一轮的计数，返回该附的提醒文本（不需要就 None）；state 原地改。"""
    now = time.time()
    stale = bool(state) and now - float(state.get("ts") or 0) > STALE
    if event == "prompt" or not state or stale:
        state.clear()
        state.update(count=0, wrote=False, warned=False)
    state["ts"] = now
    if event == "prompt":
        return None
    if TODO_MARK in str(tool or "").lower().replace("_", "").replace("-", ""):
        state["wrote"] = True
        return None
    state["count"] = int(state.get("count") or 0) + 1
    if state["wrote"] or state["warned"] or state["count"] < WARN_AT:
        return None
    state["warned"] = True
    return MSG


def emit(host, text):
    if host in ("claude", "codex"):  # 两家的 PostToolUse 输出协议一致
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": text}}, ensure_ascii=False))
    else:
        print(text)


def options(argv):
    """--host/--event/--session/--tool；认不出的参数忽略，不报错（宿主可能加字段）。"""
    out = {"host": "text", "event": "tool", "session": "", "tool": None}
    for i, arg in enumerate(argv):
        name = arg[2:] if arg.startswith("--") else ""
        if name in out and i + 1 < len(argv):
            out[name] = argv[i + 1]
    return out


def read_payload(stdin):
    """读 hook 喂的 JSON。超过读取上限（工具输出很大）时解析会失败，
    这时从前段的字段正则里抢 session_id / 工具名，不能因为一次大输出就永久静默。"""
    try:
        raw = (stdin or sys.stdin).read(1_000_001)
    except Exception:
        return {}
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return _salvage(raw[:200_000])


def _salvage(head):
    """从截断的 JSON 开头抢字段；抢不到就算了（上层判空会静默放行）。"""
    found = {}
    for key in ("session_id", "sessionId", "tool_name", "toolName"):
        match = re.search(r'"%s"\s*:\s*"([^"\\]{1,200})"' % key, head)
        if match:
            found[key] = match.group(1)
    return found


def _repo_root():
    return os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", ".."))


def _plugin_enabled():
    """纯标准库直读 features.json 判断 live_progress 插件是否开启，避免每次钩子触发导入整个 tower_app（保持 ~20ms）。"""
    try:
        override = os.environ.get("TOWER_FEATURES_FILE")
        if override:
            path = os.path.expanduser(override)
        else:
            root = _repo_root().split("/.claude/worktrees/")[0]
            path = os.path.join(root, ".local", "features.json")
        if not os.path.isfile(path):
            return True
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return not (isinstance(data, dict) and data.get("live_progress") is False)
    except Exception:
        return True


def ds_mode(sid):
    """该会话的实时面板是否由后台 DeepSeek 写（是就不提醒）。只在真要出提醒时才查，平时不多花 import；读不出一律当 self。"""
    try:
        root = _repo_root()
        if root not in sys.path:
            sys.path.append(root)
        from tower_plugins.live_progress import todo_writer_mode
        return todo_writer_mode.writer_of(sid) == "ds"
    except Exception:
        return False


def main(argv=None, stdin=None):
    try:
        if not _plugin_enabled():
            return 0
        opts = options(argv if argv is not None else sys.argv[1:])
        session, tool = opts["session"], opts["tool"]
        if not session or (opts["event"] == "tool" and tool is None):
            data = read_payload(stdin)
            session = session or data.get("session_id") or data.get("sessionId") or ""
            if tool is None:
                tool = data.get("tool_name") or data.get("toolName") or ""
        sid = safe_name(session)
        if not sid:
            return 0
        path = os.path.join(state_dir(), sid + ".json")
        state = load(path)
        text = step(state, opts["event"], tool)
        save(path, state)
        if text and not ds_mode(sid):
            emit(opts["host"], text)
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
