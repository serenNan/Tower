"""mirror_server POST 链路单测：真镜像服务（随机端口），跳到会话的 herdr / open 全 mock，不碰 8792。"""
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mirror_server import KEY, Base, srv  # noqa: E402

remote = srv.remote


class TestPost(Base):
    def setUp(self):
        super().setUp()
        self.ran, self.broken = [], None  # 跑过的命令；要让哪条命令失败
        p = mock.patch.object(remote, "_run", side_effect=self.fake_run)
        p.start()
        self.addCleanup(p.stop)
        self.csrf = srv.csrf(KEY)

    def fake_run(self, *args):
        self.ran.append(args)
        if self.broken and args[:len(self.broken)] == self.broken:
            return None
        return json.dumps({"result": {"panes": [{"pane_id": "w3J:p2A"}]}}) if args[:3] == ("herdr", "pane", "list") else ""

    def post(self, path="/focus", body='{"pane": "w3J:p2A"}', origin="ok", token="ok", **hdr):
        if origin: hdr["Origin"] = "http://" + self.host if origin == "ok" else origin
        if token: hdr["X-Board-Token"] = self.csrf if token == "ok" else token
        hdr["Content-Type"] = "application/json"
        import http.client
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request("POST", path, body=body, headers=hdr)
        r = c.getresponse()
        out = r.status, r.read().decode()
        self.last_hdr = dict(r.getheaders())
        c.close()
        return out

    def test_focus_ok(self):
        self.assertEqual(self.post(), (200, "ok"))
        self.assertEqual(self.ran, [("herdr", "pane", "list"), ("herdr", "agent", "focus", "w3J:p2A"), ("open", "-a", "Ghostty")])

    def test_origin_case_insensitive(self):
        self.assertEqual(self.post(origin="HTTP://" + self.host.upper())[0], 200)

    def test_rejections(self):
        self.assertEqual(self.post(origin=None)[0], 403)
        self.assertEqual(self.post(origin="http://evil.com")[0], 403)
        self.assertEqual(self.post(token="wrong")[0], 403)
        self.assertEqual(self.post(token=None)[0], 403)
        self.assertEqual(self.post(Host="evil.example")[0], 404)
        self.assertEqual(self.post("/x")[0], 404)
        self.assertEqual(self.post("/open?k=" + KEY, token=None)[0], 403)  # 带 ?k= 也免不了 CSRF
        self.assertEqual(self.post("/focus?k=" + KEY, token=None)[0], 403)
        self.assertEqual(self.ran, [])

    def test_missing_key_503(self):
        self.keyf.unlink()
        self.assertEqual(self.post()[0], 503)

    def test_bad_body_400(self):
        for b in ("x" * 1100, "not json", "[1]", '{"task": 1, "pane": "a"}', '{"foo": 1}', "{}", ""):
            self.assertEqual(self.post(body=b)[0], 400, b[:20])
        self.assertEqual(self.ran, [])

    def test_pane_not_listed_never_focuses(self):
        self.assertEqual(self.post(body='{"pane": "w3J:p9Z"}')[0], 404)
        self.assertEqual(self.ran, [("herdr", "pane", "list")])

    def test_bad_pane_runs_nothing(self):
        for body in ('{"pane": "x; rm -rf /"}', '{"pane": 1}', '{"pane": "--help"}', '{"task": 1}'):
            self.assertEqual(self.post(body=body)[0], 400, body)
        self.assertEqual(self.ran, [])

    def test_herdr_failure_502_and_terminal_untouched(self):
        for broken in (("herdr", "pane", "list"), ("herdr", "agent", "focus")):
            self.ran, self.broken = [], broken
            self.assertEqual(self.post()[0], 502, broken)
            self.assertNotIn(("open", "-a", "Ghostty"), self.ran)

    def test_timeout_and_bad_output(self):
        for effect, code in ((subprocess.TimeoutExpired(["herdr", "pane", "list"], 5), 504), (OSError("no herdr"), 502), (["not json"], 502),
                             (['{"result": {"panes": [null]}}'], 502), (["[]"], 502)):
            with mock.patch.object(remote, "_run", side_effect=effect), mock.patch.object(sys, "stderr", io.StringIO()):
                self.assertEqual(self.post()[0], code, effect)

    def test_forward_rejects_other_path(self):
        self.assertEqual(remote.forward("/x", b"{}")[0], 404)
        self.assertEqual(remote.forward("/open", b'{"task": 1}')[0], 404)


