"""第二轮审核修复回归测试：逐条覆盖旧路径守卫、缺插件兜底、公开前缀路由、错误隔离、/api 两段查重与片段出错不缓存。"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mirror_server import Base, srv  # noqa: E402

import tower_app.features.web.chat.mirror_sessions_ui as sessions_ui  # noqa: E402
import tower_app.features.web.core.mirror_plugins as plugins  # noqa: E402
import tower_app.features.web.core.mirror_plugins_list as ui_plugins  # noqa: E402
from tower_plugins.share.guard import targets  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
SID = "11223344-5566-7788-99aa-bbccddeeff00"


class TestTargetsOldAndNewPaths(unittest.TestCase):
    """意见 1：旧路径和新路径装的 Pi / OpenCode / agy / Codex 都算已装，不要求重装。"""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.home / ".config" / "opencode").mkdir(parents=True)
        (self.home / ".codex").mkdir()
        (self.home / ".gemini" / "config").mkdir(parents=True)
        self.enterContext(mock.patch.object(Path, "home", return_value=self.home))

    def _put_old(self):
        old_guard = REPO / "tower_app/features/web/share/guard"
        old_hook = str(old_guard / "hook.py")
        py = targets._python()
        cmd = lambda ev, ag: f"if [ -f '{old_hook}' ]; then '{py}' '{old_hook}' {ev} --agent {ag}; fi"
        # Pi 软链指向旧路径
        pi_link = self.home / ".pi/agent/extensions/tower-share-guard.ts"
        pi_link.parent.mkdir(parents=True, exist_ok=True)
        pi_link.symlink_to(old_guard / "agents/pi-share-guard.ts")
        # OpenCode 指向旧路径
        (self.home / ".config/opencode/opencode.json").write_text(json.dumps({"plugin": [str(old_guard / "agents/opencode-share-guard.js")]}))
        # agy 指向旧路径
        (self.home / ".gemini/config/hooks.json").write_text(json.dumps({
            targets.GROUP: {
                "SessionStart": [{"type": "command", "command": cmd("start", "agy")}],
                "PreInvocation": [{"type": "command", "command": cmd("prompt", "agy")}],
                "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": cmd("tool", "agy")}]}],
                "Stop": [{"type": "command", "command": cmd("stop", "agy")}],
            }
        }))
        # Codex 指向旧路径
        (self.home / ".codex/hooks.json").write_text(json.dumps({
            "hooks": {
                ev: [{"hooks": [{"type": "command", "command": cmd(arg, "codex")}], **({"matcher": m} if m else {})}]
                for ev, (m, arg) in targets.CODEX_EVENTS.items()
            }
        }))

    def test_old_paths_count_as_installed(self):
        self._put_old()
        for name, (inst, check, _rm) in targets.TARGETS.items():
            with self.subTest(agent=name):
                self.assertIsNone(check(), f"{name} 旧路径应判已装")
                self.assertFalse(inst(), f"{name} 旧路径已装不应要求重装")

    def test_new_paths_count_as_installed(self):
        for name, (inst, check, _rm) in targets.TARGETS.items():
            with self.subTest(agent=name):
                self.assertTrue(inst(), name)
                self.assertIsNone(check(), name)
                self.assertFalse(inst(), name)


class TestOldEntryFallbacks(unittest.TestCase):
    """意见 2：旧路径 hook / visitor_cli / install / Pi / OpenCode 在开、关、删插件目录时均安全。"""

    def _make_copy(self, keep_plugin=True):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "repo"
        (root / "tower_app/features/web/share").parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(REPO / "tower_app/features/web/share", root / "tower_app/features/web/share", ignore=shutil.ignore_patterns("__pycache__"))
        if keep_plugin:
            shutil.copytree(REPO / "tower_plugins/share", root / "tower_plugins/share", ignore=shutil.ignore_patterns("__pycache__"))
            (root / "tower_plugins/__init__.py").write_text("")
        return root

    def _run_hook(self, root, args, payload, env):
        hook = root / "tower_app/features/web/share/guard/hook.py"
        return subprocess.run([sys.executable, str(hook), *args], input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=20)

    def test_hook_matrix_on_off_and_deleted(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        guard_dir = tmp / "guard"
        guard_dir.mkdir()
        (guard_dir / f"{SID}.json").write_text(json.dumps({"root": str(tmp / "proj"), "uploads": [], "sticky": False, "share": "ab12cd34"}))
        feat_on = tmp / "on.json"
        feat_on.write_text("{}")
        feat_off = tmp / "off.json"
        feat_off.write_text('{"share": false}')

        for mode, keep, feat in (("on", True, feat_on), ("off", True, feat_off), ("deleted", False, feat_on)):
            root = self._make_copy(keep_plugin=keep)
            env = {**os.environ, "TOWER_SHARE_GUARD_DIR": str(guard_dir), "TOWER_FEATURES_FILE": str(feat), "TOWER_SRT_CLI": str(tmp / "no.js")}
            # Claude 访客轮拒、普通轮放
            r = self._run_hook(root, ["tool"], {"session_id": SID, "tool_name": "Read", "tool_input": {"file_path": "/etc/passwd"}, "cwd": str(tmp / "proj")}, env)
            self.assertEqual(r.returncode, 0, (mode, r.stderr))
            self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny", mode)
            r_ok = self._run_hook(root, ["tool"], {"session_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "tool_name": "Read", "tool_input": {"file_path": "/etc/passwd"}, "cwd": str(tmp / "proj")}, env)
            self.assertEqual((r_ok.returncode, r_ok.stdout.strip()), (0, ""), mode)
            # agy 访客轮拒、普通轮放
            r_agy = self._run_hook(root, ["tool", "--agent", "agy"], {"conversationId": SID, "toolCall": {"name": "read_file", "args": {"Path": "/etc/passwd"}}}, env)
            self.assertEqual(r_agy.returncode, 0, (mode, r_agy.stderr))
            self.assertEqual(json.loads(r_agy.stdout)["decision"], "deny", mode)
            r_agy_ok = self._run_hook(root, ["tool", "--agent", "agy"], {"conversationId": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "toolCall": {"name": "read_file", "args": {"Path": "/etc/passwd"}}}, env)
            self.assertEqual((r_agy_ok.returncode, r_agy_ok.stdout.strip()), (0, ""), mode)
            # 状态读不出但有 sticky 标记：必须拒
            r_sticky = self._run_hook(root, ["tool"], {"session_id": "bad/sid", "tool_name": "Bash", "tool_input": {"command": "ls"}}, {**env, "TOWER_SHARE_GUARD_STICKY": "ab12"})
            self.assertEqual(r_sticky.returncode, 0, mode)
            self.assertEqual(json.loads(r_sticky.stdout)["hookSpecificOutput"]["permissionDecision"], "deny", mode)

    def test_old_cli_entries_missing_plugin_say_chinese_and_exit_1(self):
        root = self._make_copy(keep_plugin=False)
        for mod in ("tower_app.features.web.share.visitor_cli", "tower_app.features.web.share.guard.install"):
            r = subprocess.run([sys.executable, "-m", mod], cwd=root, capture_output=True, text=True, timeout=15)
            self.assertEqual(r.returncode, 1, (mod, r.stdout, r.stderr))
            self.assertIn("分享插件", r.stderr, (mod, r.stderr))

    def test_old_js_ts_agents_fallback_when_plugin_deleted(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("no node")
        root = self._make_copy(keep_plugin=False)
        guard_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (guard_dir / f"{SID}.json").write_text("{}")
        script = f"""
