"""rewind 能力分派：按 pane 的 runtime 选实现，未知 runtime 给可读的不支持，绝不回落 Claude 读屏。
读屏、herdr、会话数据一律 mock；不连真实 pane。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_app.features.sessions.runtimes.mirror_rewind_adapters as ad

CLAUDE = {"id": "w1:p1", "agent": "claude", "status": "空闲"}
CODEX = {"id": "w1:p2", "agent": "codex", "status": "空闲"}
CODEX_DESKTOP = {"id": "w1:p3", "agent": "codex", "source": "desktop", "status": "空闲", "readonly": True, "sid": "t1"}
PI = {"id": "w1:p4", "agent": "pi", "status": "空闲", "sid": "s1"}
OC = {"id": "w1:p5", "agent": "opencode", "status": "空闲"}
UNKNOWN = {"id": "w1:p6", "agent": "someone-new", "status": "空闲"}


class TestCaps(unittest.TestCase):
    def test_every_known_runtime_declares_all_three_caps(self):
        for rt in ("claude", "codex", "pi"):
            caps = ad.caps(rt)
            self.assertEqual(set(caps), {"interrupt", "history", "restore"}, rt)

    def test_runtime_key_uses_source_for_codex(self):
        self.assertEqual(ad.runtime_of(CODEX), "codex")
        self.assertEqual(ad.runtime_of(CODEX_DESKTOP), "codex")
        self.assertEqual(ad.runtime_of(PI), "pi")
        self.assertEqual(ad.runtime_of(CLAUDE), "claude")

    def test_unknown_runtime_has_no_caps(self):
        for pane in (OC, UNKNOWN):
            self.assertFalse(any(ad.caps(ad.runtime_of(pane)).values()), pane["agent"])


class TestDispatch(unittest.TestCase):
    def test_unsupported_runtime_is_readable_not_501(self):
        for pane in (OC, UNKNOWN):
            code, body = ad.open_menu(pane)
            self.assertEqual(code, 409, pane["agent"])
            self.assertIn("不支持", body)
            self.assertNotEqual(code, 501)

    def test_unknown_runtime_never_touches_screen_or_keys(self):
        import tower_plugins.ai_claude.rewind as rw
        with mock.patch.object(rw, "read_screen") as rs, mock.patch.object(rw, "subprocess") as sp:
            ad.open_menu(OC)
            ad.open_menu(UNKNOWN)
        rs.assert_not_called()
        sp.run.assert_not_called()

    def test_missing_pane_is_404(self):
        self.assertEqual(ad.open_menu(None)[0], 404)

    def test_routes_to_the_right_adapter(self):
        for pane in (CLAUDE, CODEX, CODEX_DESKTOP, PI):
            self.assertIs(ad._adapter(pane), ad._PLUGIN)

    def test_claude_and_codex_adapters_are_distinct_objects(self):
        self.assertIs(ad._adapter(CLAUDE), ad._PLUGIN)
        self.assertIs(ad._adapter(CODEX), ad._PLUGIN)
        self.assertIs(ad._adapter(PI), ad._PLUGIN)

    def test_codex_terminal_uses_its_own_tui_not_claude_parser(self):
        """终端 Codex 走 mirror_rewind_codex 的 TUI 驱动，不碰 Claude 的菜单解析。"""
        import tower_plugins.ai_codex.rewind as cx
        import tower_plugins.ai_claude.rewind as rw
        with mock.patch.object(rw, "read_screen") as rs, \
                mock.patch.object(cx, "open_menu", return_value=(200, {"level": "list"})) as own:
            self.assertEqual(ad.open_menu({**CODEX, "sid": "missing-thread"}), (200, {"level": "list"}))
        own.assert_called_once()
        rs.assert_not_called()

    def test_terminal_dispatch_reads_pane_id_through_module(self):
        """适配层不自己读屏：终端分派把整个 pane（含 id）交给 mirror_rewind_codex。"""
        import tower_plugins.ai_codex.rewind as cx
        pane = {**CODEX, "id": "w3J:pST", "sid": "s9"}
        with mock.patch.object(cx, "pick", return_value=(200, '{"done":true}')) as own:
            self.assertEqual(ad.pick(pane, "甲"), (200, '{"done":true}'))
        own.assert_called_once_with(pane, "甲")

    def test_codex_desktop_still_uses_rpc_features(self):
        import tower_plugins.ai_codex.features as feat
        with mock.patch.object(feat, "history", return_value=(200, {"items": [{"id": "t1", "label": "甲"}]})) as h:
            code, body = ad.open_menu(CODEX_DESKTOP)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["items"][0]["id"], "t1")
        h.assert_called_once()


class TestPiIntegration(unittest.TestCase):
    """pi 适配器由独立线交付，接口契约：open_menu/pick/cancel 三函数 + history 列表。"""

    def test_pi_caps_restore_is_true(self):
        self.assertTrue(ad.caps("pi")["restore"])

    def test_pi_frontend_treats_no_summary_as_success(self):
        """pi 的成功 label 是 No summary，前端不能只认 Restore conversation，否则不记回退快照。"""
        from tower_app.features.web.chat.mirror_ui_rewind import REW_JS
        self.assertIn('label==="No summary"', REW_JS)
        self.assertIn("rwRestored(d.label)", REW_JS)

    def test_pi_delegates_to_its_own_module(self):
        import tower_plugins.ai_pi.rewind as pi  # noqa: F401
        with mock.patch.object(pi, "open_menu", return_value=(200, '{"level":"list"}')) as om, \
                mock.patch.object(pi, "pick", return_value=(200, '{"done":true}')) as pk, \
                mock.patch.object(pi, "cancel", return_value=(200, '{"ok":true}')) as cc:
            self.assertEqual(ad.open_menu(PI), (200, '{"level":"list"}'))
            self.assertEqual(ad.pick(PI, "e-1"), (200, '{"done":true}'))
            self.assertEqual(ad.cancel(PI), (200, '{"ok":true}'))
        om.assert_called_once_with(PI)
        pk.assert_called_once_with(PI, "e-1")
        cc.assert_called_once_with(PI)

    def test_pi_act_is_pick(self):
        """pi 只有一步确认，act 直接复用 pick，不另编动作号。"""
        import tower_plugins.ai_pi.rewind as pi
        with mock.patch.object(pi, "pick", return_value=(200, '{"done":true}')) as pk:
            self.assertEqual(ad.act(PI, "e-1"), (200, '{"done":true}'))
        pk.assert_called_once_with(PI, "e-1")

    def test_broken_rewind_part_is_refused_readably(self):
        with mock.patch.object(ad.ai, "call", side_effect=ImportError("坏了")):
            for code, body in (ad.open_menu(PI), ad.pick(PI, "e-1"), ad.cancel(PI)):
                self.assertEqual(code, 409)
                self.assertIn("回退部分坏了", body)

    def test_pi_off_is_refused_readably(self):
        """接入插件关着时给可读原因，不 500、不套用别家的读屏。"""
        with mock.patch.object(ad.ai, "plugin", return_value=None):
            for code, body in (ad.open_menu(PI), ad.pick(PI, "e-1"), ad.cancel(PI), ad.interrupt(PI)):
                self.assertEqual(code, 409)
                self.assertIn("pi", body)


class TestDesktopCodexDone(unittest.TestCase):
    """桌面 Codex 回退成功必须带 label + 原文：缺 label 前端不剪裁网页历史，缺原文不回填。"""

    PANE = {"id": "codex:abc", "agent": "codex", "source": "desktop", "sid": "abc"}

    def test_restore_passes_label_and_original_text(self):
        import tower_plugins.ai_codex.features as feat
        payload = {"done": True, "label": "Restore conversation", "id": "t1", "text": "原始整段问话"}
        with mock.patch.object(feat, "revert", return_value=(202, payload)):
            code, body = ad.pick(self.PANE, "t1")
        out = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual(out["label"], "Restore conversation")
        self.assertEqual(out["text"], "原始整段问话")
        self.assertTrue(out["done"])

    def test_restore_falls_back_with_label_when_body_is_plain(self):
        """兼容只剩纯文本的旧返回：至少给 label，让前端愿意剪裁。"""
        import tower_plugins.ai_codex.features as feat
        with mock.patch.object(feat, "revert", return_value=(202, "已回退对话历史；磁盘文件未恢复。")):
            code, body = ad.pick(self.PANE, "t9")
        out = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual(out["label"], "Restore conversation")
        self.assertEqual(out["id"], "t9")

    def test_revert_error_is_not_masked_as_done(self):
        import tower_plugins.ai_codex.features as feat
        with mock.patch.object(feat, "revert", return_value=(409, "目标轮次不属于当前可回退历史，未执行")):
            code, body = ad.pick(self.PANE, "t1")
        self.assertEqual(code, 409)
        self.assertNotIn("done", body)


class TestInterrupt(unittest.TestCase):
    def test_interrupt_uses_existing_stop_backend(self):
        import tower_app.features.web.chat.mirror_act as act
        for pane, want in ((CLAUDE, "claude"), (PI, "pi")):
            with mock.patch.object(act, "stop", return_value=(202, "已发送停止")) as st:
                self.assertEqual(ad.interrupt(pane), (202, "已发送停止"))
            st.assert_called_once_with(pane)

    def test_interrupt_refuses_unsupported_runtime_without_keys(self):
        with mock.patch("subprocess.run") as run:
            code, body = ad.interrupt(OC)
        self.assertEqual(code, 409)
        self.assertIn("不支持", body)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
