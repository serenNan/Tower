"""标题改名入口已下线：台账行、会话页头都不再带可点/可键盘触发的改名入口和编辑弹窗，
只留标题展示、会话切换与写 API（POST /ledger/title 与其响应形状）。"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.hub.web_ledger.mirror_ledger_page as ledger_page
import tower_plugins.hub.web_ledger.mirror_ledger_title_ui as title_ui
import tower_app.features.web.core.mirror_preview as preview
import tower_app.features.web.core.mirror_route_table as routes
import tower_plugins.hub.web_ledger.mirror_ledger_title_api as title_api  # noqa: E402,F401（写通道仍在）
from tests import test_mirror_server as T  # noqa: E402

LEDGER = {"next_id": 4, "id_schema_version": 2, "tasks": [
    {"id": 3, "title": "新标题", "state": "running", "problem": "做什么", "pane": "w1:p1",
     "created": "2026-11-15T10:00", "updated": "2026-11-15T11:00", "hub": "work", "space": "w1"},
]}


class NoEntry:
    """两个页面共用的「没有改名入口」判据。"""

    def assertNoEntry(self, html):
        for bad in ("data-title-edit", "lt-dlg", "lt-save", "lt-sync", "点击修改标题"):
            self.assertNotIn(bad, html)


class LedgerTest(NoEntry, unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "tasks.json")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(LEDGER, f, ensure_ascii=False)
        p = mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": self.path, "TOWER_PREVIEW": "1"})
        p.start()
        self.addCleanup(p.stop)

    def test_title_text_shown_without_edit_entry(self):
        html, _ = ledger_page.get("/ledger", "tok")
        self.assertIn("新标题", html)      # 标题照常展示
        self.assertIn('data-row-id="3"', html)
        self.assertNoEntry(html)
        self.assertNotIn("data-title-id", html)  # 可点身份属性一并删掉

    def test_fragment_also_plain(self):
        fragment, _ = ledger_page.get("/ledger/m", "tok")
        self.assertIn("新标题", json.loads(fragment)["html"])
        self.assertNoEntry(json.loads(fragment)["html"])


class TitleUiModuleTest(unittest.TestCase):
    def test_only_layout_css_left(self):
        self.assertIn(".swwrap{", title_ui.CSS)          # 会话页切换按钮的布局锚点仍在
        for gone in (".lt-dlg{", ".lt-tx[data-title-edit]", ".lt-sync{"):
            self.assertNotIn(gone, title_ui.CSS)
        self.assertFalse(hasattr(title_ui, "HTML"))
        self.assertFalse(hasattr(title_ui, "JS"))


class SessionsPageTest(NoEntry, T.TestSessionsPage):
    def setUp(self):
        super().setUp()
        path = self.tmp / "tasks.json"
        path.write_text(json.dumps(LEDGER, ensure_ascii=False), encoding="utf-8")
        p = mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": str(path)})
        p.start()
        self.addCleanup(p.stop)

    def test_header_title_plain_and_switching_kept(self):
        code, body, _ = self.req("GET", "/s/w1%3Ap1")
        self.assertEqual(code, 200)
        self.assertIn("#3 新标题", body)   # 台账标题照常叠到会话名上
        self.assertIn('id="sw"', body)      # 切换会话按钮还在
        self.assertIn(".swwrap{", body)     # 布局 CSS 还在
        self.assertNoEntry(body)
        self.assertNotIn("data-title-id", body)

    def test_part_payload_keeps_title_shape(self):
        code, body, _ = self.req("GET", "/s/w1%3Ap1?part=main", **{"X-Part-NoMsgs": "1"})
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertEqual(d["tid"], 3)                      # 后端响应形状不变
        self.assertIn("#3 新标题", d["sw"])
        self.assertNoEntry(json.dumps(d, ensure_ascii=False))


class WriteApiStillThereTest(unittest.TestCase):
    def test_route_and_preview_gate_keep_title_api(self):
        self.assertEqual(routes.POST_EXACT.get("/ledger/title"), "_p_plugin")
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1", "TOWER_TASKS_FILE": "/tmp/x.json"}):
            self.assertTrue(preview.post_allowed("/ledger/title"))
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"}):
            os.environ.pop("TOWER_TASKS_FILE", None)  # 台账没指到隔离的那份就不放行
            self.assertFalse(preview.post_allowed("/ledger/title"))


if __name__ == "__main__":
    unittest.main()
