"""tg_topic_route.py 的单测：route/deliver/main 全 mock subprocess，不碰真 herdr。"""
import importlib.util
import io
import json
import subprocess
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/telegram/tg_topic_route.py"

_spec = importlib.util.spec_from_file_location("tg_topic_route", SCRIPT)
router = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(router)

CHAT = -100555000111


def task(id=1, topic=18, state="running", pane="w1:pA"):
    return {"id": id, "topic": topic, "state": state, "pane": pane}


def msg(chat_id=CHAT, thread_id=18, is_topic=True, text="hi", has_media=False, message_id=None,
        media_path=None, caption=None, media_kind=None):
    m = {"chat_id": chat_id, "thread_id": thread_id, "is_topic_message": is_topic,
         "text": text, "has_media": has_media}
    if message_id is not None:
        m["message_id"] = message_id
    if media_path is not None:
        m["media_path"] = media_path
    if caption is not None:
        m["caption"] = caption
    if media_kind is not None:
        m["media_kind"] = media_kind
    return m


class TestRouteHub(unittest.TestCase):
    def test_unconfigured_chat_routes_everything_to_hub(self):
        for chat in ("", None):
            r = router.route(msg(chat_id=""), [task()], chat)
            self.assertEqual(r["action"], "hub")
            r = router.route(msg(), [task()], chat)
            self.assertEqual(r["action"], "hub")

    def test_chat_reads_config_without_default(self):
        with mock.patch.dict(router.os.environ, {"TOWER_TG_CHAT": ""}):
            self.assertEqual(router._chat(), "")
        with mock.patch.dict(router.os.environ, {"TOWER_TG_CHAT": "-100555000111"}):
            self.assertEqual(router._chat(), "-100555000111")

    def test_general_no_thread_id(self):
        r = router.route(msg(thread_id=None), [task()], CHAT)
        self.assertEqual(r["action"], "hub")

    def test_not_topic_message(self):
        r = router.route(msg(is_topic=False), [task()], CHAT)
        self.assertEqual(r["action"], "hub")

    def test_wrong_chat_is_private_or_other_group(self):
        r = router.route(msg(chat_id=999), [task()], CHAT)
        self.assertEqual(r["action"], "hub")


class TestRouteDirect(unittest.TestCase):
    def test_hits_task(self):
        r = router.route(msg(), [task()], CHAT)
        self.assertEqual(r["action"], "direct")
        self.assertEqual(r["pane"], "w1:pA")
        self.assertEqual(r["task"]["id"], 1)


class TestRouteReject(unittest.TestCase):
    def test_unknown_topic(self):
        r = router.route(msg(thread_id=999), [task()], CHAT)
        self.assertEqual(r["action"], "reject")
        self.assertEqual(r["notice"], "本话题无在跑任务")

    def test_closed_task_same_as_unknown(self):
        r = router.route(msg(), [task(state="closed")], CHAT)
        self.assertEqual(r["action"], "reject")
        self.assertEqual(r["notice"], "本话题无在跑任务")

    def test_conflicting_multiple_tasks(self):
        tasks = [task(id=1, topic=18), task(id=2, topic=18)]
        r = router.route(msg(), tasks, CHAT)
        self.assertEqual(r["action"], "reject")
        self.assertEqual(r["notice"], "本话题无在跑任务")

    def test_no_pane_treated_as_no_task(self):
        r = router.route(msg(), [task(pane=None)], CHAT)
        self.assertEqual(r["action"], "reject")

    def test_media_no_path_rejects_with_task_id(self):
        """下载失败（media_path 缺失）：reject，notice 带任务号提示重发。"""
        r = router.route(msg(text="", has_media=True), [task()], CHAT)
        self.assertEqual(r["action"], "reject")
        self.assertEqual(r["notice"], "#1 图片没收下来，请重发")

    def test_empty_text_no_media(self):
        r = router.route(msg(text="   "), [task()], CHAT)
        self.assertEqual(r["action"], "reject")


