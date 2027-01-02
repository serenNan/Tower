"""存量只读统计：只数旧 state=parked，不写盘、不迁移、不声称已释放。"""
import contextlib
import io
import json
import unittest

from tower_app import tasks
from tests.test_tasks import TasksTestCase


class ParkReportTest(TasksTestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = tasks.main(list(argv))
            except SystemExit as e:  # --apply 本版不认识，argparse 按 2 退出
                code = e.code if isinstance(e.code, int) else 1
        return code, out.getvalue()

    def seed(self, *states):
        data = {"next_id": 1, "tasks": [], "id_schema_version": 2}
        for i, state in enumerate(states, start=1):
            data["tasks"].append({"id": i, "state": state, "title": f"t{i}", "space": "w3J", "pane": "",
                                  "hub": "work", "created": "2026-01-01T00:00", "updated": "2026-01-01T00:00"})
        data["next_id"] = len(states) + 1
        with open(self.tasks_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return data

    def raw(self):
        with open(self.tasks_file, "rb") as f:
            return f.read()

    def test_dry_run_counts_legacy_parked_without_writing(self):
        self.seed("running", "parked", "parked", "closed")
        before = self.raw()
        code, out = self.run_cli("park-report", "--dry-run")
        self.assertEqual(code, 0, out)
        got = json.loads(out)
        self.assertEqual(got["legacy_parked"], 2)
        self.assertEqual(got["legacy_task_ids"], [2, 3])
        self.assertTrue(got["dry_run"])
        self.assertFalse(got["migrated"])
        self.assertEqual(self.raw(), before)

    def test_dry_run_is_the_only_mode(self):
        self.seed("parked")
        code, out = self.run_cli("park-report", "--apply")
        self.assertEqual(code, 2)  # 本版不提供批量迁移写入口

    def test_legacy_records_are_not_claimed_as_released(self):
        self.seed("parked")
        code, out = self.run_cli("park-report", "--dry-run")
        got = json.loads(out)
        self.assertEqual(got["released"], [])
        self.assertIn("旧保号记录", got["note"])

    def test_empty_ledger_reports_zero(self):
        self.seed("running", "closed")
        code, out = self.run_cli("park-report", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["legacy_parked"], 0)


if __name__ == "__main__":
    unittest.main()
