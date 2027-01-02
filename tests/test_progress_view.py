"""progress_view.py 的单测：只 mock subprocess（tasks list）和文件系统，
不真调 herdr / Tower 主仓库。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import progress_view as pv  # noqa: E402


def sess(**kw):
    base = {"session_id": "abcdef1234567890", "task_id": 4, "title": "会话进度上报",
            "state": "running", "state_source": "ledger", "last_action": "写代码",
            "awaiting": "", "updated": "2026-09-16T21:03:00+08:00"}
    base.update(kw)
    return base


def task(**kw):
    base = {"id": 4, "title": "会话进度上报（台账）", "state": "running", "awaiting": ""}
    base.update(kw)
    return base


class TasksListResult:
    def __init__(self, returncode=0, stdout="[]"):
        self.returncode = returncode
        self.stdout = stdout


class BuildRowTest(unittest.TestCase):
    def test_关联到任务_台账权威title覆盖空title(self):
        s = sess(title="")
        by_id = {4: task(title="台账里的标题")}
        row = pv.build_row(s, by_id, tasks_ok=True)
        self.assertEqual(row["task_id"], 4)
        self.assertEqual(row["title"], "台账里的标题")
        self.assertFalse(row["inferred"])

    def test_progress自带title不被空覆盖(self):
        s = sess(title="progress自带标题")
        by_id = {4: task(title="台账标题")}
        row = pv.build_row(s, by_id, tasks_ok=True)
        self.assertEqual(row["title"], "progress自带标题")

    def test_task_id为null降级用sessionid占位(self):
        s = sess(task_id=None, title="")
        row = pv.build_row(s, {}, tasks_ok=True)
        self.assertIsNone(row["task_id"])
        self.assertIn("abcdef12", row["title"])
        self.assertIn("未关联任务", row["title"])

    def test_state_source_inferred标记推断(self):
        s = sess(state_source="inferred")
        row = pv.build_row(s, {4: task()}, tasks_ok=True)
        self.assertTrue(row["inferred"])

    def test_tasks_ok为False时全部按推断展示(self):
        s = sess(state_source="ledger")
        row = pv.build_row(s, {}, tasks_ok=False)
        self.assertTrue(row["inferred"])


class FormatRowTest(unittest.TestCase):
    def test_主行格式(self):
        row = pv.build_row(sess(awaiting=""), {4: task()}, tasks_ok=True)
        self.assertEqual(pv.format_row(row),
                          "#4 会话进度上报 — 在跑，AWAITING: 无")

    def test_主行awaiting非空(self):
        row = pv.build_row(sess(state="awaiting", awaiting="diff 做完等你批",
                                 title="乙方单证监控读取异常批量告警"),
                            {4: task(state="awaiting")}, tasks_ok=True)
        self.assertEqual(pv.format_row(row),
                          "#4 乙方单证监控读取异常批量告警 — 等批，AWAITING: diff 做完等你批")

    def test_推断状态带标记(self):
        row = pv.build_row(sess(state_source="inferred"), {4: task()}, tasks_ok=True)
        self.assertTrue(pv.format_row(row).endswith("(推断)"))

    def test_关联不到任务用占位号(self):
        row = pv.build_row(sess(task_id=None, title="独立任务"), {}, tasks_ok=True)
        self.assertTrue(pv.format_row(row).startswith("#? 独立任务"))

    def test_closed状态展示已关闭(self):
        row = pv.build_row(sess(state="closed"), {4: task(state="closed")}, tasks_ok=True)
        self.assertIn("已关闭", pv.format_row(row))

    def test_台账原始状态原样展示(self):
        row = pv.build_row(sess(state="open"), {4: task(state="open")}, tasks_ok=True)
        self.assertIn("— open，", pv.format_row(row))


class RenderTest(unittest.TestCase):
    def test_等你拍清单筛出awaiting(self):
        rows = [
            pv.build_row(sess(task_id=4, state="running"), {4: task()}, True),
            pv.build_row(sess(task_id=10, state="awaiting", awaiting="diff 做完等你批",
                               title="乙方单证监控读取异常批量告警"),
                         {10: task(id=10, state="awaiting")}, True),
        ]
        out = pv.render(rows)
        self.assertIn("等你拍：", out)
        self.assertIn("#10 乙方单证监控读取异常批量告警 — AWAITING: diff 做完等你批", out)
        # 主清单里 #4 的行不受等你拍清单影响，只出现一次在正文
        self.assertEqual(out.count("#4 "), 1)

    def test_没有等批任务不出现清单标题(self):
        rows = [pv.build_row(sess(state="running"), {4: task()}, True)]
        self.assertNotIn("等你拍", pv.render(rows))

    def test_notes追加在末尾(self):
        out = pv.render([], notes=["某项目暂无进度记录"])
        self.assertIn("某项目暂无进度记录", out)


class ReadProgressTest(unittest.TestCase):
    def test_文件不存在返回None加提示(self):
        sessions, note = pv.read_progress("/tmp/definitely-not-exist-progress.json")
        self.assertIsNone(sessions)
        self.assertIn("暂无进度记录", note)

    def test_json损坏返回None加提示(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write("{not valid json")
            path = f.name
        try:
            sessions, note = pv.read_progress(path)
            self.assertIsNone(sessions)
            self.assertIn("解析失败", note)
        finally:
            Path(path).unlink()

    def test_正常文件返回sessions字典(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"sessions": {"s1": sess()}}, f)
            path = f.name
        try:
            sessions, note = pv.read_progress(path)
            self.assertIsNone(note)
            self.assertIn("s1", sessions)
        finally:
            Path(path).unlink()


class FetchTasksTest(unittest.TestCase):
    def test_调用成功解析出字典(self):
        with mock.patch("subprocess.run",
                         return_value=TasksListResult(0, json.dumps([task(), task(id=10)]))):
            by_id, ok = pv.fetch_tasks()
        self.assertTrue(ok)
        self.assertEqual(set(by_id), {4, 10})

    def test_returncode非0视为失败(self):
        with mock.patch("subprocess.run", return_value=TasksListResult(1, "")):
            by_id, ok = pv.fetch_tasks()
        self.assertFalse(ok)
        self.assertEqual(by_id, {})

    def test_异常不崩溃(self):
        with mock.patch("subprocess.run", side_effect=OSError("no such repo")):
            by_id, ok = pv.fetch_tasks()
        self.assertFalse(ok)
        self.assertEqual(by_id, {})

    def test_同号优先取未关闭(self):
        with mock.patch("subprocess.run",
                         return_value=TasksListResult(
                             0, json.dumps([task(id=4, state="closed", title="旧"),
                                            task(id=4, state="running", title="新")]))):
            by_id, ok = pv.fetch_tasks()
        self.assertEqual(by_id[4]["title"], "新")


class MainIntegrationTest(unittest.TestCase):
    def test_端到端(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "progress.json"
            p1.write_text(json.dumps({"sessions": {
                "s1": sess(task_id=4, title="", state="running", state_source="ledger"),
                "s2": sess(session_id="10102020xyz", task_id=10, title="",
                           state="awaiting", state_source="ledger",
                           awaiting="diff 做完等你批"),
            }}), encoding="utf-8")
            missing = Path(td) / "no-such.json"

            with mock.patch("subprocess.run", return_value=TasksListResult(
                    0, json.dumps([task(id=4, title="会话进度上报"),
                                   task(id=10, title="乙方单证监控读取异常批量告警",
                                        state="awaiting")]))):
                out = pv.render(*pv.collect_rows(
                    [str(p1), str(missing)], *pv.fetch_tasks()))

            self.assertIn("#4 会话进度上报 — 在跑，AWAITING: 无", out)
            self.assertIn("#10 乙方单证监控读取异常批量告警 — 等批，AWAITING: diff 做完等你批", out)
            self.assertIn("等你拍：", out)
            self.assertIn(str(missing), out)
            self.assertIn("暂无进度记录", out)

    def test_台账读取失败整体不崩且全按推断展示(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "progress.json"
            p1.write_text(json.dumps({"sessions": {
                "s1": sess(task_id=4, title="有标题", state_source="ledger"),
            }}), encoding="utf-8")

            with mock.patch("subprocess.run", side_effect=OSError("repo 不存在")):
                by_id, ok = pv.fetch_tasks()
                rows, notes = pv.collect_rows([str(p1)], by_id, ok)
                if not ok:
                    notes.append(pv.TASKS_READ_FAIL_NOTE)
                out = pv.render(rows, notes)

            self.assertFalse(ok)
            self.assertTrue(rows[0]["inferred"])
            self.assertIn("(推断)", out)
            self.assertIn(pv.TASKS_READ_FAIL_NOTE, out)




class SplitIdsTest(unittest.TestCase):
    def test_mixed_project_ids_keep_numeric_then_excel_order(self):
        ids = ["AA", 10, None, "Z", 7, "G"]
        sessions = {str(i): sess(task_id=value) for i, value in enumerate(ids)}
        with mock.patch.object(pv, "read_progress", return_value=(sessions, None)):
            rows, notes = pv.collect_rows(["unused"], {}, True)
        self.assertEqual([row["task_id"] for row in rows], [7, 10, "G", "Z", "AA", None])
        self.assertFalse(notes)

    def test_personal_closed_integer_is_not_a_work_lookup(self):
        rows = [task(id=7, hub="personal", state="closed"),
                task(id="G", hub="personal")]
        result = TasksListResult(stdout=json.dumps(rows))
        with mock.patch.object(pv.subprocess, "run", return_value=result):
            indexed, ok = pv.fetch_tasks()
        self.assertTrue(ok)
        self.assertNotIn(7, indexed)
        self.assertEqual(indexed["G"]["id"], "G")

if __name__ == "__main__":
    unittest.main()
