"""会话跳转设置：设置里三款真实样例同屏、同一组「#4 乙方 / 4」、整卡可点、预览不可跳转、
大小三档同时预览、开关只隐真入口名称、默认等于现状、触屏 44px、窄屏纵排、首屏前套用与坏数据回默认。

三款样式规则放在模块自己的 CSS（每页都随设置面板加载），预览与真入口靠同一组选择器命中：
真入口看 <html data-jsty>，预览看它自己 .wrec 上的 data-jsty —— 所以选了别款不会盖掉三张卡各自的样子。
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_waitlist as wl  # noqa: E402
import tower_app.features.web.core.mirror_nav as nav  # noqa: E402
import tower_app.features.web.core.mirror_settings as stg  # noqa: E402
import tower_app.features.web.core.mirror_ui_jumpset as js  # noqa: E402
from tests import jsguard  # noqa: E402

REAL = 'html[data-jsty="split"] .wrec:not([data-preview])'  # 真入口的命中方式（预览被 :not 排除）


def _body(src):
    """"<script…>…</script>" -> 脚本文本（无标签也原样返回）。"""
    m = re.findall(r"<script[^>]*>(.*?)</script>", src, re.S)
    return "\n".join(m) if m else src


class PanelTest(unittest.TestCase):
    def test_three_styles_listed_at_once(self):
        html = js.PANEL
        for key in ("plain", "split", "group"):
            self.assertIn(f'data-jsty="{key}"', html)
        self.assertEqual(html.count("data-preview"), 3)  # 三款同屏，不需要先点一款

    def test_same_sample_content(self):
        html = js.PANEL
        self.assertEqual(html.count("#4 乙方"), 3)  # 三款同一组内容，可横向比较
        self.assertEqual(len(re.findall(r">\s*4\s*<", html)), 3)
        self.assertNotIn("#5", html)

    def test_preview_uses_same_classes_as_spans(self):
        html = js.PANEL
        self.assertEqual(html.count('class="wrec"'), 3)
        self.assertEqual(html.count('class="wrn"'), 3)
        self.assertEqual(html.count('class="wrc"'), 3)
        self.assertNotIn("<a ", html)  # 预览不是链接，点不出跳转
        self.assertEqual(len(re.findall(r'<span[^>]*class="wrn"', html)), 3)
        self.assertEqual(len(re.findall(r'<span[^>]*class="wrc"', html)), 3)

    def test_preview_carries_its_own_style_attribute(self):
        """预览自己带 data-jsty，才能在 html 属性指向别款时仍显示它自己那一款。"""
        html = js.PANEL
        for key in ("plain", "split", "group"):
            self.assertIn(f'data-jsty="{key}"', html.split(f'class="stg-jsc" data-jsty="{key}"', 1)[1].split("</button>", 1)[0].split(">", 1)[1])

    def test_card_is_the_button(self):
        html = js.PANEL
        self.assertEqual(len(re.findall(r'<button[^>]*data-jsty=', html)), 3)  # 整款可点，点空白处也算

    def test_size_and_name_switch_present(self):
        for size in ("sm", "md", "lg"):
            self.assertIn(f'data-jsz="{size}"', js.PANEL)
        self.assertIn('data-jump-name', js.PANEL)
        self.assertIn('type="checkbox"', js.PANEL)
        self.assertIn("显示推荐名称", js.PANEL)

    def test_defaults_match_current_look(self):
        self.assertEqual(js.STYLES[0][0], "plain")
        self.assertEqual(js.SIZES[1][0], "md")
        self.assertEqual(js.DEFAULT_NAME, True)

    def test_panel_wired_into_appearance_category(self):
        look = stg.PANEL.split('data-cat="look"', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("data-jsty", look)  # 会话名直达停用时设置里也不出；恢复后仍在「外观」里，见 test_mirror_ui_bell_only
        self.assertIn(js.PANEL_CSS, stg.CSS)
        self.assertIn(_body(js.JS), stg.JS)

    def test_preview_styles_ship_on_every_page(self):
        """非会话页也要有完整三款样式：随 mirror_nav.CSS（每页都带 stg.CSS）一起走。"""
        self.assertIn(js.PANEL_CSS, nav.CSS)
        for key in ("split", "group"):
            self.assertIn(f'data-jsty="{key}"', js.PANEL_CSS)

    def test_no_dead_placeholder_in_css(self):
        css = js.PANEL_CSS
        self.assertNotIn("?", css)  # 不留无效占位选择器
        self.assertNotIn("nm", js.HEAD)  # 没有用不上的字段


class StorageTest(unittest.TestCase):
    def test_head_applies_before_paint(self):
        self.assertIn('id="mirror-jump-set"', js.HEAD)
        self.assertIn("put()", js.HEAD)  # 首屏主动套用，不靠后续事件
        page = stg.inject("<html><head><style>a{font-size:12px}</style></head><body></body></html>")
        self.assertLess(page.index("mirror-jump-set"), page.index("</head>"))
        self.assertLess(page.index("mirror-jump-set"), page.index("<body>"))  # 首屏前套用，不闪

    def test_storage_calls_guarded(self):
        text = js.JS
        for call in ("localStorage.getItem", "localStorage.setItem"):
            for m in re.finditer(re.escape(call), text):
                self.assertIn("try{", text[max(0, m.start() - 20):m.start()], call)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_syntax(self):
        for name, src in (("head", js.HEAD), ("ui", js.JS)):
            self.assertEqual(jsguard.check_syntax(_body(src)), "", name)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_bad_storage_falls_back_to_default(self):
        body = _body(js.HEAD)
        fixture = """
