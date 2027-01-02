"""mirror_model_pending 单测：纯内存状态机——按 kind 保留/覆盖、model→effort 顺序、失败可见、换身份不误切、不假成功、trigger 不阻塞。

无副作用：不 import mirror_model_switch（避免连带读屏/herdr），run_one 一律是本文件的桩，不碰终端。
"""
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_model_pending as pend  # noqa: E402

PANE = {"id": "w1:p1", "sid": "s-1", "agent": "claude", "status": "在跑", "name": "#9 测试"}
IDLE = dict(PANE, status="空闲")
IDLE_STATES = ("空闲", "做完")


class Base(unittest.TestCase):
    def setUp(self):
        pend.reset()
        self.addCleanup(pend.reset)
        self.calls = []

    def ok(self, pane, kind, value):
        self.calls.append((kind, value))
        return 200, '{"ok": true}'

    def nope(self, pane, kind, value):
        self.calls.append((kind, value))
        return 502, "Claude 没接受：x"

    def apply(self, pane=IDLE, run_one=None):
        return pend.run(pane, run_one or self.ok, IDLE_STATES)


class TestQueue(Base):
    def test_two_kinds_both_kept(self):
        pend.put(PANE, "model", "opus")
        pend.put(PANE, "effort", "high")
        v = pend.snapshot(PANE)
        self.assertEqual([(i["kind"], i["value"]) for i in v["items"]], [("model", "opus"), ("effort", "high")])
        self.assertEqual(v["when"], "next-turn")

    def test_same_kind_last_choice_wins(self):
        pend.put(PANE, "model", "opus")
        pend.put(PANE, "model", "sonnet")
        v = pend.snapshot(PANE)
        self.assertEqual([(i["kind"], i["value"]) for i in v["items"]], [("model", "sonnet")])

    def test_cancel_clears_all(self):
        pend.put(PANE, "model", "opus")
        pend.put(PANE, "effort", "low")
        self.assertTrue(pend.cancel(PANE))
        self.assertIsNone(pend.snapshot(PANE))
        self.assertFalse(pend.cancel(PANE))

    def test_replaced_drops_one_kind_whether_queued_or_failed(self):
        """用户又直接切了同一类：旧的排队、旧的失败提示都作废，另一类不动。"""
        pend.put(PANE, "model", "opus")
        pend.put(PANE, "effort", "low")
        pend.replaced(PANE, "effort")
        self.assertEqual([i["kind"] for i in pend.snapshot(PANE)["items"]], ["model"])
        self.apply(run_one=self.nope)
        self.assertEqual(pend.snapshot(PANE)["items"][0]["state"], "failed")
        pend.replaced(PANE, "model")
        self.assertIsNone(pend.snapshot(PANE))
        pend.replaced(PANE, "model")  # 本来就没有也不报错

    def test_replaced_also_withdraws_the_one_already_picked_up(self):
        """后台线程已领走、还没写：作废后它能查到，暂缓放回时也不会复活。"""
        pend.put(PANE, "model", "opus")
        seen = []

        def mid(pane, kind, value):
            seen.append(pend.withdrawn(PANE, "model"))
            pend.replaced(PANE, "model")
            seen.append(pend.withdrawn(PANE, "model"))
            return None
        pend.INFLIGHT.add(PANE["id"])
        self.apply(run_one=mid)
        self.assertEqual((seen, pend.snapshot(PANE)), ([False, True], None))
        pend.INFLIGHT.clear()
        self.assertFalse(pend.withdrawn(PANE, "model"))  # 不是后台线程在跑（直接调用）就谈不上作废

    def test_waiting_counts_queued_and_running(self):
        self.assertFalse(pend.waiting(PANE, "model"))
        pend.put(PANE, "model", "opus")
        self.assertTrue(pend.waiting(PANE, "model"))
        self.assertFalse(pend.waiting(PANE, "effort"))
        self.apply(run_one=lambda *a: (self.assertTrue(pend.waiting(PANE, "model")), self.nope(*a))[1])
        self.assertFalse(pend.waiting(PANE, "model"))

    def test_no_intent_means_none(self):
        self.assertIsNone(pend.snapshot(PANE))
        self.assertIsNone(self.apply())
        self.assertEqual(self.calls, [])


