"""插件文件往上数到仓库根的层数要对：搬过位置没跟着改，数据会悄悄读写到仓库外面。"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PARENTS = re.compile(r"(?<![\w.])__file__\)\.resolve\(\)\.parents\[(\d+)\]")
DOTS = re.compile(r"""dirname\(os\.path\.(?:realpath|abspath)\(__file__\)\)((?:,\s*["']\.\.["'])+)""")


def wrong(rel, text):
    """-> [(行号, 数了几层)]；rel 是相对仓库根的路径。"""
    need = len(Path(rel).parts) - 1
    out = []
    for no, line in enumerate(text.splitlines(), 1):
        got = [int(m[1]) for m in PARENTS.finditer(line)] + [m[1].count("..") for m in DOTS.finditer(line)]
        out += [(no, n) for n in got if n != need]
    return out


class RootDepth(unittest.TestCase):
    def test_every_plugin_file_counts_right(self):
        bad = {}
        for p in (ROOT / "tower_plugins").rglob("*.py"):
            rel = p.relative_to(ROOT)
            if got := wrong(rel, p.read_text(encoding="utf-8")):
                bad[str(rel)] = got
        self.assertEqual(bad, {})

    def test_catches_the_old_mistakes(self):
        self.assertEqual(wrong("tower_plugins/a/b/store.py", "R = Path(__file__).resolve().parents[5]"), [(1, 5)])
        self.assertEqual(wrong("tower_plugins/a/x.py", 'join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")'), [(1, 3)])
        self.assertEqual(wrong("tower_plugins/a/b/store.py", "R = Path(__file__).resolve().parents[3]"), [])


if __name__ == "__main__":
    unittest.main()