global.window=global;
const store={};
global.localStorage={getItem:k=>store[k]??null,setItem(k,v){store[k]=v}};
global.document={documentElement:{dataset:{},style:{setProperty(){}}},addEventListener(){}};
""" + body + """
const out=[];
for(const v of [null,'坏数据','{"s":"zz","z":"mm","n":5}','{"s":"group","z":"lg","n":false}']){
  store[%s]=v;
  window.__tnJumpSet.put();
  out.push([document.documentElement.dataset.jsty,document.documentElement.dataset.jsz,document.documentElement.dataset.jumpName].join("|"));
}
console.log(out.join("\\n"));
""" % json.dumps(js.KEY)
        r = subprocess.run(["node", "-e", fixture], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().split("\n"),
                         ["plain|md|1", "plain|md|1", "plain|md|1", "group|lg|0"])

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_fresh_load_writes_attrs_without_any_click(self):
        """首屏（head 脚本自己跑一遍）就要把默认值写上去，不等点设置。"""
        body = _body(js.HEAD)
        fixture = """
global.window=global;
global.localStorage={getItem:()=>null,setItem(){}};
global.document={documentElement:{dataset:{},style:{setProperty(){}}},addEventListener(){}};
""" + body + """
console.log([document.documentElement.dataset.jsty,document.documentElement.dataset.jsz,document.documentElement.dataset.jumpName].join("|"));
"""
        r = subprocess.run(["node", "-e", fixture], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "plain|md|1")


class EntryCssTest(unittest.TestCase):
    def test_styles_hit_real_entry_and_preview_separately(self):
        css = js.PANEL_CSS
        self.assertIn(REAL, css)  # 真入口：跟 <html data-jsty>，预览被排除
        self.assertIn('.wrec[data-jsty="split"]', css)  # 预览：跟自己那个属性，不受 html 影响
        self.assertIn('html[data-jsty="group"] .wrec:not([data-preview])', css)

    def test_plain_adds_no_box(self):
        """plain 就是改造前：不为它加边框/底色，默认外观不变。"""
        css = js.PANEL_CSS
        self.assertNotIn('data-jsty="plain"', css.replace('.wrec[data-jsty="plain"]', ""))

    def test_name_switch_only_hides_real_entry(self):
        css = js.PANEL_CSS
        hide = [r for r in css.split("\n") if 'html[data-jump-name="0"]' in r]
        self.assertEqual(len(hide), 1)
        self.assertIn("display:none", hide[0])
        self.assertIn(".wrn", hide[0])
        self.assertIn("data-preview", hide[0])  # 三张预览照样显示名称
        self.assertNotIn(".wrc", hide[0])  # 数字按钮不受影响，仍能开列表
        self.assertIn(":not([data-preview])", hide[0])

    def test_real_entry_number_unchanged(self):
        """数字按钮的文案/aria/开列表逻辑不变：样式只在 CSS 侧。"""
        recs = wl.recommend([{"line": "you", "target": "w1:p4", "id": "w1:p4", "name": "#4 乙方",
                              "min": 3, "tag": "normal", "hub": "work"}])
        self.assertIn('class="wrc" aria-label="待你指示：4 件，打开列表"', wl.render_recommend(recs, "4", False))

    def test_sizes_resize_real_entry_and_all_three_samples(self):
        css = js.PANEL_CSS
        for size in ("sm", "lg"):
            rule = css.split(f'html[data-jsz="{size}"]', 1)[1].split("\n")[0]
            self.assertIn(".wrec:not([data-preview])", rule)  # 真入口
            self.assertIn(".stg-jsc .wrec", rule)  # 三张预览同时变
        self.assertIn("min-height", css.split('html[data-jsz="lg"]', 1)[1])  # 数字热区也跟

    def test_touch_targets(self):
        css = js.PANEL_CSS + wl.WRAP_CSS
        self.assertIn("@media (pointer:coarse)", js.PANEL_CSS)
        coarse = js.PANEL_CSS.split("@media (pointer:coarse)", 1)[1].split("}", 1)[1]
        self.assertIn("min-height:44px", coarse)
        self.assertIn(".wrc{min-width:44px", wl.WRAP_CSS)  # 数字热区宽度也够

    def test_plain_touch_survives_small_size(self):
        """触屏 + 纯文字 + 小/大：字号规则特异性更高，44px 热区必须排在它后面才不被压回 26/36。"""
        css = js.PANEL_CSS
        guard = 'html[data-jsz] .wlw-rec .wrec'
        self.assertIn(guard, css)
        self.assertLess(css.index('html[data-jsz="lg"]'), css.index(guard))  # 压过 sm/lg 的字号规则
        self.assertGreater(css.index(guard), css.index('@media (pointer:coarse)'))

    def test_narrow_screen_stacks_samples(self):
        self.assertIn("@media (max-width:600px)", js.PANEL_CSS)
        self.assertIn("grid-template-columns:1fr", js.PANEL_CSS)  # 三款纵排，不横向挤

    def test_preview_pointers_go_to_card(self):
        css = js.PANEL_CSS
        self.assertIn("[data-preview] :is(.wrn,.wrc){pointer-events:none", css.replace(".stg-jsc ", ""))

    def test_real_entry_still_single_line(self):
        self.assertIn(".wrec{", wl.WRAP_CSS)
        self.assertIn("white-space:nowrap", wl.WRAP_CSS)


if __name__ == "__main__":
    unittest.main()
