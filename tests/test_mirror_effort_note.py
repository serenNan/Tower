"""mirror_effort_note 单测：/effort 切档后到下一条 assistant 回复之前，状态行思考档位用记录里的确认输出；状态补数接入。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_effort_note as note  # noqa: E402
import tower_app.features.web.chat.mirror_status_fill as fill  # noqa: E402
import tower_app.features.web.chat.mirror_status_line as line  # noqa: E402


def rec(kind, **kw):
    return json.dumps({"type": kind, **kw}, separators=(",", ":"), ensure_ascii=False)


def stdout(text):
    return rec("user", message={"role": "user", "content": f"<local-command-stdout>{text}</local-command-stdout>"})


ASSISTANT = rec("assistant", effort="medium", message={"usage": {"input_tokens": 1}, "model": "claude-opus-5-5"})
TURN_END = rec("system", subtype="turn_duration", durationMs=1)


def reply(effort, content=()):
    return rec("assistant", effort=effort, message={"usage": {"input_tokens": 1}, "model": "claude-opus-5-5", "content": list(content)})


SIDE = rec("assistant", isSidechain=True, effort="max", message={"usage": {"input_tokens": 1}})


class TestPending(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "t.jsonl"
        note._C.clear()

    def write(self, *lines):
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(self.path)

    def test_after_last_assistant(self):
        p = self.write(ASSISTANT, stdout("Set effort level to low (saved as your default for new sessions): x"))
        self.assertEqual(note.pending(p), "low")

    def test_assistant_after_it_wins(self):
        self.assertIsNone(note.pending(self.write(stdout("Set effort level to low (x)"), ASSISTANT)))

    def test_last_of_several(self):
        p = self.write(ASSISTANT, stdout("Set effort level to low (x)"), stdout("Set effort level to max (this session only): y"))
        self.assertEqual(note.pending(p), "max")

    def test_sidechain_assistant_ignored(self):
        self.assertEqual(note.pending(self.write(ASSISTANT, stdout("Set effort level to high (x)"), SIDE)), "high")

    def test_other_stdout_and_plain_text_ignored(self):
        self.assertIsNone(note.pending(self.write(ASSISTANT, stdout("Set model to `Opus 5.5` and saved"), rec("user", message={"content": "Set effort level to low"}))))

    def test_model_switched_after_last_reply(self):
        """切完模型还没说话：记录里最后一条回复仍是旧模型，要认 /model 的确认输出（新老版本两种写法）。"""
        for shown in ("`claude-sonnet-5-6`", "Sonnet 5.6", "`Sonnet 5.6`"):
            p = self.write(ASSISTANT, stdout(f"Set model to {shown} and saved as your default for new sessions"), stdout("Set effort level to low (x)"))
            self.assertEqual((note.pending_model(p), note.pending(p)), (shown.strip("`"), "low"))
            with mock.patch("tower_plugins.quota.mirror_usage.quota", return_value=None):
                self.assertEqual(fill.fill(dict(line.UNKNOWN, runtime="claude"), {"id": "w1:p1", "agent": "claude"}, p)["model"], "Sonnet 5.6")
        self.assertIsNone(note.pending_model(self.write(stdout("Set model to Sonnet 5.6 and saved"), ASSISTANT)))

    def test_missing_file_and_bad_path(self):
        self.assertIsNone(note.pending(str(self.path)))
        self.assertIsNone(note.pending(None))

    def test_cache_follows_file_changes(self):
        p = self.write(ASSISTANT)
        self.assertIsNone(note.pending(p))
        self.write(ASSISTANT, stdout("Set effort level to xhigh (x)"))
        self.assertEqual(note.pending(p), "xhigh")


class TestRemember(unittest.TestCase):
    """在跑时切档位，会话记录里一个字都没有：从切的那一刻起记着新档位，直到新一轮的回复带上真正的档位。"""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path, self.disk = str(Path(d.name) / "t.jsonl"), Path(d.name) / "note.json"
        env = mock.patch.dict(os.environ, {"TOWER_EFFORT_NOTE": str(self.disk)})
        env.start()
        self.addCleanup(env.stop)
        note._C.clear()
        note._NOTE.clear()
        self.addCleanup(note._NOTE.clear)
        self.add(ASSISTANT)

    def restart(self):
        note._NOTE.clear()
        note._READ.clear()

    def add(self, *lines, end="\n"):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + end)

    def note(self, value="high", kind="effort"):
        note.remember(self.path, Path(self.path).stat().st_size, kind, value)

    def test_kept_for_the_rest_of_the_turn(self):
        self.note()
        self.assertEqual(note.pending(self.path), "high")
        self.add(reply("medium"), reply("medium"), reply("max").replace('"type":"assistant"', '"type":"assistant","isSidechain":true'))
        self.assertEqual(note.pending(self.path), "high")
        self.add(TURN_END, SIDE)  # 主线收工后还在写的子代理，不是新一轮的回复
        self.assertEqual(note.pending(self.path), "high")

    def test_interrupted_turn_counts_as_ended(self):
        """被打断的轮次大多没有收尾记录：打断那句也算这一轮结束，不然新一轮的真值一直被盖着。"""
        self.note()
        self.add(rec("user", message={"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}), reply("medium"))
        self.assertIsNone(note.pending(self.path))

    def test_words_inside_a_tool_result_change_nothing(self):
        self.note()
        for text in ("<local-command-stdout>Set effort level to low (x)</local-command-stdout>", "[Request interrupted by user]"):
            self.add(rec("user", message={"role": "user", "content": [{"type": "tool_result", "content": text}]}), reply("medium"))
        self.assertEqual(note.pending(self.path), "high")

    def test_note_outlives_a_restart(self):
        """看板一天重启几十次：记号丢了页面会跳回旧档位，再点新选的那档也没反应。"""
        self.note()
        self.note("claude-sonnet-5-6", "model")
        self.restart()
        self.assertEqual((note.pending(self.path), note.pending_model(self.path)), ("high", "claude-sonnet-5-6"))
        self.add(reply("high"))
        self.assertIsNone(note.pending(self.path))
        self.restart()
        self.assertIsNone(note.pending(self.path))  # 用上了就作废，再重启也不复活

    def test_broken_or_unwritable_disk_note_is_harmless(self):
        self.disk.write_text('[["x", "effort"]]', encoding="utf-8")
        self.restart()
        self.assertIsNone(note.pending(self.path))
        with mock.patch.object(note.safe_save, "write", side_effect=OSError(28, "满了")):
            self.note()
        self.assertEqual(note.pending(self.path), "high")  # 存不下也不耽误这次显示

    def test_interruption_only_mentioned_changes_nothing(self):
        """任务通知、粘贴的日志里提到那句话，或重放的历史消息里带着它，都不是这一轮被打断。"""
        self.note()
        block = [{"type": "text", "text": "[Request interrupted by user]"}]
        self.add(rec("user", message={"role": "user", "content": "日志里有 [Request interrupted by user] 这行"}), rec("api-request-blob", content=block), reply("medium"))
        self.assertEqual(note.pending(self.path), "high")

    def test_model_note_until_a_reply_uses_it(self):
        """切的那一刻正在写的那条回复还是旧模型，不能算数；换上之后以记录为准。"""
        self.note("claude-sonnet-5-6", "model")
        self.assertEqual((note.pending_model(self.path), note.pending(self.path)), ("claude-sonnet-5-6", None))
        self.add(reply("medium"))
        with mock.patch("tower_plugins.quota.mirror_usage.quota", return_value=None):
            self.assertEqual(fill.fill(dict(line.UNKNOWN, runtime="claude"), {"id": "w1:p1", "agent": "claude"}, self.path)["model"], "Sonnet 5.6")
        self.add(reply("medium").replace("claude-opus-5-5", "claude-sonnet-5-6"))
        self.assertIsNone(note.pending_model(self.path))
        for told, said, gone in (("claude-opus-5", "claude-opus-5-5", False), ("claude-opus-5-5[1m]", "claude-opus-5-5", True), ("claude-opus-5-5", "claude-opus-5-5-20261001", True)):
            self.note(told, "model")
            self.add(reply("medium").replace("claude-opus-5-5", said))
            self.assertEqual(note.pending_model(self.path) is None, gone, (told, said))
        self.note("claude-sonnet-5-6", "model")
        self.add(TURN_END, reply("medium"))
        self.assertIsNone(note.pending_model(self.path))
        self.note("claude-sonnet-5-6", "model")
        self.add(stdout("Set model to Haiku 5.5 and saved"))
        self.assertEqual(note.pending_model(self.path), "Haiku 5.5")

    def test_next_turn_record_takes_over_even_if_it_differs(self):
        """选了这个模型不支持的档位：新一轮记录里写的才是真的。"""
        for shown in ("high", "medium"):
            note._NOTE.clear()
            self.note()
            self.add(TURN_END, reply(shown))
            self.assertIsNone(note.pending(self.path), shown)
            self.add(reply("low"))
            self.assertIsNone(note.pending(self.path), shown)

    def test_message_inserted_mid_turn_already_uses_it(self):
        self.note()
        self.add(reply("high"), reply("high"))
        self.assertIsNone(note.pending(self.path))

    def test_effort_inside_a_tool_call_is_not_the_level(self):
        self.note()
        self.add(reply("medium", [{"type": "tool_use", "name": "Agent", "input": {"effort": "high"}}]), TURN_END)
        self.assertEqual(note.pending(self.path), "high")
        self.assertIn((self.path, "effort"), note._NOTE)

    def test_later_effort_typed_in_the_terminal_wins(self):
        self.note()
        self.add(TURN_END, stdout("Set effort level to low (x)"))
        self.assertEqual(note.pending(self.path), "low")

    def test_beats_an_older_record_and_the_newest_note_wins(self):
        self.add(stdout("Set effort level to low (x)"))
        self.assertEqual(note.pending(self.path), "low")
        self.note()
        self.assertEqual(note.pending(self.path), "high")
        self.note("max")
        self.assertEqual(note.pending(self.path), "max")

    def test_half_written_line_is_read_again(self):
        self.note()
        whole = TURN_END + "\n" + reply("medium")
        self.add(whole[:-20], end="")
        self.assertEqual(note.pending(self.path), "high")
        self.add(whole[-20:])
        self.assertIsNone(note.pending(self.path))

    def test_missing_file_and_bounded(self):
        note.remember(self.path + ".gone", 0, "effort", "high")
        self.assertIsNone(note.pending(self.path + ".gone"))
        for i in range(400):
            note.remember(f"/x/{i}", 0, "effort", "low")
        self.assertLessEqual(len(note._NOTE), 256)


class TestFillUsesIt(unittest.TestCase):
    def test_effort_overrides_stale_assistant_value(self):
        st = dict(line.UNKNOWN, runtime="claude", model="Fable 5.2")
        with mock.patch("tower_app.features.web.chat.mirror_ctx.latest", return_value=(1, "claude-fable-5-2", "medium", 0)), \
                mock.patch("tower_plugins.quota.mirror_usage.quota", return_value=None), \
                mock.patch("tower_app.features.web.chat.mirror_effort_note.pending", return_value="low"):
            out = fill.fill(st, {"id": "w1:p1", "agent": "claude"}, "t.jsonl")
        self.assertEqual(out["effort"], "low")

    def test_no_note_keeps_assistant_value(self):
        st = dict(line.UNKNOWN, runtime="claude")
        with mock.patch("tower_app.features.web.chat.mirror_ctx.latest", return_value=(1, "claude-fable-5-2", "medium", 0)), \
                mock.patch("tower_plugins.quota.mirror_usage.quota", return_value=None), \
                mock.patch("tower_app.features.web.chat.mirror_effort_note.pending", return_value=None):
            out = fill.fill(st, {"id": "w1:p1", "agent": "claude"}, "t.jsonl")
        self.assertEqual(out["effort"], "medium")


if __name__ == "__main__":
    unittest.main()
