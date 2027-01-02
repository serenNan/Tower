"""自带插件目录整个删掉（或只剩缓存）、逐个删掉：核心照常起，各外部入口有话说、不抛堆栈；核心不点名任何插件。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = "skills/central-hub/scripts"
SAID = (f"{SCRIPTS}/tower_remind.py", f"{SCRIPTS}/park_start.py", f"{SCRIPTS}/annot.py",
        f"{SCRIPTS}/open_line.py", f"{SCRIPTS}/close_line.py", f"{SCRIPTS}/dispatch_roles.py",
        "tower_app/tasks.py")


# 可以直接点名插件的只有这些：插件框架自己，和路径不能改、只做转接的外部入口。名单只减不加；核心要用插件的东西，走 mirror_plugins.ask
MAY_NAME = {*(f"tower_app/{one}" for one in """
    agent_message_cli.py agent_message_mcp.py desktop_monitor/cli.py
    features/biz/quota/mirror_line_cost.py features/coordination/direct_lane.py
    features/coordination/feishu/cli.py features/coordination/spawn_child.py
    features/coordination/voice/voice_dispatch.py features/coordination/voice/voice_review.py features/coordination/voice/voice_testbox.py
    features/coordination/wechat/cli.py features/sessions/todo/draft_run.py features/web/core/mirror_plugins.py
    features/web/core/mirror_tailscale_watch.py features/web/share/guard/hook.py features/web/share/guard/install.py
    features/web/share/visitor_cli.py goal_mcp.py remote_test/__main__.py tasks.py todo_mcp.py
    """.split()), *(f"{SCRIPTS}/{one}.py" for one in """
    agent_message_bridge agent_message_notify_send annot auto_park close_line close_line_adapter dispatch_roles handover_cli
    hub_awaiting hub_board hub_ctx_guard hub_done ios_reinstall merge_small open_line park_receipt_cli park_start
    remote_test_grant resident_restart tg_bark tg_lint tg_reply_guard tg_to_hub tg_topic_ctx tg_topic_push tg_topic_route todo_nudge tower_remind
    tunnel_watch
    """.split())}
OPEN_CORE = """
import json, unittest.mock as mock, mirror_server
from tower_app.features.web.core import mirror_plugins
sess, sent = mirror_server.sess, []
box = "\\n".join(["─" * 40, "❯", "─" * 40, "  ⏵⏵ bypass permissions on"])
pane = dict(pane_id="w1:p1", workspace_id="w1", label="甲会话", agent_status="idle", agent="claude", agent_session=dict(value="s1"))
said = dict(pane=dict(panes=[pane]), workspace=dict(workspaces=[dict(workspace_id="w1", label="一号", number=1)]))
def herdr(*a):
    return box if a[:2] == ("pane", "read") else json.dumps(dict(result=said.get(a[0], {})))
mock.patch.object(sess.pb, "_herdr", herdr).start()
mock.patch.object(sess.subprocess, "run", lambda *a, **k: sent.append(a[0]) or mock.Mock(returncode=0, stdout="", stderr="")).start()
for one in (None, "w1:p1"):
    page = sess.page(one, "tok")
    assert "甲会话" in page and 'id="ns-modal"' in page and 'id="stg"' in page, one
