"""msg.py say：直发一条命令进对方终端，不入库、无回执。"""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tower_app import agent_message_cli as cli
from tower_plugins.messages import say as agent_message_say

PANE = "w3J:pW9"


def fake_run(prompt_code=0, prompt_err="", pane_json=None, raises=None):
    """按子命令分派：pane get 返回显示名，agent prompt 返回指定退出码。"""
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if raises is not None and cmd[1:3] == ["agent", "prompt"]:
            raise raises
        if cmd[1:3] == ["pane", "get"]:
            body = pane_json if pane_json is not None else {
                "result": {"pane": {"terminal_title_stripped": "工作总管"}}}
            return SimpleNamespace(returncode=0, stdout=json.dumps(body), stderr="")
        return SimpleNamespace(returncode=prompt_code, stdout="", stderr=prompt_err)

    run.calls = calls
    return run


def prompt_calls(run):
    return [c for c, _ in run.calls if c[1:3] == ["agent", "prompt"]]


def prompt_kwargs(run):
    return [kw for c, kw in run.calls if c[1:3] == ["agent", "prompt"]]


class SayTest(unittest.TestCase):
    def say(self, text="hello", to=PANE, run=None, env=None):
        run = run or fake_run()
        out, err = io.StringIO(), io.StringIO()
        env = {"HERDR_PANE_ID": "w3J:pABC"} if env is None else env
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = agent_message_say.say(to, text, env=env, run=run)
        return code, out.getvalue(), err.getvalue(), run

    def test_success_submits_envelope_to_target(self):
        code, out, err, run = self.say("hello")
        self.assertEqual(code, 0)
        self.assertIn("已发 → " + PANE, out)
        prompt = prompt_calls(run)[0]
        self.assertEqual(prompt[:4], ["herdr", "agent", "prompt", PANE])
        envelope = prompt[4]
        self.assertTrue(envelope.startswith("来自 "), envelope)
        self.assertIn("工作总管", envelope)
        self.assertIn("w3J:pABC", envelope)
        self.assertIn("hello", envelope)
        self.assertIn('python3 ~/Projects/Tower/bin/msg.py say w3J:pABC', envelope)

    def test_envelope_has_no_ack_or_message_id(self):
        _, _, _, run = self.say()
        envelope = prompt_calls(run)[0][4]
        for word in ("acknowledge", "message_id", "reply_message", "幂等"):
            self.assertNotIn(word, envelope)

    def test_envelope_first_char_is_not_a_command_prefix(self):
        _, _, _, run = self.say()
        envelope = prompt_calls(run)[0][4]
        self.assertNotIn(envelope[0], "!/")
        self.assertEqual(envelope[0], "来")

    def test_name_lookup_falls_back_to_pane(self):
        code, _, _, run = self.say(run=fake_run(pane_json={}))
        self.assertEqual(code, 0)
        self.assertIn("来自 w3J:pABC", prompt_calls(run)[0][4])

    def test_name_lookup_falls_back_to_pane_label_when_title_missing(self):
        for title in (None, "", "   "):
            with self.subTest(title=title):
                pane_json = {"result": {"pane": {"terminal_title_stripped": title, "label": "#C 讲解页面板按会话记忆"}}}
                code, _, _, run = self.say(run=fake_run(pane_json=pane_json))
                self.assertEqual(code, 0)
                self.assertIn("来自 #C 讲解页面板按会话记忆（w3J:pABC）：", prompt_calls(run)[0][4])

    def test_name_lookup_prefers_terminal_title_over_label(self):
        pane_json = {"result": {"pane": {"terminal_title_stripped": "终端标题", "label": "面板标签"}}}
        code, _, _, run = self.say(run=fake_run(pane_json=pane_json))
        self.assertEqual(code, 0)
        self.assertIn("来自 终端标题（w3J:pABC）：", prompt_calls(run)[0][4])

    def test_name_lookup_oserror_falls_back_to_pane(self):
        run = fake_run()
        real = run

        def wrapped(cmd, **kwargs):
            if cmd[1:3] == ["pane", "get"]:
                real.calls.append((cmd, kwargs))
                raise OSError("herdr 不在")
            return real(cmd, **kwargs)

        wrapped.calls = real.calls
        code, _, _, run = self.say(run=wrapped)
        self.assertEqual(code, 0)
        self.assertIn("来自 w3J:pABC", prompt_calls(run)[0][4])

    def test_no_pane_env_omits_reply_line_and_skips_title_lookup(self):
        _, _, _, run = self.say(env={})
        self.assertEqual([c for c, _ in run.calls if c[1:3] == ["pane", "get"]], [])
        envelope = prompt_calls(run)[0][4]
        self.assertTrue(envelope.startswith("来自 "), envelope)
        self.assertNotIn("回复：", envelope)
        self.assertIn("hello", envelope)

    def test_target_is_stripped(self):
        self.say(to="  w3J:pW9  ")
        self.assertEqual(prompt_calls(self.say(to="  w3J:pW9  ")[3])[0][3], PANE)

    def test_multiline_and_dash_leading_text_survive(self):
        text = "- alpha\n+ beta"
        _, _, _, run = self.say(text)
        envelope = prompt_calls(run)[0][4]
        self.assertIn("- alpha\n+ beta", envelope)

    def test_prompt_uses_thirty_second_timeout(self):
        _, _, _, run = self.say()
        self.assertEqual(prompt_kwargs(run)[0]["timeout"], 30)

    def test_failure_reports_first_stderr_line(self):
        code, out, err, _ = self.say(run=fake_run(prompt_code=3, prompt_err="agent_blocked: 等确认\n更多"))
        self.assertEqual(code, 1)
        self.assertEqual(out.strip(), "")
        self.assertIn("发送失败：agent_blocked: 等确认", err)
        self.assertNotIn("更多", err)

    def test_failure_json_envelope_becomes_code_and_message(self):
        payload = json.dumps({"error": {"code": "agent_blocked", "message": "对方在等你确认"}})
        code, _, err, _ = self.say(run=fake_run(prompt_code=1, prompt_err=payload))
        self.assertEqual(code, 1)
        self.assertEqual(err.strip(), "发送失败：agent_blocked：对方在等你确认")

    def test_failure_without_stderr_uses_exit_code(self):
        code, _, err, _ = self.say(run=fake_run(prompt_code=7, prompt_err=""))
        self.assertEqual(code, 1)
        self.assertEqual(err.strip(), "发送失败：herdr 退出码 7")

    def test_timeout_and_oserror_return_one(self):
        for raises in (subprocess.TimeoutExpired("herdr", 30), OSError("没有 herdr")):
            with self.subTest(raises=type(raises).__name__):
                code, _, err, _ = self.say(run=fake_run(raises=raises))
                self.assertEqual(code, 1)
                self.assertEqual(len(err.strip().splitlines()), 1)
                self.assertTrue(err.startswith("发送失败："), err)

    def test_empty_or_oversized_text_and_empty_target_reject(self):
        for args in ({"text": "  "}, {"text": "x" * 4001}, {"to": ""}, {"to": " "}):
            with self.subTest(args=args.keys()):
                with self.assertRaises(ValueError):
                    agent_message_say.say(args.get("to", PANE), args.get("text", "hi"),
                                          env={"HERDR_PANE_ID": PANE}, run=fake_run())


