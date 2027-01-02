"""pi rewind 流程单测（导航 / 两步确认 / 开菜单 / 取消）：按键全 mock，不连真实 pane。

屏外原生搜索的断言在 `test_rewind_pi_flow_search.py`；共用夹具和 `_Harness` 在
`rewind_pi_flow_harness.py`。

锁住三条硬要求：
1. 两步确认：节点 Enter 之后必须见到 `No summary` 被选中才发第二个 Enter，绝不假设一击落地；
2. 当前叶只认屏上光标在全树里唯一匹配到的那条记录，重复文本/终端里原生回退过一律 409；
3. 回退成功后原文只回填不发送（pi 自己预填，我方不发任何发送键），认不出屏幕就收手。
"""
import json
import unittest
from unittest import mock

from tests.rewind_pi_flow_harness import (BRANCH, DONE, DRAFT, IDLE, NO_NAVIGATED, ON_YI, OPEN,
                                         PANE, SUMMARY, _Harness, ps, pw, run)


class TestPick(unittest.TestCase):
    def test_happy_path_selects_no_summary_then_enters(self):
        # 面板(光标丙) -> 移动后仍在面板 -> No summary 框 -> 回退完成(预填原文)
        (status, body), sent = run([ON_YI, ON_YI, ON_YI, SUMMARY, SUMMARY, DONE])
        self.assertEqual(status, 200)
        out = json.loads(body)
        self.assertTrue(out["done"])
        self.assertEqual(out["text"], "只回答乙两个字，不要别的")  # 原文回填，不发送
        self.assertEqual([k for k in sent if "enter" in k], [("enter",), ("enter",)])  # 恰好两个
        self.assertFalse(any(k in sent for k in (("ctrl+a", "ctrl+k"),)))  # 不动预填内容

    def test_missing_summary_box_does_not_press_enter_again(self):
        (status, body), sent = run([ON_YI, ON_YI, ON_YI, IDLE])  # pick 读 1 + 移光标读 1 + 回车前 on_row 读 1，之后才是回车出框的读屏
        self.assertEqual(status, 409)
        self.assertIn("Summarize branch?", body)
        self.assertEqual([k for k in sent if "enter" in k], [("enter",)])

    def test_no_summary_not_selected_backs_out_with_escape(self):
        box = SUMMARY.replace(" → No summary", "   No summary").replace("   Summarize", " → Summarize")
        (status, body), sent = run([ON_YI, ON_YI, ON_YI, box])
        self.assertEqual(status, 409)
        self.assertIn("No summary", body)
        self.assertIn(("esc",), sent)
        self.assertEqual([k for k in sent if "enter" in k], [("enter",)])  # 不追加入场

    def test_moves_by_identity_after_the_tree_scrolls(self):
        """树滚动后可见行换了、光标索引也变了：必须按「光标行文本 == 目标身份」判到位，
        不能按可见索引。这里光标已在乙(索引 0)，目标乙文本一致 → 一步都不该动。"""
        (status, body), sent = run([ON_YI, ON_YI, ON_YI, SUMMARY, SUMMARY, DONE])
        self.assertEqual(status, 200)
        self.assertEqual([k for k in sent if k in (("up",), ("down",))], [])

    def test_same_index_different_text_is_not_treated_as_arrived(self):
        """回归：可见索引相同不等于同一条。光标停在索引 0 但那一行是别的文本时，不得直接 Enter。"""
        other = ON_YI.replace("user: 只回答乙两个字，不要别的", "user: 只回答甲两个字，不要别的")
        (status, body), sent = run([other, ON_YI, ON_YI, SUMMARY, SUMMARY, DONE])
        self.assertEqual(status, 409)  # 第一次读屏与目标身份不符 → 且没在屏上找到 → 直接 409
        self.assertEqual([k for k in sent if "enter" in k], [])

    def test_cursor_moved_away_before_enter_is_refused(self):
        """移动到回车之间屏被人翻过：Enter 前必须再确认光标仍停在 target 身份上。"""
        (status, body), sent = run([ON_YI, ON_YI, ON_YI.replace("› • user: 只回答乙", "› • user: 只回答甲"), SUMMARY])  # 第 3 次读屏（回车前 on_row）光标已被翻走
        self.assertEqual(status, 409)
        self.assertIn("光标没停在", body)
        self.assertEqual([k for k in sent if "enter" in k], [])

    def test_unknown_id_sends_no_keys(self):
        (status, body), sent = run([ON_YI], key="deadbeef")
        self.assertEqual(status, 409)
        self.assertEqual(sent, [])

    def test_id_dropped_by_native_rewind_is_refused(self):
        # 光标在乙、目标丙：树的当前叶已不是记录末端，认不出就不猜
        (status, body), sent = run([ON_YI, ON_YI], key="824763b6")  # 丙：已被回退掉
        self.assertEqual(status, 409)
        self.assertTrue("对不上" in body or "分支" in body)
        # 目标不在当前分支上：屏外搜索也救不了，一个搜索词和 Enter 都不该发
        self.assertEqual([k for k in sent if k and k[0] == "text"], [])
        self.assertEqual([k for k in sent if "enter" in k], [])

    def test_panel_gone_is_refused(self):
        (status, body), sent = run([IDLE])
        self.assertEqual(status, 409)
        self.assertIn("请重新打开", body)
        self.assertEqual(sent, [])

    def test_reverted_but_not_confirmed_is_refused(self):
        # 屏上始终没出现 Navigated：不认账、不修文、不再发键
        (status, body), sent = run([ON_YI, ON_YI, ON_YI, SUMMARY, SUMMARY, NO_NAVIGATED])
        self.assertEqual(status, 409)
        self.assertIn("Navigated", body)
        self.assertEqual([k for k in sent if "enter" in k], [("enter",), ("enter",)])