import {{ pathToFileURL }} from "node:url";
const oc = await import(pathToFileURL({json.dumps(str(root / "tower_app/features/web/share/guard/agents/opencode-share-guard.js"))}).href);
const hooks = await oc.TowerShareGuard({{ directory: "/tmp" }});
let blocked = false;
try {{ await hooks["tool.execute.before"]({{ sessionID: {json.dumps(SID)}, tool: "read" }}, {{ args: {{ filePath: "/etc/passwd" }} }}); }} catch {{ blocked = true; }}
if (!blocked) throw new Error("opencode guest not blocked");
await hooks["tool.execute.before"]({{ sessionID: "normal-session-1234", tool: "read" }}, {{ args: {{ filePath: "/etc/passwd" }} }});

const piMod = await import(pathToFileURL({json.dumps(str(root / "tower_app/features/web/share/guard/agents/pi-share-guard.ts"))}).href);
const handlers = {{}};
piMod.default({{ on: (ev, fn) => {{ handlers[ev] = fn; }} }});
const res1 = handlers.tool_call({{ toolName: "read", input: {{ path: "/etc/passwd" }} }}, {{ sessionManager: {{ getSessionId: () => {json.dumps(SID)} }} }});
if (!res1 || !res1.block) throw new Error("pi guest not blocked");
const res2 = handlers.tool_call({{ toolName: "read", input: {{ path: "/etc/passwd" }} }}, {{ sessionManager: {{ getSessionId: () => "normal-session-1234" }} }});
if (res2 !== undefined) throw new Error("pi owner should pass");
console.log("JS_OK");
"""
        r = subprocess.run([node, "--input-type=module", "-e", script], env={**os.environ, "TOWER_SHARE_GUARD_DIR": str(guard_dir)}, capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "JS_OK"), r.stderr)


class TestPublicPrefixAndApiClaim(unittest.TestCase):
    """意见 4、6：plugin.json 顶层 public 前缀声明、查重、设置页说明；/api 按两段查重。"""

    def test_public_manifest_parse_and_ui_notice(self):
        self.assertNotIn("share", plugins.TAKEN)
        one = plugins.parse("pub", {"id": "pub", "name": "公开", "api": 1, "public": {"prefix": "/pub", "get": "web:g", "post": "web:p"}})
        self.assertEqual((one.public.prefix, one.public.get, one.public.post), ("/pub", "web:g", "web:p"))
        with mock.patch.object(plugins, "ALL", [one]):
            page = ui_plugins.body()
        self.assertIn("公开地址 /pub，不走网页登录", page)
        for bad in ({"prefix": "/pub/sub", "get": "web:g"}, {"prefix": "/pub"}, {"prefix": "/pub", "get": "bad"}, {"prefix": "/pub", "x": 1}):
            with self.subTest(bad), self.assertRaises(plugins.Bad):
                plugins.parse("pub", {"id": "pub", "name": "公开", "api": 1, "public": bad})

    def test_public_prefix_clash_and_api_two_segment_claim(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        own, ours = tmp / "own", tmp / "ours"
        def put(name, **extra):
            (own / name).mkdir(parents=True)
            (own / name / "__init__.py").touch()
            (own / name / "plugin.json").write_text(json.dumps({"id": name, "name": name, "api": 1, **extra}))
        put("a1", routes={"GET /api/alpha": "web:a"})
        put("b1", routes={"GET /api/beta": "web:b"})
        put("c1", routes={"GET /api/alpha/x": "web:c"})
        put("p1", public={"prefix": "/pubx", "get": "web:g"})
        put("p2", public={"prefix": "/pubx", "get": "web:g"})
        put("p3", public={"prefix": "/sessions", "get": "web:g"})
        good, bad = plugins.scan([own, ours])
        ids = {p.id for p in good}
        self.assertIn("a1", ids)
        self.assertIn("b1", ids)  # /api/alpha 与 /api/beta 互不影响
        self.assertIn("c1", bad)  # /api/alpha/x 冲突
        self.assertIn("p1", ids)
        self.assertIn("p2", bad)  # 公开前缀冲突
        self.assertIn("p3", bad)  # 占用核心保留前缀
        # 核心自己用的 /api/<name> 仍不许占
        put("d1", routes={"GET /api/corex": "web:d"})
        with mock.patch.object(plugins, "TAKEN", plugins.TAKEN | {"api/corex"}):
            _, bad2 = plugins.scan([own, ours])
        self.assertIn("d1", bad2)

    def test_share_uses_public_not_server_hooks(self):
        share = next(p for p in plugins.ALL if p.id == "share")
        self.assertIsNotNone(share.public)
        self.assertEqual(share.public.prefix, "/share")
        self.assertNotIn("server.public_get", share.provides)
        self.assertNotIn("server.public_post", share.provides)


class TestPublicErrorIsolation(Base):
    """意见 5：公开处理抛错不落回核心、不影响隧道锁、已断开静静结束、错误文字不含分享令牌。"""

    def test_public_error_returns_500_closes_conn_and_redacts_token(self):
        secret_tok = "SecretShareToken1234567890abcd"
        one = plugins.parse("pub", {"id": "pub", "name": "公开", "api": 1, "public": {"prefix": "/pubx", "get": "web:g"}})
        self.enterContext(mock.patch.object(plugins, "PUBLIC", (("/pubx", one, one.public),)))
        self.enterContext(mock.patch.object(plugins, "on", return_value=True))
        self.enterContext(mock.patch.object(plugins, "_trouble", {}))
        self.enterContext(mock.patch.object(plugins.fail_log, "note"))

        # 模拟插件抛含令牌的异常：应回 500、关连接、不调 tunnel_auth.gate、_trouble 脱敏
        with mock.patch.object(plugins.importlib, "import_module", side_effect=RuntimeError(f"boom /pubx/{secret_tok}/s/m")), \
                mock.patch.object(srv.tunnel_auth, "gate") as gate:
            code, _hdr, body = self.req("GET", f"/pubx/{secret_tok}")
        self.assertEqual(code, 500)
        gate.assert_not_called()
        self.assertNotIn(secret_tok, plugins._trouble.get("pub", ""))

        # 模拟客户端断开：静静结束，不记 trouble，不调 gate
        plugins._trouble.clear()
        with mock.patch.object(plugins.importlib, "import_module", side_effect=BrokenPipeError()), \
                mock.patch.object(srv.tunnel_auth, "gate") as gate:
            h = srv.Handler.__new__(srv.Handler)
            h.command, h.path, h.headers, h.server = "GET", f"/pubx/{secret_tok}", {"Host": self.host}, self.s
            h.wfile = io.BytesIO()
            h.do_GET()
        gate.assert_not_called()
        self.assertEqual(plugins._trouble, {})


class TestRound3Fixes(unittest.TestCase):
    """第三轮复核 6 条回归测试。"""

    def _make_copy(self, mode):
        """mode: 'gone'（整个插件目录删掉）| 'pycache'（源码删掉、只剩 __pycache__ 目录）"""
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "repo"
        (root / "tower_app/features/web/share").parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(REPO / "tower_app/features/web/share", root / "tower_app/features/web/share", ignore=shutil.ignore_patterns("__pycache__"))
        if mode == "pycache":
            (root / "tower_plugins/share/guard/__pycache__").mkdir(parents=True)
            (root / "tower_plugins/share/__pycache__").mkdir(parents=True, exist_ok=True)
            (root / "tower_plugins/__init__.py").write_text("")
        return root

    def _run_hook(self, root, args, payload, env):
        hook = root / "tower_app/features/web/share/guard/hook.py"
        return subprocess.run([sys.executable, str(hook), *args], input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=20)

    def test_r3_1_and_2_and_4_five_agents_two_delete_modes_four_turns(self):
        """意见 1、2、4：两种删除残留（只剩 __pycache__ / 整目录不在）× 五家 × 四种轮次（访客轮/常驻沙箱/主人发话解除/普通轮）+ agy 拒发消息格式。"""
        node = shutil.which("node")
        for mode in ("pycache", "gone"):
            root = self._make_copy(mode)
            tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
            guard_dir = tmp / "guard"
            guard_dir.mkdir()
            env = {**os.environ, "TOWER_SHARE_GUARD_DIR": str(guard_dir)}

            # 1) Claude / Codex / agy（走 hook.py）
            for agent, sid_key, tool_payload, prompt_key in (
                ("claude", "session_id", {"tool_name": "Read", "tool_input": {"file_path": "/etc/passwd"}}, "prompt"),
                ("codex", "session_id", {"tool_name": "Bash", "tool_input": {"command": "ls"}}, "prompt"),
                ("agy", "conversationId", {"toolCall": {"name": "read_file", "args": {"Path": "/etc/passwd"}}}, "lastUserInput"),
            ):
                extra = [] if agent == "claude" else ["--agent", agent]
                sid_guest = f"11111111-1111-1111-1111-11111111{agent[:4]:0<4}"
                sid_sticky = f"22222222-2222-2222-2222-22222222{agent[:4]:0<4}"
                sid_normal = f"33333333-3333-3333-3333-33333333{agent[:4]:0<4}"
                (guard_dir / f"{sid_guest}.json").write_text(json.dumps({"root": str(tmp), "sticky": False}))
                (guard_dir / f"{sid_sticky}.json").write_text(json.dumps({"root": str(tmp), "sticky": True}))

                # 访客轮：tool 必须拒
                r1 = self._run_hook(root, ["tool", *extra], {sid_key: sid_guest, **tool_payload}, env)
                self.assertEqual(r1.returncode, 0, (mode, agent, r1.stderr))
                out1 = json.loads(r1.stdout)
                self.assertEqual(out1.get("decision") if agent == "agy" else out1["hookSpecificOutput"]["permissionDecision"], "deny", (mode, agent))

                # 访客发新沙箱消息：agy 须回 injectSteps + terminationBehavior=terminate
                rp_bad = self._run_hook(root, ["prompt", *extra], {sid_key: sid_guest, prompt_key: "[外部访客·沙箱 ab12cd34] hi"}, env)
                self.assertEqual(rp_bad.returncode, 0, (mode, agent, rp_bad.stderr))
                out_bad = json.loads(rp_bad.stdout)
                if agent == "agy":
                    self.assertEqual(out_bad.get("terminationBehavior"), "terminate", (mode, out_bad))
                    self.assertIn("injectSteps", out_bad)
                else:
                    self.assertEqual(out_bad.get("decision"), "block", (mode, agent, out_bad))

                # 常驻沙箱：主人发话也不能解除，tool 仍拒
                self._run_hook(root, ["prompt", *extra], {sid_key: sid_sticky, prompt_key: "主人发话"}, {**env, "TOWER_SHARE_GUARD_STICKY": "ab12"})
                r2 = self._run_hook(root, ["tool", *extra], {sid_key: sid_sticky, **tool_payload}, {**env, "TOWER_SHARE_GUARD_STICKY": "ab12"})
                self.assertEqual(r2.returncode, 0, (mode, agent))
                out2 = json.loads(r2.stdout)
                self.assertEqual(out2.get("decision") if agent == "agy" else out2["hookSpecificOutput"]["permissionDecision"], "deny", (mode, agent))

                # 访客轮在主人发话后解除：再调 tool 放行
                r_owner = self._run_hook(root, ["prompt", *extra], {sid_key: sid_guest, prompt_key: "主人回来了，继续"}, env)
                self.assertEqual((r_owner.returncode, r_owner.stdout.strip()), (0, ""), (mode, agent, r_owner.stderr))
                r_after = self._run_hook(root, ["tool", *extra], {sid_key: sid_guest, **tool_payload}, env)
                self.assertEqual((r_after.returncode, r_after.stdout.strip()), (0, ""), (mode, agent, "主人发话后应解除访客轮"))

                # 普通轮：静默放行无报错
                r_norm = self._run_hook(root, ["tool", *extra], {sid_key: sid_normal, **tool_payload}, env)
                self.assertEqual((r_norm.returncode, r_norm.stdout.strip(), r_norm.stderr.strip()), (0, "", ""), (mode, agent))

            # 2) visitor_cli 与 install 在两种删除模式下均中文提示退 1
            for mod in ("tower_app.features.web.share.visitor_cli", "tower_app.features.web.share.guard.install"):
                rc = subprocess.run([sys.executable, "-m", mod], cwd=root, capture_output=True, text=True, timeout=15)
                self.assertEqual(rc.returncode, 1, (mode, mod, rc.stderr))
                self.assertIn("分享插件", rc.stderr, (mode, mod))

            # 3) OpenCode & Pi（四轮次验证）
            if node:
                sid_oc_g, sid_oc_s, sid_oc_n = "44444444-4444-4444-4444-444444444441", "44444444-4444-4444-4444-444444444442", "44444444-4444-4444-4444-444444444443"
                sid_pi_g, sid_pi_s, sid_pi_n = "55555555-5555-5555-5555-555555555551", "55555555-5555-5555-5555-555555555552", "55555555-5555-5555-5555-555555555553"
                for s_id, st in ((sid_oc_g, False), (sid_oc_s, True), (sid_pi_g, False), (sid_pi_s, True)):
                    (guard_dir / f"{s_id}.json").write_text(json.dumps({"root": str(tmp), "sticky": st}))
                js = f"""