class TestOrder(Base):
    def test_model_applied_before_effort(self):
        pend.put(PANE, "effort", "high")
        pend.put(PANE, "model", "opus")
        self.apply()
        self.assertEqual(self.calls, [("model", "opus"), ("effort", "high")])

    def test_effort_incompatible_with_model_stops_and_is_visible(self):
        pend.put(PANE, "model", "opus")
        pend.put(PANE, "effort", "max")

        def run_one(pane, kind, value):
            self.calls.append((kind, value))
            return (200, "{}") if kind == "model" else (502, "Opus 5.5 不支持档位 max")

        v = self.apply(run_one=run_one)
        self.assertEqual(self.calls, [("model", "opus"), ("effort", "max")])
        self.assertEqual([(i["kind"], i["state"]) for i in v["items"]], [("effort", "failed")])
        self.assertIn("不支持", v["items"][0]["error"])

    def test_model_failure_keeps_effort_queued(self):
        pend.put(PANE, "model", "opus")
        pend.put(PANE, "effort", "high")
        v = self.apply(run_one=self.nope)
        self.assertEqual(self.calls, [("model", "opus")])
        self.assertEqual([(i["kind"], i["state"]) for i in v["items"]], [("model", "failed"), ("effort", "queued")])


class TestSupersede(Base):
    """执行期间用户又动手：旧执行的成功/失败只许收自己那一代，新意向必须留下并在下次刷新真正生效（含同值 ABA）。"""

    def start(self, run_one):
        t = threading.Thread(target=pend.run, args=(IDLE, run_one, IDLE_STATES))
        t.start()
        self.addCleanup(t.join, 5)
        return t

    def gated(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def one(pane, kind, value):
            self.calls.append((kind, value))
            started.set()
            release.wait(5)
            return 200, "{}"
        return started, release, one

    def items(self):
        v = pend.snapshot(PANE)
        return [(i["kind"], i["value"], i["state"]) for i in v["items"]] if v else []

    def test_new_value_during_run_applies_next_time(self):
        started, release, one = self.gated()
        pend.put(PANE, "model", "opus")
        t = self.start(one)
        self.assertTrue(started.wait(2))
        pend.put(PANE, "model", "sonnet")  # 执行期间用户又点了 sonnet
        release.set()
        t.join(5)
        self.apply()  # 下一次刷新必须还能应用新意向
        self.assertIn(("model", "sonnet"), self.calls)
        self.assertIsNone(pend.snapshot(IDLE))

    def test_same_value_reselected_during_run_still_runs_again(self):
        """ABA：同一个值执行中撤掉再选回（value 相同、代次不同），旧执行不许把新一代当成自己那份收掉。"""
        started, release, one = self.gated()
        pend.put(PANE, "model", "opus")
        t = self.start(one)
        self.assertTrue(started.wait(2))
        pend.cancel(PANE)
        pend.put(PANE, "model", "opus")
        release.set()
        t.join(5)
        self.apply()
        self.assertEqual(self.calls.count(("model", "opus")), 2)  # 重选那一代真的又跑了一次

    def test_stale_failure_does_not_fail_new_intent(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def one(pane, kind, value):
            self.calls.append((kind, value))
            started.set()
            release.wait(5)
            return 502, "Claude 没接受：x"

        pend.put(PANE, "model", "opus")
        t = self.start(one)
        self.assertTrue(started.wait(2))
        pend.put(PANE, "model", "sonnet")
        release.set()
        t.join(5)
        self.assertEqual(self.items(), [("model", "sonnet", "queued")])  # 新意向不被旧失败染红

    def test_new_kind_added_during_run_is_kept(self):
        started, release, one = self.gated()
        pend.put(PANE, "model", "opus")
        t = self.start(one)
        self.assertTrue(started.wait(2))
        pend.put(PANE, "effort", "high")
        release.set()
        t.join(5)
        self.assertIn(("effort", "high"), self.calls)
        self.assertIsNone(pend.snapshot(IDLE))


class TestIdentity(Base):
    def test_pane_reused_is_not_switched(self):
        for other in (dict(PANE, sid="s-2"), dict(PANE, agent="codex"), dict(PANE, id="w1:p2")):
            pend.reset()
            self.calls.clear()
            pend.put(PANE, "model", "opus")
            pend.run(dict(other, status="空闲"), self.ok, IDLE_STATES)
            self.assertEqual(self.calls, [], other)

    def test_identity_change_while_busy_drops_intent(self):
        pend.put(PANE, "model", "opus")
        pend.run(dict(PANE, sid="s-2"), self.ok, IDLE_STATES)
        self.assertIsNone(pend.snapshot(PANE))
        self.assertEqual(self.calls, [])

    def test_not_idle_does_not_run(self):
        pend.put(PANE, "model", "opus")
        self.assertIsNone(self.apply(PANE))
        self.assertEqual(self.calls, [])
        self.assertEqual(pend.snapshot(PANE)["items"][0]["state"], "queued")


class TestFailure(Base):
    def test_failed_intent_is_not_retried(self):
        pend.put(PANE, "model", "opus")
        self.apply(run_one=self.nope)
        self.calls.clear()
        self.assertIsNone(self.apply())
        self.assertEqual(self.calls, [])

    def test_run_raising_is_failure_not_crash(self):
        def boom(pane, kind, value):
            raise OSError("herdr 没了")

        pend.put(PANE, "model", "opus")
        v = self.apply(run_one=boom)
        self.assertEqual(v["items"][0]["state"], "failed")
        self.assertIn("herdr 没了", v["items"][0]["error"])

    def test_success_leaves_visible_done(self):
        pend.put(PANE, "model", "opus")
        self.assertIsNotNone(self.apply())
        self.assertIsNone(pend.snapshot(IDLE))  # 成功的项收干净，界面靠读回的新值显示


class TestDefer(Base):
    def test_run_one_may_defer_without_dropping(self):
        """执行前复核发现会话忙/换人：run_one 返回 None 表示现在不能跑，意向保持 queued 等下次刷新。"""
        pend.put(PANE, "model", "opus")
        v = pend.run(IDLE, lambda pane, kind, value: None, IDLE_STATES)
        self.assertIsNotNone(v)
        self.assertEqual([(i["kind"], i["state"]) for i in v["items"]], [("model", "queued")])
        self.assertEqual(self.calls, [])


class TestTrigger(Base):
    def test_trigger_needs_idle(self):
        pend.put(PANE, "model", "opus")
        self.assertFalse(pend.trigger(PANE, self.ok, IDLE_STATES))
        self.assertEqual(self.calls, [])

    def test_trigger_returns_immediately_and_runs_in_background(self):
        gate = threading.Event()

        def slow(pane, kind, value):
            gate.wait(5)
            self.calls.append((kind, value))
            return 200, "{}"

        pend.put(IDLE, "model", "opus")
        self.assertTrue(pend.trigger(IDLE, slow, IDLE_STATES))  # 不等读回轮询结束就返回
        gate.set()
        for _ in range(100):
            if not pend.snapshot(IDLE):
                break
            threading.Event().wait(0.02)
        self.assertEqual(self.calls, [("model", "opus")])

    def test_trigger_twice_does_not_start_two_runs(self):
        gate = threading.Event()

        def slow(pane, kind, value):
            gate.wait(5)
            self.calls.append((kind, value))
            return 200, "{}"

        pend.put(IDLE, "model", "opus")
        self.assertTrue(pend.trigger(IDLE, slow, IDLE_STATES))
        self.assertFalse(pend.trigger(IDLE, slow, IDLE_STATES))
        gate.set()
        for _ in range(100):
            if not pend.snapshot(IDLE):
                break
            threading.Event().wait(0.02)
        self.assertEqual(self.calls, [("model", "opus")])


class TestTick(Base):
    """mirror_sessions 里的状态刷新钩子：一行调用就把意向推进并回快照，refresh 用真实 groups 取最新 pane。"""

    def test_tick_returns_snapshot_and_does_not_run_when_busy(self):
        pend.put(PANE, "model", "opus")
        v = pend.tick(PANE, lambda: [("t", [dict(PANE)])])
        self.assertEqual([(i["kind"], i["state"]) for i in v["items"]], [("model", "queued")])
        self.assertFalse(pend.INFLIGHT)

    def test_tick_without_intent_returns_none(self):
        self.assertIsNone(pend.tick(PANE, lambda: [("t", [dict(IDLE)])]))

    def test_tick_of_missing_pane_returns_none(self):
        self.assertIsNone(pend.tick(None, lambda: []))


if __name__ == "__main__":
    unittest.main()
