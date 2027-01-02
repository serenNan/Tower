"""rewind 前端浮层：打开后渲染了哪些行、选中高亮、关闭与取消的按键与请求。

键盘状态机断言在 test_rewind_modal_js.py；这里只管浮层 DOM 与行选择。不启浏览器、不连真实 pane。
"""
import unittest

from tests.rewind_modal_harness import HARNESS, HAS_NODE, REW_CSS, REW_JS, ESC_JS, opens, picks, run_js, stops


class TestModal(unittest.TestCase):
    def test_css_is_centered_overlay(self):
        css = REW_CSS.replace(" ", "")
        for bit in ("position:fixed", "inset:0", ".rwmask", ".rwclose", ".rwsel", "max-height:76vh"):
            self.assertIn(bit, css)

    def test_esc_while_open_only_closes_and_sends_no_stop(self):
        got = run_js("(async function(){rwList({level:'list',items:[{i:0,id:'a',text:'一',sel:false}]});"
                     "esc();await flush();return {calls:calls,hidden:rwP.hidden,on:rwOn}})()")
        self.assertTrue(got["hidden"])
        self.assertFalse(got["on"])
        self.assertEqual(stops(got["calls"]), [], got)

    def test_text_content_only(self):
        self.assertNotIn("innerHTML", REW_JS)
        self.assertIn("textContent", REW_JS)

    def test_close_leaves_draft_and_submits_nothing(self):
        got = run_js("(async function(){t.value='没发出去的草稿';"
                     "rwList({level:'list',items:[]});rwShut(true);await flush();"
                     "return {v:t.value,calls:calls}})()")
        self.assertEqual(got["v"], "没发出去的草稿")
        self.assertEqual([c for c in got["calls"] if c["u"].endswith("/send")], [], got["calls"])


if __name__ == "__main__":
    unittest.main()
