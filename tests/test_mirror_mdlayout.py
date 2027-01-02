"""讲解页固定版式：四种版式排得对、坐标和待拍写法认得准、旧页结构不变、原文里的网页代码不会漏出来；检查脚本拦得住没用版式和写错版式的页。"""
import importlib.util
import tempfile
import unittest
from pathlib import Path

from tower_app.features.web.core import mirror_mdlayout as layout
from tower_app.features.web.core import mirror_mdpage as mdpage

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_page", ROOT / "skills/explainer-page/scripts/check_page.py")
check_page = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_page)

VS = "::: 对比\n### 以前：乱\n- 组长：停了\n- 没有标签的一行\n> **亮「提醒」**白跑一趟。\n\n### 现在：准\n- 组长：停了\n> 不打扰你\n> 等都停了再亮。\n:::\n"
PINS = "::: 标图\n![真实截图](图/a.png)\n1. 按钮：点这里。{1,2,30.5,40}\n2. 没框的一条\n:::\n"
TIME = "::: 时间条\n- 都停了：先等 60 秒 | + 亮灯\n- 弹框：! 立刻亮\n:::\n"
ROW = "::: 并排\n![甲：列表](图/a.png)\n![乙](图/b.png)\n:::\n"
HEAD = "<!-- 讲解页 -->\n# #D 样例 · 方案\n\n## 停下来了才提醒你\n\n一句说明。\n\n## 要你拍的事\n1. 合并：**合（建议）** / 先不合 —— 已经做完。\n\n"


def page(md, **kw):
    return mdpage.render(md.encode(), **kw).decode().split("<main", 1)[1].split("</main>")[0]


