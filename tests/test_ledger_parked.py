"""台账三视图与停放身份：纯渲染/路由桩，不访问服务或写真实元数据。"""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_plugins.hub.web_ledger import mirror_ledger_page as page
from tower_plugins.parking import park_service
from tower_app.features.web.core.mirror_routes_get import GetRoutes

UUID = "8f1c2d4e-5a6b-4c7d-8e9f-0a1b2c3d4e5f"
OTHER = "9f1c2d4e-5a6b-4c7d-8e9f-0a1b2c3d4e5f"
TASKS = [{"id": 1, "title": "进行中标题", "state": "running"},
         {"id": 2, "title": "关闭标题", "state": "closed"},
         {"id": 3, "title": "旧保号停放", "state": "parked", "parked": {"at": "2026-11-15T10:00"}}]
ROW = {"park_id": UUID, "task_id": 8, "title": "UUID停放", "status": "parked", "stage": "parked"}


class UnifiedLedgerTest(unittest.TestCase):
    def render(self, path, tasks=None, records=None):
        with mock.patch.object(page.data, "load", return_value={"ok": True, "error": "", "tasks": TASKS if tasks is None else tasks}) as load, \
                mock.patch.object(park_service, "list_status", return_value=[ROW] if records is None else records) as parked:
            text, content_type = page.get(path, "TOKEN")
        return text, load.call_count, parked.call_count

    def test_active_excludes_closed_and_parked(self):
        text, reads, parks = self.render("/ledger")
        self.assertIn("进行中标题", text)
        self.assertNotIn("关闭标题", text)
        self.assertNotIn("旧保号停放", text)
        self.assertEqual((reads, parks), (1, 0))
        for label in ("进行中", "已停放", "已关闭"):
            self.assertIn(label, text)

    def test_closed_only_and_refresh_keeps_view(self):
        text, reads, parks = self.render("/ledger?view=closed")
        self.assertIn("关闭标题", text)
        self.assertNotIn("进行中标题", text)
        self.assertNotIn("旧保号停放", text)
        self.assertIn("view=closed", text)
        fragment, _, _ = self.render("/ledger/m?view=closed")
        self.assertIn("关闭标题", json.loads(fragment)["html"])
        self.assertNotIn("进行中标题", json.loads(fragment)["html"])
        self.assertEqual((reads, parks), (1, 0))

    def test_parked_reuses_actions_and_single_poll(self):
        text, reads, parks = self.render("/ledger?view=parked")
        self.assertIn('data-pk-resume="' + UUID + '"', text)
        self.assertIn('id="pk-confirm-park"', text)
        self.assertIn("/parking/m", text)
        self.assertNotIn('fetch("/ledger/m', text)
        self.assertEqual(text.count("setTimeout(pkPoll,15000)"), 1)
        self.assertEqual((reads, parks), (1, 1))
        self.assertNotIn("关闭标题", text)
        self.assertNotIn('data-title-id="8"', text)

    def test_dedup_by_uuid_never_by_reused_number(self):
        linked = dict(TASKS[2], title="重复保号副本", parked={"park_id": UUID})
        records = [ROW, dict(ROW), dict(ROW, park_id=OTHER, title="同原号另一份")]
        text, _, _ = self.render("/ledger?view=parked", [linked], records)
        self.assertEqual(text.count('data-park-id="' + UUID + '"'), 1)
        self.assertIn("同原号另一份", text)
        self.assertNotIn("重复保号副本", text)

    def test_numberless_and_legacy_recovery_keep_identity(self):
        text, _, _ = self.render("/ledger?view=parked", records=[dict(ROW, task_id=None)])
        self.assertNotIn("原#None", text)
        self.assertNotIn("原#8", text)
        self.assertIn("旧保号停放", text)
        self.assertIn('data-resume="3"', text)
        self.assertIn("/sessions/resume", text)
        self.assertIn("/sessions/hint", text)
        self.assertNotIn('data-title-id="3"', text)

    def test_broken_parking_record_keeps_other_rows(self):
        text, _, _ = self.render("/ledger?view=parked", records=[ROW, {"park_id": OTHER, "status": "broken", "reason": "坏档"}])
        self.assertIn("坏档", text)
        self.assertIn('data-pk-resume="' + UUID + '"', text)

    def test_query_preserved_in_view_links(self):
        text, _, _ = self.render("/ledger?hub=work&tag=a&tag=b")
        self.assertIn("tag=a&amp;tag=b", text)
        self.assertIn("view=parked", text)

    def test_old_url_redirect_preserves_query_without_reading(self):
        from tower_plugins.parking import mirror_park_api, web as park_web
        handler = SimpleNamespace(path="/parking?hub=work&tag=a&tag=b&view=closed", reply=mock.Mock())
        with mock.patch.object(mirror_park_api, "get_list") as old:
            park_web.get_parking(handler, "/parking", "TOKEN")
        old.assert_not_called()
        args = handler.reply.call_args.args
        self.assertEqual(args[0], 302)
        target = dict(args[3])["Location"]
        self.assertEqual(urlsplit(target).path, "/ledger")
        self.assertEqual(parse_qs(urlsplit(target).query), {"hub": ["work"], "tag": ["a", "b"], "view": ["parked"]})


class LedgerCenterTest(unittest.TestCase):
    """三个页签共用同一容器类 lg-wrap：居中（margin 左右 auto）、宽度一致，页签按钮与过滤框在容器内。"""
    def render(self, path):
        with mock.patch.object(page.data, "load", return_value={"ok": True, "error": "", "tasks": TASKS}), \
                mock.patch.object(park_service, "list_status", return_value=[ROW]):
            return page.get(path, "TOKEN")[0]

    def test_three_views_share_centered_wrapper(self):
        import re
        for view in ("active", "parked", "closed"):
            text = self.render(f"/ledger?view={view}")
            m = re.search(r'<main class="([^"]*)"', text)
            self.assertIsNotNone(m, view)
            self.assertIn("lg-wrap", m.group(1).split(), view)
            self.assertLess(text.index('class="lg-views"'), text.index("</main>"), view)
            self.assertGreater(text.index('class="lg-views"'), text.index(m.group(0)), view)
        css = page.views.CSS
        rule = re.search(r"\.lg-wrap\{([^}]*)\}", css)
        self.assertIsNotNone(rule)
        self.assertIn("margin:0 auto", rule.group(1))
        self.assertIn("max-width:", rule.group(1))

    def test_no_per_page_width_override(self):
        """容器宽度只在 lg-wrap 里定义一次，`.lg` / `.pk` 不再各写 max-width。"""
        from tower_plugins.parking import mirror_park_page as pp
        import re
        self.assertIsNone(re.search(r"\.lg\{[^}]*max-width", page.CSS))
        self.assertIsNone(re.search(r"\.pk\{[^}]*max-width", pp.CSS))
