"""resident_restart 的本机接口；导入和构造均无副作用。"""
import contextlib
import fcntl
import json
import os
import subprocess
import time as clock
from datetime import datetime
from pathlib import Path

from tower_app.features.sessions.resident.resident_restart_diagnostics import error_code, exit_state, marker_text, machine_code, screen_markers, snapshot_text
from tower_app.features.sessions.resident import resident_restart_activity as activity, resident_restart_target as target
from tower_app.features.sessions.resident.resident_restart_identity import resolve

IDLE_STATES = frozenset({"idle", "done"})
class HerdrError(ValueError):
    """短消息保持原样，只额外保留 error.code 供调用方判断。"""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def pending_items(board):
    items = board.get("awaiting_items")
    if not isinstance(items, list):
        summary = board.get("awaiting", "")
        items = summary.splitlines() if isinstance(summary, str) else []
    return [item for item in items if isinstance(item, str) and item.strip() not in {"", "无"}]


def handoff_error(content):
    if not content.strip():
        reason = "为空"
    elif len(content) > 6000:
        reason = "超长"
    elif "## 待拍事项" not in [line.strip() for line in content.splitlines()]:
        reason = "缺少「## 待拍事项」标题"
    else:
        return ""
    return f"接管书{reason}（{len(content)} 字符；上限 6000）"