class TestLayouts(unittest.TestCase):
    def test_compare_sides_rows_and_result(self):
        out = page(HEAD + VS)
        self.assertIn('class="ly-vs ba"', out)
        self.assertEqual(out.count('class="ly-side"'), 2)
        self.assertIn('<span class="k">组长</span><span class="v">停了</span>', out)
        self.assertIn('<li><span class="v">没有标签的一行</span>', out)
        self.assertIn("<strong>亮「提醒」</strong>白跑一趟。", out)  # 中文标点挨着 ** 也要加粗
        self.assertIn("<strong>不打扰你</strong>等都停了再亮。", out)
        self.assertNotIn(":::", out)

    def test_compare_of_two_options_has_no_red_green(self):
        self.assertIn('class="ly-vs"', page(VS.replace("以前：乱", "方案甲")))

    def test_pins_only_for_items_with_box(self):
        out = page(PINS)
        self.assertIn('<span class="ly-pin" data-n="1" style="left:1%;top:2%;width:30.5%;height:40%"></span>', out)
        self.assertEqual(out.count("ly-pin"), 1)
        self.assertIn('<li data-pin="1" tabindex="0">', out)
        self.assertNotIn("{1,2", out)
        self.assertIn('<ol class="ly-notes">', out)
        self.assertIn('<p class="ly-cap">真实截图</p>', out)

    def test_bad_box_numbers_do_not_break_page(self):
        self.assertIn("ly-notes", page(PINS.replace("{1,2,30.5,40}", "{1.2.3,2,999,40}")))

    def test_time_segments(self):
        out = page(TIME)
        self.assertIn('<div class="k">都停了</div>', out)
        self.assertRegex(out, r'class="sg ok"[^>]*>亮灯<')
        self.assertRegex(out, r'class="sg hot"[^>]*>立刻亮<')

    def test_row_of_images(self):
        out = page(ROW)
        self.assertEqual(out.count("<figure>"), 2)
        self.assertIn('<span class="k">甲</span><span class="v">列表</span>', out)

    def test_ask_buttons_and_hero(self):
        out = page(HEAD + "![图](图/a.png)\n\n" + VS)
        self.assertRegex(out, r'<h2 class="hero" id="[^"]+">停下来了才提醒你</h2>')
        self.assertIn('data-inline data-q="合并" data-opts="合（建议）|先不合"', out)
        self.assertIn('<p class="aw">已经做完。</p>', out)
        self.assertLess(out.index("</section>"), out.index("<img"))  # 配图不算待拍的内容

    def test_ask_parts(self):
        for text, want in (("合并：合（建议）/ 先不合", ("合并", ["合（建议）", "先不合"], "")),
                           ("声音：不响（建议）/响一下/只在手机响", ("声音", ["不响（建议）", "响一下", "只在手机响"], "")),
                           ("合并：**合（建议）** / 先不合。合完要重启。", ("合并", ["合（建议）", "先不合"], "合完要重启。")),
                           ("看这页：docs/a.md", None), ("无", None), ("选哪个：" + "很长" * 12 + "（建议）/ 乙", None), ("一二：甲 / 乙 / 丙 / 丁 / 戊", None)):
            self.assertEqual(layout.ask_parts(text), want, text)

    def test_old_page_structure_untouched(self):
        out = page(HEAD + "## 改前 / 改后\n\n| a | b |\n|-|-|\n| 1 | 2 |\n")
        self.assertTrue(out.startswith("><!-- 讲解页 -->"))  # main 上没有 ly
        for x in ("decide", "hero", "ly-"):
            self.assertNotIn(x, out)
        self.assertIn('<section class="ask">\n<h2', out)
        self.assertEqual(out.count("<section"), out.count("</section>"))

    def test_details_after_ask_is_outside_card(self):
        out = page(HEAD + "<details><summary>细看</summary>\n\n## 依据\n\n" + TIME + "\n</details>\n")
        self.assertLess(out.index("</section>"), out.index("<details>"))

    def test_fence_example_and_unclosed_and_unknown(self):
        self.assertIn("::: 对比", page("```\n::: 对比\n:::\n```\n"))
        self.assertIn("<p>尾巴</p>", page("::: 没这个\n尾巴\n"))
        self.assertIn("ly-time", page("::: 时间条\n- 甲：乙\n"))
        self.assertIn("ly-time", page("> ::: 时间条\n> - 甲：乙\n> :::\n"))

    def test_unclosed_in_list_keeps_following_text(self):
        out = page("1. 一\n   ::: 时间条\n   - a：b\n2. 二\n\n正文别丢\n\n## 后面\n\n::: 对比\n### 甲\n- x\n:::\n\n末尾\n")
        for w in ("二", "正文别丢", "后面", "甲", "末尾"):
            self.assertIn(w, out)
        out = page("::: 时间条\n- a：b\n\n::: 对比\n### 甲\n- x\n:::\n\n末尾\n")  # 前一段忘了收尾，后一段照常
        self.assertEqual((out.count("ly-time"), out.count("ly-side"), out.count("末尾")), (1, 1, 1))

    def test_fence_inside_layout_may_contain_marker(self):
        out = page("::: 对比\n### 甲\n```\n:::\n```\n### 乙\n- x\n:::\n\n末尾\n")
        self.assertEqual((out.count('class="ly-side"'), out.count("<p>末尾</p>")), (2, 1))

    def test_fence_in_list_and_inline_triple_backticks(self):
        for body in ("- ```\n  a\n  ```", "```x``` 说明", "- ```\n  :::\n  ```"):
            out = page(f"::: 对比\n### 甲\n{body}\n### 乙\n- x\n:::\n\n末尾\n")
            self.assertEqual((out.count('class="ly-side"'), out.count("<p>末尾</p>")), (2, 1), body)
            self.assertTrue(out.rstrip().endswith("<p>末尾</p>"), body)

    def test_colon_in_time_and_url_is_not_label(self):
        out = page(TIME.replace("都停了：先等 60 秒", "12:30 到港") + VS.replace("组长：停了", "https://a.com/x"))
        self.assertNotIn('class="k">12<', out)
        self.assertIn('<span class="v">https://a.com/x</span>', out)
        self.assertIn('<div class="k">12:30 到港</div>', page(TIME.replace("都停了", "12:30 到港")))

    def test_separators_inside_code_are_kept(self):
        self.assertIn("<code>a | b</code>", page(TIME.replace("先等 60 秒", "跑 `a | b`")))
        self.assertEqual(layout.ask_parts("目录：`a/b`（建议）/ `c`"), ("目录", ["a/b（建议）", "c"], ""))

    def test_source_html_is_escaped_in_safe_mode(self):
        evil = '<img src=x onerror=alert(1)>'
        md = (HEAD.replace("合并：", f'合"并{evil}：') + VS.replace("停了", evil).replace("以前：乱", "以前" + evil) + TIME.replace("亮灯", evil)
              + ROW.replace("乙", 'x" onerror="1') + PINS.replace("点这里", evil))
        out = page(md, allow_html=False)
        self.assertNotIn("<img src=x", out)
        self.assertNotIn('" onerror="1', out)


