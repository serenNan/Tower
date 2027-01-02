"""mirror_pane_graph：SID 显式 > pane 显式 > 严格证明的最终父子图，与 hub 继承。records 用 {}，不碰全局失效锁存。"""
import unittest

from tower_plugins.messages import pane_graph as g


def pane(pid, sid=None, **extra):
    return {"id": pid, "sid": sid, "agent": "claude", "name": pid, "status": "idle", **extra}


def run(panes, explicit=None, detected=None):
    groups = [("tab", panes)]
    g.apply(groups, explicit or {}, {}, "test-path", detected)
    return {p["id"]: p for p in panes}


class AddTest(unittest.TestCase):
    def test_rejects_cycle_and_deep_chain(self):
        edges = {}
        self.assertTrue(g._add(edges, "c", "p"))
        self.assertTrue(g._add(edges, "p", "gp"))
        self.assertFalse(g._add(edges, "gp", "c"))
        self.assertNotIn("gp", edges)
        deep = {f"n{i}": f"n{i + 1}" for i in range(100)}
        self.assertFalse(g._add(deep, "x", "n0"))


class ApplyTest(unittest.TestCase):
    def test_sid_edge_sets_owner_parent_and_subs(self):
        rows = run([pane("p1", "P"), pane("c1", "C")], explicit={"C": "P"})
        self.assertEqual((rows["c1"]["owner"], rows["c1"]["parent"], rows["c1"]["parent_source"]),
                         ("p1", "p1", "sid"))
        self.assertEqual([s["id"] for s in rows["p1"]["subs"]], ["c1"])
        self.assertNotIn("owner", rows["p1"])

    def test_offline_parent_blocks_child_and_flags_parent_offline(self):
        rows = run([pane("c1", "C")], explicit={"C": "GONE"})
        self.assertNotIn("owner", rows["c1"])
        self.assertEqual(rows["c1"]["parent_invalid"], "登记的父会话离线或身份歧义")
        self.assertEqual(rows["c1"]["parent_offline"], "GONE")

    def test_duplicate_sid_is_ambiguous_and_blocks_sid_edges(self):
        rows = run([pane("p1", "P"), pane("p2", "P"), pane("c1", "C")], explicit={"C": "P"})
        self.assertNotIn("owner", rows["c1"])
        self.assertIn("parent_invalid", rows["c1"])

    def test_unrelated_pane_and_sid_edges_survive_duplicate_sid_elsewhere(self):
        import json
        from tower_plugins.messages import pane_parent as mirror_pane_parent
        self.addCleanup(mirror_pane_parent.clear_cache)
        panes = [
            pane("dup1", "DUP"), pane("dup2", "DUP"),
            pane("lead", "L", agent="agy", terminal_id="term-lead", workspace_id="w3J", tab_id="t1"),
            pane("kid", "K", agent="pi", terminal_id="term-kid", workspace_id="w3J", tab_id="t1"),
            pane("s_lead", "SL"), pane("s_kid", "SK"),
        ]
        records = {
            "kid": {
                "child_pane": "kid",
                "parent_session": "L",
                "child_anchor": json.dumps({"pane": "kid", "terminal_id": "term-kid", "runtime": "pi",
                                            "workspace_id": "w3J", "tab_id": "t1", "session_id": "K"}),
                "parent_anchor": json.dumps({"pane": "lead", "terminal_id": "term-lead", "runtime": "agy",
                                             "workspace_id": "w3J", "tab_id": "t1", "session_id": "L"}),
                "updated_at": "2026-11-21T12:00:00+00:00",
                "invalid_reason": "",
            }
        }
        groups = [("tab", panes)]
        g.apply(groups, {"SK": "SL"}, records, "test-dup-isolation")
        rows = {p["id"]: p for p in panes}
        self.assertEqual((rows["kid"]["owner"], rows["kid"]["parent_source"]), ("lead", "pane"))
        self.assertEqual([s["id"] for s in rows["lead"]["subs"]], ["kid"])
        self.assertEqual((rows["s_kid"]["owner"], rows["s_kid"]["parent_source"]), ("s_lead", "sid"))

    def test_duplicate_sid_child_and_proof_edges_isolated(self):
        panes = [
            pane("dup1", "DUP"), pane("dup2", "DUP"),
            pane("d_child", "DC", owner="dup1"),
            pane("p_lead", "PL"), pane("p_kid", "PK", owner="p_lead"),
        ]
        rows = run(panes, explicit={"DUP": "GONE"})
        for pid in ("dup1", "dup2"):
            self.assertIn("parent_invalid", rows[pid])
            self.assertNotIn("parent_offline", rows[pid])
            self.assertNotIn("owner", rows[pid])
        self.assertNotIn("owner", rows["d_child"])
        self.assertEqual((rows["p_kid"]["owner"], rows["p_kid"]["parent_source"]), ("p_lead", "proof"))

    def test_sid_cycle_second_edge_dropped(self):
        rows = run([pane("a", "A"), pane("b", "B")], explicit={"A": "B", "B": "A"})
        owners = [p.get("owner") for p in rows.values()]
        self.assertEqual(sorted(o for o in owners if o), ["a"] if rows["b"].get("owner") == "a" else ["b"])

    def test_detected_proof_owner_does_not_set_parent(self):
        rows = run([pane("p1", "P"), pane("c1", "C", owner="p1")])
        self.assertEqual((rows["c1"]["owner"], rows["c1"]["parent_source"]), ("p1", "proof"))
        self.assertNotIn("parent", rows["c1"])

    def test_detected_from_codex_cards_and_cards_pruned_when_unowned(self):
        parent = pane("p1", "P", codex=[{"id": "c1"}, {"id": "c2"}])
        rows = run([parent, pane("c1", "C"), pane("c2", "D")], explicit={"D": "X"})  # c2 的显式父离线
        self.assertEqual(rows["c1"]["owner"], "p1")
        self.assertEqual([c["id"] for c in rows["p1"]["codex"]], ["c1"])

    def test_explicit_beats_detected_owner(self):
        rows = run([pane("p1", "P"), pane("q1", "Q"), pane("c1", "C", owner="q1")], explicit={"C": "P"})
        self.assertEqual((rows["c1"]["owner"], rows["c1"]["parent_source"]), ("p1", "sid"))

    def test_stale_derived_marks_cleared_on_reapply(self):
        # owner 同时是输入（上游探测到的归属），所以只清派生字段：parent/subs/parent_*。
        panes = [pane("p1", "P", subs=[{"id": "old"}]), pane("c1", "C", parent="p1", parent_invalid="旧",
                                                          parent_offline="X", parent_source="sid")]
        rows = run(panes)
        self.assertNotIn("subs", rows["p1"])
        for key in ("parent", "parent_invalid", "parent_offline", "parent_source"):
            self.assertNotIn(key, rows["c1"])


class InheritHubsTest(unittest.TestCase):
    def test_child_inherits_hub_down_the_chain(self):
        panes = [pane("p", "P", hub="work"), pane("c", "C", owner="p"), pane("gc", "G", owner="c")]
        groups = [("t", panes)]
        g.inherit_hubs(groups)
        self.assertEqual([p.get("hub") for p in panes], ["work", "work", "work"])

    def test_own_hub_kept_and_cycle_safe(self):
        panes = [pane("a", "A", owner="b", hub=None), pane("b", "B", owner="a", hub=None),
                 pane("x", "X", hub="personal", owner="a")]
        g.inherit_hubs([("t", panes)])
        self.assertEqual(panes[2]["hub"], "personal")
        self.assertNotIn("hub", {k: v for k, v in panes[0].items() if v})  # 成环且都没 hub：不凭空编

    def test_hub_copied_onto_sub_cards(self):
        parent = pane("p", "P", hub="work", subs=[{"id": "c"}])
        child = pane("c", "C", owner="p")
        g.inherit_hubs([("t", [parent, child])])
        self.assertEqual(parent["subs"][0]["hub"], "work")


if __name__ == "__main__":
    unittest.main()
