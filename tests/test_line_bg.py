"""line_bg 单测：后台子代理/后台指令按 id 配对完成通知；陈旧启动不算；只认真实 tool_result 开头，不被正文/源码里的字样骗。"""
import json
import builtins
import os
import tempfile
from unittest import mock
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.line_bg as bg  # noqa: E402

T0 = 1_800_000_000


def stamp(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def result(text, ts, nested=False):
    body = [{"type": "text", "text": text}] if nested else text
    return json.dumps({"type": "user", "timestamp": stamp(ts),
                       "message": {"content": [{"type": "tool_result", "content": body}]}})


def stopped(text, ts):
    """TaskStop：调用和结果成对。"""
    use = {"type": "assistant", "timestamp": stamp(ts), "message": {"content": [{"type": "tool_use", "id": f"stop{ts}", "name": "TaskStop"}]}}
    row = json.loads(result(text, ts))
    row["message"]["content"][0]["tool_use_id"] = f"stop{ts}"
    return [json.dumps(use), json.dumps(row)]


def note(tid, ts, kind="user"):
    text = f"<task-notification>\n<task-id>{tid}</task-id>\n<status>completed</status>"
    if kind == "user":
        return json.dumps({"type": "user", "timestamp": stamp(ts), "message": {"content": text}})
    return json.dumps({"type": kind, "timestamp": stamp(ts), "content": text})


MON_START = ('Monitor started (task b1fsps1jr, expires in 10m unless the source ends first; '
             'you get one notice at expiry — re-arm if you still need the watch).')


def mon_start(tid, ts, expires="10m"):
    """Monitor 启动的 tool_result：10m/8m 20s/1s 三种真实写法都由 expires 传。"""
    text = (f"Monitor started (task {tid}, expires in {expires} unless the source ends first; "
            "you get one notice at expiry — re-arm if you still need the watch).")
    return result(text, ts)


def mon_event(tid, ts, body="done"):
    """Monitor 的每一条事件通知：只有 task-id，没有 status，任务还在跑。"""
    text = (f'<task-notification>\n<task-id>{tid}</task-id>\n<summary>Monitor event: "wait bar5"</summary>\n'
            f'<event>{body}</event>')
    return json.dumps({"type": "attachment", "timestamp": stamp(ts), "content": text})


def mon_end(tid, ts, status="completed"):
    text = (f'<task-notification>\n<task-id>{tid}</task-id>\n<output-file>/tmp/{tid}.output</output-file>\n'
            f'<status>{status}</status>\n<summary>Monitor "等待 xcodebuild 结束" stream ended</summary>')
    return json.dumps({"type": "user", "timestamp": stamp(ts), "message": {"content": text}})


def call(name, call_id, args, ts):
    """Codex 的 function_call 行。"""
    return json.dumps({"timestamp": stamp(ts), "type": "response_item",
                       "payload": {"type": "function_call", "name": name, "call_id": call_id,
                                   "arguments": json.dumps(args)}})


def output(call_id, text, ts):
    """Codex 的 function_call_output 行。"""
    return json.dumps({"timestamp": stamp(ts), "type": "response_item",
                       "payload": {"type": "function_call_output", "call_id": call_id, "output": text}})


def command_item(pid, status, ts, code=0):
    """Codex 的 CommandExecution 终态事件（exec 调用结束，后台进程随之收尾）。"""
    return json.dumps({"timestamp": stamp(ts), "type": "event_msg",
                       "payload": {"type": "item_completed",
                                   "item": {"type": "CommandExecution", "process_id": str(pid), "status": status,
                                            "exit_code": code}}})


RUNNING = "Chunk ID: 1a2b\nWall time: 15.0 seconds\nProcess running with session ID 4242\nOriginal token count: 0\nOutput:\n"
EXITED = "Chunk ID: 3c4d\nWall time: 1.2 seconds\nProcess exited with code 0\nOriginal token count: 0\nOutput:\n"


def codex_pending(lines, now):
    """把 Codex rollout 行写进临时 file，走 pending() 的读文件路径。"""
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", encoding="utf-8") as f, mock.patch(
            "tower_app.features.web.core.mirror_transcript.transcript_path", return_value=f.name):
        f.write("\n".join(lines) + "\n")
        f.flush()
        return bg.pending({"agent": "codex", "sid": "01a26b3c-12d6-78c2-b215-d3aab2e950ce"}, now)