class TestRun(unittest.TestCase):
    def test_failure_is_logged_with_exit_code(self):
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            self.assertIsNone(remote._run("sh", "-c", "echo boom >&2; exit 3"))
        self.assertIn("exit=3 boom", err.getvalue())
        self.assertEqual(remote._run("echo", "hi"), "hi\n")


if __name__ == "__main__":
    unittest.main()


class TestSay(TestPost):
    """手机回复 /s/<pane>/send：校验同按钮，herdr 一律 mock。"""
    def setUp(self):
        super().setUp()
        p = mock.patch.object(srv.sess, "sessions", return_value=[("一号", [{"id": "w1:p1", "sid": "sid-1"}])])
        p.start()
        self.addCleanup(p.stop)

    def run_ok(self, *a, **k):
        self.calls.append(a[0])
        return mock.Mock(returncode=0, stdout="", stderr="")

    def test_send_ok(self):
        self.calls = []
        with mock.patch.object(srv.sess.subprocess, "run", self.run_ok):
            self.assertEqual(self.post("/s/w1%3Ap1/send", json.dumps({"text": " 你好 "})), (202, "已投递终端·待确认"))
        self.assertEqual(self.calls, [["herdr", "agent", "prompt", "w1:p1", "你好"]])

    def test_send_returns_masked_raw_key(self):
        """带账密的消息：X-Raw 是遮码后的匹配键（跟转写里气泡的 data-raw 同规则），页面据此换掉乐观气泡，不重复显示。"""
        from urllib.parse import unquote
        with mock.patch.object(srv.sess.subprocess, "run", self.run_ok):
            self.calls = []
            self.assertEqual(self.post("/s/w1%3Ap1/send", json.dumps({"text": " 密码：hunter2\n  登录 "}))[0], 202)
        raw = unquote(self.last_hdr["X-Raw"])
        self.assertEqual(raw, "密码：*** 登录")
        self.assertIn(f'data-raw="{raw}"', srv.sess._bubble("me", "", "密码：hunter2\n  登录", "t")[1])
        with mock.patch.object(srv.sess.subprocess, "run", self.run_ok):
            self.post("/s/w1%3Ap1/send", '{"text": "  "}')
        self.assertNotIn("X-Raw", self.last_hdr)

    def test_send_rejections(self):
        self.calls = []
        with mock.patch.object(srv.sess.subprocess, "run", self.run_ok):
            self.assertEqual(self.post("/s/w1%3Ap1/send", '{"text": "x"}', token=None)[0], 403)
            self.assertEqual(self.post("/s/w1%3Ap1/send", '{"text": "x"}', origin="http://evil.com")[0], 403)
            self.assertEqual(self.post("/s/w9%3Ap9/send", '{"text": "x"}')[0], 404)  # 列不到的会话
            self.assertEqual(self.post("/s/w1%3Ap1/send", '{"text": "  "}')[0], 400)
            self.assertEqual(self.post("/s/w1%3Ap1/send", '{"text": "x", "pane": "w2:p2"}')[0], 400)
            self.assertEqual(self.post("/s/w1%3Ap1/send", '{"text": 1}')[0], 400)
            self.assertEqual(self.post("/s/w1%3Ap1/send", json.dumps({"text": "x" * 4001}))[0], 400)
            self.assertEqual(self.post("/s/..%2f/send", '{"text": "x"}')[0], 404)
        self.assertEqual(self.calls, [])

    def test_blocked_409(self):
        out = mock.Mock(returncode=1, stdout='{"error":{"code":"agent_blocked","message":"blocked"}}', stderr="")
        with mock.patch.object(srv.sess.subprocess, "run", return_value=out):
            self.assertEqual(self.post("/s/w1%3Ap1/send", '{"text": "x"}')[0], 409)
