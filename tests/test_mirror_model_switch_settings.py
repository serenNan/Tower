"""mirror_model_switch 与 settings.json 还原、全局串行的接线单测（FakeTerm 等见 test_mirror_model_switch）。"""
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_model_settings as ms  # noqa: E402
import tower_app.features.web.chat.mirror_model_switch as sw  # noqa: E402
from tests.test_mirror_model_switch import PANE, SNAP, Base, FakeTerm  # noqa: E402
from tests import claude_models_env as cenv  # noqa: E402

setUpModule = cenv.module()


class TestSettingsRestore(Base):
    def test_restore_after_success_with_snapshot_from_before_send(self):
        order = []
        self.snap.side_effect = lambda: order.append("snap") or SNAP
        self.rest.side_effect = lambda s: order.append(("restore", s)) or (True, "")
        base = self.t.herdr
        self.t.herdr = lambda *a: order.append(a[1]) or base(*a)
        self.assertEqual(self.go({"model": "opus"})[0], 200)
        self.assertEqual(order, ["snap", "send-text", "send-keys", ("restore", SNAP)])

    def test_restore_on_failure_too(self):
        self.t = FakeTerm(no_effect=True)
        self.go({"effort": "low"})
        self.rest.assert_called_once_with(SNAP)

    def test_restore_failure_is_reported_but_switch_stays_success(self):
        self.rest.return_value = (False, "OSError: disk full")
        code, body = self.go({"model": "opus"})
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertTrue(d["ok"])
        self.assertIn("disk full", d["warn"])
        self.assertIn("settings.json", d["warn"])

    def test_restore_failure_added_to_failure_message(self):
        self.t = FakeTerm(no_effect=True)
        self.rest.return_value = (False, "boom")
        code, msg = self.go({"model": "opus"})
        self.assertEqual(code, 502)
        self.assertIn("boom", msg)

    def test_restore_exception_does_not_leak(self):
        self.rest.side_effect = RuntimeError("x")
        code, body = self.go({"model": "opus"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["warn"])


class TestSerial(Base):
    def test_concurrent_switches_do_not_interleave(self):
        log, gate = [], threading.Event()
        base = self.t.herdr

        def herdr(*a):
            if a[1] == "send-text":
                log.append(("start", a[2]))
                gate.wait(0.1)
            r = base(*a)
            if a[1] == "send-keys" and a[3] == "Enter":
                log.append(("end", a[2]))
            return r
        self.t.herdr = herdr
        results = []
        panes = [dict(PANE, id=f"w1:p{i}") for i in range(3)]
        ts = [threading.Thread(target=lambda p=p, m=m: results.append(self.go({"model": m}, p)[0])) for p, m in zip(panes, ("sonnet", "opus", "fable"))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(results), 3)
        kinds = [k for k, _ in log]
        self.assertEqual(kinds, ["start", "end"] * 3)  # 一个切完另一个才开始

    def test_lock_timeout_reports_busy(self):
        with ms.hold(1):
            with mock.patch.object(sw, "WAIT_LOCK", 0.05):
                code, msg = self.go({"model": "opus"})
        self.assertEqual(code, 503)
        self.assertIn("另一个", msg)
        self.assertEqual(self.t.calls, [])


class TestRealSettingsEndToEnd(unittest.TestCase):
    """不 mock settings：临时目录里的 settings.json，模拟 claude 在 Enter 时写它，切完应逐字节还原。"""

    def test_file_untouched_after_switch(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"TOWER_CLAUDE_DIR": d}):
            p = Path(d) / "settings.json"
            orig = json.dumps({"model": "fable", "modelSettings": {"claude-sonnet-5-5": {"effortLevel": "high"}}, "theme": "dark"}, indent=2, ensure_ascii=False) + "\n"
            p.write_text(orig, encoding="utf-8")
            t = FakeTerm()
            base = t.run

            def run(cmd):  # claude 写全局设置
                cur = json.loads(p.read_text(encoding="utf-8"))
                cur["model"] = "sonnet"
                cur["modelSettings"]["claude-sonnet-5-5"] = {"effortLevel": "xhigh"}
                cur["modelSettings"]["claude-haiku-5-5"] = {"effortLevel": "xhigh"}
                p.write_text(json.dumps(cur, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                base(cmd)
            t.run = run
            with mock.patch.multiple(sw, _herdr=t.herdr, _box=t.box_, _screen=t.screen, _tsize=t.tsize, _tnew=t.tnew, _sleep=lambda s: None):
                code, body = sw.switch(PANE, {"model": "sonnet"})
            self.assertEqual(code, 200, body)
            self.assertEqual(p.read_text(encoding="utf-8"), orig)


if __name__ == "__main__":
    unittest.main()
