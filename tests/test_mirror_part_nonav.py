"""切会话 ?part=main 带 X-Part-NoNav: 1 时跳过 54KB 全局导航重算与 DOM 重建（保留 /sb 与列表页互切）。"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "skills", "central-hub", "scripts"))

import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.chat import mirror_ui_ctl
from tower_app.features.web.core import mirror_nav


def _pane(pid="w1:p1", name="普通线", pending=False):
    return {
        "id": pid, "name": name, "status": "idle", "color": "g", "sid": "" if pending else "sid-1",
        "agent": "claude", "cwd": "/tmp", "workspace_id": "w1", "tab_id": "t1",
        "identity_pending": pending, "hub": "personal",
    }


class TestPartNoNav(unittest.TestCase):
    def _run_feed(self, pane, nonav=False, embed=False):
        groups = [("W1", [pane])]
        with mock.patch.object(sess, "sessions", return_value=groups), \
             mock.patch.object(sess, "transcript_path", return_value=None), \
             mock.patch.object(sess, "_chat", return_value="<div>chat</div>"), \
             mock.patch.object(sess.mirror_wait, "token", return_value="t1"), \
             mock.patch.object(sess.mirror_wait, "statuses", return_value={}), \
             mock.patch.object(mirror_nav, "head", return_value="<nav>BIG</nav>") as m_head:
            out = sess.feed(pane["id"], part="tok", embed=embed, nonav=nonav)
        return out, m_head

    def test_nonav_skips_head_for_normal_session(self):
        out, m_head = self._run_feed(_pane(), nonav=True)
        self.assertEqual(out["nav"], "")
        m_head.assert_not_called()

    def test_nonav_false_still_builds_nav(self):
        out, m_head = self._run_feed(_pane(), nonav=False)
        self.assertEqual(out["nav"], "<nav>BIG</nav>")
        m_head.assert_called_once_with("/s", "/s")

    def test_nonav_skips_head_for_pending_session(self):
        out, m_head = self._run_feed(_pane(pending=True), nonav=True)
        self.assertEqual(out["nav"], "")
        m_head.assert_not_called()

    def test_ctl_js_sends_nonav_and_guards_head_replace(self):
        js = mirror_ui_ctl.CTL_JS
        self.assertIn('h["X-Part-NoNav"]="1"', js)
        self.assertIn('nav.tn a[aria-current]', js)
        self.assertIn('nb.firstChild!==nt', js)


if __name__ == "__main__":
    unittest.main()
