"""mirror_ui_model 单测：菜单 HTML 转义 / 当前项打勾 / 忙时置灰 / 切换中；整页脚本语法；样式约束。纯函数段用 node 直接跑。"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_model_switch as sw  # noqa: E402
import tower_app.features.web.chat.mirror_ui_model as um  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
from tests import claude_models_env as cenv  # noqa: E402

setUpModule = cenv.module()

NODE = shutil.which("node")


def pure_js():
    m = re.search(r"var MMD=.*?\n(// mm-pure:begin.*?// mm-pure:end)", um.MODEL_JS, re.S)
    return "var MMD=" + um.data() + ";\n" + m.group(1)


def run_node(expr, data=None):
    """在 node 里执行纯函数段后求值 expr（JSON 输出）。"""
    code = pure_js() + f"\nconsole.log(JSON.stringify({expr}))"
    r = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=20)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "no node")
class TestPure(unittest.TestCase):
    def test_current_item_marked_in_each_group(self):
        h = run_node('mmHtml("claude",mmCur("claude",{model:"Sonnet 5.5",effort:"high"}),"空闲",null,null)')
        items = re.findall(r'<button[^>]*data-k="(\w+)" data-v="(\w+)"[^>]*>', h)
        self.assertEqual([v for _, v in items], ["opus", "fable", "sonnet", "haiku", "low", "medium", "high", "xhigh", "max"])
        checked = re.findall(r'aria-pressed="true" data-k="(\w+)" data-v="(\w+)"', h)
        self.assertEqual(checked, [("model", "sonnet"), ("effort", "high")])
        self.assertEqual(h.count("✓"), 2)

    def test_unknown_current_has_no_tick(self):
        h = run_node('mmHtml("claude",mmCur("claude",{model:"未知",effort:null}),"空闲",null,null)')
        self.assertEqual(h.count("✓"), 0)
        h = run_node('mmHtml("claude",mmCur("claude",null),"空闲",null,null)')
        self.assertEqual(h.count("✓"), 0)

    def test_variant_suffix_still_matches(self):
        self.assertEqual(run_node('mmCur("claude",{model:"Opus 5.5 (1M context)",effort:"XHigh"})'), {"model": "opus", "effort": "xhigh"})
        self.assertEqual(run_node('mmCur("claude",{model:"Opus 5.50",effort:"x"})'), {"model": "", "effort": ""})

    def test_busy_allows_picking_and_confirm_state_still_blocked(self):
        """在忙（含状态认不出）不再置灰：选了就切，切不了的排队；只有「等确认」必须先去处理确认框。"""
        for st in ("在跑", "", "未知"):
            h = run_node(f'mmHtml("claude",mmCur("claude",{{model:"Opus 5.5",effort:"low"}}),{json.dumps(st)},null,null)')
            self.assertEqual(h.count(" disabled"), 0, st)
        h = run_node('mmHtml("claude",mmCur("claude",null),"等确认",null,null)')
        self.assertEqual(h.count(" disabled"), 9)
        self.assertIn("确认框", h)
        for st in ("空闲", "做完"):
            self.assertEqual(run_node(f'mmHtml("claude",mmCur("claude",null),{json.dumps(st)},null,null)').count(" disabled"), 0)

    def test_queued_marks_only_the_chosen_item_and_never_looks_applied(self):
        """待生效只标在选的那一项上，且不用 ✓：按钮不和「已生效」混在一起。"""
        pend = {"items": [{"kind": "model", "value": "opus", "state": "queued", "error": ""}], "when": "next-turn"}
        h = run_node(f'mmHtml("claude",mmCur("claude",{{model:"Sonnet 5.5",effort:"high"}}),"在跑",{json.dumps(pend)},null)')
        self.assertEqual(h.count("待生效"), 1)
        pressed = re.findall(r'aria-pressed="true" data-k="(\w+)" data-v="(\w+)"', h)
        self.assertEqual(pressed, [("model", "sonnet"), ("effort", "high")])  # 打勾仍只反映已生效的值
        self.assertEqual(h.count("✓"), 2)
        self.assertIn("已排队，等这一轮跑完生效", h)
        self.assertIn('class="mm-s queued"', h)

    def test_queued_effort_marks_effort_only(self):
        pend = {"items": [{"kind": "effort", "value": "max", "state": "queued", "error": ""}], "when": "next-turn"}
        h = run_node(f'mmHtml("claude",mmCur("claude",{{model:"Opus 5.5",effort:"low"}}),"在跑",{json.dumps(pend)},null)')
        self.assertEqual(h.count("待生效"), 1)
        self.assertRegex(h, r'data-k="effort" data-v="max"[^>]*>.*?待生效')  # 标在 max 那一项上

    def test_two_queued_kinds_both_shown(self):
        pend = {"items": [{"kind": "model", "value": "opus", "state": "queued", "error": ""},
                          {"kind": "effort", "value": "high", "state": "queued", "error": ""}], "when": "next-turn"}
        h = run_node(f'mmHtml("claude",mmCur("claude",null),"在跑",{json.dumps(pend)},null)')
        self.assertEqual(h.count("待生效"), 2)
        self.assertIn("模型 opus", h)
        self.assertIn("思考 high", h)
        self.assertIn("取消待切换", h)

    def test_failed_pending_is_shown_as_error(self):
        pend = {"items": [{"kind": "effort", "value": "high", "state": "failed", "error": "Opus 5.5 不支持档位 high"}], "when": "now"}
        h = run_node(f'mmHtml("claude",mmCur("claude",null),"空闲",{json.dumps(pend)},null)')
        self.assertIn("待切换没成功", h)
        self.assertIn("不支持", h)
        self.assertIn('class="mm-s err"', h)
        self.assertEqual(h.count("待生效"), 0)  # 失败的不算待生效

    def test_switching_in_flight_disables(self):
        h = run_node('mmHtml("claude",mmCur("claude",null),"空闲",{items:[],when:"next-turn",inflight:1},null)')
        self.assertIn("切换中…", h)
        self.assertEqual(h.count(" disabled"), 9)  # 请求在飞：暂时都点不了，避免连点

    def test_error_message_shown_and_items_enabled(self):
        h = run_node('mmHtml("claude",mmCur("claude",null),"空闲",null,"没生效：终端没有确认切换")')
        self.assertIn("没生效", h)
        self.assertIn('class="mm-s err"', h)
        self.assertEqual(h.count(" disabled"), 0)

    def test_message_is_escaped(self):
        h = run_node('mmHtml("claude",mmCur("claude",null),"空闲",null,"<img src=x onerror=alert(1)>&\\"\'")')
        self.assertNotIn("<img", h)
        self.assertIn("&#60;img", h)
        self.assertEqual(run_node('mmEsc("<a href=\\"x\\">&\'")'), "&#60;a href=&#34;x&#34;&#62;&#38;&#39;")

    def test_labels_escaped_even_if_constants_change(self):
        code = pure_js().replace('"label": "Opus 5.5"', '"label": "<b>Opus</b>"')
        r = subprocess.run([NODE, "-e", code + '\nconsole.log(mmHtml("claude",mmCur("claude",null),"空闲",null,null))'], capture_output=True, text=True)
        self.assertNotIn("<b>Opus</b>", r.stdout)
        self.assertIn("&#60;b&#62;Opus", r.stdout)

    def test_codex_menu_uses_codex_lists_and_matches_footer_names(self):
        h = run_node('mmHtml("codex",mmCur("codex",{model:"GPT-6.1 Terra",effort:"low"}),"空闲",null,null)')
        vals = re.findall(r'data-v="([^"]+)"', h)
        self.assertEqual(vals, ["gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "low", "medium", "high", "xhigh", "max"])
        self.assertEqual(re.findall(r'aria-pressed="true" data-k="(\w+)" data-v="([^"]+)"', h), [("model", "gpt-6.1-terra"), ("effort", "low")])
        self.assertEqual(run_node('mmCur("codex",{model:"GPT-6.1-Terra"}).model'), "gpt-6.1-terra")  # 会话记录里的写法
        self.assertEqual(run_node('mmCur("codex",{model:"Opus 5.5"}).model'), "")

    def test_done_text_says_when_it_takes_effect(self):
        for d, want in (({"kind": "effort", "effort": "high", "next": True}, "思考档位已切换为 high，下一句起用"),
                        ({"kind": "effort", "effort": "high", "next": False}, "思考档位已切换为 high"),
                        ({"kind": "model", "model": "Opus 5.5"}, "模型已切换为 Opus 5.5"),
                        ({"kind": "model", "model": "GPT-6-Luna", "next": True, "warn": "没能还原"}, "模型已切换为 GPT-6-Luna，下一句起用。没能还原"),
                        ({"kind": "model", "model": "Opus 5.5", "same": True}, "已经是 Opus 5.5")):
            self.assertEqual(run_node(f"mmDone({json.dumps(d)})"), want)

    def test_max_marked_session_only(self):
        h = run_node('mmHtml("claude",mmCur("claude",null),"空闲",null,null)')
        self.assertEqual(h.count("仅本会话"), 1)


DOM = """
var now=1e6,posts=[],on={},ringOn={};Date.now=function(){return now};
var box={hidden:true,addEventListener:function(k,g){on[k]=g},querySelector:function(){return null}};
var ctxr={addEventListener:function(k,g){ringOn[k]=g},setAttribute:function(){},removeAttribute:function(){}},t=null,f={dataset:{}},note={},P="w1:p1",innerWidth=402,innerHeight=874;
var LAST={status:"在跑",status_line:{runtime:"claude",model:"Opus 5.5",effort:"low"}},hooks=[],mounts=[];
var document={createElement:function(){return box},body:{appendChild:function(){}},addEventListener:function(){},contains:function(){return true}};
function $(id){return id==="ctxr"?ctxr:null}function modelbar(){}function ring(){}
function fetch(u,o){if(o&&o.method==="POST")posts.push(o.body);return new Promise(function(){})}
function hit(sel,el){return{button:0,target:{closest:function(s){return s===sel?el:null}},stopPropagation:function(){},preventDefault:function(){}}}
var item=hit(".mm-i",{dataset:{k:"model",v:"sonnet"},disabled:false});
"""


@unittest.skipUnless(NODE, "no node")
class TestTapOpensOnly(unittest.TestCase):
    """手机上点圆环卡片里的「模型」：手指抬起就弹出菜单，紧跟着的合成点击会落在刚弹出来的菜单上——不能当成选了那一项，也不能当成点了空白处。"""

    def run_js(self, tail):
        js = DOM + um.fill(um.MODEL_JS) + '\nmounts.forEach(function(g){g()});ringOn.pointerup(hit("[data-mm]",{}));' + tail
        r = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        return json.loads(r.stdout)

    def test_ghost_click_neither_picks_nor_closes(self):
        self.assertEqual(self.run_js('on.mousedown({target:box});on.click(item);console.log(JSON.stringify([posts,box.hidden]))'), [[], False])

    def test_a_new_press_counts_however_fast(self):
        """真点击一定先有新的一次按下：手再快也不能吞。"""
        self.assertEqual(self.run_js('on.pointerdown();on.click(item);console.log(JSON.stringify([posts,box.hidden]))'), [['{"model":"sonnet"}'], False])
        self.assertEqual(self.run_js('on.pointerdown();on.mousedown({target:box});console.log(JSON.stringify([posts,box.hidden]))'), [[], True])


class TestConstants(unittest.TestCase):
    def test_menu_data_matches_server_whitelist(self):
        d = json.loads(um.data())
        self.assertEqual([m["id"] for m in d["claude"]["models"]], [m["id"] for m in sw.models("claude")])
        self.assertEqual(d["claude"]["efforts"], list(sw.EFFORTS))
        self.assertEqual(d["idle"], list(sw.IDLE))
        self.assertTrue(all(sw.parse({"model": m["id"]}, "claude") for m in d["claude"]["models"]))
        self.assertTrue(all(sw.parse({"model": m["id"]}, "codex") for m in d["codex"]["models"]))
        self.assertTrue(all(sw.parse({"effort": e}, "codex") for e in d["codex"]["efforts"]))

    def test_labels_are_shown_names(self):
        self.assertEqual([m["label"] for m in sw.models("claude")], ["Opus 5.5", "Fable 5.2", "Sonnet 5.5", "Haiku 5.5"])


@unittest.skipUnless(NODE, "no node")
class TestPageWiring(unittest.TestCase):
    def test_every_script_in_page_passes_node_check(self):
        scripts = re.findall(r"<script[^>]*>(.*?)</script>", um.fill(ui.JS), re.S)
        self.assertTrue(scripts)
        for i, s in enumerate(scripts):
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "s.js"
                p.write_text(s, encoding="utf-8")
                r = subprocess.run([NODE, "--check", str(p)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, f"script {i}: {r.stderr[:300]}")

    def test_menu_js_and_css_are_in_the_session_page(self):
        self.assertIn("function mmPick(", ui.JS)
        self.assertIn('"/model"', ui.JS)
        self.assertIn(".mm-p{", ui.CSS)
        self.assertNotIn("__MM__", um.fill(ui.JS))
        self.assertIn('"label": "Opus 5.5"', um.fill(ui.JS))

    def test_ring_card_model_row_is_an_entry_point(self):
        self.assertIn("class='ctxm' data-mm='1'", ui.JS)

    def test_ring_card_shows_the_same_values_as_the_status_bar(self):
        """手机上只有圆环卡片能看到模型和档位：切完要跟状态行一样立刻变，不等下一条回复。"""
        import tower_app.features.web.chat.mirror_ui_ring as ring
        seg = ring.RING_JS[ring.RING_JS.index("function H(s)"):ring.RING_JS.index("function gt(d)")]
        d = '{model:"Opus 5.5",effort:"low"}'
        for last, want in (("", "Opus 5.5 · low"), ("var LAST={};", "Opus 5.5 · low"), ("var LAST={status_line:null};", "Opus 5.5 · low"),
                           ('var LAST={status_line:{model:"Sonnet 5.5",effort:"high"}};', "Sonnet 5.5 · high"),
                           ('var LAST={status_line:{model:"",effort:"high"}};', "Opus 5.5 · high")):
            r = subprocess.run([NODE, "-e", f"{last}{seg};console.log(md({d}))"], capture_output=True, text=True, timeout=20)
            self.assertIn(want, r.stdout, (last, r.stderr))
        pick = ui.JS[ui.JS.index("function mmPick("):ui.JS.index("function mmDeco(")]
        self.assertIn("if(LAST.ring)ring(LAST.ring)", pick)

    def test_css_uses_theme_variables_not_literals(self):
        self.assertFalse(re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", um.MODEL_CSS))

    def test_touch_targets_at_least_40px(self):
        self.assertIn("min-height:40px", um.MODEL_CSS)
        self.assertIn(".mm-i{min-height:48px}", um.MODEL_CSS)  # 窄屏更大

    def test_no_idle_animation(self):
        self.assertNotIn("animation", um.MODEL_CSS)
        self.assertNotIn("transition", um.MODEL_CSS)

    def test_dynamic_values_only_via_escape(self):
        """菜单里所有来自变量的文字都走 mmEsc；不许有 innerHTML 拼接 msg 之外的未转义变量。"""
        seg = re.search(r"// mm-pure:begin(.*?)// mm-pure:end", um.MODEL_JS, re.S).group(1)
        self.assertIn("mmEsc(top[1])", seg)
        self.assertIn("mmEsc(label)", seg)
        self.assertIn("mmEsc(v)", seg)


if __name__ == "__main__":
    unittest.main()
