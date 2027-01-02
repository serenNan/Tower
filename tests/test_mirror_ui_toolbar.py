"""顶栏图标定制：脚本语法、接线、各图标选择器与统一图标画法（拖动/右键行为靠真浏览器截图验证）。"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tower_app.features.web.chat import mirror_sessions_ui as ui, mirror_ui_toolbar as tb
from tower_plugins.browser.mirror_ui_browser import JS as BROWSER_JS
from tower_app.features.sessions.launch import mirror_ui_worktree as wt
from tower_plugins.parking import mirror_park_button as pk
from tower_plugins.remind import mirror_ui_remind as remind
from tower_plugins.notify import mirror_ui_bark as bark


class ToolbarTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "tb.js"
            f.write_text(tb.JS, encoding="utf-8")
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_mac_split_keeps_desktop_actions_and_custom_order(self):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        markup = ('<!doctype html><meta charset=utf-8><style>' + ui.CSS + '</style><div class="head hm"><div class="acts">'
                  '<button class="pill macbtn">终端</button><button class="pill browserbtn">浏览器</button>'
                  '<button class="pill sc-btn">看屏</button><button class="pill bark-btn">通知</button>'
                  '<details class="menu"><summary>更多</summary><div class="pop"></div></details></div></div>'
                  '<script>localStorage.setItem("tower-tb",JSON.stringify({v:3,o:["screen","term","globe"],'
                  'h:["bark"]}));var mounts=[];' + tb.JS + ';mounts.forEach(f=>f())</script>')
        result = PerfDockLayoutTest.run_browser(self, """
const order=()=>page.locator('.acts').evaluate(a=>Array.from(a.children)
 .filter(e=>e.getBoundingClientRect().width>1 && getComputedStyle(e).opacity!=='0')
 .sort((a,b)=>a.getBoundingClientRect().left-b.getBoundingClientRect().left)
 .map(e=>e.dataset.tbk||'more'));
