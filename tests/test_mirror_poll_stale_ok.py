"""轮询与只读接口不等会话重新发现：会话轮询、Git 改动、整页、待你指示都拿现成快照（过期后台刷新）。

快照过期时同步重发现要排队等锁，电脑一卡每个轮询就跟着卡几秒；只有切换、停止这类动作才 force 取实时的。"""
from unittest import mock

from tests.test_mirror_server import Base, srv

PANE = {"id": "w1:p1", "sid": "s1", "agent": "claude", "name": "一号", "status": "空闲", "color": "#8b8d98"}


class TestPollUsesStaleSnapshot(Base):
    def setUp(self):
        super().setUp()
        self.sessions = self.enterContext(mock.patch.object(srv.sess, "sessions", return_value=[("T", [PANE])]))

    def assert_all_stale_ok(self):
        self.assertTrue(self.sessions.call_args_list, "没取会话快照")
        for call in self.sessions.call_args_list:
            self.assertEqual(call.kwargs.get("stale_ok"), True, call)

    def test_feed_poll(self):
        with mock.patch.object(srv.sess, "feed", return_value={"msgs": []}), \
                mock.patch.object(srv.sess, "_enrich", create=True):
            self.req("GET", "/s/w1%3Ap1/m")
        self.assert_all_stale_ok()

    def test_change_list(self):
        from tower_plugins.git_changes import mirror_git_changes_api as api

        with mock.patch.object(api, "get", return_value=(200, "{}", "application/json", {})):
            self.req("GET", "/s/w1%3Ap1/" + "git" + "changes")
        self.assert_all_stale_ok()

    def test_page_exists_check(self):
        with mock.patch.object(srv.sess, "page", return_value="ok"):
            self.req("GET", "/s/w1%3Ap1")
        self.assert_all_stale_ok()