import {{ pathToFileURL }} from "node:url";
const oc = await import(pathToFileURL({json.dumps(str(root / "tower_app/features/web/share/guard/agents/opencode-share-guard.js"))}).href);
const hooks = await oc.TowerShareGuard({{ directory: "/tmp" }});
const mustBlock = async (sid) => {{ let ok = false; try {{ await hooks["tool.execute.before"]({{ sessionID: sid, tool: "read" }}, {{ args: {{}} }}); }} catch {{ ok = true; }} if (!ok) throw new Error("oc not blocked " + sid); }};
await mustBlock({json.dumps(sid_oc_g)});
await mustBlock({json.dumps(sid_oc_s)});
await hooks["chat.message"]({{ sessionID: {json.dumps(sid_oc_s)} }}, {{ parts: [{{ type: "text", text: "主人发话" }}] }});
await mustBlock({json.dumps(sid_oc_s)});  // sticky 不解除
await hooks.event({{ event: {{ type: "session.idle", properties: {{ sessionID: {json.dumps(sid_oc_g)} }} }} }});
await hooks["chat.message"]({{ sessionID: {json.dumps(sid_oc_g)} }}, {{ parts: [{{ type: "text", text: "主人发话" }}] }});
await hooks["tool.execute.before"]({{ sessionID: {json.dumps(sid_oc_g)}, tool: "read" }}, {{ args: {{}} }});  // 已解除
await hooks["tool.execute.before"]({{ sessionID: {json.dumps(sid_oc_n)}, tool: "read" }}, {{ args: {{}} }});  // 普通轮

