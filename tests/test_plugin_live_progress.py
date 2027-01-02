"""live_progress 插件与核心小模型设置：开关、MCP 关停提示、无配置问 AI 接入、独立于 task_list。"""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from feature_file import FeatureFile  # noqa: E402

from tower_app.features.web.chat import mirror_tools  # noqa: E402
from tower_app.features.web.core import mirror_plugins as plugins, small_model  # noqa: E402
from tower_plugins.live_progress import draft_kick, draft_run, draft_writer, todo_mcp, todo_writer_mode  # noqa: E402


class SmallModelCoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.tmp / "small-model.json"
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_SMALL_MODEL_FILE": str(self.file),
            "TOWER_SMALL_MODEL_URL": "",
            "TOWER_SMALL_MODEL_MODEL": "",
            "TOWER_SMALL_MODEL_KEY": "",
            "TOWER_TODO_DS_URL": "",
            "TOWER_TODO_DS_MODEL": "",
            "TOWER_TODO_DS_KEY": "",
        }))

    def test_save_load_and_mask_key(self):
        self.assertEqual(small_model.public(), {"url": "", "model": "", "has_key": False})
        code, body = small_model.post({"url": "http://127.0.0.1:9999/v1/chat/completions", "model": "mini-1", "key": "secret-123"})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"url": "http://127.0.0.1:9999/v1/chat/completions", "model": "mini-1", "has_key": True})
        self.assertNotIn("secret-123", body)
        self.assertEqual(small_model.load()["key"], "secret-123")
        # 保存地址/模型不传 key 时保留原钥匙；传空串清空钥匙
        small_model.post({"url": "http://127.0.0.1:9999/v1/chat/completions", "model": "mini-2"})
        self.assertEqual(small_model.load()["key"], "secret-123")
        small_model.post({"url": "http://127.0.0.1:9999/v1/chat/completions", "model": "mini-2", "key": ""})
        self.assertEqual(small_model.load()["key"], "")

    def test_falls_back_to_ai_cheap_model_and_never_guesses(self):
        # 接入插件没给 cheap_model：返回 None，call 抛错不发网络请求
        with mock.patch.object(small_model.ai, "can", return_value=False), \
                mock.patch.object(small_model.ai, "fact", return_value=None), \
                mock.patch.object(small_model.urllib.request, "urlopen", side_effect=AssertionError("不应发请求")):
            self.assertIsNone(small_model.resolve(agent="demo_ai"))
            with self.assertRaises(RuntimeError):
                small_model.call([{"role": "user", "content": "hi"}], agent="demo_ai")

        # 接入插件给了 cheap_model：使用它
        fake_cfg = {"url": "http://127.0.0.1:8888/v1/chat/completions", "model": "cheap-x", "key": "k1"}
        with mock.patch.object(small_model.ai, "can", return_value=True), \
                mock.patch.object(small_model.ai, "call", return_value=fake_cfg):
            self.assertEqual(small_model.resolve(agent="demo_ai"), fake_cfg)