class System:
    time = staticmethod(clock.time)
    monotonic = staticmethod(clock.monotonic)
    sleep = staticmethod(clock.sleep)

    def __init__(self, root):
        self.root = root
        # 本次运行起点，与 stamp()[0] 同量纲（纳秒）；接管书不早于它才算本次交班。
        self.started_ns = clock.time_ns()

    def call(self, *args):
        if os.environ.get("HERDR_ENV") != "1":
            raise ValueError("HERDR_ENV 非 1，拒绝从 Herdr 外部操作")
        try:
            result = subprocess.run(["herdr", *args], capture_output=True,
                                    text=True, timeout=45, check=False)
        except subprocess.TimeoutExpired as error:
            raise TimeoutError("herdr 命令超时") from error
        if result.returncode:
            # stderr 可能包含 prompt/配置/密钥：只保留受限长度的机器错误码。
            code = error_code(result.stdout, result.stderr)
            raise HerdrError(
                f"herdr {' '.join(args[:2])} 失败（{result.returncode}）"
                + (f" code={code}" if code else ""), code)
        try:
            return json.loads(result.stdout)["result"]
        except (ValueError, KeyError) as error:
            raise ValueError("herdr 响应不可解析") from error

    def read_pane(self, pane, lines=120):
        """可见屏原文；stderr 和屏幕内容都不进日志。"""
        if os.environ.get("HERDR_ENV") != "1":
            raise ValueError("HERDR_ENV 非 1，拒绝从 Herdr 外部操作")
        command = ["herdr", "pane", "read", pane, "--source", "visible",
                   "--lines", str(lines)]
        try:
            result = subprocess.run(command, capture_output=True, text=True,
                                    timeout=45, check=False)
        except subprocess.TimeoutExpired as error:
            raise TimeoutError("herdr pane read 超时") from error
        if result.returncode:
            raise ValueError(f"herdr pane read 失败（{result.returncode}）")
        return result.stdout

    AGENT_READ_ATTEMPTS = 3
    AGENT_READ_GAP = 2.0

    def agent(self, name):
        """高负载下 herdr 可能短暂返回空会话，隔两秒重查；仍空才报错。"""
        for attempt in range(self.AGENT_READ_ATTEMPTS):
            agent = self.call("agent", "get", name)["agent"]
            if agent.get("name") != name or agent.get("agent") != "claude":
                raise ValueError("常驻台身份不明确：agent 名或类型不符")
            session = agent.get("agent_session")
            if isinstance(session, dict) and session.get("value"):
                return agent
            if attempt + 1 < self.AGENT_READ_ATTEMPTS:
                self.sleep(self.AGENT_READ_GAP)
        raise ValueError("常驻台身份不明确：会话 ID 为空")

    def process_info(self, pane):
        return self.call("pane", "process-info", "--pane", pane)["process_info"]

    def claude_process(self, pane):
        processes = self.process_info(pane)["foreground_processes"]
        candidates = [p for p in processes if p.get("argv") and
                      Path(p["argv"][0]).name == "claude"]
        if len(candidates) != 1:
            raise ValueError("无法唯一确认 Claude 原进程和参数")
        return candidates[0]

    def snapshot(self, resident):
        name = resident[1]
        agent = resolve(self, name)
        process = self.claude_process(agent["pane_id"])
        for cwd in (agent.get("cwd"), process.get("cwd")):
            if not isinstance(cwd, str) or not Path(cwd).is_absolute():
                raise ValueError("无法确认原启动基准或 Claude 工作目录")
        sid = agent["agent_session"]["value"]
        # sid 必须是文件名，拒绝任意路径。
        if Path(sid).name != sid:
            raise ValueError("会话 ID 非法")
        board = json.loads((self.root / ".local/board-status" / f"{sid}.json").read_text())
        if (board.get("session_id") != sid or not isinstance(board.get("state"), str)
                or not isinstance(board.get("awaiting"), str)):
            raise ValueError("看板会话 ID/状态缺失或不匹配")
        transcript = Path(board["transcript"]) if board.get("transcript") else None
        if transcript is None:
            matches = list((Path.home() / ".claude/projects").glob(f"*/{sid}.jsonl"))
            if len(matches) != 1:
                raise ValueError("无法定位唯一 transcript")
            transcript = matches[0]
        return {"agent": agent, "process": process, "board": board,
                "modified": transcript.stat().st_mtime,
                # 真实活动时间（摘要/系统注入不算）；读不清给 None，调用方据此跳过而不是当空闲。
                "active": activity.last_activity(transcript)}

    @staticmethod
    def stamp(path):
        try:
            info = path.stat()
            return info.st_mtime_ns, info.st_size
        except FileNotFoundError:
            return None

    @staticmethod
    def valid_handoff(path):
        try:
            content = path.read_text(encoding="utf-8")
            return not handoff_error(content)
        except FileNotFoundError:
            return False

    def prompt(self, name, text):
        from tower_app.features.sessions.resident.resident_restart_startup import prompt_after_startup
        prompt_after_startup(self, name, text)

    @staticmethod
    def pid_exists(pid):
        try:
            os.kill(pid, 0)  # 信号 0 只查询，不发送信号。
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def expected_cwd(self, data):
        """本次启动核准的落点：显式 --worktree 要先解析成同仓库注册的那个 worktree。

        解析不出来就在**关旧会话之前**停住——关掉一个起不回来的常驻台比不重启更糟。
        """
        argv = (data.get("process") or {}).get("argv") or []
        cwd = (data.get("process") or {}).get("cwd") or (data.get("agent") or {}).get("cwd")
        want = target.target(argv, cwd)
        if not want.is_absolute():
            raise ValueError("核准的启动落点不是绝对路径，不重启")
        return want

    def exit_session(self, data, handoff=None):
        """仅提交 /exit；必须确认旧 PID 消失、名称释放且 shell 回前台。"""
        from tower_app.features.sessions.resident.resident_restart_exit import KeepWorktree
        self.expected_cwd(data)  # 落点核准不过就别关旧会话
        agent = data["agent"]
        current = self.agent(agent["name"])
        if (any(current[key] != agent[key] for key in
                ("name", "pane_id", "agent_session", "cwd")) or
                current["agent_status"] not in IDLE_STATES):
            raise ValueError("退出前会话状态发生变化")
        keep = KeepWorktree(self, data, handoff)
        self.call("agent", "prompt", agent["name"], "/exit")
        deadline = self.monotonic() + 60
        while True:
            state = exit_state(self, data)
            exited = (not state["old_pid_alive"] and not state["old_pid_in_foreground"]
                      and not state["name_registered"] and not state["pane_registered"]
                      and state["shell_foreground"])
            if exited:
                detail = " " + snapshot_text(state)
                if not state["shell_unique"] or not state["shell_cwd_matches"]:
                    raise ValueError("shell 工作目录与原启动基准不同，未启动新会话"
                                     + detail + marker_text(self, data))
                return
            # 先取证再判截止：截止那一轮也拿到当轮事实，绝不沿用上一轮。
            if self.monotonic() >= deadline:
                raise TimeoutError(
                    "/exit 后未确认旧进程退出且 shell 就绪，未启动新会话 "
                    + snapshot_text(state) + marker_text(self, data))
            if state["old_pid_alive"] and state["old_pid_in_foreground"]:
                keep.confirm_tasks()
                keep.confirm()
            self.sleep(1)

    def start(self, command):
        try:
            self.call(*command[1:])
        except (ValueError, TimeoutError):
            from tower_app.features.sessions.resident.resident_restart_startup import recover_mods, start_target
            target = start_target(command)
            if target is None or not recover_mods(self, *target):
                raise

    def verify_started(self, data):
        old = data["agent"]
        fresh = self.agent(old["name"])
        if (fresh["pane_id"] != old["pane_id"] or fresh["cwd"] != old["cwd"] or
                fresh["agent_session"] == old["agent_session"]):
            raise ValueError("未确认新会话身份和启动目录")
        process = self.claude_process(fresh["pane_id"])
        want = self.expected_cwd(data)  # 按显式 --worktree 核准落点：worktree 会话 legit 落在 worktrees 下
        try:
            target.verify((data.get("process") or {}).get("argv") or [],
                          (data.get("process") or {}).get("cwd"), process.get("cwd"))
        except ValueError as error:
            raise ValueError(str(error) + " " + snapshot_text(
                {"agent_cwd": data["agent"].get("cwd"),
                 "process_cwd": data["process"].get("cwd"),
                 "new_process_cwd": process.get("cwd"),
                 "expected_cwd": str(want)})) from error
        return fresh

    def verify_awaiting(self, fresh, pending):
        sid = fresh["agent_session"]["value"]
        if Path(sid).name != sid:
            raise ValueError("会话 ID 非法")
        path = self.root / ".local/board-status" / f"{sid}.json"
        deadline = self.monotonic() + 300
        while self.monotonic() < deadline:
            current = self.agent(fresh["name"])
            if any(current[key] != fresh[key] for key in
                   ("name", "pane_id", "agent_session", "cwd")):
                raise ValueError("待拍核实中会话身份变化")
            try:
                board = json.loads(path.read_text(encoding="utf-8"))
                if (isinstance(board, dict) and board.get("session_id") == sid
                        and isinstance(board.get("awaiting"), str)
                        and board["awaiting"].strip() not in {"", "无"}
                        and any(old in new or new in old
                                for old in pending for new in pending_items(board))
                        and current["agent_status"] in IDLE_STATES):
                    return True
            except (OSError, ValueError):
                pass  # 新会话首轮结束前看板可能尚未落盘或正在写入。
            self.sleep(2)
        return False

    def record(self, label, result, reason):
        path = self.root / ".local/resident-restart.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        line = f"{datetime.now().astimezone().isoformat(timespec='seconds')} {label} {result} {reason}"
        with path.open("a", encoding="utf-8") as output:
            output.write(line.replace("\n", " ") + "\n")

    def bark(self, title, body):
        # 复用现有发送器，但 key 路径按调用时的主仓库选择。
        from tg_bark import bark_notify
        previous = os.environ.get("TOWER_BARK_ENV")
        try:
            os.environ["TOWER_BARK_ENV"] = str(self.root / ".local/bark.env")
            bark_notify(title, body, 'resident')
        finally:
            if previous is None:
                os.environ.pop("TOWER_BARK_ENV", None)
            else:
                os.environ["TOWER_BARK_ENV"] = previous

    @contextlib.contextmanager
    def lock(self):
        path = self.root / ".local/resident-restart.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("已有重启在跑，本次退出", flush=True)
                raise SystemExit(0)
            yield
