import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import tower_app.features.web.chat.mirror_chat_hl as chat_hl  # noqa: E402
import tower_app.features.web.chat.mirror_md as md  # noqa: E402
import tower_app.features.web.chat.mirror_ui_read as ui_read  # noqa: E402

from tests import feature_file  # noqa: E402

rich = feature_file.plugin('steward', 'mirror_steward_reply')  # 没装时为 None，用到的整组跳过


def _chart_md(payload):
    body = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return f"```tower-chart\n{body}\n```"


SAMPLE_LINE = {
    "type": "line",
    "title": "近 7 天步数",
    "unit": "步",
    "summary": "日均 8,420 步，周四最高 11,200 步。",
    "labels": ["03-01", "03-02", "03-03", "03-04", "03-05", "03-06", "03-07"],
    "series": [
        {"name": "步数", "values": [7600, 8100, 9200, 11200, 6800, 7900, 8140]},
    ],
}

SAMPLE_BAR = {
    "type": "bar",
    "title": "近 5 天开销对比",
    "unit": "元",
    "summary": "餐饮占大头，周三交通偏高。",
    "labels": ["周一", "周二", "周三", "周四", "周五"],
    "series": [
        {"name": "餐饮", "values": [45, 52, 48, 60, 55]},
        {"name": "交通", "values": [12, 10, 38, 14, 16]},
    ],
}


class PlainMarkdownTest(unittest.TestCase):
    def test_plain_prose_stays_clean(self):
        h = md.render("今天一切正常。\n\n- 完成了接口联调\n- 下午待复核")
        self.assertEqual(h, "<p>今天一切正常。</p><ul><li>完成了接口联调</li><li>下午待复核</li></ul>")
        self.assertNotIn("table", h)
        self.assertNotIn("<figure", h)

    def test_pipe_in_normal_paragraph_not_split_as_table(self):
        h = md.render("方案 A | 方案 B\n继续说明第二行")
        self.assertEqual(h, "<p>方案 A | 方案 B<br>继续说明第二行</p>")
        self.assertNotIn("<table", h)


class PublicBaselineTest(unittest.TestCase):
    def test_public_tables_and_chart_fences(self):
        for chat in (False, True):
            self.assertEqual(md.render("A | B\n---|---\n1 | 2", chat=chat),
                             "<p>A | B<br>---|---<br>1 | 2</p>")
            self.assertEqual(md.render("|A|B|\n|---|---|\n|1|", chat=chat),
                             '<div class="tw"><table><thead><tr><th>A</th><th>B</th></tr></thead>'
                             '<tbody><tr><td>1</td></tr></tbody></table></div>')
            from html import escape
            self.assertEqual(md.render(_chart_md(SAMPLE_LINE), chat=chat),
                             "<pre><code>" + escape(json.dumps(SAMPLE_LINE, ensure_ascii=False)) + "</code></pre>")

    def test_mobile_code_keeps_scrollable_pre_and_inline_wrap(self):
        from tower_app.features.web.chat import mirror_sessions_ui

        self.assertRegex(mirror_sessions_ui.CSS, r'\.in pre\{[^}]*overflow-x:auto')
        self.assertRegex(mirror_sessions_ui.CSS, r'\.in pre code\{[^}]*white-space:pre[;}]')
        self.assertNotRegex(ui_read.READ_CSS, r'\.in pre code\{[^}]*white-space:pre-wrap')
        self.assertIn('.in code,.in a{overflow-wrap:anywhere}', ui_read.READ_CSS)

    def test_public_read_css_baseline(self):
        self.assertEqual(hashlib.sha256(ui_read.READ_CSS.encode()).hexdigest(),
                         "91074649c982667b4fe83ccb7fcb7b9c2d09f4f3d0992ef4a5271ded27ad29b4")

    @unittest.skipUnless(feature_file.has('steward'), '没装管家')
    def test_same_transcript_on_steward_and_public_session(self):
        import tower_app.features.web.chat.mirror_sessions as sess
        from tower_plugins.steward import mirror_steward_view as view

        row = {"id": "p", "agent": "codex"}
        raw = sess.mirror_tools.Ms([("ai", "", _chart_md(SAMPLE_LINE), "", [])], None)
        with patch.object(sess, "transcript_path", return_value="transcript"), patch.object(sess, "_messages", return_value=raw):
            public = sess._msgs(row)[1][0]
            steward = view.messages(row)[0]
            self.assertEqual(public[0], steward["id"])
            self.assertIn("<pre><code>", public[1])
            self.assertIn('<figure class="tc"', steward["html"])
            self.assertEqual(sess._msgs(row)[1][0], public)


