"""md2 的行为护栏：hub_board.py / hub_awaiting.py / tg_reply_guard.py / tower_app/status.py 四处 MarkdownV2 转义
必须逐字符一致（同一输入给出同一输出）。status.md2 跨 skills/tower_app 边界不合并，只钉语义。
hub_awaiting 与 hub_board 去重后仍要能各自 import 到同一份 md2。"""
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "skills/central-hub/scripts"

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(REPO))

import hub_awaiting  # noqa: E402  旧名字导入得到的就是插件里那份
import hub_board  # noqa: E402
import tg_reply_guard  # noqa: E402
from tower_app import status  # noqa: E402

# 官方文档 18 个 MarkdownV2 保留字符，硬编码在测试里当独立预期
SPECIAL = "_*[]()~`>#+-=|{}.!"

# 去重后 hub_board.md2、tg_reply_guard._md2 就是 hub_awaiting.md2，真正互校的是它和 status.md2
IMPLS = (("hub_board", hub_board.md2), ("hub_awaiting", hub_awaiting.md2),
         ("tg_reply_guard", tg_reply_guard._md2), ("status", status.md2))


class TestEscaping(unittest.TestCase):
    """四处实现对每种输入都要给出规定的转义结果。"""

    CASES = [
        ("", ""),
        ("当前无会话", "当前无会话"),
        ("#3 标题", "\\#3 标题"),
        ("v2.1(测试)", "v2\\.1\\(测试\\)"),
        ("a*b_c~d", "a\\*b\\_c\\~d"),
        ("[x](y)", "\\[x\\]\\(y\\)"),
        ("`code`", "\\`code\\`"),
        ("> q", "\\> q"),
        ("+-=|{}!", "\\+\\-\\=\\|\\{\\}\\!"),
        ("100%", "100%"),
        # 反斜杠不在 18 个保留字符里，现状三处都不转义，如实钉住
        ("\\", "\\"),
        ("a\\b", "a\\b"),
        ("换行\n制表\t", "换行\n制表\t"),
        ("emoji 😀 与全角（）", "emoji 😀 与全角（）"),
        ("#1 v2.1(标题)_a*b~\\", "\\#1 v2\\.1\\(标题\\)\\_a\\*b\\~\\"),
    ]

    def test_每个保留字符单独转义(self):
        for name, fn in IMPLS:
            for c in SPECIAL:
                with self.subTest(impl=name, char=c):
                    self.assertEqual(fn(c), "\\" + c)

    def test_可打印ASCII里非保留字符原样(self):
        for name, fn in IMPLS:
            for code in range(32, 127):
                c = chr(code)
                with self.subTest(impl=name, char=c):
                    self.assertEqual(fn(c), "\\" + c if c in SPECIAL else c)

    def test_既定样例(self):
        for name, fn in IMPLS:
            for src, want in self.CASES:
                with self.subTest(impl=name, src=src):
                    self.assertEqual(fn(src), want)

    def test_非字符串按str处理(self):
        for name, fn in IMPLS:
            with self.subTest(impl=name):
                self.assertEqual(fn(123), "123")
                self.assertEqual(fn(None), "None")


class TestParity(unittest.TestCase):
    """四处实现逐字符一致——去重后不能有语义漂移。"""

    def _corpus(self):
        yield from (src for src, _ in TestEscaping.CASES)
        yield from (chr(c) for c in range(32, 127))
        yield from SPECIAL
        yield "混合 #3 v2.1(标题)_a*b~ `x` > y #+-=|{}!' 100%\\ 中\\"

    def test_四处输出逐字符一致(self):
        for text in self._corpus():
            with self.subTest(text=text):
                outs = {name: fn(text) for name, fn in IMPLS}
                self.assertEqual(len(set(outs.values())), 1, outs)

    def test_保留字符集一致(self):
        escaped = {chr(c) for c in range(32, 127) if status.md2(chr(c)) != chr(c)}
        self.assertEqual(escaped, set(SPECIAL))


if __name__ == "__main__":
    unittest.main()
