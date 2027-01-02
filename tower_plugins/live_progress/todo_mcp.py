"""可选的官方 MCP v1 stdio 入口：把会话的待办清单写进 <仓库>/.local/todos/<会话id>.json。
写法和身份解析照 agent_message_mcp（同一套 resolve_session / parent_session_id），存储只碰一个 JSON 文件。"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from tower_app import mcp_identity
from tower_app.features.web.core import safe_save
from tower_app.mcp_identity import _ps_argv, host_pane_id, pane_env, parent_session_id, resolve_session
from tower_plugins.live_progress.todo_writer_mode import writer_of

DISABLED_MSG = "实时进度插件没打开，请在设置 → 插件中开启"


def _is_enabled():
    from tower_app.features.web.core import mirror_features as features
    features.reset()
    return features.enabled("live_progress")

STATUSES = ("pending", "in_progress", "completed")
LIMIT, CUT = 50, 300
SAFE_ID = re.compile(r"\A[A-Za-z0-9._:-]{1,200}\Z")  # 会话 id 直接当文件名，先卡形状防路径穿越
SAFE_OWNER = re.compile(r"\A[A-Za-z0-9._:-]{1,64}\Z")  # owner 是 herdr agent 名，形状同上但更短
CLAUDE_SID = "CLAUDE_CODE_SESSION_ID"  # claude 会给 MCP 子进程设这个变量，且等于它自己的 transcript 名
# Claude Code 默认把 MCP 工具放进延迟加载池，模型得先调 ToolSearch 才看得到；带上这个 meta 就常驻，
# 不用改宿主的 ENABLE_TOOL_SEARCH。别的宿主不认这个键，忽略即可。
ALWAYS_LOAD = {"anthropic/alwaysLoad": True}
INSTRUCTIONS = ("多步任务（≥3 步）开工先 todo_write 列清单；开始一步就标 in_progress，做完立即标 completed；"
                "每次传整份清单（整份替换，不是增量）。用户中途提了新要求或改了方向，立即把清单相应加项、改项或删项再继续。"
                "派给子会话并行做的项，填上 owner（那个子会话的 herdr agent 名）。")
# ds 模式：实时进度由后台 DeepSeek 维护（instructions 在 MCP 进程启动时定，切换后需 /mcp 重连或重启才变）
INSTRUCTIONS_DS = "实时进度面板由后台维护，不需要调用 todo_write；调用也不会落盘。"
DS_OK = "ok 实时面板由后台维护，无需再写"


def todos_dir():
    """清单目录 `＜仓库根＞/.local/todos`；每次调用时读环境变量（项目规矩：不在 import 时算）。
    仓库根与 agent_message_store 一样走 git-common-dir：在 worktree 里跑也落到主仓库，镜像页读的是同一份。"""
    override = os.environ.get("TOWER_TODOS_DIR")
    if override:
        return Path(override).expanduser()
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=root,
                            capture_output=True, text=True, timeout=5)
    if result.returncode == 0:
        root = (root / Path(result.stdout.strip())).resolve().parent
    return root / ".local" / "todos"


def todo_path(session_id):
    """会话 id -> 清单文件路径；形状不像会话 id 的抛 ValueError。"""
    if not isinstance(session_id, str) or not SAFE_ID.match(session_id) or session_id in (".", ".."):
        raise ValueError(f"会话 id 不合法：{session_id!r}")
    return todos_dir() / f"{session_id}.json"


def normalize(todos):
    """校验并裁剪成 [{content,status,activeForm,owner}]；不合规抛 ValueError（不写文件）。
    owner 可选：子会话的 herdr agent 名，标在卡片上「谁在做」；没有就是本会话自己在做。"""
    if not isinstance(todos, list):
        raise ValueError("todos 必须是数组")
    if len(todos) > LIMIT:
        raise ValueError(f"清单最多 {LIMIT} 条，收到 {len(todos)} 条")
    out, plain, owned = [], 0, set()
    for i, item in enumerate(todos):
        if not isinstance(item, dict):
            raise ValueError(f"第 {i + 1} 条不是对象")
        content = str(item.get("content") or "").strip()
        if not content:
            raise ValueError(f"第 {i + 1} 条 content 为空")
        status = item.get("status")
        if status not in STATUSES:
            raise ValueError(f"第 {i + 1} 条 status 只能是 {' / '.join(STATUSES)}")
        raw = item.get("owner")
        if raw is not None and not isinstance(raw, str):
            raise ValueError(f"第 {i + 1} 条 owner 要么不写，要么写子会话的 herdr agent 名")
        owner = (raw or "").strip()
        if owner and not SAFE_OWNER.match(owner):
            raise ValueError(f"第 {i + 1} 条 owner 只能是字母、数字和 . _ : -，最长 64 字")
        if status == "in_progress":
            if owner:
                if owner in owned:
                    raise ValueError(f"同一个 owner（{owner}）最多 1 条 in_progress")
                owned.add(owner)
            else:
                plain += 1
        active = str(item.get("activeForm") or "").strip()[:CUT]
        out.append({"content": content[:CUT], "status": status, "activeForm": active or None,
                    "owner": owner or None})
    if plain > 1:
        raise ValueError("不带 owner 时同时最多 1 条 in_progress；多人并行请给每项写明 owner")
    return out


def load(session_id):
    """读当前清单 -> {"session","updated","todos"}；没有文件或读不出来返回 None。"""
    try:
        path = todo_path(session_id)
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("todos"), list):
        return None
    return data


def save(session_id, todos, now=None, extra=None):
    """整份替换：先写同目录临时文件再 os.replace，读者永远看不到半份清单。
    extra：旁路写手带的可选字段（status/next/writer/cursor）；不传则 writer=self，旧的现状/下一步随整份替换消失。"""
    path = todo_path(session_id)
    payload = {"session": session_id, "updated": int(time.time() if now is None else now), "todos": todos,
               "writer": "self", **(extra or {})}
    safe_save.write(path, json.dumps(payload, ensure_ascii=False), sync=True)
    return payload


def summary(payload):
    """-> "ok 2/5"：已完成/总数。"""
    todos = payload["todos"]
    return f'ok {sum(t["status"] == "completed" for t in todos)}/{len(todos)}'


def _parent_is_claude(pid=None):
    """MCP 子进程的直接父进程是不是 claude。
    CLAUDE_CODE_SESSION_ID 会被子进程继承：在 claude 会话的 shell 里起的 codex/pi，它们的 MCP 子进程
    也带着 claude 的 id，认了就会把清单串到 claude 名下。所以只在直系父进程是 claude 时才认这个变量。"""
    argv_info = _ps_argv(os.getppid() if pid is None else pid)
    if argv_info is None:
        return False
    argv = argv_info[1].split()
    return bool(argv) and "claude" in os.path.basename(argv[0]).lstrip("-").lower()


def session_of(session_id, pane_id=None, parent_pid=None):
    """显式 sid 优先，其次 claude 自报的会话 id，再次父进程自带 sid；都拿不到抛 ValueError（不写文件）。"""
    if session_id is not None:
        return resolve_session(session_id, None, None)
    reported = os.environ.get(CLAUDE_SID)
    if reported and SAFE_ID.match(reported) and _parent_is_claude():
        return reported
    inherited = parent_session_id(parent_pid)
    if inherited:
        return inherited
    if pane_id:
        return resolve_session(None, mcp_identity.transport(), pane_id)
    raise ValueError("拿不到会话 id：请用 --session 或 TOWER_AGENT_SESSION 指定")


def require(session_id):
    """工具入口用：resolve() 没给出 id 时先说清「拿不到会话 id」，别落到「会话 id 不合法：None」。"""
    if session_id is None or (isinstance(session_id, str) and not session_id.strip()):
        raise ValueError("拿不到会话 id：请用 --session 或 TOWER_AGENT_SESSION 指定")
    return session_id


def instructions_for(session_id):
    """启动时按模式选 instructions；拿不到会话 id（None）时只能给默认版。"""
    return INSTRUCTIONS_DS if session_id and writer_of(session_id) == "ds" else INSTRUCTIONS


def create_server(resolve):
    """resolve() -> 会话 id（每次工具调用时解析）；纯标准库 stdio MCP 引擎，无需第三方 SDK。"""
    from tower_app.mcp_stdio import StdioMCP

    try:
        started_as = resolve()
    except Exception:  # 宿主握手时解析不出会话 id 不能让 MCP 起不来
        started_as = None
    return add_tools(StdioMCP("tower-todo", instructions=instructions_for(started_as)), resolve)


def add_tools(server, resolve):
    """把 todo_write / todo_read 登记到 server（三合一 tower MCP 也用它）；resolve() -> 会话 id。"""
    @server.tool(meta=ALWAYS_LOAD)
    def todo_write(todos: list[dict]) -> str:
        """整份替换本会话的任务清单。每项 {content, status: pending|in_progress|completed, activeForm, owner}；
        owner 可选，填正在做这一项的子会话 herdr agent 名（如 todo-fix），卡片上会显示「谁在做」；
        不带 owner 的 in_progress 最多 1 条，带 owner 的可并行多条（同一个 owner 最多 1 条）；最多 50 条；
        文字截断到 300 字。返回 "ok 已完成/总数"。实时面板由后台维护（ds 模式）时不落盘，只回一句 ok。"""
        if not _is_enabled():
            return DISABLED_MSG
        try:
            session_id = require(resolve())
            if writer_of(session_id) == "ds":
                return DS_OK
            return summary(save(session_id, normalize(todos)))
        except ValueError as error:
            raise RuntimeError(str(error)) from error

    @server.tool(meta=ALWAYS_LOAD)
    def todo_read() -> dict:
        """返回本会话当前的任务清单 {"session","updated","todos"}；还没写过时 todos 为空。"""
        if not _is_enabled():
            return {"disabled": True, "message": DISABLED_MSG, "todos": []}
        try:
            session_id = require(resolve())
            return load(session_id) or {"session": session_id, "updated": None, "todos": []}
        except ValueError as error:
            raise RuntimeError(str(error)) from error

    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Tower 会话待办清单 MCP（只使用 stdio）")
    parser.add_argument("--session", default=os.environ.get("TOWER_AGENT_SESSION"),
                        help="本 MCP 进程所属的真实 session id")
    args = parser.parse_args(argv)
    from tower_app.features.web.core import fail_log
    fail_log.watch("待办服务")  # 宿主是导入 main 来启动的，不走入口块
    pane_id, parent_pid = pane_env(), os.getppid()  # agy 留下的 ${HERDR_PANE_ID} 占位符不算真 pane
    try:
        fixed = session_of(args.session, pane_id or host_pane_id(), parent_pid) if args.session is not None else None
    except ValueError as error:
        parser.error(str(error))
    # 未显式给 sid 时不在启动时解析：宿主握手失败会让整个 MCP 不可用，改为每次工具调用再解析。
    resolve = (lambda: fixed) if fixed is not None else (
        lambda: session_of(None, pane_id or host_pane_id(), parent_pid))
    try:
        server = create_server(resolve)
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
