"""mirror_key 单测：按键转发白名单、只对 claude、herdr 失败；POST /s/<pane>/key 的 Host/Origin/CSRF 校验。herdr 一律 mock。"""
import unittest
from unittest import mock

from tests import test_mirror_remote as R
import tower_app.features.web.chat.mirror_key as mk

PANE = {"id": "w1:p1", "agent": "claude", "status": "空闲"}


def ok():
    return mock.Mock(return_value=mock.Mock(returncode=0))


class TestSend(unittest.TestCase):
    def test_whitelist_single_and_seq(self):
        for keys in (["esc"], ["up"], ["down"], ["shift+tab"], ["tab"], ["5"], ["esc", "esc"], ["up", "up", "enter"][:2]):
            run = ok()
            with mock.patch.object(mk.subprocess, "run", run):
                self.assertEqual(mk.send(PANE, keys)[0], 202, keys)
            self.assertEqual(run.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", *keys])  # 列表参数，不经 shell

    def test_send_now_only_alone_and_only_while_running(self):
        """ctrl+enter = 立即发送：只在会话在跑时单独放行，不能夹在序列里，空闲时不发。"""
        busy = dict(PANE, status="在跑")
        run = ok()
        with mock.patch.object(mk.subprocess, "run", run):
            self.assertEqual(mk.send(busy, ["ctrl+enter"])[0], 202)
        self.assertEqual(run.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", "ctrl+enter"])
        with mock.patch.object(mk.subprocess, "run") as run:
            self.assertEqual(mk.send(PANE, ["ctrl+enter"])[0], 409)
            self.assertEqual(mk.send(busy, ["ctrl+enter", "ctrl+enter"])[0], 400)
            self.assertEqual(mk.send(busy, ["esc", "ctrl+enter"])[0], 400)
            self.assertEqual(mk.send(dict(busy, status="等确认"), ["ctrl+enter"])[0], 409)
        run.assert_not_called()

    def test_unified_send_now_dispatches_plugin_keys_for_all_ai_tools(self):
        """统一 send_now 入口：按各 AI 插件声明的 SEND_NOW_KEY 派发对应按键，未知工具拒绝。"""
        expected = {
            "claude": ["ctrl+enter"],
            "agy": ["alt+m"],
            "codex": ["up", "enter"],
            "pi": ["enter"],
            "opencode": ["enter"],
        }
        for agent, want in expected.items():
            run = ok()
            with mock.patch.object(mk.subprocess, "run", run):
                self.assertEqual(mk.send({"id": "w1:p1", "agent": agent, "status": "在跑"}, ["send_now"])[0], 202, agent)
            self.assertEqual(run.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", *want], agent)
        with mock.patch.object(mk.subprocess, "run") as run:
            self.assertEqual(mk.send({"id": "w1:p1", "agent": None, "status": "在跑"}, ["send_now"])[0], 403)
        run.assert_not_called()

    def test_rejects_outside_whitelist(self):
        for keys in (["enter"], ["ctrl+u"], ["ctrl+c"], ["a"], ["0"], ["10"], ["esc", "enter"], [], ["esc"] * 5, "esc", [1], ["esc; rm"], ["Esc"]):
            with mock.patch.object(mk.subprocess, "run") as run:
                self.assertEqual(mk.send(PANE, keys)[0], 400, keys)
            run.assert_not_called()

    def test_only_claude_and_existing(self):
        with mock.patch.object(mk.subprocess, "run") as run:
            self.assertEqual(mk.send(None, ["esc"])[0], 404)
            self.assertEqual(mk.send({**PANE, "agent": "codex"}, ["esc"])[0], 403)
            self.assertEqual(mk.send({**PANE, "agent": None}, ["esc"])[0], 403)
        run.assert_not_called()

    def test_refused_while_blocked_on_a_prompt(self):
        with mock.patch.object(mk.subprocess, "run") as run:  # 确认框上的 shift+tab / 数字键会替用户做选择，必须走 choose 的复核
            for k in (["shift+tab"], ["esc"], ["1"], ["up"]):
                self.assertEqual(mk.send({**PANE, "status": "等确认"}, k)[0], 409)
        run.assert_not_called()

    def test_herdr_failures(self):
        with mock.patch.object(mk.subprocess, "run", return_value=mock.Mock(returncode=1)):
            self.assertEqual(mk.send(PANE, ["esc"])[0], 502)
        with mock.patch.object(mk.subprocess, "run", side_effect=OSError):
            self.assertEqual(mk.send(PANE, ["esc"])[0], 502)

    def test_parse_body(self):
        self.assertEqual(mk.parse({"key": "esc"}), ["esc"])
        self.assertEqual(mk.parse({"seq": ["esc", "esc"]}), ["esc", "esc"])
        for bad in ({}, {"key": 1}, {"key": "esc", "seq": ["esc"]}, {"keys": ["esc"]}, {"seq": "esc"}, [], None, {"key": "esc", "x": 1}):
            self.assertIsNone(mk.parse(bad), bad)


class TestKeyPost(R.TestPost):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [PANE])])
        p.start()
        self.addCleanup(p.stop)
        self.run = ok()
        q = mock.patch.object(mk.subprocess, "run", self.run)
        q.start()
        self.addCleanup(q.stop)
        self.k = "/s/w1%3Ap1/key"

    def test_ok(self):
        self.assertEqual(self.post(self.k, '{"key": "shift+tab"}')[0], 202)
        self.assertEqual(self.run.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", "shift+tab"])
        self.assertEqual(self.post(self.k, '{"seq": ["esc", "esc"]}')[0], 202)

    def test_guards_before_send(self):
        self.assertEqual(self.post(self.k, '{"key": "esc"}', token=None)[0], 403)
        self.assertEqual(self.post(self.k, '{"key": "esc"}', origin="http://evil.com")[0], 403)
        self.assertEqual(self.post(self.k, '{"key": "esc"}', token="bad")[0], 403)
        self.assertEqual(self.post(self.k, '{"key": "enter"}')[0], 400)
        self.assertEqual(self.post(self.k, '{"key": "esc"', )[0], 400)
        self.assertEqual(self.post(self.k, '{"key": "esc", "pad": "' + "x" * 300 + '"}')[0], 400)
        self.assertEqual(self.post("/s/w9%3Ap9/key", '{"key": "esc"}')[0], 404)
        self.assertEqual(self.post("/s/..%2f/key", '{"key": "esc"}')[0], 404)
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