@unittest.skipUnless(feature_file.has('steward'), '没装管家')
class GfmTableTest(unittest.TestCase):
    def test_gfm_table_without_outer_pipes(self):
        src = "日期 | 步数 | 睡眠\n--- | ---: | :---:\n03-01 | 8200 | 7.2h\n03-02 | **9100** | 7.5h"
        h = rich.render(src)
        self.assertIn('class="tw"', h)
        self.assertIn('role="region"', h)
        self.assertIn('tabindex="0"', h)
        self.assertIn("<thead><tr><th>日期</th><th>步数</th><th>睡眠</th></tr></thead>", h)
        self.assertIn("<td>03-01</td><td>8200</td><td>7.2h</td>", h)
        self.assertIn("<td><strong>9100</strong></td>", h)

    def test_gfm_table_escaped_pipe_and_short_row_padding(self):
        src = "| 选项 | 说明 | 备注 |\n|---|---|---|\n| A \\| B | 可选 |"
        h = rich.render(src)
        self.assertIn("<td>A | B</td><td>可选</td><td></td>", h)

    def test_gfm_table_escapes_html_and_unsafe_links(self):
        src = "| <b>列</b> | 链接 |\n|---|---|\n| <script>alert(1)</script> | [点](javascript:alert(1)) |"
        h = rich.render(src)
        self.assertNotIn("<script", h)
        self.assertNotIn("<b>", h)
        self.assertNotIn('href="javascript:', h)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", h)

    def test_hr_is_never_treated_as_table(self):
        h = rich.render("第一段\n---\n第二段")
        self.assertNotIn("<table", h)
        self.assertIn("<hr>", h)


@unittest.skipUnless(feature_file.has('steward'), '没装管家')
class TowerChartRenderTest(unittest.TestCase):
    def test_line_chart_renders_figure_svg_summary_unit_and_accessible_table(self):
        h = rich.render(_chart_md(SAMPLE_LINE), chat=True)
        self.assertIn('<figure class="tc"', h)
        self.assertNotIn("<pre>", h)
        self.assertIn("近 7 天步数", h)
        self.assertIn("单位：步", h)
        self.assertIn("日均 8,420 步，周四最高 11,200 步。", h)
        self.assertIn("<svg ", h)
        self.assertIn('role="img"', h)
        self.assertIn("<title>", h)
        self.assertIn("<desc>", h)
        self.assertIn("<path ", h)
        self.assertIn('<details class="tc-data">', h)
        self.assertIn('role="region"', h)
        self.assertIn('<th scope="col">', h)
        self.assertIn("<td>03-04</td><td>11200</td>", h)

    def test_bar_chart_multi_series_renders_legend_and_rects(self):
        h = rich.render(_chart_md(SAMPLE_BAR), chat=True)
        self.assertIn('<figure class="tc"', h)
        self.assertIn('class="tc-leg"', h)
        self.assertIn("餐饮", h)
        self.assertIn("交通", h)
        self.assertIn("<rect ", h)
        self.assertIn("<td>周三</td><td>48</td><td>38</td>", h)

    def test_line_chart_handles_null_gaps_equal_and_negative_values(self):
        null_gap = dict(SAMPLE_LINE, labels=["D1", "D2", "D3", "D4"],
                        series=[{"name": "体重", "values": [65.2, None, 64.9, 64.8]}])
        h_gap = rich.render(_chart_md(null_gap))
        self.assertIn('<figure class="tc"', h_gap)
        self.assertIn("<td>D2</td><td>—</td>", h_gap)

        flat = dict(SAMPLE_LINE, labels=["D1", "D2", "D3"],
                    series=[{"name": "常数", "values": [5, 5, 5]}])
        self.assertIn('<figure class="tc"', rich.render(_chart_md(flat)))

        neg = dict(SAMPLE_BAR, labels=["D1", "D2", "D3"],
                   series=[{"name": "气温", "values": [-4, 0, 6]}])
        self.assertIn('<figure class="tc"', rich.render(_chart_md(neg)))

    def test_chart_and_table_survive_chat_highlight_pipeline(self):
        raw = "结论：近一周步数达标。\n\n" + _chart_md(SAMPLE_LINE) + "\n\n日期 | 步数\n---|---\n03-01 | 7600"
        rendered = rich.render(raw, chat=True)
        highlighted = chat_hl.highlight(rendered)
        self.assertIn('<figure class="tc"', highlighted)
        self.assertIn("</svg>", highlighted)
        self.assertIn('<details class="tc-data">', highlighted)
        self.assertIn("<table>", highlighted)


