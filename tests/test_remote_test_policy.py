import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from tower_app.remote_test import policy, runner, snapshot


class PolicyTests(unittest.TestCase):
    def test_three_default_cpu_presets(self):
        self.assertEqual(policy.CPU_PRESETS, (20, 50, 80))

    def test_missing_policy_is_disabled(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertFalse(policy.read(Path(temp))["enabled"])

    def test_atomic_roundtrip_and_cancel_generation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            policy.update(root, enabled=True, cpu_percent=30)
            self.assertEqual(policy.read(root)["cpu_percent"], 30)
            policy.update(root, stop=True)
            self.assertFalse(policy.read(root)["enabled"])
            self.assertEqual(policy.read(root)["stop_generation"], 1)

    def test_corrupt_and_invalid_policy_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "policy.json").write_text("{bad", encoding="utf-8")
            with self.assertRaises(ValueError):
                policy.read(root)
            for bad in [0, 101, True, "20"]:
                with self.assertRaises(ValueError):
                    policy.validate({**policy.DEFAULT, "cpu_percent": bad})

    def test_disable_preserves_cancel_generation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            policy.update(root, enabled=True)
            policy.update(root, enabled=False)
            self.assertEqual(policy.read(root)["stop_generation"], 0)

    def test_status_does_not_take_worker_lock_when_active_file_is_missing(self):
        root = Mock()
        with patch.object(policy, "read", return_value=policy.DEFAULT.copy()), \
             patch.object(policy, "active", return_value=None), \
             patch.object(policy.os, "name", "nt"), \
             patch.object(runner, "SingleRun") as single_run:
            result = policy.status(root)
        self.assertIsNone(result["active"])
        single_run.assert_not_called()

    def test_status_keeps_reported_active_when_worker_lock_is_busy(self):
        root = Mock()
        active = {"test": "tests.example", "pid": 123}
        with patch.object(policy, "read", return_value=policy.DEFAULT.copy()), \
             patch.object(policy, "active", return_value=active), \
             patch.object(policy.os, "name", "nt"), \
             patch.object(runner, "SingleRun", side_effect=ValueError("busy")):
            result = policy.status(root)
        self.assertEqual(result["active"], active)


