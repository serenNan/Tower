"""创建记录的可信度：只认限定的字面量单命令 + 匹配的成功结果，其余 fail closed。

样本取自真实 Codex rollout（`custom_tool_call`(exec) + 同 call_id 的
`custom_tool_call_output` + `item_completed`(CommandExecution/exit_code)），路径已脱敏。
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_plugins.git_changes.mirror_git_worktree_add as add

FIXTURE = ROOT / "tests/fixtures/git_task_scope_codex_exec.jsonl"
REPO = "/repo"
X = "/repo/.claude/worktrees/x"
CMD = f"git -C {REPO} worktree add -b feat/x {X} main"
# 真实 rollout 里那棵树（路径已脱敏成 /repo 前缀，其余原样）
FX_PATH, FX_BRANCH = "/repo/.claude/worktrees/herdr-pstar-eval3", "eval-merge-main-pstar"


def rows_of(text):
    return [json.dumps(o, ensure_ascii=False) for o in json.loads("[" + ",".join(
        line for line in text.splitlines() if line.strip()) + "]")]


class CommandLiteralTest(unittest.TestCase):
    """限定的字面量单命令；任何无法静态确认的形态 fail closed。"""

    def test_accepts_plain_form(self):
        self.assertEqual(add.parse(CMD), [{"repo": REPO, "worktree": X, "branch": "feat/x", "start": "main"}])

    def test_accepts_without_b_and_start(self):
        self.assertEqual(add.parse(f"git worktree add {X}"),
                         [{"repo": "", "worktree": X, "branch": "", "start": ""}])

    def test_rejects_shell_metachars_and_expansion(self):
        for bad in (f"git -C {REPO} worktree add -b $BR {X}",
                    f"git -C {REPO} worktree add -b feat/x {X} main | tee /tmp/log",
                    f"sh -c 'git worktree add {X}'",
                    f"git -C {REPO} worktree add {X} main && rm -rf /tmp/x",
                    "git worktree add $(pwd)/w",
                    f"git -C {REPO} worktree add `echo {X}`",
                    f"git -C {REPO} worktree add {X} 2>&1 > /tmp/o",
                    "git worktree add relative/path",
                    "git worktree remove " + X,
                    "git worktree list"):
            with self.subTest(bad=bad):
                self.assertEqual(add.parse(bad), [])

    def test_rejects_unbalanced_quotes(self):
        self.assertEqual(add.parse("git worktree add '/repo/w"), [])


class CodexExecEvidenceTest(unittest.TestCase):
    """Codex 的 exec 包装：只取静态 cmd，且必须有匹配的成功完成结果。"""

    def test_fixture_yields_one_event(self):
        events = add.events(rows_of(FIXTURE.read_text(encoding="utf-8")))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["worktree"], FX_PATH)
        self.assertEqual(events[0]["branch"], FX_BRANCH)
        self.assertEqual(events[0]["start"], "feat/clientgg-pstar-dual")
        self.assertEqual(events[0]["repo"], REPO)

    def test_failed_result_is_dropped(self):
        lines = [json.loads(x) for x in rows_of(FIXTURE.read_text(encoding="utf-8"))]
        lines[2]["payload"]["item"]["exit_code"] = 1
        self.assertEqual(add.events([json.dumps(o, ensure_ascii=False) for o in lines]), [])

    def test_missing_result_is_dropped(self):
        self.assertEqual(add.events(rows_of(FIXTURE.read_text(encoding="utf-8"))[:-1]), [])

    def test_echo_and_doc_text_are_not_evidence(self):
        lines = rows_of(FIXTURE.read_text(encoding="utf-8"))
        o = json.loads(lines[0])
        o["payload"]["input"] = (
            'text(await tools.exec_command({cmd:"echo \'git worktree add -b '
            + FX_BRANCH + ' ' + FX_PATH + ' main\'","yield_time_ms":1000}));')
        lines[0] = json.dumps(o, ensure_ascii=False)
        self.assertEqual(add.events(lines), [])

    def test_chat_text_mentioning_branch_is_not_evidence(self):
        rows = [json.dumps({"type": "event_msg",
                            "payload": {"type": "agent_message", "message": f"我要在 {X} 上跑 feat/x"}},
                           ensure_ascii=False)]
        self.assertEqual(add.events(rows), [])

    def test_other_commands_are_not_evidence(self):
        lines = rows_of(FIXTURE.read_text(encoding="utf-8"))
        o = json.loads(lines[0])
        o["payload"]["input"] = o["payload"]["input"].replace("worktree add", "worktree list")
        lines[0] = json.dumps(o, ensure_ascii=False)
        self.assertEqual(add.events(lines), [])


class CodexSameSignatureTest(unittest.TestCase):
    """item_completed 不带 call_id，只能按签名配：同签名多调用 / 矛盾完成一律不算证据。"""

    def rows(self, *parts):
        return [json.dumps(o, ensure_ascii=False) for o in parts]

    def call(self, cid):
        return {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "call_id": cid,
                "input": 'const r = await tools.exec_command({cmd:"%s"});' % CMD}}

    def output(self, cid):
        return {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": cid}}

    def done(self, code):
        return {"type": "event_msg", "payload": {"type": "item_completed", "item": {
            "type": "CommandExecution", "status": "completed", "exit_code": code,
            "command": ["bash", "-lc", CMD]}}}

    def test_single_call_success_yields_one(self):
        self.assertEqual(len(add.events(self.rows(self.call("c1"), self.output("c1"), self.done(0)))), 1)

    def test_two_calls_one_success_is_not_evidence(self):
        """一条成功完成不能同时算给两次同签名调用。"""
        rows = self.rows(self.call("c1"), self.output("c1"), self.done(0), self.call("c2"))
        self.assertEqual(add.events(rows), [])

    def test_failure_then_retry_success_is_not_evidence(self):
        """失败后重试成功：同签名无法唯一配对，安全回落为无证据。"""
        rows = self.rows(self.call("c1"), self.output("c1"), self.done(1),
                         self.call("c2"), self.output("c2"), self.done(0))
        self.assertEqual(add.events(rows), [])
        self.assertEqual(add.split(rows)[1], [])     # 证据已到，不再留待配对

    def test_success_then_failure_is_not_evidence(self):
        rows = self.rows(self.call("c1"), self.output("c1"), self.done(0),
                         self.call("c2"), self.output("c2"), self.done(1))
        self.assertEqual(add.events(rows), [])

    def test_two_successes_are_not_evidence(self):
        """重复完成记录也属于配对不唯一。"""
        rows = self.rows(self.call("c1"), self.output("c1"), self.done(0), self.done(0))
        self.assertEqual(add.events(rows), [])


if __name__ == "__main__":
    unittest.main()
