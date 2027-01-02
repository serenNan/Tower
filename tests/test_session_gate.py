"""送话前先叫醒、终端守门：打进来的字不当命令跑，正在睡下去的等落定，唤醒后名字和权限模式不变。"""
import contextlib
import fcntl
import io
import json
import os
import pty
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.sessions import session_gate as gate, session_ready, session_wake
from tower_app.features.sessions.rule_guards import asleep_guard
from tower_plugins.messages import say
from tower_plugins.telegram import tg_topic_route, tg_topic_wake

REPO = Path(__file__).resolve().parents[1]
SNAP = {"pane_id": "w1:p1", "runtime": "claude", "sid": "s1", "name": "#9 演示会话", "agent_name": "demo-line", "permission_mode": "plan", "agent_pid": 4321}


BOX = "─" * 40 + "\n❯ \n" + "─" * 40


class Term:
    """假的 herdr：记下调用，终端里此刻在跑什么由 at 决定（shell / gate / busy）。"""

    def __init__(self, at="shell", agent=None, prompt_rc=0, line="demo ❯", start_error="", taken="", comes_up=False, status="idle", sid="s1", box=BOX, lands=True):
        self.at, self.agent, self.prompt_rc, self.calls = at, agent, prompt_rc, []
        self.line, self.start_error, self.taken, self.comes_up, self.status = line, start_error, taken, comes_up, status
        self.sid, self.box, self.lands = sid, box, lands

    def __call__(self, cmd, **kw):
        a, rc, out = cmd[1:], 0, {}
        self.calls.append(a)
        if a[:2] == ["pane", "process-info"]:
            argv = {"shell": ["-zsh"], "gate": ["/bin/bash", str(gate.GATE), "w1:p1"], "busy": ["vim"]}[self.at]
            out = {"process_info": {"shell_pid": 10, "foreground_process_group_id": 10 if self.at == "shell" else 11, "foreground_processes": [{"argv": argv, "pid": 11}]}}
        elif a[:2] == ["pane", "get"]:
            out = {"pane": {"pane_id": "w1:p1", "agent": self.agent, "agent_session": {"value": self.sid} if self.agent and self.sid else None, "agent_status": self.status, "cwd": "/tmp"}}
        elif a[:2] == ["pane", "run"]:
            self.at = "gate"
        elif a[:2] == ["pane", "send-keys"] and a[-1] == "ctrl+c":
            self.at = "shell"
        elif a[:2] == ["agent", "start"]:
            err = self.start_error or "agent_name_taken" * (a[2] == self.taken) or "agent_pane_busy" * (self.at != "shell")
            if err:
                self.agent = "claude" if self.comes_up else None
                return subprocess.CompletedProcess(cmd, 1, "", err)
            self.agent = "claude"
        elif a[:2] == ["agent", "get"] and a[2] == self.taken:
            out = {"agent": {"pane_id": "w1:p5"}}
        elif a[:2] == ["pane", "read"]:
            return subprocess.CompletedProcess(cmd, 0, (self.box if self.agent else self.line) + "\n", "")
        elif a[:2] == ["agent", "prompt"]:
            rc = self.prompt_rc
            if not rc and self.lands:
                self.status = "working"
        return subprocess.CompletedProcess(cmd, rc, json.dumps({"result": out}), "")

    def of(self, *head):
        return [c for c in self.calls if c[:len(head)] == list(head)]


class GateBase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_SLEEP_DIR": str(self.dir / "sleep"), "TOWER_SLEEP_LOG": str(self.dir / "s.log"), "CLAUDE_CONFIG_DIR": str(self.dir / "claude")}))
        self.enterContext(mock.patch.multiple(session_ready, READY_SECONDS=0.3, BOX_SECONDS=0.3, LAND_SECONDS=0.3, POLL=0.02))

    def sleep_now(self, **extra):
        folder = self.dir / "sleep/panes"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "w1_p1.json").write_text(json.dumps({**SNAP, **extra}))


