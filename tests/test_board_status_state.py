"""Stop hook 状态识别：纯文本规则、增量写盘和旧字段兼容。"""
import json
import unittest

from tests.test_board_status import Base, bs, line


class TestStateRules(unittest.TestCase):
    def test_states_and_priority(self):
        cases = [
            ("AWAITING: 待合 topic abc1234", "待合"),
            ("BLOCKED task\nAWAITING: 等客户", "卡住"),
            ("AWAITING: 卡住，缺少资料", "卡住"),
            ("DONE task", "完成"),
            ("REPORT task", "完成"),
            ("AWAITING: 无", "完成"),
            ("AWAITING: 请批方案", "等用户"),
            ("只有进度，没有状态标记", ""),
            ("", ""),
            ("BLOCKED x\nDONE x\nAWAITING: 待合 topic abc1234", "待合"),
            ("BLOCKED x\nDONE x\nAWAITING: 无", "卡住"),
            ("DONE x\nAWAITING: 卡住，缺信息", "卡住"),
            ("REPORT x\nAWAITING: 请批方案", "完成"),
            ("说明里写 DONE task 或 BLOCKED task", ""),
            ("DONEISH task\nREPORTING task\nBLOCKEDISH task", ""),
            ("AWAITING: 请批\n⏺ AWAITING: 待合 topic abc1234", "待合"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                fields = bs.state_fields(text)
                self.assertEqual(fields["state"], expected)
                if expected != "待合":
                    self.assertEqual((fields["merge_branch"], fields["merge_sha"]), ("", ""))

    def test_merge_details_are_not_truncated_to_awaiting_limit(self):
        branch, sha = "topic/" + "long-name-" * 8, "a1b2c3d4" * 5
        fields = bs.state_fields(f"AWAITING: 待合 {branch} {sha}")
        self.assertEqual(fields, dict(state="待合", merge_branch=branch, merge_sha=sha))

    def test_invalid_merge_details_do_not_reuse_stale_sha(self):
        for text in ("待合", "待合 topic", "待合 topic 不是提交号"):
            with self.subTest(text=text):
                fields = bs.state_fields("AWAITING: " + text)
                self.assertEqual(fields, dict(state="待合", merge_branch="", merge_sha=""))


class TestStateHook(Base):
    def test_hook_persists_new_fields_with_legacy_fields(self):
        branch, sha = "topic/" + "long-name-" * 8, "a1b2c3d4" * 5
        text = f"完成代码\nAWAITING: 待合 {branch} {sha}"
        self.tp.write_text(line("m1", text=text, usage={"input_tokens": 1_000_000}))
        rc, st = self.run_hook()
        self.assertEqual(rc, 0)
        self.assertEqual((st["state"], st["merge_branch"], st["merge_sha"]), ("待合", branch, sha))
        self.assertEqual(st["last_line"], "完成代码")
        self.assertEqual(st["awaiting"], f"待合 {branch} {sha}"[:80])
        self.assertTrue(st["awaiting_at"])
        self.assertTrue(st["state_at"])
        self.assertEqual(st["cost_usd"], 4.0)
        self.assertEqual(self.run_hook()[1], st)

    def test_state_at_tracks_state_changes_not_repeated_text(self):
        st = bs.blank()
        ts1, ts2 = "2026-10-20T01:00:00Z", "2026-10-21T01:00:00Z"
        bs.note_state(st, "AWAITING: 等方案", ts1)
        self.assertEqual(st["state_at"], bs.local_iso(ts1))
        bs.note_state(st, "AWAITING: 等客户", ts2)
        self.assertEqual(st["state_at"], bs.local_iso(ts1))
        bs.note_state(st, "BLOCKED x", ts2)
        self.assertEqual((st["state"], st["state_at"]), ("卡住", bs.local_iso(ts2)))
        bs.note_state(st, "普通进度", ts2)
        self.assertEqual((st["state"], st["state_at"]), ("", ""))
        self.assertEqual((st["merge_branch"], st["merge_sha"]), ("", ""))

    def test_only_last_main_assistant_text_sets_state(self):
        self.tp.write_text(line("m1", text="BLOCKED old") + line("m2", text="DONE current"))
        sub = self.tp.with_suffix("") / "subagents"
        sub.mkdir(parents=True)
        (sub / "worker.jsonl").write_text(line("s1", text="AWAITING: 待合 wrong abc1234"))
        self.assertEqual(self.run_hook()[1]["state"], "完成")
        with self.tp.open("a") as f:
            f.write(line("m3"))  # 只有工具调用，没有文本，保留旧状态。
        self.assertEqual(self.run_hook()[1]["state"], "完成")
        with self.tp.open("a") as f:
            f.write(line("m4", text="普通进度，无 AWAITING"))
        self.assertEqual(self.run_hook()[1]["state"], "")

    def test_transition_clears_old_merge_details(self):
        st = bs.blank()
        bs.note_state(st, "AWAITING: 待合 topic abc1234")
        bs.note_state(st, "DONE task\nAWAITING: 无")
        self.assertEqual(st["state"], "完成")
        self.assertEqual((st["merge_branch"], st["merge_sha"]), ("", ""))

    def test_intermediate_text_does_not_override_previous_hook_state(self):
        for initial, last, expected in (("DONE x", "DONE x", "完成"),
                                        ("AWAITING: 待合 topic abc1234", "AWAITING: 无", None)):
            with self.subTest(initial=initial):
                st = bs.blank()
                bs.note_state(st, initial, "2026-10-20T01:00:00Z")
                previous_at = st["state_at"]
                rows = [json.loads(line("m1", text="普通的中间进度")),
                        json.loads(line("m2", text=last))]
                for row in rows:
                    row["timestamp"] = "2026-10-21T01:00:00Z"
                bs.apply_lines(st, "main", [json.dumps(row) for row in rows], True)
                if expected:
                    self.assertEqual((st["state"], st["state_at"]), (expected, previous_at))
                else:
                    self.assertNotEqual(st["state"], "完成")

    def test_legacy_json_without_new_fields_is_accepted(self):
        self.tp.write_text(line("m1", text="AWAITING: 等批"))
        old = bs.blank()
        for key in ("state", "state_at", "merge_branch", "merge_sha"):
            old.pop(key, None)
        bs.save(self.sd, "sid1", old)
        _, st = self.run_hook()
        self.assertEqual(st["state"], "等用户")
        self.assertEqual(st["merge_sha"], "")
        self.assertTrue(st["state_at"])



class TestMultiAwaiting(Base):
    def parsed(self, text):
        st = bs.blank()
        bs.note_text(st, text, "2026-10-21T01:00:00Z")
        bs.note_state(st, text, "2026-10-21T01:00:00Z")
        return st

    def test_one_to_four_items(self):
        for count in range(1, 5):
            with self.subTest(count=count):
                expected = [f"事项{i}" for i in range(1, count + 1)]
                text = "AWAITING:\n" + "\n".join(f"{i}. {item}" for i, item in enumerate(expected, 1))
                st = self.parsed(text)
                self.assertEqual(st.get("awaiting_items"), expected)
                self.assertEqual(st["awaiting"], "；".join(expected))
                self.assertEqual(st["state"], "等用户")

    def test_blank_or_non_numbered_line_ends_block(self):
        for end in ("", "   ", "说明文字", "1. "):
            with self.subTest(end=end):
                st = self.parsed("AWAITING:\n1. 保留\n" + end + "\n2. 不收")
                self.assertEqual(st["awaiting_items"], ["保留"])

    def test_old_single_line_and_none(self):
        for text, items, aw, state in (("AWAITING: 批diff", ["批diff"], "批diff", "等用户"),
                                        ("AWAITING: 无", [], "", "完成")):
            with self.subTest(text=text):
                st = self.parsed(text)
                self.assertEqual((st["awaiting_items"], st["awaiting"], st["state"]), (items, aw, state))

    def test_inline_content_then_numbered_items(self):
        st = self.parsed("AWAITING: 先拍方案\n1. 确认资料\n2. 等客户")
        self.assertEqual(st["awaiting_items"], ["先拍方案", "确认资料", "等客户"])
        self.assertEqual(st["awaiting"], "先拍方案；确认资料；等客户")

    def test_no_item_limit(self):
        st = self.parsed("AWAITING: 第一件\n1. 第二件\n2. 第三件\n3. 第四件\n4. 第五件\n5. 待合 feat/x abc1234")
        self.assertEqual(st["awaiting_items"],
                         ["第一件", "第二件", "第三件", "第四件", "第五件", "待合 feat/x abc1234"])
        self.assertEqual((st["state"], st["merge_sha"]), ("待合", "abc1234"))

    def test_number_separators_and_crlf(self):
        for separator in (".", "、", ")"):
            with self.subTest(separator=separator):
                st = self.parsed(f"⏺ AWAITING:\r\n  1{separator}第一件\r\n2{separator} 第二件")
                self.assertEqual(st["awaiting_items"], ["第一件", "第二件"])

    def test_merge_and_blocked_priority_across_items(self):
        for position in range(4):
            with self.subTest(merge_position=position):
                items = ["待用户拍", "卡住缺资料", "等回复"]
                items.insert(position, "待合 feature/topic abc1234")
                text = "DONE task\nAWAITING:\n" + "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1))
                st = self.parsed(text)
                self.assertEqual((st["state"], st["merge_branch"], st["merge_sha"]), ("待合", "feature/topic", "abc1234"))
        st = self.parsed("DONE task\nAWAITING:\n1. 等客户\n2. 卡住缺资料")
        self.assertEqual(st["state"], "卡住")

    def test_hook_keeps_full_items_and_merge_but_truncates_legacy_string(self):
        branch, sha = "topic/" + "long-" * 20, "abc12345" * 5
        items = ["等" * 90, f"待合 {branch} {sha}", "等资料"]
        text = "进度\nAWAITING:\n" + "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1))
        self.tp.write_text(line("m1", text=text, usage={"input_tokens": 1_000_000}))
        _, st = self.run_hook()
        self.assertEqual(st["awaiting_items"], items)
        self.assertEqual(st["awaiting"], "；".join(items)[:80])
        self.assertEqual((st["state"], st["merge_branch"], st["merge_sha"]), ("待合", branch, sha))
        self.assertEqual((st["last_line"], st["cost_usd"]), ("进度", 4.0))

    def test_last_block_wins_and_empty_header_does_not_capture_prose(self):
        st = self.parsed("AWAITING: 旧事\nAWAITING:\n1. 新事")
        self.assertEqual(st["awaiting_items"], ["新事"])
        for text in ("普通进度", "AWAITING:\n非编号文字", "AWAITING:\n\n1. 远处的编号"):
            with self.subTest(text=text):
                st = self.parsed(text)
                self.assertEqual((st["awaiting_items"], st["awaiting"], st["state"]), ([], "", ""))

    def test_timestamp_compatibility_and_clear(self):
        st = bs.blank()
        ts1, ts2 = "2026-10-20T01:00:00Z", "2026-10-21T01:00:00Z"
        bs.note_text(st, "AWAITING: 等拍", ts1)
        bs.note_text(st, "AWAITING:\n1. 等拍", ts2)
        self.assertEqual(st["awaiting_at"], bs.local_iso(ts1))
        bs.note_text(st, "AWAITING:\n1. 等拍\n2. 等客户", ts2)
        self.assertEqual(st["awaiting_at"], bs.local_iso(ts2))
        bs.note_text(st, "AWAITING: 无", ts2)
        self.assertEqual((st["awaiting_items"], st["awaiting"], st["awaiting_at"]), ([], "", ""))


if __name__ == "__main__":
    unittest.main()
