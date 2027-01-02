"""聊天重点仅应用于 ai，保留 Markdown 结构与其他渲染调用方。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_md as md
import tower_app.features.web.chat.mirror_sessions as sessions
import tower_app.features.web.chat.mirror_chat_hl as hl


def bubble(text, role="ai"):
    return sessions._bubble(role, "", text)[1]


class ChatHighlightTest(unittest.TestCase):
    def test_only_matching_sentence_is_highlighted(self):
        for key in ("要你拍", "等你拍", "你回", "要不要", "需要你", "你定", "你批", "待你批", "等你批"):
            with self.subTest(key=key):
                out = bubble(f"首段结论。\n\n已完成。{key}：继续吗？其余完成。")
                self.assertIn(f'已完成。<span class="ask-hl">{key}：继续吗？</span>其余完成。', out)

    def test_inline_markup_can_cross_sentence_boundaries(self):
        out = bubble("首段结论。\n\n**已完成。要你拍：继续？**结束。")
        self.assertIn('<strong>已完成。</strong><span class="ask-hl"><strong>要你拍：继续？</strong></span>结束。', out)
        self.assertEqual(bubble("首段结论。\n\n**需要**你确认。答复？").count('class="ask-hl"'), 1)

    def test_lists_highlight_whole_item_without_coloring_parent(self):
        out = bubble("- 普通项\n  - 要你拍：A。或 B？\n- 等你拍。下一句。")
        self.assertIn('<li>普通项<ul><li class="ask-hl">要你拍：A。或 B？</li></ul></li>', out)
        self.assertIn('<li class="ask-hl">等你拍。下一句。</li>', out)
        self.assertNotIn('<span class="ask-hl">', out)

    def test_no_keyword_matching_inside_code_or_attributes(self):
        text = '`需要你。` [文档](https://example.test/要不要?q=1&b=2)\n\n```\n要你拍。\n```'
        self.assertNotIn('class="ask-hl"', bubble(text))
        out = bubble('首段结论。\n\n需要你看 [文档](https://example.test/a?q=1&b=2)。完成。')
        self.assertIn('href="https://example.test/a?q=1&amp;b=2"', out)
        self.assertIn('文档</a>。</span>完成。', out)

    def test_html_entities_and_breaks_stay_safe(self):
        out = bubble('已完成。\n需要你确认 <img src=x onerror=1> & "A"。')
        self.assertIn('<br>', out)
        self.assertIn('&lt;img src=x onerror=1&gt;', out)
        self.assertIn('&amp;', out)
        self.assertNotIn('<img', out)

    def test_other_roles_and_default_markdown_are_unchanged(self):
        text = "要你拍：**确认**。"
        expected = '<p>要你拍：<strong>确认</strong>。</p>'
        self.assertEqual(md.render(text), expected)
        for role in ("me", "peer"):
            with self.subTest(role=role):
                self.assertIn(expected, bubble(text, role))
                self.assertNotIn('class="ask-hl"', bubble(text, role))

    def test_non_paragraph_blocks_are_not_rewritten(self):
        for text in ("> 要你拍。", "|要你拍|\n|---|\n|你定|", "AWAITING: 需要你确认"):
            with self.subTest(text=text):
                self.assertNotIn('class="ask-hl"', bubble(text))

    def test_english_sentence_boundary_and_verbatim_empty_code(self):
        self.assertIn('Done.<span class="ask-hl"> 要你拍：确认?</span>', bubble('首段结论。\n\nDone. 要你拍：确认?'))
        out = bubble('需要你确认。\n\n```\n```')
        self.assertIn('<pre><code></code></pre>', out)

    def test_sections_keep_blocks_together_until_next_heading(self):
        out = hl.highlight(md.render("**原因**\n\n旧判据。\n\n**改后：**\n\n新判据。\n\n- **这单**：通过\n\n```\n安全\n```\n\n|单|结果|\n|---|---|\n|A|通过|\n\n**改了什么**：\n\n规则。"))
        green = out.split('<div class="chat-sec chat-sec-ok">')[1].split('<div class="chat-sec">')[0]
        self.assertIn('<div class="chat-sec-title">改后：</div><p>新判据。</p>', green)
        self.assertIn('<ul><li><strong>这单</strong>：通过</li></ul>', green)
        self.assertIn('<pre><code>安全</code></pre>', green)
        self.assertIn('<table>', green)
        self.assertIn('<div class="chat-sec"><div class="chat-sec-title">原因</div><p>旧判据。</p></div>', out)
        self.assertIn('<div class="chat-sec-title">改了什么：</div><p>规则。</p>', out)

    def test_heading_levels_and_result_words(self):
        for prefix in ("#", "##", "###", "####"):
            for title in ("改后", "结果", "效果", "结论", "验证"):
                with self.subTest(prefix=prefix, title=title):
                    self.assertEqual(hl.highlight(md.render(f"{prefix} {title}\n\n通过。")),
                                     f'<div class="chat-sec chat-sec-ok"><div class="chat-sec-title">{title}</div><p>通过。</p></div>')

    def test_ask_section_wins_and_has_no_nested_sentence_highlights(self):
        for content in ("你批了再做。", "- 等你批。", "|事项|\n|---|\n|待你批|", "```\n需要你\n```", "> 要你拍。"):
            with self.subTest(content=content):
                out = bubble(f"**验证**\n\n{content}\n\n**原因**\n\n普通。")
                self.assertIn('class="chat-sec chat-sec-ask"', out)
                self.assertNotIn('class="chat-sec chat-sec-ok"', out)
                self.assertNotIn('class="ask-hl"', out)

    def test_only_standalone_strong_is_a_heading(self):
        for text in ("**字段**：正文。", "**原因**\n下一行。", "**甲** **乙**", "- **原因**", "> **原因**"):
            with self.subTest(text=text):
                self.assertNotIn('class="chat-sec', bubble(text))

    def test_awaiting_cards_stay_unchanged_and_cannot_color_sections(self):
        text = "**结果**\n\n通过。\n\nAWAITING: ① 需要你确认 ② 等客户回复"
        out = hl.highlight(md.render(text, chat=True))
        cards = md.render("AWAITING: ① 需要你确认 ② 等客户回复", chat=True)
        section = '<div class="chat-sec chat-sec-ok"><div class="chat-sec-title">结果</div><p>通过。</p></div>'
        self.assertEqual(out, section + cards)
        out = hl.highlight(md.render(text + "\n\n需要你批准。", chat=True))
        self.assertEqual(out, section + cards + '<p><span class="ask-hl">需要你批准。</span></p>')

    def test_each_awaiting_card_ends_section_before_independent_content(self):
        for card_class in ("aw", "aw-others", "extra aw active"):
            with self.subTest(card_class=card_class):
                card = f'<div class="{card_class}">需要你确认</div>'
                source = '<p>要你拍板的：</p><ol><li>A？</li><li>B？</li></ol>' + card + '<p>普通后文。</p>'
                self.assertEqual(hl.highlight(source), '<div class="chat-sec chat-sec-ask">'
                                 '<div class="chat-sec-title">要你拍板的：</div><ol><li>A？</li><li>B？</li></ol></div>'
                                 + card + '<p>普通后文。</p>')

    def test_first_plain_paragraph_is_one_card_without_sentence_highlights(self):
        for key in ("要你拍", "等你拍", "你回", "要不要", "需要你", "你定", "你批", "待你批", "等你批"):
            with self.subTest(key=key):
                out = hl.highlight(md.render(f"已完成。{key}：继续吗？其余完成。\n\n需要你批准。"))
                self.assertEqual(out, f'<p class="chat-sec-ask">已完成。{key}：继续吗？其余完成。</p>'
                                 '<p><span class="ask-hl">需要你批准。</span></p>')
        text = '`需要你。` [文档](https://example.test/要不要?q=1&b=2)'
        self.assertEqual(hl.highlight(md.render(text)), md.render(text))
        self.assertEqual(hl.highlight('<p>普通结论。</p>'), '<p>普通结论。</p>')

    def test_first_card_keeps_markup_and_ignores_leading_whitespace(self):
        source = '\n<p class="summary">已完成。<strong>需要</strong>你确认。</p>'
        self.assertEqual(hl.highlight(source), '\n<p class="summary chat-sec-ask">已完成。<strong>需要</strong>你确认。</p>')
        for first in ('<ul><li>首项。</li></ul>', '<div class="aw">等待。</div>'):
            self.assertEqual(hl.highlight(first + '<p>需要你确认。</p>'), first + '<p><span class="ask-hl">需要你确认。</span></p>')

    def test_heading_detection_does_not_change_default_or_other_roles(self):
        text = "**结果**\n\n需要你确认。"
        self.assertEqual(md.render(text), '<p><strong>结果</strong></p><p>需要你确认。</p>')
        for role in ("me", "peer"):
            self.assertNotIn('class="chat-sec', bubble(text, role))

    def test_attributes_do_not_trigger_section_color(self):
        out = bubble("**原因**\n\n[链接](https://example.test/需要你)")
        self.assertIn('class="chat-sec"', out)
        self.assertNotIn('class="chat-sec chat-sec-ask"', out)

    def test_heading_code_text_can_match_result_words(self):
        self.assertIn('class="chat-sec chat-sec-ok"', bubble('# `验证`\n\n通过。'))

    def test_plain_ask_title_groups_all_three_items_without_nested_highlights(self):
        text = ("要你拍板的：\n"
                "1. 批次卡新写法和两个 Tab 部不部 8090？\n"
                "2. 合并导出时要不要在页面上提示？我建议加。\n"
                "3. 「确认无误」要不要改成「确认并导出」？")
        out = hl.highlight(md.render(text))
        self.assertEqual(out, '<div class="chat-sec chat-sec-ask">'
                         '<div class="chat-sec-title">要你拍板的：</div><ol>'
                         '<li>批次卡新写法和两个 Tab 部不部 8090？</li>'
                         '<li>合并导出时要不要在页面上提示？我建议加。</li>'
                         '<li>「确认无误」要不要改成「确认并导出」？</li></ol></div>')
        self.assertNotIn('class="ask-hl"', bubble(text))

    def test_plain_neutral_title_stays_gray_until_next_title(self):
        for colon in ("：", ":"):
            with self.subTest(colon=colon):
                out = hl.highlight(md.render(f"分工{colon}\n\n- 甲负责页面。\n- 乙负责接口。\n\n补充说明。\n\n改后：\n\n通过。"))
                self.assertEqual(out, '<div class="chat-sec"><div class="chat-sec-title">'
                                 f'分工{colon}</div><ul><li>甲负责页面。</li><li>乙负责接口。</li></ul>'
                                 '<p>补充说明。</p></div><div class="chat-sec chat-sec-ok">'
                                 '<div class="chat-sec-title">改后：</div><p>通过。</p></div>')

    def test_plain_title_length_limit_and_non_standalone_text(self):
        title = "甲" * 15 + "："
        self.assertIn(f'<div class="chat-sec-title">{title}</div>', bubble(title))
        for text in ("甲" * 16 + "：", "说明。\n分工：", "分工", "`分工：`", "**甲**乙："):
            with self.subTest(text=text):
                self.assertNotIn('class="chat-sec', bubble(text))

    def test_negative_result_title_is_not_a_result_card_and_titles_keep_body_size(self):
        """「没验证的」说的是没做到的事，不能和「结论」「效果」一样上结果色；小节标题不再缩成灰色小字。"""
        for title in ("**没验证的**", "**未验证**", "没验证的："):
            with self.subTest(title=title):
                out = hl.highlight(md.render(f"开头。\n\n{title}\n\n- 页面没看过，验证不了。"))
                self.assertIn('class="chat-sec"', out)
                self.assertNotIn("chat-sec-ok", out)
        self.assertIn("chat-sec-ok", hl.highlight(md.render("开头。\n\n**验证**\n\n- 测试通过。")))
        rule = next(x for x in hl.CSS.splitlines() if x.startswith(".b.ai>.in .chat-sec-title{"))
        self.assertNotIn("font-size", rule)
        self.assertNotIn("--faint", rule)

    def test_body_keywords_color_whole_section_with_ask_taking_priority(self):
        for title in ("分工：", "**分工**"):
            for content, color in (("- 结果通过。", "ok"), ("验证通过。", "ok"),
                                   ("- 结果通过。\n- 需要你批准。", "ask")):
                with self.subTest(title=title, content=content):
                    out = bubble(f"{title}\n\n{content}")
                    self.assertEqual(out.count(f'class="chat-sec chat-sec-{color}"'), 1)
                    self.assertNotIn('class="ask-hl"', out)

    def test_plain_title_is_only_grouped_for_ai_bubbles(self):
        text = "要你拍板的：\n\n1. A？\n2. B？\n3. C？"
        expected = md.render(text)
        self.assertTrue(expected.startswith('<p>要你拍板的：</p>'))
        for role in ("me", "peer"):
            self.assertIn(expected, bubble(text, role))
            self.assertNotIn('class="chat-sec', bubble(text, role))

    def test_list_anchor_labels_get_semantic_classes(self):
        raw = "**结论已出。**\n\n- **已做**：改完配置\n- **风险**：旧机未核\n- **待拍**：选 A 或 B\n- **说明**：普通锚点"
        out = hl.highlight(md.render(raw, chat=True))
        self.assertIn('<strong class="hl-ok">已做</strong>', out)
        self.assertIn('<strong class="hl-risk">风险</strong>', out)
        self.assertIn('<strong class="hl-ask">待拍</strong>', out)
        self.assertIn('<strong>说明</strong>', out)


if __name__ == "__main__":
    unittest.main()
