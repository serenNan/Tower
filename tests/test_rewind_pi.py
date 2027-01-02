"""pi rewind 单测：夹具是 pi 1.5.2 实测屏幕与 jsonl（tests/fixtures/pi_tree_*.txt、pi_session_*.jsonl）。
不连真实 pane、不读 ~/.pi（会话路径一律 patch 成夹具）。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.ai_pi.rewind as pw
import tower_plugins.ai_pi.rewind_history as ph
import tower_plugins.ai_pi.rewind_screen as ps

FX = Path(__file__).parent / "fixtures"
OPEN = (FX / "pi_tree_open.txt").read_text()          # 光标在丙（第 7 条/共 7）
ON_YI = (FX / "pi_tree_on_user_yi.txt").read_text()   # 光标在乙
SUMMARY = (FX / "pi_tree_summarize.txt").read_text()  # Summarize branch? 框
DONE = (FX / "pi_tree_navigated.txt").read_text()     # 选 No summary 之后：预填原文
AFTER = (FX / "pi_tree_after_send.txt").read_text()   # 又发了一条之后
TREE = FX / "pi_session_tree.jsonl"    # 回退前：甲/乙/丙一条链
BRANCH = FX / "pi_session_branch.jsonl"  # 终端里回退过乙：文件里多出第二条分支
RULE = "─" * 40
IDLE = f" 只回答甲两个字，不要别的\n\n 甲\n\n{RULE}\n\n{RULE}\n/tmp/rewind-probe/pi\n"
EMPTY_COMPOSER = f" 只回答乙两个字，不要别的\n\n{RULE}\n\n{RULE}\n/tmp/rewind-probe/pi\n"
DRAFT = f"x\n\n{RULE}\n> 我打了一半的字\n{RULE}\n/tmp/rewind-probe/pi\n"
PANE = {"id": "w1:p4", "agent": "pi", "sid": "x", "status": "空闲"}


def load(path):
    """按夹具路径读 entries（ph.load 内部走 ph.path，这里只换路径）。"""
    with mock.patch.object(ph, "path", return_value=str(path)):
        return ph.load(PANE)


class TestScreen(unittest.TestCase):
    def test_rows_keep_cursor_and_count(self):
        rows = ps.rows(OPEN)
        self.assertEqual([r["text"] for r in rows][:4],
                         ["[system]", "user: 只回答甲两个字，不要别的", "assistant: 甲", "user: 只回答乙两个字，不要别的"])
        self.assertEqual(ps.cursor(rows), 6)
        self.assertEqual(ps.total(OPEN), 7)
        self.assertEqual(ps.cursor(ps.rows(ON_YI)), 3)

    def test_other_screens_are_not_the_panel(self):
        for s in (IDLE, DONE, AFTER, None, ""):
            self.assertIsNone(ps.rows(s), repr(s)[:20])
            self.assertFalse(ps.browsing(s))

    def test_summary_box_marks_selected_option(self):
        box = ps.summary_box(SUMMARY)
        self.assertEqual([o["t"] for o in box["opts"]], ["No summary", "Summarize", "Summarize with custom prompt"])
        self.assertEqual([o["sel"] for o in box["opts"]], [True, False, False])
        self.assertIsNone(ps.summary_box(OPEN))

    def test_composer_and_slug_menu(self):
        self.assertEqual(ps.composer(DONE), "只回答乙两个字，不要别的")
        self.assertEqual(ps.composer(EMPTY_COMPOSER), "")
        self.assertIsNone(ps.composer(OPEN))
        self.assertTrue(ps.slug_seen("→ tree  Navigate session tree (switch branches)\n"))
        self.assertFalse(ps.slug_seen(OPEN))

    def test_short_rows_are_not_matched(self):
        self.assertTrue(ph.same("user: 只回答乙", "user: 只回答乙两个字，不要别的"))
        self.assertFalse(ph.same("user: 乙", "user: 只回答乙两个字，不要别的"))

    def test_duplicate_text_rows_are_not_matched(self):
        entries, _ = load(BRANCH)
        same_text = [dict(e) for e in entries]
        for e in same_text:
            if e["id"] in ("78897aef", "e62fccee"):
                e["message"] = {"role": "user", "content": [{"type": "text", "text": "同一句话"}]}
        self.assertIsNone(ph.match("user: 同一句话", same_text))


class TestHistory(unittest.TestCase):
    def test_chain_follows_parent_not_file_tail(self):
        entries, _ = load(BRANCH)
        ids = [e["id"] for e in ph.chain(entries, "4a881f9d")]
        self.assertEqual(ids[-1], "4a881f9d")
        self.assertNotIn("0d675ffb", ids)  # 旧分支的丙不在当前叶链上
        ids = [e["id"] for e in ph.chain(entries, "0d675ffb")]
        self.assertIn("0d675ffb", ids)
        self.assertNotIn("b07a840c", ids)

    def test_history_lists_only_user_messages_on_branch(self):
        with mock.patch.object(ph, "path", return_value=str(BRANCH)):
            ph.remember(PANE, "0d675ffb")  # 我方确认当前叶是丙
            got = ph.history(PANE)
        self.assertEqual([x["id"] for x in got], ["78897aef", "e62fccee", "824763b6"])
        self.assertEqual(got[0]["text"], "只回答甲两个字，不要别的")

    def test_remembered_leaf_wins_over_file_tail(self):
        entries, _ = load(TREE)
        with mock.patch.object(ph, "path", return_value=str(TREE)):
            ph.remember(PANE, "024a1313")  # 我方确认回退到甲之后
            self.assertEqual(ph.leaf(PANE, entries), "024a1313")
            ph.remember(PANE, None)  # 回退到第一条消息之前
            self.assertIsNone(ph.leaf(PANE, entries))


class TestQuery(unittest.TestCase):
    """锁死：搜索词必须是 pi **原生 searchable 原串**的连续子串。

    native（tree-selector.js:438/731）拼的是 `extractFullContent(...).slice(0,200)`：
    多个 text 块直接相连、**不归一化**换行/tab。我方只要多压一个空格或补一个分隔符，
    `includes` 就可能恒不匹配 —— 屏外目标就永远搜不到。
    """

    def _entry(self, *blocks):
        content = ([{"type": "text", "text": blocks[0]}] if len(blocks) == 1
                   else [{"type": "text", "text": b} for b in blocks])
        return {"id": "x", "type": "message", "message": {"role": "user", "content": content}}

    def assertSubstringOfNative(self, e):
        """query 必须能原样在 native searchable 串里找到。"""
        q = ph.query(e)
        self.assertIsNotNone(q)
        self.assertIn(q, ph.searchable(e))
        self.assertNotIn("\n", q)
        self.assertNotIn("\t", q)
        return q

    def test_multi_text_blocks_are_concatenated_without_separator(self):
        """native 是多块直接相连；searchable 不能塞任何分隔符。"""
        e = self._entry("第一段", "第二段")
        self.assertEqual(ph.searchable(e), "第一段第二段")
        self.assertSubstringOfNative(e)

    def test_newline_in_content_is_not_flattened_into_query(self):
        """原文有换行：native 里换行还在，query 只能取其中一段，不能把它压成空格。"""
        e = self._entry("第一行内容\n第二行内容")
        q = self.assertSubstringOfNative(e)
        self.assertIn(q, ("第一行内容", "第二行内容"))

    def test_tab_in_content_is_not_flattened_into_query(self):
        e = self._entry("左\t右")
        q = self.assertSubstringOfNative(e)
        self.assertIn(q, ("左", "右"))

    def test_long_text_query_is_prefix_of_native_source(self):
        """超长原文：query 取前缀，且仍是 native 原串的子串（不是 display 截断后的串）。"""
        body = "长" * 300
        e = self._entry(body)
        q = self.assertSubstringOfNative(e)
        self.assertLessEqual(len(q), ph.QUERY_MAX)
        self.assertTrue(ph.searchable(e).startswith(q))

    def test_query_keeps_inner_plain_spaces(self):
        """片段内部普通空格原样保留（切成多 token 也仍落在同一片段里）。"""
        e = self._entry("只回答甲两个字，不要别的")
        q = self.assertSubstringOfNative(e)
        self.assertEqual(q, "只回答甲两个字，不要别的")

    def test_only_control_chars_gives_no_query(self):
        """全是控制字符：没有安全片段，返回 None 让上层 409，不硬搜。"""
        e = self._entry("\n\t\r\n")
        self.assertIsNone(ph.query(e))

    def test_query_does_not_cross_newline_boundary(self):
        """即使两侧拼接后才更长，也不能跨换行把两段粘成一个 query。"""
        e = self._entry("甲段\n乙段")
        q = ph.query(e)
        self.assertNotIn("甲段乙段", q)
        self.assertIn(q, ph.searchable(e))


class TestSearchShown(unittest.TestCase):
    """锁死：搜索词被 pi 的 `truncateToWidth` 截短后仍要认，但不能认错词。

    pi 渲染 `Type to search:` 时词太长会变成「前缀 + ASCII 三个点」。判据只有
    「完全相等」或「合法截断前缀（≥8 字且是 q 的前缀）」，其余一律不认。
    """

    Q = "只回答甲两个字，不要别的还有后面的内容"

    def test_exact_match_is_accepted(self):
        self.assertTrue(ps.search_shown(self.Q, self.Q))

    def test_truncated_prefix_with_ascii_dots_is_accepted(self):
        """合法截断：`...` 结尾、前缀够长且确实是 q 的前缀。"""
        shown = self.Q[:12] + "..."
        self.assertTrue(ps.search_shown(shown, self.Q))

    def test_short_prefix_is_rejected(self):
        """短前缀（<8）不认，避免把别的词当成自己的。"""
        self.assertFalse(ps.search_shown(self.Q[:5] + "...", self.Q))

    def test_wrong_prefix_is_rejected(self):
        """长度够了但不是 q 的前缀：不认。"""
        self.assertFalse(ps.search_shown("完全另一种内容完全另一种内容"[:12] + "...", self.Q))

    def test_prefix_without_dots_is_rejected(self):
        """没带 `...` 的截短串不是 truncateToWidth 的产物，不认。"""
        self.assertFalse(ps.search_shown(self.Q[:12], self.Q))

    def test_pure_dots_is_rejected(self):
        self.assertFalse(ps.search_shown("...", self.Q))

    def test_none_query_on_screen_is_rejected(self):
        """不在树面板/没这一行时 `search_query` 给 None：判据要 False，不能 `None.endswith` 抛异常。"""
        self.assertFalse(ps.search_shown(None, self.Q))

    def test_none_target_query_is_rejected(self):
        """认不出可搜文本时 `ph.query` 给 None：同样 False。"""
        self.assertFalse(ps.search_shown(self.Q, None))

    def test_empty_target_query_is_rejected(self):
        self.assertFalse(ps.search_shown("", ""))


class TestBranch(unittest.TestCase):
    """当前叶只认屏上光标唯一匹配到的那条记录，不看文件末端。"""

    def _branch(self, screen, path):
        entries, _ = load(path)
        with mock.patch.object(ph, "load", lambda _p: (entries, {e["id"]: e for e in entries})):
            return pw._branch(ps.rows(screen), PANE)

    def test_cursor_on_last_row_becomes_leaf(self):
        chain, why = self._branch(OPEN, BRANCH)  # 光标在丙
        self.assertIsNone(why)
        self.assertEqual(chain[-1]["id"], "0d675ffb")  # 用光标当叶，不拿文件末尾冒充
        self.assertNotIn("b07a840c", [e["id"] for e in chain])

    def test_cursor_in_middle_becomes_leaf(self):
        chain, why = self._branch(ON_YI, TREE)  # 光标在乙
        self.assertIsNone(why)
        self.assertEqual(chain[-1]["id"], "e62fccee")

    def test_cursor_on_unknown_row_is_rejected(self):
        entries, _ = load(TREE)
        rows = [{"sel": True, "text": "assistant: 丁"}]
        with mock.patch.object(ph, "load", lambda _p: (entries, {e["id"]: e for e in entries})):
            chain, why = pw._branch(rows, PANE)
        self.assertIsNone(chain)
        self.assertIn("对不上", why)

    def test_panel_missing_is_rejected(self):
        chain, why = pw._branch(None, PANE)
        self.assertIsNone(chain)
        self.assertIn("Session Tree", why)


    def test_draft_in_input_box_blocks_open(self):
        with mock.patch.object(ps, "read", lambda pid=None: DRAFT):
            status, body = pw.open_menu(PANE)
        self.assertEqual(status, 409)
        self.assertIn("草稿", body)

    def test_open_requires_browsing_after_slash_command(self):
        seq = [IDLE, "\n", OPEN]
        branch = load(BRANCH)  # 先读好：patch 之后 load() 自己调 ph.load 会递归
        with mock.patch.object(ps, "read", lambda pid=None: seq.pop(0) if len(seq) > 1 else seq[0]), \
                mock.patch.object(ps, "type_text", lambda *a: True), \
                mock.patch.object(ps, "keys", lambda *a: True), \
                mock.patch.object(ph, "load", lambda _p: branch), \
                mock.patch.object(pw.time, "sleep", lambda *a: None):
            status, body = pw.open_menu(PANE)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["items"][1]["id"], "e62fccee")

    def test_busy_pane_is_refused(self):
        for st in ("在跑", "等确认"):
            status, _ = pw.open_menu(dict(PANE, status=st))
            self.assertEqual(status, 409)

    def test_cancel_sends_nothing_when_nothing_is_open(self):
        sent = []
        with mock.patch.object(ps, "read", lambda pid=None: IDLE), \
                mock.patch.object(ps, "keys", lambda pid, *ks: sent.append(ks) or True):
            status, _ = pw.cancel(PANE)
        self.assertEqual(status, 200)
        self.assertEqual(sent, [])

    def test_cancel_escapes_at_most_twice(self):
        sent = []
        with mock.patch.object(ps, "read", lambda pid=None: OPEN), \
                mock.patch.object(ps, "keys", lambda pid, *ks: sent.append(ks) or True):
            status, _ = pw.cancel(PANE)
        self.assertEqual(status, 200)
        self.assertEqual(sent, [("esc",), ("esc",)])  # 面板没关就收手，不无限发键


if __name__ == "__main__":
    unittest.main()
