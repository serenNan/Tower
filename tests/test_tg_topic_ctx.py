"""tg_topic_ctx.py 的单测：UserPromptSubmit hook，不碰真实 prompt 文件路径
（TOWER_TG_PROMPT_FILE 指临时文件隔离）。"""
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/telegram/tg_topic_ctx.py"

_spec = importlib.util.spec_from_file_location("tg_topic_ctx", SCRIPT)
ctx_hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ctx_hook)


def run(payload, prompt_file=None):
    buf = io.StringIO()
    env = {"TOWER_TG_PROMPT_FILE": prompt_file} if prompt_file else {}
    with mock.patch.dict(ctx_hook.os.environ, env), \
         mock.patch.object(ctx_hook.sys, "stdin", io.StringIO(json.dumps(payload))), \
         redirect_stdout(buf):
        ctx_hook.main()
    return buf.getvalue().strip()


class TestTgTopicCtx(unittest.TestCase):
    def _write_prompt(self, content):
        f = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
        f.write(content)
        f.close()
        self.addCleanup(lambda: Path(f.name).unlink(missing_ok=True))
        return f.name

    def test_tg_prefix_injects_rules_with_id_substituted(self):
        path = self._write_prompt("规则里提到话题 #<id>，请遵守")
        out = run({"prompt": "[TG #7] 停一下"}, prompt_file=path)
        data = json.loads(out)
        injected = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("#7", injected)
        self.assertNotIn("<id>", injected)
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")

    def test_non_tg_prompt_no_output(self):
        path = self._write_prompt("规则 #<id>")
        out = run({"prompt": "帮我查下进度"}, prompt_file=path)
        self.assertEqual(out, "")

    def test_missing_prompt_file_no_output(self):
        out = run({"prompt": "[TG #3] 你好"}, prompt_file="/no/such/file.txt")
        self.assertEqual(out, "")

    def test_bad_stdin_json_silent(self):
        buf = io.StringIO()
        with mock.patch.object(ctx_hook.sys, "stdin", io.StringIO("not json")), redirect_stdout(buf):
            ctx_hook.main()
        self.assertEqual(buf.getvalue(), "")

    def test_non_tg_prompt_with_marker_injects_non_tg_rule(self):
        path = self._write_prompt("TG 段 #<id>\n===NON_TG===\n终端直说,脚本不推")
        out = run({"prompt": "帮我查下进度"}, prompt_file=path)
        data = json.loads(out)
        injected = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("终端直说,脚本不推", injected)

    def test_tg_prompt_with_marker_only_uses_part_before_marker(self):
        path = self._write_prompt("TG 段 #<id>\n===NON_TG===\n终端直说,脚本不推")
        out = run({"prompt": "[TG #9] 停一下"}, prompt_file=path)
        data = json.loads(out)
        injected = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("TG 段 #9", injected)
        self.assertNotIn("终端直说", injected)

    THREE_PART = ("TG 段 #<id>\n===NON_TG===\n终端直说,脚本不推\n"
                  "===GENERAL===\nGeneral 直发,自己调 reply")
    GENERAL_PROMPT = ('<channel source="plugin:telegram:telegram" chat_id="-100437" '
                      'message_id="629" user="u" ts="t">\n几个会话进度咋样\n</channel>')

    def test_general_channel_without_prefix_injects_general_rule(self):
        # 2026-09-15 实测的漏洞：话题群 General 直发没有 [TG #N] 前缀，
        # 旧判据把它归进 NON_TG 段("别自己调 TG 工具")，而 Stop hook 又只推
        # 带前缀的子话题轮次 —— 两边都不发,用户在 TG 干等。
        path = self._write_prompt(self.THREE_PART)
        out = run({"prompt": self.GENERAL_PROMPT}, prompt_file=path)
        injected = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("General 直发", injected)
        self.assertNotIn("终端直说", injected)

    def test_general_channel_falls_back_to_non_tg_when_section_missing(self):
        path = self._write_prompt("TG 段 #<id>\n===NON_TG===\n终端直说,脚本不推")
        out = run({"prompt": self.GENERAL_PROMPT}, prompt_file=path)
        injected = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("终端直说", injected)

    def test_terminal_prompt_still_gets_non_tg_section(self):
        path = self._write_prompt(self.THREE_PART)
        out = run({"prompt": "帮我查下进度"}, prompt_file=path)
        injected = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("终端直说", injected)
        self.assertNotIn("General 直发", injected)

    def test_tg_prefix_wins_over_channel_tag(self):
        path = self._write_prompt(self.THREE_PART)
        out = run({"prompt": "[TG #5] " + self.GENERAL_PROMPT}, prompt_file=path)
        injected = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("TG 段 #5", injected)
        self.assertNotIn("General 直发", injected)

    def test_non_telegram_channel_tag_is_not_general(self):
        path = self._write_prompt(self.THREE_PART)
        out = run({"prompt": '<channel source="slack" chat_id="C1">hi</channel>'},
                  prompt_file=path)
        injected = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("终端直说", injected)

    def test_id_replaces_all_occurrences(self):
        path = self._write_prompt("#<id> 开头，末尾也提 <id>")
        out = run({"prompt": "[TG #42] x"}, prompt_file=path)
        data = json.loads(out)
        injected = data["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(injected.count("42"), 2)


if __name__ == "__main__":
    unittest.main()
