"""Codex `exec` 文本的解析边界：只有真实工具调用的静态实参才算写证据。

四条硬边界（Finding 2）：
1. 真正 `tools.apply_patch(...)` 后紧跟 `exec_command` 里的 `*** Update File:` 头，不许被一起取走；
2. `exec_command` 的 cmd / 注释 / 文档文本里出现完整 `tools.apply_patch("*** Begin Patch…")` 样例，必须 0 写路径；
3. 双引号转义、`\\n` 换行要解码正确，动态/插值实参一律回落；
4. `tools.write({path:"…"})` 只认该对象字面量里的 path，不许扫到后面 shell 文本里的 path。
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "central-hub" / "scripts"))

import tower_plugins.git_changes.mirror_git_worktree as wt

A = "/repo/.claude/worktrees/x/a.py"
B = "/tmp/other/b.py"


def exec_row(text, status="completed"):
    """一条真实形状的 Codex exec 记录。"""
    return json.dumps({"type": "response_item", "payload": {
        "type": "custom_tool_call", "name": "exec", "input": text, "status": status}}, ensure_ascii=False)


def strong(text):
    """输入一段 exec 文本 -> strong 里的写路径列表。"""
    return [p for p, _ in wt.paths([exec_row(text)])[0]]


class ApplyPatchRealCallTest(unittest.TestCase):
    def test_only_the_patch_argument_is_taken(self):
        """真补丁后面那条 exec_command 也提到 Update File 头：只取补丁里的路径。"""
        text = (
            'const p = await tools.apply_patch("*** Begin Patch\\n*** Update File: %s\\n+x\\n*** End Patch");\n'
            'await tools.exec_command({cmd:"echo \'*** Update File: %s\' >> log.txt"});' % (A, B))
        self.assertEqual(strong(text), [A])

    def test_patch_sample_inside_command_string_is_not_evidence(self):
        """cmd 字符串里塞一整段 apply_patch 样例：0 写路径。"""
        sample = 'tools.apply_patch("*** Begin Patch\\\\n*** Update File: %s\\\\n*** End Patch")' % B
        text = 'await tools.exec_command({cmd:"grep -n \'%s\' docs/x.md"});' % sample
        self.assertEqual(strong(text), [])

    def test_patch_sample_inside_line_and_block_comments_is_not_evidence(self):
        text = ('// tools.apply_patch("*** Begin Patch\\n*** Update File: %s\\n*** End Patch")\n'
                '/* tools.apply_patch("*** Begin Patch\\n*** Update File: %s\\n*** End Patch") */\n'
                'await tools.exec_command({cmd:"ls"});' % (A, B))
        self.assertEqual(strong(text), [])

    def test_two_real_patch_calls_are_both_taken_in_order(self):
        text = ('await tools.apply_patch("*** Begin Patch\\n*** Update File: %s\\n+x\\n*** End Patch");\n'
                'await tools.apply_patch("*** Begin Patch\\n*** Update File: %s\\n+y\\n*** End Patch");' % (A, B))
        self.assertEqual(strong(text), [A, B])

    def test_escaped_newlines_and_quotes_are_decoded(self):
        """双引号 + \\n + 转义引号要解码成真正的补丁文本。"""
        text = 'tools.apply_patch("*** Begin Patch\\n*** Update File: /repo/it\\"s/a.py\\n*** End Patch")'
        self.assertEqual(strong(text), ['/repo/it"s/a.py'])

    def test_patch_without_begin_end_boundaries_is_ignored(self):
        """没有 Begin/End Patch 边界的字符串不算补丁。"""
        text = 'tools.apply_patch("*** Update File: %s")' % A
        self.assertEqual(strong(text), [])

    def test_header_outside_boundaries_is_ignored(self):
        text = 'tools.apply_patch("*** Update File: %s\\n*** Begin Patch\\n*** Update File: %s\\n*** End Patch")' % (B, A)
        self.assertEqual(strong(text), [A])

    def test_dynamic_argument_falls_back_to_nothing(self):
        """变量 / 插值模板 / 拼接都不认（不 eval、不猜）。"""
        for text in ('tools.apply_patch(patch)',
                     'tools.apply_patch(`*** Begin Patch\\n*** Update File: %s\\n*** End Patch`)' % A,
                     'tools.apply_patch("*** Begin Patch\\n" + more)'):
            with self.subTest(text=text):
                self.assertEqual(strong(text), [])


class WriteRealCallTest(unittest.TestCase):
    def test_write_path_only_from_its_object_literal(self):
        """tools.write 的 path 只属于它自己的对象字面量，后面 shell 里的 path: 不算。"""
        text = ('await tools.write({path:"%s", content:"x"});\n'
                'await tools.exec_command({cmd:"cat > /tmp/z <<EOF\\npath: /tmp/other/b.py\\nEOF"});' % A)
        self.assertEqual(strong(text), [A])

    def test_write_without_static_path_does_not_pick_up_later_shell_path(self):
        """本调用没有静态 path，就不许往后扫到 shell 里的 path: 当自己的。"""
        text = ('await tools.write({data: 1});\n'
                'await tools.exec_command({cmd:"echo path: \\"%s\\""});' % B)
        self.assertEqual(strong(text), [])

    def test_write_sample_inside_command_string_is_not_evidence(self):
        text = 'await tools.exec_command({cmd:"echo \'tools.write({path:\\"%s\\"})\'"});' % B
        self.assertEqual(strong(text), [])

    def test_write_with_dynamic_path_falls_back(self):
        for text in ('await tools.write({path: p, content:"x"});',
                     'await tools.write({path: dir + "/a.py"});',
                     'await tools.write({path:`%s`});' % A):
            with self.subTest(text=text):
                self.assertEqual(strong(text), [])

    def test_patch_and_write_in_one_exec_are_both_taken(self):
        text = ('await tools.apply_patch("*** Begin Patch\\n*** Update File: %s\\n*** End Patch");\n'
                'await tools.write({path:"%s", content:"y"});' % (A, B))
        self.assertEqual(strong(text), [A, B])


class UnchangedBehaviourTest(unittest.TestCase):
    def test_shell_text_mentioning_worktree_is_still_ignored(self):
        self.assertEqual(strong('await tools.exec_command({cmd:"git worktree add /tmp/wt"});'), [])

    def test_failed_exec_call_drops_to_weak(self):
        text = 'tools.apply_patch("*** Begin Patch\\n*** Update File: %s\\n*** End Patch")' % A
        row = json.dumps({"type": "response_item", "payload": {
            "type": "custom_tool_call", "name": "exec", "input": text, "status": "incomplete"}})
        s, w = wt.paths([row])
        self.assertEqual(s, [])
        self.assertEqual([p for p, _ in w], [A])


if __name__ == "__main__":
    unittest.main()