class Awake(GateBase):
    def test_the_gate_steps_aside_and_the_session_comes_back_the_same(self):
        self.sleep_now()
        term = Term("gate")
        self.assertEqual(gate.deliver("w1:p1", "接着做", run=term), "")
        self.assertEqual(term.of("pane", "send-keys")[0][-1], "ctrl+c")
        start = term.of("agent", "start")[0]
        self.assertEqual(start[2], "demo-line")
        self.assertEqual(start[start.index("--permission-mode") + 1], "plan")
        self.assertEqual(term.of("agent", "prompt"), [["agent", "prompt", "w1:p1", "接着做"]])

    def test_empty_words_only_wake_and_a_failed_send_is_told(self):
        self.sleep_now()
        term = Term("gate")
        self.assertEqual(gate.deliver("w1:p1", " \n", run=term), "")
        self.assertEqual((len(term.of("agent", "start")), term.of("agent", "prompt")), (1, []))
        self.assertIn("没送进去", gate.deliver("w1:p1", "在吗", run=Term(prompt_rc=1), sleep_fn=lambda _: None))

    def test_a_message_waits_for_a_session_that_is_just_falling_asleep(self):
        """睡下去的是另一个进程：它拿着锁，等它睡完、守门的放好了才叫。"""
        session_wake.save_pending("w1:p1", {**SNAP, "slept_at": time.time()})
        code = ("import sys,time,json,pathlib\nfrom tower_app.features.sessions import session_wake as w\n"
                "with w.turn('w1:p1'):\n print('in',flush=True); time.sleep(0.8)\n"
                " p=w.root()/'panes'; p.mkdir(parents=True,exist_ok=True); (p/'w1_p1.json').write_text(sys.argv[1]); w.clear_pending('w1:p1'); open(sys.argv[2],'w')")
        with subprocess.Popen([sys.executable, "-c", code, json.dumps(SNAP), str(self.dir / "done")], cwd=REPO, stdout=subprocess.PIPE, text=True) as other:
            self.assertEqual(other.stdout.readline(), "in\n")
            term, early = Term("gate"), []

            def run(cmd, **kw):
                if cmd[1:3] == ["agent", "start"]:
                    early.append(not (self.dir / "done").exists())
                return term(cmd, **kw)
            self.assertEqual(gate.ensure_awake("#9 演示会话", run=run), (True, "", "w1:p1"))
            self.assertEqual(early, [False])  # 动手时它已经睡完
        self.assertEqual(len(term.of("agent", "start")), 1)

    def test_two_at_once_wake_it_once_and_both_get_through(self):
        self.sleep_now()
        term, got = Term("gate"), []
        both = [threading.Thread(target=lambda t=t: got.append(gate.deliver("w1:p1", t, run=term))) for t in ("甲", "乙")]
        [t.start() for t in both], [t.join() for t in both]
        self.assertEqual((got, len(term.of("agent", "start")), len(term.of("agent", "prompt"))), (["", ""], 1, 2))

    def test_an_exit_that_came_late_still_counts_as_asleep(self):
        session_wake.save_pending("w1:p1", {**SNAP, "slept_at": time.time() - 100, "timed_out": True})
        self.assertEqual(gate.ensure_awake("w1:p1", run=(up := Term(agent="claude"))), (True, "", "w1:p1"))  # 还没退，照常送
        self.assertEqual(up.of("agent", "start"), [])
        self.assertEqual(gate.ensure_awake("w1:p1", run=(down := Term()))[0], True)
        self.assertEqual(len(down.of("agent", "start")), 1)

    def test_a_failed_wake_puts_the_gate_back(self):
        self.sleep_now(gate_shell=10)
        term = Term("gate", start_error="boom")
        self.assertIn("自动唤醒失败", gate.deliver("w1:p1", "在吗", run=term))
        self.assertEqual((term.at, len(term.of("pane", "run"))), ("gate", 1))
        self.assertTrue(session_wake.load_snapshot("w1:p1"))

    def test_up_but_stopped_at_a_question_counts_as_awake_and_words_wait(self):
        """往确认框里送字等于替用户选：等它过了再送；一直不过就不送。"""
        for passes in (True, False):
            self.sleep_now()
            term, waited = Term("gate", start_error="agent_not_ready", comes_up=True, status="blocked"), []

            def tick(_):
                waited.append(len(term.of("agent", "prompt")))
                if passes and len(waited) == 3:
                    term.status = "idle"
            why = gate.deliver("w1:p1", "在吗", run=term, sleep_fn=tick)
            self.assertEqual((set(waited), session_wake.load_snapshot("w1:p1")), ({0}, None))
            self.assertEqual([c for c in term.of("pane", "send-keys") if c[-1] != "ctrl+c"], [])  # 改名也不许按回车
            self.assertEqual(("确认框" in why, len(term.of("agent", "prompt"))), (not passes, int(passes)))

    def test_words_never_go_before_the_session_is_recognised_and_it_is_told(self):
        """进程在了、会话还没接上：这时打的字会没掉，不能报「已发」；再发一次也得等。"""
        self.sleep_now()
        term = Term("gate", sid=None)
        for _ in range(2):
            ok, why = say.deliver("w1:p1", "w1:p0", "总管", "在吗", run=term)
            self.assertEqual((ok, "会话号" in why, term.of("agent", "prompt")), (False, True, []))
            self.assertTrue(session_wake.load_snapshot("w1:p1"))
        self.assertEqual(len(term.of("agent", "start")), 1)  # 已经起来的不再起一个
        os.utime(session_wake.root() / "woke/w1_p1", (time.time() - 90,) * 2)  # 隔了一会儿才重发
        term.sid, term.lands = "s1", False
        self.assertIn("没确认", say.deliver("w1:p1", "w1:p0", "总管", "在吗", run=term)[1])  # 这时才算接上，照样核实
        term.lands = True
        self.assertEqual(say.deliver("w1:p1", "w1:p0", "总管", "在吗", run=term), (True, ""))
        self.assertEqual((len(term.of("agent", "prompt")), session_wake.load_snapshot("w1:p1")), (2, None))

    def test_the_rest_is_counted_from_when_it_was_really_ready(self):
        self.sleep_now()
        noted = []
        with mock.patch.object(session_ready, "note_woke", side_effect=lambda p: noted.append(bool(term.of("pane", "read")))):
            term = Term("gate")
            gate.ensure_awake("w1:p1", run=term)
        self.assertEqual(noted, [False, True])  # 刚起来记一次，接上了再记一次

    def test_other_tools_without_a_session_number_need_a_visible_input_box(self):
        for box, want in (("› 说点什么\n\n  gpt · ~/demo", True), ("  1. Sign in with ChatGPT\n  2. Sign in another way", False)):
            self.sleep_now(runtime="codex")
            term = Term("gate", sid=None, box=box)
            with self.subTest(box), mock.patch.object(session_ready, "_reader", return_value=lambda s: "" if s.startswith("›") else None):
                self.assertEqual(gate.ensure_awake("w1:p1", run=term)[0], want)

    def _record_on_prompt(self, record, *rows, **kw):
        """发送命令一成，聊天记录里就多出这些行；它自己一直显示闲着。"""
        term = Term("gate", lands=False, **kw)

        def run(cmd, **k):
            if cmd[1:3] == ["agent", "prompt"]:
                with record.open("a") as fh:
                    fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
            return term(cmd, **k)
        return run

    def test_right_after_waking_sent_means_it_was_seen_arriving(self):
        record, said = self.dir / "a.jsonl", lambda text, **kw: {"type": "user", "message": {"content": text}, **kw}
        self.enterContext(mock.patch.object(session_ready, "_record", return_value=str(record)))
        cases = (("一点动静没有", "好", (), False), ("只有工具结果里有这个字", "好", (said("好", toolUseResult={}),), False), ("它自己说的不算", "好", ({"type": "assistant", "message": {"content": "好"}},), False),
                 ("收下了", '第"二"句', (said('来自 总管：\n第"二"句\n回复'),), True), ("排着队", "好", ({"type": "queue-operation", "operation": "enqueue", "content": "好"},), True),
                 ("路径开头的也要查", "/Users/demo/a.log 看下", (), False))
        for name, text, rows, want in cases:
            for way in ("say", "终端里打的"):
                with self.subTest(name, way=way):
                    record.write_text(json.dumps(said("好，继续，/Users/demo/a.log 看下"), ensure_ascii=False) + "\n")  # 以前说过一样的话
                    self.sleep_now()
                    run = self._record_on_prompt(record, *rows)
                    why = say.deliver("w1:p1", "w1:p0", "总管", text, run=run)[1] if way == "say" else gate.deliver("w1:p1", text, run=run)
                    self.assertEqual("没确认" in why, not want)
        self.assertEqual(gate.deliver("w1:p1", "/compact 留重点", run=Term(agent="claude", lands=False)), "")  # 斜杠命令查不了，照旧
        self.assertFalse(say.deliver("w1:p1", "w1:p0", "总管", "/compact", run=Term(agent="claude", lands=False))[0])  # 包着信封的不是命令
        self.assertFalse(say.deliver("w1:p1", "w1:p0", "总管", "好", run=Term(agent="claude", lands=False, status="working"))[0])  # 本来就在跑，不算它动起来了
        os.utime(session_wake.root() / "woke/w1_p1", (time.time() - 90,) * 2)
        self.assertEqual(say.deliver("w1:p1", "w1:p0", "总管", "好", run=Term(agent="claude", lands=False)), (True, ""))  # 早就醒着的，命令成了就算

    def test_words_wait_for_the_input_box_to_show_up(self):
        self.sleep_now()
        term, looks = Term("gate", box="正在恢复"), []

        def run(cmd, **kw):
            if cmd[1:3] == ["pane", "read"] and term.agent:
                looks.append(len(term.of("agent", "prompt")))
                if len(looks) == 3:
                    term.box = BOX
            return term(cmd, **kw)
        self.assertEqual(gate.deliver("w1:p1", "在吗", run=run), "")
        self.assertEqual((looks[:3], len(looks)), ([0, 0, 0], 3))

    def test_words_that_may_have_arrived_are_not_typed_in_again(self):
        term = Term(agent="claude")
        with mock.patch.object(session_wake, "_herdr", side_effect=lambda args, **kw: term(["herdr", *args])):
            put = gate._give_back("w1:p1", "/dev/null", "在吗", gate.UNSURE)
        self.assertEqual((term.of("pane", "send-text"), Path(put).read_text()), ([], "在吗"))

    def test_the_mode_it_had_comes_from_its_own_record_when_it_was_not_noted(self):
        record = self.dir / "a.jsonl"
        row = lambda **kw: json.dumps(kw) + "\n"
        quoted = row(type="user", message={"content": '{"permissionMode":"default"}'}, toolUseResult={"permissionMode": "default"})
        for text, noted, want in ((row(type="permission-mode", permissionMode="plan") + row(type="user", permissionMode="bypassPermissions") + quoted, None, "bypassPermissions"),
                                  (row(type="permission-mode", permissionMode="default"), None, "default"), (row(type="permission-mode", permissionMode="plan"), "acceptEdits", "acceptEdits"),
                                  (row(type="permission-mode", permissionMode="新花样"), None, None), ("", None, None)):
            record.write_text(text)
            self.sleep_now(session_path=str(record), permission_mode=noted)
            term = Term("gate")
            self.assertEqual(gate.ensure_awake("w1:p1", run=term)[0], True)
            start = term.of("agent", "start")[0]
            self.assertEqual(start[start.index("--permission-mode") + 1] if "--permission-mode" in start else None, want)

    def test_its_name_was_taken_while_it_slept(self):
        self.sleep_now()
        term = Term("gate", taken="demo-line")
        self.assertEqual(gate.ensure_awake("demo-line", run=term), (True, "", "demo-line"))  # 现在这个名字是别人的，发给别人
        self.assertEqual(term.of("agent", "start"), [])
        self.assertEqual(gate.ensure_awake("w1:p1", run=term), (True, "", "w1:p1"))
        self.assertEqual([c[2] == "demo-line" for c in term.of("agent", "start")], [True, False])

    def test_the_gate_is_only_put_on_an_idle_command_line(self):
        self.sleep_now()
        term = Term("shell")
        self.assertEqual((gate.shut("w1:p1", run=term), term.at, session_wake.load_snapshot("w1:p1")["gate_shell"]), (True, "gate", 10))
        self.assertEqual((gate.shut("w1:p1", run=term), len(term.of("pane", "run"))), (True, 1))  # 已经守着就不再放
        for busy, careful in ((Term("busy"), False), (Term(line="demo ❯ git commit -m"), True), (Term(line=""), True), (Term(line="demo % echo a >"), True)):
            self.assertEqual((gate.shut("w1:p1", run=busy, careful=careful), busy.of("pane", "run"), busy.of("pane", "send-keys")), (False, [], []))
        self.assertTrue(gate.shut("w1:p1", run=Term(), careful=True))