class TestRouteMediaDirect(unittest.TestCase):
    """话题收图/收文件：media_path 非空即 direct，text 按 caption + 路径拼装。"""

    def test_photo_with_caption(self):
        r = router.route(
            msg(has_media=True, media_path="/tmp/inbox/1.jpg", caption="说明文字", media_kind="photo"),
            [task()], CHAT,
        )
        self.assertEqual(r["action"], "direct")
        self.assertEqual(r["text"], "说明文字 [图片: /tmp/inbox/1.jpg]")

    def test_photo_without_caption(self):
        r = router.route(
            msg(has_media=True, media_path="/tmp/inbox/1.jpg", caption="", media_kind="photo"),
            [task()], CHAT,
        )
        self.assertEqual(r["action"], "direct")
        self.assertEqual(r["text"], "[图片: /tmp/inbox/1.jpg]")

    def test_document_with_caption(self):
        r = router.route(
            msg(has_media=True, media_path="/tmp/inbox/a.pdf", caption="发票", media_kind="document"),
            [task()], CHAT,
        )
        self.assertEqual(r["action"], "direct")
        self.assertEqual(r["text"], "发票 [文件: /tmp/inbox/a.pdf]")

    def test_document_without_caption(self):
        r = router.route(
            msg(has_media=True, media_path="/tmp/inbox/a.pdf", caption="", media_kind="document"),
            [task()], CHAT,
        )
        self.assertEqual(r["action"], "direct")
        self.assertEqual(r["text"], "[文件: /tmp/inbox/a.pdf]")

    def test_text_route_unaffected(self):
        r = router.route(msg(text="纯文本消息"), [task()], CHAT)
        self.assertEqual(r["action"], "direct")
        self.assertEqual(r["text"], "纯文本消息")


class TestRoutePaneSharing(unittest.TestCase):
    """用户补充要求：同一 pane 被两条带不同 topic 的未关任务共用时，两个话题都拒投。"""

    def test_two_tasks_same_pane_different_topics_both_reject(self):
        tasks = [task(id=1, topic=18, pane="w1:pA"), task(id=2, topic=20, pane="w1:pA")]
        r1 = router.route(msg(thread_id=18), tasks, CHAT)
        r2 = router.route(msg(thread_id=20), tasks, CHAT)
        self.assertEqual(r1["action"], "reject")
        self.assertIn("共用", r1["notice"])
        self.assertEqual(r2["action"], "reject")
        self.assertIn("共用", r2["notice"])

    def test_closed_sharer_does_not_block(self):
        tasks = [task(id=1, topic=18, pane="w1:pA"), task(id=2, topic=20, pane="w1:pA", state="closed")]
        r = router.route(msg(thread_id=18), tasks, CHAT)
        self.assertEqual(r["action"], "direct")

    def test_session_change_does_not_affect_routing(self):
        """session 字段变化不影响路由：同 pane 同 topic 仍 direct，路由只看 pane。"""
        t = task(id=1, topic=18, pane="w1:pA")
        t["session"] = "old-session"
        r1 = router.route(msg(thread_id=18), [t], CHAT)
        t["session"] = "new-session-after-restart"
        r2 = router.route(msg(thread_id=18), [t], CHAT)
        self.assertEqual(r1["action"], "direct")
        self.assertEqual(r2["action"], "direct")
        self.assertEqual(r2["pane"], "w1:pA")