def sessions(ts, *rows):
    """Codex developer 行里的 <command_sessions> 快照：整份覆盖上一份。"""
    body = "\n".join(f"{sid}: {state}" for sid, state in rows) or "None."
    text = ("<command_sessions>\nCurrent command sessions for this thread (supersedes earlier snapshots).\n"
            f"{body}\n</command_sessions>")
    return json.dumps({"timestamp": stamp(ts), "type": "response_item",
                       "payload": {"type": "message", "role": "developer",
                                   "content": [{"type": "text", "text": text}]}})


class TestParse(unittest.TestCase):
    def test_pairs_launch_with_notification(self):
        lines = [result("Async agent launched successfully. (internal)\nagentId: aa1 (internal ID)", T0, nested=True),
                 result("Async agent launched successfully. (internal)\nagentId: aa2 (internal ID)", T0, nested=True),
                 note("aa1", T0 + 5),
                 result("Command running in background with ID: sh1. Output", T0 + 10),
                 result("Command running in background with ID: sh2. Output", T0 + 20),
                 note("sh2", T0 + 30, kind="queue-operation"),
                 result("Command running in background with ID: sh3. Output", T0 + 40),
                 *stopped("Successfully stopped task: sh3 (python3 x.py)", T0 + 50)]
        self.assertEqual(bg.parse(lines, T0 + 60), {"agents": 1, "shells": 1, "monitors": 0, "shell_since": T0 + 10, "agent_since": T0, "last": T0 + 10})

    def test_taskstop_json_result_ends_shell(self):  # 新版 TaskStop 回的是 JSON：{"message":"Successfully stopped task: X …"}
        lines = [result("Command running in background with ID: sh4. Output", T0),
                 *stopped(json.dumps({"message": "Successfully stopped task: sh4 (python3 x.py)", "task_id": "sh4"}), T0 + 5)]
        self.assertEqual(bg.parse(lines, T0 + 10), {"agents": 0, "shells": 0, "monitors": 0, "shell_since": None, "agent_since": None, "last": None})

    def test_command_moved_to_background_midway(self):
        """回放：跑到一半才转后台的命令（超时、来了新消息、用户手动转），开头写法各不相同，当天 314 个里漏认 117 个。"""
        texts = ("Command was moved to the background (ID: b246btgb4) so that a message that arrived while it was running can reach you",
                 "Ran 9 tests in 1.6s\n\nOK\nCommand did not complete within its 120s timeout and was moved to the background (ID: b246btgb4).",
                 "Command was manually backgrounded by user with ID: b246btgb4. Output is being written to: /tmp/b246btgb4.output.")
        for text in texts:
            with self.subTest(text=text):
                row = json.loads(result(text, T0))
                self.assertEqual(bg.parse([json.dumps(row)], T0 + 5)["shells"], 0)   # 只是文字里提到，不算
                row["toolUseResult"] = {"stdout": "", "backgroundTaskId": "b246btgb4"}
                self.assertEqual(bg.parse([json.dumps(row)], T0 + 5)["shells"], 1)
                self.assertEqual(bg.parse([json.dumps(row), note("b246btgb4", T0 + 9)], T0 + 10)["shells"], 0)
        with tempfile.TemporaryDirectory() as tmp:   # 真实路径：先按字节筛行，再逐段续读
            path = Path(tmp) / "s.jsonl"
            path.write_text(json.dumps(row) + "\n")
            with mock.patch("tower_app.features.web.core.mirror_transcript.transcript_path", return_value=str(path)):
                self.assertEqual(bg.pending({"agent": "claude"}, now=T0 + 5)["shells"], 1)

    def test_last_is_the_newest_real_task(self):
        lines = [result("Command running in background with ID: aaa111", T0), mon_start("mon1", T0 + 50), result(
            "Async agent launched successfully. agentId: bbb222 (internal ID)", T0 + 20)]
        self.assertEqual(bg.parse(lines, T0 + 60)["last"], T0 + 20)   # 监视器自己会到点，不算

    def test_quoted_text_is_not_a_launch(self):
        lines = [result("$ grep x\nCommand running in background with ID: zz9", T0),  # 读到的输出里夹着同样字样
                 json.dumps({"type": "assistant", "timestamp": stamp(T0),
                             "message": {"content": [{"type": "text", "text": "Async agent launched successfully. agentId: zz8"}]}})]
        self.assertEqual(bg.parse(lines, T0 + 1), {"agents": 0, "shells": 0, "monitors": 0, "shell_since": None, "agent_since": None, "last": None})

    def test_long_shell_survives_large_transcript_until_notification(self):
        with tempfile.NamedTemporaryFile() as f, mock.patch(
                "tower_app.features.web.core.mirror_transcript.transcript_path", return_value=f.name):
            f.write((result("Command running in background with ID: sh1", T0) + "\n").encode())
            f.write(b" " * 600000 + b"\n")
            f.flush()
            p = {"agent": "claude"}
            self.assertEqual(bg.pending(p, T0 + 10000)["shells"], 1)
            notification = note("sh1", T0 + 10001).encode()
            f.write(notification[:20])
            f.flush()
            self.assertEqual(bg.pending(p, T0 + 10001)["shells"], 1)
            f.write(notification[20:])
            f.flush()
            self.assertEqual(bg.pending(p, T0 + 10002)["shells"], 0)

    def test_larger_same_inode_rewrite_replaces_old_tasks(self):
        with tempfile.NamedTemporaryFile() as f, mock.patch(
                "tower_app.features.web.core.mirror_transcript.transcript_path", return_value=f.name):
            path = Path(f.name)
            p = {"agent": "claude"}
            path.write_text(result("Command running in background with ID: sh1", T0) + "\n")
            self.assertEqual(bg.pending(p, T0)["shells"], 1)
            path.write_text("{}\n" * 300 + result("Command running in background with ID: sh2", T0 + 1))
            counts = bg.pending(p, T0 + 1)
            self.assertEqual((counts["shells"], counts["shell_since"]), (1, T0 + 1))

    def test_stale_launch_ignored(self):
        lines = [result("Async agent launched successfully.\nagentId: aa1", T0)]
        self.assertEqual(bg.parse(lines, T0 + bg.STALE + 1)["agents"], 0)

    def test_long_bash_never_expires_by_time(self):
        # 长 Bash 没有自带期限也没有心跳：七小时后仍算在跑，只认结束通知
        lines = [result("Command running in background with ID: sh1. Output", T0)]
        self.assertEqual(bg.parse(lines, T0 + 7 * 3600)["shells"], 1)
        lines.append(note("sh1", T0 + 7 * 3600 + 5))
        self.assertEqual(bg.parse(lines, T0 + 7 * 3600 + 6)["shells"], 0)

    def test_claude_reads_whole_file_beyond_tail_window(self):
        # Claude 读全份记录：启动在 4MB 之前也认（长 Bash 可能很早就起来了）
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", encoding="utf-8") as f, mock.patch(
                "tower_app.features.web.core.mirror_transcript.transcript_path", return_value=f.name):
            f.write(result("Command running in background with ID: sh1", T0) + "\n")
            f.write((" " * 4096 + "\n") * 1200)
            f.flush()
            self.assertGreater(os.path.getsize(f.name), bg.TAIL)
            p = {"agent": "claude"}
            self.assertEqual(bg.pending(p, T0 + 7 * 3600)["shells"], 1)

    def test_launch_without_timestamp_expires(self):  # ts 缺失的启动不能永不过期
        line = json.dumps({"type": "user", "message": {"content": [{"type": "tool_result",
                           "content": "Async agent launched successfully.\nagentId: zz9"}]}})
        self.assertEqual(bg.parse([line], T0)["agents"], 0)

    def test_agent_since_is_earliest_launch(self):
        lines = [result("Async agent launched successfully.\nagentId: a1", T0 + 5),
                 result("Async agent launched successfully.\nagentId: a2", T0 + 1)]
        self.assertEqual(bg.parse(lines, T0 + 10)["agent_since"], T0 + 1)

    def test_non_claude_pane_skipped(self):
        self.assertEqual(bg.pending({"agent": "pi"}), {})

    def test_parse_accepts_generator_without_preconsuming(self):
        # 生成器要一路流式吃完（不能先 any() 探一遍，否则 Claude 的行就被消费掉了）
        def stream():
            yield result("Command running in background with ID: sh1", T0)
            yield note("sh1", T0 + 5)

        self.assertEqual(bg.parse(stream(), T0 + 6)["shells"], 0)
        self.assertEqual(bg.parse(iter([result("Command running in background with ID: sh2", T0)]), T0 + 6)["shells"], 1)

    def test_only_terminal_status_ends(self):
        # status 不是终态（例如 running）就不能收
        text = (f"<task-notification>\n<task-id>sh1</task-id>\n<status>running</status>")
        lines = [result("Command running in background with ID: sh1", T0),
                 json.dumps({"type": "user", "timestamp": stamp(T0 + 5), "message": {"content": text}})]
        self.assertEqual(bg.parse(lines, T0 + 6)["shells"], 1)