class TestCheckScript(unittest.TestCase):
    def fails(self, md, name="#D 样例 · 方案.md"):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "图").mkdir()
            for f in "ab":
                (Path(d) / "图" / f"{f}.png").write_bytes(b"x")
            p = Path(d) / name
            p.write_text(md, encoding="utf-8")
            return [n for n, ok, _ in check_page.check(p) if not ok]

    def test_new_style_page_passes(self):
        self.assertEqual(self.fails(HEAD + VS + PINS + TIME + ROW), [])

    def test_plan_without_layout_fails(self):
        self.assertEqual(self.fails(HEAD), ["用了版式"])

    def test_column_names_as_headings_fail(self):
        self.assertEqual(self.fails(HEAD.replace("停下来了才提醒你", "结论") + VS), ["大标题就是结论"])
        self.assertEqual(self.fails(HEAD + "## 改前 / 改后\n\n" + VS), ["大标题就是结论"])
        self.assertEqual(self.fails(HEAD + VS + "<details><summary>细看</summary>\n\n## 背景\n\n话\n\n</details>\n"), [])  # 折叠里不管

    def test_ticket_page_keeps_old_form(self):
        self.assertEqual(self.fails("<!-- 讲解页 -->\n# #D 样例 · 方案\n\n- **本单问题**：错\n\n## 结论\n\n话\n\n## 要你拍的事\n\n无\n"), [])

    def test_broken_layouts_fail(self):
        for bad in (VS.replace(":::\n", "", 1)[:0] + VS[:-4], "::: 对照\n话\n:::\n", VS.split("### 现在")[0] + ":::\n", PINS.replace("{1,2,30.5,40}", ""),
                    PINS.replace("{1,2,30.5,40}", "{80,2,30,40}"), PINS.replace("没框的一条", "框写错{1,2,3}"), "1. 一\n   ::: 时间条\n   - a：b\n2. 二\n\n" + VS, "::: 时间条\n没有列表\n:::\n", ROW.replace("![乙](图/b.png)\n", "")):
            self.assertEqual(self.fails(HEAD + bad), ["版式写对了"], bad)

    def test_ask_that_cannot_become_buttons_fails(self):
        for bad in ("合并：合/不合", "合并：合（建议）/ " + "很长" * 12):
            self.assertEqual(self.fails(HEAD.replace("合并：**合（建议）** / 先不合 —— 已经做完。", bad) + VS), ["版式写对了"], bad)
        for ok in ("看一遍 docs/a.md", "重开手机 App"):
            self.assertEqual(self.fails(HEAD.replace("合并：**合（建议）** / 先不合 —— 已经做完。", ok) + VS), [], ok)

    def test_mentioning_ticket_word_does_not_skip_layout_rule(self):
        self.assertEqual(self.fails(HEAD + "这和本单问题无关。\n"), ["用了版式"])

    def test_template_only_fails_on_placeholders(self):
        names = [n for n, ok, _ in check_page.check(ROOT / "skills/explainer-page/assets/template.md") if not ok]
        self.assertNotIn("用了版式", names)
        self.assertNotIn("大标题就是结论", names)


if __name__ == "__main__":
    unittest.main()
