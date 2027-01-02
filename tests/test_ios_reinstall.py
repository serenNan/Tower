"""ios_reinstall.py 单测：mock subprocess 与 notify，不真构建/安装。"""
import importlib.util
import json
import os
import plistlib
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
from tower_plugins.ios_build import reinstall as ir  # noqa: E402

DEVICES = {"result": {"devices": [
    {"hardwareProperties": {"reality": "simulated", "deviceType": "iPhone", "udid": "SIM"},
     "connectionProperties": {"pairingState": "paired"}},
    {"hardwareProperties": {"reality": "physical", "deviceType": "iPhone", "productType": "iPhone18,3", "udid": "PHONE"},
     "connectionProperties": {"pairingState": "paired"}, "deviceProperties": {"name": "serenNan"}},
    {"hardwareProperties": {"reality": "physical", "deviceType": "appleWatch", "udid": "WATCH"},
     "connectionProperties": {"pairingState": "paired"}},
    {"hardwareProperties": {"reality": "physical", "deviceType": "iPad", "udid": "PAD"},
     "connectionProperties": {"pairingState": "unpaired"}},
]}}
PHONE = {"udid": "PHONE", "name": "serenNan", "product": "iPhone18,3"}


class T(unittest.TestCase):
    def setUp(self):
        self.state = Path(tempfile.mkdtemp()) / "s.json"
        env = mock.patch.dict(os.environ, {"TOWER_IOS_REINSTALL_STATE": str(self.state)})
        env.start()
        self.addCleanup(mock.patch.stopall)
        mock.patch.multiple(ir, TEAM="TEAM123456", _BUNDLE="com.example.demo", APP_ID="TEAM123456.com.example.demo").start()
        self.notify = mock.patch("tg_bark.notify").start()
        self.devs = mock.patch.object(ir, "list_devices", return_value=[PHONE]).start()
        self.build = mock.patch.object(ir, "build", return_value=(Path("/x/T.app"), "")).start()
        self.install = mock.patch.object(ir, "install", return_value=(True, "")).start()
        self.voice = mock.patch.object(ir.ios_voice_model, "send", return_value=(False, "没送成")).start()      # 送不成也不算装机失败
        self.expiry = mock.patch.object(ir.signing, "app_expiry", side_effect=lambda app: time.time() + 7 * 86400).start()
        self.aside = mock.patch.object(ir.signing, "set_aside", return_value=0).start()
        self.back = mock.patch.object(ir.signing, "put_back", return_value=[]).start()
        self.address = mock.patch.object(ir.signing, "has_address", return_value=True).start()

    def write_state(self, days, left=None):
        """days 天前装的，手机上那份还剩 left 天；left 不给就是没记到期日的旧记录。"""
        data = {"PHONE": time.time() - days * 86400}
        if left is not None:
            data["expires"] = {"PHONE": time.time() + left * 86400}
        self.state.write_text(json.dumps(data))

    def test_missing_signing_config_fails_loudly_instead_of_signing_with_blanks(self):
        with mock.patch.object(ir, "TEAM", ""):
            self.assertEqual(ir.run(force=True), 1)
        self.build.assert_not_called()
        self.assertIn("TOWER_IOS_TEAM", self.notify.call_args[0][1])

    def test_parse_devices(self):
        self.assertEqual(ir.parse_devices(DEVICES), [PHONE])

    def test_fresh_skips_without_build(self):
        self.write_state(6, left=3.1)
        self.assertEqual(ir.run(), 0)
        self.build.assert_not_called()
        self.install.assert_not_called()

    def test_just_installed_but_signature_nearly_over_is_due(self):
        """昨天才装、签名却是六天前发的：真正到期的是签名，不能按装机时间等下去。"""
        self.write_state(1, left=1.7)
        self.assertEqual(ir.run(), 0)
        self.install.assert_called_once()
        self.assertAlmostEqual(json.loads(self.state.read_text())["expires"]["PHONE"], time.time() + 7 * 86400, delta=5)

    def test_old_record_without_expiry_is_due(self):
        self.write_state(0)
        self.assertEqual(ir.run(), 0)
        self.install.assert_called_once()

    def test_old_signatures_set_aside_before_build_and_returned_after(self):
        calls = mock.Mock()
        calls.attach_mock(self.aside, "aside")
        calls.attach_mock(self.build, "build")
        calls.attach_mock(self.back, "back")
        ir.run(force=True)
        self.assertEqual([c[0] for c in calls.mock_calls], ["aside", "build", "back"])
        prefix, before, away = self.aside.call_args[0]
        self.back.assert_called_once_with(away)
        self.assertEqual(away.parent, self.state.parent)   # 固定地方，被杀掉也找得回
        self.assertEqual(prefix, "TEAM123456.com.example.demo")
        self.assertAlmostEqual(before, time.time() + 6 * 86400, delta=5)   # 当天换过的不再换

    def test_returned_even_if_build_blows_up(self):
        self.build.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            ir.run(force=True)
        self.back.assert_called_once()

    def test_apple_unreachable_falls_back_to_old_signature(self):
        """断网或账号掉登录换不到新的：旧的还能用就照装，剩得多不吵人。"""
        self.back.return_value = ["TEAM.app"]
        self.build.side_effect = [(None, "No Accounts"), (Path("/x/T.app"), "")]
        self.expiry.side_effect = lambda app: time.time() + 5 * 86400
        self.assertEqual(ir.run(force=True), 0)
        self.assertEqual(self.build.call_count, 2)
        self.install.assert_called_once()
        self.notify.assert_not_called()

    def test_not_renewed_and_nearly_over_notifies_but_still_installs(self):
        self.back.return_value = ["TEAM.app"]
        self.build.side_effect = [(None, "No Accounts"), (Path("/x/T.app"), "")]
        self.expiry.side_effect = lambda app: time.time() + 1.5 * 86400
        self.assertEqual(ir.run(force=True), 1)
        self.install.assert_called_once()
        text = self.notify.call_args[0][1]
        self.assertIn("续签失败", text)
        self.assertIn("到期", text)
        self.assertIn("No Accounts", text)

    def test_three_days_left_is_due(self):
        self.write_state(4, left=2.9)
        self.assertEqual(ir.run(), 0)
        self.install.assert_called_once()

    def test_both_builds_fail_reports_the_real_blocker(self):
        self.back.return_value = ["TEAM.app"]
        self.build.side_effect = [(None, "No Accounts"), (None, "error: x")]
        self.assertEqual(ir.run(force=True), 1)
        self.install.assert_not_called()
        self.assertIn("error: x", self.notify.call_args[0][1])

    def test_second_run_steps_aside(self):
        inner = []
        self.build.side_effect = lambda repo: inner.append(ir.run(force=True)) or (Path("/x/T.app"), "")
        self.assertEqual(ir.run(force=True), 0)
        self.assertEqual(inner, [ir.BUSY])
        self.build.assert_called_once()
        self.install.assert_called_once()
        self.notify.assert_not_called()

    def test_compile_error_does_not_build_twice(self):
        self.build.return_value = (None, "error: x")
        self.assertEqual(ir.run(force=True), 1)
        self.build.assert_called_once()

    def test_app_without_the_address_is_not_installed(self):
        """从 worktree 构建漏带本机配置，编得过但地址是空的，两台手机装上都连不到电脑。"""
        self.address.return_value = False
        self.assertEqual(ir.run(force=True), 1)
        self.install.assert_not_called()
        self.assertIn("没有电脑地址", self.notify.call_args.args[1])

    def test_address_is_read_from_the_built_app(self):
        mock.patch.stopall()
        with tempfile.TemporaryDirectory() as tmp:
            for value, want in (({"TowerDefaultServers": "http://mac.test:1"}, True), ({"TowerDefaultServers": ""}, False), ({}, False)):
                (Path(tmp) / "Info.plist").write_bytes(plistlib.dumps(value))
                self.assertEqual(ir.signing.has_address(tmp), want)
            self.assertFalse(ir.signing.has_address(Path(tmp) / "没有"))

    def test_worktree_takes_the_address_from_the_main_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            main, tree = Path(tmp) / "main", Path(tmp) / "tree"
            for root in (main, tree):
                (root / "ios/TowerMirror").mkdir(parents=True)
            (main / "ios/TowerMirror/Local.xcconfig").write_text("A = 1")
            with mock.patch.object(ir, "DEFAULT_REPO", str(main)):
                ir.bring_config(tree)
                self.assertEqual((tree / "ios/TowerMirror/Local.xcconfig").read_text(), "A = 1")
                (tree / "ios/TowerMirror/Local.xcconfig").write_text("自己的")
                ir.bring_config(tree)
            self.assertEqual((tree / "ios/TowerMirror/Local.xcconfig").read_text(), "自己的")

    def test_build_brings_the_config_first(self):
        steps = []
        mock.patch.stopall()
        with mock.patch.object(ir, "bring_config", side_effect=lambda repo: steps.append(repo) or (_ for _ in ()).throw(RuntimeError("到此为止"))):
            with self.assertRaisesRegex(RuntimeError, "到此为止"):
                ir.build("/x")
        self.assertEqual(steps, ["/x"])

    def project(self, script, code=0):
        """假的 Scripts/project.sh，返回 (构建结果, 真正去编译的命令)。"""
        mock.patch.stopall()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "ios/TowerMirror/Scripts"
            folder.mkdir(parents=True)
            (folder / "project.sh").write_text(script)
            real, built = ir.subprocess.run, []
            def run(cmd, **kw):
                if cmd[0] != "xcodebuild":
                    return real(cmd, **kw)
                built.append(cmd)
                return mock.Mock(returncode=0, stdout="", stderr="")
            with mock.patch.object(ir, "bring_config"), mock.patch.object(ir.subprocess, "run", side_effect=run):
                return ir.build(Path(tmp)), built

    def test_builds_the_project_with_the_extras(self):
        (app, _), built = self.project("echo 生成中\necho TowerOwn.xcodeproj\n")
        self.assertIsNotNone(app)
        self.assertEqual(built[0][built[0].index("-project") + 1], "TowerOwn.xcodeproj")

    def test_never_installs_a_cut_down_app_when_the_project_fails(self):
        (app, why), built = self.project("echo 缺 xcodegen >&2\nexit 1\n")
        self.assertIsNone(app)
        self.assertIn("缺 xcodegen", why)
        self.assertEqual(built, [])

    def real_project(self, extras, **env):
        """真跑仓库里的 project.sh（xcodegen 换成假的），附加目录不存在。-> (工程名, 原因)"""
        mock.patch.stopall()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "有 空格/ios/TowerMirror"
            (folder / "Scripts").mkdir(parents=True)
            (folder / "Scripts/project.sh").write_text((REPO / "ios/TowerMirror/Scripts/project.sh").read_text())
            if env.pop("git", True):
                ir.subprocess.run(["git", "init", "-q", str(folder.parents[1])], check=True)
            with mock.patch.dict(os.environ, {"TOWER_IOS_EXTRAS": extras, **env}):
                if "TOWER_PRIVATE_DIR" not in env:
                    os.environ.pop("TOWER_PRIVATE_DIR", None)
                return ir.make_project(folder.parents[1])

    def test_without_extras_the_public_project_is_used(self):
        self.assertEqual(self.real_project("")[0], "TowerMirror.xcodeproj")

    def test_missing_extras_stop_the_renewal(self):
        """这台机器说好要带附加功能：目录没了就报错，不悄悄装成不带的。"""
        name, why = self.real_project("1")
        self.assertIsNone(name)
        self.assertIn("附加源码", why)

    def test_wrong_folder_or_no_repo_is_an_error_too(self):
        self.assertIsNone(self.real_project("", TOWER_PRIVATE_DIR="/没有这个目录")[0])
        self.assertIsNone(self.real_project("", git=False)[0])

    def test_unreadable_signature_is_a_failure(self):
        self.expiry.side_effect = lambda app: None
        self.assertEqual(ir.run(force=True), 1)
        self.install.assert_not_called()
        self.assertIn("签名", self.notify.call_args[0][1])

    def test_due_builds_installs_writes_state(self):
        self.write_state(6, left=1)
        self.assertEqual(ir.run(), 0)
        self.build.assert_called_once()
        self.install.assert_called_once_with("PHONE", Path("/x/T.app"))
        self.assertLess(time.time() - json.loads(self.state.read_text())["PHONE"], 5)
        self.notify.assert_not_called()

    def test_install_fail_notifies(self):
        self.write_state(6, left=1)
        self.install.return_value = (False, "offline")
        self.assertEqual(ir.run(), 1)
        _title, text, kind, *_ = self.notify.call_args[0]
        self.assertEqual(kind, "ios_build")   # 设置里能单独关
        self.assertIn("serenNan", text)
        self.assertIn("安装", text)
        self.assertIn("6 天前", text)
        self.assertIn("到期", text)
        self.assertLess(json.loads(self.state.read_text())["expires"]["PHONE"], time.time() + 1.1 * 86400)   # 没装上，手机上还是旧的
        self.assertLess(json.loads(self.state.read_text())["PHONE"], time.time() - 5 * 86400)

    def test_build_fail_notifies(self):
        self.build.return_value = (None, "error")
        self.assertEqual(ir.run(), 1)
        self.install.assert_not_called()
        self.assertIn("构建", self.notify.call_args[0][1])

    def test_build_error_keeps_the_error_line(self):
        out = "note: a\n/x/A.swift:3:1: error: cannot find 'foo'\n" + "tail\n" * 50 + "(2 failures)"
        self.assertEqual(ir.why(out + "\n" + out, ""), "A.swift:3:1: error: cannot find 'foo'")
        self.assertIn("(2 failures)", ir.why("x\n(2 failures)", ""))

    def test_dry_run_and_force(self):
        self.write_state(1, left=6)
        self.assertEqual(ir.run(dry_run=True, force=True), 0)
        self.build.assert_not_called()
        self.assertEqual(ir.run(force=True), 0)
        self.build.assert_called_once()
        self.voice.assert_called_once_with('PHONE', 'iPhone18,3')

    def test_list_fail_notifies(self):
        self.devs.return_value = None
        self.assertEqual(ir.run(), 1)
        self.notify.assert_called_once()

    def test_partial_success_records_each_device_independently(self):
        """多台设备中 1 台成功、2 台分别锁屏/离线：成功的那台独立记 ok，失败的各自记原因且保留原到期日。"""
        devs = [
            {"udid": "DEV-A", "name": "Phone-A", "product": "iPhone16,1"},
            {"udid": "DEV-B", "name": "Phone-B", "product": "iPhone15,2"},
            {"udid": "DEV-C", "name": "Tablet-C", "product": "iPad14,1"},
        ]
        self.devs.return_value = devs
        old_exp = time.time() + 1.5 * 86400
        self.state.write_text(json.dumps({"DEV-B": time.time() - 5 * 86400, "expires": {"DEV-B": old_exp}}))
        self.install.side_effect = [
            (True, ""),
            (False, "device is locked"),
            (False, "device offline"),
        ]
        self.assertEqual(ir.run(force=True), 1)
        st = json.loads(self.state.read_text())
        self.assertEqual(st["devices"]["DEV-A"]["status"], "ok")
        self.assertEqual(st["devices"]["DEV-A"]["error"], "")
        self.assertGreater(st["devices"]["DEV-A"]["expires_at"], time.time() + 6 * 86400)
        self.assertEqual(st["devices"]["DEV-B"]["status"], "failed")
        self.assertIn("locked", st["devices"]["DEV-B"]["error"])
        self.assertAlmostEqual(st["devices"]["DEV-B"]["expires_at"], old_exp, delta=1)
        self.assertEqual(st["devices"]["DEV-C"]["status"], "failed")
        self.assertIn("offline", st["devices"]["DEV-C"]["error"])

    def test_single_device_target_and_build_reuse(self):
        """指定 --device 只装目标设备；近期已有有效构建产物时直接复用不重复编译。"""
        devs = [
            {"udid": "DEV-A", "name": "Phone-A", "product": "iPhone16,1"},
            {"udid": "DEV-C", "name": "Tablet-C", "product": "iPad14,1"},
        ]
        self.devs.return_value = devs
        with tempfile.TemporaryDirectory() as td:
            app = Path(td) / "Build" / "Products" / "Debug-iphoneos" / "TowerMirror.app"
            app.mkdir(parents=True)
            with mock.patch.object(ir, "derived_dir", return_value=Path(td)):
                self.assertEqual(ir.run(force=True, device="DEV-C"), 0)
        self.build.assert_not_called()
        self.install.assert_called_once_with("DEV-C", mock.ANY)
        st = json.loads(self.state.read_text())
        self.assertEqual(st["devices"]["DEV-C"]["status"], "ok")
        self.assertNotIn("status", st["devices"]["DEV-A"])

    def test_single_device_not_found_records_failure(self):
        self.devs.return_value = [PHONE]
        self.assertEqual(ir.run(force=True, device="MISSING-99"), 1)
        self.build.assert_not_called()
        st = json.loads(self.state.read_text())
        self.assertEqual(st["devices"]["MISSING-99"]["status"], "failed")
        self.assertIn("未连接", st["devices"]["MISSING-99"]["error"])


if __name__ == "__main__":
    unittest.main()