@unittest.skipUnless(feature_file.has('steward'), '没装管家')
class TowerChartFallbackAndSecurityTest(unittest.TestCase):
    def _assert_fallback(self, payload):
        h = rich.render(_chart_md(payload))
        self.assertIn("<pre><code>", h)
        self.assertNotIn('<figure class="tc"', h)
        self.assertNotIn("<svg", h)

    def test_decoder_recursion_limit_falls_back_to_original_text(self):
        raw = "[" * 3000 + "0" + "]" * 3000
        with patch.object(rich.mirror_chart.json, "loads", side_effect=RecursionError):
            self.assertIsNone(rich.mirror_chart.parse_chart(raw))
            self.assertIn("<pre><code>" + raw + "</code></pre>", rich.render(_chart_md(raw)))

    def test_deep_json_and_container_types_preserve_raw_code(self):
        from html import escape

        for raw in ("[" * 3000 + "0" + "]" * 3000,
                    json.dumps(dict(SAMPLE_LINE, type={})),
                    json.dumps(dict(SAMPLE_LINE, type=["line"]))):
            self.assertIn("<pre><code>" + escape(raw) + "</code></pre>", rich.render(_chart_md(raw)))

    def test_invalid_or_out_of_bounds_chart_falls_back_to_code_block(self):
        cases = [
            "{not valid json",
            '["not", "an", "object"]',
            '{"type":"line","title":"x","summary":"s","labels":["a","b"],"series":[{"name":"n","values":[1,NaN]}]}',
            dict(SAMPLE_LINE, type="pie"),
            dict(SAMPLE_LINE, title=""),
            dict(SAMPLE_LINE, summary=""),
            dict(SAMPLE_LINE, labels=["only-one"], series=[{"name": "a", "values": [1]}]),
            dict(SAMPLE_LINE, labels=[f"D{i}" for i in range(32)],
                 series=[{"name": "a", "values": list(range(32))}]),
            dict(SAMPLE_LINE, series=[]),
            dict(SAMPLE_LINE, series=[{"name": f"S{i}", "values": [1] * 7} for i in range(5)]),
            dict(SAMPLE_LINE, series=[{"name": "a", "values": [1, 2]}]),
            dict(SAMPLE_LINE, series=[{"name": "a", "values": [True, False, 1, 2, 3, 4, 5]}]),
            dict(SAMPLE_LINE, series=[{"name": "a", "values": [None] * 7}]),
            dict(SAMPLE_LINE, series=[{"name": "a", "values": [1e15, 1, 2, 3, 4, 5, 6]}]),
        ]
        for case in cases:
            with self.subTest(case=str(case)[:80]):
                self._assert_fallback(case)

        huge = dict(SAMPLE_LINE, summary="长" * 9000)
        self._assert_fallback(huge)

        # 超大整数（如 10**400）不得触发 math.isfinite OverflowError，必须优雅回退原文
        huge_int = dict(SAMPLE_LINE, series=[{"name": "a", "values": [10**400, 1, 2, 3, 4, 5, 6]}])
        self._assert_fallback(huge_int)

    def test_chart_escapes_all_text_and_blocks_script_or_html_injection(self):
        from html.parser import HTMLParser

        evil = {
            "type": "line",
            "title": '<script>alert(1)</script>" onload="x',
            "unit": "<b>元</b>",
            "summary": '</svg><img src=x onerror=alert(1)>',
            "labels": ["<a>1</a>", '"onfocus="1'],
            "series": [{"name": "<svg/onload=1>", "values": [10, 20]}],
            "html": "<script>evil()</script>",
        }
        h = rich.render(_chart_md(evil))
        self.assertIn('<figure class="tc"', h)
        for bad in ("<script", "<img", '" onload=', '"onfocus=', "<b>元</b>", "<a>1</a>"):
            self.assertNotIn(bad, h)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", h)

        allowed_tags = {
            "figure", "figcaption", "div", "span", "p", "ul", "li",
            "svg", "title", "desc", "line", "text", "path", "circle", "rect",
            "details", "summary", "table", "thead", "tbody", "tr", "th", "td",
        }
        seen_tags, seen_attrs = set(), []

        class Checker(HTMLParser):
            def handle_starttag(self, tag, attrs):
                seen_tags.add(tag)
                seen_attrs.extend(k.lower() for k, _ in attrs)

        Checker().feed(h)
        self.assertTrue(seen_tags <= allowed_tags, seen_tags - allowed_tags)
        self.assertFalse(any(a.startswith("on") for a in seen_attrs), seen_attrs)

    def test_fallback_also_escapes_html(self):
        h = rich.render(_chart_md("<script>alert(1)</script>"))
        self.assertIn("<pre><code>&lt;script&gt;alert(1)&lt;/script&gt;</code></pre>", h)
        self.assertNotIn("<script>", h)


@unittest.skipUnless(feature_file.has('steward'), '没装管家')
class StewardReplyCssTest(unittest.TestCase):
    def test_reply_css_only_on_steward(self):
        from tower_plugins.steward.mirror_steward_css import REPLY_CSS
        css = REPLY_CSS
        self.assertIn(".tw{", css)
        self.assertIn("overflow-x:auto", css)
        self.assertIn("max-width:100%", css)
        self.assertIn(".tc{", css)
        self.assertIn(".tc-svg", css)
        self.assertIn(".tc-data", css)
        self.assertIn("@media (max-width:600px)", css)
        self.assertNotIn(".tc{", ui_read.READ_CSS)
        import tower_app.features.web.chat.mirror_sessions_ui as sessions_ui
        self.assertNotIn(".tc-svg", sessions_ui.CSS)
        self.assertIn(".tw{", sessions_ui.CSS)


if __name__ == "__main__":
    unittest.main()
