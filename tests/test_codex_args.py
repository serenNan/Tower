"""codex 起会话参数：pool: 前缀走号池 profile，其余照旧。"""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import dispatch_roles as dr  # noqa: E402
from tower_plugins.hub.dispatch import open_line_herdr as olh  # noqa: E402
from tower_plugins.ai_codex import args as codex_args  # noqa: E402


class CodexArgs(unittest.TestCase):
    def test_pool_prefix_uses_pool_profile(self):
        self.assertEqual(codex_args.launch_args("pool:gpt-6-astra", "high"),
                         ["-p", "pool", "-m", "gpt-6-astra", "-c", 'model_reasoning_effort="high"'])

    def test_plain_model_unchanged(self):
        self.assertEqual(codex_args.launch_args("gpt-6.2-sol", "medium"),
                         ["-m", "gpt-6.2-sol", "-c", 'model_reasoning_effort="medium"'])
        self.assertEqual(codex_args.launch_args("", ""), [])

    def test_open_line_and_describe_share_it(self):
        self.assertEqual(olh.agent_args("codex", "pool:gpt-6.2-astra", ""), ["-p", "pool", "-m", "gpt-6.2-astra"])
        line = dr.describe({"lead": {"kind": "codex", "model": "pool:gpt-6-astra", "effort": "medium"},
                            "worker": {"kind": "codex", "model": "pool:gpt-6-astra", "effort": "medium"}})
        self.assertIn("--kind codex -- -p pool -m gpt-6-astra -c", line)


if __name__ == "__main__":
    unittest.main()
