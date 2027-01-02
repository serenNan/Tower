"""任意会话 @ 机器人：名单排序与排除自己、直达投递信封、休眠唤醒标记、拒绝未启动/自己、前端语法与防冲突守卫。"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_sessions  # noqa: F401
from tower_app.features.web.core import mirror_preview
from tower_app.plugin_api import Request
from tower_plugins.bots import launch, mention, sidebar, web


def _fake_snap():
    return {
        "bots": [
            {"id": "b-off", "name": "发布助手", "state": "offline", "state_label": "未启动", "role": "发布", "pane": "", "hub": "work", "tone": "p", "boss": False, "self_run": ""},
            {"id": "b-slp", "name": "设计评审", "state": "sleeping", "state_label": "休眠中", "role": "评审", "pane": "w1:p3", "hub": "work", "tone": "o", "boss": False, "self_run": ""},
            {"id": "b-on", "name": "日报助手", "state": "online", "state_label": "在线待命", "role": "日报", "pane": "w1:p1", "hub": "personal", "tone": "b", "boss": False, "self_run": ""},
            {"id": "b-run", "name": "代码审查官", "state": "running", "state_label": "运行中", "role": "审查", "pane": "w1:p2", "hub": "work", "tone": "g", "boss": False, "self_run": ""},
        ],
        "live": {
            "w1:p1": ["日报助手", "online"],
            "w1:p2": ["代码审查官", "running"],
            "w1:p3": ["设计评审", "sleeping"],
            "w1:p9": ["#G 订单导出", "online"],
        },
        "tasks": [
            {"id": "w1:p9", "name": "#G 订单导出", "hub": "personal", "urgent": False, "waiting": False,
             "state": "online", "state_label": "在线待命", "wait_text": "", "summary": "",
             "group": "", "note": "", "plan": "", "mins": 0, "mt": 100, "key": "k9", "can_send": True},
        ],
    }


class BotsMentionTest(unittest.TestCase):
    def test_mentions_returns_sorted_bots_for_normal_and_bot_sessions(self):
        with mock.patch.object(mention.snapshot, "snapshot", return_value=_fake_snap()):
            normal = mention.mentions_for("w1:p9")
            self.assertFalse(normal["enabled"])
            self.assertEqual(normal["tasks"], [])
            self.assertEqual([b["name"] for b in normal["bots"]], ["日报助手", "代码审查官", "设计评审", "发布助手"])
            self.assertEqual([b["can_call"] for b in normal["bots"]], [True, True, True, False])

            as_bot = mention.mentions_for("w1:p1")
            self.assertTrue(as_bot["enabled"])
            self.assertEqual([b["name"] for b in as_bot["bots"]], ["代码审查官", "设计评审", "发布助手"])
            self.assertEqual(len(as_bot["tasks"]), 1)

    def test_call_bot_delivers_envelope_and_marks_wake(self):
        sent = []

        def fake_send(pane, text):
            sent.append((pane, text))
            return 202, "ok"

        with (mock.patch.object(mention.snapshot, "snapshot", return_value=_fake_snap()),
              mock.patch.object(mention.snapshot.sessions, "send", side_effect=fake_send),
              mock.patch.object(mention.snapshot, "invalidate_cache") as inv,
              mock.patch.object(mention.store, "log_event") as log_ev):
            r1 = mention.call_bot("w1:p9", "b-on", "帮我记进今天日报")
            self.assertTrue(r1["ok"])
            self.assertFalse(r1["woke"])
            self.assertEqual(sent[0][0], "w1:p1")
            self.assertIn("来自 #G 订单导出（w1:p9）：\n帮我记进今天日报", sent[0][1])
            self.assertIn("msg.py say w1:p9", sent[0][1])

            r2 = mention.call_bot("w1:p9", "b-slp", "看下表格排版")
            self.assertTrue(r2["ok"])
            self.assertTrue(r2["woke"])
            self.assertEqual(sent[1][0], "w1:p3")
            self.assertEqual(inv.call_count, 2)
            self.assertEqual(log_ev.call_count, 2)

    def test_call_bot_refuses_offline_self_and_bad_input(self):
        with mock.patch.object(mention.snapshot, "snapshot", return_value=_fake_snap()):
            with self.assertRaises(ValueError):
                mention.call_bot("w1:p9", "b-on", "   ")
            with self.assertRaises(launch.Refused) as ctx_self:
                mention.call_bot("w1:p1", "b-on", "自言自语")
            self.assertEqual(ctx_self.exception.status, 400)
            with self.assertRaises(launch.Refused) as ctx_off:
                mention.call_bot("w1:p9", "b-off", "帮我发布")
            self.assertEqual(ctx_off.exception.status, 409)
            with self.assertRaises(launch.Refused) as ctx_404:
                mention.call_bot("w1:p9", "no-such", "hello")
            self.assertEqual(ctx_404.exception.status, 404)
            # 非法 sender_pane（含换行/空格/分号）防日志与信封注入
            for bad_pane in ("w1:p9\nfake", "w1:p9;rm -rf", "w1:p9 extra"):
                with self.assertRaises(ValueError):
                    mention.call_bot(bad_pane, "b-on", "hi")
            # 贴近 4000 字时加上信封会超过 MAX_SAY，应提前拦下
            with self.assertRaises(ValueError):
                mention.call_bot("w1:p9", "b-on", "a" * 3960)
        with mock.patch.object(mention.snapshot, "snapshot", return_value=None):
            with self.assertRaises(launch.Refused) as ctx_503:
                mention.call_bot("w1:p9", "b-on", "hi")
            self.assertEqual(ctx_503.exception.status, 503)
        with (mock.patch.object(mention.snapshot, "snapshot", return_value=_fake_snap()),
              mock.patch.object(mention.snapshot.sessions, "send", return_value=(409, "对方正卡在确认框")),
              mock.patch.object(mention.store, "log_event")):
            with self.assertRaises(launch.Refused) as ctx_send:
                mention.call_bot("w1:p9", "b-on", "hi")
            self.assertEqual(ctx_send.exception.status, 409)

    def test_preview_blocks_bot_call_endpoint(self):
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"}):
            self.assertFalse(mirror_preview.post_allowed("/bots/call"))

    def test_web_call_route_returns_json(self):
        req = Request("POST", "/bots/call", {}, {"pane": "w1:p9", "bot_id": "b-on", "text": "hello"}, False)
        with mock.patch.object(mention, "call_bot", return_value={"ok": True, "bot": "日报助手", "pane": "w1:p1", "woke": False}):
            rep = web.call(req)
        self.assertEqual(rep.status, 200)
        self.assertTrue(json.loads(rep.body)["ok"])

    def test_frontend_syntax_and_conflict_guards(self):
        css = sidebar.chat_css()
        js = sidebar.chat_js()
        self.assertIn("margin:4px var(--col) 4px", css)
        self.assertIn("[@＠]", js)
        self.assertIn("/^[/、]/", js)
        self.assertIn('fetch("/bots/call"', js)
        self.assertIn("e.preventDefault();e.stopImmediatePropagation();\n    if(busy)return;", js)
        node = shutil.which("node")
        if node:
            res = subprocess.run(
                [node, "-e", "new Function(require('fs').readFileSync(0,'utf8'))"],
                input=js.encode("utf-8"),
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
