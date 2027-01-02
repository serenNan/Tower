"""stage_bar 单测：步骤条、超 24h 红字、讲解页查找（编号复用按时间排除旧页）。"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.home.stage_bar as sb
from tower_plugins.hub.ledger import stages

NOW = time.mktime(time.strptime("2026-10-12T18:00", "%Y-%m-%dT%H:%M"))


class TestBar(unittest.TestCase):
    def test_same_table_as_tasks(self):
        self.assertEqual(sb.FLOWS, stages.FLOWS)

    def test_no_stage_empty(self):
        self.assertEqual(sb.bar({}), "")
        self.assertEqual(sb.bar({"stage": "瞎写"}), "")

    def test_current_and_done(self):
        h = sb.bar({"flow": "改码", "stage": "等批", "stages": [{"stage": "等批", "at": "2026-10-12T17:00"}]}, now=NOW)
        self.assertEqual(h.count('class="st d"'), 3)
        self.assertIn('class="st c"', h)
        self.assertNotIn("stay", h)

    def test_waiting_and_stale(self):
        h = sb.bar({"stage": "等回复", "stages": [{"stage": "等回复", "at": "2026-10-09T18:00"}]}, waiting=True, now=NOW)
        self.assertIn('class="st w"', h)
        self.assertIn("已 3 天", h)
        self.assertIn("只读线", h)  # 没设 flow 按阶段猜


class TestDoc(unittest.TestCase):
    def test_latest_after_created(self):
        with mock.patch.object(sb, "DOC_DAYS", 36500), tempfile.TemporaryDirectory() as repo:  # 用例写死日期，别随真实时间过期
            d = Path(repo) / ".local" / "handoff"
            d.mkdir(parents=True)
            old, a, b, other = (d / n for n in ("#3 旧线.html", "#3 方案.html", "#3 复盘.html", "#13 别的.html"))
            for i, p in enumerate((old, a, b, other)):
                p.write_text("x")
                os.utime(p, (NOW - 7200 + i * 1800,) * 2)
            t = {"id": 3, "repo": repo + "/.claude/worktrees/w", "created": "2026-10-12T16:20"}
            self.assertEqual(sb.doc(t), str(b))
            self.assertIsNone(sb.doc({"id": 3, "repo": repo, "created": "2026-10-12T19:00"}))
            self.assertIsNone(sb.doc({"id": 3, "repo": ""}))


if __name__ == "__main__":
    unittest.main()