class RemoteEnableTests(unittest.TestCase):
    def alive(self, root, now=1000.0):
        policy.heartbeat(root, "gui", boot="b", tick=100)
        return {"boot": "b", "tick": 101, "now": now}

    def test_default_has_remote_fields_and_invalid_source_rejected(self):
        self.assertEqual(policy.DEFAULT["manual_off_at"], 0)
        self.assertEqual(policy.DEFAULT["enable_source"], "manual")
        with self.assertRaises(ValueError):
            policy.validate({**policy.DEFAULT, "enable_source": "other"})

    def test_remote_enable_sets_enabled_keeps_cpu_and_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            policy.update(root, cpu_percent=50)
            result = policy.apply_remote_enable(root, grant_age=10, host="claude", sha="a" * 64,
                                                **self.alive(root))
            self.assertEqual((result["ok"], result["code"]), (True, "enabled"))
            saved = policy.read(root)
            self.assertEqual((saved["enabled"], saved["cpu_percent"], saved["enable_source"]),
                             (True, 50, "remote"))
            self.assertEqual(policy.actions(root)[-1]["action"], "remote_enable")

    def test_gui_not_alive_returns_gui_required_and_does_not_write_enabled(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            policy.heartbeat(root, "gui", boot="b", tick=100)
            result = policy.apply_remote_enable(root, grant_age=1, host="claude", sha="a" * 64,
                                                boot="b", tick=200, now=1000.0)
            self.assertEqual((result["ok"], result["code"]), (False, "gui_required"))
            self.assertFalse(policy.read(root)["enabled"])
            self.assertEqual(policy.actions(root)[-1]["code"], "gui_required")

    def test_manual_off_after_grant_wins(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ctx = self.alive(root, now=1000.0)
            policy.update(root, enabled=True)
            with patch.object(policy.time, "time", return_value=995.0):
                policy.update(root, enabled=False)  # 手动关于 995
            self.assertEqual(policy.read(root)["manual_off_at"], 995.0)
            # 授权签发于 1000-10=990，早于手动关 995 → 拒绝
            refused = policy.apply_remote_enable(root, grant_age=10, host="claude", sha="a" * 64, **ctx)
            self.assertEqual((refused["ok"], refused["code"]), (False, "manual_off_wins"))
            self.assertFalse(policy.read(root)["enabled"])
            # 手动关之后新签发的授权（now=1010、age=2，加传输余量 5 秒 → 1003）可开
            ok = policy.apply_remote_enable(root, grant_age=2, host="claude", sha="b" * 64,
                                            **{**ctx, "now": 1010.0})
            self.assertTrue(ok["ok"])

    def test_transport_margin_boundary_is_conservative(self):
        # 手动关于 995；Windows 比较时授权年龄额外 +5 秒：now=1010 时 age=10 → 签发 995（相等放行），age=10.5 → 拒绝
        for age, expected in [(10, True), (10.5, False)]:
            with self.subTest(age=age), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                ctx = self.alive(root, now=1010.0)
                policy.update(root, enabled=True)
                with patch.object(policy.time, "time", return_value=995.0):
                    policy.update(root, enabled=False)
                result = policy.apply_remote_enable(root, grant_age=age, host="claude", sha="a" * 64, **ctx)
                self.assertEqual(result["ok"], expected, result)
                if not expected:
                    self.assertEqual(result["code"], "manual_off_wins")

    def test_nine_field_installed_schema_is_read_in_memory_and_keeps_cpu(self):
        old = {k: v for k, v in policy.DEFAULT.items() if k not in ("manual_off_at", "enable_source")}
        old.update(cpu_percent=50, enabled=False)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            raw = json.dumps(old)
            (root / "policy.json").write_text(raw, encoding="utf-8")
            value = policy.read(root)
            self.assertEqual((value["cpu_percent"], value["manual_off_at"], value["enable_source"]),
                             (50, 0, "manual"))
            self.assertEqual((root / "policy.json").read_text("utf-8"), raw)  # 只读不写盘
            policy.update(root, enabled=True)  # 之后任何写入才补全字段，额度不重置
            saved = policy.read(root)
            self.assertEqual((saved["cpu_percent"], set(saved)), (50, set(policy.DEFAULT)))

    def test_partial_or_unknown_schema_still_rejected(self):
        old = {k: v for k, v in policy.DEFAULT.items() if k != "enable_source"}
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "policy.json").write_text(json.dumps(old), encoding="utf-8")
            with self.assertRaises(ValueError):
                policy.read(Path(temp))

    def test_manual_checkbox_marks_manual_source_and_heartbeat_restart_resets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ctx = self.alive(root)
            policy.apply_remote_enable(root, grant_age=1, host="codex", sha="c" * 64, **ctx)
            self.assertEqual(policy.read(root)["enable_source"], "remote")
            policy.update(root, stop=True)
            saved = policy.read(root)
            self.assertEqual((saved["enabled"], saved["manual_off_at"] > 0), (False, True))
            policy.update(root, enabled=True)
            self.assertEqual(policy.read(root)["enable_source"], "manual")
            policy.heartbeat(root, "gui2", boot="b", tick=100)  # 新实例抹回关闭
            self.assertFalse(policy.read(root)["enabled"])

    def test_invalid_grant_arguments_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ctx = self.alive(root)
            for age, host, sha in [(-1, "claude", "a" * 64), (301, "claude", "a" * 64),
                                   (1, "bash", "a" * 64), (1, "claude", "xyz")]:
                result = policy.apply_remote_enable(root, grant_age=age, host=host, sha=sha, **ctx)
                self.assertEqual(result["code"], "invalid_grant", (age, host, sha))
            self.assertFalse(policy.read(root)["enabled"])


class SnapshotTests(unittest.TestCase):
    def test_only_selected_source_is_packaged(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text("pass")
            (root / "tests/secret.env").write_text("SECRET")
            (root / "tests/link.py").symlink_to(root / "tests/test_ok.py")
            archive, digest = snapshot.pack(root, ["tests"], root / "out.zip")
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(z.namelist(), ["tests/test_ok.py"])
            self.assertEqual(len(digest), 64)

    def test_same_content_gives_same_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text("pass")
            _, first = snapshot.pack(root, ["tests"], root / "a.zip")
            time.sleep(2.1)
            _, second = snapshot.pack(root, ["tests"], root / "b.zip")
            self.assertEqual(first, second)

    def test_unsafe_source_and_test_names_rejected(self):
        for value in ["../home", ".local", "tests/../../secret", "/etc"]:
            with self.assertRaises(ValueError):
                snapshot.source_name(value)
        for value in ["tests.x;rm", "-v", "a/b", "x y", ""]:
            with self.assertRaises(ValueError):
                snapshot.test_name(value)
        self.assertEqual(snapshot.test_name("tests/test_x.py::case[a-1]"),
                         "tests/test_x.py::case[a-1]")

    def test_zip_path_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "bad.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("../escape.py", "pass")
            with self.assertRaises(ValueError):
                snapshot.unpack(archive, root / "dest")
            self.assertFalse((root / "escape.py").exists())


class StopTests(unittest.TestCase):
    def test_stop_disables_and_records_behaviour(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            policy.update(root, enabled=True, cpu_percent=50)
            (root / "active.json").write_text('{"test": "tests.x", "pid": 1, "started_at": 0}')
            result = policy.stop(root, reason="重测完", wait=0)
            self.assertFalse(result["stopped"])
            self.assertEqual(result["code"], "stop_requested")
            self.assertFalse(policy.read(root)["enabled"])
            self.assertEqual(result["was_active"]["test"], "tests.x")
            self.assertEqual(result["stop_generation"], 1)
            record = json.loads((root / "actions.jsonl").read_text("utf-8").splitlines()[0])
            self.assertEqual((record["action"], record["reason"]), ("stop", "重测完"))
            self.assertEqual(record["stop_generation"], 1)

    def test_stop_confirms_when_no_worker_is_active(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            policy.update(root, enabled=True)
            result = policy.stop(root, wait=0)
            self.assertTrue(result["stopped"])
            self.assertEqual(result["code"], "stopped")

    def test_stop_reports_unconfirmed_while_active_remains(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            policy.update(root, enabled=True)
            (root / "active.json").write_text('{"test": "tests.x"}')
            result = policy.stop(root, wait=0)
            self.assertFalse(result["stopped"])
            self.assertEqual(result["code"], "stop_requested")
            self.assertIsNotNone(result["active"])
            self.assertFalse(result["enabled"])

    def test_actions_reads_only_recent_valid_lines(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "actions.jsonl").write_text('{"action": "run"}\nnot json\n{"action": "stop"}\n')
            self.assertEqual([r["action"] for r in policy.actions(root, limit=5)], ["run", "stop"])
            self.assertEqual([r["action"] for r in policy.actions(root, limit=1)], ["stop"])