class LiveProgressPluginTest(FeatureFile):
    def test_manifest_and_off_state(self):
        one = next(p for p in plugins.ALL if p.id == "live_progress")
        self.assertEqual((one.name, one.category, one.icon), ("实时进度", "tasks", "activity"))
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TODOS_DIR": str(tmp), "TOWER_TODO_WRITER": "ds"}))
        self.set('{"live_progress": false}')
        self.assertIsNone(plugins.ask("progress.card", "s1", None, default=None, safe=True))
        self.assertFalse(draft_kick.kick("s1", str(tmp / "t.jsonl")))
        self.assertEqual(draft_run.run("s1", str(tmp / "t.jsonl")), "disabled")
        server = todo_mcp.create_server(lambda: "s1")
        out_w = asyncio.run(server.call_tool("todo_write", {"todos": [{"content": "a", "status": "pending"}]}))
        self.assertIn("没打开", (out_w[0] if isinstance(out_w, tuple) else out_w)[0].text)
        out_r = asyncio.run(server.call_tool("todo_read", {}))
        data = json.loads((out_r[0] if isinstance(out_r, tuple) else out_r)[0].text)
        self.assertTrue(data.get("disabled"))
        self.assertIn("没打开", data.get("message", ""))

    def test_works_independently_when_task_list_is_off(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TODOS_DIR": str(tmp), "TOWER_TODO_WRITER": "self"}))
        self.set('{"task_list": false}')
        server = todo_mcp.create_server(lambda: "s-only")
        out = asyncio.run(server.call_tool("todo_write", {"todos": [{"content": "独立步骤", "status": "in_progress"}]}))
        self.assertEqual((out[0] if isinstance(out, tuple) else out)[0].text, "ok 0/1")
        card = plugins.ask("progress.card", "s-only", None, default=None, safe=True)
        self.assertEqual(card["todo"]["total"], 1)

    def test_draft_writer_keeps_default_url_model_with_agent(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_SMALL_MODEL_FILE": str(tmp / "small-model.json"),
            "TOWER_SMALL_MODEL_URL": "",
            "TOWER_SMALL_MODEL_MODEL": "",
            "TOWER_SMALL_MODEL_KEY": "",
            "TOWER_TODO_DS_URL": "",
            "TOWER_TODO_DS_MODEL": "",
            "TOWER_TODO_DS_KEY": "",
            "TOWER_TODO_WRITER": "ds",
        }))
        seen = {}
        class _Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps({"choices": [{"message": {"content": '{"todos":[]}'}}], "usage": {}}).encode()
        def fake_open(req, timeout=None):
            seen["url"] = req.full_url
            seen["body"] = json.loads(req.data.decode())
            return _Resp()
        with mock.patch.object(small_model.ai, "can", return_value=False), \
                mock.patch.object(small_model.ai, "fact", return_value=None), \
                mock.patch.object(small_model.urllib.request, "urlopen", side_effect=fake_open):
            text, _, _ = draft_writer.call([{"role": "user", "content": "hi"}], agent="codex")
        self.assertEqual(text, '{"todos":[]}')
        self.assertEqual(seen["url"], todo_writer_mode.DEFAULT_URL)
        self.assertEqual(seen["body"]["model"], todo_writer_mode.DEFAULT_MODEL)

    def test_todo_nudge_follows_live_progress_not_todo(self):
        import importlib.util, io
        script = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts/todo_nudge.py"
        spec = importlib.util.spec_from_file_location("shim_todo_nudge", script)
        shim = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shim)
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TODO_NUDGE_DIR": str(tmp), "TOWER_TODO_WRITER": "self"}))
        # 关实时进度、开待办：不提醒
        self.set('{"live_progress": false}')
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            for _ in range(4):
                self.assertEqual(shim.main(["--host", "text", "--event", "tool", "--session", "s-off-lp", "--tool", "Read"]), 0)
        self.assertEqual(out.getvalue(), "")
        # 关待办、开实时进度（self 模式）：第 3 次工具调用正常提醒
        self.set('{"todo": false}')
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            for _ in range(3):
                self.assertEqual(shim.main(["--host", "text", "--event", "tool", "--session", "s-off-todo", "--tool", "Read"]), 0)
        self.assertIn("todo_write", out.getvalue())

    def test_chat_todowrite_and_update_plan_work_when_live_progress_off(self):
        self.set('{"live_progress": false}')
        got = mirror_tools._todos([{"content": "第一步", "status": "completed"}, {"step": "第二步", "status": "in_progress"}])
        self.assertEqual(got, [{"s": "completed", "c": "第一步"}, {"s": "in_progress", "c": "第二步"}])
        objs = [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "TodoWrite", "input": {"todos": [{"content": "写测试", "status": "completed"}]}}
            ]}},
            {"type": "response_item", "payload": {"type": "function_call", "call_id": "c1", "name": "update_plan",
                                                  "arguments": json.dumps({"plan": [{"step": "修问题", "status": "in_progress"}]})}},
        ]
        acc = mirror_tools.Acc(objs)
        calls = acc.take(objs[0]) + acc.take(objs[1])
        self.assertEqual(calls[0]["todos"], [{"s": "completed", "c": "写测试"}])
        self.assertEqual(calls[1]["todos"], [{"s": "in_progress", "c": "修问题"}])
        self.assertEqual(acc.overview()["todo"]["total"], 1)

    def test_draft_run_does_not_send_task_titles(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TODOS_DIR": str(tmp), "TOWER_TODO_WRITER": "ds"}))
        self.set("{}")
        tp = tmp / "t.jsonl"
        tp.write_text("\n".join([
            json.dumps({"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": "修个按钮样式"}}),
            json.dumps({"type": "assistant", "timestamp": "2026-01-01T00:00:05Z", "message": {"content": [{"type": "text", "text": "已调整好按钮颜色和间距，验证通过"}]}}),
        ]) + "\n", encoding="utf-8")
        sent = []
        def fake_caller(msgs, **kw):
            sent.append(msgs)
            return json.dumps({"todos": [{"content": "修按钮样式", "status": "completed"}], "status": "已完成", "next": ""}), {}, 0.1
        with mock.patch.object(plugins, "ask", return_value={"goals": [{"title": "绝密内部任务标题XYZ"}]}):
            res = draft_run.run("s-no-title", str(tp), caller=fake_caller)
        self.assertEqual(res, "ok")
        self.assertEqual(len(sent), 1)
        user_msg = sent[0][1]["content"]
        self.assertNotIn("绝密内部任务标题XYZ", user_msg)
        self.assertNotIn("任务面板里的大事清单", user_msg)


if __name__ == "__main__":
    unittest.main()
