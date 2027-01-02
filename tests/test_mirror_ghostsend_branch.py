"""未回复用户消息被后继兄弟替代时，隐藏离开主线的旧气泡。"""
import unittest

from tests.test_mirror_rewind_branch import node, parse


def fork():
    return [node("u1", None, "第一问"), node("a1", "u1", "第一答", "assistant"),
            node("old", "a1", "旧提交"),
            dict(type="attachment", uuid="old-attachment", parentUuid="old", sessionId="fixture"),
            node("new", "a1", "重新提交")]


class TestGhostsendBranch(unittest.TestCase):
    def test_unanswered_user_sibling_is_hidden_without_restore_memory(self):
        self.assertEqual([m[2] for m in parse(fork())], ["第一问", "第一答", "重新提交"])

    def test_duplicate_text_uses_current_uuid_and_timestamp(self):
        objs = fork()
        objs[2]["message"]["content"] = "重新提交"
        self.assertEqual([m[3] for m in parse(objs)], ["u1", "a1", "new"])

    def test_new_branch_can_have_assistant(self):
        objs = fork() + [node("answer", "new", "最新回答", "assistant")]
        self.assertEqual([m[2] for m in parse(objs)], ["第一问", "第一答", "重新提交", "最新回答"])

    def test_sidechain_and_progress_do_not_change_current_leaf(self):
        objs = fork() + [node("side", "old", "旁支", isSidechain=True),
                         dict(type="progress", uuid="p", parentUuid="old")]
        self.assertNotIn("旧提交", [m[2] for m in parse(objs)])

    def test_subagent_without_restore_evidence_is_unchanged(self):
        objs = [{**o, "isSidechain": True} for o in fork()]
        self.assertIn("旧提交", [m[2] for m in parse(objs, side=True)])

    def test_last_user_without_sibling_stays_visible(self):
        self.assertIn("旧提交", [m[2] for m in parse(fork()[:-1])])

    def test_missing_parent_or_cycle_stays_linear(self):
        self.assertIn("旧提交", [m[2] for m in parse([o for o in fork() if o["uuid"] != "a1"], whole=False)])
        objs = fork()
        objs[0]["parentUuid"] = "old"
        self.assertIn("旧提交", [m[2] for m in parse(objs)])

    def test_tail_keeps_known_common_parent_without_old_root(self):
        self.assertEqual([m[2] for m in parse(fork()[1:], whole=False)], ["第一答", "重新提交"])

    def test_old_branch_resumed_later_stays_visible(self):
        objs = fork() + [node("resume", "old-attachment", "旧分支继续", "assistant")]
        self.assertIn("旧提交", [m[2] for m in parse(objs)])

    def test_tool_result_prevents_unanswered_inference(self):
        result = node("result", "old")
        result["message"]["content"] = [{"type": "tool_result", "tool_use_id": "call", "content": "ok"}]
        objs = fork()
        objs.insert(3, result)
        self.assertIn("旧提交", [m[2] for m in parse(objs)])

    def test_queued_command_prevents_unanswered_inference(self):
        objs = fork()
        objs[3]["attachment"] = dict(type="queued_command", prompt="正常插话")
        self.assertIn("旧提交", [m[2] for m in parse(objs)])

    def test_unknown_attachment_shape_stays_visible(self):
        objs = fork()
        objs[3]["attachment"] = "legacy"
        self.assertIn("旧提交", [m[2] for m in parse(objs)])

    def test_uuidless_and_mixed_sessions_stay_linear(self):
        for extra in (dict(type="user", message={"content": "无uuid"}),
                      {**node("foreign", None, "另会话"), "sessionId": "other"}):
            self.assertIn("旧提交", [m[2] for m in parse(fork() + [extra])])

    def test_meta_or_peer_sibling_does_not_prove_replacement(self):
        for extra in (node("meta", "a1", "提示", isMeta=True),
                      node("peer", "a1", '<cross-session-message from-name="同事">转达</cross-session-message>')):
            self.assertIn("旧提交", [m[2] for m in parse(fork()[:-1] + [extra])])
