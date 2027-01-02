"""脱敏 jsonl 夹具：回退分支、压缩边界、尾窗降级和工具配对。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_sessions as S
from tests import test_mirror_rewind as RW
import tower_app.features.web.chat.mirror_branch as branch


def node(uid, parent, text="", role="user", **kw):
    """生成假记录，不引用真实聊天。"""
    content = text if role == "user" else [{"type": "text", "text": text}]
    return dict(type=role, uuid=uid, parentUuid=parent, timestamp=uid,
                sessionId="fixture", message={"role": role, "content": content}, **kw)


FIXTURE = [node("u1", None, "保留的问题"), node("a1", "u1", "保留的回答", "assistant"),
           node("old-u", "a1", "被回退的问题"), node("old-a", "old-u", "被回退的回答", "assistant"),
           node("new-u", "a1", "新的问题"), node("new-a", "new-u", "新的回答", "assistant")]


def parse(objs, confirmed=False, cut="被回退的问题", before=None, **kw):
    with mock.patch.dict(branch._POINTS, {}, clear=True):
        if confirmed:
            branch.confirm(branch.checkpoint(objs[:4] if before is None else before, "fixture", cut))
        return S.ms._parse([json.dumps(o) for o in objs], **kw)


class TestRewindBranch(unittest.TestCase):
    def test_parent_fork_without_restore_evidence_keeps_both_turns(self):
        self.assertEqual([m[2] for m in parse(FIXTURE)],
                         ["保留的问题", "保留的回答", "被回退的问题", "被回退的回答", "新的问题", "新的回答"])

    def test_interleaved_tool_result_is_not_an_abandoned_turn(self):
        result = node("result", "a1")
        result["message"]["content"] = [{"type": "tool_result", "tool_use_id": "call", "content": "ok"}]
        objs = FIXTURE[:2] + [node("insert", "a1", "正常插话"), result,
                             node("answer", "result", "继续回答", "assistant")]
        self.assertEqual([m[2] for m in parse(objs)],
                         ["保留的问题", "保留的回答", "正常插话", "继续回答"])

    def test_compact_logical_parent_does_not_discard_other_history(self):
        boundary = dict(type="system", subtype="compact_boundary", uuid="c", parentUuid=None,
                        logicalParentUuid="a1")
        self.assertEqual([m[2] for m in parse(FIXTURE[:4] + [boundary, node("summary", "c", "摘要")])],
                         ["保留的问题", "保留的回答", "被回退的问题", "被回退的回答", "上下文已压缩", "摘要"])

    def test_messages_cache_updates_to_new_branch(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "fake.jsonl"
            path.write_text("\n".join(json.dumps(o) for o in FIXTURE[:4]) + "\n")
            self.assertEqual([m[2] for m in S.ms.messages(str(path))],
                             ["保留的问题", "保留的回答", "被回退的问题", "被回退的回答"])
            with path.open("a") as f:
                f.write("\n".join(json.dumps(o) for o in FIXTURE[4:]) + "\n")
            with mock.patch.dict(branch._POINTS, {}, clear=True):
                branch.confirm(branch.checkpoint(FIXTURE[:4], "fixture", "被回退的问题"))
                self.assertEqual([m[2] for m in S.ms.messages(str(path))],
                                 ["保留的问题", "保留的回答", "新的问题", "新的回答"])

    def test_current_branch_excludes_abandoned_turn(self):
        self.assertEqual([m[2] for m in parse(FIXTURE, confirmed=True)],
                         ["保留的问题", "保留的回答", "新的问题", "新的回答"])

    def test_sidechain_and_progress_do_not_choose_main_leaf(self):
        side = node("side-u", "old-a", "旁支", isSidechain=True)
        progress = dict(type="progress", uuid="p", parentUuid="old-a")
        self.assertEqual([m[2] for m in parse(FIXTURE + [side, progress], confirmed=True)],
                         ["保留的问题", "保留的回答", "新的问题", "新的回答"])

    def test_subagent_fork_without_own_restore_evidence_is_preserved(self):
        objs = [{**o, "isSidechain": True} for o in FIXTURE]
        self.assertEqual([m[2] for m in parse(objs, side=True)],
                         ["保留的问题", "保留的回答", "被回退的问题", "被回退的回答", "新的问题", "新的回答"])

    def test_incomplete_tail_falls_back_to_linear(self):
        self.assertEqual([m[2] for m in parse(FIXTURE[1:], whole=False, confirmed=True, before=FIXTURE[:4])],
                         ["保留的回答", "被回退的问题", "被回退的回答", "新的问题", "新的回答"])

    def test_cycle_falls_back_to_linear(self):
        self.assertEqual([m[2] for m in parse([node("x", "y", "甲"), node("y", "x", "乙")])], ["甲", "乙"])

    def test_compact_boundary_keeps_history_and_filters_new_branch(self):
        boundary = dict(type="system", subtype="compact_boundary", uuid="c", parentUuid=None, sessionId="fixture")
        tail = [node("summary", "c", "摘要"), node("gone", "summary", "旧问题"),
                node("live", "summary", "新问题")]
        objs = FIXTURE[:2] + [boundary] + tail
        self.assertEqual([m[2] for m in parse(objs, confirmed=True, cut="旧问题", before=objs[:-1])],
                         ["保留的问题", "保留的回答", "上下文已压缩", "摘要", "新问题"])

    def test_logical_parent_alone_is_not_rewind_evidence(self):
        boundary = dict(type="system", subtype="compact_boundary", uuid="c", parentUuid=None,
                        logicalParentUuid="a1")
        self.assertEqual([m[2] for m in parse(FIXTURE[:4] + [boundary, node("summary", "c", "摘要")])],
                         ["保留的问题", "保留的回答", "被回退的问题", "被回退的回答", "上下文已压缩", "摘要"])

    def test_tool_result_keeps_pair_and_abandoned_tool_is_removed(self):
        tool = node("tool", "new-u", role="assistant")
        tool["message"]["content"] = [{"type": "tool_use", "id": "call", "name": "Bash", "input": {"command": "pwd"}}]
        result = node("result", "tool")
        result["message"]["content"] = [{"type": "tool_result", "tool_use_id": "call", "content": "ok"}]
        abandoned = node("old-tool", "old-a", role="assistant")
        abandoned["message"]["content"] = [{"type": "tool_use", "id": "abandoned", "name": "Bash", "input": {"command": "date"}}]
        objs = FIXTURE[:4] + [abandoned, FIXTURE[4], tool, result, node("done", "result", "完成", "assistant")]
        got = parse(objs, confirmed=True)
        self.assertNotIn("被回退的问题", [m[2] for m in got])
        group = next(m for m in got if m[0] == "tools")
        self.assertEqual((group[1][0]["id"], group[1][0]["status"]), ("call", "ok"))

    def test_uuidless_legacy_and_codex_are_unchanged(self):
        objs = [dict(type="user", message={"content": "旧格式"}),
                dict(type="response_item", payload={"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "Codex"}]})]
        self.assertEqual([m[2] for m in parse(objs)], ["旧格式", "Codex"])

    def test_confirmation_without_new_branch_does_not_delete(self):
        self.assertEqual([m[2] for m in parse(FIXTURE[:4], confirmed=True)],
                         ["保留的问题", "保留的回答", "被回退的问题", "被回退的回答"])

    def test_continuing_old_branch_after_submission_does_not_delete(self):
        objs = FIXTURE[:4] + [node("next", "old-a", "继续旧对话")]
        self.assertEqual([m[2] for m in parse(objs, confirmed=True)],
                         ["保留的问题", "保留的回答", "被回退的问题", "被回退的回答", "继续旧对话"])

    def test_mixed_sessions_do_not_delete(self):
        objs = FIXTURE + [{**node("other", None, "另一个会话"), "sessionId": "other"}]
        self.assertEqual(len(parse(objs, confirmed=True)), 7)

    def test_confirmation_only_removes_descendants_not_other_roots(self):
        objs = FIXTURE + [node("independent", None, "独立的正常消息")]
        self.assertEqual([m[2] for m in parse(objs, confirmed=True)],
                         ["保留的问题", "保留的回答", "新的问题", "新的回答", "独立的正常消息"])

    def test_ambiguous_message_is_not_a_checkpoint(self):
        objs = FIXTURE[:4] + [node("duplicate", "old-a", "被回退的问题")]
        self.assertIsNone(branch.checkpoint(objs, "fixture", "被回退的问题"))
        self.assertIsNone(branch.checkpoint(FIXTURE[:4], "other", "被回退的问题"))

    def test_missing_watermark_keeps_linear(self):
        objs = [o for o in FIXTURE if o["uuid"] != "old-a"]
        self.assertEqual([m[2] for m in parse(objs, confirmed=True, before=FIXTURE[:4])],
                         ["保留的问题", "保留的回答", "被回退的问题", "新的问题", "新的回答"])

    def test_meta_or_tool_result_cannot_prove_new_branch(self):
        for role in ("peer", "tool"):
            msg = node("fresh", "a1", '<cross-session-message from-name="其他会话">转达</cross-session-message>')
            if role == "tool":
                msg["message"]["content"] = [{"type": "tool_result", "tool_use_id": "x", "content": "ok"}]
            self.assertIn("被回退的问题", [m[2] for m in parse(FIXTURE[:4] + [msg], confirmed=True)])

    def test_cached_parse_is_invalidated_when_confirmation_arrives_late(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(branch._POINTS, {}, clear=True):
            path = Path(d) / "fake.jsonl"
            path.write_text("\n".join(json.dumps(o) for o in FIXTURE) + "\n")
            self.assertEqual(len(S.ms.messages(str(path))), 6)
            branch.confirm(branch.checkpoint(FIXTURE[:4], "fixture", "被回退的问题"))
            self.assertEqual([m[2] for m in S.ms.messages(str(path))],
                             ["保留的问题", "保留的回答", "新的问题", "新的回答"])


class TestRestoreEvidence(RW.Base):
    def setUp(self):
        patch = mock.patch.dict(branch._POINTS, {}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.before = [json.loads(json.dumps(o)) for o in FIXTURE[:4]]
        self.before[2]["message"]["content"] = RW.T2
        for patch in (mock.patch.object(branch, "transcript_path", return_value="fake.jsonl"),
                      mock.patch.object(branch, "_tail_lines", return_value=([json.dumps(o) for o in self.before], True))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_successful_action_registers_only_its_confirmed_cut(self):
        empty = RW.re.sub(r"❯.*海。", "❯", RW.RESTORED)
        (code, _), _ = self.go(RW.rw.act, [RW.ACT, RW.ACT, RW.RESTORED, empty], 1,
                               pane={**RW.PANE, "sid": "fixture"})
        self.assertEqual(code, 200)
        selected = branch.current(self.before + FIXTURE[4:])
        self.assertEqual([o["uuid"] for o in selected], ["u1", "a1", "new-u", "new-a"])

    def test_unverified_action_never_registers_a_cut(self):
        (code, _), _ = self.go(RW.rw.act, [RW.ACT, RW.ACT, None, None, None, None], 1,
                               pane={**RW.PANE, "sid": "fixture"})
        self.assertEqual(code, 409)
        objs = self.before + FIXTURE[4:]
        self.assertIs(branch.current(objs), objs)

    def test_action_target_changed_between_reads_is_not_submitted(self):
        changed = RW.ACT.replace(RW.T2, "另一条消息")
        (code, _), _ = self.go(RW.rw.act, [RW.ACT, changed], 1, pane={**RW.PANE, "sid": "fixture"})
        self.assertEqual(code, 409)
        objs = self.before + FIXTURE[4:]
        self.assertIs(branch.current(objs), objs)
