"""codex rollout / opencode.db 两类派活证据读取器：只认完成的真命令、增量、读不到不抛错。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.runtimes.mirror_codex as cx
import tower_app.features.sessions.runtimes.mirror_codex_proofs as proofs
import tower_plugins.ai_codex.proofs as codex_proofs
import tower_plugins.ai_opencode.proofs as oc_proofs
from tests import mirror_start_kinds_fixture as fx

CMD = "herdr agent start helper --kind claude --pane w1:p2"
OUT = fx.response("helper", "claude", "w1:p2")


class TestCodexRollout(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "rollout.jsonl"
        proofs._CACHE.clear()

    def read(self):
        return codex_proofs.read(str(self.path), cx._start_names, cx.TAIL_MAX)

    def test_reads_plain_and_double_encoded_output(self):
        for doubled in (False, True):
            with self.subTest(doubled=doubled):
                proofs._CACHE.clear()
                fx.write_jsonl(self.path, fx.codex_rows(CMD, OUT, doubled=doubled))
                self.assertEqual([a["pane_id"] for a in self.read()], ["w1:p2"])

    def test_ignores_failed_quoted_and_unrelated_commands(self):
        rows = (fx.codex_rows(CMD, OUT, exit_code=2) + fx.codex_rows(f'echo "{CMD}"', OUT)
                + fx.codex_rows("ls -la", OUT) + fx.codex_rows(CMD, fx.response("other", "claude", "w1:p2")))
        fx.write_jsonl(self.path, rows)
        self.assertEqual(self.read(), [])

    def test_only_new_bytes_are_parsed_after_append(self):
        fx.write_jsonl(self.path, fx.codex_rows(CMD, OUT))
        self.assertEqual(len(self.read()), 1)
        with self.path.open("ab") as stream:
            stream.write((json.dumps(fx.codex_rows("herdr agent start two --kind opencode", fx.response("two", "opencode", "w1:p3"))[0]) + "\n").encode())
        self.assertEqual([a["name"] for a in self.read()], ["helper", "two"])

    def test_missing_file_gives_no_evidence(self):
        self.assertEqual(self.read(), [])


class TestOpencodeDb(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (tmp / "oc").mkdir()
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_OPENCODE_DATA": str(tmp / "oc")}))
        self.enterContext(mock.patch.object(oc_proofs, "TTL", 0))
        self.db = fx.opencode_db(tmp / "oc" / "opencode.db")
        self.addCleanup(self.db.close)
        oc_proofs._CACHE.clear()

    def read(self, sid="ses_a"):
        return oc_proofs.read("opencode:" + sid, cx._start_names)

    def test_completed_bash_start_is_evidence_and_other_sessions_are_not(self):
        fx.add_part(self.db, "p1", "ses_a", CMD, OUT)
        self.assertEqual([a["pane_id"] for a in self.read()], ["w1:p2"])
        self.assertEqual(self.read("ses_b"), [])

    def test_running_other_tool_and_quoted_parts_are_ignored(self):
        fx.add_part(self.db, "p1", "ses_a", CMD, OUT, status="running")
        fx.add_part(self.db, "p2", "ses_a", CMD, OUT, tool="read")
        fx.add_part(self.db, "p3", "ses_a", f'echo "{CMD}"', OUT)
        self.assertEqual(self.read(), [])

    def test_later_parts_are_picked_up_without_duplicating_old_ones(self):
        fx.add_part(self.db, "p1", "ses_a", CMD, OUT, updated=1)
        self.assertEqual(len(self.read()), 1)
        fx.add_part(self.db, "p2", "ses_a", "herdr agent start two --kind codex", fx.response("two", "codex", "w1:p3"),
                    updated=int(time.time() * 1000) + 10)
        self.assertEqual([a["name"] for a in self.read()], ["helper", "two"])
        self.assertEqual(len(self.read()), 2)

    def test_db_unchanged_means_no_requery(self):
        fx.add_part(self.db, "p1", "ses_a", CMD, OUT)
        self.read()
        with mock.patch.object(oc_proofs, "_rows") as rows:
            self.read()
            rows.assert_not_called()

    def test_missing_db_or_bad_source_gives_no_evidence(self):
        self.db.close()
        os.remove(oc_proofs.oc._signature()[0])
        self.assertEqual(self.read(), [])
        self.assertEqual(oc_proofs.read("not-a-source", cx._start_names), [])


if __name__ == "__main__":
    unittest.main()