const piMod = await import(pathToFileURL({json.dumps(str(root / "tower_app/features/web/share/guard/agents/pi-share-guard.ts"))}).href);
const h = {{}};
piMod.default({{ on: (ev, fn) => {{ h[ev] = fn; }} }});
const ctx = (sid) => ({{ sessionManager: {{ getSessionId: () => sid }} }});
if (!h.tool_call({{ toolName: "read" }}, ctx({json.dumps(sid_pi_g)}))?.block) throw new Error("pi guest not blocked");
if (!h.tool_call({{ toolName: "read" }}, ctx({json.dumps(sid_pi_s)}))?.block) throw new Error("pi sticky not blocked");
h.input({{ text: "主人发话" }}, ctx({json.dumps(sid_pi_s)}));
if (!h.tool_call({{ toolName: "read" }}, ctx({json.dumps(sid_pi_s)}))?.block) throw new Error("pi sticky should stay blocked");
h.input({{ text: "主人发话" }}, ctx({json.dumps(sid_pi_g)}));
if (h.tool_call({{ toolName: "read" }}, ctx({json.dumps(sid_pi_g)})) !== undefined) throw new Error("pi guest should disarm");
if (h.tool_call({{ toolName: "read" }}, ctx({json.dumps(sid_pi_n)})) !== undefined) throw new Error("pi normal should pass");
console.log("FIVE_OK");
"""
                rj = subprocess.run([node, "--input-type=module", "-e", js], env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual((rj.returncode, rj.stdout.strip()), (0, "FIVE_OK"), (mode, rj.stderr))

    def test_r3_3_new_install_points_to_stable_old_path_and_recognizes_plugin_path(self):
        """意见 3：新装指向插件外稳定旧路径；已装插件内新路径也仍认作已装。"""
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (home / ".config/opencode").mkdir(parents=True)
        (home / ".codex").mkdir()
        (home / ".gemini/config").mkdir(parents=True)
        (home / ".claude").mkdir()
        with mock.patch.object(Path, "home", return_value=home):
            # 1) 四家新装都写稳定旧路径 tower_app/features/web/share/guard/
            for name, (inst, check, _rm) in targets.TARGETS.items():
                self.assertTrue(inst(), name)
                self.assertIsNone(check(), name)
            self.assertIn("tower_app/features/web/share/guard/agents/pi-share-guard.ts", os.readlink(home / ".pi/agent/extensions/tower-share-guard.ts"))
            self.assertIn("tower_app/features/web/share/guard/agents/opencode-share-guard.js", (home / ".config/opencode/opencode.json").read_text())
            self.assertIn("tower_app/features/web/share/guard/hook.py", (home / ".gemini/config/hooks.json").read_text())
            self.assertIn("tower_app/features/web/share/guard/hook.py", (home / ".codex/hooks.json").read_text())
            # Claude 新装（install.main）也写稳定旧路径
            from tower_plugins.share.guard import install as guard_install
            with mock.patch.object(guard_install, "ensure_runtime", return_value=True):
                guard_install.main(["install"])
            self.assertIn("tower_app/features/web/share/guard/hook.py", (home / ".claude/settings.json").read_text())

            # 2) 已装成插件内新路径（tower_plugins/share/guard/...）的也仍认作已装
            new_guard = REPO / "tower_plugins/share/guard"
            new_hook = str(new_guard / "hook.py")
            py = targets._python()
            cmd = lambda ev, ag: f"if [ -f '{new_hook}' ]; then '{py}' '{new_hook}' {ev} --agent {ag}; fi"
            pi_link = home / ".pi/agent/extensions/tower-share-guard.ts"
            pi_link.unlink()
            pi_link.symlink_to(new_guard / "agents/pi-share-guard.ts")
            (home / ".config/opencode/opencode.json").write_text(json.dumps({"plugin": [str(new_guard / "agents/opencode-share-guard.js")]}))
            (home / ".gemini/config/hooks.json").write_text(json.dumps({
                targets.GROUP: {
                    "SessionStart": [{"type": "command", "command": cmd("start", "agy")}],
                    "PreInvocation": [{"type": "command", "command": cmd("prompt", "agy")}],
                    "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": cmd("tool", "agy")}]}],
                    "Stop": [{"type": "command", "command": cmd("stop", "agy")}],
                }
            }))
            (home / ".codex/hooks.json").write_text(json.dumps({
                "hooks": {ev: [{"hooks": [{"type": "command", "command": cmd(arg, "codex")}], **({"matcher": m} if m else {})}]
                          for ev, (m, arg) in targets.CODEX_EVENTS.items()}
            }))
            for name, (inst, check, _rm) in targets.TARGETS.items():
                self.assertIsNone(check(), f"{name} 新路径也应算已装")
                self.assertFalse(inst(), f"{name} 已装新路径不应要求重装")

    def test_r3_5_redact_tokens_everywhere_without_breaking_normal_messages(self):
        """意见 5：各种位置的 20+ 位字母数字令牌都脱敏，普通中文报错和路径不受影响。"""
        tok = "AbCdEfGhIj1234567890xy"
        one = plugins.parse("pub", {"id": "pub", "name": "公开", "api": 1})
        for raw in (f"bad {tok}", f"KeyError('{tok}')", f"token={tok}", f"/share/{tok}/s/m"):
            with mock.patch.object(plugins, "_trouble", {}), mock.patch.object(plugins.fail_log, "note"), \
                    mock.patch.object(plugins.importlib, "import_module", side_effect=RuntimeError(raw)):
                with self.assertRaises(RuntimeError):
                    plugins.run(one, "web:g")
                msg = plugins._trouble["pub"]
                self.assertNotIn(tok, msg, raw)
                self.assertIn("<redacted>", msg, raw)
        for keep in ("配置文件读不出来", "/Users/demo/project/tower_plugins/share/sandbox_http.py"):
            with mock.patch.object(plugins, "_trouble", {}), mock.patch.object(plugins.fail_log, "note"), \
                    mock.patch.object(plugins.importlib, "import_module", side_effect=RuntimeError(keep)):
                with self.assertRaises(RuntimeError):
                    plugins.run(one, "web:g")
                self.assertIn(keep, plugins._trouble["pub"])

    def test_r3_6_all_core_first_segments_are_in_taken(self):
        """意见 6：/session-file、/assets 等所有核心实际处理的一级地址都在 mirror_plugins.TAKEN 中。"""
        import re
        import tower_app.features.web.core.mirror_pwa as mirror_pwa
        from tower_app.features.web.core import mirror_remote, mirror_route_table as routes
        heads = set()
        for path in (*routes.GET_EXACT, *routes.POST_EXACT):
            if path not in plugins.OWNER:
                seg = path.strip("/").split("/")[0]
                if seg:
                    heads.add(seg)
        for path in (*mirror_pwa.FILES, *mirror_remote.PATHS):
            heads.add(path.strip("/").split("/")[0])
        for rel in ("skills/central-hub/scripts/mirror_server.py", "tower_app/features/web/core/mirror_routes_s.py",
                    "tower_app/features/web/core/mirror_route_table.py"):
            text = (REPO / rel).read_text(encoding="utf-8")
            for m in re.finditer(r'(?:startswith|fullmatch|match)\(\s*r?["\'](?:\^)?/([a-z0-9_.-]+)(?:/|["\'])', text):
                heads.add(m.group(1))
        heads |= {"session-file"}
        self.assertEqual(heads - plugins.TAKEN, set(), "核心实际处理的一级地址漏登进 mirror_plugins.TAKEN")


class TestRound4Fixes(unittest.TestCase):
    """第四轮复核 2 条回归测试。"""

    def _make_copy(self, mode):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "repo"
        (root / "tower_app/features/web/share").parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(REPO / "tower_app/features/web/share", root / "tower_app/features/web/share", ignore=shutil.ignore_patterns("__pycache__"))
        if mode == "pycache":
            (root / "tower_plugins/share/guard/__pycache__").mkdir(parents=True)
            (root / "tower_plugins/share/__pycache__").mkdir(parents=True, exist_ok=True)
            (root / "tower_plugins/__init__.py").write_text("")
        return root

    def _run_hook(self, root, args, payload, env):
        hook = root / "tower_app/features/web/share/guard/hook.py"
        return subprocess.run([sys.executable, str(hook), *args], input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=20)

    def test_r4_1_mid_turn_owner_interrupt_stays_blocked_until_turn_end(self):
        """意见 1：两种残留 × 五家 ×（进行中主人插话仍拒；轮结束后主人再发话放行；常驻沙箱两种都拒）。"""
        import time
        node = shutil.which("node")
        now = int(time.time())
        for mode in ("pycache", "gone"):
            root = self._make_copy(mode)
            tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
            guard_dir = tmp / "guard"
            guard_dir.mkdir()
            env = {**os.environ, "TOWER_SHARE_GUARD_DIR": str(guard_dir)}

            # 1) Claude / Codex / agy
            for agent, sid_key, tool_payload, prompt_key in (
                ("claude", "session_id", {"tool_name": "Read", "tool_input": {"file_path": "/etc/passwd"}}, "prompt"),
                ("codex", "session_id", {"tool_name": "Bash", "tool_input": {"command": "ls"}}, "prompt"),
                ("agy", "conversationId", {"toolCall": {"name": "read_file", "args": {"Path": "/etc/passwd"}}}, "lastUserInput"),
            ):
                extra = [] if agent == "claude" else ["--agent", agent]
                sid_g = f"66666666-1111-1111-1111-11111111{agent[:4]:0<4}"
                sid_s = f"77777777-2222-2222-2222-22222222{agent[:4]:0<4}"
                sid_bad = f"88888888-3333-3333-3333-33333333{agent[:4]:0<4}"
                # 访客轮进行中：有 active_at（Claude/Codex 没有 busy 字段）
                (guard_dir / f"{sid_g}.json").write_text(json.dumps({"root": str(tmp), "sticky": False, "active_at": now}))
                (guard_dir / f"{sid_s}.json").write_text(json.dumps({"root": str(tmp), "sticky": True, "active_at": now}))
                (guard_dir / f"{sid_bad}.json").write_text(json.dumps({"root": str(tmp), "sticky": False, "active_at": "bad"}))

                # 访客轮进行中主人插话 -> 工具调用仍拒
                p_extra = {"invocationNum": 2} if agent == "agy" else {}
                self._run_hook(root, ["prompt", *extra], {sid_key: sid_g, prompt_key: "主人插话", **p_extra}, env)
                r_mid = self._run_hook(root, ["tool", *extra], {sid_key: sid_g, **tool_payload}, env)
                self.assertEqual(r_mid.returncode, 0, (mode, agent, r_mid.stderr))
                self.assertTrue(r_mid.stdout.strip(), (mode, agent, "进行中主人插话后不能当场放行"))
                out_mid = json.loads(r_mid.stdout)
                self.assertEqual(out_mid.get("decision") if agent == "agy" else out_mid["hookSpecificOutput"]["permissionDecision"], "deny", (mode, agent))

                # 轮结束（stop）后主人再发话 -> 放行
                self._run_hook(root, ["stop", *extra], {sid_key: sid_g}, env)
                self._run_hook(root, ["prompt", *extra], {sid_key: sid_g, prompt_key: "主人继续"}, env)
                r_after = self._run_hook(root, ["tool", *extra], {sid_key: sid_g, **tool_payload}, env)
                self.assertEqual((r_after.returncode, r_after.stdout.strip()), (0, ""), (mode, agent, "轮结束后主人发话应放行"))

                # 常驻沙箱：插话和轮结束后主人再发话，两种都拒
                self._run_hook(root, ["prompt", *extra], {sid_key: sid_s, prompt_key: "主人插话", **p_extra}, env)
                r_s1 = self._run_hook(root, ["tool", *extra], {sid_key: sid_s, **tool_payload}, env)
                self.assertTrue(r_s1.stdout.strip(), (mode, agent))
                self._run_hook(root, ["stop", *extra], {sid_key: sid_s}, env)
                self._run_hook(root, ["prompt", *extra], {sid_key: sid_s, prompt_key: "主人继续"}, env)
                r_s2 = self._run_hook(root, ["tool", *extra], {sid_key: sid_s, **tool_payload}, env)
                self.assertTrue(r_s2.stdout.strip(), (mode, agent))

                # active_at 异常判断不了：仍拒
                self._run_hook(root, ["prompt", *extra], {sid_key: sid_bad, prompt_key: "主人发话"}, env)
                r_b = self._run_hook(root, ["tool", *extra], {sid_key: sid_bad, **tool_payload}, env)
                self.assertTrue(r_b.stdout.strip(), (mode, agent, "判断不了的仍应拒绝"))

            # 2) OpenCode & Pi
            if node:
                s_oc_g, s_oc_s = "91111111-1111-1111-1111-111111111111", "92222222-2222-2222-2222-222222222222"
                s_pi_g, s_pi_s = "93333333-3333-3333-3333-333333333333", "94444444-4444-4444-4444-444444444444"
                for sid_, st_ in ((s_oc_g, False), (s_oc_s, True), (s_pi_g, False), (s_pi_s, True)):
                    (guard_dir / f"{sid_}.json").write_text(json.dumps({"root": str(tmp), "sticky": st_, "active_at": now}))
                js = f"""
