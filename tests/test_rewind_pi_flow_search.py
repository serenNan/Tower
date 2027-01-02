"""pi rewind 屏外定位单测：目标不在当前可见屏时走 pi **原生** `Type to search:` 过滤。

分发原则（用户定的）：不自造翻页键（←/→ 语义没真实样本复核），过滤交给 pi 自己做；
我方只做「打词 → 按完整显示文本复核唯一身份 → 移光标 → 两步确认」。搜索阶段绝不 Enter
（pi 里搜索态 Enter 就是选中/回退）。导航/两步确认的断言在 `test_rewind_pi_flow.py`。
"""
import json
import unittest
from unittest import mock

from tests.rewind_pi_flow_harness import (DONE, IDLE, JIA, OFF_SCREEN, ON_JIA, PANE, Q_JIA, _Harness,
                                         _search_seq, _tree, _with_query, ph, ps, pw, run)


class TestOffScreenSearch(unittest.TestCase):
    def test_target_off_screen_falls_to_search_not_paging(self):
        """目标在分支上但这一屏看不到：走 pi 原生搜索，且从头到尾不发翻页键（←/→）。"""
        (status, body), sent = run(_search_seq(ON_JIA), key=JIA)
        self.assertEqual(status, 200, body)
        self.assertNotIn(("left",), sent)
        self.assertNotIn(("right",), sent)
        self.assertEqual(len([k for k in sent if "enter" in k]), 2)  # 只有两步确认那两个

    def test_off_screen_target_is_found_by_native_search(self):
        """目标不在这一屏：用 pi 原生 `Type to search:` 过滤后定位，绝不 Enter 到消息。"""
        # 第一屏：树里只有甲（乙丙都滚出这一屏）-> 搜索词打进去 -> 筛出乙 -> 光标在乙 -> 两步确认
        seq = _search_seq(ON_JIA)
        seq[-1] = DONE.replace("乙", "甲")  # pi 预填的是目标那条（甲）；回填文本取自完成屏的输入框
        (status, body), sent = run(seq, key=JIA)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["text"], "只回答甲两个字，不要别的")
        types = [k for k in sent if k and k[0] == "text"]
        self.assertEqual(len(types), 1)  # 只打一次搜索词
        entered = [k for k in sent if "enter" in k]
        self.assertEqual(len(entered), 2)  # 仍然只有两步确认那两个 Enter

    def test_search_phase_never_enters_on_the_message(self):
        """搜索阶段一个 Enter 都不能发：发出就说明已经选中并回退了。"""
        (status, body), sent = run(_search_seq(ON_JIA), key=JIA)
        self.assertEqual(status, 200)
        self.assertLessEqual(len([k for k in sent if "enter" in k]), 2)

    def test_search_without_hit_is_refused_and_search_cleared(self):
        """搜不到：409；搜索词已被 pi 接受，退出前必须先发 esc 清掉 query（tree-selector 里
        有 query 时第一下 esc 只清 query），不能把面板留在过滤态。"""
        miss = _tree("› • user: 完全另一种内容", "1/1")
        (status, body), sent = run([OFF_SCREEN, OFF_SCREEN, _with_query(miss, Q_JIA)], key=JIA)
        self.assertEqual(status, 409)
        self.assertIn("没有筛出", body)
        self.assertIn(("esc",), sent)
        self.assertLessEqual(len([k for k in sent if "enter" in k]), 0)

    def test_search_state_is_cleared_before_backing_out(self):
        """面板一直停在带词状态时：清理必须真的发 esc，且绝不在过滤态按 Enter。"""
        stuck = [OFF_SCREEN] * 2 + [_with_query(OFF_SCREEN, Q_JIA)] * 20
        with _Harness(stuck) as h:
            status, body = pw.pick(PANE, JIA)
        self.assertEqual(status, 409)
        self.assertIn(("esc",), h.sent)
        self.assertEqual([k for k in h.sent if "enter" in k], [])

    def test_search_with_two_identical_hits_is_refused(self):
        """筛完屏上还有两条一样的：分不清是哪条，409，不拿索引猜。"""
        dup = _tree("› • user: 只回答甲两个字，不要别的\n  • user: 只回答甲两个字，不要别的", "2/2")
        (status, body), sent = run([OFF_SCREEN, OFF_SCREEN, _with_query(dup, Q_JIA)], key=JIA)
        self.assertEqual(status, 409)
        self.assertIn("多条", body)
        self.assertLessEqual(len([k for k in sent if "enter" in k]), 0)

    def test_forced_clear_on_unknown_screen_sends_no_keys(self):
        """`forced=True` 也不能跨菜单盲发 esc：认不出是树面板时一个键都不发。

        q=None 既可能是「已在树里但没渲染出词」，也可能是「用户已退出 Tree / 当前是别的菜单」。
        后者盲发 esc 会按到别的菜单上，所以每轮先读屏，非可信树帧直接收手。
        """
        with _Harness([IDLE]) as h:
            got = ps.drop_search(PANE["id"], forced=True)
        self.assertFalse(got)          # 没清成功就别报成功
        self.assertEqual(h.sent, [])   # 一个键都没发

    def test_search_refused_when_target_text_unknown(self):
        """认不出可搜文本：不发搜索词、不盲按，直接 409。"""
        with mock.patch.object(ph, "query", return_value=None):
            (status, body), sent = run(_search_seq(ON_JIA), key=JIA)
        self.assertEqual(status, 409)
        self.assertEqual([k for k in sent if k and k[0] == "text"], [])


if __name__ == "__main__":
    unittest.main()
