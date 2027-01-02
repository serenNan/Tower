"""番茄钟（网页版）：设置分区、右上角浮层、休息遮罩、跨页状态与纯函数状态机。
状态机拆在 mirror_ui_pomodoro_core.py 里，能被 node 直接跑，所以这里既测 Python 四件套的接线，也测 JS 行为。
"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tests.jsguard as jsguard  # noqa: E402

# 番茄钟两个模块在 3.8+ 都能导；nav/settings 牵扯全站，放 _nav()/_stg() 里按需导，
# 这样浏览器回归能在只装了 playwright 的 venv 里单独跑。
import tower_plugins.pomodoro.mirror_ui_pomodoro as pomo  # noqa: E402
import tower_plugins.pomodoro.mirror_ui_pomodoro_core as core  # noqa: E402


def _nav():
    try:
        import tower_app.features.web.core.mirror_nav as m
        m.tabs("/")
        return m
    except Exception as e:  # pragma: no cover - 老解释器/缺依赖
        raise unittest.SkipTest(f"mirror_nav 起不来: {e}")


def _stg():
    try:
        import tower_app.features.web.core.mirror_settings as m
        m.inject("<html><head></head><body></body></html>")
        return m
    except Exception as e:  # pragma: no cover
        raise unittest.SkipTest(f"mirror_settings 起不来: {e}")


NODE = shutil.which("node")


def _rules(css, sel):
    """取某个选择器的所有声明块（基础规则在前，@media 里的同名规则依次跟后）。"""
    import re
    return [b for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
            if s.strip().endswith(sel) or f", {sel}" in s or f",{sel}" in s]


# 只能看选择器完全等于它的规则：_rules 的后缀匹配会把 float 版本一起串来，基础值就被盖掉了。
def _exact(css, sel):
    import re
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [b for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if s.strip() == sel]


def _decl(rules, prop):
    """取某条声明的值，没有就是 None（只断言数值，不绑整串 CSS；同名多条取最后一条生效的）。"""
    import re
    got = [v for v in (re.findall(rf"(?:^|;)\s*{prop}\s*:\s*([^;]+)", b) for b in rules) if v]
    return got[-1][-1].strip() if got else None

# node 里跑状态机：把纯函数块 + 用例拼成一个脚本，输出 JSON 结果。
HARNESS = r"""
var P = globalThis.PomoCore, out = [];
function t(name, fn) { try { out.push([name, !!fn()]) } catch (e) { out.push([name, 'ERR ' + e.message]) } }
%s
process.stdout.write(JSON.stringify(out));
"""


def run_js(body):
    """-> [(name, True/False/错误串)]；没 node 时跳过由调用方处理。"""
    src = core.CORE_JS + (HARNESS % body)
    r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError(r.stderr[-800:])
    return [(n, v if isinstance(v, str) else v) for n, v in json.loads(r.stdout)]


class TestPanel(unittest.TestCase):
    def test_three_fields_with_defaults_and_ranges(self):
        for k, lo, hi, d in (("work", 1, 90, 25), ("rest", 1, 30, 5), ("idle", 3, 60, 5)):
            self.assertIn(f'data-pomo="{k}"', pomo.PANEL)
            self.assertIn(f'min="{lo}" max="{hi}"', pomo.PANEL)
            self.assertIn(f'value="{d}"', pomo.PANEL)

    def test_panel_says_next_round(self):
        self.assertIn("下一轮生效", pomo.PANEL)

    def test_panel_mounted_in_settings(self):
        stg = _stg()
        nav = _nav()
        self.assertIn("番茄钟", stg.PANEL)
        self.assertIn('data-pomo="work"', stg.PANEL)
        self.assertIn(".stg-pomo{", nav.tabs("/"))
        # 放在设置左侧的「专注」分类里，不和外观项混在一起
        focus = stg.PANEL.split('<section data-cat="focus"', 1)[1].split("</section>", 1)[0]
        self.assertIn("番茄钟", focus)
        self.assertNotIn("字体大小", focus)

    def test_phone_session_page_moves_the_dot_into_more_menu(self):
        """手机会话页顶栏留给标题：圆点收起来，面板里要有开始/暂停，不然没地方启动。"""
        self.assertIn('class="tn-pomo-pgo" data-pomo-act="toggle"', pomo.HTML)
        self.assertIn(".tn-pomo-pgo{display:none!important}", pomo.CSS)
        self.assertIn(':has(.mproxy[data-m="pomo"]) .tn-pomo[data-host="sw"]', pomo.CSS)

    def test_local_storage_keys(self):
        for k in ("tn-pomo-work", "tn-pomo-rest", "tn-pomo-idle"):
            self.assertIn(k, pomo.JS)
        self.assertIn("localStorage", pomo.JS)
        self.assertEqual(pomo.JS.count("try{"), pomo.JS.count("catch("))


class TestMount(unittest.TestCase):
    def test_nav_carries_overlay_and_mini(self):
        nav = _nav()
        h = nav.tabs("/")
        self.assertIn('id="tnPomo"', h)
        self.assertIn('id="tnPomoMask"', h)
        self.assertIn("跳过休息", h)
        # 胶囊的定位只两处：在顶栏里就跟着 flex 走（margin-left:auto 推到最右），
        # 只有没有 Tower 顶栏的页（/task）才 position:fixed 浮到右上。
        self.assertNotIn(".tn-pomo{position:fixed", h)
        self.assertIn('.tn-pomo[data-host="float"]{position:fixed', h)
        self.assertIn(".tn-pomo-mask{position:fixed", h)

    def test_mini_needs_a_popover_for_controls(self):
        # 常驻只显示 左图标 + mm:ss，重置/跳过休息收进小弹出（默认隐藏），开始/暂停是左图标一键。
        self.assertIn('class="tn-pomo-main"', pomo.HTML)
        self.assertIn('id="tnPomoPop"', pomo.HTML)
        self.assertIn('id="tnPomoPop" hidden', pomo.HTML)
        self.assertIn('data-pomo-act="toggle"', pomo.HTML)
        self.assertIn('data-pomo-act="reset"', pomo.HTML)
        self.assertIn("openPop", pomo.JS)
        # 胶囊在标题右边（页面左侧），小弹出往右、往下展开（left:0 + top:100%），不会被窗口右边裁；
        # 只有浮在右上角的 /task 反向往左展开（right:0）。
        pop = _exact(pomo.CSS, ".tn-pomo-pop")
        self.assertEqual(_decl(pop, "left"), "0")
        self.assertEqual(_decl(pop, "top"), "calc(100% + 6px)")
        self.assertEqual(_decl(pop, "z-index"), "42")
        self.assertIsNone(_decl(pop, "right"))
        fl = _exact(pomo.CSS, '.tn-pomo[data-host="float"] .tn-pomo-pop')
        self.assertEqual(_decl(fl, "left"), "auto")
        self.assertEqual(_decl(fl, "right"), "0")

    def test_mini_sits_right_after_the_page_title(self):
        # 胶囊紧贴标题右边：插在标题节点后面，而不是顶栏末尾（appendChild）——那是之前的右下角位置。
        self.assertIn("insertAdjacentElement('afterend',mini)", pomo.JS)
        self.assertNotIn("a.el.appendChild(mini)", pomo.JS)
        self.assertIn("margin:0 auto 0 0", pomo.CSS)  # 贴左边，余量给右边控件
        # 四种锚点：会话页会话名 .nm、窄屏 .swwrap、一级页 .ttl、额度页 qh 的 h1；都没有才浮起来。
        self.assertIn("head.querySelector('.hl')", pomo.JS)
        self.assertIn("bar.querySelector('.ttl')", pomo.JS)
        self.assertIn("qh.querySelector('h1')", pomo.JS)
        self.assertIn("addEventListener('resize'", pomo.JS)

    def test_title_yields_room_but_mini_stays_visible(self):
        """标题长时把余量让给胶囊，胶囊自己 flex:none 不被挤掉；.hl 的 overflow:hidden 会裁弹出面板，只在有胶囊时放开。"""
        self.assertIn(".bar:has(>.tn-pomo)>.ttl,.bar:has(>.tn-pomo)>.swwrap{flex:0 1 auto;min-width:0}", pomo.CSS)
        self.assertIn(".head .hl>.tn-pomo{flex:none}", pomo.CSS)
        self.assertIn(".head .hl:has(>.tn-pomo){overflow:visible}", pomo.CSS)
        self.assertIn("text-overflow:ellipsis", pomo.CSS)

    def test_mini_clears_bottom_chrome_on_mobile(self):
        # 手机右上角不再摆设置齿轮：浮着的胶囊只按 .wlg 实际位置算 right，默认靠右 10px。
        self.assertIn('.tn-pomo[data-host="float"]{position:fixed;top:calc(env(safe-area-inset-top) + 13px);right:10px;', pomo.CSS)
        self.assertNotIn("right:56px", pomo.CSS)
        self.assertIn("innerWidth-r.left", pomo.JS)
        self.assertNotIn("querySelector('#tnSet')", pomo.JS)
        self.assertNotIn("margin-right:50px", pomo.CSS)

    def test_mask_keeps_clear_of_notch_and_home_bar(self):
        """遮罩内边距要走安全区：刘海机（顶部）和 Home 条（底部）压住的区域不放内容。"""
        mask = _exact(pomo.CSS, ".tn-pomo-mask")
        self.assertIn("env(safe-area-inset-top)", _decl(mask, "padding"))
        self.assertIn("env(safe-area-inset-bottom)", _decl(mask, "padding"))
        # 内容比视口高（横屏矮视口）时要能滚，不能靠 place-items:center 把上面裁掉。
        self.assertEqual(_decl(mask, "overflow"), "auto")
        self.assertEqual(_decl(mask, "box-sizing"), "border-box")
        self.assertNotIn("place-items", "".join(mask))
        # flex 居中 + 子元素 margin:auto：超高时从顶部开始排，不会被裁掉一半。
        self.assertEqual(_decl(_exact(pomo.CSS, ".tn-pomo-mask-box"), "margin"), "auto")

    def test_big_clock_font_follows_viewport(self):
        """倒计时字号跟视口走：320 窄屏不用 60px 撑满边，横屏矮视口也不把说明和按钮顶出去。"""
        self.assertIn("clamp(", _decl(_exact(pomo.CSS, ".tn-pomo-big"), "font-size"))
        import re
        css = re.sub(r"/\*.*?\*/", "", pomo.CSS, flags=re.S)
        # 矮视口（手机横屏、分屏）单独的紧凑排版：藏图标、缩行距、字再小一点。
        self.assertIn("@media (max-height:430px)", css)
        short = css.split("@media (max-height:430px)", 1)[1][:400]
        self.assertIn("svg{display:none", short)
        self.assertIn(".tn-pomo-big{font-size:clamp(", short)

    def test_touch_targets_are_44px(self):
        """触屏上胶囊、面板按钮、跳过休息都要 44px 可点区（视觉细胶囊不变，靠伪元素撑）。"""
        import re
        css = re.sub(r"/\*.*?\*/", "", pomo.CSS, flags=re.S)
        coarse = css.split("@media (pointer:coarse)", 1)[1].split("@media", 1)[0]
        self.assertIn("height:44px", coarse)          # 胶囊伪元素撑出来的命中区
        self.assertIn(".tn-pomo-pop button{width:44px;height:44px", coarse)
        self.assertIn(".tn-pomo-skip{min-height:44px", coarse)
        # 胶囊本体保持细，别把顶栏撑高。
        self.assertNotIn("min-height:44px;padding:0 10px", pomo.CSS)
        # 一级页面（额度、停放的顶栏是 .qh）的开始钮本体只有 22px 宽：左借 16、右借 6 凑够 44，要压在数字那格上面才点得到。
        self.assertIn(":is(.bar,.qh)>.tn-pomo .tn-pomo-go::after{left:-16px;right:-6px;z-index:1}", coarse)
        # 手机上浮着的胶囊收成细环后，可点区也要 44px 宽。
        ring = css.split('@media (max-width:600px){.tn-pomo[data-host="float"]', 1)[1].split("@media", 1)[0]
        self.assertIn('.tn-pomo-go::after{left:50%;right:auto;width:44px;margin-left:-22px}', ring)

    def test_settings_inputs_survive_narrow_phones(self):
        """/stg 三个输入框：320 也排得下（等分 + min-width:0），触屏 44px 高、16px 字防 iOS 聚焦缩放。"""
        stg = pomo.PANEL_CSS
        self.assertIn("repeat(3,minmax(0,1fr))", stg)
        self.assertIn(".stg-pomo input{box-sizing:border-box;min-width:0", stg.replace("\n", ""))
        self.assertIn("@media (pointer:coarse){.stg-pomo input{min-height:44px;font-size:16px}}", stg)
        self.assertIn("@media (max-width:359px){.stg-pomo{grid-template-columns:1fr}}", stg)

    def test_mask_follows_visual_viewport_when_keyboard_opens(self):
        """软键盘弹起后 fixed 层还按布局视口铺，底部内容会被顶到看不见：遮罩要对齐 visualViewport。"""
        self.assertIn("window.visualViewport", pomo.JS)
        self.assertIn("vv.offsetTop", pomo.JS)
        self.assertIn("mask.style.height=Math.round(vv.height)", pomo.JS)
        # 收起键盘 / 遮罩隐藏时要还原，别把 top/height 留在半路。
        self.assertIn("mask.hidden", pomo.JS)
        self.assertIn("mask.style.top=''", pomo.JS)

    def test_keyboard_counts_as_activity(self):
        # 原话「停止移动鼠标或没有按键盘 N 秒后重新息屏」：keydown 必须跟鼠标一样唤醒 + 续期。
        for name in ("mousemove", "mousedown", "keydown", "touchstart"):
            self.assertIn(f"'{name}'", pomo.JS)
        self.assertIn("{type:'activity'}", pomo.JS)

    def test_script_in_head_via_settings_inject(self):
        page = _stg().inject("<html><head><style>p{font-size:14px}</style></head><body>x</body></html>")
        self.assertIn("mirror-pomo-core", page)
        self.assertIn('id="mirror-pomo"', page)
        self.assertLess(page.index("mirror-pomo-core"), page.index("</head>"))

    def test_mini_rebuilds_when_header_is_replaced(self):
        # 会话页切会话会整块重写顶栏（mirror_ui_ctl.py:36 的 head(d)），挂在里面的胶囊会跟着旧节点一起没了。
        # 所以留一份模板，循环里发现文档一份都没有就补回来；有的话只重新定一次位，绝不多补第二份。
        self.assertIn("TPL=mini.cloneNode(true)", pomo.JS)
        self.assertIn("document.body.appendChild(TPL.cloneNode(true))", pomo.JS)
        self.assertIn("function keepAlive()", pomo.JS)
        self.assertIn("keepAlive()}", pomo.JS)  # loop() 里每轮（节流 800ms）都查

    def test_mounted_to_body_and_dedup(self):
        # 会话页换顶栏会带进新的一份：脚本要去重、监听挂 document。
        self.assertIn("document.body.appendChild", pomo.JS)
        self.assertIn("document.addEventListener", pomo.JS)
        self.assertNotIn('getElementById("tnPomo").addEventListener', pomo.JS)

    def test_overlay_below_settings_layer(self):
        z = [int(v) for v in __import__("re").findall(r"z-index:(\d+)", pomo.CSS)]
        self.assertEqual(sorted(z), [1, 41, 42, 44])  # 开始钮的触屏范围 1（压过旁边的数字格）、手机胶囊 41、小弹出 42（要盖过会话列表 .side 的 41）、遮罩 44：都低于设置弹层 2147483000
        self.assertTrue(all(v < 2147483000 for v in z))
        # 遮罩与胶囊的定位/层级按声明数值断言，不绑整串 CSS。
        mask = _rules(pomo.CSS, ".tn-pomo-mask")
        self.assertEqual(_decl(mask, "position"), "fixed")
        self.assertEqual(_decl(mask, "z-index"), "44")
        mini = _exact(pomo.CSS, ".tn-pomo")
        self.assertEqual(_decl(mini, "position"), "relative")  # 顶栏里跟着 flex 排版
        self.assertIsNone(_decl(mini, "z-index"))
        self.assertEqual(_decl(mini, "margin"), "0 auto 0 0")  # 紧贴标题右边，余量推到右侧控件前
        floating = _exact(pomo.CSS, '.tn-pomo[data-host="float"]')
        self.assertEqual(_decl(floating, "position"), "fixed")      # 没有顶栏的页才浮起来
        self.assertEqual(_decl(floating, "z-index"), "41")
        self.assertEqual(_decl(_exact(pomo.CSS, ".tn-pomo-pop"), "z-index"), "42")

    def test_blur_only_when_visible(self):
        # blur 只在遮罩可见时开：不可见/唤醒态都关掉，靠 [hidden] + data-awake 控制。
        self.assertIn("[data-awake=\"1\"]{pointer-events:none;background:transparent;backdrop-filter:none", pomo.CSS.replace(" ", ""))
        self.assertIn(".tn-pomo-mask[hidden]{display:none}", pomo.CSS)

    def test_faded_mask_passes_through(self):
        # 淡出后整层穿透，看板照常可点；只有「跳过休息」单独留着可点。
        # 禁忌：给 .tn-pomo-mask-box 开 pointer-events——它是 88vw 宽的大块，一开就在屏幕中心留个死区。
        self.assertIn('.tn-pomo-mask[data-awake="1"] .tn-pomo-skip{pointer-events:auto;position:fixed;', pomo.CSS)
        self.assertNotIn(".tn-pomo-mask-box{pointer-events:auto", pomo.CSS.replace(" ", ""))

    def test_activity_only_exempts_skip_button(self):
        # 豁免只给「跳过休息」按钮本身，不再按遮罩框整个区域判（否则框覆盖的中间一片叫不醒）。
        self.assertIn("closest('[data-pomo-act=\"skip\"]')", pomo.JS)
        self.assertNotIn("closest('.tn-pomo-mask-box')", pomo.JS)

    def test_wake_does_not_write_state(self):
        # awakeUntil 只留内存：mousemove 每次都 save() 会让别的标签 storage 回调连坐重绘。
        self.assertIn("if(t==='activity'){render();return}", pomo.JS)
        # 落盘（才写 localStorage）的分支只看相位/轮数/deadline 有没有真变。
        self.assertIn("st.rounds!==rd", pomo.JS)

    def test_no_bare_px_font_size(self):
        import re
        left = re.findall(r"(?<![-\w])(?:font-size|font):[^;}]*?\d(?:\.\d+)?px", _stg().scale(pomo.CSS))
        self.assertEqual(left, [])
        self.assertIn("var(--fz", pomo.CSS)

    def test_does_not_touch_skin_backdrop_filter_targets(self):
        # 皮肤对 .tn/.rail/.mat/.say/.bar .ibtn 等写 backdrop-filter:none!important，遮罩类名不能落在里面。
        for banned in (".tn,", ".rail,", ".mat,", ".say,"):
            self.assertNotIn(banned, pomo.CSS)


class TestScriptGuards(unittest.TestCase):
    def test_syntax_and_no_undefined_calls(self):
        for js in jsguard.scripts(pomo.HEAD):
            self.assertEqual(jsguard.check_syntax(js), "")
            self.assertEqual(jsguard.undefined_calls(js), [])


class TestInBrowser(unittest.TestCase):
    """真实浏览器回归：淡出穿透、中心不是死区、唤醒不落盘、遮罩淡入淡回、跳过后回工作。没装 playwright 就跳过。"""

    # 变量 + 真实 CSS 都要带上，否则量不到 pointer-events / opacity 这些规则（拼在 page() 里，import 期不能用 stg）。
    VARS = ("<style>:root{--bg:#fff;--fg:#000;--line:#ccc;--mute:#888;--faint:#999;--card:#fff;"
            "--sunk:#eee;--acc:#07f;--sans:sans-serif;--mono:monospace;--fz:15px;--fz-s:13px;--sh:none}")

    def html(self, body=None):
        """body=None 时按真实页面拼一份（完整浮层 + 遮罩 + 背后一块能点的看板按钮），
        这样 elementFromPoint 才能验出「淡出后点击穿透」。"""
        if body is None:
            body = ('<button id="boardBtn" onclick="window.__boardHits=(window.__boardHits||0)+1"'
                    ' style="position:fixed;inset:0;width:100%;height:100%;border:0;'
                    'background:var(--bg);color:var(--fg);font:inherit;cursor:pointer">看板</button>' + pomo.HTML)
        return (self.VARS + pomo.CSS + "</style><script>" + core.CORE_JS + pomo.JS
                + "</script></head><body>" + body + "</body></html>")

    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
            self.pw = sync_playwright().start()
        except Exception as e:
            self.skipTest(f"no playwright: {e}")
        self.addCleanup(self.pw.stop)

    def page(self, name, body=None, query=""):
        """走 http://pomo.test 而不是 set_content：about:blank 的 origin 是 null，localStorage 用不了。"""
        try:
            b = getattr(self.pw, name).launch()
        except Exception as e:
            self.skipTest(f"no {name}: {str(e)[:60]}")
        self.addCleanup(b.close)
        ctx = b.new_context(viewport={"width": 1400, "height": 900})
        html = self.html(body)
        ctx.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html))
        pg = ctx.new_page()
        pg.goto("http://pomo.test/" + (query or ""))
        return pg

    def test_duplicate_capsule_and_mask_removed_when_idle(self):
        """退出再进会话页：head(d) 换顶栏时把服务端自带的一份胶囊+遮罩塞进来，旧的还在。idle 时也要自己清成一份。"""
        body = ('<header class="bar"><span class="ttl"></span></header>'
                '<div class="head"><div class="hl"><span class="nm" style="display:inline-block;width:80px">会话</span></div></div>'
                + pomo.HTML)
        pg = self.page("chromium", body)
        pg.wait_for_selector(".tn-pomo")
        pg.evaluate("document.querySelector('header.bar').insertAdjacentHTML('afterbegin', %r)" % pomo.HTML)
        self.assertEqual(pg.evaluate("document.querySelectorAll('.tn-pomo').length"), 2)
        pg.wait_for_function("document.querySelectorAll('.tn-pomo').length===1&&"
                             "document.querySelectorAll('.tn-pomo-mask').length===1", timeout=4000)

    def test_capsule_returns_in_the_same_frame_after_session_switch(self):
        """切会话整块换掉标题行：胶囊当场补回，不等下一轮巡检，标题不会先占满再被挤短。"""
        body = ('<div class="head"><div class="hl"><span class="nm" style="display:inline-block;width:80px">甲</span></div></div>'
                + pomo.HTML)
        pg = self.page("chromium", body)
        pg.wait_for_selector(".hl>.tn-pomo")
        got = pg.evaluate("""()=>{document.querySelector('.head').innerHTML='<div class="hl"><span class="nm" style="display:inline-block;width:80px">乙</span></div>';
const gone=document.querySelectorAll('.tn-pomo').length;document.dispatchEvent(new Event('tower-painted'));
return [gone,document.querySelectorAll('.hl>.nm+.tn-pomo').length,document.querySelectorAll('.tn-pomo').length]}""")
        self.assertEqual(got, [0, 1, 1])

    def test_head_swap_keeps_single_pomo(self):
        """会话页换顶栏（mirror_ui_ctl.head）：旧胶囊/遮罩保留、新页自带的不搬，立刻各只有 1 份（不靠 keepAlive）。"""
        import re
        from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS
        m = re.search(r"function head\(d\)\{.*?\n\[\"home\".*?\}\)\}\n", CTL_JS, re.S)
        self.assertTrue(m, "找不到 head()")
        body = '<header class="bar"><a class="x">旧</a>' + pomo.HTML + '<b class="ttl">旧标题</b></header>'
        pg = self.page("chromium", body)
        pg.wait_for_selector("#tnPomo")
        pg.evaluate("window.__old=document.querySelector('.tn-pomo');window.__oldm=document.querySelector('.tn-pomo-mask')")
        new = '<header class="bar"><a class="bk">返回</a>' + pomo.HTML + '<b class="ttl">新</b></header>'
        res = pg.evaluate("()=>{" + m.group(0) + "var d=new DOMParser().parseFromString('<body>'+%s+'</body>','text/html');head(d);"
                          "return({p:document.querySelectorAll('.tn-pomo').length,m:document.querySelectorAll('.tn-pomo-mask').length,"
                          "kp:document.querySelector('.tn-pomo')===window.__old,km:document.querySelector('.tn-pomo-mask')===window.__oldm,"
                          "bk:!!document.querySelector('header.bar .bk'),old:!!document.querySelector('header.bar .x')})}"
                          % json.dumps(new))
        self.assertEqual(res, {"p": 1, "m": 1, "kp": True, "km": True, "bk": True, "old": False})

    def test_cycle_in_chromium(self):
        pg = self.page("chromium")
        # 1 分钟工作 / 1 分钟休息，省得等 25 分钟
        pg.evaluate("localStorage.setItem('tn-pomo-work','1');localStorage.setItem('tn-pomo-rest','1');"
                    "localStorage.setItem('tn-pomo-idle','3');")  # idle 最小 3 秒
        pg.reload()
        pg.wait_for_selector("#tnPomo")
        pg.wait_for_function("document.getElementById('tnPomoTime').textContent === '01:00'")
        self.assertTrue(pg.is_hidden("#tnPomoMask"))  # 工作中不遮
        # 重置/跳过休息收在小弹出里（点数字展开）；开始/暂停是左图标一键。
        self.assertTrue(pg.is_hidden("#tnPomoPop"))
        pg.click(".tn-pomo-main")
        self.assertFalse(pg.is_hidden("#tnPomoPop"))
        pg.keyboard.press("Escape")
        pg.click(".tn-pomo-go")  # 开始，一次点完
        pg.wait_for_function("document.getElementById('tnPomoTime').textContent !== '01:00'")
        # 到点进休息：遮罩出现
        pg.wait_for_function("!document.getElementById('tnPomoMask').hidden", timeout=70000)
        self.assertEqual(pg.evaluate("document.querySelector('.tn-pomo').dataset.rest"), "1")
        # 鼠标动 → 淡出（opacity 0 + pointer-events none）
        pg.mouse.move(200, 200)
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)
        self.assertEqual(pg.evaluate("getComputedStyle(document.getElementById('tnPomoMask')).pointerEvents"), "none")
        # 不动鼠标，idle 秒后自己压回来（blur 只在可见时开）
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '0'", timeout=9000)
        # 淡出状态下也能直接点「跳过休息」（框内按钮保留 pointer-events），跳过 → 回工作并停住
        pg.mouse.move(100, 100)
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)
        pg.click('#tnPomoMask [data-pomo-act="skip"]')
        self.assertEqual(pg.evaluate("[document.querySelector('.tn-pomo').dataset.rest,"
                                     "JSON.parse(localStorage.getItem('tn-pomo-state')).phase]"), ["0", "work"])

    def test_keyboard_wakes_and_extends(self):
        """原话：停止移动鼠标或没有按键盘 N 秒后重新息屏。休息态下按键也要唤醒 + 续期。"""
        pg = self.page("chromium")
        pg.evaluate("localStorage.setItem('tn-pomo-idle','3');"
                    "var st={phase:'rest',cfg:{work:25,rest:5,idle:3},remain:272,running:true,rounds:1,"
                    "awake:false,awakeUntil:null,pending:null};st.deadline=Date.now()+272000;"
                    "localStorage.setItem('tn-pomo-state',JSON.stringify(st));")
        pg.reload()
        pg.wait_for_function("!document.getElementById('tnPomoMask').hidden", timeout=8000)
        # 不碰鼠标，只按键 → 唤醒
        pg.keyboard.press("a")
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)
        # 再一次按键 → 续期（awakeUntil 往后推；这个值只留内存，从 DOM 上读）
        first = pg.evaluate("document.getElementById('tnPomoMask').dataset.awakeUntil")
        pg.wait_for_timeout(1200)
        pg.keyboard.press("b")
        pg.wait_for_timeout(300)
        second = pg.evaluate("document.getElementById('tnPomoMask').dataset.awakeUntil")
        self.assertGreater(float(second), float(first))
        # 不再按键，idle 秒后自己压回来
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '0'", timeout=9000)
        # 再按一次又能唤醒
        pg.keyboard.press("c")
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)

    def _rest_page(self):
        """种一份休息态进 localStorage 再加载：直接看遮罩/淡出行为，不用等 1 分钟。"""
        pg = self.page("chromium")
        pg.evaluate("localStorage.setItem('tn-pomo-idle','3');"
                    "var st={phase:'rest',cfg:{work:25,rest:5,idle:3},remain:272,running:true,rounds:1,stamp:1,"
                    "awake:false,awakeUntil:null,pending:null};st.deadline=Date.now()+272000;"
                    "localStorage.setItem('tn-pomo-state',JSON.stringify(st));")
        pg.reload()
        pg.wait_for_function("!document.getElementById('tnPomoMask').hidden", timeout=8000)
        return pg

    def test_faded_mask_lets_board_clicks_through(self):
        """鼠标停屏幕中心先唤醒 → 再点中心应命中看板（不是遮罩），也不能有中心死区。"""
        pg = self._rest_page()
        cx, cy = 700, 450
        self.assertEqual(pg.evaluate(f"document.elementFromPoint({cx},{cy}).className"), "tn-pomo-big")
        pg.mouse.move(cx, cy)  # 一来就停在中心：框自己不再豁免，中心也是活动
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)
        hit = pg.evaluate(f"document.elementFromPoint({cx},{cy}).id")
        self.assertEqual(hit, "boardBtn")  # 中心穿透到看板，不是遮罩也不是框
        pg.mouse.click(cx, cy)
        self.assertEqual(pg.evaluate("window.__boardHits||0"), 1)  # 真点到了看板
        # 「跳过休息」单独保留可点：重新压回后直接点它也能退出休息
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '0'", timeout=9000)
        pg.mouse.click(cx, cy)  # 先点中心把遮罩叫醒（不靠碰框）
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)
        pg.click('#tnPomoMask [data-pomo-act="skip"]')
        self.assertEqual(pg.evaluate("JSON.parse(localStorage.getItem('tn-pomo-state')).phase"), "work")

    def test_skip_becomes_corner_bar_when_awake(self):
        """唤醒后「跳过休息」落到右下角、可见、可点、带剩余时间；遮罩压回后回到中央原位。"""
        pg = self._rest_page()
        rect = "(()=>{var r=document.querySelector('#tnPomoMask [data-pomo-act=\"skip\"]').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2,r.width,r.height]})()"
        eff = ("(()=>{var e=document.querySelector('#tnPomoMask [data-pomo-act=\"skip\"]'),o=1;"
               "while(e){o*=+getComputedStyle(e).opacity;e=e.parentElement}return o})()")
        x, y, _, _ = pg.evaluate(rect)
        self.assertLess(abs(x - 700), 120)  # 未唤醒：中央
        pg.mouse.move(300, 300)
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)
        pg.wait_for_timeout(500)  # 等淡出过渡
        x, y, w, h = pg.evaluate(rect)
        self.assertGreater(x, 700)
        self.assertGreater(y, 450)
        self.assertLess(w, 400)
        self.assertGreater(pg.evaluate(eff), 0.99)
        self.assertEqual(pg.evaluate(f"!!document.elementFromPoint({x},{y}).closest('[data-pomo-act=\"skip\"]')"), True)
        self.assertRegex(pg.evaluate("document.querySelector('#tnPomoMask [data-pomo-act=\"skip\"]').textContent"), r"跳过休息 · 剩 \d\d:\d\d")
        # 中心仍穿透到看板，没有死区
        self.assertEqual(pg.evaluate("document.elementFromPoint(700,450).id"), "boardBtn")
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '0'", timeout=9000)
        pg.wait_for_timeout(500)
        x, y, _, _ = pg.evaluate(rect)
        self.assertLess(abs(x - 700), 120)
        self.assertNotIn("剩", pg.evaluate("document.querySelector('#tnPomoMask [data-pomo-act=\"skip\"]').innerText"))
        pg.mouse.move(310, 310)
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)
        pg.wait_for_timeout(500)
        pg.click('#tnPomoMask [data-pomo-act="skip"]')
        self.assertEqual(pg.evaluate("JSON.parse(localStorage.getItem('tn-pomo-state')).phase"), "work")

    # ── 阶段二：一次点完 ──
    def _work_page(self, running=False, body=None):
        """种一份工作态（暂停或在跑）再加载。"""
        pg = self.page("chromium", body=body)
        pg.evaluate("var st={phase:'work',cfg:{work:25,rest:5,idle:3},remain:600,running:%s,rounds:0,stamp:1,"
                    "awake:false,awakeUntil:null,pending:null};st.deadline=%s;"
                    "localStorage.setItem('tn-pomo-state',JSON.stringify(st));" % (
                        "true" if running else "false", "Date.now()+600000" if running else "null"))
        pg.reload()
        pg.wait_for_selector("#tnPomo")
        return pg

    def _disk(self, pg):
        return pg.evaluate("JSON.parse(localStorage.getItem('tn-pomo-state'))")

    def test_left_icon_one_click_toggles(self):
        """点数字左边的图标：一次就开始/暂停，不展开面板。"""
        pg = self._work_page(running=False)
        pg.click(".tn-pomo-go")
        self.assertTrue(self._disk(pg)["running"])
        self.assertTrue(pg.is_hidden("#tnPomoPop"))
        pg.click(".tn-pomo-go")
        self.assertFalse(self._disk(pg)["running"])
        self.assertTrue(pg.is_hidden("#tnPomoPop"))

    def test_number_opens_panel_with_reset_and_skip_only(self):
        """点数字展开面板：只有重置/跳过休息，没有开始键；非休息相位跳过置灰。"""
        pg = self._work_page(running=False)
        pg.click(".tn-pomo-main")
        self.assertFalse(pg.is_hidden("#tnPomoPop"))
        self.assertEqual(pg.locator('#tnPomoPop [data-pomo-act="toggle"]').count(), 0)
        self.assertEqual(pg.locator('#tnPomoPop [data-pomo-act="reset"]').count(), 1)
        self.assertTrue(pg.is_disabled('#tnPomoPop [data-pomo-act="skip"]'))
        pg.click('#tnPomoPop [data-pomo-act="reset"]')  # 点了重置自动关
        self.assertTrue(pg.is_hidden("#tnPomoPop"))
        pg.click(".tn-pomo-main")
        pg.keyboard.press("Escape")
        self.assertTrue(pg.is_hidden("#tnPomoPop"))
        pg.click(".tn-pomo-main")
        pg.mouse.click(5, 5)  # 点面板外关闭
        self.assertTrue(pg.is_hidden("#tnPomoPop"))

    def test_left_icon_in_rest_skips_once(self):
        """休息相位左图标点一次 = 跳过休息，进工作并停住；面板里的跳过此时可点。"""
        pg = self._rest_page()
        pg.mouse.move(300, 300)
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)
        pg.click(".tn-pomo-main")
        self.assertFalse(pg.is_disabled('#tnPomoPop [data-pomo-act="skip"]'))
        pg.keyboard.press("Escape")
        self.assertEqual(pg.get_attribute(".tn-pomo-go", "aria-label"), "跳过休息")
        pg.click(".tn-pomo-go")
        d = self._disk(pg)
        self.assertEqual((d["phase"], d["running"]), ("work", False))

    def test_keyboard_go_and_number(self):
        pg = self._work_page(running=False)
        pg.focus(".tn-pomo-go")
        pg.keyboard.press("Enter")
        self.assertTrue(self._disk(pg)["running"])
        pg.keyboard.press("Space")
        self.assertFalse(self._disk(pg)["running"])
        pg.focus(".tn-pomo-main")
        pg.keyboard.press("Enter")
        self.assertFalse(pg.is_hidden("#tnPomoPop"))
        pg.keyboard.press("Escape")
        self.assertTrue(pg.is_hidden("#tnPomoPop"))

    def _dot_page(self):
        """会话页圆点形态：.swwrap 锚点 + 非 home 页。"""
        body = ('<div class="bar"><span class="swwrap">会话</span></div>' + pomo.HTML)
        pg = self._work_page(running=False, body=body)
        pg.wait_for_function("document.querySelector('.tn-pomo').dataset.host === 'sw'")
        return pg

    def test_dot_tap_toggles_long_press_opens_panel(self):
        """圆点：点一下=开始/暂停；长按 ≥500ms 展开面板且松手不触发开始/暂停；移动>8px 取消长按。"""
        pg = self._dot_page()
        self.assertTrue(pg.is_hidden(".tn-pomo-time"))
        box = pg.locator(".tn-pomo-go").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        pg.mouse.click(x, y)  # 点一下
        self.assertTrue(self._disk(pg)["running"])
        pg.mouse.move(x, y)
        pg.mouse.down()
        pg.wait_for_timeout(650)
        self.assertFalse(pg.is_hidden("#tnPomoPop"))  # 长按到点就展开
        pg.mouse.up()
        pg.wait_for_timeout(100)
        self.assertTrue(self._disk(pg)["running"])  # 松手没有再 toggle
        pg.keyboard.press("Escape")
        # 移动超过 8px 取消长按
        pg.mouse.move(x, y)
        pg.mouse.down()
        pg.mouse.move(x + 20, y)
        pg.wait_for_timeout(650)
        pg.mouse.up()
        self.assertTrue(pg.is_hidden("#tnPomoPop"))

    def test_skip_click_after_other_tab_ended_rest_is_noop(self):
        """跨标签竞态：另一标签刚结束休息（盘上已是工作相位），本页还显示休息；点「跳过休息」不能变成开始工作。"""
        pg = self._rest_page()
        self.assertEqual(pg.get_attribute(".tn-pomo", "data-rest"), "1")
        # 同一个同步任务里改盘并点击：不给 400ms/1s 的轮询重绘留空隙，等价于点击时本页看到的还是旧相位。
        pg.evaluate("""()=>{var s=JSON.parse(localStorage.getItem('tn-pomo-state'));
          s.phase='work';s.running=false;s.deadline=null;s.remain=1500;s.stamp=(s.stamp||0)+5;
          localStorage.setItem('tn-pomo-state',JSON.stringify(s));
          document.querySelector('.tn-pomo-go').click()}""")
        d = self._disk(pg)
        self.assertEqual((d["phase"], d["running"]), ("work", False))

    # ── 休息自然归零：遮罩不退，只给「下一轮」「暂停」 ──
    NEXT = '#tnPomoMask [data-pomo-act="next"]'
    HOLD = '#tnPomoMask [data-pomo-act="hold"]'
    MASK = "document.getElementById('tnPomoMask')"

    def _done_page(self, viewport=None):
        """种一份「休息已归零、等选择」的状态再加载。"""
        pg = self.page("chromium")
        if viewport:
            pg.set_viewport_size(viewport)
        pg.evaluate("localStorage.setItem('tn-pomo-idle','3');"
                    "localStorage.setItem('tn-pomo-state',JSON.stringify({phase:'rest',cfg:{work:25,rest:5,idle:3},remain:0,"
                    "running:false,deadline:null,rounds:2,stamp:5,awake:false,awakeUntil:null,pending:null,done:true}))")
        pg.reload()
        pg.wait_for_function(f"!{self.MASK}.hidden", timeout=8000)
        return pg

    def test_rest_done_mask_stays_and_offers_two_buttons(self):
        """动鼠标/按键/触摸都不淡出；中央只有「下一轮」「暂停」，没有「跳过休息」。"""
        pg = self._done_page()
        self.assertEqual(pg.evaluate(f"{self.MASK}.dataset.done"), "1")
        self.assertTrue(pg.is_visible(self.NEXT) and pg.is_visible(self.HOLD))
        self.assertEqual(pg.inner_text(self.NEXT).strip(), "下一轮")
        self.assertEqual(pg.inner_text(self.HOLD).strip(), "暂停")
        self.assertFalse(pg.is_visible('#tnPomoMask [data-pomo-act="skip"]'))
        for _ in range(3):
            pg.mouse.move(100, 100)
            pg.mouse.move(600, 400)
            pg.keyboard.press("a")
            pg.mouse.wheel(0, 40)
        pg.wait_for_timeout(1200)
        self.assertEqual(pg.evaluate(f"{self.MASK}.dataset.awake"), "0")
        self.assertEqual(pg.evaluate(f"getComputedStyle({self.MASK}).pointerEvents"), "auto")
        # 过了静止秒数（3s）仍不退
        pg.wait_for_timeout(3500)
        self.assertFalse(pg.evaluate(f"{self.MASK}.hidden"))
        self.assertEqual(pg.evaluate(f"{self.MASK}.dataset.awake"), "0")
        self.assertEqual(pg.evaluate("document.elementFromPoint(700,450).closest('#tnPomoMask')!==null"), True)

    def test_rest_done_next_round_starts_work_running(self):
        pg = self._done_page()
        pg.click(self.NEXT)
        pg.wait_for_function(f"{self.MASK}.hidden")
        d = self._disk(pg)
        self.assertEqual((d["phase"], d["running"], d["rounds"], d["done"]), ("work", True, 2, False))
        self.assertGreater(d["deadline"], 0)
        # 满 25 分钟从点击起开始走：一两秒内就该离开 25:00
        pg.wait_for_function("document.getElementById('tnPomoTime').textContent !== '25:00'", timeout=4000)

    def test_rest_done_pause_stays_in_work_full_time(self):
        pg = self._done_page()
        pg.click(self.HOLD)
        pg.wait_for_function(f"{self.MASK}.hidden")
        d = self._disk(pg)
        self.assertEqual((d["phase"], d["running"], d["rounds"], d["done"], d["remain"]), ("work", False, 2, False, 1500))
        self.assertEqual(pg.evaluate("document.getElementById('tnPomoTime').textContent"), "25:00")
        pg.wait_for_timeout(1200)
        self.assertEqual(pg.evaluate("document.getElementById('tnPomoTime').textContent"), "25:00")

    def test_rest_done_survives_reload(self):
        pg = self._done_page()
        pg.reload()
        pg.wait_for_function(f"!{self.MASK}.hidden", timeout=8000)
        self.assertTrue(pg.is_visible(self.NEXT) and pg.is_visible(self.HOLD))
        self.assertTrue(self._disk(pg)["done"])

    def test_rest_done_focus_stays_on_the_two_buttons(self):
        pg = self._done_page()
        inside = f"{self.MASK}.contains(document.activeElement)"
        pg.wait_for_function(inside, timeout=3000)
        self.assertEqual(pg.evaluate("document.activeElement.id"), "tnPomoMask")
        seen = set()
        for i in range(8):
            pg.keyboard.press("Shift+Tab" if i % 2 else "Tab")
            self.assertTrue(pg.evaluate(inside), f"第 {i} 次 Tab 焦点跑出遮罩")
            seen.add(pg.evaluate("document.activeElement.dataset.pomoAct"))
        self.assertEqual(seen, {"next", "hold"})
        # 键盘选「暂停」也能走通
        pg.focus(self.HOLD)
        pg.keyboard.press("Enter")
        pg.wait_for_function(f"{self.MASK}.hidden")
        self.assertFalse(self._disk(pg)["running"])

    def _live_done_page(self, extra_js=""):
        """休息还剩 1.5 秒时加载，页面活着走到 done（模拟用户正在打字时到点）；extra_js 在到点前执行。"""
        pg = self.page("chromium")
        pg.evaluate("localStorage.setItem('tn-pomo-idle','3');"
                    "localStorage.setItem('tn-pomo-state',JSON.stringify({phase:'rest',cfg:{work:25,rest:5,idle:3},remain:2,"
                    "running:true,deadline:Date.now()+2500,rounds:3,stamp:7,awake:false,awakeUntil:null,pending:null}))")
        pg.reload()
        pg.wait_for_selector("#tnPomo")
        pg.evaluate(extra_js)
        pg.wait_for_function("JSON.parse(localStorage.getItem('tn-pomo-state')).done===true", timeout=6000)
        return pg

    def test_rest_done_typing_focus_goes_to_mask_and_early_click_blocked(self):
        """打字时休息归零：焦点交给遮罩容器（不是按钮）；防误触窗口内点「下一轮」无效，过窗口后恢复。
        时间用可调偏移控制（Date.now 加 __off），不靠真实 sleep，慢机也稳。"""
        pg = self._live_done_page("var t=document.createElement('textarea');t.id='ta';document.body.appendChild(t);t.focus();"
                                  "window.__off=0;var o=Date.now;Date.now=function(){return o()+window.__off}")
        pg.evaluate("window.__off=-10000")  # DONE_AT 之后「现在」落在窗口内
        d = self._disk(pg)
        self.assertEqual((d["phase"], d["running"], d["done"]), ("rest", False, True))
        self.assertEqual(pg.evaluate("document.activeElement.id"), "tnPomoMask")
        self.assertEqual(pg.evaluate(f"{self.MASK}.getAttribute('tabindex')"), "-1")
        pg.evaluate("document.querySelector('#tnPomoMask [data-pomo-act=\"next\"]').click()")
        self.assertTrue(self._disk(pg)["done"], "防误触窗口内的点击不该生效")
        pg.evaluate("window.__off=10000")  # 越过窗口
        pg.click(self.NEXT)
        pg.wait_for_function(f"{self.MASK}.hidden")
        self.assertTrue(self._disk(pg)["running"])

    def test_rest_done_tab_cycles_between_two_buttons(self):
        pg = self._done_page()
        seen = []
        for i in range(6):
            pg.keyboard.press("Shift+Tab" if i % 2 else "Tab")
            seen.append(pg.evaluate("document.activeElement.dataset.pomoAct"))
        # 焦点起点是遮罩容器：Tab→下一轮，Shift+Tab 反向绕到「暂停」，只在两按钮间转。
        self.assertEqual(seen, ["next", "hold", "next", "hold", "next", "hold"])

    def test_rest_done_focusin_lets_higher_layer_inputs_keep_focus(self):
        """设置弹层/离线条（z-index 高于遮罩，或 role=dialog）里的输入框到点前已开着：done 后仍能聚焦；遮罩下层元素照旧被拉回。"""
        pg = self._live_done_page(
            "document.body.insertAdjacentHTML('beforeend','<div style=\"position:fixed;z-index:2147483000;top:0;left:0\"><input id=\"hi\"></div>"
            "<div role=\"dialog\"><input id=\"dlg\"></div><input id=\"low\" style=\"position:fixed;bottom:0\">')")
        for sel in ("hi", "dlg"):
            pg.evaluate(f"document.getElementById('{sel}').focus()")
            pg.wait_for_timeout(100)
            self.assertEqual(pg.evaluate("document.activeElement.id"), sel)
        pg.evaluate("document.getElementById('low').focus()")
        pg.wait_for_timeout(100)
        self.assertEqual(pg.evaluate("document.activeElement.id"), "tnPomoMask")

    HIGH_INPUTS = ("document.body.insertAdjacentHTML('beforeend','<div role=\"dialog\" style=\"position:fixed;z-index:2147483000;top:0;left:0\">"
                   "<input id=\"i1\"><input id=\"i2\"></div>')")

    def test_rest_done_tab_inside_higher_layer_not_hijacked(self):
        """设置弹层（role=dialog、高 z-index）输入框里按 Tab：走弹层自己的 Tab 序（i1→i2），不被抢进「下一轮」。"""
        pg = self._live_done_page(self.HIGH_INPUTS)
        pg.evaluate("document.getElementById('i1').focus()")
        self.assertEqual(pg.evaluate("document.activeElement.id"), "i1")
        pg.keyboard.press("Tab")
        self.assertEqual(pg.evaluate("document.activeElement.id"), "i2")

    def test_rest_done_rerender_does_not_steal_higher_layer_focus(self):
        """弹层输入框有焦点时，另一标签写状态（storage 事件）触发的重绘不能把焦点抢回遮罩。"""
        pg = self._live_done_page(self.HIGH_INPUTS)
        pg.evaluate("document.getElementById('i1').focus()")
        pg.evaluate("window.dispatchEvent(new StorageEvent('storage',{key:'tn-pomo-state'}))")
        pg.wait_for_timeout(150)
        self.assertEqual(pg.evaluate("document.activeElement.id"), "i1")
        self.assertFalse(pg.evaluate(f"{self.MASK}.hidden"))

    def test_rest_done_capsule_main_button_is_disabled_and_honest(self):
        pg = self._done_page()
        self.assertTrue(pg.is_disabled(".tn-pomo-go"))
        self.assertEqual(pg.get_attribute(".tn-pomo-go", "aria-label"), "休息结束")

    def test_rest_done_other_tab_follows_and_clears(self):
        """两个标签都显示遮罩；任一标签点选后另一个同步解除（storage 事件）。"""
        a = self._done_page()
        b = a.context.new_page()
        b.goto("http://pomo.test/")
        b.wait_for_function(f"!{self.MASK}.hidden", timeout=8000)
        a.click(self.NEXT)
        b.wait_for_function(f"{self.MASK}.hidden", timeout=4000)
        self.assertTrue(b.evaluate("JSON.parse(localStorage.getItem('tn-pomo-state')).running"))
        # 已选完后，过期标签的「暂停」不会把运行中的状态停掉
        b.evaluate("document.querySelector('#tnPomoMask [data-pomo-act=\"hold\"]').click()")
        self.assertTrue(self._disk(a)["running"])

    def test_rest_ends_naturally_into_done_and_persists(self):
        """真走一遍归零：running 的休息到点 → done 落盘（不卡 tick）、遮罩不退、轮数不变。"""
        pg = self.page("chromium")
        pg.evaluate("localStorage.setItem('tn-pomo-idle','3');"
                    "localStorage.setItem('tn-pomo-state',JSON.stringify({phase:'rest',cfg:{work:25,rest:5,idle:3},remain:2,"
                    "running:true,deadline:Date.now()+1500,rounds:3,stamp:7,awake:false,awakeUntil:null,pending:null}))")
        pg.reload()
        pg.wait_for_function("JSON.parse(localStorage.getItem('tn-pomo-state')).done===true", timeout=6000)
        d = self._disk(pg)
        self.assertEqual((d["phase"], d["running"], d["deadline"], d["rounds"]), ("rest", False, None, 3))
        pg.mouse.move(300, 300)
        pg.wait_for_timeout(1500)
        self.assertEqual(pg.evaluate(f"{self.MASK}.dataset.awake"), "0")
        self.assertTrue(pg.is_visible(self.NEXT))
        self.assertEqual(self._disk(pg)["rounds"], 3)

    def test_rest_done_fits_phone_width(self):
        pg = self._done_page({"width": 360, "height": 640})
        for sel in (self.NEXT, self.HOLD):
            box = pg.locator(sel).bounding_box()
            self.assertTrue(box["x"] >= 0 and box["x"] + box["width"] <= 360, box)
            self.assertGreaterEqual(box["height"], 30)

    def test_dot_keyboard_opens_panel(self):
        """圆点形态数字区 display:none：键盘用 ArrowDown / Shift+Enter 展开面板，Enter 仍是开始/暂停。"""
        pg = self._dot_page()
        pg.focus(".tn-pomo-go")
        pg.keyboard.press("ArrowDown")
        self.assertFalse(pg.is_hidden("#tnPomoPop"))
        pg.keyboard.press("Escape")
        self.assertTrue(pg.is_hidden("#tnPomoPop"))
        pg.keyboard.press("Shift+Enter")
        self.assertFalse(pg.is_hidden("#tnPomoPop"))
        self.assertFalse(self._disk(pg)["running"])  # 展开面板不能顺带开始
        pg.keyboard.press("Escape")
        pg.keyboard.press("Enter")
        self.assertTrue(self._disk(pg)["running"])

    def test_aria_label_has_no_countdown(self):
        """aria-label 每秒变会让读屏反复播报：不带倒计时数字。"""
        pg = self._work_page(running=True)
        pg.wait_for_timeout(1300)
        for sel in (".tn-pomo-main", ".tn-pomo-go"):
            self.assertNotRegex(pg.get_attribute(sel, "aria-label"), r"\d:\d\d")  # 轮数可以带数字，倒计时 mm:ss 不行

    def test_dot_touch_long_press_and_pointercancel(self):
        """触屏长按：touch 事件点得开面板；长按途中系统发 pointercancel（滚动/来电）要取消，且不触发开始/暂停。"""
        pg = self._dot_page()
        fire = ("(t,type)=>{var g=document.querySelector('.tn-pomo-go'),r=g.getBoundingClientRect();"
                "g.dispatchEvent(new PointerEvent(type,{bubbles:true,pointerType:'touch',isPrimary:true,"
                "clientX:r.x+r.width/2,clientY:r.y+r.height/2}))}")
        pg.evaluate(f"({fire})(0,'pointerdown')")
        pg.wait_for_timeout(650)
        self.assertFalse(pg.is_hidden("#tnPomoPop"))  # touch 长按到点展开
        pg.evaluate(f"({fire})(0,'pointerup')")
        pg.keyboard.press("Escape")
        self.assertTrue(pg.is_hidden("#tnPomoPop"))
        pg.evaluate(f"({fire})(0,'pointerdown')")
        pg.wait_for_timeout(200)
        pg.evaluate(f"({fire})(0,'pointercancel')")
        pg.wait_for_timeout(500)
        self.assertTrue(pg.is_hidden("#tnPomoPop"))  # 取消后不会再到点展开
        self.assertFalse(self._disk(pg)["running"])

    def _head_swap(self, old_body, new_body):
        import re
        from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS
        m = re.search(r"function head\(d\)\{.*?\n\[\"home\".*?\}\)\}\n", CTL_JS, re.S)
        self.assertTrue(m, "找不到 head()")
        pg = self.page("chromium", old_body)
        pg.wait_for_selector("#tnPomo")
        pg.evaluate("window.__old=document.querySelector('.tn-pomo')")
        return pg.evaluate("()=>{" + m.group(0) + "var d=new DOMParser().parseFromString('<body>'+%s+'</body>','text/html');head(d);"
                           "return({p:document.querySelectorAll('.tn-pomo').length,m:document.querySelectorAll('.tn-pomo-mask').length,"
                           "kp:document.querySelector('.tn-pomo')===window.__old,"
                           "bk:!!document.querySelector('header.bar .bk')})}" % json.dumps(new_body))

    def test_head_swap_with_pomo_after_ttl_or_swwrap(self):
        """胶囊真实位置在 .ttl 之后 / .swwrap 之后（不是 .ttl 之前）：换顶栏仍各只剩 1 份、旧的保留。"""
        want = {"p": 1, "m": 1, "kp": True, "bk": True}
        after_ttl = lambda tag: ('<header class="bar"><a class="%s">x</a><b class="ttl">标题</b>' + pomo.HTML + '</header>')
        old = after_ttl("x") % "x"
        new = '<header class="bar"><a class="bk">返回</a><b class="ttl">新</b>' + pomo.HTML + '</header>'
        self.assertEqual(self._head_swap(old, new), want)
        old = '<header class="bar"><span class="swwrap">会话</span>' + pomo.HTML + '<b class="ttl">t</b></header>'
        new = '<header class="bar"><a class="bk">返回</a><span class="swwrap">新</span>' + pomo.HTML + '<b class="ttl">新</b></header>'
        self.assertEqual(self._head_swap(old, new), want)

    def test_wake_does_not_write_state(self):
        """mousemove 唤醒只改内存：不能每次 save() 写 localStorage，连坐别的标签重绘。"""
        pg = self._rest_page()
        before = pg.evaluate("localStorage.getItem('tn-pomo-state')")
        pg.mouse.move(300, 300)
        pg.mouse.move(320, 320)
        pg.wait_for_function("document.getElementById('tnPomoMask').dataset.awake === '1'", timeout=5000)
        self.assertEqual(pg.evaluate("localStorage.getItem('tn-pomo-state')"), before)  # 盘上一字未动
        # 且唤醒不会被每 400ms 的 tick 按回去（盘上是 awake:false，同步时不能拿它盖内存态）
        pg.wait_for_timeout(1500)
        self.assertEqual(pg.evaluate("document.getElementById('tnPomoMask').dataset.awake"), "1")
        # 真动控制才落盘：点「跳过休息」后状态变了
        pg.click('#tnPomoMask [data-pomo-act="skip"]')
        self.assertEqual(pg.evaluate("JSON.parse(localStorage.getItem('tn-pomo-state')).phase"), "work")

    def test_no_registration_in_embed(self):
        """embed 页（iframe）只放内容，导航和浮层都在父页：这里不注册任何监听/定时器，也不跟父页抢写状态。"""
        pg = self.page("chromium", body="", query="?embed=1")
        pg.wait_for_timeout(400)
        self.assertFalse(pg.evaluate("!!window.__tnPomo"))
        self.assertFalse(pg.evaluate("!!localStorage.getItem('tn-pomo-state')"))


