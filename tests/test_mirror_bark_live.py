"""会话其实还在跑就不该弹通知；接着跑了、确认框没了，列表里那条要撤掉。用真实格式的会话记录，不联网。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.notify.mirror_bark as bark  # noqa: E402
import tower_plugins.notify.mirror_bark_line as bl  # noqa: E402
import tower_plugins.notify.mirror_bark_live as live  # noqa: E402
import tower_app.features.web.home.line_status as ls  # noqa: E402

ev, inbox = live.ev, live.inbox
PEER = '<cross-session-message from-name="部署台">部好了</cross-session-message>'
DONE = "<task-notification><task-id>a</task-id><status>completed</status></task-notification>"


def at(minute, second=0):
    return f"2026-12-22T10:{minute:02}:{second:02}.000Z"


def stamp(minute, second=0):
    return live.datetime.fromisoformat(at(minute, second)).timestamp()


def said(role, text, when, **kw):
    return {"type": role, "uuid": when, "timestamp": when, "message": {"role": role, "content": [{"type": "text", "text": text}]}, **kw}


def call(when, uid="t1"):
    return {"type": "assistant", "uuid": when, "timestamp": when,
            "message": {"role": "assistant", "content": [{"type": "tool_use", "id": uid, "name": "Bash", "input": {}}]}}


def result(when, uid="t1"):
    return {"type": "user", "uuid": when, "timestamp": when,
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": uid, "content": "ok"}]}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "sid.jsonl"
        env = dict(TOWER_BARK_PANES="bark.json", TOWER_DESKTOP_PANES="desktop.json", TOWER_BARK_NOTIFIED="notified.json",
                   TOWER_NOTIFY_INBOX="inbox.json", TOWER_BOARD_STATUS_DIR="status", TOWER_MIRROR_ROOT="root")
        self.enterContext(mock.patch.dict(os.environ, {key: str(self.tmp / name) for key, name in env.items()}))
        self.enterContext(mock.patch.object(ev.tr, "transcript_path", return_value=str(self.path)))
        for name in ("_ghosts", "_OPEN", "_ASKED"):
            self.enterContext(mock.patch.object(live, name, {}))
        self.enterContext(mock.patch.object(live, "pulled", set()))
        self.enterContext(mock.patch.object(ev, "prompt", side_effect=lambda pane: self.box))
        self.box = "删掉？"   # 屏幕上的确认框
        ev.reset_memory()
        self.pane = {"id": "L", "name": "#4 x", "agent": "claude", "sid": "sid", "status": "做完", "workspace_id": "w", "tab_id": "t"}

    def write(self, *rows):
        self.path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


class TestLive(Base):
    def test_busy(self):
        reply = said("assistant", "好了", at(1))
        for rows, want in (([reply], False), ([reply, said("user", PEER, at(2))], True), ([reply, said("user", DONE, at(2))], True),
                           ([reply, call(at(2))], True), ([reply, call(at(2)), result(at(3))], True), ([said("user", "在吗", at(1))], False)):
            with self.subTest(rows=rows):
                self.write(*rows)
                self.assertEqual(live.busy(self.pane), want)
        self.path.unlink()
        self.assertFalse(live.busy(self.pane))   # 读不到记录：不拦

    def test_asked_at_counts_only_the_user(self):
        self.write(said("user", "登", at(1)), said("user", DONE, at(2)), said("user", PEER, at(3), isMeta=False),
                   said("user", "接着上文", at(4), isCompactSummary=True), said("user", "<command-name>/model</command-name>", at(5)))
        self.assertEqual(live.asked_at(self.pane), at(1))
        self.write(said("user", "登", at(1)), said("user", "那再查一下", at(6)))
        self.assertEqual(live.asked_at(self.pane), at(6))

    def test_vanished_prompt_is_a_ghost(self):
        """回放 #M：确认框 19:03:14 超时消失，19:03:17 状态还没刷新，又弹了一次「等你确认」。"""
        self.pane["status"] = ev.APPROVAL
        self.write(said("user", "删掉", at(1)), call(at(2)), result(at(4)))
        self.assertTrue(live.ghost(self.pane, 100))
        self.assertFalse(live.ghost(self.pane, 110))    # 下一轮还在等：信它（后台子代理弹的框，记录里就看不到）
        self.assertTrue(live.ghost(self.pane, 500))     # 隔了很久又见到：重新算
        for rows in ([call(at(2))], [call(at(2)), call(at(2, 1), "t2"), result(at(3))]):   # 真有没批的调用，含一次叫了两个
            self.write(said("user", "删掉", at(1)), *rows)
            self.assertFalse(live.ghost(self.pane, 1000))
        self.assertFalse(live.ghost(dict(self.pane, agent="codex"), 2000))

    def test_prompt_gone_from_screen_is_a_ghost_while_another_call_runs(self):
        """回放 #M：同时叫了两个，第一个的框 22:12:17.86 自动拒绝，第二个 .99 才有结果，夹缝里又弹了一次。"""
        self.pane["status"], self.box = ev.APPROVAL, ""
        self.write(said("user", "查一下", at(1)), call(at(2)), call(at(2, 1), "t2"), result(at(4)))
        self.assertTrue(live.ghost(self.pane, 100))
        self.assertFalse(live.ghost(self.pane, 110))   # 屏幕一直读不出框、状态一直在等：信状态