def mark_run(target_pane=PANE, prompt_code=0):
    """pane get 给显示名、agent get 给目标 pane、agent prompt 给指定退出码。"""
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if cmd[1:3] == ["pane", "get"]:
            body = {"result": {"pane": {"terminal_title_stripped": "组长"}}}
            return SimpleNamespace(returncode=0, stdout=json.dumps(body), stderr="")
        if cmd[1:3] == ["agent", "get"]:
            if target_pane is None:
                err = json.dumps({"error": {"code": "agent_not_found", "message": "没这个"}})
                return SimpleNamespace(returncode=1, stdout="", stderr=err)
            return SimpleNamespace(returncode=0, stdout=json.dumps(
                {"result": {"agent": {"pane_id": target_pane}}}), stderr="")
        return SimpleNamespace(returncode=prompt_code, stdout="", stderr="")

    run.calls = calls
    return run


class SayMarkTest(unittest.TestCase):
    """say 成功后留一行标记，供 auto_notify 判「本轮已手发给组长」。"""

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(tmp)
        self.path = self.tmp / "tower-say" / "w3J:pABC.jsonl"

    def say(self, run=None, env=None, to=PANE, text="hello"):
        run = run or mark_run()
        env = {"HERDR_PANE_ID": "w3J:pABC", "TMPDIR": str(self.tmp)} if env is None else env
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = agent_message_say.say(to, text, env=env, run=run)
        return code, run

    def rows(self):
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    def test_success_writes_one_mark_with_target_and_pane(self):
        code, _ = self.say(to="  w3J:pW9  ")
        self.assertEqual(code, 0)
        [row] = self.rows()
        self.assertEqual(set(row), {"ts", "target", "target_pane"})
        self.assertIsInstance(row["ts"], (int, float))
        self.assertAlmostEqual(row["ts"], time.time(), delta=60)
        self.assertEqual(row["target"], "w3J:pW9")
        self.assertEqual(row["target_pane"], PANE)

    def test_unresolvable_target_keeps_null_pane(self):
        self.say(run=mark_run(target_pane=None))
        [row] = self.rows()
        self.assertEqual((row["target"], row["target_pane"]), ("w3J:pW9", None))

    def test_no_sender_pane_writes_no_file(self):
        code, run = self.say(env={"TMPDIR": str(self.tmp)})
        self.assertEqual(code, 0)
        self.assertFalse(self.path.parent.exists())
        self.assertEqual([c for c, _ in run.calls if c[1:3] == ["agent", "get"]], [])

    def test_failed_send_writes_no_file(self):
        code, _ = self.say(run=mark_run(prompt_code=1))
        self.assertEqual(code, 1)
        self.assertFalse(self.path.exists())

    def test_write_error_keeps_return_code(self):
        with patch.object(agent_message_say.Path, "mkdir", side_effect=PermissionError("只读")), \
                patch.object(agent_message_say.Path, "open", side_effect=PermissionError("只读")):
            code, _ = self.say()
        self.assertEqual(code, 0)

    def test_mark_path_follows_tmpdir_with_tmp_fallback(self):
        self.assertEqual(agent_message_say.mark_path("w3J:pABC", {"TMPDIR": str(self.tmp)}),
                         self.path)
        self.assertEqual(agent_message_say.mark_path("w3J:pABC", {}),
                         Path("/tmp/tower-say/w3J:pABC.jsonl"))
        with patch.dict(os.environ, {"TMPDIR": ""}):
            self.assertEqual(agent_message_say.mark_path("w3J:pABC"),
                             Path("/tmp/tower-say/w3J:pABC.jsonl"))
        with patch.dict(os.environ, {"TMPDIR": str(self.tmp)}):
            self.assertEqual(agent_message_say.mark_path("w3J:pABC"), self.path)

    def test_keeps_only_last_five_lines_and_drops_old_rows(self):
        self.path.parent.mkdir(parents=True)
        now = time.time()
        old = [json.dumps({"ts": now - 2 * 86400, "target": "老", "target_pane": None})] * 3
        fresh = [json.dumps({"ts": now - 60, "target": "近", "target_pane": None})] * 60
        self.path.write_text("\n".join(old + fresh) + "\n")
        self.say()
        rows = self.rows()
        self.assertEqual(len(rows), agent_message_say.MARK_LIMIT)
        self.assertEqual(rows[-1]["target"], "w3J:pW9")
        self.assertFalse([r for r in rows if r["ts"] < now - 86400])

    def test_another_process_line_written_meanwhile_is_kept(self):
        """写标记不能整文件覆盖：读旧行之后、本进程追加之前别的进程写的那行要留下。

        并发窗口正好在 _target_pane（写之前最后一步）里，于是让它模拟另进程追加一行。
        """
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"ts": time.time(), "target": "旧行",
                                         "target_pane": "w3J:pW1"}, ensure_ascii=False) + "\n",
                             encoding="utf-8")

        def run(cmd, **kwargs):
            if cmd[1:3] == ["pane", "get"]:
                return SimpleNamespace(returncode=0, stdout=json.dumps(
                    {"result": {"pane": {"terminal_title_stripped": "组长"}}}), stderr="")
            if cmd[1:3] == ["agent", "get"]:
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"ts": time.time(), "target": "别会话",
                                         "target_pane": "w3J:pX"}, ensure_ascii=False) + "\n")
                return SimpleNamespace(returncode=0, stdout=json.dumps(
                    {"result": {"agent": {"pane_id": PANE}}}), stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        self.say(run=run)
        targets = [row["target"] for row in self.rows()]
        self.assertIn("别会话", targets)
        self.assertEqual(targets[-1], "w3J:pW9")

    def test_real_write_failure_does_not_break_say(self):
        """目录名被一个普通文件占住：真实 mkdir 失败，say 照常返回 0。"""
        (self.tmp / "tower-say").write_text("")
        code, _ = self.say()
        self.assertEqual(code, 0)


class SayCliTest(unittest.TestCase):
    def test_say_path_never_builds_message_service(self):
        out = io.StringIO()
        with patch("tower_plugins.messages.say.say", return_value=0) as say, \
                patch("tower_plugins.messages.store.Store", side_effect=AssertionError("不该建库")), \
                patch("tower_plugins.messages.transport.Transport",
                      side_effect=AssertionError("不该做会话发现")):
            with contextlib.redirect_stdout(out):
                code = cli.main(["say", PANE, "hi"])
        self.assertEqual(code, 0)
        say.assert_called_once_with(PANE, "hi")

    def test_say_keeps_dash_leading_and_multiword_text(self):
        with patch("tower_plugins.messages.say.say", return_value=0) as say:
            self.assertEqual(cli.main(["say", PANE, "--foo", "bar"]), 0)
            say.assert_called_once_with(PANE, "--foo bar")
            say.reset_mock()
            self.assertEqual(cli.main(["say", PANE, "- alpha", "+ beta"]), 0)
            say.assert_called_once_with(PANE, "- alpha + beta")

    def test_say_missing_or_blank_text_rejects(self):
        for argv in (["say", PANE], ["say", PANE, " "]):
            with self.subTest(argv=argv):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as exit_with:
                        cli.main(argv)
                self.assertEqual(exit_with.exception.code, 2)

    def test_say_value_error_exits_two(self):
        err = io.StringIO()
        with patch("tower_plugins.messages.say.say", side_effect=ValueError("收件人不能为空")), \
                contextlib.redirect_stderr(err):
            code = cli.main(["say", PANE, "hi"])
        self.assertEqual(code, 2)
        self.assertIn("收件人不能为空", err.getvalue())


class ParseEnvelopeTest(unittest.TestCase):
    """看板要把直发信封画成「来自 X」，解析和拼装必须是同一份格式。"""

    def test_round_trip_restores_name_pane_and_body(self):
        text = "第一行\n- 项目\n+ 另一行"
        got = agent_message_say.parse_envelope(agent_message_say.envelope("组长", text, "w3J:pW7"))
        self.assertEqual(got, {"name": "组长", "pane": "w3J:pW7", "body": text})

    def test_round_trip_without_pane(self):
        got = agent_message_say.parse_envelope(agent_message_say.envelope("未知会话", "只有正文"))
        self.assertEqual(got, {"name": "未知会话", "pane": "", "body": "只有正文"})

    def test_round_trip_when_body_contains_reply_hint(self):
        text = "我上一条是这样写的\n— 回复：python3 ~/Projects/Tower/msg.py say w3J:pZZ \"<正文>\"\n就这样"
        got = agent_message_say.parse_envelope(agent_message_say.envelope("组长", text, "w3J:pW7"))
        self.assertEqual(got, {"name": "组长", "pane": "w3J:pW7", "body": text})

    def test_round_trip_when_name_contains_brackets(self):
        got = agent_message_say.parse_envelope(agent_message_say.envelope("#7 270000004 收发通空行", "干活", "w3J:pW7"))
        self.assertEqual(got, {"name": "#7 270000004 收发通空行", "pane": "w3J:pW7", "body": "干活"})

    def test_plain_user_text_is_not_an_envelope(self):
        for text in ("你好", "", "来自", "来自 组长", None, 42):
            with self.subTest(text=text):
                self.assertIsNone(agent_message_say.parse_envelope(text))

    def test_envelope_helpers_share_one_format(self):
        text = agent_message_say.envelope("组长", "正文", "w3J:pW7")
        self.assertTrue(text.startswith(agent_message_say.FROM_PANE % ("组长", "w3J:pW7")), text)
        self.assertIn(agent_message_say.REPLY % "w3J:pW7", text)
        self.assertTrue(agent_message_say.envelope("组长", "正文").startswith(agent_message_say.FROM % "组长"))

    def test_no_pane_body_ending_with_a_reply_hint_keeps_it(self):
        """无 pane 的信封不带回复行：正文末行本身就是「— 回复：…」时不能当尾巴剥掉，也不能改 pane。"""
        body = "照这样回：\n" + agent_message_say.REPLY % "w3J:pZZ"
        got = agent_message_say.parse_envelope(agent_message_say.envelope("组长", body))
        self.assertEqual(got, {"name": "组长", "pane": "", "body": body})

    def test_round_trip_when_name_contains_full_width_colon(self):
        for name in ("Tower：SendMessage 研究", "#7 货代：美森", "组长："):
            with self.subTest(name=name):
                got = agent_message_say.parse_envelope(agent_message_say.envelope(name, "正文", "w3J:pW7"))
                self.assertEqual(got, {"name": name, "pane": "w3J:pW7", "body": "正文"})
                got = agent_message_say.parse_envelope(agent_message_say.envelope(name, "正文"))
                self.assertEqual(got, {"name": name, "pane": "", "body": "正文"})


if __name__ == "__main__":
    unittest.main()
