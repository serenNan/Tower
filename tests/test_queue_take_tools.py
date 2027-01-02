"""三家读排队消息、判断退回：屏幕样子照真实终端抄下，内容是编的。"""
import json
import tempfile
import unittest
from pathlib import Path

from tower_plugins.ai_agy import waitline as agy
from tower_plugins.ai_claude import waitline as claude
from tower_plugins.ai_pi import waitline as pi

R = "─" * 60
FULL = ["写苹果", "写香蕉", "第三条\n行二\n行三"]
AGY_WAIT = f"""> 请运行 sleep 30
⣾ Running command... 9s

▸ 写苹果
▸ 写香蕉
▸ 第三条... (alt+m to send immediately)
{R}
>
{R}
  press ↑ to edit queued messages                 auto · Gemini Neon · medium"""


def agy_box(text, chat="> 请运行 sleep 30", panel=True):
    tail = f"\n  ● [15:00:19] sleep 30 running\n{R}" if panel else ""
    return f"{chat}\n⣷ Running command... 10s\n{R}\n> " + text.replace("\n", "\n  ") + f"\n{R}{tail}\nesc to cancel      auto · Gemini Neon · medium"


def pi_screen(rows, box):
    hint = "\n ↳ Option+Up to edit all queued messages" if rows else "\n Restored 3 queued messages to editor"
    return " $ sleep 30\n Elapsed 7.3s\n\n" + "\n".join(f" Steering: {r}" for r in rows) + hint + \
        f"\n── ⠋ Working {R}\n{box}\n{R}\n/tmp/demo\n0.0%/128k (auto)"


class AgyTest(unittest.TestCase):
    items = [(t.split("\n")[0], t) for t in FULL]

    def test_rows_above_box_with_cut_mark(self):
        self.assertEqual(agy.waiting(AGY_WAIT, None), [("写苹果", False), ("写香蕉", False), ("第三条", True)])
        self.assertEqual(agy.box(AGY_WAIT), "")
        self.assertEqual(agy.waiting(AGY_WAIT.replace("press ↑", "Press up"), None)[0], ("写苹果", False))

    def test_box_is_found_above_background_task_panel(self):
        self.assertEqual(agy.box(agy_box("\n".join(FULL))), "\n".join(FULL))
        self.assertEqual(agy.waiting(agy_box(""), None), [])

    def test_all_given_back(self):
        at = agy.mark(AGY_WAIT, None, self.items)
        self.assertEqual(agy.given(AGY_WAIT, None, self.items, at), (None, False))
        self.assertEqual(agy.given(agy_box("\n".join(FULL)), None, self.items, at), ([0, 1, 2], True))

    def test_recalled_history_is_not_a_give_back(self):
        """刚被读走时 ↑ 翻出的是同一句话：对话区多出了这条，就不能当成退回。"""
        one = self.items[:1]
        at = agy.mark(AGY_WAIT, None, one)
        self.assertEqual(agy.given(agy_box("写苹果", "> 请运行 sleep 30\n> 写苹果"), None, one, at), ([], True))

    def test_unknown_words_in_box_are_not_claimed(self):
        self.assertEqual(agy.given(agy_box("完全别的话"), None, self.items, 0), (None, False))

    def test_dialog_without_box_is_unknown(self):
        self.assertIsNone(agy.waiting("Do you trust?\n> Yes\n  No", None))
        self.assertIsNone(agy.box("Do you trust?\n> Yes\n  No"))


class PiTest(unittest.TestCase):
    items = [(t.split("\n")[0], t) for t in FULL]

    def test_rows_are_never_trusted_as_whole(self):
        s = pi_screen(["写苹果", "写香蕉", "第三条"], "")
        self.assertEqual(pi.waiting(s, None), [("写苹果", True), ("写香蕉", True), ("第三条", True)])
        self.assertEqual(pi.box(s), "")

    def test_given_back_and_first_one_read_meanwhile(self):
        self.assertEqual(pi.given(pi_screen([], "\n".join(FULL)), None, self.items, None), ([0, 1, 2], True))
        self.assertEqual(pi.given(pi_screen([], "\n".join(FULL[1:])), None, self.items, None), ([1, 2], True))
        self.assertEqual(pi.given(pi_screen([], ""), None, self.items, None), (None, False))


class ClaudeTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "t.jsonl"
        self.path.write_text("")

    def add(self, op, content=None):
        row = {"type": "queue-operation", "operation": op, **({"content": content} if content else {})}
        with self.path.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def test_only_popall_counts_as_given_back(self):
        for t in FULL:
            self.add("enqueue", t)
        waiting = claude.waiting("", str(self.path))
        self.assertEqual(waiting, [(t, False) for t in FULL])
        items = [(t, t) for t in FULL]
        at = claude.mark("", str(self.path), items)
        self.assertEqual(claude.given("", str(self.path), items, at), ([], False))
        self.add("remove", FULL[0])
        self.add("popAll", FULL[1])
        self.assertEqual(claude.given("", str(self.path), items, at), ([1], False))  # 还有一条没交代去向，不能当齐了
        self.add("popAll", FULL[2])
        self.assertEqual(claude.given("", str(self.path), items, at), ([1, 2], True))

    def test_all_read_before_key(self):
        self.add("enqueue", "写苹果")
        at = claude.mark("", str(self.path), [])
        self.add("dequeue")
        self.assertEqual(claude.given("", str(self.path), [("写苹果", "写苹果")], at), ([], True))

    def test_missing_record_is_unknown(self):
        self.assertIsNone(claude.waiting("", None))
