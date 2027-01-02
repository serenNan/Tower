"""AGY subagent 适配单测：发现、状态（在跑/完成/报错/已停）、卡片链接、左栏图标与安全校验。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_subagents as sa
from tower_app.features.web.core import step_rows as mirror_agy_parse
from tower_plugins.ai_agy import subagents as mirror_agy_subagents
from tower_app.features.web.home import mirror_list


def _write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


class TestAgySubagents(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.brain = Path(self.tmp.name) / ".gemini/antigravity-cli/brain"
        self.main_sid = "11111111-1111-1111-1111-111111111111"
        self.sub_run = "22222222-2222-2222-2222-222222222222"
        self.sub_done = "33333333-3333-3333-3333-333333333333"
        self.sub_err = "44444444-4444-4444-4444-444444444444"
        self.main_log = self.brain / self.main_sid / ".system_generated/logs/transcript_full.jsonl"
        for cid in (self.sub_run, self.sub_done, self.sub_err):
            _write_jsonl(
                self.brain / cid / ".system_generated/logs/transcript_full.jsonl",
                [{"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": f"hello {cid}"}],
            )
        _write_jsonl(self.main_log, [
            {
                "step_index": 10, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
                "tool_calls": [
                    {"name": "invoke_subagent", "args": {"Role": "Code Reviewer", "TypeName": "research", "Model": "flash", "Prompt": "check"}},
                    {"name": "invoke_subagent", "args": {"Role": "Done Worker", "TypeName": "self", "Model": "inherit", "Prompt": "work"}},
                ],
            },
            {
                "step_index": 11, "source": "MODEL", "type": "GENERIC", "status": "DONE",
                "content": (
                    f'Created the following subagent:\n{{"conversationId": "{self.sub_run}"}}\n'
                    f'Created the following subagent:\n{{"conversationId": "{self.sub_done}"}}'
                ),
            },
            {
                "step_index": 12, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
                "content": f"[Message] sender={self.sub_done} content=done",
            },
            {
                "step_index": 20, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
                "tool_calls": [
                    {"name": "invoke_subagent", "args": {"Role": "Failing Worker", "TypeName": "research", "Model": "pro"}},
                ],
            },
            {
                "step_index": 21, "source": "MODEL", "type": "GENERIC", "status": "DONE",
                "content": f'Created the following subagent:\n{{"conversationId": "{self.sub_err}"}}',
            },
            {
                "step_index": 22, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
                "content": f'[Message] sender=system content=The subagent Failing Worker with id "{self.sub_err}" encountered an error',
            },
        ])
        mirror_agy_subagents._SCAN_CACHE.clear()

    def test_running_list_get_and_tool_map(self):
        now = time.time()
        run = sa.running(str(self.main_log), now=now)
        self.assertEqual([a["id"] for a in run], [self.sub_run])
        self.assertEqual(run[0]["desc"], "Code Reviewer")
        self.assertEqual(run[0]["model"], "flash")

        all_agents = sa.list_agents(str(self.main_log), now=now)
        self.assertEqual(len(all_agents), 3)
        by_id = {a["id"]: a for a in all_agents}
        self.assertEqual(by_id[self.sub_run]["status"], "在跑")
        self.assertEqual(by_id[self.sub_done]["status"], "完成")
        self.assertEqual(by_id[self.sub_err]["status"], "完成")
        self.assertEqual(by_id[self.sub_done]["model"], "")  # inherit 不显示

        info = sa.get(str(self.main_log), self.sub_run, now=now)
        self.assertEqual(info["status"], "在跑")
        self.assertEqual(sa.agent_file(str(self.main_log), self.sub_run),
                         (self.brain / self.sub_run / ".system_generated/logs/transcript_full.jsonl").resolve())

        tmap = sa.tool_map(str(self.main_log))
        self.assertEqual(tmap["agy-10:t0"], (self.sub_run, "flash"))
        self.assertEqual(tmap["agy-10:t1"], (self.sub_done, ""))
        self.assertEqual(tmap["agy-20:t0"], (self.sub_err, "pro"))

    def test_rejects_unlisted_or_traversal_ids(self):
        other = "99999999-9999-9999-9999-999999999999"
        _write_jsonl(self.brain / other / ".system_generated/logs/transcript_full.jsonl", [])
        self.assertIsNone(sa.agent_file(str(self.main_log), other))
        self.assertIsNone(sa.agent_file(str(self.main_log), "../etc/passwd"))
        self.assertIsNone(sa.get(str(self.main_log), other))

    def test_parse_maps_invoke_subagent_and_card_links_uuid(self):
        objs = [json.loads(ln) for ln in self.main_log.read_text(encoding="utf-8").splitlines() if ln.strip()]
        norm = mirror_agy_parse.normalize(objs)
        first_ai = next(o for o in norm if o.get("type") == "assistant")
        calls = sa.calls(first_ai["message"]["content"])
        self.assertEqual(calls[0], ("Code Reviewer", "flash", "agy-10:t0"))
        self.assertEqual(calls[1], ("Done Worker", "", "agy-10:t1"))

        tmap = sa.tool_map(str(self.main_log))
        _, card_html = sa.card(("agent", "flash\0agy-10:t0", "Code Reviewer", "", []), "w3J:p16Y", tmap)
        self.assertIn(f'/s/w3J%3Ap16Y/a/{self.sub_run}', card_html)
        self.assertIn("Code Reviewer", card_html)

    def test_left_sidebar_builtin_icons_use_agy_kind(self):
        icons = mirror_list.builtin_icons([{"id": self.sub_run, "model": "flash", "desc": "Code Reviewer"}], "agy")
        self.assertIn('data-k="agy"', icons)
        self.assertIn("Code Reviewer", icons)


if __name__ == "__main__":
    unittest.main()