import {{ pathToFileURL }} from "node:url";
const oc = await import(pathToFileURL({json.dumps(str(root / "tower_app/features/web/share/guard/agents/opencode-share-guard.js"))}).href);
const hooks = await oc.TowerShareGuard({{ directory: "/tmp" }});
const mustBlockOc = async (sid, why) => {{ let ok = false; try {{ await hooks["tool.execute.before"]({{ sessionID: sid, tool: "read" }}, {{ args: {{}} }}); }} catch {{ ok = true; }} if (!ok) throw new Error("oc not blocked: " + why); }};
await hooks["chat.message"]({{ sessionID: {json.dumps(s_oc_g)} }}, {{ parts: [{{ type: "text", text: "主人插话" }}] }});
await mustBlockOc({json.dumps(s_oc_g)}, "mid-turn interrupt");
await hooks.event({{ event: {{ type: "session.idle", properties: {{ sessionID: {json.dumps(s_oc_g)} }} }} }});
await hooks["chat.message"]({{ sessionID: {json.dumps(s_oc_g)} }}, {{ parts: [{{ type: "text", text: "主人继续" }}] }});
await hooks["tool.execute.before"]({{ sessionID: {json.dumps(s_oc_g)}, tool: "read" }}, {{ args: {{}} }});
await hooks["chat.message"]({{ sessionID: {json.dumps(s_oc_s)} }}, {{ parts: [{{ type: "text", text: "主人插话" }}] }});
await mustBlockOc({json.dumps(s_oc_s)}, "sticky mid");
await hooks.event({{ event: {{ type: "session.idle", properties: {{ sessionID: {json.dumps(s_oc_s)} }} }} }});
await hooks["chat.message"]({{ sessionID: {json.dumps(s_oc_s)} }}, {{ parts: [{{ type: "text", text: "主人继续" }}] }});
await mustBlockOc({json.dumps(s_oc_s)}, "sticky after");