const desktop=await order();
await page.evaluate(()=>document.documentElement.classList.add('mac-browser-open'));
await page.setViewportSize({width:380,height:700});await page.waitForTimeout(100);
const split=await order();
await page.evaluate(()=>document.documentElement.classList.remove('mac-browser-open'));
await page.waitForTimeout(100);const mobile=await order();
await page.evaluate(()=>document.documentElement.classList.add('mac-browser-open'));
await page.waitForTimeout(100);return [desktop,split,mobile,await order()];
""", {'width': 950, 'height': 700}, markup)
        desktop = ['screen', 'term', 'globe', 'more']
        self.assertEqual(result, [desktop, desktop, ['globe', 'more'], desktop])

    def test_wired_into_session_page(self):
        self.assertIn("__tnTb", ui.JS)
        self.assertIn(".tbh", ui.CSS)
        # 脚本要排在浏览器入口（地球钮在 mount 里才创建）之后
        self.assertGreater(ui.JS.index("__tnTb"), ui.JS.index("webkit.messageHandlers.tower"))

    def test_selectors_match_real_buttons(self):
        self.assertIn("wt-btn", wt.button("w1:p1"))
        self.assertIn("remind-btn", remind.button())
        self.assertIn("bark-btn", bark.button())
        self.assertIn('id="parkbtn"', pk.button("w1:p1", {"eligible": True}))
        self.assertIn("browserbtn", BROWSER_JS)
        for sel in ('"#stop"', ".head .acts>.macbtn", ".head .wt-btn", ".head .remind-btn", ".head #parkbtn", ".head .bark-btn", ".head .browserbtn", ".head .acts>.pinic"):
            self.assertIn(sel, tb.JS)

    def test_status_text_hidden_but_node_kept(self):
        # 只藏会话页「状态 · 时间 更新」那一处（agent 页的 .meta 带模型名，不能连带）
        self.assertIn(".head .hl .meta.upd{display:none!important}", tb.CSS)
        src = (ROOT / "tower_app/features/web/chat/mirror_chat_view.py").read_text(encoding="utf-8")
        self.assertIn('<span class="meta upd"><span id="st">', src)

    def test_fold_and_more_fixed_on_right(self):
        self.assertIn(".head .acts>#fdr{order:999}", tb.CSS)
        self.assertIn(".head .acts>.menu{order:900}", tb.CSS)
        self.assertIn('k!=="stop"', tb.JS)  # 停止钮不可隐藏

    def test_regressions_from_review(self):
        # 同值再赋 hidden 也会产生 mutation，观察器会空转：赋值前必须先比较
        self.assertIn("d.hidden!==!amb", tb.JS)
        self.assertIn("g.hidden!==gh", tb.JS)
        # 长按松手 / 拖完松手补的 click 都要吞掉；新一次按下先结束残留的拖动状态
        self.assertEqual(tb.JS.count("hold()"), 3)  # 定义 + 拖完 + 长按松手
        self.assertIn("if(dg)end();", tb.JS)

    def test_park_and_pin_are_icons_old_text_items_hidden(self):
        # 停放、置顶都是带图标的独立项（工具栏图标或「已隐藏」分组），宽屏下菜单里旧的纯文字项和 App 壳注入的「设置」由 CSS 藏掉
        self.assertNotIn('k!=="park"', tb.JS)
        self.assertIn('["pin",".head .acts>.pinic"', tb.JS)
        self.assertIn(":where(html.desktop-toolbar){.menu .pop .pinbtn,.menu .pop .pkproxy,.menu .pop .tw-set{display:none!important}", tb.CSS)
        # 窄屏（<=600）不动：旧菜单项照常在，新增的置顶图标和分组都不出现
        narrow = tb.CSS.split(":where(html:not(.desktop-toolbar)){", 1)[1]
        self.assertIn(".head .acts>.pinic", narrow)
        self.assertIn(".tbg", narrow)

    def test_pin_button_renders_and_syncs(self):
        h = tb.pin_button("w1:p1", "tok", False)
        self.assertIn('class="pill ico pinic"', h)
        self.assertIn('data-pin="w1:p1"', h)
        self.assertIn('data-on="1"', h)
        self.assertIn("<svg", h)
        on = tb.pin_button("w1:p1", "tok", True)
        self.assertIn("pinic on", on)
        self.assertIn('data-on="0"', on)
        self.assertIn('aria-label="取消置顶"', on)
        # 置顶成功后前端同步：图标按钮改状态类和 title，不能把文字塞进 svg 按钮
        from tower_app.features.web.home.mirror_ui_pin import PIN_JS
        self.assertIn('".pinbtn,.pinic"', PIN_JS)
        self.assertIn('classList.contains("pinic")', PIN_JS)

    def test_storage_migration_adds_new_keys_to_hidden(self):
        """老存档里没有新增图标的 key：升级后不能凭空多出一个用户没开过的图标。"""
        self.assertIn('if(v<2&&h.indexOf("pin")<0)', tb.JS)
        self.assertIn('if(v<3&&h.indexOf("handover")<0)', tb.JS)
        self.assertIn("v:3", tb.JS)  # 写完升到当前版本，下次不再补
        self.assertIn('DH=["lite","rm","park","handover","pin","bark"]', tb.JS)  # 默认也是隐藏

    def test_old_v1_save_gets_both_new_keys(self):
        """v1 存档（比如只在置顶之前建过）一次补全两个新 key，不留欠账。"""
        js = tb.JS
        self.assertIn('var v=(typeof s.v==="number"?s.v:1)', js)

    def test_screen_button_is_registered_icon(self):
        """「看屏」跟终端/浏览器同套图标项：默认在宽屏顶栏显示，可右键隐藏。"""
        self.assertIn('["screen",".head .acts>.sc-btn","看屏"]', tb.JS)
        self.assertNotIn('"screen"', tb.JS.split("DH=")[1].split("]")[0])

    def test_more_button_is_animated_chevron(self):
        src = (ROOT / "tower_app/features/web/chat/mirror_chat_view.py").read_text(encoding="utf-8")
        self.assertIn("{MORE_CHEV}", src)
        self.assertNotIn("⋯{mirror_ui_morebtn", src)  # 不再是三个点
        self.assertIn("rotate(180deg)", tb.CSS)  # 展开时转向
        self.assertIn("prefers-reduced-motion", tb.CSS)  # 减少动态效果时不动画
        self.assertIn('viewBox="0 0 24 24"', tb.MORE_CHEV)

    def test_more_menu_auto_closes_on_outside(self):
        # 点别处 / 焦点移走 / 切走窗口 / Esc 都收起；菜单自己和右键菜单（.tbctx）里的操作不算「别处」
        self.assertIn('document.addEventListener("pointerdown",function(e){if(!inMenu(e.target))closeMenu()},true)', tb.JS)
        # 不能用 focusin：点开菜单后页面会把焦点移回输入框，菜单会刚开就被收起（真浏览器里踩过）
        self.assertNotIn('addEventListener("focusin"', tb.JS)
        self.assertIn('window.addEventListener("blur",closeMenu)', tb.JS)
        self.assertIn("closeCtx();closeMenu()", tb.JS)
        self.assertIn('.menu,.tbctx', tb.JS)

    def test_icons_share_one_drawing_grid(self):
        for svg in (wt.LITE_LOGO, pk._ICON):
            self.assertIn('viewBox="0 0 24 24"', svg)
        self.assertNotIn("fill:currentColor", wt.CSS)

    def test_hidden_group_park_is_clickable_in_real_browser(self):
        """真浏览器：分组里的停放项 disabled=false、按下去外层 .pkw 收到 click（源码子串断言抓不到这类回归）。"""
        from tower_plugins.parking import mirror_park_button as pk
        markup = ('<!doctype html><meta charset=utf-8><style>' + ui.CSS + pk.CSS + tb.CSS + '</style>'
                  '<div class="head"><div class="acts">' + pk.button("w1:p1", {"eligible": False, "reason": "还有 2 个未结束的内部子任务"}) +
                  '<details class="menu"><summary class="pill ico">…</summary><div class="pop">停放文字项</div></details></div></div>'
                  '<script>var mounts=[];window.__hit=0;document.addEventListener("click",function(e){'
                  'if(e.target.closest&&e.target.closest(".pkw"))window.__hit++},true);</script>'
                  '<script>' + pk.JS.replace("<script>", "").replace("</script>", "") + '</script>'
                  '<script>' + tb.JS + '</script>')
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        got = PerfDockLayoutTest.run_browser(self, """return await page.evaluate(async()=>{
document.documentElement.classList.add('desktop-toolbar');
mounts.forEach(f=>f());
const item=document.querySelector('.tbg .tbp[data-tbp=park]');
if(!item)return {missing:true};
item.click();
await new Promise(r=>setTimeout(r,150));
const tip=document.querySelector('.pktip');
return {missing:false,disabled:item.disabled,aria:item.getAttribute('aria-disabled'),
hit:window.__hit,tip:tip?tip.textContent:null};
});""", {'width': 900, 'height': 700}, markup)
        self.assertFalse(got.get("missing"), "分组里没有停放入口")
        self.assertFalse(got["disabled"], "分组项不能用 disabled：点了会毫无反应")
        self.assertEqual(got["aria"], "true")
        self.assertGreater(got["hit"], 0, "点击要落在外层 .pkw 上，否则弹不出原因")
        self.assertEqual(got["tip"], "还有 2 个未结束的内部子任务")


if __name__ == "__main__":
    unittest.main()
