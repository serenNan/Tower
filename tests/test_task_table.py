import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.hub.ledger.task_table as task_table  # noqa: E402


def t(**kw):
    base = {"id": 1, "state": "running", "title": "标题", "problem": "", "solved": "",
            "brief": "", "awaiting": "", "updated": "2026-09-10T20:00"}
    base.update(kw)
    return base


class RenderTest(unittest.TestCase):
    def test_problem_solved_优先于_title_brief(self):
        out = task_table.render([t(problem="官网要手动点", solved="抽成公共函数",
                                   title="标题", brief="简报")])
        self.assertIn("| 1 | 官网要手动点 | 抽成公共函数 |", out)

    def test_没写_problem_时回落到_title(self):
        out = task_table.render([t(title="VUX 接入", brief="简报")])
        self.assertIn("| 1 | VUX 接入 | 简报 |", out)

    def test_没写_solved_时占位而不是空格(self):
        self.assertIn("| — |", task_table.render([t()]))

    def test_已关的带已关标记(self):
        out = task_table.render([t(state="closed")], scope="all")
        self.assertIn("| 1（已关） |", out)
        self.assertIn("✅ 已关", out)

    def test_awaiting_状态显示等你定并带摘要(self):
        out = task_table.render([t(state="awaiting", awaiting="合不合")])
        self.assertIn("等你定：合不合", out)

    def test_open_范围排除已关(self):
        rows = [t(id=1, state="closed"), t(id=2)]
        self.assertNotIn("| 1", task_table.render(rows, scope="open"))
        self.assertIn("| 2 |", task_table.render(rows, scope="open"))

    def test_today_范围保留今天关掉的_排除旧的(self):
        import time
        today = time.strftime("%Y-%m-%dT%H:%M")  # 「今天」随真实日期走，不写死
        rows = [t(id=1, state="closed", updated="2026-09-01T10:00"),
                t(id=2, state="closed", updated=today)]
        out = task_table.render(rows, scope="today")
        self.assertNotIn("| 1（已关）", out)
        self.assertIn("| 2（已关）", out)

    def test_已关的排在前面_未关的按号排(self):
        rows = [t(id=5), t(id=3, state="closed"), t(id=1)]
        ids = [ln.split("|")[1].strip() for ln in
               task_table.render(rows, scope="all").splitlines()[2:]]
        self.assertEqual(ids, ["3（已关）", "1", "5"])

    def test_空台账不报错(self):
        self.assertIn("没有符合条件", task_table.render([]))


if __name__ == "__main__":
    unittest.main()
