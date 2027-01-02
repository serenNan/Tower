"""mirror_open_workspace 单测：/open-worktree 的参数、目录校验、Lite 能力握手与启动 argv。子进程全 mock，不起 GUI。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.launch.mirror_open_workspace as ow  # noqa: E402
import tower_plugins.git_changes.mirror_git_resolve as resolver
import tower_plugins.git_changes.mirror_git_pick as pick
import tower_plugins.git_changes.mirror_git_worktree as wt


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        self.ws = root / "worktree 方案 v2"
        self.ws.mkdir()
        self.file = root / "a.py"
        self.file.write_text("x\n")
        self.app = root / "Lite.app"
        (self.app / "Contents" / "MacOS").mkdir(parents=True)
        self.exe = self.app / "Contents" / "MacOS" / "lite"
        self.exe.write_text("#!/bin/sh\n")
        (self.app / ow.MARKER).parent.mkdir(parents=True)
        (self.app / ow.MARKER).write_text('{"protocol": 1}')
        self.pane = {"id": "w3J:p2A", "cwd": str(self.ws)}
        self.real_caps = ow._real_caps
        self.git_root = ow._git_root
        self.caps = mock.Mock(return_value={"protocol": 1})
        self.pop = mock.patch.object(ow.subprocess, "Popen").start()
        for p in (mock.patch.dict(os.environ, {"TOWER_LITE_APP": str(self.app)}),
                  mock.patch.object(ow, "_real_caps", self.caps),
                  mock.patch.object(ow, "_git_root", return_value=None)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(mock.patch.stopall)
        ow._CAPS.clear()
        self.resolve_patch = mock.patch.object(resolver, "resolve", side_effect=lambda pane: {
            "cwd": pane.get("cwd"), "status": "recognized"})
        self.pick_patch = mock.patch.object(resolver, "picked", return_value="")
        for patcher in (self.resolve_patch, self.pick_patch):
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, pane="unset", **body):
        return ow.handle(body or {"pane": "w3J:p2A"}, self.pane if pane == "unset" else pane)

    def launched(self):
        self.assertTrue(self.pop.called, "没有启动 Lite")
        return self.pop.call_args[0][0]


class TestRequest(Base):
    def test_only_pane_key_accepted(self):
        for body in ({}, {"pane": 5}, {"pane": ""}, {"pane": "w3J:p2A", "cwd": "/tmp"},
                     {"pane": "w3J:p2A", "app": "/Applications/Lite.app"}, {"pane": "w3J:p2A", "path": "a.py"}, None, []):
            with self.subTest(body=body):
                self.assertEqual(ow.handle(body, self.pane), ow.BAD)
        self.assertFalse(self.pop.called)

    def test_pane_missing(self):
        self.assertEqual(self.call(None), (404, "找不到这个会话"))
        self.assertFalse(self.pop.called)


class TestDirectory(Base):
    def test_launch_args_are_exe_and_realpath_only(self):
        code, msg = self.call()
        real = os.path.realpath(self.ws)
        self.assertEqual((code, msg), (200, f"已提交 Lite 启动请求：{real}"))
        self.assertEqual(self.launched(), [str(self.exe), real])
        self.assertNotIn("--file", self.launched())
        self.assertFalse(self.pop.call_args[1].get("shell", True))

    def test_cwd_comes_from_pane_not_payload(self):
        other = Path(os.path.realpath(self.ws)).parent / "other"
        other.mkdir()
        self.assertEqual(ow.handle({"pane": "w3J:p2A"}, {"id": "w3J:p2A", "cwd": str(other)})[0], 200)
        self.assertEqual(self.launched(), [str(self.exe), os.path.realpath(other)])

    def test_git_cwd_opens_worktree_root(self):
        root = self.ws.parent / "repo"
        nested = root / "src" / "nested"
        nested.mkdir(parents=True)
        with mock.patch.object(ow, "_git_root", return_value=os.path.realpath(root)) as run:
            self.assertEqual(self.call(pane={"id": "w3J:p2A", "cwd": str(nested)})[0], 200)
        self.assertEqual(self.launched(), [str(self.exe), os.path.realpath(root)])
        run.assert_called_once_with(os.path.realpath(nested))

    def test_git_root_uses_git_and_validates_directory(self):
        root = self.ws.parent / "repo"
        root.mkdir()
        probe = mock.Mock(returncode=0, stdout=(str(root) + "\n").encode())
        with mock.patch.object(ow.subprocess, "run", return_value=probe) as run:
            self.assertEqual(self.git_root(str(self.ws)), os.path.realpath(root))
        self.assertEqual(run.call_args[0][0], ["git", "rev-parse", "--show-toplevel"])
        self.assertEqual(run.call_args[1]["cwd"], str(self.ws))

    def test_bad_cwd(self):
        for cwd in (None, "", 5, str(self.file), "/tmp/definitely-not-here-" + "x" * 40, "/tmp/a\0b"):
            with self.subTest(cwd=cwd):
                code, msg = ow.handle({"pane": "w3J:p2A"}, {"id": "w3J:p2A", "cwd": cwd})
                self.assertEqual(code, 409)
                self.assertIn("工作目录", msg)
        self.assertFalse(self.pop.called)

    def test_spawn_failure_reported(self):
        self.pop.side_effect = OSError(2, "No such file or directory")
        self.assertEqual(self.call()[0], 500)


class TestSelectedWorktree(Base):
    def setUp(self):
        super().setUp()
        self.resolve_patch.stop()
        self.pick_patch.stop()
        self.main = self.ws.parent / "main"
        self.main.mkdir()
        self.pane.update(cwd=str(self.main), sid="selected-session")
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_MIRROR_GIT_PICK": str(self.ws.parent / "picks.json")}))
        self.enterContext(mock.patch.object(resolver, "transcript_path", return_value="/transcript"))
        self.enterContext(mock.patch.object(resolver.mirror_git, "evidence", return_value=(str(self.main), [], [])))
        self.info = {"repo": str(self.main), "trees": [
            {"path": os.path.realpath(self.main), "branch": "main", "main": True},
            {"path": os.path.realpath(self.ws), "branch": "fix", "main": False}]}
        self.enterContext(mock.patch.object(wt, "listed", side_effect=lambda cwd: self.info))
        self.enterContext(mock.patch.object(resolver, "task_scope", return_value={
            "status": "unidentified", "path": None, "reason": "no-evidence", "candidates": []}))
        pick.set("selected-session", str(self.ws))

    def test_persisted_choice_overrides_main_pane_cwd(self):
        self.assertEqual(self.call()[0], 200)
        self.assertEqual(self.launched(), [str(self.exe), os.path.realpath(self.ws)])

    def test_deleted_choice_never_falls_back_to_main(self):
        self.ws.rmdir()
        self.info["trees"] = self.info["trees"][:1]
        self.assertEqual(self.call()[0], 409)
        self.assertEqual(self.call()[0], 409)  # 存档保留，直到用户重选，每次都 409
        self.assertFalse(self.pop.called)
        self.assertEqual(pick.get("selected-session"), str(self.ws))

    def test_deleted_choice_with_cached_options_is_rejected(self):
        self.ws.rmdir()
        self.assertEqual(self.call()[0], 409)
        self.assertFalse(self.pop.called)

    def test_plain_directory_with_session_evidence_can_open(self):
        pick.set("selected-session", "")
        with mock.patch.object(wt, "listed", return_value={"repo": "", "trees": []}):  # 普通目录的真实返回形状
            self.assertEqual(self.call()[0], 200)
        self.assertEqual(self.launched(), [str(self.exe), os.path.realpath(self.main)])

    def test_missing_session_evidence_never_falls_back_to_pane(self):
        pick.set("selected-session", "")
        with mock.patch.object(resolver.mirror_git, "evidence", return_value=(None, [], [])):
            self.assertEqual(self.call()[0], 409)
        self.assertFalse(self.pop.called)

    def test_unavailable_resolution_never_falls_back_to_main(self):
        with mock.patch.object(resolver, "resolve", side_effect=OSError("unavailable")):
            self.assertEqual(self.call()[0], 409)
        self.assertFalse(self.pop.called)

    def test_ambiguous_resolution_never_opens_viewing_directory(self):
        pick.set("selected-session", "")
        with mock.patch.object(resolver, "resolve", return_value={
                "cwd": str(self.main), "status": "ambiguous"}):
            self.assertEqual(self.call()[0], 409)
        self.assertFalse(self.pop.called)


class TestLite(Base):
    def test_not_installed(self):
        with mock.patch.object(ow, "_app_paths", return_value=[]):
            code, msg = self.call()
        self.assertEqual(code, 409)
        self.assertIn("未安装", msg)
        self.assertFalse(self.pop.called)

    def test_marker_required_before_probe(self):
        """旧版会把 --tower-capabilities 当普通启动开窗口：没有资源标记就不碰它的二进制。"""
        (self.app / ow.MARKER).unlink()
        ow._CAPS.clear()
        with mock.patch.object(ow, "_real_caps", self.real_caps), mock.patch.object(ow.subprocess, "run") as run:
            self.assertEqual(self.call()[0], 409)
        run.assert_not_called()
        self.assertFalse(self.pop.called)

    def test_protocol_gate(self):
        for caps, want in (({"protocol": 1}, 200), ({}, 409), ({"protocol": 2}, 409), (None, 409)):
            with self.subTest(caps=caps):
                self.pop.reset_mock()
                ow._CAPS.clear()
                with mock.patch.object(ow, "_real_caps", return_value=caps):
                    self.assertEqual(self.call()[0], want)
                self.assertEqual(self.pop.called, want == 200)

    def test_probe_argv_and_single_run(self):
        with mock.patch.object(ow, "_real_caps", self.real_caps), \
             mock.patch.object(ow.subprocess, "run", return_value=mock.Mock(
                 returncode=0, stdout=json.dumps({"protocol": 1}))) as run:
            for _ in range(3):
                self.assertEqual(self.call()[0], 200)
        self.assertEqual(run.call_args[0][0], [str(self.exe), "--tower-capabilities"])
        self.assertEqual(run.call_count, 1)  # Lite 能力成功后缓存

    def test_failed_capability_probe_is_not_cached(self):
        ow._CAPS.clear()
        with mock.patch.object(ow, "_real_caps", side_effect=[None, {"protocol": 1}]) as probe:
            self.assertIsNone(ow._caps(str(self.app), str(self.exe)))
            self.assertEqual(ow._caps(str(self.app), str(self.exe)), {"protocol": 1})
        self.assertEqual(probe.call_count, 2)


if __name__ == "__main__":
    unittest.main()
