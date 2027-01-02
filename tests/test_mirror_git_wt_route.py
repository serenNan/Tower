"""桌面 Codex / readonly 会话也能用 worktree 选择器（只改查看偏好，不是终端控制）；
错误 token、未授权终端动作、未知 pane 一律照旧拒绝且不写存储。"""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "central-hub" / "scripts"))

from tower_plugins.git_changes import mirror_git_changes_api as chg

import tower_plugins.git_changes.mirror_git_pick as pick
import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_worktree as wt
import tower_app.features.web.core.mirror_routes_s as mirror_routes_s

MAIN, X, Y = "/repo", "/repo/.claude/worktrees/x", "/repo/.claude/worktrees/y"
INFO = {"repo": MAIN, "trees": [{"path": MAIN, "branch": "main", "main": True},
                                {"path": X, "branch": "feat/x", "main": False},
                                {"path": Y, "branch": "feat/y", "main": False}]}


class Fake(mirror_routes_s.SessRoutes):
    """真跑 SessRoutes 的门控与 gitwt 分支，只替掉会话查找、读体、回包。"""

    def __init__(self, pane, body):
        self.pane, self.body, self.calls = pane, body, []

    def _pane(self, pid, **_):
        return self.pane

    def _json(self, limit):
        return self.body

    def reply(self, code, body=b"", ctype=None, extra=None, csp=None):
        self.calls.append((code, body))
        return f"replied:{code}"


class RouteBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(self.tmp.name) / "p.json")}))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda p: "/t.jsonl"))
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: INFO))
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", lambda p: (MAIN, [], [])))

    def post(self, pane, body, act="gitwt"):
        h = Fake(pane, body)
        mirror_routes_s.SessRoutes._post_s(h, re.match(rf"(.*)/({act})", f"w3J:p1/{act}"))
        return h


class DesktopReadonlyPickerTest(RouteBase):
    """source=desktop / readonly 的会话选树、回自动都必须成功。"""

    def _assign(self, pane, value):
        with mock.patch.object(chg.sess, "sessions", lambda **_: [("g", [pane])]):
            h = self.post(pane, {"wt": value})
        return h

    def test_desktop_codex_can_choose_worktree(self):
        pane = {"id": "w3J:p1", "sid": "sid-d", "agent": "codex", "source": "desktop"}
        h = self._assign(pane, Y)
        self.assertEqual(h.calls[0][0], 200)
        self.assertEqual(pick.get("sid-d"), Y)

    def test_readonly_session_can_choose_worktree(self):
        pane = {"id": "w3J:p1", "sid": "sid-r", "agent": "codex", "readonly": True}
        h = self._assign(pane, Y)
        self.assertEqual(h.calls[0][0], 200)
        self.assertEqual(pick.get("sid-r"), Y)

    def test_desktop_codex_can_return_to_auto(self):
        pane = {"id": "w3J:p1", "sid": "sid-d", "agent": "codex", "source": "desktop"}
        pick.set("sid-d", Y)
        h = self._assign(pane, "")
        self.assertEqual(h.calls[0][0], 200)
        self.assertEqual(pick.get("sid-d"), "")


class TerminalLimitsKeptTest(RouteBase):
    """只放开 gitwt：别的终端动作限制原样，未知 pane 不写存储。"""

    def test_desktop_codex_send_still_goes_through_codex_route(self):
        pane = {"id": "w3J:p1", "sid": "sid-d", "agent": "codex", "source": "desktop"}
        import tower_plugins.ai_codex.routes as codex_routes
        with mock.patch.object(codex_routes, "post", return_value="codex") as post:
            h = self.post(pane, {"text": "hi"}, act="send")
        post.assert_called_once()
        self.assertEqual(h.calls, [], "桌面 Codex 的 send 仍交 mirror_codex_routes，未在这里回包")

    def test_readonly_stop_still_403(self):
        pane = {"id": "w3J:p1", "sid": "sid-r", "agent": "codex", "readonly": True}
        h = self.post(pane, {}, act="stop")
        self.assertEqual(h.calls[0][0], 403)

    def test_readonly_choose_still_403(self):
        pane = {"id": "w3J:p1", "sid": "sid-r", "agent": "claude", "readonly": True}
        h = self.post(pane, {}, act="choose")
        self.assertEqual(h.calls[0][0], 403)

    def test_unknown_pane_does_not_write_store(self):
        h = self.post(None, {"wt": Y})
        self.assertEqual(h.calls[0][0], 409)
        self.assertFalse(pick.path().exists())

    def test_value_outside_worktree_list_is_rejected(self):
        pane = {"id": "w3J:p1", "sid": "sid-d", "agent": "codex", "source": "desktop"}
        with mock.patch.object(chg.sess, "sessions", lambda **_: [("g", [pane])]):
            h = self.post(pane, {"wt": "/etc/passwd"})
        self.assertEqual(h.calls[0][0], 409)
        self.assertEqual(pick.get("sid-d"), "")

    def test_bad_body_is_400(self):
        pane = {"id": "w3J:p1", "sid": "sid-d", "agent": "codex", "source": "desktop"}
        h = self.post(pane, {"wt": Y, "extra": 1})
        self.assertEqual(h.calls[0][0], 400)


class ServerGateTest(RouteBase):
    """gitwt 前移不放松外层：错误 token / 异地 origin 仍在 Handler.do_POST 就 403，到不了这里。"""

    def _handler(self, token, origin):
        h = mock.Mock()
        h.path = "/s/w3J%3Ap1/gitwt"
        h.headers = {"Host": "127.0.0.1:8912", "Origin": origin, "X-Board-Token": token}
        h.server = mock.Mock(hosts={"127.0.0.1:8912"})
        h.hosts = {"127.0.0.1:8912"}
        h.reply = mock.Mock(return_value="blocked")
        h._open = mock.Mock(return_value=None)  # 不是插件自认凭证的地址
        h._public = mock.Mock(return_value=False)  # 也不是插件声明的公开地址
        h._json = mock.Mock(return_value={"wt": Y})
        h._pane = mock.Mock(return_value={"id": "w3J:p1", "sid": "s", "agent": "codex", "source": "desktop"})
        return h

    def test_bad_token_is_403_before_dispatch(self):
        with mock.patch("mirror_server.read_key", return_value="k"), \
                mock.patch.object(mirror_routes_s.SessRoutes, "_post_s") as post:
            h = self._handler("wrong", "http://127.0.0.1:8912")
            import mirror_server
            mirror_server.Handler.do_POST(h)  # 走真实 do_POST 头段校验
        self.assertEqual(h.reply.call_args.args[0], 403)
        post.assert_not_called()

    def test_bad_origin_is_403_before_dispatch(self):
        with mock.patch("mirror_server.read_key", return_value="k"), \
                mock.patch.object(mirror_routes_s.SessRoutes, "_post_s") as post:
            h = self._handler("k", "http://evil.example")
            import mirror_server
            mirror_server.Handler.do_POST(h)  # 走真实 do_POST 头段校验
        self.assertEqual(h.reply.call_args.args[0], 403)
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
