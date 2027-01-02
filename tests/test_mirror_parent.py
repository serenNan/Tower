"""通用父子登记：只读查询、显式整体替换、离线不回退、跨来源环、hub 求根。"""
import ast
import json
import os
import subprocess
import time
import sqlite3
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_parent as mp  # noqa: E402
import tower_app.features.web.chat.mirror_subagents as mirror_subagents_mod  # noqa: E402


def pane(pid, sid, agent="opencode", name=None, **kw):
    return dict(id=pid, sid=sid, agent=agent, name=name or pid, status="空闲",
                color="#888", **kw)


def group(*panes):
    return [("w1", list(panes))]


class TestReadOnlyQuery(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(self.tmp) / "messages.sqlite3"
        self.env = self.enterContext(unittest.mock.patch.dict(os.environ, {"TOWER_AGENT_MESSAGES_DB": str(self.db)}))

    def make_db(self, rows):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE IF NOT EXISTS agent_parents (child_session TEXT PRIMARY KEY, "
                       "parent_session TEXT NOT NULL, source TEXT NOT NULL, updated_at TEXT NOT NULL)")
            db.executemany("INSERT OR REPLACE INTO agent_parents VALUES(?,?,?,?)",
                           [(c, p, "explicit", "2026-11-04T00:00:00Z") for c, p in rows])

    def test_reads_rows(self):
        self.make_db([("ses_c", "ses_p")])
        self.assertEqual(mp.load(), {"ses_c": "ses_p"})

    def test_missing_database_returns_empty_without_creating(self):
        self.assertEqual(mp.load(), {})
        self.assertFalse(self.db.exists(), "读侧不得创建数据库")

    def test_missing_table_returns_empty(self):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE agents (session_id TEXT PRIMARY KEY)")
        self.assertEqual(mp.load(), {})

    def test_corrupt_file_returns_empty(self):
        self.db.write_bytes(b"not a database")
        self.assertEqual(mp.load(), {})

    def test_locked_database_returns_empty(self):
        self.make_db([("ses_c", "ses_p")])
        holder = sqlite3.connect(self.db, timeout=0)
        holder.execute("BEGIN EXCLUSIVE")
        try:
            with unittest.mock.patch.object(mp, "TIMEOUT", 0.01):
                self.assertEqual(mp.load(), {})
        finally:
            holder.rollback()
            holder.close()


    def test_readonly_never_attempts_rw(self):
        self.make_db([("ses_c", "ses_p")])
        opened = []
        real = sqlite3.connect
        def spy(*a, **k):
            opened.append(a[0] if a else k.get("database"))
            return real(*a, **k)
        with unittest.mock.patch.object(sqlite3, "connect", spy):
            mp.load()
        self.assertTrue(opened)
        for target in opened:
            self.assertIn("mode=ro", str(target))
            self.assertNotIn("mode=rw", str(target))

    def test_locked_read_does_not_block(self):
        self.make_db([("ses_c", "ses_p")])
        holder = sqlite3.connect(self.db, timeout=0)
        holder.execute("BEGIN EXCLUSIVE")
        try:
            start = time.monotonic()
            self.assertEqual(mp.load(), {})
            self.assertLess(time.monotonic() - start, 2)  # sqlite 默认会等锁 5 秒；留足余量，机器忙时不误报
        finally:
            holder.rollback(); holder.close()

    def test_path_with_spaces_and_special_chars(self):
        weird = Path(self.tmp) / "a b?c#d.sqlite3"
        with sqlite3.connect(weird) as db:
            db.execute("CREATE TABLE agent_parents (child_session TEXT PRIMARY KEY, parent_session TEXT NOT NULL, source TEXT NOT NULL, updated_at TEXT NOT NULL)")
            db.execute("INSERT INTO agent_parents VALUES('ses_c','ses_p','explicit','x')")
        self.assertEqual(mp.load(weird), {"ses_c": "ses_p"})

    def test_root_path_is_cached_not_respawned(self):
        calls = []
        real = subprocess.run
        def spy(argv, *a, **k):
            if argv[:2] == ["git", "rev-parse"]:
                calls.append(argv)
            return real(argv, *a, **k)
        with unittest.mock.patch.object(mp.subprocess, "run", spy), \
                unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TOWER_AGENT_MESSAGES_DB", None)
            mp._ROOT_CACHE.clear()
            mp.database_path(); mp.database_path(); mp.database_path()
        self.assertLessEqual(len(calls), 1, calls)

    def test_missing_db_creates_nothing_without_override(self):
        before = set(os.listdir(self.tmp))
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TOWER_AGENT_MESSAGES_DB", None)
            mp.database_path()
            mp.load()
        self.assertEqual(set(os.listdir(self.tmp)), before)

    def test_only_imports_tower_app_features(self):
        tree = ast.parse((ROOT / "tower_app/features/web/chat/mirror_parent.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        # 新规则：skills 脚本可 import tower_app，但只许 tower_app.features 下的读侧模块
        self.assertEqual({m for m in imported if m.split(".")[0] == "tower_app"
                          and not m.startswith("tower_app.features.")}, set())



class TestSessionIntegration(unittest.TestCase):
    """走真实 _sessions 入口：category 先注解 hub，再由最终父子图统一求根继承。"""

    def run_sessions(self, panes, explicit, tasks):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        import tower_app.features.web.home.mirror_docs_index as mirror_docs_index
        with unittest.mock.patch.object(mirror_sessions.pb, "_herdr",
                                        side_effect=[json.dumps({"result": {"panes": panes}}),
                                                     json.dumps({"result": {"workspaces": [{"workspace_id": "w1", "number": 1, "label": "w1"}]}})]), \
                unittest.mock.patch("tower_plugins.ai_codex.desktop.merge", lambda p, g: None), \
                unittest.mock.patch.object(mirror_sessions.mirror_codex, "attach", lambda pa, g: set()), \
                unittest.mock.patch.object(mirror_docs_index, "by_pane", return_value=tasks), \
                unittest.mock.patch.object(mp, "load", return_value=explicit):
            return mirror_sessions._sessions()

    def raw(self, pid, sid, hub=None):
        return {"pane_id": pid, "workspace_id": "w1", "tab_id": "w1:t1", "agent": "opencode",
                "agent_session": {"value": sid}, "label": pid, "agent_status": "idle"}

    def test_three_level_hub_from_final_graph_any_order(self):
        tasks = {"pA": {"hub": "personal"}, "pB": {"hub": "work"}, "pC": {"hub": "work"}}
        explicit = {"sesB": "sesA", "sesC": "sesB"}
        for order in ([("pA", "sesA"), ("pB", "sesB"), ("pC", "sesC")],
                      [("pC", "sesC"), ("pB", "sesB"), ("pA", "sesA")],
                      [("pB", "sesB"), ("pC", "sesC"), ("pA", "sesA")]):
            with self.subTest(order=order):
                groups = self.run_sessions([self.raw(pid, sid) for pid, sid in order], explicit, tasks)
                rows = {p["id"]: p for _, ps in groups for p in ps}
                self.assertEqual(rows["pC"]["hub"], "personal")
                self.assertEqual(rows["pB"]["hub"], "personal")



class TestGenericChildVisibility(unittest.TestCase):
    """任意 runtime 当父/子时，通用父详情列表都要看得见子入口（不因父是 opencode 被隐藏）。"""

    def setUp(self):
        import tower_app.features.web.chat.mirror_subagents as mirror_subagents
        self.sa = mirror_subagents

    def make_groups(self, parent_agent, child_agent):
        groups = group(pane("pp", "ses_p", parent_agent, name="父会话"),
                       pane("cc", "ses_c", child_agent, name="子会话"))
        with unittest.mock.patch.object(mp, "load", return_value={"ses_c": "ses_p"}):
            mp._apply(groups)
        return groups

    def test_opencode_parent_codex_child_visible(self):
        groups = self.make_groups("opencode", "codex")
        with unittest.mock.patch.object(self.sa, "list_agents", return_value=[]):
            got = self.sa.subs(groups[0][1][0], None)
        self.assertIsNotNone(got, "OpenCode 当父时通用子列表不能被隐藏")
        self.assertIn("子会话", got["list"])
        self.assertIn('href="/s/cc"', got["list"])

    def test_codex_parent_codex_child_without_legacy_proof(self):
        groups = self.make_groups("codex", "codex")
        parent = groups[0][1][0]
        self.assertFalse(parent.get("codex"), "不应依赖旧 Claude 启动证据")
        with unittest.mock.patch.object(self.sa, "list_agents", return_value=[]):
            got = self.sa.subs(parent, None)
        self.assertIn("子会话", got["list"])
        self.assertIn('href="/s/cc"', got["list"])

    def test_all_runtime_pairs_visible_and_unique(self):
        runtimes = ("claude", "codex", "opencode")
        for pa in runtimes:
            for ca in runtimes:
                with self.subTest(parent=pa, child=ca):
                    groups = self.make_groups(pa, ca)
                    with unittest.mock.patch.object(self.sa, "list_agents", return_value=[]):
                        got = self.sa.subs(groups[0][1][0], None)
                    self.assertIn("子会话", got["list"])
                    self.assertEqual(got["list"].count('href="/s/cc"'), 1)


class TestStaleCodexCards(unittest.TestCase):
    def test_old_parent_codex_card_removed_on_explicit_move(self):
        child = pane("cc", "ses_k", "codex", name="K")
        old = pane("pp", "ses_p", "codex", name="P")
        old["codex"] = [dict(child)]
        new = pane("qq", "ses_q", "codex", name="Q")
        groups = group(old, new, child)
        with unittest.mock.patch.object(mp, "load", return_value={"ses_k": "ses_q"}):
            mp._apply(groups)
        self.assertFalse(old.get("codex"), "显式换父后旧父 codex 卡片必须清掉")
        with unittest.mock.patch.object(mirror_subagents_mod, "list_agents", return_value=[]):
            got = mirror_subagents_mod.subs(old, None)
            self.assertTrue(got is None or "K" not in got["list"])
            self.assertIn('href="/s/cc"', mirror_subagents_mod.subs(new, None)["list"])

    def test_old_parent_codex_card_removed_when_explicit_parent_offline(self):
        child = pane("cc", "ses_k", "codex", name="K")
        old = pane("pp", "ses_p", "codex", name="P")
        old["codex"] = [dict(child)]
        groups = group(old, child)
        with unittest.mock.patch.object(mp, "load", return_value={"ses_k": "ses_gone"}):
            mp._apply(groups, {"ses_k": "ses_p"})
        self.assertFalse(old.get("codex"), "显式父离线也不能回退到旧 codex 卡片")
        with unittest.mock.patch.object(mirror_subagents_mod, "list_agents", return_value=[]):
            got = mirror_subagents_mod.subs(old, None)
            self.assertTrue(got is None or "K" not in got["list"])


class TestMerge(unittest.TestCase):
    def test_explicit_replaces_detected_completely(self):
        groups = group(pane("p1", "ses_p"), pane("ses_old", "ses_old", "codex"), pane("c1", "ses_c"))
        detected = {"ses_c": "ses_old"}
        result = mp.merge({"ses_c": "ses_p"}, detected, groups)
        self.assertEqual(result["owner"], {"ses_c": "p1"})
        self.assertEqual(result["children"]["ses_p"], ["ses_c"])
        self.assertNotIn("ses_old", result["children"])
        self.assertFalse(result["offline"])

    def test_explicit_parent_offline_does_not_fall_back(self):
        groups = group(pane("old", "ses_old", "codex"), pane("c1", "ses_c"))
        result = mp.merge({"ses_c": "ses_gone"}, {"ses_c": "ses_old"}, groups)
        self.assertEqual(result["owner"], {})
        self.assertEqual(result["children"], {})
        self.assertEqual(result["offline"], {"ses_c": "ses_gone"})

    def test_detected_kept_when_no_explicit_row(self):
        groups = group(pane("p1", "ses_p"), pane("c1", "ses_c", "codex"))
        result = mp.merge({}, {"ses_c": "ses_p"}, groups)
        self.assertEqual(result["owner"], {"ses_c": "p1"})

    def test_cycle_across_sources_drops_detected_edge(self):
        groups = group(pane("a", "ses_a"), pane("b", "ses_b"))
        # explicit a->b, detected b->a
        result = mp.merge({"ses_a": "ses_b"}, {"ses_b": "ses_a"}, groups)
        self.assertEqual(result["owner"], {"ses_a": "b"})
        self.assertEqual(result["children"].get("ses_b"), ["ses_a"])

    def test_self_loop_dropped(self):
        groups = group(pane("a", "ses_a"))
        self.assertEqual(mp.merge({}, {"ses_a": "ses_a"}, groups)["owner"], {})

    def test_child_missing_from_groups_is_ignored(self):
        groups = group(pane("p1", "ses_p"))
        self.assertEqual(mp.merge({"ses_missing": "ses_p"}, {}, groups)["owner"], {})

    def test_hub_follows_root_regardless_of_order(self):
        groups = group(pane("root", "ses_root", hub="personal"),
                       pane("mid", "ses_mid"), pane("leaf", "ses_leaf"))
        explicit = {"ses_leaf": "ses_mid", "ses_mid": "ses_root"}
        for _ in range(3):
            self.assertEqual(mp.root_hubs(explicit, groups), {
                "ses_leaf": "personal", "ses_mid": "personal"})
        reverse = {"ses_mid": "ses_root", "ses_leaf": "ses_mid"}
        self.assertEqual(mp.root_hubs(reverse, groups)["ses_leaf"], "personal")


    def test_explicit_survives_against_detected_cycle(self):
        groups = group(pane("a", "ses_a"), pane("b", "ses_b"))
        result = mp.merge({"ses_b": "ses_a"}, {"ses_a": "ses_b"}, groups)
        self.assertEqual(result["owner"], {"ses_b": "a"})
        self.assertNotIn("ses_a", result["owner"])

    def test_children_constructed_once_per_parent(self):
        groups = group(pane("p", "ses_p"), pane("c1", "ses_c1"), pane("c2", "ses_c2"), pane("c3", "ses_c3"))
        calls = []
        real = mp._children_of
        def spy(final, present):
            calls.append(1); return real(final, present)
        with unittest.mock.patch.object(mp, "_children_of", spy):
            result = mp.merge({"ses_c1": "ses_p", "ses_c2": "ses_p", "ses_c3": "ses_p"}, {}, groups)
        self.assertEqual(len(result["children"]["ses_p"]), 3)
        self.assertLessEqual(len(calls), 1)

    def test_link_is_idempotent_on_reentry(self):
        groups = group(pane("p", "ses_p", "codex"), pane("c", "ses_c"))
        with unittest.mock.patch.object(mp, "load", return_value={"ses_c": "ses_p"}):
            mp.link(lambda panes, groups: set(), [], groups)
            mp.link(lambda panes, groups: set(), [], groups)
        rows = {p["id"]: p for _, ps in groups for p in ps}
        self.assertEqual([c["id"] for c in rows["p"]["subs"]], ["c"])

    def test_duplicate_sid_warns_and_skips(self):
        # 同 sid 两 pane 无法确定父，整轮不挂；_apply 返回 groups，这里用 merge 断言判定。
        groups = [("w1", [pane("p1", "ses_p"), pane("p2", "ses_p"), pane("c", "ses_c")])]
        result = mp.merge({"ses_c": "ses_p"}, {}, groups)
        self.assertEqual(result["owner"], {})
        self.assertTrue(result["ambiguous"])

    def test_offline_explicit_strips_old_detected_card(self):
        groups = group(pane("old", "ses_old", "codex"), pane("c", "ses_c"))
        with unittest.mock.patch.object(mp, "load", return_value={"ses_c": "ses_gone"}):
            mp._apply(groups, {"ses_c": "ses_old"})
        rows = {p["id"]: p for _, ps in groups for p in ps}
        self.assertIsNone(rows["c"].get("owner"))
        self.assertFalse(rows.get("old", {}).get("subs"))
        self.assertEqual(rows["c"].get("parent_offline"), "ses_gone")

    def test_link_writes_owner_and_children(self):
        groups = group(pane("p1", "ses_p", "codex"), pane("c1", "ses_c"))
        with unittest.mock.patch.object(mp, "load", return_value={"ses_c": "ses_p"}):
            mp.link(lambda panes, groups: set(), [], groups)
        rows = {p["id"]: p for _, ps in groups for p in ps}
        self.assertEqual(rows["c1"]["owner"], "p1")
        self.assertEqual([c["id"] for c in rows["p1"]["subs"]], ["c1"])


if __name__ == "__main__":
    unittest.main()