class TestClaudeMonitor(unittest.TestCase):
    """Claude 的 Monitor：启动算后台任务，事件通知不算结束，只有终态/停止才收。"""

    def setUp(self):
        bg._cache.clear()

    def test_monitor_started_keeps_line_blue_until_end(self):
        lines = [mon_start("b1fsps1jr", T0)]
        self.assertEqual(bg.parse(lines, T0 + 1)["shells"], 1)
        lines.append(mon_event("b1fsps1jr", T0 + 30))
        self.assertEqual(bg.parse(lines, T0 + 30)["shells"], 1)  # 事件通知不是结束
        lines.append(mon_end("b1fsps1jr", T0 + 600))
        self.assertEqual(bg.parse(lines, T0 + 601)["shells"], 0)  # 终态才收

    def test_monitor_event_without_status_is_not_end(self):
        # 一条事件行里没有 <status>，当前实现会把它当 completed
        lines = [mon_start("b1fsps1jr", T0)]
        lines.append(mon_event("b1fsps1jr", T0 + 10))
        self.assertEqual(bg.parse(lines, T0 + 11)["shells"], 1)

    def test_monitor_stopped_ends_it(self):
        lines = [mon_start("b1fsps1jr", T0), mon_end("b1fsps1jr", T0 + 60, status="stopped")]
        self.assertEqual(bg.parse(lines, T0 + 61)["shells"], 0)

    def test_monitor_expiry_text_is_not_a_launch(self):
        # 助手/正文里出现「Monitor started (task ...)」不算启动；只有 tool_result 开头算
        quoted = json.dumps({"type": "assistant", "timestamp": stamp(T0),
                             "message": {"content": [{"type": "text", "text": MON_START}]}})
        self.assertEqual(bg.parse([quoted], T0 + 1)["shells"], 0)

    def test_second_monitor_with_same_task_id_ignored(self):
        lines = [mon_start("b1fsps1jr", T0), mon_start("b1fsps1jr", T0 + 5), mon_end("b1fsps1jr", T0 + 9)]
        self.assertEqual(bg.parse(lines, T0 + 10)["shells"], 0)

    def test_monitor_expires_on_its_own_deadline(self):
        # 通知丢了也不能一直蓝：Monitor 自带「expires in 10m」，到点自动收
        lines = [mon_start("b1fsps1jr", T0, expires="10m")]
        self.assertEqual(bg.parse(lines, T0 + 60)["shells"], 1)
        self.assertEqual(bg.parse(lines, T0 + 601)["shells"], 0)

    def test_monitor_seconds_deadline(self):
        lines = [mon_start("b8cr21fyr", T0, expires="8m 20s")]
        self.assertEqual(bg.parse(lines, T0 + 499)["shells"], 1)
        self.assertEqual(bg.parse(lines, T0 + 501)["shells"], 0)


