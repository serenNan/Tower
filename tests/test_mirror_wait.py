"""对话页长轮询：token 变化、since 未变时等待、超时、并发上限、subagent 页同样处理。herdr 一律 mock。"""
import json, threading, unittest
from unittest import mock

from tests.test_mirror_ctl import Ctl
from tests.test_mirror_wait_clock import Clock
import tower_app.features.web.chat.mirror_sessions_ui as mirror_sessions_ui
import tower_app.features.web.core.mirror_approve as mirror_approve
import tower_app.features.web.core.mirror_wait as w


class TestHold(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(Clock().patch(w))

    def test_unchanged_waits_until_timeout(self):
        tok = mock.Mock(return_value="a" * 16)
        w.hold("k1", "a" * 16, 1, tok, step=0.05)
        self.assertEqual(self.clock.monotonic(), 1)
        self.assertAlmostEqual(sum(self.clock.sleeps), 1)
        self.assertGreater(tok.call_count, 1)
        self.assertEqual(w._n["k1"], 0)

    def test_changed_returns_immediately_and_changes_mid_wait(self):
        w.hold("k2", "a" * 16, 5, lambda: "b" * 16, step=0.05)
        self.assertEqual(self.clock.sleeps, [])
        box = ["a" * 16]
        self.clock.call_later(0.3, lambda: box.__setitem__(0, "c" * 16))
        w.hold("k2", "a" * 16, 5, lambda: box[0], step=0.05)
        self.assertAlmostEqual(self.clock.monotonic(), 0.3)
        self.assertEqual(box[0], "c" * 16)

    def test_no_since_or_zero_secs_never_waits(self):
        tok = mock.Mock(return_value="a" * 16)
        w.hold("k3", "", 5, tok, step=0.05)
        w.hold("k3", "a" * 16, 0, tok, step=0.05)
        tok.assert_not_called()
        self.assertEqual(self.clock.sleeps, [])

    def test_concurrency_limit_per_key(self):
        ready, release = threading.Barrier(w.LIMIT + 1, timeout=5), threading.Event()
        def blocked():
            ready.wait()
            release.wait(5)
            return "b" * 16
        ts = [threading.Thread(target=w.hold, args=("k4", "a" * 16, 2, blocked)) for _ in range(w.LIMIT)]
        try:
            for x in ts:
                x.start()
            ready.wait()  # 确认 LIMIT 个请求都已占位，不靠 sleep 猜线程是否启动
            self.assertEqual(w._n["k4"], w.LIMIT)
            tok = mock.Mock(return_value="a" * 16)
            w.hold("k4", "a" * 16, 5, tok)
            tok.assert_not_called()
            self.assertEqual(self.clock.sleeps, [])
            w.hold("k5", "a" * 16, 1, tok, step=0.05)  # 别的 key 不受影响
            self.assertEqual(self.clock.monotonic(), 1)
        finally:
            release.set()
            for x in ts:
                x.join(5)
        self.assertFalse(any(x.is_alive() for x in ts))
        self.assertEqual(w._n.get("k4", 0), 0)

    def test_params(self):
        self.assertEqual(w.params("/s/x/m?wait=99&since=" + "a" * 16), (w.MAXW, "a" * 16))
        self.assertEqual(w.params("/s/x/m?wait=abc&since=zz"), (0, ""))
        self.assertEqual(w.params("/s/x/m"), (0, ""))


class TestToken(unittest.TestCase):
    """长轮询 token 要覆盖任务清单文件：todo_write 改了清单，页面得立刻拿到新卡片。"""

    def setUp(self):
        import os, tempfile
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TODOS_DIR": self.tmp}))
        self.enterContext(mock.patch("tower_plugins.ai_codex.history.stamp", return_value=""))
        self.enterContext(mock.patch("tower_plugins.ai_codex.owned.stamp", return_value=""))
        self.enterContext(mock.patch.object(w, "transcript_path", return_value=None))
        self.enterContext(mock.patch.object(w.time, "time", return_value=1000.0))
        self.pane = {"id": "w1:p1", "agent": "claude", "sid": "sid1"}

    def write(self, todos):
        import json
        from pathlib import Path
        Path(self.tmp, "sid1.json").write_text(json.dumps(
            {"session": "sid1", "updated": 1, "todos": todos}, ensure_ascii=False), encoding="utf-8")

    def test_todo_write_changes_token(self):
        before = w.token(self.pane, "st1")
        self.assertRegex(before, r"^[0-9a-f]{16}$")
        self.write([{"content": "读代码", "status": "completed"}])
        self.assertNotEqual(w.token(self.pane, "st1"), before)  # 清单变了 -> 唤醒，不用等 30 秒桶
        self.assertEqual(w.token(self.pane, "st1"), w.token(self.pane, "st1"))  # 没再变就是稳定的

    def test_transcript_change_still_changes_token(self):
        st = self.enterContext(mock.patch.object(w, "_st", return_value="1-2"))
        self.enterContext(mock.patch.object(w, "transcript_path", return_value="/tmp/f.jsonl"))
        a = w.token(self.pane, "st1")
        st.return_value = "3-4"
        self.assertNotEqual(w.token(self.pane, "st1"), a)


class TestStatuses(unittest.TestCase):
    def test_awaiting_text_change_in_any_pane_changes_the_token_input(self):
        import os, tempfile
        from pathlib import Path
        g = [("g", [{"id": "w1:p1", "status": "空闲", "sid": "sa"}])]
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"TOWER_BOARD_STATUS_DIR": d, "TOWER_TASKS_FILE": d + "/t.json"}):
            fn = lambda: g
            a = w.statuses(fn, ttl=0)
            Path(d, "sa.json").write_text('{"awaiting": "用户批"}')  # 状态没变，只是在等文字变了：排序会变，必须唤醒
            b = w.statuses(fn, ttl=0)
            Path(d, "t.json").write_text("{}")
            c = w.statuses(fn, ttl=0)
        self.assertEqual(len({a, b, c}), 3)
        self.assertTrue(a.startswith("w1:p1=空闲/sa|"))


