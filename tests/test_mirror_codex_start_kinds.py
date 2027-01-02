"""谁真实执行 herdr agent start 谁是父：claude/codex/opencode 任意组合；只认 start、不认 prompt、台账线不挂、环不挂。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.runtimes.mirror_codex as cx
import tower_app.features.sessions.runtimes.mirror_codex_proofs as proofs
import tower_plugins.ai_opencode.proofs as oc_proofs
from tests import mirror_start_kinds_fixture as fx

KINDS = ("claude", "codex", "opencode")


def pane(n, agent, sid=True, **kw):
    p = dict(pane_id=f"w1:p{n}", workspace_id="w1", tab_id="w1:t1", agent=agent, label=f"任务{n}", agent_status="idle", **kw)
    if sid:
        p["agent_session"] = {"value": f"ses_{n}" if agent == "opencode" else f"sid-{n}"}
    return p


class StartKindsBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ledger = self.tmp / "tasks.json"
        self.ledger.write_text(json.dumps(dict(tasks=[])))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": str(self.ledger), "TOWER_OPENCODE_DATA": str(self.tmp / "oc")}))
        (self.tmp / "oc").mkdir()
        self.db = fx.opencode_db(self.tmp / "oc" / "opencode.db")
        self.addCleanup(self.db.close)
        self.paths = {}
        self.enterContext(mock.patch.object(cx, "transcript_path", side_effect=lambda p: self.paths.get(p["id"])))
        self.enterContext(mock.patch.object(oc_proofs, "TTL", 0))
        proofs._CACHE.clear()
        oc_proofs._CACHE.clear()
        cx._ATTACH_CACHE.clear()

    def record(self, parent, command, out, **kw):
        """把一次命令写进 parent 的会话记录（按 parent 的 agent 类型选格式）。"""
        kind, pid = parent["agent"], parent["pane_id"]
        if kind == "claude":
            self.paths[pid] = self.tmp / f"{pid}.jsonl"
            fx.write_jsonl(self.paths[pid], fx.claude_rows(command, out))
        elif kind == "codex":
            self.paths[pid] = self.tmp / f"{pid}.jsonl"
            fx.write_jsonl(self.paths[pid], fx.codex_rows(command, out, **kw))
        else:
            sid = parent["agent_session"]["value"]
            self.paths[pid] = "opencode:" + sid
            fx.add_part(self.db, f"prt_{pid}", sid, command, out, **kw)

    def attach(self, *panes):
        cx._ATTACH_CACHE.clear()
        oc_proofs._CACHE.clear()  # 换稿后主动清掉，避开生产的 2.5 秒快照
        groups = [("测试", [dict(id=p["pane_id"], sid=(p.get("agent_session") or {}).get("value"), agent=p["agent"],
                                   name=p["label"], status="空闲") for p in panes])]
        cx.attach(list(panes), groups)
        return {p["id"]: p for _, ps in groups for p in ps}

    def start(self, parent, child, sid=None, **kw):
        name = f"helper-{child['pane_id'][-1]}"
        cmd = fx.BASH.format(name=name, kind=child["agent"], pane=child["pane_id"])
        self.record(parent, cmd, fx.response(name, child["agent"], child["pane_id"], sid), **kw)


class TestStartMatrix(StartKindsBase):
    def test_every_parent_kind_can_own_every_child_kind(self):
        for pk in KINDS:
            for ck in KINDS:
                with self.subTest(parent=pk, child=ck):
                    parent, child = pane(1, pk), pane(2, ck)
                    self.start(parent, child, sid=child["agent_session"]["value"])
                    rows = self.attach(parent, child)
                    self.assertEqual(rows["w1:p2"]["owner"], "w1:p1")
                    card = rows["w1:p1"]["codex"][0]
                    self.assertEqual((card["id"], card["agent"]), ("w1:p2", ck))

    def test_sidless_child_attaches_by_pane_id_and_agent(self):
        for pk, ck in (("claude", "codex"), ("codex", "claude"), ("codex", "opencode"), ("claude", "opencode")):
            with self.subTest(parent=pk, child=ck):
                parent, child = pane(1, pk), pane(2, ck, sid=False)
                self.start(parent, child)  # 启动响应没有 sid
                rows = self.attach(parent, child)
                self.assertEqual(rows["w1:p2"]["owner"], "w1:p1")

    def test_same_pane_id_with_other_agent_kind_does_not_attach(self):
        parent = pane(1, "claude")
        self.start(parent, pane(2, "codex"))
        rows = self.attach(parent, pane(2, "opencode", sid=False))
        self.assertNotIn("owner", rows["w1:p2"])
        rows = self.attach(parent, pane(2, "claude", sid=False))
        self.assertNotIn("owner", rows["w1:p2"])

    def test_recorded_session_mismatch_still_rejects(self):
        parent, child = pane(1, "codex"), pane(2, "claude")
        self.start(parent, child, sid="sid-old")
        self.assertNotIn("owner", self.attach(parent, child)["w1:p2"])


class TestStartOnly(StartKindsBase):
    def test_prompt_is_not_a_start(self):
        for pk in KINDS:
            with self.subTest(parent=pk):
                parent, child = pane(1, pk), pane(2, "codex")
                out = fx.response("helper-2", "codex", "w1:p2", "sid-2", kind_type="agent_prompt_sent")
                self.record(parent, 'herdr agent prompt helper-2 "继续干活"', out)
                self.assertNotIn("owner", self.attach(parent, child)["w1:p2"])

    def test_quoted_example_or_heredoc_is_not_execution(self):
        out = fx.response("helper-2", "claude", "w1:p2", "sid-2")
        for command in ('echo "herdr agent start helper-2 --kind claude --pane w1:p2"',
                        "cat <<'EOF'\nherdr agent start helper-2 --kind claude --pane w1:p2\nEOF"):
            for pk in KINDS:
                with self.subTest(parent=pk, command=command[:20]):
                    parent, child = pane(1, pk), pane(2, "claude")
                    self.record(parent, command, out)
                    self.assertNotIn("owner", self.attach(parent, child)["w1:p2"])

    def test_failed_command_does_not_prove(self):
        parent, child = pane(1, "codex"), pane(2, "claude")
        self.start(parent, child, sid="sid-2", exit_code=1)
        self.assertNotIn("owner", self.attach(parent, child)["w1:p2"])


class TestLedgerAndCycles(StartKindsBase):
    def test_ledger_line_stays_top_level(self):
        parent, child = pane(1, "claude"), pane(2, "codex")
        self.start(parent, child, sid="sid-2")
        self.ledger.write_text(json.dumps(dict(tasks=[dict(id=7, pane="w1:p2", state="open")])))
        self.assertNotIn("owner", self.attach(parent, child)["w1:p2"])
        self.ledger.write_text(json.dumps(dict(tasks=[dict(id=7, pane="w1:p2", state="closed")])))
        self.assertEqual(self.attach(parent, child)["w1:p2"]["owner"], "w1:p1")

    def test_mutual_start_is_not_attached(self):
        a, b = pane(1, "claude"), pane(2, "codex")
        self.start(a, b, sid="sid-2")
        self.start(b, a, sid="sid-1")
        rows = self.attach(a, b)
        self.assertNotIn("owner", rows["w1:p1"])
        self.assertNotIn("owner", rows["w1:p2"])

    def test_three_cycle_is_not_attached(self):
        a, b, c = pane(1, "claude"), pane(2, "codex"), pane(3, "opencode")
        self.start(a, b, sid="sid-2")
        self.start(b, c, sid="ses_3")
        self.start(c, a, sid="sid-1")
        rows = self.attach(a, b, c)
        self.assertEqual([k for k in rows if "owner" in rows[k]], [])

    def test_self_start_does_not_attach(self):
        a = pane(1, "claude")
        self.start(a, a, sid="sid-1")
        self.assertNotIn("owner", self.attach(a)["w1:p1"])


class TestNames(unittest.TestCase):
    def test_kinds_and_option_boundaries(self):
        n = cx._names
        self.assertEqual(n("herdr agent start a --kind claude --pane p"), {"a"})
        self.assertEqual(n("herdr agent start b --kind=opencode -- -m x"), {"b"})
        self.assertEqual(n("herdr agent start c --kind codex; herdr agent start d --kind opencode"), {"c", "d"})
        self.assertEqual(n("herdr agent start e --kind cursor"), set())
        self.assertEqual(n("herdr agent start f -- --kind codex"), set())  # -- 之后是传给 agent 的参数
        self.assertEqual(n("herdr agent prompt g --kind codex"), set())


if __name__ == "__main__":
    unittest.main()