class TestCodexBackground(unittest.TestCase):
    """Codex：exec_command 未结束（Process running with session ID）算后台；write_stdin 报退出才算结束。"""

    def setUp(self):
        bg._cache.clear()

    def test_running_exec_keeps_line_blue_after_process_exit_poll(self):
        lines = [call("exec_command", "c1", {"cmd": "python3 long.py", "yield_time_ms": 1000}, T0),
                 output("c1", RUNNING, T0 + 1)]
        self.assertEqual(bg.parse(lines, T0 + 2)["shells"], 1)  # 没有任何后退标记：仍算在跑

    def test_write_stdin_exit_ends_it(self):
        lines = [call("exec_command", "c1", {"cmd": "python3 long.py"}, T0),
                 output("c1", RUNNING, T0 + 1),
                 call("write_stdin", "c2", {"session_id": 4242, "chars": ""}, T0 + 5),
                 output("c2", EXITED, T0 + 6)]
        self.assertEqual(bg.parse(lines, T0 + 7)["shells"], 0)

    def test_session_id_pairs_run_and_exit(self):
        # 两个后台进程：只退出 4242，4343 还在跑
        lines = [call("exec_command", "c1", {"cmd": "a"}, T0), output("c1", RUNNING.replace("4242", "4343"), T0 + 1),
                 call("exec_command", "c2", {"cmd": "b"}, T0 + 2), output("c2", RUNNING, T0 + 3)]
        self.assertEqual(bg.parse(lines, T0 + 4)["shells"], 2)
        lines += [call("write_stdin", "c3", {"session_id": 4242, "chars": ""}, T0 + 4),
                  output("c3", EXITED, T0 + 5)]
        self.assertEqual(bg.parse(lines, T0 + 6)["shells"], 1)

    def test_command_item_terminal_state_ends_it(self):
        # 已退出但没再轮询：CommandExecution 的终态事件也算结束
        lines = [call("exec_command", "c1", {"cmd": "a"}, T0), output("c1", RUNNING, T0 + 1),
                 command_item(4242, "completed", T0 + 9)]
        self.assertEqual(bg.parse(lines, T0 + 10)["shells"], 0)

    def test_unrelated_output_is_not_a_launch(self):
        # 命令自己打印「Process running with session ID」不算启动
        lines = [call("exec_command", "c1", {"cmd": "grep ProcessRunning log"}, T0),
                 output("c1", "Process running with session ID 9999", T0 + 1)]
        self.assertEqual(bg.parse(lines, T0 + 2)["shells"], 0)

    def test_codex_path_reads_file(self):
        lines = [call("exec_command", "c1", {"cmd": "a"}, T0), output("c1", RUNNING, T0 + 1)]
        self.assertEqual(codex_pending(lines, T0 + 2)["shells"], 1)

    def test_poll_still_running_refreshes_start(self):
        # 长跑进程隔一阵被 write_stdin 轮询一次，时间往后刷，不能按最初那次收掉
        lines = [call("exec_command", "c1", {"cmd": "a"}, T0), output("c1", RUNNING, T0 + 1)]
        later = T0 + bg.CODEX_CAP - 10
        lines += [call("write_stdin", "c2", {"session_id": 4242, "chars": ""}, later),
                  output("c2", RUNNING, later + 1)]
        self.assertEqual(bg.parse(lines, T0 + bg.CODEX_CAP + 60)["shells"], 1)

    def test_command_sessions_snapshot_is_the_truth(self):
        # 真源：developer 行里的 <command_sessions>，整份覆盖上一份
        lines = [call("exec_command", "c1", {"cmd": "a"}, T0), output("c1", RUNNING, T0 + 1),
                 sessions(T0 + 2, ("4242", "running"))]
        self.assertEqual(bg.parse(lines, T0 + 3)["shells"], 1)
        lines.append(sessions(T0 + 4, ("4242", "exited; poll to collect")))
        self.assertEqual(bg.parse(lines, T0 + 5)["shells"], 0)

    def test_command_sessions_overrides_old_running_evidence(self):
        # 快照里已经没这个 session（整体覆盖，含 "None."）就不用等轮询和兜底时长
        lines = [call("exec_command", "c1", {"cmd": "a"}, T0), output("c1", RUNNING, T0 + 1),
                 sessions(T0 + 2, ("4242", "running")), sessions(T0 + 3)]
        self.assertEqual(bg.parse(lines, T0 + 4)["shells"], 0)

    def test_command_sessions_running_refreshes_start(self):
        # 快照一直说 running 就一直蓝，不受 CODEX_CAP 影响
        lines = [sessions(T0, ("4242", "running")), sessions(T0 + bg.CODEX_CAP - 5, ("4242", "running"))]
        self.assertEqual(bg.parse(lines, T0 + bg.CODEX_CAP + 60)["shells"], 1)

    def test_codex_large_file_tail_only(self):
        # 大记录只读尾部：早于尾部窗口的启动不再算（Codex 有快照真源，不需要回溯整份）
        old = [call("exec_command", "c1", {"cmd": "a"}, T0), output("c1", RUNNING, T0 + 1)]
        filler = [json.dumps({"type": "event_msg", "timestamp": stamp(T0 + 2),
                              "payload": {"type": "token_count", "n": i}}) for i in range(60000)]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", encoding="utf-8") as f, mock.patch(
                "tower_app.features.web.core.mirror_transcript.transcript_path", return_value=f.name):
            f.write("\n".join(old + filler) + "\n")
            f.flush()
            self.assertGreater(os.path.getsize(f.name), bg.TAIL)
            self.assertEqual(bg.pending({"agent": "codex"}, T0 + 3)["shells"], 0)


