"""feed/首屏的当前状态字段集成；fixture 按 herdr 原始形状返回。"""
import copy
import json
import tempfile
import unittest
import tower_app.features.web.chat.mirror_panel as _docs_panel
from pathlib import Path
from unittest import mock
from tests.test_mirror_sessions import ms, PANES as BASE_PANES, SPACES, line

PANES = copy.deepcopy(BASE_PANES)
PANES["result"]["panes"][1].update(terminal_id="term_w1:p1", scroll={"offset_from_bottom": 0})

SCREEN_JSON = {"text": "● 跑\n[Sonnet 5.5] │ Tower git:(main*) │ 说明 │ ⏱️ 1h\n◐ ██ 9% │ ⚡ ██ 4% (3h) | 7d: 75% (1d)\n"}


def _pane_get(pid):
    for p in PANES["result"]["panes"]:
        if p["pane_id"] == pid:
            return {"pane_id": pid, "agent": p.get("agent") or "claude", "agent_session": p.get("agent_session") or {},
                    "terminal_id": "term_" + pid, "scroll": {"offset_from_bottom": 0}}
    return None


def _fake_run(argv, **kw):
    """mirror_approve.read_screen / status_line 用的 subprocess.run：read 回屏，其它回空。"""
    import subprocess
    if list(argv[1:3]) == ["pane", "get"]:
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"result": {"pane": _pane_get(argv[3])}}), stderr="")
    if list(argv[1:3]) == ["pane", "read"]:
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(SCREEN_JSON), stderr="")
    return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")


def fake_herdr(*a):
    """pane list/get、workspace list、pane read 全 mock；get 返回 result.pane 真实形状。"""
    if a[0] == "pane" and a[1] == "get":
        return json.dumps({"id": "cli:pane:get", "result": {"pane": _pane_get(a[2]), "type": "pane_info"}})
    if a[0] == "pane" and a[1] == "read":
        return json.dumps(SCREEN_JSON)
    return json.dumps(PANES if a[0] == "pane" else SPACES)



class TestStatusLineFeed(unittest.TestCase):
    """feed/首屏都必须带 status_line，且两处同口径。"""

    def setUp(self):
        self.enterContext(mock.patch.object(ms, "_SESSION_CACHE", None))
        self.enterContext(mock.patch.object(ms.appr, "_screen_cache", ms.appr.OrderedDict()))
        self.enterContext(mock.patch.object(ms.pb, "_herdr", fake_herdr))
        self.enterContext(mock.patch.object(ms.appr, "mirror_draft", mock.Mock(
            pane_lock=lambda pid: __import__("threading").RLock())))
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        f.write(line(type="user", message={"role": "user", "content": "问"}, timestamp="t"))
        f.close()
        self.addCleanup(lambda: Path(f.name).unlink())
        self.path = f.name

    def test_feed_and_chat_share_status_line(self):
        want = {"model": "Sonnet 5.5", "effort": None, "five": {"pct": 4, "kind": "used"},
                "seven": {"pct": 75, "kind": "used"}, "source": "terminal", "runtime": "claude"}
        with mock.patch.object(ms, "_msgs", return_value=(self.path, [], None)), \
                mock.patch.object(ms.mirror_wait, "token", return_value="t"), \
                mock.patch.object(ms.mc, "warm", lambda *a, **k: None), \
                mock.patch.object(ms.mirror_background, "state", lambda p: None), \
                mock.patch.object(ms.mirror_background, "footer", lambda p: ""), \
                mock.patch.object(ms.mirror_ctx, "card", lambda p, path: None), \
                mock.patch.object(_docs_panel, "render", lambda *a, **k: ("", "", False, "")), \
                mock.patch.object(ms.mirror_codex, "render", lambda p: None), \
                mock.patch.object(ms.appr.subprocess, "run", _fake_run):
            d = ms.feed("w1:p1")
        self.assertEqual(d["status_line"], want)
        html_page = ms._chat({"id": "w1:p1", "agent": "claude", "sid": "s1", "name": "甲", "status": "在跑"},  # 没 sid = 会话 ID 未就绪，页面不出输入区和状态行
                             "TOK", {**d, "ring": None})
        self.assertIn("Sonnet 5.5", html_page)
        self.assertIn("终端观测", html_page)
        self.assertNotIn("上次调用", html_page)