@unittest.skipUnless(NODE, "no node")
class TestStateMachine(unittest.TestCase):
    """纯函数状态机：输入 state + 事件 + now → 新 state。"""

    def check(self, body):
        for name, ok in run_js(body):
            with self.subTest(name):
                self.assertIs(ok, True)

    def test_basics(self):
        self.check(r"""
var s = P.initial({work:1, rest:1, idle:5});
t('初始 work 60 秒', function(){ return s.phase === 'work' && s.remain === 60 && !s.running });
t('格式化 mm:ss', function(){ return P.fmt(65) === '01:05' && P.fmt(0) === '00:00' && P.fmt(-5) === '00:00' });
t('start 记 deadline', function(){ s = P.reduce(s, {type:'start'}, 1000); return s.running && s.deadline === 61000 });
t('按 deadline 算剩余（睡眠补时）', function(){ return P.left(s, 31000) === 30 });
""")

    def test_phase_handover(self):
        self.check(r"""
var s = P.reduce(P.initial({work:1, rest:1}), {type:'start'}, 0);
t('到点 work→rest 且 +1 轮', function(){ s = P.reduce(s, {type:'tick'}, 60000); return s.phase === 'rest' && s.rounds === 1 && s.remain === 60 });
t('跨过两个相位也只切一次', function(){ var x = P.reduce(P.initial({work:1, rest:1}), {type:'start'}, 0); x = P.reduce(x, {type:'tick'}, 999999); return x.phase === 'rest' });
t('休息归零→停在休息相位的 done 态，不自动回 work', function(){ s = P.reduce(s, {type:'tick'}, 120000); return s.phase === 'rest' && s.done === true && !s.running && s.deadline === null && s.rounds === 1 });
""")

    def test_rest_awake(self):
        self.check(r"""
var s = P.reduce(P.reduce(P.initial({work:1, rest:1, idle:5}), {type:'start'}, 0), {type:'tick'}, 60000);
t('休息时遮罩可见', function(){ return P.view(s, 60000).overlay === true });
t('休息中 pause 无操作', function(){ s = P.reduce(s, {type:'pause'}, 60000); return s.running === true });
t('鼠标动→唤醒 idle 秒', function(){ s = P.reduce(s, {type:'activity'}, 60000); return s.awake && s.awakeUntil === 65000 });
t('唤醒后遮罩淡出', function(){ return P.view(s, 60000).overlay === false });
t('持续动会续期', function(){ s = P.reduce(s, {type:'activity'}, 62000); return s.awakeUntil === 67000 });
t('静止到期重新压暗', function(){ s = P.reduce(s, {type:'tick'}, 67000); return !s.awake && P.view(s, 67000).overlay === true });
""")

    def test_controls(self):
        self.check(r"""
var s = P.reduce(P.initial({work:1, rest:1}), {type:'start'}, 0);
t('toggle 暂停保留剩余', function(){ s = P.reduce(s, {type:'toggle'}, 20000); return !s.running && s.remain === 40 });
t('toggle 恢复从剩余续', function(){ s = P.reduce(s, {type:'toggle'}, 30000); return s.running && s.deadline === 70000 });
t('reset 回工作初始态', function(){ s = P.reduce(s, {type:'reset'}, 40000); return s.phase === 'work' && s.remain === 60 && !s.running && s.rounds === 0 });
var rr = P.reduce(P.reduce(P.reduce(P.initial({work:1, rest:1}), {type:'start'}, 0), {type:'tick'}, 60000), {type:'reset'}, 61000);
t('reset 保留已完成轮数', function(){ return rr.phase === 'work' && rr.rounds === 1 && !rr.running });
var r = P.reduce(P.reduce(P.initial({work:1, rest:1}), {type:'start'}, 0), {type:'tick'}, 60000);
var r2 = r;
t('跳过休息→回工作但停住不开始', function(){ r = P.reduce(r, {type:'skip'}, 61000); return r.phase === 'work' && !r.running && r.deadline === null && r.remain === 60 && r.rounds === 1 });
t('休息归零→done 态：遮罩仍在、不计时、轮数不变', function(){ var x = P.reduce(r2, {type:'tick'}, 120000), v = P.view(x, 120000);
  return x.phase === 'rest' && x.done && !x.running && x.deadline === null && x.rounds === 1 && v.overlay && v.done && v.text === '00:00' });
t('睡眠很久后唤醒也只落一次 done，轮数仍是 1', function(){ var x = P.reduce(r2, {type:'tick'}, 99999999); x = P.reduce(x, {type:'tick'}, 199999999); return x.done && x.rounds === 1 && x.phase === 'rest' });
""")

    def test_rest_done_choice(self):
        """休息自然归零 → done 态（遮罩不退），只认「下一轮」「暂停」两个选择。"""
        self.check(r"""
var rest = P.reduce(P.reduce(P.initial({work:1, rest:1, idle:5}), {type:'start'}, 0), {type:'tick'}, 60000);
var d = P.reduce(rest, {type:'tick'}, 120000);
t('下一轮：回 work 并立即计时满时长，轮数不变', function(){ var x = P.reduce(d, {type:'next'}, 130000);
  return x.phase === 'work' && x.running && x.deadline === 190000 && x.remain === 60 && !x.done && x.rounds === 1 && !P.view(x, 130000).overlay });
t('暂停：回 work 显示满时长、不计时，轮数不变', function(){ var x = P.reduce(d, {type:'hold'}, 130000);
  return x.phase === 'work' && !x.running && x.deadline === null && x.remain === 60 && !x.done && x.rounds === 1 && !P.view(x, 130000).overlay });
t('done 态动鼠标/按键不唤醒、不淡出', function(){ var x = P.reduce(d, {type:'activity'}, 121000);
  x = P.reduce(x, {type:'tick'}, 999999); return !x.awake && x.awakeUntil === null && P.view(x, 999999).overlay && x.done });
t('done 态 skip/reset/start/toggle/pause 都不改状态', function(){ return ['skip','reset','start','toggle','pause'].every(function(ev){
  var x = P.reduce(d, {type:ev}, 121000); return x.done && x.phase === 'rest' && !x.running && x.rounds === 1 }) });
t('非 done 时 next/hold 无效（过期标签的点击不会误开始）', function(){
  var w = P.reduce(P.initial({work:1, rest:1}), {type:'start'}, 0);
  var a = P.reduce(w, {type:'next'}, 1000), b = P.reduce(P.reduce(d, {type:'hold'}, 130000), {type:'next'}, 131000);
  return a.running && a.deadline === 60000 && a.phase === 'work' && b.phase === 'work' && !b.running });
t('done 态改配置不乱：remain 仍是 0，选完后按新配置', function(){
  var x = P.reduce(d, {type:'config', cfg:{work:2, rest:1, idle:5}}, 121000), y = P.reduce(x, {type:'next'}, 130000);
  return x.done && x.remain === 0 && y.remain === 120 && y.deadline === 250000 });
t('旧存储没有 done 字段 → 不是 done', function(){ var n = P.normalize({phase:'rest', running:true, deadline:9999, remain:10, rounds:1, cfg:{work:25, rest:5, idle:5}}, {});
  return n.done === false && P.initial({}).done === false });
t('done 态能存取还原', function(){ var n = P.normalize(JSON.parse(JSON.stringify(d)), {}); return n.done && n.phase === 'rest' && !n.running && n.deadline === null && n.remain === 0 && P.view(n, 5e9).overlay });
t('done 不会挂在工作相位/运行态上', function(){ return !P.normalize({phase:'work', done:true}, {}).done && !P.normalize({phase:'rest', running:true, done:true, deadline:5}, {}).done });
t('两标签同时到点：done 并回仍只 +1 轮', function(){
  var base = P.stamp(rest), a = P.reduce(base, {type:'tick'}, 120000), b = P.reduce(base, {type:'tick'}, 120000);
  var w = P.reconcile(P.stamp(b), P.stamp(a)); return w.done && w.rounds === 1 });
t('平手时本地已 done 压过盘上仍在跑的旧态（否则落不了盘）', function(){ var base = P.stamp(rest), a = P.reduce(base, {type:'tick'}, 120000);
  return P.reconcile(a, base).done === true });
""")

    def test_config_pending(self):
        self.check(r"""
var s = P.reduce(P.initial({work:1, rest:1}), {type:'start'}, 0);
t('运行中改配置进 pending', function(){ s = P.reduce(s, {type:'config', cfg:{work:2, rest:3, idle:6}}, 1000); return s.pending && s.pending.work === 2 && s.remain === 60 });
t('相位切换时应用 pending', function(){ s = P.reduce(s, {type:'tick'}, 60000); return s.phase === 'rest' && s.cfg.rest === 3 && !s.pending });
var i = P.initial({work:0, rest:99, idle:500});
t('配置夹回范围', function(){ return i.cfg.work === 1 && i.cfg.rest === 30 && i.cfg.idle === 60 });
var j = P.reduce(P.initial({work:1}), {type:'config', cfg:{work:40}}, 0);
t('未跑过时间→立即生效', function(){ return j.cfg.work === 40 && j.remain === 2400 });
""")

    def test_reset_and_pending_in_rest(self):
        """休息中点重置：回工作停住、轮数保留、pending 配置当场生效；运行中改的配置在休息归零时落地。"""
        self.check(r"""
var run = P.reduce(P.initial({work:1, rest:1}), {type:'start'}, 0);
var rest = P.reduce(run, {type:'tick'}, 60000);
var cfgd = P.reduce(rest, {type:'config', cfg:{work:2, rest:3, idle:6}}, 61000);
t('休息中改配置进 pending', function(){ return cfgd.pending && cfgd.pending.work === 2 && cfgd.cfg.work === 1 });
t('休息中重置：回工作停住、保留轮数、pending 生效', function(){
  var x = P.reduce(cfgd, {type:'reset'}, 62000);
  return x.phase === 'work' && !x.running && x.deadline === null && x.rounds === 1 && x.remain === 120 && x.cfg.rest === 3 && !x.pending });
t('休息归零：done 态保留 pending，选「暂停」后生效、轮数不变', function(){
  var d = P.reduce(cfgd, {type:'tick'}, 120000), x = P.reduce(d, {type:'hold'}, 121000);
  return d.done && d.pending && x.phase === 'work' && !x.running && x.deadline === null && x.rounds === 1 && x.remain === 120 && x.cfg.work === 2 && x.cfg.idle === 6 && !x.pending });
t('休息中跳过：pending 同样生效', function(){
  var x = P.reduce(cfgd, {type:'skip'}, 62000);
  return x.phase === 'work' && !x.running && x.remain === 120 && !x.pending });
""")

    def test_normalize(self):
        self.check(r"""
var n = P.normalize({phase:'rest', running:true, remain:10, deadline:9999, rounds:3, cfg:{work:25, rest:5, idle:5}}, {});
t('保留跨页状态', function(){ return n.phase === 'rest' && n.running && n.deadline === 9999 && n.rounds === 3 });
t('坏输入回落初始态', function(){ return P.normalize(null, {}).phase === 'work' && P.normalize('x', {}).remain === 1500 });
t('未运行时清 deadline', function(){ return P.normalize({running:false, deadline:5}, {}).deadline === null });
t('stamp 不是数字也能归零', function(){ return P.normalize({stamp:'x'}, {}).stamp === 0 });
""")

    def test_two_tabs_same_deadline_only_one_round(self):
        """两个标签同时到点，各自算出一次 +1 轮；按 stamp/轮数并下去只应算一轮。"""
        self.check(r"""
var base = P.reduce(P.initial({work:1, rest:1}), {type:'start'}, 0);
base = P.stamp(base);
// 两个标签从同一份盘里状态各自 tick 到点
var a = P.reduce(base, {type:'tick'}, 60000), b = P.reduce(base, {type:'tick'}, 60000);
t('两边都算出 rest 且各 +1', function(){ return a.phase === 'rest' && b.phase === 'rest' && a.rounds === 1 && b.rounds === 1 });
// A 先写：自己写下的那份就是当时的盘
var disk = P.stamp(a);
// B 后写时回读到 A（stamp 更大）→ 听 A 的，不把 A 的推进回来覆盖成自己的
t('后写的一方服从先进听的', function(){ var w = P.reconcile(P.stamp(b), disk); return w === disk });
t('合并后仍然只 +1 轮', function(){ return P.reconcile(P.stamp(b), disk).rounds === 1 });
t('不会因为两边写就变 2 轮', function(){ return P.reconcile(P.stamp(b), P.stamp(a)).rounds === 1 });
// 反向：本标签已经推进到后续相位（轮数更大），不能被落后的盘拽回去
t('轮数高的胜出', function(){ var later = P.reduce(a, {type:'tick'}, 120000); return P.reconcile(P.stamp(later), disk).rounds === 1 });
// 破盘：没有 stamp 的旧格式也不会掳乱
t('旧格式仍按轮数比', function(){ return P.reconcile({rounds:2, stamp:0}, {rounds:3}).rounds === 3 });
""")


