"""git_changes 插件：开关两态、404 隔离、钩子安静退出、删目录启动。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mirror_server import Base, srv  # noqa: E402,F401

import tower_app.features.web.core.mirror_features as features  # noqa: E402
import tower_app.features.web.core.mirror_plugins as plugins  # noqa: E402
from tower_app.features.web.chat import mirror_sessions_ui  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


class GitChangesRoutes(Base):
    def test_off_returns_404_for_git_routes(self):
        import http.client
        tok = json.loads(self.req("GET", "/plugins/m")[1])["token"]
        with mock.patch.object(features, "disabled", return_value=frozenset({"git_changes"})):
            self.assertEqual(self.req("GET", "/s/w1:p1/gitchanges")[0], 404)
            self.assertEqual(self.req("GET", "/s/w1:p1/gitlog")[0], 404)
            conn = http.client.HTTPConnection(self.host, timeout=5)
            conn.request("POST", "/s/w1:p1/gitwt", body='{"wt":""}',
                         headers={"Origin": f"http://{self.host}", "X-Board-Token": tok, "Content-Type": "application/json"})
            self.assertEqual(conn.getresponse().status, 404)
            conn.close()

    def test_off_strips_chat_assets_and_keeps_core(self):
        with mock.patch.object(features, "disabled", return_value=frozenset({"git_changes"})):
            css = mirror_sessions_ui.page_css()
            js = mirror_sessions_ui.page_js()
            self.assertNotIn(".tg-panel", css)
            self.assertNotIn(".git-chip", css)
            self.assertNotIn("function tgRailHtml", js)
            self.assertNotIn("function gitCapsule", js)
            self.assertIn("RAIL_EXT", js)

    def test_capture_hook_exits_quietly_when_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            feat = Path(tmp) / "features.json"
            feat.write_text('{"git_changes": false}', encoding="utf-8")
            env = {**os.environ, "HERDR_PANE_ID": "w1:p1", "TOWER_FEATURES_FILE": str(feat),
                   "TOWER_TURN_CACHE": tmp}
            done = subprocess.run(
                [sys.executable, str(REPO / "tools/capture_workspace_turn.py"), "start"],
                input=b'{"session_id":"s1","transcript_path":"/tmp/x","cwd":"/tmp"}',
                env=env, capture_output=True, timeout=15,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse((Path(tmp) / "turns.db").exists())


class GitChangesRemoved(unittest.TestCase):
    def test_server_and_session_page_work_without_folder(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "repo"
        skip = shutil.ignore_patterns("__pycache__", "git_changes", "node_modules")
        for name in ("tower_app", "skills", "tower_plugins"):
            shutil.copytree(REPO / name, root / name, ignore=skip)
        code = textwrap.dedent("""
            import sys
            sys.path[:0] = [".", "skills/central-hub/scripts"]
            from tower_app.features.web.core import mirror_plugins as plugins
            from tower_app.features.web.chat import mirror_sessions_ui
            import tower_app.features.web.chat.mirror_chat_view as mirror_chat_view
            assert "git_changes" not in {p.id for p in plugins.ALL}
            css = mirror_sessions_ui.page_css()
            js = mirror_sessions_ui.page_js()
            assert ".tg-panel" not in css and "tgRailHtml" not in js
            pane = {"id": "w1:p1", "name": "#1 测试", "status": "空闲", "color": "#888", "agent": "claude", "sid": "s1", "cwd": "/tmp"}
            data = {"msgs": [], "ring": {}, "git": None, "bgrun": None, "matdot": False, "hasdoc": False,
                    "docbody": None, "docs": [], "mat": None, "codex": None, "arts": [], "crons": [], "goals": None, "subs": [], "status_line": None}
            html = mirror_chat_view.render(pane, "tok1", data)
            assert 'id="gitmeta"' not in html and 'id="chat"' in html
            print("ok")
        """)
        done = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
