"""分享沙箱守卫：全局钩子安装幂等、卸载只删自己。"""
import unittest

from tower_plugins.share.guard import install


class InstallTest(unittest.TestCase):
    def test_idempotent_and_keeps_others(self):
        other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "branch_guard.py"}]}
        s = {"hooks": {"PreToolUse": [other]}}
        s, ch = install.apply(s, "/py", "/r/tower_app/features/web/share/guard/hook.py")
        self.assertTrue(ch)
        s, ch = install.apply(s, "/py", "/r/tower_app/features/web/share/guard/hook.py")
        self.assertFalse(ch)
        self.assertEqual(len(s["hooks"]["PreToolUse"]), 2)
        self.assertEqual(s["hooks"]["PreToolUse"][1]["matcher"], "*")
        self.assertIn("hook.py' prompt", s["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"])
        s, ch = install.remove(s)
        self.assertTrue(ch)
        self.assertEqual(s["hooks"]["PreToolUse"], [other])
        self.assertEqual(s["hooks"]["UserPromptSubmit"], [])


if __name__ == "__main__":
    unittest.main()