class TestDeliver(unittest.TestCase):
    def test_success(self):
        with mock.patch.object(router.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 0, "", "")):
            ok, notice = router.deliver("w1:pA", 1, "查下进度")
        self.assertTrue(ok)
        self.assertIsNone(notice)

    def test_prefix_is_fixed_regardless_of_prompt_file_env(self):
        """前缀瘦身：不再拼 tg_topic_prompt.txt 内容，恒为 `[TG #<id>]`。"""
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.dict(router.os.environ, {"TOWER_TG_PROMPT_FILE": "/no/such/file.txt"}), \
             mock.patch.object(router.subprocess, "run", side_effect=fake_run):
            router.deliver("w1:pA", 1, "查下进度")
        self.assertEqual(calls[0][-1], "[TG #1] 查下进度")

    def test_agent_blocked(self):
        with mock.patch.object(router.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 1, "agent_blocked", "")):
            ok, notice = router.deliver("w1:pA", 1, "x")
        self.assertFalse(ok)
        self.assertIn("等确认", notice)

    def test_nonzero_generic_failure(self):
        with mock.patch.object(router.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 1, "", "boom")):
            ok, notice = router.deliver("w1:pA", 1, "x")
        self.assertFalse(ok)
        self.assertIn("投递失败", notice)

    def test_timeout(self):
        with mock.patch.object(router.subprocess, "run",
                                side_effect=subprocess.TimeoutExpired(cmd="herdr", timeout=5)):
            ok, notice = router.deliver("w1:pA", 1, "x")
        self.assertFalse(ok)
        self.assertIn("超时", notice)


class TestResolveAndMain(unittest.TestCase):
    def run_main(self, payload, tasks, chat=CHAT, run_side_effect=None):
        buf = io.StringIO()
        with mock.patch.object(router, "load_tasks", return_value=tasks), \
             mock.patch.dict(router.os.environ, {"TOWER_TG_CHAT": str(chat)}), \
             mock.patch.object(router.subprocess, "run",
                                side_effect=run_side_effect or (
                                    lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))), \
             mock.patch.object(router.sys, "stdin", io.StringIO(json.dumps(payload))), \
             redirect_stdout(buf):
            router.main()
        return json.loads(buf.getvalue().strip())

    def test_direct_success_reaction(self):
        out = self.run_main(msg(), [task()])
        self.assertEqual(out, {"action": "direct", "reaction": None, "notice": None})

    def test_reject_blocked(self):
        out = self.run_main(msg(), [task()],
                             run_side_effect=lambda *a, **k: subprocess.CompletedProcess([], 1, "agent_blocked", ""))
        self.assertEqual(out["action"], "reject")
        self.assertEqual(out["reaction"], "🤷")
        self.assertIn("等确认", out["notice"])

    def test_hub_passthrough(self):
        out = self.run_main(msg(is_topic=False), [task()])
        self.assertEqual(out, {"action": "hub", "reaction": None, "notice": None})

    def test_exception_in_topic_context_rejects_without_leaking_text(self):
        buf = io.StringIO()
        with mock.patch.object(router, "load_tasks", side_effect=RuntimeError("boom")), \
             mock.patch.dict(router.os.environ, {"TOWER_TG_CHAT": str(CHAT)}), \
             mock.patch.object(router.sys, "stdin", io.StringIO(json.dumps(msg(text="敏感原文")))), \
             redirect_stdout(buf):
            router.main()
        out = json.loads(buf.getvalue().strip())
        self.assertEqual(out["action"], "reject")
        self.assertNotIn("敏感原文", json.dumps(out, ensure_ascii=False))

    def test_exception_outside_topic_falls_back_to_hub(self):
        buf = io.StringIO()
        with mock.patch.object(router, "_chat", side_effect=RuntimeError("boom")), \
             mock.patch.object(router.sys, "stdin", io.StringIO(json.dumps(msg(is_topic=False)))), \
             redirect_stdout(buf):
            router.main()
        out = json.loads(buf.getvalue().strip())
        self.assertEqual(out["action"], "hub")

    def test_bad_stdin_json_falls_back_to_hub(self):
        buf = io.StringIO()
        with mock.patch.object(router.sys, "stdin", io.StringIO("not json")), redirect_stdout(buf):
            router.main()
        out = json.loads(buf.getvalue().strip())
        self.assertEqual(out["action"], "hub")