class TestStorageLosesWrites(unittest.TestCase):
    """存盘失灵（写了又变回旧的，或干脆写不进）：到点进休息后要一路走下去，不能被旧记录拉回 0 再重算成 5 分。"""

    def seen(self, broken):
        from tests import test_mirror_nav_perf as perf
        page = TestInBrowser.html(TestInBrowser("html"))
        return perf.PerfDockLayoutTest.run_browser(self, """
await page.route('http://pomo.test/**',r=>r.fulfill({contentType:'text/html',body:%s}));
await page.addInitScript(()=>{const K='tn-pomo-state',set=Storage.prototype.setItem,old=JSON.stringify({phase:'work',cfg:{work:25,rest:5,idle:3},remain:1500,running:true,
 deadline:Date.now()+1500,rounds:3,stamp:9});set.call(localStorage,K,old);
 Storage.prototype.setItem=function(k,v){if(k!==K)return set.call(this,k,v);%s};window.oldState=old});
await page.goto('http://pomo.test/');
return await page.evaluate(()=>new Promise(done=>{const got=[],t=document.getElementById('tnPomoTime'),end=Date.now()+7000;
 const go=()=>{const v=document.querySelector('.tn-pomo').dataset.rest+' '+document.getElementById('tnPomoTime').textContent;if(got[got.length-1]!==v)got.push(v);Date.now()<end?setTimeout(go,20):done(got)};go()}));
""" % (json.dumps(page), broken))

    def check(self, broken):
        got = self.seen(broken)
        rest = [x for x in got if x.startswith("1")]
        self.assertEqual(rest, sorted(set(rest), reverse=True), got)  # 只往下走，不重来
        self.assertEqual(got[-len(rest):], rest, got)  # 进了休息就不再闪回专注
        self.assertGreaterEqual(len(rest), 3, got)

    def test_write_that_reverts_a_moment_later(self):
        self.check("set.call(this,k,v);setTimeout(()=>set.call(localStorage,K,window.oldState),50)")

    def test_write_that_never_lands(self):
        self.check("")

    def test_healthy_storage(self):
        self.check("set.call(this,k,v)")


if __name__ == "__main__":
    unittest.main()