class TestOpen(unittest.TestCase):
    def test_draft_in_input_box_blocks_open(self):
        with mock.patch.object(ps, "read", lambda pid=None: DRAFT):
            status, body = pw.open_menu(PANE)
        self.assertEqual(status, 409)
        self.assertIn("草稿", body)

    def test_open_types_slash_tree_then_lists(self):
        # 空闲屏 -> /tree -> 补全列表还在 -> 再回车进面板；面板里只列当前分支的用户消息
        slug = "→ tree  Navigate session tree (switch branches)\n"
        typed = []
        with _Harness([IDLE] + [slug] * 5 + [OPEN]):
            with mock.patch.object(ps, "type_text", lambda pid, t: typed.append(t) or True):
                status, body = pw.open_menu(PANE)
        self.assertEqual(status, 200, body)
        self.assertEqual(typed, ["/tree"])
        self.assertEqual([x["id"] for x in json.loads(body)["items"]], ["78897aef", "e62fccee", "824763b6"])

    def test_busy_pane_is_refused(self):
        for st in ("在跑", "等确认"):
            status, _ = pw.open_menu(dict(PANE, status=st))
            self.assertEqual(status, 409)


class TestCancel(unittest.TestCase):
    def test_sends_nothing_when_nothing_is_open(self):
        sent = []
        with mock.patch.object(ps, "read", lambda pid=None: IDLE), \
                mock.patch.object(ps, "keys", lambda pid, *ks: sent.append(ks) or True):
            status, _ = pw.cancel(PANE)
        self.assertEqual(status, 200)
        self.assertEqual(sent, [])

    def test_escapes_at_most_twice(self):
        sent = []
        with mock.patch.object(ps, "read", lambda pid=None: OPEN), \
                mock.patch.object(ps, "keys", lambda pid, *ks: sent.append(ks) or True):
            status, _ = pw.cancel(PANE)
        self.assertEqual(status, 200)
        self.assertEqual(sent, [("esc",), ("esc",)])  # 面板没关就收手，不无限发键


if __name__ == "__main__":
    unittest.main()
