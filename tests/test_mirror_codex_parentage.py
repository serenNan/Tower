"""Codex 归属必须有真实父级或成功派活证据，不能用相邻 pane 猜。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.runtimes.mirror_codex as cx


def pane(n, agent="claude", **kw):
    return dict(pane_id=f"w1:p{n}", workspace_id="w1", tab_id="w1:t1", agent=agent,
                agent_session={"value": f"sid-{n}"}, label=f"任务{n}", agent_status="idle", **kw)


def record(role, content, **kw):
    return dict(type=role, message=dict(role=role, content=content), **kw)


def launch(command="herdr agent start helper --kind codex --pane w1:p2", error=False, sid="sid-2"):
    result = dict(id="cli:agent:start", result=dict(type="agent_started", agent=dict(
        agent="codex", name="helper", pane_id="w1:p2", agent_session=dict(value=sid))))
    return [record("assistant", [dict(type="tool_use", id="t1", name="Bash", input=dict(command=command))]),
            record("user", [dict(type="tool_result", tool_use_id="t1", is_error=error,
                                  content=json.dumps(result))])]


class TestCodexParentage(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "parent.jsonl"
        self.path.write_text("")
        self.enterContext(mock.patch.object(cx, "transcript_path", side_effect=lambda p: str(self.path) if p.get("agent") == "claude" else None))

    def attach(self, panes, records=()):
        self.path.write_text("\n".join(json.dumps(r) for r in records))
        cx._ATTACH_CACHE.clear()  # fixture 主动换稿，避开生产的 2.5 秒归属快照。
        groups = [("测试", [dict(id=p["pane_id"], sid=p["agent_session"]["value"], agent=p["agent"],
                                   name=p["label"], status="空闲") for p in panes if p.get("agent_session")])]
        return cx.attach(panes, groups), {p["id"]: p for _, ps in groups for p in ps}

    def test_same_tab_and_cwd_do_not_prove_parentage(self):
        ids, rows = self.attach([pane("1", cwd="/repo"), pane("2", "codex", cwd="/repo")])
        self.assertEqual(ids, set())
        self.assertNotIn("owner", rows["w1:p2"])
        self.assertNotIn("codex", rows["w1:p1"])

    def test_explicit_native_parent_maps_session_not_proximity(self):
        ids, rows = self.attach([pane("1", "codex"), pane("2", "codex", parent_thread_id="sid-1"), pane("3")])
        self.assertEqual(ids, {"w1:p2"})
        self.assertEqual(rows["w1:p1"]["codex"][0]["sid"], "sid-2")
        self.assertNotIn("codex", rows["w1:p3"])  # 只有真实 native parent；不猜同 tab Claude。

    def test_missing_or_self_parent_stays_visible(self):
        ids, _ = self.attach([pane("1", "codex", parent_thread_id="missing"), pane("2", "codex", parent_thread_id="sid-2")])
        self.assertEqual(ids, set())

    def test_native_subagent_without_loaded_parent_never_becomes_independent(self):
        for source in ({"subAgent": {"thread_spawn": {"parent_thread_id": "missing"}}},
                       {"subagent": "review"}, "subAgent"):
            ids, rows = self.attach([pane("2", "codex", source="desktop", thread_source=source)])
            self.assertEqual(ids, {"w1:p2"})
            self.assertNotIn("codex", rows["w1:p2"])

    def test_native_parent_not_loaded_or_has_no_transcript_is_still_assistance(self):
        parent = pane("1", "codex")
        parent.pop("agent_session")
        ids, _ = self.attach([parent, pane("2", "codex", source="desktop", parent_thread_id="sid-1")])
        self.assertEqual(ids, {"w1:p2"})

    def test_desktop_child_preserves_normalized_fields(self):
        panes = [pane("1", "codex"), pane("2", "codex", parent_thread_id="sid-1")]
        rows = [dict(id="w1:p1", sid="sid-1", agent="codex", name="父线程", status="在跑"),
                dict(id="w1:p2", sid="sid-2", agent="codex", name="调查线程", status="在跑",
                     transcript="/safe/rollout.jsonl", readonly=True, source="desktop")]
        ids = cx.attach(panes, [("Codex", rows)])
        child = rows[0]["codex"][0]
        self.assertEqual(ids, {"w1:p2"})
        self.assertEqual((child["name"], child["status"], child["transcript"]), ("调查线程", "在跑", "/safe/rollout.jsonl"))
        self.assertTrue(child["readonly"])

    def test_same_tab_single_claude_without_proof_stays_independent(self):
        _, rows = self.attach([pane("1"), pane("2", "codex")])
        self.assertNotIn("owner", rows["w1:p2"])
        self.assertNotIn("codex", rows["w1:p1"])

    def test_same_tab_zero_or_many_claude_sets_no_owner(self):
        _, rows = self.attach([pane("2", "codex")])
        self.assertNotIn("owner", rows["w1:p2"])
        _, rows = self.attach([pane("1"), pane("3"), pane("2", "codex")])
        self.assertNotIn("owner", rows["w1:p2"])
        other = pane("1")
        other["tab_id"] = "w1:t9"
        _, rows = self.attach([other, pane("2", "codex")])
        self.assertNotIn("owner", rows["w1:p2"])

    def test_evidence_beats_same_tab_fallback(self):
        self.enterContext(mock.patch.object(cx, "transcript_path", side_effect=lambda p: str(self.path) if p["id"] == "w1:p1" else None))
        _, rows = self.attach([pane("1"), pane("3"), pane("2", "codex")], launch())
        self.assertEqual(rows["w1:p2"]["owner"], "w1:p1")

    def test_successful_launch_requires_matching_session(self):
        ids, rows = self.attach([pane("1"), pane("2", "codex")], launch())
        self.assertEqual(ids, set())  # 独立 pane 左栏照常列
        self.assertEqual(rows["w1:p2"]["owner"], "w1:p1")
        self.assertEqual(rows["w1:p1"]["codex"][0]["name"], "任务2")
        ids, rows = self.attach([pane("1"), pane("3"), pane("2", "codex")], launch(sid="previous-session"))
        self.assertNotIn("owner", rows["w1:p2"])

    def test_real_launch_pipeline_and_title_session(self):
        rows = launch('cd /repo; herdr agent start "helper" --kind=codex --pane "w1:p2" 2>&1 | tail -3')
        result = json.loads(rows[1]["message"]["content"][0]["content"])
        agent = result["result"]["agent"]
        agent.pop("agent_session")
        agent["terminal_title_stripped"] = "repo | branch | sid-2"
        rows[1]["message"]["content"][0]["content"] = json.dumps(result)
        ids, rows = self.attach([pane("1"), pane("2", "codex")], rows)
        self.assertEqual(ids, set())
        self.assertEqual(rows["w1:p2"]["owner"], "w1:p1")

    def test_failed_tool_and_error_json_do_not_attach(self):
        for records in [launch(error=True), launch()]:
            if not records[1]["message"]["content"][0]["is_error"]:
                records[1]["message"]["content"][0]["content"] = json.dumps(dict(error=dict(code="agent_pane_busy")))
            ids, _ = self.attach([pane("1"), pane("2", "codex")], records)
            self.assertEqual(ids, set())

    def test_user_quotes_or_echo_are_not_execution(self):
        for records in [[record("user", "herdr agent start helper --kind codex --pane w1:p2")],
                        launch('echo "herdr agent start helper --kind codex --pane w1:p2"'),
                        launch("cat <<'EOF'\nherdr agent start helper --kind codex --pane w1:p2\nEOF")]:
            ids, _ = self.attach([pane("1"), pane("2", "codex")], records)
            self.assertEqual(ids, set())

    def test_sidechain_and_unmatched_result_do_not_prove_parentage(self):
        sidechain, unmatched = launch(), launch()
        sidechain[0]["isSidechain"] = True
        unmatched[1]["message"]["content"][0]["tool_use_id"] = "other"
        for records in [sidechain, unmatched]:
            ids, _ = self.attach([pane("1"), pane("2", "codex")], records)
            self.assertEqual(ids, set())

    def test_repeated_attach_replaces_instead_of_duplicating_children(self):
        panes = [pane("1"), pane("2", "codex", parent_thread_id="sid-1")]
        ids, rows = self.attach(panes)
        cx.attach(panes, [("测试", list(rows.values()))])
        self.assertEqual(ids, {"w1:p2"})
        self.assertEqual(len(rows["w1:p1"]["codex"]), 1)


class TestForkReply(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "child.jsonl"
        self.child = dict(id="codex:child", sid="child", agent="codex", source="desktop",
                          parent_thread_id="parent", name="子任务", status="在跑")
        self.enterContext(mock.patch.object(cx, "transcript_path", return_value=str(self.path)))

    def rows(self, child_final=False, boundary=3):
        # 真实 fork 会把继承历史的 timestamp 重写到创建之后，不能依赖时间过滤。
        def message(ordinal, text, phase):
            return dict(type="response_item", ordinal=ordinal, timestamp="2026-10-25T03:37:00.442Z",
                        payload=dict(type="message", role="assistant", phase=phase,
                                     content=[dict(type="output_text", text=text)]))
        return [dict(type="session_meta", ordinal=0, payload=dict(parent_thread_id="parent", subagent_history_start_ordinal=boundary)),
                message(1, "父线程的 WebRTC 答复", "final"),
                dict(type="event_msg", ordinal=2, payload=dict(type="task_complete", last_agent_message="父线程的 WebRTC 答复")),
                message(3, "正在调查", "commentary"),
                message(4, "子任务自己的结果", "final" if child_final else "commentary")]

    def write(self, rows):
        self.path.write_text("\n".join(json.dumps(r) for r in rows))

    def test_inherited_final_is_hidden_until_child_produces_own_final(self):
        self.write(self.rows())
        self.assertEqual(cx.details(self.child)["reply"], "")
        self.write(self.rows(child_final=True))
        self.assertEqual(cx.details(self.child)["reply"], "子任务自己的结果")

    def test_partial_tail_uses_record_ordinal_and_unknown_boundary_is_closed(self):
        rows = self.rows()
        self.write(rows)
        with mock.patch.object(cx, "_tail_lines", return_value=([json.dumps(r) for r in rows[1:]], False)):
            self.assertEqual(cx.details(self.child)["reply"], "")
        rows = self.rows(child_final=True)
        self.write(rows)
        with mock.patch.object(cx, "_tail_lines", return_value=([json.dumps(r) for r in rows[1:]], False)):
            self.assertEqual(cx.details(self.child)["reply"], "子任务自己的结果")
        rows = self.rows(child_final=True, boundary=None)
        self.write(rows)
        self.assertEqual(cx.details(self.child)["reply"], "")

    def test_whole_file_without_ordinal_uses_physical_record_boundary(self):
        rows = self.rows(child_final=True)
        for r in rows:
            r.pop("ordinal", None)
        self.write(rows)
        self.assertEqual(cx.details(self.child)["reply"], "子任务自己的结果")


if __name__ == "__main__":
    unittest.main()
