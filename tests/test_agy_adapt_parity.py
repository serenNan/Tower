"""Antigravity（agy）适配补齐测试：并行多工具结果、diff/todo/ask 映射、思考折叠、定时任务、忙时排队、多选题确认卡。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

from tower_app.features.web.core import step_rows as agy_parse
from tower_plugins.ai_agy import switch as mirror_model_agy
from tower_app.features.web.chat import mirror_askq, mirror_crons, mirror_notes, mirror_send
from tower_app.features.web.chat.mirror_transcript_parse import _parse
from tower_app.features.web.core import mirror_approve
import tower_app.features.web.chat.mirror_bubbles as mirror_bubbles
import tower_app.features.web.chat.mirror_send_receipts as receipts


def _step(i, source, typ, **kw):
    return {"step_index": i, "source": source, "type": typ, "status": "DONE",
            "created_at": f"2026-12-17T10:00:{i:02d}Z", **kw}


def _jsonl(rows):
    return [json.dumps(r, ensure_ascii=False) for r in rows]


class TestAgyParseAndRender(unittest.TestCase):
    def test_parallel_tool_calls_pair_individually_with_multiple_generics(self):
        rows = [
            _step(0, "USER_EXPLICIT", "USER_INPUT", content="<USER_REQUEST>\n查三个文件\n</USER_REQUEST>"),
            _step(1, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                  tool_calls=[
                      {"name": "read_file", "args": {"Path": "/tmp/a.py"}},
                      {"name": "run_command", "args": {"CommandLine": "echo hi", "toolSummary": "打印问候"}},
                      {"name": "run_command", "args": {"CommandLine": "false", "toolSummary": "失败命令"}},
                  ]),
            _step(2, "MODEL", "GENERIC", content="Created At: t\nCompleted At: t\nline-a"),
            _step(3, "MODEL", "GENERIC", content="Created At: t\nCompleted At: t\nhi"),
            _step(4, "MODEL", "GENERIC", status="ERROR", content="Created At: t\nCompleted At: t\nboom"),
        ]
        msgs = _parse(_jsonl(rows))
        tools = [t for m in msgs if m[0] == "tools" for t in m[1]]
        self.assertEqual([t["name"] for t in tools], ["Read", "Bash", "Bash"])
        self.assertEqual(tools[0]["status"], "ok")
        self.assertEqual(tools[1]["status"], "ok")
        self.assertEqual(tools[1]["desc"], "打印问候")
        self.assertEqual(tools[1]["out"]["head"], ["hi"])
        self.assertEqual(tools[2]["status"], "err")
        self.assertEqual(tools[2]["out"]["head"], ["boom"])

    def test_edit_write_diff_and_update_steps_todo(self):
        rows = [
            _step(0, "USER_EXPLICIT", "USER_INPUT", content="<USER_REQUEST>\n改代码\n</USER_REQUEST>"),
            _step(1, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                  tool_calls=[
                      {"name": "edit_file", "args": {"Path": "/tmp/demo.py", "Target": "a = 1", "Replacement": "a = 2"}},
                      {"name": "write_file", "args": {"Path": "/tmp/new.py", "Content": "x = 1\ny = 2\n"}},
                      {"name": "update_steps", "args": {"steps": [
                          {"title": "读代码", "status": "done"},
                          {"title": "写测试", "status": "in_progress"},
                      ]}},
                  ]),
            _step(2, "MODEL", "GENERIC", content="Created At: t\nok"),
            _step(3, "MODEL", "GENERIC", content="Created At: t\nok"),
            _step(4, "MODEL", "GENERIC", content="Created At: t\nok"),
        ]
        msgs = _parse(_jsonl(rows))
        tools = [t for m in msgs if m[0] == "tools" for t in m[1]]
        self.assertIsNotNone(tools[0].get("diff"))
        self.assertEqual(tools[0]["diff"]["add"], 1)
        self.assertEqual(tools[0]["diff"]["del"], 1)
        self.assertIsNotNone(tools[1].get("diff"))
        self.assertEqual(tools[1]["diff"]["add"], 2)
        self.assertEqual(tools[2]["kind"], "todo")
        self.assertEqual(msgs.ov["todo"]["done"], 1)
        self.assertEqual(msgs.ov["todo"]["total"], 2)
        self.assertEqual(msgs.ov["todo"]["cur"], "写测试")

    def test_thinking_rendered_as_collapsed_toggle_and_not_ai_text(self):
        rows = [
            _step(0, "USER_EXPLICIT", "USER_INPUT", content="<USER_REQUEST>\n分析一下\n</USER_REQUEST>"),
            _step(1, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                  thinking="先检查接口契约\n再核对边界条件", content="结论：可以直接改。"),
        ]
        msgs = _parse(_jsonl(rows))
        thinks = [m for m in msgs if m[0] == "think"]
        self.assertEqual(len(thinks), 1)
        self.assertIn("先检查接口契约", thinks[0][2])
        bid, html = mirror_bubbles._bubble("think", thinks[0][1], thinks[0][2], thinks[0][3])
        self.assertIn('class="thkc"', html)
        self.assertIn(f'data-k="thk:{bid}"', html)
        self.assertIn("data-tog", html)
        self.assertIn("先检查接口契约", html)
        self.assertNotIn("thkc open", html)
        self.assertNotIn("thkn", html)

    def test_multi_step_thinking_folds_per_turn_with_stable_id(self):
        from tower_app.features.web.chat import mirror_feed_delta
        rows = [
            _step(0, "USER_EXPLICIT", "USER_INPUT", content="<USER_REQUEST>\n排查根因\n</USER_REQUEST>"),
            _step(1, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                  thinking="第一步先查目录",
                  tool_calls=[{"name": "read_file", "args": {"Path": "/tmp/a.py"}}]),
            _step(2, "MODEL", "GENERIC", content="Created At: t\nCompleted At: t\nok"),
            _step(3, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                  thinking="第二步再看配置",
                  tool_calls=[{"name": "run_command", "args": {"CommandLine": "echo 1", "toolSummary": "检查"}}]),
            _step(4, "MODEL", "GENERIC", content="Created At: t\nCompleted At: t\n1"),
            _step(5, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                  thinking="第三步整理结论", content="最终答复。"),
            _step(6, "USER_EXPLICIT", "USER_INPUT", content="<USER_REQUEST>\n第二轮问题\n</USER_REQUEST>"),
            _step(7, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                  thinking="新一轮思考A",
                  tool_calls=[{"name": "read_file", "args": {"Path": "/tmp/b.py"}}]),
            _step(8, "MODEL", "GENERIC", content="Created At: t\nCompleted At: t\nok"),
            _step(9, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                  thinking="新一轮思考B", content="第二轮答复。"),
        ]
        pane = {"id": "w1:p9", "agent": "agy", "sid": "s9", "status": "空闲"}
        # 增量流式前缀 vs 完整轮：首条思考气泡 id 稳定，data-v 随新段更新
        early = mirror_feed_delta.messages(mirror_bubbles._bubbles(_parse(_jsonl(rows[:2])), pane))
        full = mirror_feed_delta.messages(mirror_bubbles._bubbles(_parse(_jsonl(rows)), pane))
        early_thk = [m for m in early if 'class="b thk"' in m["html"]]
        full_thk = [m for m in full if 'class="b thk"' in m["html"]]
        self.assertEqual(len(early_thk), 1)
        self.assertEqual(len(full_thk), 2)
        self.assertEqual(early_thk[0]["id"], full_thk[0]["id"])
        self.assertNotEqual(early_thk[0]["v"], full_thk[0]["v"])
        # 第一轮 3 段收拢成 1 条，含计数徽标、末段摘要、3 步正文
        h1 = full_thk[0]["html"]
        self.assertIn("3 段", h1)
        self.assertIn("第 1 步", h1)
        self.assertIn("第 2 步", h1)
        self.assertIn("第 3 步", h1)
        self.assertIn("第一步先查目录", h1)
        self.assertIn("第二步再看配置", h1)
        self.assertIn("第三步整理结论", h1)
        # 第二轮 2 段收拢成第 2 条
        self.assertIn("2 段", full_thk[1]["html"])

    def test_claude_ordinary_thinking_still_hidden(self):
        claude_rows = [
            {"type": "user", "uuid": "u1", "timestamp": "2026-12-17T10:00:00Z",
             "message": {"role": "user", "content": "hi"}},
            {"type": "assistant", "uuid": "a1", "timestamp": "2026-12-17T10:00:01Z",
             "message": {"role": "assistant", "content": [
                 {"type": "thinking", "thinking": "internal claude thought"},
                 {"type": "text", "text": "hello"},
             ]}},
        ]
        msgs = _parse(_jsonl(claude_rows))
        self.assertEqual([m for m in msgs if m[0] == "think"], [])
        self.assertEqual([m[2] for m in msgs if m[0] == "ai"], ["hello"])


class TestAgyCrons(unittest.TestCase):
    def test_schedule_cron_timer_and_manage_task_kill(self):
        rows = [
            _step(1, "MODEL", "PLANNER_RESPONSE", created_at="2026-12-17T10:00:00Z",
                  tool_calls=[
                      {"name": "schedule", "args": {"CronExpression": "0 9 * * 1-5", "Prompt": "写日报：汇总今日进展"}},
                      {"name": "schedule", "args": {"DurationSeconds": 300, "Prompt": "检查审核结果"}},
                      {"name": "schedule", "args": {"CronExpression": "*/5 * * * *", "Prompt": "要取消的巡检"}},
                  ]),
            _step(2, "MODEL", "GENERIC", status="RUNNING", created_at="2026-12-17T10:00:01Z",
                  content="Created At: t\nTool is running as a background task with task id: sid/task-2\n"),
            _step(3, "MODEL", "GENERIC", status="RUNNING", created_at="2026-12-17T10:00:02Z",
                  content="Created At: t\nTool is running as a background task with task id: sid/task-3\n"),
            _step(4, "MODEL", "GENERIC", status="RUNNING", created_at="2026-12-17T10:00:03Z",
                  content="Created At: t\nTool is running as a background task with task id: sid/task-4\n"),
            _step(5, "MODEL", "PLANNER_RESPONSE", created_at="2026-12-17T10:01:00Z",
                  tool_calls=[{"name": "manage_task", "args": {"Action": "kill", "TaskId": "sid/task-4"}}]),
            _step(6, "MODEL", "GENERIC", status="DONE", created_at="2026-12-17T10:01:01Z", content="Created At: t\nKilled"),
        ]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
            f.write("\n".join(_jsonl(rows)) + "\n")
            path = f.name
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))
        # 10:02 时：周期任务和 300s 定时器都在，已 kill 的不在
        now_active = 1797501720  # 2026-12-17T10:02:00Z
        got = mirror_crons.collect(path, now=now_active)
        self.assertEqual([c["id"] for c in got], ["sid/task-2", "sid/task-3"])
        self.assertEqual(got[0]["schedule"], "工作日 09:00")
        self.assertEqual(got[0]["title"], "写日报")
        self.assertTrue(got[0]["recurring"])
        self.assertFalse(got[1]["recurring"])
        # 10:10 时：300s 定时器过期消失，周期任务仍在
        got_later = mirror_crons.collect(path, now=now_active + 480)
        self.assertEqual([c["id"] for c in got_later], ["sid/task-2"])


class TestAgyBusyQueueAndAskq(unittest.TestCase):
    BUSY_SCREEN = (
        "● Running command...\n"
        "──────────────────────────────\n"
        "> 下一句排队消息\n"
        "──────────────────────────────\n"
        "esc to cancel   auto · Gemini 4 Neon · medium\n"
    )
    IDLE_SCREEN = (
        "──────────────────────────────\n"
        "> \n"
        "──────────────────────────────\n"
        "? for shortcuts   auto · Gemini 4 Neon · medium\n"
    )

    def test_agy_busy_detection(self):
        self.assertTrue(mirror_model_agy.busy(self.BUSY_SCREEN))
        self.assertFalse(mirror_model_agy.busy(self.IDLE_SCREEN))

    def test_agy_send_busy_queued_returns_202(self):
        pane = {"id": "w1:p1", "agent": "agy", "status": "在跑", "sid": "s1"}
        screens = [self.IDLE_SCREEN, self.BUSY_SCREEN]
        with mock.patch("tower_app.features.web.chat.mirror_send._box_screen", return_value=("", self.IDLE_SCREEN)), \
             mock.patch("tower_app.features.web.chat.mirror_send._send", return_value=(202, "已发送")), \
             mock.patch("tower_app.features.web.chat.mirror_send._confirm_submitted", return_value=("ours", "下一句排队消息", True)):
            code, _ = mirror_send.send(pane, "下一句排队消息")
        self.assertEqual(code, 202)

    def test_agy_receipt_diagnose_marks_queued_when_busy(self):
        pane = {"id": "w1:p2", "agent": "agy", "status": "在跑", "sid": "s2"}
        receipts.clear()
        api = mock.Mock()
        api.transcript_path.return_value = None
        api.send.return_value = (202, "已发送")
        with mock.patch("tower_app.features.web.chat.mirror_send_receipts.pb._herdr", return_value=self.BUSY_SCREEN):
            code, _, _ = receipts.dispatch(api, pane, "下一句排队消息", "rid-agy-000001", receipts.identity(pane))
            self.assertEqual(code, 202)
            receipts._records["rid-agy-000001"]["at"] -= receipts.TIMEOUT + 1
            rows = receipts.snapshot(pane, diagnose=True)
        self.assertEqual(rows[0]["diagnostic"], "queued")

    def test_agy_ask_question_pending_and_waiting_ask(self):
        rows = [
            _step(0, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                  tool_calls=[{"name": "ask_question", "args": {"questions": [{
                      "question": "选哪种方案？",
                      "options": ["方案A（建议）", "方案B"],
                      "is_multi_select": True,
                  }]}}]),
        ]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
            f.write("\n".join(_jsonl(rows)) + "\n")
            path = f.name
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))
        pane = {"id": "w1:p3", "agent": "agy", "sid": "s3"}
        with mock.patch("tower_app.features.web.chat.mirror_askq.tr.transcript_path", return_value=path):
            qs = mirror_askq.pending(pane)
        self.assertIsNotNone(qs)
        self.assertEqual(qs[0]["question"], "选哪种方案？")
        self.assertTrue(qs[0]["multiSelect"])
        self.assertEqual([o["label"] for o in qs[0]["options"]], ["方案A（建议）", "方案B"])

        screen = "选哪种方案？\n1. [ ] 方案A（建议）\n2. [ ] 方案B\nEnter to select · Esc to cancel\n"
        with mock.patch("tower_app.features.web.core.mirror_approve.askq.pending", return_value=qs), \
             mock.patch("tower_app.features.web.core.mirror_approve.read_screen", return_value=screen):
            self.assertTrue(mirror_approve.waiting_ask(pane))

    def test_agy_follow_reconciles_merged_user_attach_and_peer_messages(self):
        import time
        from datetime import datetime, timezone
        pane = {"id": "w1:p9", "agent": "agy", "status": "在跑", "sid": "s9"}
        with tempfile.TemporaryDirectory() as td:
            tr_path = os.path.join(td, "transcript_full.jsonl")
            rc_path = os.path.join(td, "send-receipts.json")
            # 发送前的旧消息，不能被后续发送误认领
            now = time.time()
            old_ts = datetime.fromtimestamp(now - 30, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            new_ts = datetime.fromtimestamp(now + 1, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            with open(tr_path, "w", encoding="utf-8") as f:
                f.write(json.dumps(_step(0, "USER_EXPLICIT", "USER_INPUT", created_at=old_ts,
                                         content="<USER_REQUEST>\n旧的同名消息\n</USER_REQUEST>"), ensure_ascii=False) + "\n")
            with mock.patch.dict(os.environ, {"TOWER_SEND_RECEIPTS": rc_path}):
                receipts.clear()
                api = mock.Mock()
                api.transcript_path.return_value = tr_path
                api._messages.return_value = []
                api.send.return_value = (202, "已发送")
                ident = receipts.identity(pane)
                # 连发两句（第一句带图，第二句被拼到附件路径之后），外加一句被拼在同伴消息之后的、以及一句多行消息
                receipts.dispatch(api, pane, "先查额度慢的问题\n\n[附 1 个文件]\n/tmp/a.png", "rid-agy-merge-001", ident)
                receipts.dispatch(api, pane, "顺便改名叫Gemini整体完善", "rid-agy-merge-002", ident)
                receipts.dispatch(api, pane, "测试没问题就直接合并", "rid-agy-merge-003", ident)
                receipts.dispatch(api, pane, "第一行需求\n第二行补充", "rid-agy-merge-004", ident)
                receipts.dispatch(api, pane, "旧的同名消息", "rid-agy-merge-005", ident)
                # AGY 把它们拼成 2 条 USER_INPUT 落盘（不包含「旧的同名消息」）
                merged1 = (
                    "<USER_REQUEST>\n先查额度慢的问题\n\n[附 1 个文件]\n/tmp/a.png\n"
                    "顺便改名叫Gemini整体完善\n</USER_REQUEST>\n"
                    "<ADDITIONAL_METADATA>meta</ADDITIONAL_METADATA>"
                )
                merged2 = (
                    "<USER_REQUEST>\n来自 #O 排查（w3J:p3KK）：\n已核查完毕\n"
                    "测试没问题就直接合并\n第一行需求\n第二行补充\n</USER_REQUEST>"
                )
                with open(tr_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(_step(1, "USER_EXPLICIT", "USER_INPUT", created_at=new_ts, content=merged1), ensure_ascii=False) + "\n")
                    f.write(json.dumps(_step(2, "USER_EXPLICIT", "USER_INPUT", created_at=new_ts, content=merged2), ensure_ascii=False) + "\n")
                receipts.follow(api, pane)
                snap = {r["id"]: r for r in receipts.snapshot(pane)}
                # merged 命中立即变 read（不等 20s）；exact 的第一句在 20s 后也会变 read
                self.assertEqual(snap["rid-agy-merge-002"]["diagnostic"], "read")
                self.assertEqual(snap["rid-agy-merge-003"]["diagnostic"], "read")
                self.assertEqual(snap["rid-agy-merge-004"]["diagnostic"], "read")
                # 发送前的旧消息不会被误认领
                self.assertEqual(snap["rid-agy-merge-005"]["diagnostic"], "queued")
                # 同文发两次：同一条 USER_INPUT 不能被两条同文重复核销
                receipts.dispatch(api, pane, "重复内容", "rid-agy-dup-0001", ident)
                receipts.dispatch(api, pane, "重复内容", "rid-agy-dup-0002", ident)
                with open(tr_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(_step(3, "USER_EXPLICIT", "USER_INPUT", created_at=new_ts,
                                             content="<USER_REQUEST>\n前缀\n重复内容\n</USER_REQUEST>"), ensure_ascii=False) + "\n")
                receipts.follow(api, pane)
                snap2 = {r["id"]: r for r in receipts.snapshot(pane)}
                read_dups = [k for k in ("rid-agy-dup-0001", "rid-agy-dup-0002") if snap2[k]["diagnostic"] == "read"]
                self.assertEqual(len(read_dups), 1)

    def test_agy_pure_image_not_falsely_cleared_by_text_attachment_message(self):
        import time
        from datetime import datetime, timezone
        pane = {"id": "w1:p10", "agent": "agy", "status": "在跑", "sid": "s10"}
        with tempfile.TemporaryDirectory() as td:
            tr_path = os.path.join(td, "transcript_full.jsonl")
            rc_path = os.path.join(td, "send-receipts.json")
            open(tr_path, "w", encoding="utf-8").close()
            with mock.patch.dict(os.environ, {"TOWER_SEND_RECEIPTS": rc_path}):
                receipts.clear()
                api = mock.Mock()
                api.transcript_path.return_value = tr_path
                api._messages.return_value = []
                api.send.return_value = (202, "已发送")
                ident = receipts.identity(pane)
                receipts.dispatch(api, pane, "图文消息A\n\n[附 1 个文件]\n/tmp/a.png", "rid-agy-img-0001", ident)
                receipts.dispatch(api, pane, "[附 1 个文件]\n/tmp/b.png", "rid-agy-img-0002", ident)
                # 仅图文消息 A 落盘，纯图 B 未送达
                now = time.time()
                ts_a = datetime.fromtimestamp(now + 1, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                with open(tr_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(_step(1, "USER_EXPLICIT", "USER_INPUT", created_at=ts_a,
                                             content="<USER_REQUEST>\n图文消息A\n\n[附 1 个文件]\n/tmp/a.png\n</USER_REQUEST>"), ensure_ascii=False) + "\n")
                receipts.follow(api, pane)
                snap = {r["id"]: r for r in receipts.snapshot(pane)}
                self.assertEqual(snap["rid-agy-img-0002"]["diagnostic"], "queued")
                # 纯图 B 真正落盘且过 AFTER 保护期后才核销
                with open(tr_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(_step(2, "USER_EXPLICIT", "USER_INPUT", created_at=ts_a,
                                             content="<USER_REQUEST>\n[附 1 个文件]\n/tmp/b.png\n</USER_REQUEST>"), ensure_ascii=False) + "\n")
                receipts._records["rid-agy-img-0002"]["at"] -= 25
                receipts.follow(api, pane)
                snap2 = {r["id"]: r for r in receipts.snapshot(pane)}
                self.assertEqual(snap2["rid-agy-img-0002"]["diagnostic"], "read")


if __name__ == "__main__":
    unittest.main()
