"""Antigravity（agy）接入 A 步：白名单/起法/额度页选项/图标与标签/状态行展示。"""
import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
sys.path.insert(0, str(ROOT / "tests"))
from tower_plugins.hub.dispatch import open_line_herdr as hd


class TestWhitelist(unittest.TestCase):
    def test_runtime_lists_contain_agy(self):
        import tower_app.tasks as tasks
        import tower_app.features.web.home.mirror_session_discovery as disc
        self.assertIn("agy", tasks.RUNTIMES)
        self.assertIn("agy", disc.RUNTIMES)

    def test_left_column_icon_kind_not_generic(self):
        import tower_app.features.web.home.mirror_list as ml
        src = Path(ml.__file__).read_text(encoding="utf-8")
        m = re.search(r"kind = runtime if runtime in \{(.*?)\}", src, re.S)
        self.assertIsNotNone(m)
        self.assertIn('"agy"', m.group(1))

    def test_icon_and_label_registered(self):
        from tower_app.features.web.home import mirror_agent_icons as icons
        self.assertTrue(icons.icon("agy").startswith("data:image/svg+xml;base64,"))
        self.assertNotEqual(icons.icon("agy"), icons.icon("claude"))


FULL = "--dangerously-skip-permissions"


class TestAgentArgs(unittest.TestCase):
    def test_agy_prefers_the_effort_in_the_model_id(self):
        self.assertEqual(hd.agent_args("agy", "gemini-3.8-flash-high", "low"),
                         ["--model", "gemini-3.8-flash-high", FULL])
        self.assertEqual(hd.agent_args("agy", "gemini-3.8-flash", "low"),
                         ["--model", "gemini-3.8-flash", "--effort", "low", FULL])
        import dispatch_roles
        self.assertEqual(dispatch_roles._args("agy", "gemini-3.8-flash-high", "low"),
                         " -- --model gemini-3.8-flash-high " + FULL)

    def test_agy_always_full_permission_once(self):
        from tower_plugins.ai_agy import records as mirror_agy
        for model, effort in (("m", ""), ("", ""), ("gemini-3.8-flash-high", "low")):
            args = mirror_agy.launch_args(model, effort)
            self.assertEqual(args.count(FULL), 1)
            self.assertEqual(args[-1], FULL)

    def test_agy_gets_no_preset_session_id(self):
        """agy 的会话号由它自己生成、不能预传：起法里不带 --session-id。"""
        self.assertEqual(hd.agent_args("agy", "m", "", sid="S"), ["--model", "m", FULL])


class TestQuotaRoles(unittest.TestCase):

    def test_dispatch_roles_knows_agy_kind(self):
        import dispatch_roles as dr
        self.assertIn("agy", dr.HERDR_KINDS)


class TestStatusLine(unittest.TestCase):
    def test_display_gives_model_and_effort_without_quota(self):
        import tower_app.features.web.chat.mirror_status_line as sl
        st = {"runtime": "agy", "model": "gemini-3.8-flash", "effort": "high"}
        self.assertEqual(sl.display(st), [("模型", "gemini-3.8-flash"), ("思考", "high")])
        self.assertEqual(sl.display({"runtime": "agy"}), [("模型", "未知"), ("思考", "未知")])

    def test_js_modelbar_matches_python(self):
        import json
        import shutil
        import subprocess
        import tower_app.features.web.chat.mirror_ui_ring as ring
        if not shutil.which("node"):
            self.skipTest("没有 node")
        st = {"runtime": "agy", "model": "gemini-3.8-flash", "effort": "high"}
        script = ("const hooks=[],mounts=[];const b={innerHTML:'',dataset:{}};const document={addEventListener(){}};"
                  "function $(i){return i==='modelbar'?b:null}" + ring.RING_JS
                  + f";modelbar(JSON.parse({json.dumps(json.dumps(st))}));process.stdout.write(b.innerHTML)")
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20).stdout
        self.assertEqual(out.count("mb-cell"), 2)  # 模型 + 思考，没有 5h/周
        self.assertIn("gemini-3.8-flash", out)
        self.assertIn("high", out)


class TestHosts(unittest.TestCase):
    def test_agy_host_registered(self):
        from tower_app.features.sessions.todo import setup_base as base
        self.assertIn("agy", base.HOSTS)
        self.assertEqual(base.HOST_BINS["agy"], "agy")
        self.assertTrue(base.HOST_HOMES["agy"].endswith("antigravity-cli"))


if __name__ == "__main__":
    unittest.main()
