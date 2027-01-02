"""mirror_push 单测：自己的开关（--push 默认关、60 秒冷却）、Bark 地址与正文、没 key 不推；
推送时机与去重走 mirror_bark_event，所以和 Bark 那条链同时开启也只推一次。Bark 一律 mock。"""
import json, os, unittest
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit

from tests import test_mirror_remote as R  # noqa: F401  确保 scripts 目录在 sys.path
import tower_plugins.notify.mirror_bark_event as ev
import tower_plugins.notify.mirror_push as mp


def g(*ps):
    return [("Tower", [dict(id=i, name=f"#{i} 名", status=s) for i, s in ps])]


class TestChanges(unittest.TestCase):
    def test_first_round_silent(self):
        now, hits = mp.changes({}, g(("w1:p1", "等确认"), ("w1:p2", "做完")))
        self.assertEqual(hits, [])
        self.assertEqual(now, {"w1:p1": "等确认", "w1:p2": "做完"})

    def test_transitions(self):
        prev = {"a": "在跑", "b": "在跑", "c": "空闲", "d": "等确认", "e": "做完"}
        _, hits = mp.changes(prev, g(("a", "等确认"), ("b", "做完"), ("c", "做完"), ("d", "等确认"), ("e", "做完")))
        self.assertEqual([(p["id"], k) for p, k in hits], [("a", "等确认"), ("b", "做完")])


class Shared(unittest.TestCase):
    """两条链共用判定与去重：同一件事只推一次，判定不靠 pane 状态抖动。"""

    def setUp(self):
        import tempfile
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        from pathlib import Path
        self.status = Path(self.d.name) / "status"
        self.status.mkdir()
        self.notified = Path(self.d.name) / "bark-notified.json"
        p = mock.patch.dict(os.environ, {"TOWER_BOARD_STATUS_DIR": str(self.status),
                                         "TOWER_BARK_NOTIFIED": str(self.notified)})
        p.start(); self.addCleanup(p.stop)
        ev.reset_memory()
        self.tp = Path(self.d.name) / "s1.jsonl"
        self.tp.write_text(json.dumps({"type": "assistant", "uuid": "a1", "message": {
            "role": "assistant", "content": [{"type": "text", "text": "AWAITING:\n1. 你拍 A/B"}]}}, ensure_ascii=False) + "\n")
        (self.status / "s1.json").write_text(json.dumps(
            {"state": "等用户", "awaiting": "你拍 A/B", "awaiting_at": "2026-10-17T10:00:01"}, ensure_ascii=False))
        self.p = mock.patch.object(ev.tr, "transcript_path", lambda pane: str(self.tp))
        self.p.start(); self.addCleanup(self.p.stop)
        self.pane = {"id": "w1:p1", "name": "#7 测试", "sid": "s1", "status": "在跑"}

    def test_push_picks_the_shared_event(self):
        event = ev.pick(self.pane)
        self.assertEqual(event.kind, "等用户")
        self.assertIn("你拍 A/B", event.body)

    def test_both_chains_claim_same_event_once(self):
        """同一条会话、两条链都开：先 claim 的推，后 claim 的跳过。"""
        event = ev.pick(self.pane)
        self.assertTrue(ev.claim(event, 1000))
        self.assertFalse(ev.claim(event, 1000))   # 第二条链拿同一个指纹

    def test_loop_skips_when_quiet(self):
        sent = []
        state = {"prev": {}, "last": {"w1:p1": 1000.0}}
        mp.tick(state, "http://h", groups=[("T", [self.pane])], sendfn=lambda *a: sent.append(a), now=1001)
        self.assertEqual(sent, [])   # 60 秒冷却内不再推

    def test_loop_pushes_once_then_skips_dedupe(self):
        sent = []
        state = {"prev": {}, "last": {}}
        for now in (1000, 1100):
            mp.tick(state, "http://h", groups=[("T", [self.pane])], sendfn=lambda *a: sent.append(a), now=now)
        self.assertEqual(len(sent), 1)
        self.assertIn("你拍 A/B", sent[0][4])


class TestSend(unittest.TestCase):
    def test_url(self):
        with mock.patch.object(mp.tg_bark, "_load_key", return_value="KEY"), \
             mock.patch.object(mp.tg_bark, "_urlopen") as op:
            mp.send({"id": "w3J:p35", "name": "#8 iPad/看板"}, mp.WAIT, "http://192.168.1.20:8792")
        u = urlsplit(op.call_args[0][0])
        self.assertEqual(u.netloc, "api.day.app")
        self.assertEqual([unquote(x) for x in u.path.split("/")[1:]], ["KEY", "#8 iPad/看板", "等你确认，点开处理"])
        q = parse_qs(u.query)
        self.assertEqual(q["url"], ["towermirror://open?path=%2Fs%2Fw3J%3Ap35"])
        self.assertEqual(q["level"], ["timeSensitive"])

    def test_web_url(self):
        with mock.patch.object(mp.tg_bark, "_load_key", return_value="KEY"), \
             mock.patch.object(mp.tg_bark, "_urlopen") as op:
            mp.send({"id": "w3J:p35", "name": "x"}, mp.DONE, "http://192.168.1.20:8792", "web")
        self.assertEqual(parse_qs(urlsplit(op.call_args[0][0]).query)["url"], ["http://192.168.1.20:8792/s/w3J%3Ap35"])

    def _body(self, kind, text=""):
        with mock.patch.object(mp.tg_bark, "_load_key", return_value="KEY"), \
             mock.patch.object(mp.tg_bark, "_urlopen") as op:
            mp.send({"id": "a", "name": "x"}, kind, "http://h", "app", text)
        return unquote(urlsplit(op.call_args[0][0]).path.split("/")[3])

    def test_bodies(self):
        self.assertEqual(self._body(mp.WAIT, "Bash command\n  rm -rf  build " + "x" * 80), ("Bash command rm -rf build " + "x" * 80)[:40])
        self.assertEqual(self._body(mp.WAIT, "password=hunter2 ok"), "password=*** ok")
        self.assertEqual(self._body("等用户", "要不要删"), "等你拍板：要不要删")
        self.assertEqual(self._body(mp.DONE), "做完了")
        self.assertEqual(self._body("approval", ""), "等你确认，点开处理")

    def test_no_key(self):
        with mock.patch.object(mp.tg_bark, "_load_key", return_value=None), \
             mock.patch.object(mp.tg_bark, "_urlopen") as op:
            mp.send({"id": "a", "name": "x"}, mp.DONE, "http://h")
        op.assert_not_called()

    def test_fail_quiet(self):
        with mock.patch.object(mp.tg_bark, "_load_key", return_value="K"), \
             mock.patch.object(mp.tg_bark, "_urlopen", side_effect=OSError):
            mp.send({"id": "a", "name": "x"}, mp.DONE, "http://h")


if __name__ == "__main__":
    unittest.main()