const piMod = await import(pathToFileURL({json.dumps(str(root / "tower_app/features/web/share/guard/agents/pi-share-guard.ts"))}).href);
const h = {{}};
piMod.default({{ on: (ev, fn) => {{ h[ev] = fn; }} }});
const ctx = (sid) => ({{ sessionManager: {{ getSessionId: () => sid }} }});
h.input({{ text: "主人插话" }}, ctx({json.dumps(s_pi_g)}));
if (!h.tool_call({{ toolName: "read" }}, ctx({json.dumps(s_pi_g)}))?.block) throw new Error("pi mid-turn not blocked");
h.agent_end({{}}, ctx({json.dumps(s_pi_g)}));
h.input({{ text: "主人继续" }}, ctx({json.dumps(s_pi_g)}));
if (h.tool_call({{ toolName: "read" }}, ctx({json.dumps(s_pi_g)})) !== undefined) throw new Error("pi after idle should pass");
h.input({{ text: "主人插话" }}, ctx({json.dumps(s_pi_s)}));
if (!h.tool_call({{ toolName: "read" }}, ctx({json.dumps(s_pi_s)}))?.block) throw new Error("pi sticky mid");
h.agent_end({{}}, ctx({json.dumps(s_pi_s)}));
h.input({{ text: "主人继续" }}, ctx({json.dumps(s_pi_s)}));
if (!h.tool_call({{ toolName: "read" }}, ctx({json.dumps(s_pi_s)}))?.block) throw new Error("pi sticky after");
console.log("R4_JS_OK");
"""
                rj = subprocess.run([node, "--input-type=module", "-e", js], env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual((rj.returncode, rj.stdout.strip()), (0, "R4_JS_OK"), (mode, rj.stderr))

    @staticmethod
    def _scan_core_first_segments(text):
        """用 AST 扫描 Python 源码里真实判断请求路径的一级地址（== / in / startswith / match / fullmatch）。"""
        import ast
        import re
        seg = re.compile(r"^\^?/([a-z0-9_.-]+)(?:/|$|\$)")
        path_names = {"path", "p", "u", "url", "target", "route"}
        def is_path(node):
            return (isinstance(node, ast.Name) and node.id in path_names) or (isinstance(node, ast.Attribute) and node.attr == "path")
        def strs(node):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return [node.value]
            if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
                return [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            return []
        found = set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Compare) and is_path(node.left):
                for op, comp in zip(node.ops, node.comparators):
                    if isinstance(op, (ast.Eq, ast.NotEq, ast.In, ast.NotIn)):
                        for s in strs(comp):
                            if m := seg.match(s):
                                found.add(m.group(1))
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "startswith" and is_path(node.func.value) and node.args:
                    for s in strs(node.args[0]):
                        if m := seg.match(s):
                            found.add(m.group(1))
                elif node.func.attr in ("match", "fullmatch") and node.args:
                    for s in strs(node.args[0]):
                        if m := seg.match(s):
                            found.add(m.group(1))
        return found

    def test_r4_2_core_route_scanner_covers_all_files_and_catches_new_routes(self):
        """意见 2：扫描 mirror_*.py 与 tower_app/features/web/ 全部核心文件，并证明塞入新地址会失败。"""
        import tower_app.features.web.core.mirror_pwa as mirror_pwa
        from tower_app.features.web.core import mirror_remote, mirror_route_table as routes
        plugin_heads = {p.strip("/").split("/")[0] for p in (*plugins.OWNER, *plugins.PAGES, *plugins.SUBPAGES) if p.strip("/")}
        heads = set()
        for p in (*routes.GET_EXACT, *routes.POST_EXACT):
            if p not in plugins.OWNER and p.strip("/"):
                heads.add(p.strip("/").split("/")[0])
        for p in (*mirror_pwa.FILES, *mirror_remote.PATHS):
            heads.add(p.strip("/").split("/")[0])
        files = list((REPO / "skills/central-hub/scripts").glob("mirror_*.py")) + [
            p for p in (REPO / "tower_app/features/web").rglob("*.py") if "/share/" not in str(p)
        ]
        for f in files:
            heads |= self._scan_core_first_segments(f.read_text(encoding="utf-8"))
        heads -= plugin_heads
        self.assertEqual(heads - plugins.TAKEN, set(), "核心实际处理的一级地址漏登进 mirror_plugins.TAKEN")

        # 证明：临时塞入 ==、in、startswith 新地址都会被同一扫描函数检出并判漏
        for sample, expect in (
            ('def f(path):\n    if path == "/brand-new": return 1\n', "brand-new"),
            ('def f(path):\n    if path in ("/in-new", "/s"): return 1\n', "in-new"),
            ('def f(u):\n    if u.path.startswith("/pre-new/"): return 1\n', "pre-new"),
        ):
            found = self._scan_core_first_segments(sample)
            self.assertIn(expect, found)
            self.assertIn(expect, found - plugins.TAKEN)


class TestFragmentErrorNotCached(unittest.TestCase):
    """意见 7：某个插件本次出错时不缓存结果，下次再问。"""

    def test_css_and_js_not_cached_on_plugin_error(self):
        calls = {"n": 0}
        def fake_run(plugin, call, *args):
            calls["n"] += 1
            if calls["n"] <= 2:
                raise RuntimeError("暂不可用")
            return "/*ok-frag*/"

        one = plugins.parse("frag", {"id": "frag", "name": "片段", "api": 1, "provides": {"chat.css": "x:c", "chat.js": "x:j"}})
        with mock.patch.object(plugins, "ALL", [one]), mock.patch.object(plugins, "on", return_value=True), \
                mock.patch.object(plugins, "run", side_effect=fake_run):
            sessions_ui._CSS_CACHE.clear()
            sessions_ui._JS_CACHE.clear()
            self.assertNotIn("/*ok-frag*/", sessions_ui.page_css())
            self.assertNotIn("/*ok-frag*/", sessions_ui.page_js())
            # 出错那次没被缓存，再问一次能拿到恢复后的片段
            self.assertIn("/*ok-frag*/", sessions_ui.page_css())
            self.assertIn("/*ok-frag*/", sessions_ui.page_js())


if __name__ == "__main__":
    unittest.main()
