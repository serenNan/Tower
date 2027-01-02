"""agent_pane_parent_store 的纯校验函数：锚点、失效判定、环检测、权限链。（事务写入契约见 test_agent_pane_parents）"""
import json
import sqlite3
import unittest

from tower_plugins.messages import pane_parent_store as st


def peer(pane, sid=None, tab="t"):
    return {"pane": pane, "terminal_id": "term-" + pane, "runtime": "codex",
            "workspace_id": "w", "tab_id": tab, "session_id": sid}


def row(child, parent, caller="x", parent_sid="P", invalid=""):
    return {"child_pane": child, "parent_session": parent_sid, "registered_by": caller,
            "child_anchor": json.dumps(st.anchor(child)), "parent_anchor": json.dumps(st.anchor(parent)),
            "invalid_reason": invalid}


class AnchorTest(unittest.TestCase):
    def test_anchor_requires_lifecycle_fields_but_not_session(self):
        self.assertEqual(st.anchor(peer("p"))["session_id"], None)
        for missing in ("pane", "terminal_id", "runtime", "workspace_id", "tab_id"):
            bad = peer("p")
            bad[missing] = ""
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                st.anchor(bad)
        with self.assertRaises(ValueError):
            st.anchor(None)


class InvalidReasonTest(unittest.TestCase):
    def setUp(self):
        self.c, self.p = peer("c"), peer("p", "P")
        self.peers = {"c": self.c, "p": self.p}
        self.row = row(self.c, self.p)

    def test_valid_row_has_no_reason(self):
        self.assertEqual(st.invalid_reason(self.row, self.peers), "")

    def test_stored_reason_wins(self):
        self.assertEqual(st.invalid_reason({**self.row, "invalid_reason": "旧"}, self.peers), "旧")

    def test_exited_end(self):
        self.assertEqual(st.invalid_reason(self.row, {"c": self.c}), "登记的一端已退出")

    def test_anchor_change_and_pending_sid_tolerated_only_for_child(self):
        moved = {**self.peers, "p": peer("p", "P", tab="other")}
        self.assertEqual(st.invalid_reason(self.row, moved), "登记的生命周期锚点已变化")
        child_gets_sid = {**self.peers, "c": {**self.c, "session_id": "late"}}
        self.assertEqual(st.invalid_reason(self.row, child_gets_sid), "")  # 启动中的子项后来出现 SID 不算变化
        parent_sid_changed = {**self.peers, "p": peer("p", "P2")}
        self.assertEqual(st.invalid_reason(self.row, parent_sid_changed), "登记的生命周期锚点已变化")

    def test_unreadable_anchor(self):
        self.assertEqual(st.invalid_reason({**self.row, "child_anchor": "{"}, self.peers), "登记锚点不可读")
        self.assertEqual(st.invalid_reason({"invalid_reason": ""}, self.peers), "登记锚点不可读")


class CycleTest(unittest.TestCase):
    def test_check_cycle(self):
        st.check_cycle({"b": "a"}, "c", "b")  # c -> b -> a：无环
        with self.assertRaises(ValueError):
            st.check_cycle({"b": "a", "a": "c"}, "c", "b")
        with self.assertRaises(ValueError):
            st.check_cycle({}, "x", "x")

    def test_overlong_chain_rejected(self):
        edges = {f"n{i}": f"n{i + 1}" for i in range(100)}
        with self.assertRaises(ValueError):
            st.check_cycle(edges, "root", "n0")


class GraphTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE agent_pane_parents(child_pane TEXT, parent_session TEXT, child_anchor TEXT,
            parent_anchor TEXT, registered_by TEXT, updated_at TEXT, invalid_reason TEXT)""")
        self.db.execute("CREATE TABLE agent_parents(child_session TEXT, parent_session TEXT)")
        self.addCleanup(self.db.close)
        self.a, self.b, self.c = peer("a", "A"), peer("b", "B"), peer("c", "C")
        self.peers = {p["pane"]: p for p in (self.a, self.b, self.c)}

    def put(self, child, parent, caller="x", parent_sid="P", invalid=""):
        r = row(child, parent, caller, parent_sid, invalid)
        self.db.execute("INSERT INTO agent_pane_parents(child_pane,parent_session,child_anchor,parent_anchor,"
                        "registered_by,updated_at,invalid_reason) VALUES(?,?,?,?,?,?,?)",
                        (r["child_pane"]["pane"], parent_sid, r["child_anchor"], r["parent_anchor"], caller, "t", invalid))

    def test_graph_merges_sid_edges_then_valid_pane_edges_skipping_invalid(self):
        self.db.execute("INSERT INTO agent_parents VALUES('A','B')")  # SID 边：a -> b
        self.db.execute("INSERT INTO agent_parents VALUES('A','GONE')")  # 对端不在线：忽略
        self.put(self.c, self.b, parent_sid="B")  # pane 边：c -> b
        self.put(self.a, self.c, parent_sid="C", invalid="失效")  # 已失效：不进图
        self.assertEqual(st.graph(self.db, self.peers), {"a": "b", "c": "b"})

    def test_sid_edge_takes_precedence_over_pane_edge_for_same_child(self):
        self.db.execute("INSERT INTO agent_parents VALUES('A','B')")
        self.put(self.a, self.c, parent_sid="C")
        self.assertEqual(st.graph(self.db, self.peers)["a"], "b")

    def test_authorized_walks_ancestors(self):
        self.db.execute("INSERT INTO agent_parents VALUES('B','C')")  # b 的父是 c
        # 调用方 A 是否有权代表父 B 操作：A 须是 B 或 B 的祖先；A 不是 -> False
        self.assertFalse(st.authorized(self.db, "A", "B", self.peers))
        self.assertTrue(st.authorized(self.db, "B", "B", self.peers))  # 自己就是父
        self.assertTrue(st.authorized(self.db, "z", "B", self.peers, registrar="z"))  # 登记人
        self.assertTrue(st.authorized(self.db, "C", "B", self.peers))  # C 是 B 的祖先
        self.assertFalse(st.authorized(self.db, "C", "UNKNOWN", self.peers))

    def test_check_sid_edge_detects_cycle_only_when_both_present(self):
        self.db.execute("INSERT INTO agent_parents VALUES('B','A')")  # b -> a
        live = list(self.peers.values())
        with self.assertRaises(ValueError):
            st.check_sid_edge(self.db, "A", "B", live)  # 再加 a -> b 就成环
        st.check_sid_edge(self.db, "A", "OFFLINE", live)  # 一端不在线：不检查


if __name__ == "__main__":
    unittest.main()