assert 'id="say"' in page
assert sess.send("w1:p1", "你好")[0] == 202 and any("你好" in " ".join(map(str, one)) for one in sent), sent
print(json.dumps([[one.id for one in mirror_plugins.ALL], sorted(mirror_plugins.BAD)]))
"""


class CoreNamesNoPlugin(unittest.TestCase):
    def test_only_listed_forwarders_name_plugins(self):
        named = {str(file.relative_to(ROOT)) for top in ("tower_app", SCRIPTS) for file in (ROOT / top).rglob("*.py")
                 if re.search(r"^\s*(?:from|import) tower_plugins\b|import_module\(\s*f?[\"']tower_plugins\b", file.read_text(encoding="utf-8"), re.M)}
        self.assertEqual(sorted(named - MAY_NAME), [], "核心不直接 import 插件，走 mirror_plugins.ask")
        self.assertEqual(sorted(MAY_NAME - named), [], "已经不点名插件了，从名单里划掉")


class EachPluginGone(unittest.TestCase):
    def test_core_pages_open_and_only_dependents_stop(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "repo"
        skip = shutil.ignore_patterns("__pycache__", "node_modules", "*.png", "*.mp3", "*.wav")
        for name in ("tower_app", SCRIPTS, "tower_plugins", "tower_themes"):
            shutil.copytree(ROOT / name, root / name, ignore=skip)
        needs = {f.parent.name: json.loads(f.read_text(encoding="utf-8")).get("requires") or [] for f in (root / "tower_plugins").glob("*/plugin.json")}
        env = {**os.environ, "PYTHONPATH": f"{root}:{root / SCRIPTS}", "TOWER_PLUGINS_DIR": str(root / ".local/plugins"),
               "TOWER_FEATURES_FILE": str(root / ".local/features.json"), "TOWER_LOG_DIR": str(root / ".local")}
        self.assertGreater(len(needs), 30)
        for gone in sorted(needs):
            with self.subTest(gone):
                away = root / "gone"
                (root / "tower_plugins" / gone).rename(away)
                try:
                    got = subprocess.run([sys.executable, "-c", OPEN_CORE], capture_output=True, text=True, timeout=60, cwd=root, env=env)
                finally:
                    away.rename(root / "tower_plugins" / gone)
                self.assertEqual(got.returncode, 0, got.stderr[-1500:])
                loaded, bad = map(set, json.loads(got.stdout.strip().splitlines()[-1]))
                self.assertLessEqual(bad, {one for one, deps in needs.items() if gone in deps})
                self.assertEqual(loaded | bad, set(needs) - {gone})  # 其余的真的都装上了


class WithoutPlugins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve() / "repo"
        skip = shutil.ignore_patterns("__pycache__", "node_modules", "*.png", "*.mp3", "*.wav")
        for name in ("tower_app", SCRIPTS):
            shutil.copytree(ROOT / name, cls.root / name, ignore=skip)
        (cls.root / ".local/plugins").mkdir(parents=True)
        cls.env = {**os.environ, "PYTHONPATH": f"{cls.root}:{cls.root / SCRIPTS}", "TOWER_PLUGINS_DIR": str(cls.root / ".local/plugins"),
                   "TOWER_FEATURES_FILE": str(cls.root / ".local/features.json"), "TOWER_LOG_DIR": str(cls.root / ".local")}

    def python(self, *args):
        return subprocess.run([sys.executable, *args], capture_output=True, text=True, timeout=60, cwd=self.root, env=self.env)

    def starts(self):
        got = self.python("-c", "import mirror_server\nfrom tower_app import tower_mcp\n"
                                "from tower_app.features.web.core import mirror_plugins as p\n"
                                "tower_mcp.create_server(None, lambda: 'x', lambda: 'y')\nprint(len(p.ALL), p.BAD)")
        self.assertEqual((got.returncode, got.stdout.strip()), (0, "0 {}"), got.stderr[-1500:])

    def test_core_starts_with_the_folder_gone_or_only_caches_left(self):
        self.starts()
        (self.root / "tower_plugins/hub/__pycache__").mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root / "tower_plugins")
        self.starts()

    def test_own_plugins_still_load(self):
        own = self.root / ".local/plugins/mine"
        own.mkdir()
        self.addCleanup(shutil.rmtree, own)
        (own / "__init__.py").write_text("")
        (own / "hooks.py").write_text("def hi():\n    return 'hi'\n")
        (own / "plugin.json").write_text('{"id":"mine","name":"我的","version":"1.0.0","api":1,"icon":"bug","category":"tasks",'
                                         '"description":"x","permissions":[],"provides":{"demo.hi":"hooks:hi"}}')
        got = self.python("-c", "from tower_app.features.web.core import mirror_plugins as p; print(p.BAD, p.ask('demo.hi'))")
        self.assertEqual(got.stdout.strip(), "{} hi", got.stderr[-1500:])

    def test_entries_say_so_instead_of_crashing(self):
        for name in SAID:
            with self.subTest(name):
                got = self.python(name, "list")
                self.assertNotIn("Traceback", got.stderr)
                self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
                self.assertIn("插件没", got.stderr)


if __name__ == "__main__":
    unittest.main()