class Typed(GateBase):
    def type(self, *parts, gap=0.0, want=1, late=b""):
        """真终端里跑守门脚本，分几次打字，看每次交给叫醒程序的是什么；最后按 Ctrl+C，看它走不走开。"""
        tool = self.dir / "py"
        tool.write_text(f'#!/bin/bash\nf=$(mktemp "{self.dir}/x.XXXXXX")\nprintf "%s\\n" "$@" > "{self.dir}/args"\ncat > "$f"; mv "$f" "{self.dir}/got.$(ls {self.dir}/got.* 2>/dev/null | wc -l | tr -d " ")"\n')
        tool.chmod(0o755)
        master, slave = pty.openpty()
        p = subprocess.Popen(["/bin/bash", str(gate.GATE), "w1:p1", str(tool), str(self.dir)], stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                             preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        threading.Thread(target=self._drain, args=(master,), daemon=True).start()
        time.sleep(0.4)
        for part in parts:
            while part:
                part = part[os.write(master, part[:512]):]
            time.sleep(gap)
        until = time.time() + 15
        while time.time() < until and len(list(self.dir.glob("got.*"))) < want:
            time.sleep(0.05)
        self.assertIsNone(p.poll(), "没按 Ctrl+C 就走开了，后面打的字会当命令跑")
        if late:
            os.write(master, late)
            time.sleep(0.4)
        os.write(master, b"\x03")
        self.assertEqual(p.wait(timeout=5), 0)
        time.sleep(0.5)
        return [f.read_text() for f in sorted(self.dir.glob("got.*"))]

    @staticmethod
    def _drain(fd):
        with contextlib.suppress(OSError):
            while os.read(fd, 65536):
                pass

    def test_pasted_lines_all_go_to_the_session_and_none_is_run(self):
        mark = self.dir / "ran"
        words = f"第一行\ntouch {mark}\n$(touch {mark})"
        self.assertEqual((self.type(words.encode()), mark.exists()), ([words], False))  # 最后一行没带换行也接住
        args = (self.dir / "args").read_text().split("\n")
        self.assertEqual(args[:3], ["-m", "tower_app.features.sessions.session_gate", "w1:p1"])
        self.assertTrue(args[3].startswith("/dev/"))

    def test_a_very_long_line_gets_through_whole(self):
        words = "长句子不能卡住" * 400
        self.assertEqual(self.type(words.encode() + b"\r"), [words + "\n"])

    def test_it_keeps_watch_after_the_first_and_backspace_works(self):
        self.assertEqual(self.type("第一句错\x7f\r".encode(), "第二句\r".encode(), gap=1.6, want=2), ["第一句\n", "第二句\n"])

    def test_words_just_entered_when_it_steps_aside_still_go(self):
        self.assertEqual(self.type("第一句\r".encode(), gap=1.6, late="紧跟着的\r".encode()), ["第一句\n", "紧跟着的\n"])
        self.assertEqual(self.type(late="只打了一半".encode(), want=2), ["第一句\n", "紧跟着的\n"])  # 没回车的不送

    def give_back(self, text="悄悄话\n", agent="claude", **boom):
        """没送成 -> (返回码, 写回终端的, 塞进输入框的)；日志里不许有原话。"""
        screen, term = self.dir / "tty", Term("busy", agent=agent)
        screen.write_text("")
        with mock.patch.object(gate, "deliver", **boom), mock.patch.object(sys, "stdin", io.StringIO(text)), mock.patch.object(session_wake, "_herdr", lambda a, timeout=0, run=None: term(["herdr", *a])), \
                mock.patch.object(gate, "process_info", return_value={"shell_pid": 1}):
            code = gate.main(["w1:p1", str(screen)])
        self.assertNotIn("悄悄话", (self.dir / "s.log").read_text())
        return code, screen.read_text(), [c[-1] for c in term.of("pane", "send-text")]

    def test_words_that_could_not_be_sent_are_given_back_and_never_logged(self):
        self.sleep_now()
        code, screen, box = self.give_back(return_value="自动唤醒失败：超时")
        self.assertEqual((code, "自动唤醒失败：超时" in screen, "悄悄话" in screen, box), (1, True, True, []))
        code, screen, box = self.give_back(side_effect=RuntimeError("x"))
        self.assertEqual((code, "RuntimeError" in screen, "悄悄话" in screen), (1, True, True))
        session_wake.clear_snapshot("w1:p1")  # 醒了：终端是助手的界面，放进输入框
        self.assertEqual(self.give_back(return_value="叫醒了，但话没送进去"), (1, "", ["悄悄话"]))
        self.assertEqual(self.give_back(return_value="没送进去", agent=None), (1, "", []))  # 助手又退了：放进去就成了命令
        self.assertEqual(len(list((self.dir / "sleep").glob("unsent-*"))), 1)

    def test_words_are_kept_in_a_private_file_when_the_window_is_gone(self):
        with mock.patch.object(gate, "process_info", return_value={"shell_pid": 1}), mock.patch.object(session_wake, "_pane_info", return_value={"agent": "claude", "agent_status": "blocked"}), mock.patch.object(session_wake, "_herdr") as herdr:
            self.assertIn("unsent-", gate._give_back("w1:p1", "/dev/null", "1", "原因"))  # 停在确认框上，不往里塞
        self.assertFalse(herdr.called)
        with mock.patch.object(session_wake, "_pane_info", return_value={"agent": "claude"}), mock.patch.object(session_wake, "_herdr", side_effect=subprocess.TimeoutExpired("herdr", 10)):
            self.assertIn("unsent-", gate._give_back("w1:p1", "/dev/null", "二", "原因"))  # 塞的时候超时，也不丢
        with mock.patch.object(gate, "process_info", return_value=None):
            path = Path(gate._give_back("w1:p1", "/dev/null", "悄悄话", "原因"))
        self.assertEqual((path.read_text(), path.stat().st_mode & 0o777), ("悄悄话", 0o600))


class Elsewhere(GateBase):
    def ask(self, to, tool="SendMessage"):
        r = subprocess.run([sys.executable, asleep_guard.__file__], input=json.dumps({"tool_name": tool, "tool_input": {"to": to, "message": "在吗"}}),
                           capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def test_a_native_message_to_a_sleeper_is_turned_to_the_way_that_wakes_it(self):
        self.assertEqual(self.ask("演示会话"), "")  # 没人睡着
        self.sleep_now()
        for to in ("#9 演示会话", "演示会话", "#9 演示会话 [3fa9c1]", "uds:/tmp/cc-socks/4321.sock"):
            with self.subTest(to=to):
                got = json.loads(self.ask(to))["hookSpecificOutput"]
                self.assertEqual(got["permissionDecision"], "deny")
                self.assertIn("msg.py say w1:p1", got["permissionDecisionReason"])
        for to in ("别的会话", "uds:/tmp/cc-socks/99.sock", "演示"):
            self.assertEqual(self.ask(to), "", to)
        self.assertEqual(self.ask("演示会话", tool="Bash"), "")
        (self.dir / "claude/sessions").mkdir(parents=True)
        (self.dir / "claude/sessions/1.json").write_text(json.dumps({"pid": os.getpid(), "name": "演示会话"}))
        self.assertEqual(self.ask("演示会话"), "")  # 有个醒着的就叫这个名字，是发给它的
        self.assertNotEqual(self.ask("#9 演示会话"), "")

    def test_a_topic_message_to_a_sleeper_is_woken_in_the_background(self):
        found = {"action": "direct", "task": {"id": 7, "topic": 55}, "pane": "w1:p1", "text": "进度？"}
        with mock.patch.object(tg_topic_route, "route", return_value=found), mock.patch.object(tg_topic_route, "deliver", return_value=(True, None)) as direct, \
                mock.patch.object(tg_topic_wake, "start", return_value=True) as start:
            self.assertEqual(tg_topic_route.resolve({}, [], "c")["action"], "direct")
            self.assertEqual((direct.called, start.called), (True, False))
            self.sleep_now()
            self.assertEqual(tg_topic_route.resolve({}, [], "c")["action"], "direct")
            start.assert_called_once_with("w1:p1", 7, 55, "[TG #7] 进度？")
            start.return_value = False
            self.assertIn("重发", tg_topic_route.resolve({}, [], "c")["notice"])
        self.assertEqual(direct.call_count, 1)

    def test_a_topic_message_that_never_arrived_is_told_in_the_topic(self):
        from tower_plugins.telegram import tg_api
        with mock.patch.object(gate, "deliver", return_value="自动唤醒失败：超时"), mock.patch.object(sys, "stdin", io.StringIO("x")), \
                mock.patch.object(tg_api, "tg_chat", return_value="c"), mock.patch.object(tg_api, "tg_api") as api:
            self.assertEqual(tg_topic_wake.main(["w1:p1", "7", "55"]), 1)
        self.assertEqual((api.call_args.kwargs["message_thread_id"], "没送到" in api.call_args.kwargs["text"]), (55, True))
        with mock.patch.object(gate, "deliver", return_value=gate.UNSURE), mock.patch.object(sys, "stdin", io.StringIO("x")), \
                mock.patch.object(tg_api, "tg_chat", return_value="c"), mock.patch.object(tg_api, "tg_api") as api:
            tg_topic_wake.main(["w1:p1", "7", ""])
        self.assertEqual(api.call_args.kwargs["text"], "#7 " + gate.UNSURE)  # 说不准的不说成没送到，免得重发成两份


if __name__ == "__main__":
    unittest.main()
