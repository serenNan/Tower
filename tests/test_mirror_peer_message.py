"""别的 agent 用 msg.py say 直发的信封：认成 peer（不是「你」），看板默认折成一行弱化样式。

信封格式只在 agent_message_say 里定义（envelope/parse_envelope 共用），这里只验看板怎么认、怎么画。
"""
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.chat.mirror_bubbles as bb  # noqa: E402
import tests.test_mirror_sessions as S  # noqa: E402
from tower_plugins.messages import say  # noqa: E402

PANE = {"id": "w1:p1", "agent": "claude"}
TEXT = "帮我看看 #7 的改动\n第二行还在\n第三行"


def parsed(*contents):
    return S.ms._parse([S.user(c) for c in contents], tools=False)


def rendered(*contents, pane=PANE):
    return [h for _, h in S.ms._bubbles(parsed(*contents), pane)]


class TestEnvelopeIsPeer(unittest.TestCase):
    def test_envelope_round_trip_becomes_peer_with_body_only(self):
        ms = parsed(say.envelope("组长", TEXT, "w3J:pW7"))
        self.assertEqual([(m[0], m[1], m[2]) for m in ms], [("peer", "组长", TEXT)])

    def test_plain_user_text_stays_me(self):
        ms = parsed("你好", "来自 组长：这句没有换行所以不是信封")
        self.assertEqual([(m[0], m[2]) for m in ms], [("me", "你好"), ("me", "来自 组长：这句没有换行所以不是信封")])

    def test_envelope_whose_body_quotes_reply_hint_keeps_body(self):
        text = f'我上一条是\n{say.REPLY % "w3J:pZZ"}\n就这样'
        ms = parsed(say.envelope("组长", text, "w3J:pW7"))
        self.assertEqual([(m[0], m[1], m[2]) for m in ms], [("peer", "组长", text)])

    def test_cross_session_message_still_wins_its_own_shape(self):
        ms = parsed('<cross-session-message from-name="总管">干活</cross-session-message>')
        self.assertEqual([(m[0], m[1], m[2]) for m in ms], [("peer", "总管", "干活")])


class TestPeerBubble(unittest.TestCase):
    def test_peer_card_is_folded_and_not_a_you_bubble(self):
        [h] = rendered(say.envelope("组长", TEXT, "w3J:pW7"))
        self.assertIn('class="b peer', h)
        self.assertIn("来自 组长", h)
        self.assertIn('data-from="组长"', h)
        self.assertIn("w3J:pW7", h)          # 没有现成的按 pane 跳转，就把 pane 显示出来
        self.assertNotIn("你", h.split(">", 1)[1].split("<details")[0])
        self.assertIn("<details", h)        # 默认折叠：点开才看全文
        self.assertIn("第二行还在", h)       # 全文不丢，只是在折叠区里

    def test_summary_is_first_non_empty_line(self):
        [h] = rendered(say.envelope("组长", "   \n第一行真话\n第二行", "w3J:pW7"))
        summary = h.split("<summary>", 1)[1].split("</summary>", 1)[0]
        self.assertIn("第一行真话", summary)
        self.assertNotIn("第二行", summary)

    def test_long_first_line_is_ellipsized(self):
        [h] = rendered(say.envelope("组长", "长" * 400, "w3J:pW7"))
        summary = h.split("<summary>", 1)[1].split("</summary>", 1)[0]
        self.assertIn("…", summary)
        self.assertLess(len(summary), 400)

    def test_plain_user_bubble_unchanged(self):
        [h] = rendered("你好")
        self.assertIn('class="b me"', h)
        self.assertIn("你", h)
        self.assertNotIn("<details", h)

    def test_unparseable_lookalike_stays_a_you_bubble_with_full_text(self):
        text = "来自 组长：（不是信封，抬头后面没换行）"
        [h] = rendered(text)
        self.assertIn('class="b me"', h)
        self.assertIn("不是信封", h)

    def test_mode_hide_drops_the_entry(self):
        with mock.patch.object(bb, "PEER_MSG_MODE", "hide"):
            self.assertEqual(rendered(say.envelope("组长", TEXT, "w3J:pW7")), [""])

    def test_mode_other_keeps_whole_card_unfolded(self):
        with mock.patch.object(bb, "PEER_MSG_MODE", "card"):
            [h] = rendered(say.envelope("组长", TEXT, "w3J:pW7"))
        self.assertNotIn("<details", h)
        self.assertIn("第三行", h)
        self.assertIn("去这个会话", h)

    def test_peer_bubble_id_is_stable_and_distinct_from_you(self):
        env = say.envelope("组长", TEXT, "w3J:pW7")
        a, b = rendered(env), rendered(env)
        self.assertEqual(a, b)
        self.assertNotEqual(rendered(env)[0], rendered(TEXT)[0])

    def test_peer_screenshot_url_matches_the_img_route(self):
        """带截图的一行折叠也要能取到图：img 地址必须能被 /s/<pane>/img/<id>/<n> 路由认。"""
        from tower_app.features.web.core.mirror_session_id import URL_RE
        ms = [("peer", "组长", "正文", "t", [("image/png", "aGk=")], "w3J:pW7")]
        [h] = [h for _, h in S.ms._bubbles(ms, PANE)]
        src = h.split('src="', 1)[1].split('"', 1)[0]
        self.assertIsNotNone(re.match(rf"^/s/({URL_RE})/img/([0-9a-f]{{12}})/(\d{{1,2}})\?s=1$", src), src)

    def test_peer_full_text_is_not_clipped_after_expanding(self):
        """展开后要真能看到全文：外层不能再落 .fold（.fold .in 的 max-height 会把正文裁到 16em）。"""
        [h] = rendered(say.envelope("组长", "\n".join(f"第{i}行" for i in range(40)), "w3J:pW7"))
        self.assertNotIn(" fold", h.split(">", 1)[0])