class TestWaitRoute(Ctl):
    def setUp(self):
        super().setUp()
        w._c[:] = [0.0, None, ""]
        self.clock = self.enterContext(Clock().patch(w))

    def timed(self, q):
        t = self.clock.monotonic()
        d = json.loads(self.req("GET", "/s/w1%3Ap1/m" + q)[1])
        return d, self.clock.monotonic() - t

    def test_feed_has_token_and_unchanged_since_waits_then_returns(self):
        tok = self.feed()["tok"]
        self.assertRegex(tok, r"^[0-9a-f]{16}$")
        d, dt = self.timed(f"?wait=1&since={tok}")
        self.assertEqual(dt, 1)  # 受控时钟走到截止点，token 仍未变化
        self.assertAlmostEqual(sum(self.clock.sleeps), 1)
        self.assertEqual(d["tok"], tok)
        self.assertNotIn("msgs", d)  # 超时仍走原等待语义，只省略未变化的消息

    def test_transcript_change_returns_immediately_with_new_message(self):
        tok = self.feed()["tok"]
        self.clock.call_later(0.4, lambda: self.say("assistant", "实时来的一句", "tz"))
        d, dt = self.timed(f"?wait=10&since={tok}")
        self.assertAlmostEqual(dt, 2 * w.STEP)
        self.assertNotEqual(d["tok"], tok)
        self.assertIn("实时来的一句", d["msgs"][-1]["html"])
        self.assertTrue(d["msgs"][-1]["v"])

    def test_stale_since_and_missing_since_do_not_wait(self):
        self.assertEqual(self.timed("?wait=10&since=" + "0" * 16)[1], 0)
        self.assertEqual(self.timed("?wait=10")[1], 0)
        self.assertEqual(self.clock.sleeps, [])

    def test_status_change_wakes(self):
        import mirror_server as srv
        real = srv.sess.sessions
        flip = {"on": False}
        def fake(*a, **k):
            g = real(*a, **k)
            if flip["on"]:
                g[0][1][0] = {**g[0][1][0], "status": "等确认", "line": "old", "line_label": "等你点选"}  # 真实链路里 annotate 随状态重算整线
            return g
        with mock.patch.object(srv.sess, "sessions", fake), mock.patch.object(mirror_approve, "read_screen", return_value=None):
            w._c[:] = [0.0, None, ""]
            first = self.feed()
            tok = first["tok"]
            self.clock.call_later(0.4, lambda: flip.__setitem__("on", True))
            d, dt = self.timed(f"?wait=10&since={tok}")
        self.assertAlmostEqual(dt, 4 * w.STEP)  # 状态缓存 1 秒后失效
        self.assertNotEqual(d["tok"], tok)
        self.assertEqual(d["status"], "等确认")
        self.assertNotEqual(d["side"], first["side"])
        self.assertNotIn("msgs", d)


class TestAgentWait(Ctl):
    def setUp(self):
        super().setUp()
        self.clock = self.enterContext(Clock().patch(w))
        w._c[:] = [0.0, None, ""]
        sub = self.f.with_suffix("") / "subagents"
        sub.mkdir(parents=True)
        self.af = sub / "agent-a1b2c3d4e5.jsonl"
        self.af.write_text(json.dumps({"type": "user", "isSidechain": True, "timestamp": "a1", "message": {"role": "user", "content": "任务"}}) + "\n")
        self.A = "/s/w1%3Ap1/a/a1b2c3d4e5/m"

    def get(self, q=""):
        t = self.clock.monotonic()
        d = json.loads(self.req("GET", self.A + q)[1])
        return d, self.clock.monotonic() - t

    def test_agent_feed_waits_and_wakes_on_append(self):
        tok = self.get()[0]["tok"]
        d, dt = self.get(f"?wait=1&since={tok}")
        self.assertEqual(dt, 1)
        self.assertEqual(d["tok"], tok)
        def add():
            with open(self.af, "a") as fh:
                fh.write(json.dumps({"type": "assistant", "isSidechain": True, "timestamp": "a2", "message": {"role": "assistant", "content": [{"type": "text", "text": "新进展"}]}}) + "\n")
        self.clock.call_later(0.4, add)
        d, dt = self.get(f"?wait=10&since={tok}")
        self.assertAlmostEqual(dt, 2 * w.STEP)
        self.assertNotEqual(d["tok"], tok)
        self.assertIn("新进展", d["msgs"][-1]["html"])


class TestFrontend(unittest.TestCase):
    def test_loop_replaces_fixed_interval(self):
        js = mirror_sessions_ui.JS
        self.assertNotIn("setInterval(poll,5000)", js)
        for k in ("wait=20&since=", "AbortController", "visibilitychange", "pageshow", '"online"', "[2000,5000,10000]"):
            self.assertIn(k, js)


if __name__ == "__main__":
    unittest.main()