class TestMonitorEventBody(unittest.TestCase):
    def test_event_body_saying_completed_is_not_end(self):
        # 事件正文里出现 completed 也不当终态
        lines = [mon_start("b1fsps1jr", T0), mon_end("b1fsps1jr", T0 + 5, status="running")]
        self.assertEqual(bg.parse(lines, T0 + 6)["shells"], 1)


class TestMonitorCounted(unittest.TestCase):
    """Monitor 仍算 shells（线继续蓝），但单独给 monitors，shell_since 只按真实指令；事件行没有 status 不是结束。"""

    def test_monitor_counted_in_shells_and_monitors(self):
        n = bg.parse([mon_start("b1fsps1jr", T0)], T0 + 1)
        self.assertEqual((n["shells"], n["monitors"]), (1, 1))
        self.assertIsNone(n["shell_since"])  # 只有监视器时没有指令计时

    def test_mixed_counts_real_shell_since_only(self):
        # 监视器先起、指令后起：报警计时只按指令那次
        n = bg.parse([mon_start("b1fsps1jr", T0),
                      result("Command running in background with ID: sh1", T0 + 300)], T0 + 400)
        self.assertEqual((n["shells"], n["monitors"], n["shell_since"]), (2, 1, T0 + 300))

    def test_monitor_notification_without_status_is_not_end(self):
        # 事件通知只有 task-id 和 <event>，没有 <status>：不能被当成 completed 收掉
        lines = [mon_start("b1fsps1jr", T0), mon_event("b1fsps1jr", T0 + 10)]
        self.assertEqual(bg.parse(lines, T0 + 11)["shells"], 1)


