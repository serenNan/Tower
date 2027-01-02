"""mirror_ui_who 单测：用户气泡新结构（你 · 时间）、转发块和 AI 不被误当用户消息、每轮分隔脚本在页里。"""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as ms  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402


class TestWho(unittest.TestCase):
    def test_me_bubble_has_label_and_time(self):
        h = ms._bubble("me", "", "你好", "2026-10-20T06:30:00Z")[1]
        self.assertIn('<div class="wm">你 · ', h)
        self.assertIn('data-t="', h)

    def test_me_bubble_without_time_only_you(self):
        h = ms._bubble("me", "", "你好", "")[1]
        self.assertIn('<div class="wm">你</div>', h)
        self.assertNotIn("data-t=", h)

    def test_peer_and_ai_not_user_styled(self):
        for role in ("peer", "ai"):
            h = ms._bubble(role, "#2 货代", "转发", "2026-10-20T06:30:00Z")[1]
            self.assertNotIn('class="wm"', h)
            self.assertNotIn("data-t=", h)

    def test_ai_bubble_carries_time_under_its_own_name(self):
        """手机上 AI 消息底下也显示时间；data-t 只留给用户气泡，提问导航靠它认。"""
        self.assertRegex(ms._bubble("ai", "", "好", "2026-10-20T06:30:00Z")[1], r' data-at="10-20 \d\d:30"')
        self.assertNotIn("data-at=", ms._bubble("ai", "", "好", "")[1])
        self.assertNotIn("data-at=", ms._bubble("me", "", "你好", "2026-10-20T06:30:00Z")[1])

    def test_turn_divider_script(self):
        self.assertIn("function turns()", ui.JS)
        self.assertIn("deco(root){turns();", ui.JS)
        self.assertIn(".b.ai.t1", ui.CSS)


if __name__ == "__main__":
    unittest.main()