class TestInboxRecording(unittest.TestCase):
    """投递成功后把 message_id 记进 inbox 状态文件，供 push 侧引用消费。"""

    def test_records_message_id_on_successful_direct(self):
        with mock.patch.object(router.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 0, "", "")), \
             mock.patch.object(router, "inbox_append") as ia:
            router.resolve(msg(message_id=999), [task()], CHAT)
        ia.assert_called_once_with("w1:pA", 999)

    def test_no_message_id_skips_recording(self):
        with mock.patch.object(router.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 0, "", "")), \
             mock.patch.object(router, "inbox_append") as ia:
            router.resolve(msg(), [task()], CHAT)
        ia.assert_not_called()

    def test_reject_does_not_record(self):
        with mock.patch.object(router, "inbox_append") as ia:
            router.resolve(msg(thread_id=999, message_id=1), [task()], CHAT)
        ia.assert_not_called()

    def test_delivery_failure_does_not_record(self):
        with mock.patch.object(router.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 1, "", "boom")), \
             mock.patch.object(router, "inbox_append") as ia:
            router.resolve(msg(message_id=1), [task()], CHAT)
        ia.assert_not_called()


class TestResolveMediaDelivery(unittest.TestCase):
    """resolve() 端到端：图片/文件 direct 时投递给 herdr 的原文带前缀 + 路径标注。"""

    def test_photo_delivers_with_prefix_and_path(self):
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.object(router.subprocess, "run", side_effect=fake_run):
            out = router.resolve(
                msg(has_media=True, media_path="/tmp/inbox/1.jpg", caption="说明文字", media_kind="photo"),
                [task()], CHAT,
            )
        self.assertEqual(out["action"], "direct")
        self.assertEqual(calls[0][-1], "[TG #1] 说明文字 [图片: /tmp/inbox/1.jpg]")

    def test_download_failed_photo_rejects(self):
        out = router.resolve(msg(has_media=True, media_kind="photo"), [task()], CHAT)
        self.assertEqual(out["action"], "reject")
        self.assertEqual(out["reaction"], "🤷")
        self.assertEqual(out["notice"], "#1 图片没收下来，请重发")


class TestConcurrentIsolation(unittest.TestCase):
    """隔离测试：两话题各投一条，pane A 只收 A 原文，pane B 只收 B 原文，hub 零条。"""

    def test_two_topics_concurrent_no_cross_talk(self):
        tasks = [task(id=1, topic=18, pane="w1:pA"), task(id=2, topic=20, pane="w1:pB")]
        recorded = []
        lock = threading.Lock()

        def fake_run(cmd, **kw):
            with lock:
                recorded.append(tuple(cmd))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        results = {}

        def worker(name, thread_id, text):
            results[name] = router.resolve(msg(thread_id=thread_id, text=text), tasks, CHAT)

        with mock.patch.object(router.subprocess, "run", side_effect=fake_run):
            t1 = threading.Thread(target=worker, args=("a", 18, "话题18的原文"))
            t2 = threading.Thread(target=worker, args=("b", 20, "话题20的原文"))
            t1.start(); t2.start()
            t1.join(); t2.join()

        self.assertEqual(results["a"]["action"], "direct")
        self.assertEqual(results["b"]["action"], "direct")

        pane_a_calls = [c for c in recorded if "w1:pA" in c]
        pane_b_calls = [c for c in recorded if "w1:pB" in c]
        self.assertEqual(len(pane_a_calls), 1)
        self.assertEqual(len(pane_b_calls), 1)
        self.assertIn("话题18的原文", pane_a_calls[0][-1])
        self.assertNotIn("话题20的原文", pane_a_calls[0][-1])
        self.assertIn("话题20的原文", pane_b_calls[0][-1])
        self.assertNotIn("话题18的原文", pane_b_calls[0][-1])


if __name__ == "__main__":
    unittest.main()
