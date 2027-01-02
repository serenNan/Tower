"""总管页不摆「在等你」卡；普通任务线、别的常驻会话、关掉插件时照旧。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_sessions  # noqa: F401
from tower_app.features.web.chat import mirror_bubbles
from tower_app.features.web.core import mirror_plugins
from tower_plugins.bots import store
from tower_plugins.hub_answer import hooks

SAID = "**做好了。**\n\nAWAITING:\n1. 你拍 样式：甲/乙\n   甲：省地方\n2. 等客户回话"
BOTS = {"b1": {"name": "大管家", "hub": "work", "boss": True}, "b2": {"name": "日报机器人", "hub": "work", "boss": False}}


class NoWaitlist(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_BOTS_FILE": str(Path(tmp) / "bots.json"), "TOWER_MIRROR_KEY_FILE": str(Path(tmp) / "k")}))
        self.enterContext(mock.patch.object(store, "load", lambda: {"bots": BOTS, "gone": []}))

    def page(self, name, said=SAID, base=None):
        pane = {"id": "w1:p1", "name": name, "status": "空闲", "sid": "", "agent": "claude"}
        return "".join(h for _, h in mirror_bubbles._bubbles([("me", "", "问", "", []), ("ai", "", said, "", [])], pane, base=base))

    def test_bosses_by_profile_not_by_fixed_name(self):
        for name in ("大管家", "个人总管", "工作总管"):
            with self.subTest(name=name):
                page = self.page(name)
                self.assertNotIn('class="aw"', page)
                self.assertIn('class="aw-away" hidden', page)
                self.assertEqual(page.count("data-awend"), 1)  # 上一份清单也当了结
                self.assertIn("做好了", page)
                self.assertIn('class="aw-others"', page)

    def test_everyone_else_unchanged(self):
        for name in ("#3 列表页", "日报机器人", ""):
            with self.subTest(name=name):
                page = self.page(name)
                self.assertIn('class="aw"', page)
                self.assertNotIn("aw-away", page)
                self.assertNotIn("data-awend", page)

    def test_only_the_list_keeps_showing(self):
        self.assertIn('class="aw"', self.page("大管家", "AWAITING:\n1. 你拍 样式：甲/乙"))

    def test_subagent_page_and_plugin_off(self):
        self.assertIn('class="aw"', self.page("大管家", base="/s/w1:p1/a/x/img"))
        with mock.patch.object(mirror_plugins, "ask", lambda hook, *a, default=None, **k: default):
            self.assertIn('class="aw"', self.page("大管家"))

    def test_hub_answer_bar_is_untouched(self):
        self.assertTrue(hooks.chat_notice({"id": "w1:p1", "name": "大管家"}, {}, "t", False))


if __name__ == "__main__":
    unittest.main()
