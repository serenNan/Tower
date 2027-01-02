"""别的页面里内嵌的会话页（?embed=1）：响应头、没有导航；发消息前先看终端里有没有旧稿；会话页进来的光标走公共保护。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mirror_nav import PANE, Q, Pages, srv  # noqa: E402
import tower_app.features.web.chat.mirror_draft as draft  # noqa: E402

RULE = "─" * 40
EMPTY = f"✻ Baked for 9s\n\n{RULE}\n❯\n{RULE}\n  [Opus 5.5] │ repo\n  ⏵⏵ bypass permissions on\n"
TYPED = EMPTY.replace("❯\n", "❯ 还没发完的字\n")
MULTI = EMPTY.replace("❯\n", "❯ 第一行\n  第二行\n")


class TestDraft(unittest.TestCase):
    def test_empty_box(self):
        self.assertFalse(draft.has_draft(EMPTY))

    def test_text_in_box(self):
        self.assertTrue(draft.has_draft(TYPED))
        self.assertTrue(draft.has_draft(MULTI))

    def test_read_failure_counts_as_empty(self):
        for s in (None, "", "no rules here\n❯ x"):
            self.assertFalse(draft.has_draft(s))

    def test_history_echo_above_box_ignored(self):
        self.assertFalse(draft.has_draft("❯ 以前发过的话\n回答\n" + EMPTY))


class TestEmbedPages(Pages):
    def panes(self, label):
        p = {"result": {"panes": [{"pane_id": PANE, "workspace_id": "w1", "label": label, "agent_status": "blocked",
                                   "agent_session": {"value": "s1"}, "agent": "claude"}]}}
        sp = {"result": {"workspaces": [{"workspace_id": "w1", "label": "一号", "number": 1}]}}
        m = mock.patch.object(srv.sess.pb, "_herdr", lambda *a: json.dumps(p if a[0] == "pane" else sp))
        m.start()
        self.addCleanup(m.stop)
        c = mock.patch.object(srv.sess, "_SESSION_CACHE", None)  # 2 秒会话快照：换 label 重发现必须绕开它
        c.start()
        self.addCleanup(c.stop)

    def test_embed_csp_only_with_flag(self):
        csp = lambda p: self.req("GET", p)[2].getheader("Content-Security-Policy")  # noqa: E731
        self.assertIn("frame-ancestors 'none'", csp("/s/" + Q))
        self.assertIn("frame-ancestors 'self'", csp("/s/" + Q + "?embed=1"))
        body = self.req("GET", "/s/" + Q + "?embed=1")[1]
        self.assertIn('class="emb"', body)
        self.assertNotIn('class="tn"', body)  # 没有导航
        self.assertNotIn('id="tnSet"', body)  # 没有设置入口
        self.assertIn('id="say"', body)  # 输入框还在
        full = self.req("GET", "/s/" + Q)[1]
        self.assertIn('class="tn', full)
        self.assertNotIn('class="emb"', full)

    def test_send_409_when_draft_in_terminal(self):
        calls = []
        base = srv.sess.pb._herdr

        def herdr(*a):
            return TYPED if a[:2] == ("pane", "read") else base(*a)

        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(srv.sess.pb, "_herdr", herdr), mock.patch.object(srv.sess.subprocess, "run", lambda *a, **k: calls.append(a) or ok):
            code, msg = srv.sess.send(PANE, "你好")
        self.assertEqual(code, 409)
        self.assertIn("旧稿", msg)
        self.assertFalse([c for c in calls if "prompt" in c[0]], calls)  # 可以先按键清旧稿，但不许把新消息接在残稿后面提交
        calls.clear()
        with mock.patch.object(srv.sess.pb, "_herdr", lambda *a: EMPTY if a[:2] == ("pane", "read") else base(*a)), \
                mock.patch.object(srv.sess.subprocess, "run", lambda *a, **k: calls.append(a) or ok):
            self.assertEqual(srv.sess.send(PANE, "你好")[0], 202)
        with mock.patch.object(srv.sess.pb, "_herdr", lambda *a: None if a[:2] == ("pane", "read") else base(*a)), \
                mock.patch.object(srv.sess.mirror_send.time, "sleep"), \
                mock.patch.object(srv.sess.subprocess, "run", lambda *a, **k: calls.append(a) or ok):
            self.assertEqual(srv.sess.send(PANE, "你好")[0], 202)  # 认不出输入框且没刚撤回：照常发
        self.assertEqual(len(calls), 2)


class TestAutoFocus(unittest.TestCase):
    def test_session_page_delegates_focus_to_shared_guards(self):
        import tower_app.features.web.chat.mirror_ui_chat as chat
        from tower_app.features.web.chat.mirror_ui_blankfocus import BF_JS
        self.assertNotIn('t.focus()', chat.EXT_JS)
        self.assertIn("mounts.push(function()", BF_JS)
        self.assertIn("matchMedia('(pointer: coarse)')", BF_JS)
        self.assertIn("t.setSelectionRange(t.value.length,t.value.length)", BF_JS)


if __name__ == "__main__":
    unittest.main()