class TestCodexRobust(unittest.TestCase):
    """Codex 行畸形/非对象/坏 output 一律跳过不崩；已结束的进程及时退出配对表，避免 session 号被复用时配错。"""

    def test_malformed_lines_do_not_raise(self):
        lines = [json.dumps({"timestamp": stamp(T0), "type": "response_item",
                             "payload": {"type": "function_call", "name": "exec_command", "call_id": "c1",
                                         "arguments": [1, 2]}}),
                 json.dumps({"timestamp": stamp(T0), "type": "response_item",
                             "payload": {"type": "function_call", "name": "write_stdin", "call_id": "c2",
                                         "arguments": "{bad json"}}),
                 json.dumps({"timestamp": stamp(T0), "type": "response_item",
                             "payload": {"type": "function_call_output", "call_id": "c3", "output": 42}}),
                 json.dumps({"timestamp": stamp(T0), "type": "response_item", "payload": []}),
                 json.dumps({"timestamp": stamp(T0), "type": "event_msg",
                             "payload": {"type": "item_completed", "item": "str"}}),
                 json.dumps([1, 2, 3]), "not json at all"]
        self.assertEqual(bg.parse(lines, T0 + 1)["shells"], 0)

    def test_finished_session_is_popped_before_reuse(self):
        # 4242 退出后号被新后台进程复用：旧配对不能把新进程当成已退出
        lines = [call("exec_command", "c1", {"cmd": "a"}, T0), output("c1", RUNNING, T0 + 1),
                 call("write_stdin", "c2", {"session_id": 4242, "chars": ""}, T0 + 2),
                 output("c2", EXITED.replace("3c4d", "9e9e"), T0 + 3),
                 call("exec_command", "c3", {"cmd": "b"}, T0 + 4), output("c3", RUNNING, T0 + 5)]
        self.assertEqual(bg.parse(lines, T0 + 6)["shells"], 1)

    def test_stream_reader_keeps_one_handle(self):
        # 一次打开、逐行流式过滤：不整份 read、也不为同一个文件开第二次（缓存命中直接复用）
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", encoding="utf-8") as f:
            f.write(result("Command running in background with ID: sh1", T0) + "\n")
            f.flush()
            bg._cache.clear()
            opened = []
            real = builtins.open

            def spy(*a, **kw):
                opened.append(a[0] if a else kw.get("file"))
                return real(*a, **kw)

            with mock.patch.object(bg.follow, "open", spy, create=True):
                bg._claude_scan(f.name)
                bg._claude_scan(f.name)  # 签名没变，不再开
            self.assertEqual(opened, [f.name])


if __name__ == "__main__":
    unittest.main()
