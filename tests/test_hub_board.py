"""hub_board.py 的单测：置顶看板现在只是「未关闭会话标题清单」——每行 `#编号 标题`，
按 id 升序，无会话时单行「当前无会话」。mock 掉 sync 子进程调用，走 importlib 直接调
render()/main()。"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/hub/board/hub_board.py"

sys.path.insert(0, str(SCRIPT.parent))

_spec = importlib.util.spec_from_file_location("hub_board", SCRIPT)
hub_board = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hub_board)


def render(tasks):
    return hub_board.render(tasks)


def task(id, state, title=None, **kw):
    t = {"id": id, "state": state, "title": title if title is not None else f"任务{id}"}
    t.update(kw)
    return t


def _run_main_capture(tasks, tasks_path, sync_result=None):
    """main() 里 state 过滤/sync 调用都发生在 main() 里,不在 render()——mock 掉 sync,走真 main()。"""
    tasks_path.write_text(json.dumps({"next_id": 99, "tasks": tasks}), encoding="utf-8")
    old = os.environ.get("TOWER_TASKS_FILE")
    os.environ["TOWER_TASKS_FILE"] = str(tasks_path)
    try:
        with mock.patch.object(hub_board.subprocess, "run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                [], 0, json.dumps(sync_result or {"closed": [], "skipped": False, "reason": ""}), "")
            buf = io.StringIO()
            with redirect_stdout(buf):
                hub_board.main([])
            return buf.getvalue()
    finally:
        if old is None:
            os.environ.pop("TOWER_TASKS_FILE", None)
        else:
            os.environ["TOWER_TASKS_FILE"] = old


class TestRenderFormat(unittest.TestCase):
    def test_single_task_line(self):
        out = render([task(1, "running", title="邮编方案")])
        self.assertEqual(out, "\\#1 邮编方案")

    def test_multiple_tasks_sorted_by_id_ascending(self):
        out = render([task(3, "running"), task(1, "awaiting"), task(2, "running")])
        self.assertEqual(out.split("\n"), ["\\#1 任务1", "\\#2 任务2", "\\#3 任务3"])

    def test_empty_list_shows_placeholder(self):
        self.assertEqual(render([]), "当前无会话")

    def test_lines_joined_by_newline_only_no_extra_content(self):
        out = render([task(1, "running", title="A"), task(2, "awaiting", title="B")])
        self.assertEqual(out, "\\#1 A\n\\#2 B")


class TestEscaping(unittest.TestCase):
    """MarkdownV2 保留字（含 `#` 本身）要按 md2 转义,保证 tg_board.sh 能发出去。"""

    def test_hash_and_title_specials_escaped(self):
        out = render([task(1, "running", title="v2.1(测试)")])
        self.assertEqual(out, r"\#1 v2\.1\(测试\)")

    def test_no_specials_stays_readable(self):
        out = render([task(9, "awaiting", title="日报归档")])
        self.assertEqual(out, "\\#9 日报归档")


class TestOnlyLiveTasks(unittest.TestCase):
    """只列 running/awaiting（main() 里过滤）；done/closed 不进板。"""

    def test_done_and_closed_excluded(self):
        tasks = [task(1, "awaiting", title="A"), task(2, "running", title="B"),
                  task(3, "done", title="C"), task(4, "closed", title="D")]
        with tempfile.TemporaryDirectory() as td:
            out = _run_main_capture(tasks, Path(td) / "t.json")
        self.assertEqual(out.rstrip("\n").split("\n"), ["\\#1 A", "\\#2 B"])

    def test_all_closed_shows_placeholder(self):
        tasks = [task(1, "closed", title="A"), task(2, "done", title="B")]
        with tempfile.TemporaryDirectory() as td:
            out = _run_main_capture(tasks, Path(td) / "t.json")
        self.assertEqual(out.rstrip("\n"), "当前无会话")


class TestSyncsBeforeRead(unittest.TestCase):
    """对账时机：main() 读台账前先调 tasks.py sync（mock 掉 subprocess.run，不碰真实台账）。
    sync 结果(skipped 与否)不再影响输出——新格式没有「实况未同步」标记。"""

    def test_main_calls_tasks_sync_before_reading(self):
        with mock.patch.object(hub_board.subprocess, "run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                [], 0, json.dumps({"closed": [], "skipped": False, "reason": ""}), "")
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "t.json"
                p.write_text(json.dumps({"next_id": 1, "tasks": []}), encoding="utf-8")
                old = os.environ.get("TOWER_TASKS_FILE")
                os.environ["TOWER_TASKS_FILE"] = str(p)
                try:
                    hub_board.main([])
                finally:
                    if old is None:
                        os.environ.pop("TOWER_TASKS_FILE", None)
                    else:
                        os.environ["TOWER_TASKS_FILE"] = old
        mock_run.assert_called_once()
        self.assertIn("sync", mock_run.call_args[0][0])

    def test_sync_subprocess_exception_does_not_block_output(self):
        """sync 子进程调用本身抛异常也不该阻断出板（只 stderr 提示，仍照常输出清单）。"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.json"
            p.write_text(json.dumps({"next_id": 2, "tasks": [task(1, "running", title="x")]}),
                         encoding="utf-8")
            old = os.environ.get("TOWER_TASKS_FILE")
            os.environ["TOWER_TASKS_FILE"] = str(p)
            try:
                with mock.patch.object(hub_board.subprocess, "run", side_effect=OSError("boom")):
                    buf = io.StringIO()
                    with redirect_stdout(buf):
                        hub_board.main([])
                    out = buf.getvalue()
            finally:
                if old is None:
                    os.environ.pop("TOWER_TASKS_FILE", None)
                else:
                    os.environ["TOWER_TASKS_FILE"] = old
        self.assertEqual(out.rstrip("\n"), "\\#1 x")


if __name__ == "__main__":
    unittest.main()