class TestPrune(Base):
    def item(self, kind="待你指示"):
        inbox.add("L", "#4 x", kind, "待你指示：你拍 A/B")
        data = json.loads((self.tmp / "inbox.json").read_text())
        data[0]["ts"] = stamp(1, 10)
        (self.tmp / "inbox.json").write_text(json.dumps(data))

    def left(self, status):
        live.prune({"L": dict(self.pane, status=status)})
        return len(inbox.items())

    def test_running_again_withdraws_the_item(self):
        reply = said("assistant", "AWAITING: 你拍 A/B", at(1))
        for rows in ([said("user", PEER, at(2))], [said("user", "选 A", at(2)), said("assistant", "我先看看", at(3))]):
            with self.subTest(rows=rows):
                inbox.post({"op": "clear"}), self.item()
                self.write(reply)
                self.assertEqual(self.left("做完"), 1)
                self.write(reply, *rows)
                self.assertEqual(self.left("在跑"), 0)
                self.assertIn("L", live.pulled)

    def test_compaction_does_not_withdraw(self):
        """停了快一小时会自动压缩一次，状态也显示在跑，但没有新的一轮：等你拍的事不能丢。"""
        self.item()
        self.write(said("assistant", "AWAITING: 你拍 A/B", at(1)), said("user", "接着上文", at(55), isCompactSummary=True))
        self.assertEqual(self.left("在跑"), 1)

    def test_answered_prompt_is_withdrawn(self):
        self.item("approval")
        self.write(said("user", "删掉", at(1)), call(at(1, 5)))
        self.assertEqual((self.left(ev.APPROVAL), self.left("空闲")), (1, 1))   # 框还开着，状态抖一下不撤
        self.assertEqual(self.left("在跑"), 0)
        self.item("approval")
        self.write(said("user", "删掉", at(1)), call(at(1, 5)), result(at(2)))
        self.assertEqual(self.left("空闲"), 0)

    def test_other_or_missing_pane_is_untouched(self):
        self.item()
        live.prune({"X": dict(self.pane, id="X", status="在跑")})
        self.assertEqual(len(inbox.items()), 1)

    def test_closed_window_withdraws_the_item(self):
        """回放 #D：窗口 10:10 关掉了，铃铛列表里那条一直留着，点进去是个已经没了的会话。"""
        desktop = "codex:01a29ed2-e87f-7803-b477-4d2c2e0374bc"   # Codex 桌面版会话，本来就没有窗口
        def left(listed, panes):
            inbox.post({"op": "clear"})
            for pane in ("w3J:p320", "w3J:p33T", desktop):
                inbox.add(pane, "#D", "待你指示", "待你指示：x")
            out = None if listed is None else json.dumps({"result": {"panes": [{"pane_id": p} for p in listed]}})
            with mock.patch.object(live.pb, "_herdr", return_value=out) as herdr:
                live.prune({p: dict(self.pane, id=p) for p in panes})
            return {item["pane"] for item in inbox.items()}, herdr.call_count
        every = {"w3J:p320", "w3J:p33T", desktop}
        live.pulled.add("w3J:p320")
        self.assertEqual(left(["w3J:p33T"], ["w3J:p33T"]), ({"w3J:p33T", desktop}, 1))
        self.assertNotIn("w3J:p320", live.pulled)
        self.assertEqual(left(["w3J:p320", "w3J:p33T"], ["w3J:p33T"]), (every, 1))   # 窗口还在，只是 Agent 在重启
        for listed in (None, []):   # herdr 读不到：不当成全关了
            self.assertEqual(left(listed, []), (every, 1))
        self.assertEqual(left(["w3J:p33T"], ["w3J:p320", "w3J:p33T"])[1], 0)   # 都看得到：不多问一次


class TestWholeTick(Base):
    def test_ghost_prompt_never_reaches_the_user(self):
        for tasks in ({"L": {}}, {}):   # 台账线、常驻台两条链
            with self.subTest(tasks=tasks), mock.patch.object(bl, "_boot", [0]), mock.patch.object(bl, "_done", {}), \
                    mock.patch.object(bl, "_latest", {}), mock.patch.dict(bark._STATE, clear=True), \
                    mock.patch.object(bl.desktop, "notify") as send, mock.patch.object(ev, "_approval_key", return_value="删掉？"):
                ls.reset(), ev.reset_memory(), (self.tmp / "notified.json").unlink(missing_ok=True)
                def tick(now, status):
                    groups = [("s", [dict(self.pane, status=status)])]
                    ls.annotate(groups, tasks, now=now, bg=lambda p: {})
                    bark.tick(now=now, notify=lambda *a: None, groups=groups)
                    return send.call_count
                self.write(said("user", "删掉", at(1)), call(at(2)), result(at(4)))
                tick(1000, "在跑")
                self.assertEqual(tick(1040, ev.APPROVAL), 0)
                self.assertEqual(tick(1050, "在跑"), 0)
                self.write(said("user", "删掉", at(1)), call(at(5), "t2"))
                self.assertEqual(tick(1060, ev.APPROVAL), 1)   # 真弹了框，立刻通知


if __name__ == "__main__":
    unittest.main()
