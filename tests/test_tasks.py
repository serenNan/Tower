"""tasks.py 的单测: 每个 test 用临时目录隔离 TOWER_TASKS_FILE,不碰真实台账文件。"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from tower_app import tasks


class TasksTestCase(unittest.TestCase):
    """公共 setUp/tearDown: 建临时目录, 把 TOWER_TASKS_FILE 指进去, 结束后存还环境变量。"""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._old_env = os.environ.get("TOWER_TASKS_FILE")
        self.tasks_file = os.path.join(self._tmpdir.name, "tasks.json")
        os.environ["TOWER_TASKS_FILE"] = self.tasks_file
        # 话题动作默认不该触发:未设 TOWER_TG_CHAT 时全跳过,测试环境不能残留真值。
        self._old_chat = os.environ.pop("TOWER_TG_CHAT", None)
        # 置顶刷新默认不该触发真实 tg_board.sh:空串关掉,需要测触发的用例自己覆盖。
        self._old_pin = os.environ.get("TOWER_PIN_CMD")
        os.environ["TOWER_PIN_CMD"] = ""
        self._old_pin_log = os.environ.get("TOWER_PIN_LOG")
        os.environ["TOWER_PIN_LOG"] = os.path.join(self._tmpdir.name, "pin-refresh.log")
        self._old_pin_lock = os.environ.get("TOWER_PIN_LOCK")
        os.environ["TOWER_PIN_LOCK"] = os.path.join(self._tmpdir.name, "pin-refresh.lock")
        self._old_meta = os.environ.get("TOWER_SESSION_META_FILE")
        os.environ["TOWER_SESSION_META_FILE"] = os.path.join(self._tmpdir.name, "session-meta.json")

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop("TOWER_TASKS_FILE", None)
        else:
            os.environ["TOWER_TASKS_FILE"] = self._old_env
        if self._old_chat is None:
            os.environ.pop("TOWER_TG_CHAT", None)
        else:
            os.environ["TOWER_TG_CHAT"] = self._old_chat
        if self._old_pin is None:
            os.environ.pop("TOWER_PIN_CMD", None)
        else:
            os.environ["TOWER_PIN_CMD"] = self._old_pin
        if self._old_pin_log is None:
            os.environ.pop("TOWER_PIN_LOG", None)
        else:
            os.environ["TOWER_PIN_LOG"] = self._old_pin_log
        if self._old_pin_lock is None:
            os.environ.pop("TOWER_PIN_LOCK", None)
        else:
            os.environ["TOWER_PIN_LOCK"] = self._old_pin_lock
        if self._old_meta is None:
            os.environ.pop("TOWER_SESSION_META_FILE", None)
        else:
            os.environ["TOWER_SESSION_META_FILE"] = self._old_meta
        self._tmpdir.cleanup()

    def _args(self, **kw):
        """伪造一个 argparse.Namespace: 未提供的字段(部分更新语义)保持 None。"""
        ns = argparse_namespace()
        for k in tasks.FIELDS + ["state", "awaiting", "ask", "brief", "advice", "kind", "quadrant"]:
            setattr(ns, k, kw.get(k))
        if "id" in kw:
            ns.id = kw["id"]
        if "to" in kw:
            ns.to = kw["to"]
        if "file" in kw:
            ns.file = kw["file"]
        return ns


def argparse_namespace():
    import argparse
    return argparse.Namespace()


class TestAdd(TasksTestCase):
    def test_first_add_creates_file_with_full_fields(self):
        self.assertFalse(os.path.exists(self.tasks_file))
        task = tasks.cmd_add(self._args(title="邮编方案", space="w2M"))
        self.assertTrue(os.path.exists(self.tasks_file))
        self.assertEqual(task["id"], 1)
        self.assertEqual(task["state"], "running")
        self.assertEqual(task["title"], "邮编方案")
        self.assertEqual(task["space"], "w2M")
        for k in ("pane", "agent", "session", "repo", "report", "awaiting", "ask", "brief", "advice", "kind"):
            self.assertEqual(task[k], "")
        self.assertIn("created", task)
        self.assertIn("updated", task)


class TestSet(TasksTestCase):
    def test_partial_update_keeps_other_fields_bumps_updated(self):
        added = tasks.cmd_add(self._args(title="T1", space="w2M"))
        created = added["created"]
        updated = tasks.cmd_set(self._args(id=added["id"], state="awaiting"))
        self.assertEqual(updated["state"], "awaiting")
        self.assertEqual(updated["title"], "T1")
        self.assertEqual(updated["space"], "w2M")
        self.assertEqual(updated["created"], created)

    def test_set_missing_id_errors(self):
        with self.assertRaises(LookupError):
            tasks.cmd_set(self._args(id=999, state="closed"))

    def test_set_brief_and_advice(self):
        added = tasks.cmd_add(self._args(title="T2"))
        updated = tasks.cmd_set(self._args(id=added["id"], brief="正在核对字段", advice="先拦，脏数据更难清"))
        self.assertEqual(updated["brief"], "正在核对字段")
        self.assertEqual(updated["advice"], "先拦，脏数据更难清")

    def test_set_brief_and_advice_clear_with_empty_string(self):
        added = tasks.cmd_add(self._args(title="T3"))
        tasks.cmd_set(self._args(id=added["id"], brief="背景", advice="建议"))
        cleared = tasks.cmd_set(self._args(id=added["id"], brief="", advice=""))
        self.assertEqual(cleared["brief"], "")
        self.assertEqual(cleared["advice"], "")

    def test_set_kind(self):
        added = tasks.cmd_add(self._args(title="T4"))
        updated = tasks.cmd_set(self._args(id=added["id"], kind="code"))
        self.assertEqual(updated["kind"], "code")

    def test_set_kind_clears_with_empty_string(self):
        added = tasks.cmd_add(self._args(title="T5"))
        tasks.cmd_set(self._args(id=added["id"], kind="commit"))
        cleared = tasks.cmd_set(self._args(id=added["id"], kind=""))
        self.assertEqual(cleared["kind"], "")


class TestListAndGet(TasksTestCase):
    def test_list_all_and_filter_by_state(self):
        a = tasks.cmd_add(self._args(title="A"))
        b = tasks.cmd_add(self._args(title="B"))
        tasks.cmd_set(self._args(id=b["id"], state="done"))
        all_tasks = tasks.cmd_list(self._args(state=None))
        self.assertEqual([t["id"] for t in all_tasks], [a["id"], b["id"]])
        running = tasks.cmd_list(self._args(state="running"))
        self.assertEqual([t["id"] for t in running], [a["id"]])
        done = tasks.cmd_list(self._args(state="done"))
        self.assertEqual([t["id"] for t in done], [b["id"]])

    def test_get_missing_id_errors(self):
        with self.assertRaises(LookupError):
            tasks.cmd_get(self._args(id=1))


class TestClose(TasksTestCase):
    def test_close_sets_state_closed(self):
        added = tasks.cmd_add(self._args(title="X"))
        closed = tasks.cmd_close(self._args(id=added["id"]))
        self.assertEqual(closed["state"], "closed")


class TestIdReuse(TasksTestCase):
    def test_closed_id_is_reused_by_next_add(self):
        a = tasks.cmd_add(self._args(title="A"))
        b = tasks.cmd_add(self._args(title="B"))
        tasks.cmd_close(self._args(id=a["id"]))
        c = tasks.cmd_add(self._args(title="C"))
        self.assertEqual((a["id"], b["id"], c["id"]), (1, 2, 1))
        d = tasks.cmd_add(self._args(title="D"))
        self.assertEqual(d["id"], 3)

    def test_done_id_not_reused_until_closed(self):
        a = tasks.cmd_add(self._args(title="A"))
        tasks.cmd_set(self._args(id=a["id"], state="done"))
        self.assertEqual(tasks.cmd_add(self._args(title="B"))["id"], 2)

    def test_set_and_get_prefer_live_task_on_shared_id(self):
        a = tasks.cmd_add(self._args(title="old"))
        tasks.cmd_close(self._args(id=a["id"]))
        tasks.cmd_add(self._args(title="new"))
        tasks.cmd_set(self._args(id=1, brief="hi"))
        self.assertEqual(tasks.cmd_get(self._args(id=1))["title"], "new")
        self.assertEqual(tasks.cmd_get(self._args(id=1))["brief"], "hi")
        with open(self.tasks_file, encoding="utf-8") as f:
            old = [t for t in json.load(f)["tasks"] if t["title"] == "old"][0]
        self.assertEqual(old["brief"], "")


class TestConcurrency(TasksTestCase):
    def test_concurrent_add_assigns_distinct_ids(self):
        env = dict(os.environ)
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "tower_app", "tasks.py")
        p1 = subprocess.Popen([sys.executable, script, "add", "--title", "p1"], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p2 = subprocess.Popen([sys.executable, script, "add", "--title", "p2"], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out1, err1 = p1.communicate()
        out2, err2 = p2.communicate()
        self.assertEqual(p1.returncode, 0, err1)
        self.assertEqual(p2.returncode, 0, err2)
        id1 = json.loads(out1)["id"]
        id2 = json.loads(out2)["id"]
        self.assertNotEqual(id1, id2)
        with open(self.tasks_file, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["next_id"], 3)
        self.assertEqual(sorted(t["id"] for t in data["tasks"]), sorted([id1, id2]))


class TestCorruptFile(TasksTestCase):
    def test_broken_json_errors_and_leaves_file_untouched(self):
        os.makedirs(os.path.dirname(self.tasks_file), exist_ok=True)
        with open(self.tasks_file, "w", encoding="utf-8") as f:
            f.write('{"broken')
        result = subprocess.run(
            [sys.executable, "-m", "tower_app.tasks", "list"],
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            env=dict(os.environ), capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr.strip())
        with open(self.tasks_file, encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"broken')


class TestSync(TasksTestCase):
    def test_pane_gone_closes_with_reason(self):
        added = tasks.cmd_add(self._args(title="A", pane="w2M:p1"))
        with patch.object(tasks, "_live_panes", return_value={"w2M:p9"}), \
             patch.object(tasks, "_now", return_value="2099-01-01T00:00"):
            result = tasks.sync()
        self.assertEqual(result["skipped"], False)
        self.assertEqual([c["id"] for c in result["closed"]], [added["id"]])
        got = tasks.cmd_get(self._args(id=added["id"]))
        self.assertEqual(got["state"], "closed")
        self.assertEqual(got["closed_reason"], "pane gone")
        self.assertEqual(got["updated"], "2099-01-01T00:00")
        self.assertNotEqual(got["updated"], added["updated"])

    def test_pane_alive_untouched(self):
        added = tasks.cmd_add(self._args(title="A", pane="w2M:p1"))
        with patch.object(tasks, "_live_panes", return_value={"w2M:p1"}):
            result = tasks.sync()
        self.assertEqual(result["closed"], [])
        got = tasks.cmd_get(self._args(id=added["id"]))
        self.assertEqual(got["state"], "running")
        self.assertEqual(got["updated"], added["updated"])

    def test_empty_pane_untouched_even_if_live_empty(self):
        added = tasks.cmd_add(self._args(title="A"))  # pane 未提供,留空
        with patch.object(tasks, "_live_panes", return_value=set()):
            result = tasks.sync()
        self.assertEqual(result["closed"], [])
        got = tasks.cmd_get(self._args(id=added["id"]))
        self.assertEqual(got["state"], "running")

    def test_already_closed_not_reprocessed(self):
        added = tasks.cmd_add(self._args(title="A", pane="w2M:p1"))
        tasks.cmd_close(self._args(id=added["id"]))
        with patch.object(tasks, "_live_panes", return_value=set()):
            result = tasks.sync()
        self.assertEqual(result["closed"], [])

    def test_empty_live_list_never_closes_everything(self):
        """herdr 查询成功却一个窗口都没有，而台账还有在跑的线：当成查询不可信，不许整批关掉。"""
        for n in range(3):
            tasks.cmd_add(self._args(title=f"T{n}", pane=f"w2M:p{n}"))
        with open(self.tasks_file, encoding="utf-8") as f:
            before = f.read()
        with patch.object(tasks, "_live_panes", return_value=set()), patch("sys.stderr") as err:
            result = tasks.sync()
        self.assertEqual((result["closed"], result["skipped"]), ([], True))
        self.assertIn("3", result["reason"])
        self.assertTrue(err.write.called)
        with open(self.tasks_file, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)

    def test_herdr_unavailable_skips_and_leaves_file_untouched(self):
        tasks.cmd_add(self._args(title="A", pane="w2M:p1"))
        with open(self.tasks_file, encoding="utf-8") as f:
            before = f.read()
        with patch.object(tasks, "_live_panes", return_value=None):
            result = tasks.sync()
        self.assertEqual(result, {"closed": [], "skipped": True, "reason": result["reason"]})
        self.assertTrue(result["skipped"])
        with open(self.tasks_file, encoding="utf-8") as f:
            after = f.read()
        self.assertEqual(before, after)


class TestRuntime(TasksTestCase):
    def test_cli_accepts_opencode_runtime(self):
        result = subprocess.run(
            [sys.executable, '-m', 'tower_app.tasks', 'add', '--title', 'OpenCode', '--runtime', 'opencode'],
            capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(self.tasks_file, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['tasks'][0]['runtime'], 'opencode')

    def test_add_with_runtime_codex(self):
        task = tasks.cmd_add(self._args(title="T1", runtime="codex"))
        self.assertEqual(task["runtime"], "codex")

    def test_add_without_runtime_defaults_empty(self):
        task = tasks.cmd_add(self._args(title="T2"))
        self.assertEqual(task["runtime"], "")

    def test_set_changes_runtime(self):
        added = tasks.cmd_add(self._args(title="T3"))
        updated = tasks.cmd_set(self._args(id=added["id"], runtime="codex"))
        self.assertEqual(updated["runtime"], "codex")

    def test_add_invalid_runtime_rejected_file_untouched(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        subprocess.run([sys.executable, "-m", "tower_app.tasks", "add", "--title", "ok"],
                        cwd=repo_root, env=dict(os.environ), capture_output=True, text=True)
        with open(self.tasks_file, encoding="utf-8") as f:
            before = f.read()
        result = subprocess.run(
            [sys.executable, "-m", "tower_app.tasks", "add", "--title", "bad", "--runtime", "gpt"],
            cwd=repo_root, env=dict(os.environ), capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr.strip())
        with open(self.tasks_file, encoding="utf-8") as f:
            after = f.read()
        self.assertEqual(before, after)


class TestQuadrant(TasksTestCase):
    def test_add_without_quadrant_defaults_q2(self):
        task = tasks.cmd_add(self._args(title="T1"))
        self.assertEqual(task["quadrant"], "q2")

    def test_add_with_quadrant_then_set_changes_it(self):
        added = tasks.cmd_add(self._args(title="T2", quadrant="q1"))
        self.assertEqual(added["quadrant"], "q1")
        with patch.object(tasks, "_now", return_value="2099-01-01T00:00"):
            updated = tasks.cmd_set(self._args(id=added["id"], quadrant="q3"))
        self.assertEqual(updated["quadrant"], "q3")
        self.assertEqual(updated["title"], "T2")
        self.assertEqual(updated["updated"], "2099-01-01T00:00")
        self.assertNotEqual(updated["updated"], added["updated"])

    def test_add_invalid_quadrant_rejected_file_untouched(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        subprocess.run([sys.executable, "-m", "tower_app.tasks", "add", "--title", "ok"],
                        cwd=repo_root, env=dict(os.environ), capture_output=True, text=True)
        with open(self.tasks_file, encoding="utf-8") as f:
            before = f.read()
        result = subprocess.run(
            [sys.executable, "-m", "tower_app.tasks", "add", "--title", "bad", "--quadrant", "q9"],
            cwd=repo_root, env=dict(os.environ), capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr.strip())
        with open(self.tasks_file, encoding="utf-8") as f:
            after = f.read()
        self.assertEqual(before, after)

    def test_list_filter_by_quadrant_and_old_data_not_rewritten(self):
        tasks.cmd_add(self._args(title="A", quadrant="q1"))
        tasks.cmd_add(self._args(title="B", quadrant="q2"))
        # 手工写入一条缺 quadrant 字段的老任务,模拟历史数据(16+ 条老任务的真实形态)
        with open(self.tasks_file, encoding="utf-8") as f:
            data = json.load(f)
        old_id = data["next_id"]
        data["tasks"].append({"id": old_id, "title": "老任务", "state": "running",
                               "space": "", "pane": "", "agent": "", "session": "", "repo": "",
                               "report": "", "awaiting": "", "ask": "", "brief": "", "advice": "",
                               "kind": "", "created": "2020-01-01T00:00", "updated": "2020-01-01T00:00"})
        data["next_id"] += 1
        with open(self.tasks_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        with open(self.tasks_file, encoding="utf-8") as f:
            before = f.read()

        q1_tasks = tasks.cmd_list(self._args(state=None, quadrant="q1"))
        self.assertEqual([t["title"] for t in q1_tasks], ["A"])
        got_old = tasks.cmd_get(self._args(id=old_id))
        self.assertNotIn("quadrant", got_old)

        with open(self.tasks_file, encoding="utf-8") as f:
            after = f.read()
        self.assertEqual(before, after)

    def test_renumber_moves_task_to_free_id(self):
        tasks.cmd_add(self._args(title="A"))                 # id 1
        b = tasks.cmd_add(self._args(title="B"))             # id 2
        moved = tasks.cmd_renumber(self._args(id=b["id"], to=9))
        self.assertEqual(moved["id"], 9)
        self.assertEqual(moved["title"], "B")
        self.assertIsNone(tasks._find(tasks._with_lock(lambda d: d), 2))
        self.assertEqual(tasks.cmd_get(self._args(id=9))["title"], "B")

    def test_renumber_rejects_id_taken_by_open_task(self):
        tasks.cmd_add(self._args(title="A"))                 # id 1
        b = tasks.cmd_add(self._args(title="B"))             # id 2
        with self.assertRaises(ValueError):
            tasks.cmd_renumber(self._args(id=b["id"], to=1))
        self.assertEqual(tasks.cmd_get(self._args(id=2))["title"], "B")

    def test_renumber_allows_id_of_closed_task(self):
        a = tasks.cmd_add(self._args(title="A"))             # id 1
        tasks.cmd_close(self._args(id=a["id"]))
        b = tasks.cmd_add(self._args(title="B"))             # id 1 复用? 不, closed 让 1 空出
        moved = tasks.cmd_renumber(self._args(id=b["id"], to=1))
        self.assertEqual(moved["id"], 1)
        self.assertEqual(tasks.cmd_get(self._args(id=1))["title"], "B")


class TestTopicLifecycle(TasksTestCase):
    """话题生命周期: mock tasks._tg_api, 绝不真调网络。"""

    def test_add_without_chat_never_calls_api(self):
        with patch.object(tasks, "_tg_api") as mock_api:
            task = tasks.cmd_add(self._args(title="T1"))
        mock_api.assert_not_called()
        self.assertEqual(task["topic"], "")

    def test_add_with_chat_creates_topic_and_persists(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}) as mock_api:
            task = tasks.cmd_add(self._args(title="单票回填"))
        mock_api.assert_called_once_with(
            "createForumTopic", chat_id="-100999", name=f"#{task['id']} 单票回填")
        self.assertEqual(task["topic"], 55)
        self.assertEqual(tasks.cmd_get(self._args(id=task["id"]))["topic"], 55)

    def test_add_api_failure_does_not_block_write(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", side_effect=RuntimeError("boom")):
            task = tasks.cmd_add(self._args(title="T2"))
        self.assertEqual(task["state"], "running")
        self.assertEqual(task["topic"], "")

    def test_set_state_closed_calls_delete_forum_topic_and_clears_topic(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="T3"))
        with patch.object(tasks, "_tg_api") as mock_api:
            closed = tasks.cmd_set(self._args(id=added["id"], state="closed"))
        mock_api.assert_called_once_with(
            "deleteForumTopic", chat_id="-100999", message_thread_id=55)
        self.assertEqual(closed["topic"], "")

    def test_close_command_calls_delete_forum_topic_and_clears_topic(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="T4"))
        with patch.object(tasks, "_tg_api") as mock_api:
            closed = tasks.cmd_close(self._args(id=added["id"]))
        mock_api.assert_called_once_with(
            "deleteForumTopic", chat_id="-100999", message_thread_id=55)
        self.assertEqual(closed["topic"], "")

    def test_set_state_closed_clears_topic_when_delete_fails_non_retryable(self):
        """确认性失败(如话题已经不存在,TOPIC_ID_INVALID)不值得再追,照原样清空。"""
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="T3b"))
        err = tasks.TgApiError("Bad Request: TOPIC_ID_INVALID", retryable=False)
        with patch.object(tasks, "_tg_api", side_effect=err):
            closed = tasks.cmd_set(self._args(id=added["id"], state="closed"))
        self.assertEqual(closed["state"], "closed")
        self.assertEqual(closed["topic"], "")
        self.assertEqual(tasks.cmd_get(self._args(id=added["id"]))
                          .get("pending_topic_deletes", []), [])

    def test_set_state_closed_keeps_topic_and_queues_pending_when_delete_network_fails(self):
        """2026-09-14 实测 bug:网络错误(如 SSL UNEXPECTED_EOF)重试后仍失败,不该无
        条件清空 topic 让话题变成找不回来的孤儿——留着 topic 字段,且记进
        pending_topic_deletes 供下次 sync() 补删。"""
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="T3c"))
        err = tasks.TgApiError("[SSL: UNEXPECTED_EOF_WHILE_READING]", retryable=True)
        with patch.object(tasks, "_tg_api", side_effect=err) as mock_api, \
             patch.object(tasks.time, "sleep"):
            closed = tasks.cmd_set(self._args(id=added["id"], state="closed"))
        self.assertEqual(closed["state"], "closed")
        self.assertEqual(closed["topic"], 55)  # 没清
        self.assertGreater(mock_api.call_count, 1)  # 真重试了,不是打一次就放弃
        pending = tasks._with_lock(lambda d: list(d.get("pending_topic_deletes") or []))
        self.assertEqual(pending, [55])

    def test_pending_delete_flushed_by_sync_on_success(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="T3d"))
        err = tasks.TgApiError("网络错误", retryable=True)
        with patch.object(tasks, "_tg_api", side_effect=err), \
             patch.object(tasks.time, "sleep"):
            tasks.cmd_set(self._args(id=added["id"], state="closed"))
        pending_before = tasks._with_lock(lambda d: list(d.get("pending_topic_deletes") or []))
        self.assertEqual(pending_before, [55])
        with patch.object(tasks, "_live_panes", return_value=set()), \
             patch.object(tasks, "_tg_api", return_value={}) as mock_api:
            tasks.sync()
        mock_api.assert_called_once_with(
            "deleteForumTopic", chat_id="-100999", message_thread_id=55)
        pending_after = tasks._with_lock(lambda d: list(d.get("pending_topic_deletes") or []))
        self.assertEqual(pending_after, [])

    def test_flush_pending_keeps_entries_added_during_flush(self):
        tasks._add_pending_delete(55)

        def fake_delete(thread):
            tasks._add_pending_delete(77)  # 删话题期间别的进程又登记了一个
            return True
        with patch.object(tasks, "_delete_topic", side_effect=fake_delete):
            tasks._flush_pending_deletes()
        pending = tasks._with_lock(lambda d: list(d.get("pending_topic_deletes") or []))
        self.assertEqual(pending, [77])

    def test_pending_delete_stays_when_sync_still_hits_network_error(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="T3e"))
        err = tasks.TgApiError("网络错误", retryable=True)
        with patch.object(tasks, "_tg_api", side_effect=err), \
             patch.object(tasks.time, "sleep"):
            tasks.cmd_set(self._args(id=added["id"], state="closed"))
        with patch.object(tasks, "_live_panes", return_value=set()), \
             patch.object(tasks, "_tg_api", side_effect=err), \
             patch.object(tasks.time, "sleep"):
            tasks.sync()
        pending = tasks._with_lock(lambda d: list(d.get("pending_topic_deletes") or []))
        self.assertEqual(pending, [55])

    def test_sync_deletes_topic_network_failure_does_not_clear_field_queues_pending(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="A2", pane="w2M:p2"))
        err = tasks.TgApiError("网络错误", retryable=True)
        with patch.object(tasks, "_live_panes", return_value={"w2M:p9"}), \
             patch.object(tasks, "_tg_api", side_effect=err), \
             patch.object(tasks.time, "sleep"):
            result = tasks.sync()
        self.assertEqual([c["id"] for c in result["closed"]], [added["id"]])
        pending = tasks._with_lock(lambda d: list(d.get("pending_topic_deletes") or []))
        self.assertEqual(pending, [55])

    def test_set_title_calls_edit_forum_topic(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="旧标题"))
        with patch.object(tasks, "_tg_api") as mock_api:
            tasks.cmd_set(self._args(id=added["id"], title="新标题"))
        mock_api.assert_called_once_with(
            "editForumTopic", chat_id="-100999", message_thread_id=55, name=f"#{added['id']} 新标题")

    def test_set_other_fields_does_not_touch_topic_api(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="T5"))
        with patch.object(tasks, "_tg_api") as mock_api:
            tasks.cmd_set(self._args(id=added["id"], session="sess-2", pane="w1:p1"))
        mock_api.assert_not_called()
        got = tasks.cmd_get(self._args(id=added["id"]))
        self.assertEqual(got["session"], "sess-2")
        self.assertEqual(got["pane"], "w1:p1")

    def test_reused_id_gets_new_topic_not_old(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            a = tasks.cmd_add(self._args(title="A"))
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            tasks.cmd_close(self._args(id=a["id"]))
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 77}) as mock_api:
            b = tasks.cmd_add(self._args(title="B"))
        self.assertEqual(a["id"], b["id"])
        mock_api.assert_called_once_with(
            "createForumTopic", chat_id="-100999", name=f"#{b['id']} B")
        self.assertEqual(b["topic"], 77)

    def test_sync_deletes_topic_for_pane_gone_task_and_clears_field(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            added = tasks.cmd_add(self._args(title="A", pane="w2M:p1"))
        with patch.object(tasks, "_live_panes", return_value={"w2M:p9"}), \
             patch.object(tasks, "_tg_api") as mock_api:
            result = tasks.sync()
        self.assertEqual([c["id"] for c in result["closed"]], [added["id"]])
        mock_api.assert_called_once_with(
            "deleteForumTopic", chat_id="-100999", message_thread_id=55)
        self.assertEqual(tasks.cmd_get(self._args(id=added["id"]))["topic"], "")


class TestTopicImport(TasksTestCase):
    def setUp(self):
        super().setUp()
        self._imp_dir = tempfile.TemporaryDirectory()
        self._old_topics_env = os.environ.pop("TOWER_TG_TOPICS_FILE", None)

    def tearDown(self):
        if self._old_topics_env is not None:
            os.environ["TOWER_TG_TOPICS_FILE"] = self._old_topics_env
        self._imp_dir.cleanup()
        super().tearDown()

    def _write_mapping(self, mapping):
        path = os.path.join(self._imp_dir.name, "tg-topics.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(mapping, f)
        return path

    def test_import_writes_topic_for_open_task(self):
        a = tasks.cmd_add(self._args(title="A"))
        path = self._write_mapping({str(a["id"]): 18})
        result = tasks.cmd_topic_import(self._args(file=path))
        self.assertEqual(result["imported"], 1)
        self.assertEqual(tasks.cmd_get(self._args(id=a["id"]))["topic"], 18)

    def test_import_does_not_overwrite_existing_topic(self):
        os.environ["TOWER_TG_CHAT"] = "-100999"
        with patch.object(tasks, "_tg_api", return_value={"message_thread_id": 55}):
            a = tasks.cmd_add(self._args(title="A"))
        os.environ.pop("TOWER_TG_CHAT")
        path = self._write_mapping({str(a["id"]): 18})
        result = tasks.cmd_topic_import(self._args(file=path))
        self.assertEqual(result["imported"], 0)
        self.assertEqual(tasks.cmd_get(self._args(id=a["id"]))["topic"], 55)

    def test_import_skips_closed_task(self):
        a = tasks.cmd_add(self._args(title="A"))
        tasks.cmd_close(self._args(id=a["id"]))
        path = self._write_mapping({str(a["id"]): 18})
        result = tasks.cmd_topic_import(self._args(file=path))
        self.assertEqual(result["imported"], 0)

    def test_import_skips_unknown_id_and_leaves_old_file(self):
        path = self._write_mapping({"999": 18})
        result = tasks.cmd_topic_import(self._args(file=path))
        self.assertEqual(result["imported"], 0)
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"999": 18})


class TestPinRefresh(TasksTestCase):
    """cmd_add/cmd_set(转 closed) 后台触发置顶刷新命令(TOWER_PIN_CMD);setUp 默认把它设成
    空串关掉,这里按需覆盖成写标记文件的假命令,轮询等待(后台异步,不 wait)。"""

    def _wait(self, marker, timeout=3):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if os.path.exists(marker):
                return True
            time.sleep(0.05)
        return False

    def _fake_cmd(self, marker):
        return f'sh -c \'echo x >> "{marker}"\''

    def test_add_triggers_pin_refresh(self):
        marker = os.path.join(self._tmpdir.name, "pin.marker")
        os.environ["TOWER_PIN_CMD"] = self._fake_cmd(marker)
        tasks.cmd_add(self._args(title="A"))
        self.assertTrue(self._wait(marker))

    def test_close_triggers_pin_refresh(self):
        added = tasks.cmd_add(self._args(title="A"))  # TOWER_PIN_CMD 仍是 setUp 的空串,不触发
        marker = os.path.join(self._tmpdir.name, "pin.marker")
        os.environ["TOWER_PIN_CMD"] = self._fake_cmd(marker)
        tasks.cmd_close(self._args(id=added["id"]))
        self.assertTrue(self._wait(marker))

    def test_set_state_closed_triggers_pin_refresh(self):
        added = tasks.cmd_add(self._args(title="A"))
        marker = os.path.join(self._tmpdir.name, "pin.marker")
        os.environ["TOWER_PIN_CMD"] = self._fake_cmd(marker)
        tasks.cmd_set(self._args(id=added["id"], state="closed"))
        self.assertTrue(self._wait(marker))

    def test_set_other_field_does_not_trigger(self):
        added = tasks.cmd_add(self._args(title="A"))
        marker = os.path.join(self._tmpdir.name, "pin.marker")
        os.environ["TOWER_PIN_CMD"] = self._fake_cmd(marker)
        tasks.cmd_set(self._args(id=added["id"], brief="hi"))
        time.sleep(0.3)
        self.assertFalse(os.path.exists(marker))

    def test_set_state_awaiting_does_not_trigger(self):
        added = tasks.cmd_add(self._args(title="A"))
        marker = os.path.join(self._tmpdir.name, "pin.marker")
        os.environ["TOWER_PIN_CMD"] = self._fake_cmd(marker)
        tasks.cmd_set(self._args(id=added["id"], state="awaiting"))
        time.sleep(0.3)
        self.assertFalse(os.path.exists(marker))

    def test_already_closed_set_again_does_not_retrigger(self):
        added = tasks.cmd_add(self._args(title="A"))
        tasks.cmd_close(self._args(id=added["id"]))
        marker = os.path.join(self._tmpdir.name, "pin.marker")
        os.environ["TOWER_PIN_CMD"] = self._fake_cmd(marker)
        tasks.cmd_set(self._args(id=added["id"], state="closed"))
        time.sleep(0.3)
        self.assertFalse(os.path.exists(marker))

    def test_failing_pin_cmd_does_not_break_add_return_or_file(self):
        os.environ["TOWER_PIN_CMD"] = "false"  # 子进程本身会失败,后台跑不影响调用方
        task = tasks.cmd_add(self._args(title="ok"))
        self.assertEqual(task["title"], "ok")
        self.assertTrue(os.path.exists(self.tasks_file))

    def test_pin_cmd_output_and_errors_go_to_log(self):
        os.environ["TOWER_PIN_CMD"] = "echo out-line; echo err-line >&2; exit 3"
        tasks.cmd_add(self._args(title="A"))
        log = os.environ["TOWER_PIN_LOG"]
        deadline = time.time() + 3
        text = ""
        while time.time() < deadline and "err-line" not in text:
            time.sleep(0.05)
            text = open(log, encoding="utf-8").read() if os.path.exists(log) else ""
        self.assertIn("refresh pin", text)
        self.assertIn("out-line", text)
        self.assertIn("err-line", text)

    def test_popen_raising_is_caught_and_does_not_propagate(self):
        with patch.object(tasks.subprocess, "Popen", side_effect=OSError("boom")):
            task = tasks.cmd_add(self._args(title="ok2"))
        self.assertEqual(task["title"], "ok2")

    def test_empty_pin_cmd_never_pops_subprocess(self):
        os.environ["TOWER_PIN_CMD"] = ""
        with patch.object(tasks.subprocess, "Popen") as mock_popen:
            tasks.cmd_add(self._args(title="A"))
        mock_popen.assert_not_called()

    def test_concurrent_refreshes_serialize_via_lock_no_overlap(self):
        # 毛病2 复现：两次连续触发的刷新必须靠锁排队跑完，不能并发交叠——
        # 旧代码直接各自 Popen 管道命令，两条并发都看到旧 hash，各发一条置顶。
        log = os.path.join(self._tmpdir.name, "concurrency.log")
        cmd = f'sh -c \'echo start >> "{log}"; sleep 0.5; echo end >> "{log}"\''
        os.environ["TOWER_PIN_CMD"] = cmd

        added1 = tasks.cmd_add(self._args(title="A"))
        tasks.cmd_set(self._args(id=added1["id"], state="closed"))
        added2 = tasks.cmd_add(self._args(title="B"))
        tasks.cmd_set(self._args(id=added2["id"], state="closed"))

        deadline = time.time() + 5
        lines = []
        while time.time() < deadline:
            if os.path.exists(log):
                lines = [ln for ln in open(log, encoding="utf-8").read().splitlines() if ln]
                if lines.count("end") >= 4:
                    break
            time.sleep(0.05)
        self.assertEqual(lines, ["start", "end"] * 4, lines)

    def test_pin_refresh_lock_path_is_env_and_not_tasks_lock(self):
        lock_path = os.environ["TOWER_PIN_LOCK"]
        self.assertFalse(os.path.exists(lock_path))
        marker = os.path.join(self._tmpdir.name, "pin.marker")
        os.environ["TOWER_PIN_CMD"] = f'sh -c \'echo x >> "{marker}"\''
        tasks.cmd_add(self._args(title="A"))
        deadline = time.time() + 3
        while time.time() < deadline and not os.path.exists(marker):
            time.sleep(0.05)
        self.assertTrue(os.path.exists(lock_path))
        self.assertNotEqual(os.path.abspath(lock_path), os.path.abspath(self.tasks_file + ".lock"))


if __name__ == "__main__":
    unittest.main()
