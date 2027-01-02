"""轻量 warm HTTP 与解析缓存入口：不经过完整 feed/渲染。"""
from unittest import mock

from tests.test_mirror_server import Base, srv


class TestWarm(Base):
    RAW = {"panes": [{"pane_id": "w1:p1", "agent": "claude", "agent_session": {"value": "s1"}}]}

    def test_warm_only_populates_message_cache(self):
        with mock.patch.object(srv.sess.pb, "_list", return_value=self.RAW), \
                mock.patch.object(srv.sess, "sessions", side_effect=AssertionError("warm must not decorate sessions")), \
                mock.patch.object(srv.sess, "transcript_path", return_value="/fake.jsonl"), \
                mock.patch.object(srv.sess, "_messages") as messages, \
                mock.patch("tower_plugins.git_changes.mirror_git.info") as git, \
                mock.patch.object(srv.sess.appr, "read_screen") as screen, \
                mock.patch.object(srv.sess, "feed") as feed, \
                mock.patch.object(srv.sess, "_enrich") as enrich, \
                mock.patch.object(srv.Handler, "_hold") as hold:
            code, body, _ = self.req("GET", "/s/w1%3Ap1/m?warm=1&wait=20")
        self.assertEqual((code, body), (204, ""))
        messages.assert_called_once_with("/fake.jsonl")
        git.assert_called_once_with("/fake.jsonl", "")  # info(path, cwd)：解析不出 cwd 时第二参为空串
        feed.assert_not_called()
        enrich.assert_not_called()
        hold.assert_not_called()
        screen.assert_not_called()

    def test_missing_or_invalid_pane_does_not_parse(self):
        with mock.patch.object(srv.sess.pb, "_list", return_value={}), \
                mock.patch.object(srv.sess, "_messages") as messages:
            for path in ("/s/w1:p1/m?warm=1", "/s/not-a-pane/m?warm=1"):
                self.assertEqual(self.req("GET", path)[0], 404)
        messages.assert_not_called()

    def test_existing_pane_without_transcript_returns_empty(self):
        with mock.patch.object(srv.sess.pb, "_list", return_value=self.RAW), \
                mock.patch.object(srv.sess, "transcript_path", return_value=None), \
                mock.patch.object(srv.sess, "_messages") as messages:
            self.assertEqual(self.req("GET", "/s/w1:p1/m?warm=1")[:2], (204, ""))
        messages.assert_not_called()

    def test_raw_pane_without_session_and_codex_are_rejected(self):
        for pane in ({"pane_id": "w1:p1"}, {**self.RAW["panes"][0], "agent": "codex"}):
            with self.subTest(pane=pane), mock.patch.object(srv.sess.pb, "_list", return_value={"panes": [pane]}), \
                    mock.patch.object(srv.sess, "_messages") as messages:
                self.assertEqual(self.req("GET", "/s/w1:p1/m?warm=1")[0], 404)
                messages.assert_not_called()

    def test_normal_feed_is_unchanged(self):
        with mock.patch.object(srv.sess, "feed", return_value={"tok": "x"}) as feed:
            self.assertEqual(self.req("GET", "/s/w1:p1/m")[0], 200)
        feed.assert_called_once_with("w1:p1", None, since=None)


    def test_codex_rejection_still_prewarms_git_without_parsing(self):
        raw = {"panes": [{**self.RAW["panes"][0], "agent": "codex"}]}
        with mock.patch.object(srv.sess.pb, "_list", return_value=raw), \
                mock.patch.object(srv.sess, "transcript_path", return_value="/codex.jsonl"), \
                mock.patch("tower_plugins.git_changes.mirror_git.info") as git, \
                mock.patch.object(srv.sess, "_messages") as messages:
            self.assertEqual(self.req("GET", "/s/w1:p1/m?warm=1")[0], 404)
        git.assert_called_once_with("/codex.jsonl", "")
        messages.assert_not_called()
