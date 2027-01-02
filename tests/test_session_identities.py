"""登记父子、发消息用的「只认身份」快路：认出来的跟整张列表一样，但绝不去扫聊天记录。"""
import contextlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as sessions
from tower_app.features.sessions import session_wake
from tower_app.features.sessions.runtimes import mirror_codex
from tower_app.features.web.home import line_status, mirror_session_discovery as discovery
from tower_plugins.messages import bridge

FIELDS = ("id", "sid", "agent", "name", "status", "terminal_id", "workspace_id", "tab_id", "sleeping")


def pane(pid, sid=None, agent="claude", **more):
    return {"pane_id": pid, "agent": agent, "agent_session": {"value": sid} if sid else None, "agent_status": "idle", "label": "名" + pid,
            "cwd": "/fake", "terminal_id": "term-" + pid, "workspace_id": "w1", "tab_id": "w1:t1", **more}


PANES = [
    pane("w1:p1", "boss"), pane("w1:p2", "busy", "codex", agent_status="working"),
    pane("w1:p3", None, "codex"),  # 刚起、还没有会话号：登记时最常见的子窗口
    pane("w1:p4", "helper-a", "codex", parent_thread_id="busy"), pane("w1:p5", "helper-b", "codex", thread_source="subagent"),  # 工具自己派的，不单独成行
    pane("w1:p6", None, None), pane("w1:p7", None, "zsh"),  # 休眠的、普通终端
    pane("w1:p8", "/x/2027_01a2.jsonl", "pi"), pane("w1:p9", "quota", "claude", label="agy-quota"),
]


class IdentitiesTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_SLEEP_DIR": str(tmp / "sleep"), "TOWER_SLEEP_LOG": str(tmp / "sleep.log"),
                                                       "TOWER_AGENT_MESSAGES_DB": str(tmp / "m.sqlite3")}))
        self.panes = PANES
        self.enterContext(mock.patch("tower_plugins.ai_codex.desktop.merge"))  # 别把本机真的桌面版会话混进来
        asleep = {"w1:p6": {"pane": "w1:p6", "sid": "asleep", "runtime": "claude", "name": "睡着的", "workspace_id": "w1", "tab_id": "w1:t1"}}
        for target, name, value in ((session_wake, "list_sleeping", lambda: asleep), (session_wake, "list_pending", dict),
                                    (sessions.appr, "waiting_ask", lambda row: row["id"] == "w1:p1")):
            self.enterContext(mock.patch.object(target, name, value))
        self.enterContext(mock.patch.object(sessions.pb, "_herdr", side_effect=self.herdr))

    def herdr(self, *args):
        if self.panes is None:
            raise OSError("herdr 没应答")
        return json.dumps({"result": {"panes": self.panes, "workspaces": [{"workspace_id": "w1", "number": 1, "label": "T"}]}})

    @staticmethod
    def rows(groups):
        return [(space, *(p.get(k) for k in FIELDS)) for space, ps in groups for p in ps]

    def test_same_people_as_the_full_list(self):
        with mock.patch.object(line_status, "annotate"):
            full = discovery.build(sessions)
        sessions._overlay_titles(full)
        got = sessions.identities()
        self.assertEqual(self.rows(got), self.rows(full))
        self.assertEqual([p["id"] for _, ps in got for p in ps], ["w1:p1", "w1:p2", "w1:p3", "w1:p6", "w1:p8"])
        self.assertEqual([p["status"] for _, ps in got for p in ps][:2], ["等确认", "在跑"])

    def test_renamed_session_keeps_its_new_name(self):
        with mock.patch("tower_app.features.web.core.session_meta.name_of", side_effect=lambda pid, sid: "新名字" if pid == "w1:p1" else ""):
            self.assertEqual([p["name"] for p in bridge.snapshot()][:2], ["新名字", "名w1:p2"])

    def test_never_reads_histories(self):
        """一读聊天记录就会随会话变长而变慢，登记又会超时：这几处一处都不许碰。"""
        heavy = [(line_status, "annotate"), (mirror_codex, "_proofs_for"), (mirror_codex, "transcript_path"), (sessions.mirror_parent, "link"),
                 (sessions.mirror_category, "annotate"), (discovery, "_builtin_subs"), (sessions, "_sessions")]
        with contextlib.ExitStack() as stack:
            spies = [stack.enter_context(mock.patch.object(o, n, side_effect=AssertionError(n))) for o, n in heavy]
            self.assertEqual([p["pane"] for p in bridge.snapshot()], ["w1:p1", "w1:p2", "w1:p3", "w1:p6", "w1:p8"])
            for spy in spies:
                spy.assert_not_called()

    def test_park_button_reuses_the_list_the_page_already_has(self):
        """会话页每次刷新都要算停放资格：用现成名单，不许再现查（不走缓存，Codex 后台没应答时会卡 3 秒）；认出来的人跟现查一样。"""
        from tower_plugins.parking import mirror_park_state
        groups = sessions.identities()
        want = bridge.snapshot()
        with mock.patch.object(sessions, "sessions", return_value=groups), \
                mock.patch.object(sessions, "identities", side_effect=AssertionError("又现查了一遍")):
            self.assertEqual(mirror_park_state._peers(), want)
        self.assertTrue(want)
        with mock.patch.object(sessions, "sessions", return_value=None):
            self.assertIsNone(mirror_park_state._peers())  # 没认出来不等于一个会话都没有

    def test_failed_discovery_is_not_an_empty_list(self):
        """没查到不能当成「窗口都没了」，不然已登记的父子关系会被判失效。"""
        self.panes = None
        self.assertIsNone(sessions.identities())
        self.assertIsNone(bridge.snapshot())
        self.panes = []
        self.assertEqual(sessions.identities(), [])


if __name__ == "__main__":
    unittest.main()