class TestPeerLine(unittest.TestCase):
    def test_open_pages_still_holding_the_old_stylesheet_do_not_match_the_new_line(self):
        """开着没刷新的页面里还有旧版 .peer.pm 样式：新来信条不能再叫 pm，否则新旧叠在一起、文字被裁掉半截。"""
        self.assertNotIn("pm", self.line("#B 甲").split('"')[1].split())

    def line(self, who, ts="2026-12-31T02:24:00Z"):
        return bb._peer(who, TEXT, "0" * 12, "w3J:pW7", None, 0, False, ts=ts)[1]

    def test_badge_shows_the_session_code_or_first_character(self):
        self.assertIn('<span class="pa" aria-hidden="true">B</span>', self.line("#B 登录页改版"))
        self.assertIn('<span class="pa" aria-hidden="true">16</span>', self.line("#16 统计页"))
        self.assertIn('<span class="pa" aria-hidden="true">101</span>', self.line("#101 甲"))
        self.assertIn('<span class="pa" aria-hidden="true">总</span>', self.line("总管"))
        self.assertIn('<span class="pa" aria-hidden="true">?</span>', self.line(" "))

    def test_same_code_keeps_its_color_after_a_rename(self):
        root = lambda who: self.line(who).split(">", 1)[0]
        self.assertEqual(root("#B 登录页"), root("#B 换了标题"))

    def test_time_is_shown_only_when_known(self):
        self.assertRegex(self.line("#B 甲"), r'<span class="pt" title="\d\d-\d\d \d\d:\d\d">\d\d:\d\d</span>')
        self.assertNotIn('class="pt"', self.line("#B 甲", ts=""))

    def test_pane_number_stays_for_jumping_but_is_not_shown(self):
        from tower_app.features.web.chat import mirror_ui_peer as peer
        self.assertIn('<span class="pp">w3J:pW7</span>', self.line("#B 甲"))
        self.assertIn(".chat .b.peer.pline .pp{display:none}", peer.CSS)

    def test_expanded_message_has_a_jump_button_that_uses_the_same_jump(self):
        body = self.line("#B 甲").split("</summary>", 1)[1]
        self.assertIn('<button type="button" class="who go" data-from="#B 甲">去这个会话</button>', body)

    def test_a_hostile_name_is_escaped_everywhere(self):
        self.assertNotIn("<img", self.line('<img src=x onerror="1">'))


if __name__ == "__main__":
    unittest.main()

