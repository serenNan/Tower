"""设置弹层（字体大小）：五档、入口在导航里、倍率和 localStorage 读写都包 try/catch、px 字号改成跟 --ui 走。"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_nav as nav  # noqa: E402
import tower_app.features.web.core.mirror_settings as stg  # noqa: E402


class TestSettings(unittest.TestCase):
    def test_plugin_can_bring_its_own_category(self):
        def tabs(*items):
            with mock.patch.object(stg.plugins, "ask_all", return_value=[("demo", x) for x in items]), \
                    mock.patch.object(stg, "_panel_cache", {}):
                return re.findall(r'role="tab"[^>]*data-cat="([^"]+)"[^>]*>([^<]+)<', stg.panel())
        plain = tabs()
        self.assertNotIn("demo", [c for c, _ in plain])
        own = {"cat": "demo", "name": "演示", "html": "<p>1</p>"}
        at = [c for c, _ in plain].index("app") + 1
        self.assertEqual(tabs({**own, "after": "app"}), plain[:at] + [("demo", "演示")] + plain[at:])
        self.assertEqual(tabs(own), plain + [("demo", "演示")])
        for bad in ({"cat": "demo", "html": "x"}, {**own, "name": "<b>"}, {**own, "cat": 'a"b'}, {**own, "html": None}):
            self.assertEqual(tabs(bad), plain)

    def test_five_levels(self):
        self.assertEqual(stg.LEVELS, ((90, "小"), (100, "标准"), (115, "大"), (130, "特大"), (145, "超大")))
        for p, n in stg.LEVELS:
            self.assertIn(f'data-ui="{p}"', stg.PANEL)
            self.assertIn(n, stg.PANEL)

    def test_nav_has_entry(self):
        h = nav.tabs("/")
        self.assertIn('id="tnSet"', h)
        self.assertNotIn("<span>设置</span>", h)  # 左栏只留齿轮图标
        self.assertIn('title="设置"', h)
        self.assertIn("<span>会话</span>", h)  # 左栏首项
        self.assertIn('id="stg"', h)
        self.assertIn(".tn .tn-set{margin-top:auto", nav.CSS)  # 宽屏贴左栏最底
        self.assertIn(".stg-p{width:100%", nav.CSS)  # 手机底部弹出

    def test_try_catch_and_default(self):
        for js in (stg.HEAD, stg.JS):
            self.assertIn("localStorage", js)
            self.assertEqual(js.count("try{"), js.count("catch(e)"), js)
        self.assertIn("catch(e){return 100}", stg.JS)  # 读不到按标准
        self.assertIn("setItem", stg.JS)

    def test_scale_px_font(self):
        s = stg.scale(".a{font-size:12.5px;color:red}.b{font:600 18px/1 var(--sans)}.c{font:inherit}.d{line-font-size:3px;font-size:var(--fz)}")
        self.assertIn("font-size:calc(12.5px*var(--ui,1))", s)
        self.assertIn("font:600 calc(18px*var(--ui,1))/1 var(--sans)", s)
        self.assertIn("font:inherit", s)
        self.assertIn("line-font-size:3px", s)
        self.assertEqual(stg.scale("font:600 calc(var(--fz) * .85)/28px var(--sans)"), "font:600 calc(var(--fz) * .85)/28px var(--sans)")

    def test_inject_head_and_scale_only_style(self):
        out = stg.inject("<html><head><style>p{font-size:14px}</style></head><body>x</body></html>")
        self.assertIn("calc(14px*var(--ui,1))", out)
        self.assertLess(out.index("tn-ui"), out.index("</head>"))
        self.assertIn("manifest", out)


    def test_scale_font_shorthand_without_weight_and_every_style_block(self):
        s = stg.inject("<head><style>body{font:15px/1.6 var(--sans)}.t{font:13px var(--mono)}</style><style>.x{font-size:12px}</style></head>")
        for want in ("font:calc(15px*var(--ui,1))/1.6", "font:calc(13px*var(--ui,1)) var(--mono)", "font-size:calc(12px*var(--ui,1))"):
            self.assertIn(want, s)

    def test_session_page_css_all_px_fonts_follow_ui(self):
        """回归：会话页（含 embed）样式里不许剩下写死 px 的字号（body/输入框/行内代码/工具行等 font: 简写曾漏改，调字号不生效）。"""
        import re
        import tower_app.features.web.chat.mirror_sessions_ui as ui
        css = re.sub(r"calc\((?:[^()]|\([^()]*\))*\)", "", stg.scale(ui.CSS))
        css = re.sub(r"(\.tn-num\{[^}]*font:700 )/16px", r"\1", css)  # 圆角标：这是行高，跟固定高度的框对齐
        left = re.findall(r"(?<![-\w])(?:font-size|font):[^;}]*?\d(?:px)", css)
        self.assertEqual(left, [])

    def test_delegated_not_bound_to_element(self):
        self.assertNotIn('getElementById("tnSet")', stg.JS)  # 绑在元素上，会话页换顶栏后监听器随旧节点丢掉
        self.assertIn('t.closest("#tnSet")', stg.JS)

    def test_lite_standard_is_one_step_smaller(self):
        """Tower Lite 的标准档整体按九折、正文固定；没存过也一样。别的浏览器和手机一点不变。"""
        head = re.search(r"<script>(.*)</script>", stg.HEAD, re.S)[1]
        js = """const run=(ua,v)=>{const p={},g={navigator:{userAgent:ua},localStorage:{getItem:()=>v},document:{documentElement:{dataset:{},style:{setProperty:(k,x)=>p[k]=x}}}};
g.window=g;require('vm').runInNewContext(process.argv[1],g);return [p['--ui'],p['--fz'],g.document.documentElement.dataset.ui,g.tnScale(100)]};
console.log(JSON.stringify([run('TowerLite/0.1',null),run('TowerLite/0.1','145'),run('Safari',null),run('TowerApp/1.0','90')]))"""
        out = subprocess.run(["node", "-e", js, head], capture_output=True, text=True, check=True).stdout
        fixed = "calc(17px*var(--ui))"
        self.assertEqual(json.loads(out), [[.9, fixed, None, .9], [1.305, fixed, 145, .9], [None, None, None, 1], [.9, None, 90, 1]])

    def test_survives_header_swap_in_browser(self):
        """复现：会话页点会话只换顶栏 DOM（DOMParser 里的 script 不重跑），换完设置按钮要还能点开。"""
        try:
            from playwright.sync_api import sync_playwright
            pw = sync_playwright().start()
        except Exception as e:
            self.skipTest(f"no playwright: {e}")
        self.addCleanup(pw.stop)
        page_html = ("<html><head><style>:root{--bg:#fff;--fg:#000;--line:#ccc;--mute:#888;--card:#fff;--sunk:#eee;--sans:sans-serif}"
                     + nav.CSS + "</style></head><body><header class=\"bar\">" + nav.tabs("/s") + "<b class=\"ttl\">t</b></header></body></html>")
        for name in ("chromium", "webkit"):
            try:
                b = getattr(pw, name).launch()
            except Exception as e:
                print(f"skip {name}: {str(e)[:60]}")
                continue
            self.addCleanup(b.close)
            pg = b.new_page(viewport={"width": 1400, "height": 900})
            pg.set_content(page_html)
            pg.evaluate("""(h)=>{var d=new DOMParser().parseFromString(h,'text/html'),hb=document.querySelector('header.bar'),
                nb=d.querySelector('header.bar'),tt=hb.querySelector('.ttl'),nt=nb.querySelector('.ttl');
                while(hb.firstChild!==tt)hb.removeChild(hb.firstChild);while(nb.firstChild!==nt)hb.insertBefore(nb.firstChild,tt)}""", page_html)
            pg.click("#tnSet")
            self.assertFalse(pg.evaluate("document.getElementById('stg').hidden"), name)
            self.assertEqual(pg.evaluate("[document.querySelectorAll('#stg').length,document.getElementById('stg').parentNode===document.body]"), [1, True], name)  # 全页一个、挂 body 下不被 sticky 顶栏压住
            pg.click("#stg [data-ui='130']")
            self.assertEqual(pg.evaluate("document.documentElement.dataset.ui"), "130", name)
            pg.click("#stg .stg-c")
            self.assertTrue(pg.evaluate("document.getElementById('stg').hidden"), name)


if __name__ == "__main__":
    unittest.main()


class TestSettingsPhoneTabs(unittest.TestCase):
    NODE = __import__("shutil").which("node")

    PRE = r'''
class El{constructor(tag){this.tagName=(tag||"div").toUpperCase();this._cl=new Set();this.children=[];this.parentNode=null;this.dataset={};this._attr={};this.hidden=false;this.scrollLeft=0;this.clientWidth=0;this.scrollWidth=0}
setAttribute(k,v){this._attr[k]=String(v)} getAttribute(k){return k in this._attr?this._attr[k]:null}
get classList(){const s=this._cl;return{contains:k=>s.has(k),add:k=>s.add(k),remove:k=>s.delete(k),toggle:(k,on)=>on?s.add(k):s.delete(k)}}
appendChild(y){if(y.parentNode){var i=y.parentNode.children.indexOf(y);if(i>-1)y.parentNode.children.splice(i,1)}this.children.push(y);y.parentNode=this;return y}
remove(){if(this.parentNode){var i=this.parentNode.children.indexOf(this);if(i>-1)this.parentNode.children.splice(i,1)}this.parentNode=null}
matches(sel){if(sel==="#stg")return this===g;if(sel==="#tnSet")return this===SET;if(sel==="[data-x]")return this.xx===true;if(sel==="[data-cat]"||sel==="button[data-cat]"||sel==="#stg button[data-cat]")return this.tagName==="BUTTON"&&this.dataset.cat!==undefined;if(sel==="[data-ui]"||sel==="#stg [data-ui]")return this.dataset.ui!==undefined;if(sel===".stg-nav")return this===NAV;if(sel===".stg-side")return this===SIDE;if(sel==='.stg-tab[aria-selected="true"]')return this.isTab===true&&this.getAttribute("aria-selected")==="true";if(sel===".stg-tab")return this.isTab===true;return false}
closest(sel){var e=this;while(e){if(e.matches(sel))return e;e=e.parentNode}return null}
querySelectorAll(sel){var out=[];(function walk(n){n.children.forEach(function(c){if(c.matches(sel))out.push(c);walk(c)})})(this);return out}
querySelector(sel){return this.querySelectorAll(sel)[0]||null}
}
var mobile=true,docEvents={},winEvents={},RO=[],QUERIES=0;
var document={documentElement:{style:{props:{},setProperty:function(k,v){this.props[k]=v}},dataset:{}},body:new El("body"),addEventListener:function(k,fn,o){(docEvents[k]=docEvents[k]||[]).push(fn)},querySelectorAll:function(sel){if(sel==="#stg"){QUERIES++;return g?[g]:[]}if(sel===".stg-side")return SIDE?[SIDE]:[];return[]},querySelector:function(sel){return sel==="#stg"?g:null}};
var window={addEventListener:function(k,fn){(winEvents[k]=winEvents[k]||[]).push(fn)},matchMedia:function(){return{matches:mobile,addEventListener:function(){},removeEventListener:function(){}}}};
function ResizeObserver(cb){this.cb=cb}
ResizeObserver.prototype.observe=function(el){RO.push({cb:this.cb,el:el})};
ResizeObserver.prototype.unobserve=function(){};
window.ResizeObserver=ResizeObserver;
var _LS={};var localStorage={getItem:function(k){return k in _LS?_LS[k]:null},setItem:function(k,v){_LS[k]=String(v)}};
var SET=new El("button");
var g=new El("div");g.parentNode=document.body;g.hidden=true;document.body.children.push(g);
var NAV=new El("div");NAV.parentNode=g;g.children.push(NAV);
var SIDE=new El("div");SIDE.classList.add("stg-side");SIDE.parentNode=NAV;NAV.children.push(SIDE);
var PANELS=[],UI=[],TABS=[];
["look","app","voice","nav","focus","open"].forEach(function(c,i){
 var t=new El("button");t.isTab=true;t.dataset.cat=c;t.setAttribute("aria-selected",i===0?"true":"false");t.parentNode=SIDE;SIDE.children.push(t);TABS.push(t);
 var p=new El("section");p.dataset.cat=c;p.hidden=i!==0;p.parentNode=g;g.children.push(p);PANELS.push(p);
});
[90,100,115,130,145].forEach(function(p){var b=new El("button");b.dataset.ui=p;b.parentNode=g;g.children.push(b);UI.push(b)});
var CLOSE=new El("button");CLOSE.xx=true;CLOSE.parentNode=g;g.children.push(CLOSE);
var MORE=new El("div");MORE.parentNode=SIDE;SIDE.children.push(MORE);
function layout(ws,sw,cw){TABS.forEach(function(t,i){t._x=i*ws;t._w=ws;t.getBoundingClientRect=function(){if(g.hidden)return{left:0,right:0,width:0,top:0,bottom:0,height:30};var l=t._x-SIDE.scrollLeft;return{left:l,right:l+t._w,width:t._w,top:0,bottom:30,height:30}}});SIDE.scrollWidth=sw;SIDE.clientWidth=cw}
SIDE.getBoundingClientRect=function(){if(g.hidden)return{left:0,right:0,width:0,top:0,bottom:0,height:40};return{left:0,right:SIDE.clientWidth,width:SIDE.clientWidth,top:0,bottom:40,height:40}};
layout(60,380,200);
function click(t){(docEvents.click||[]).forEach(function(fn){fn({type:"click",target:t})})}
function fireScroll(target){(docEvents.scroll||[]).forEach(function(fn){fn({type:"scroll",target:target||SIDE})})}
function fireResize(){(winEvents.resize||[]).forEach(function(fn){fn({type:"resize"})})}
function fireRO(){RO.forEach(function(x){x.cb([{target:x.el}])})}
'''

    def run_js(self, code):
        import json, subprocess
        scripts = __import__("re").findall(r"<script[^>]*>(.*?)</script>", stg.JS, __import__("re").S)
        js = [x for x in scripts if "__tnSet" in x][0]
        src = self.PRE + "\n" + js + "\n" + code
        r = subprocess.run([self.NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    @unittest.skipUnless(NODE, "需要 node")
    def test_hints_only_when_overflow_each_side(self):
        got = self.run_js('''click(SET);layout(60,380,200);SIDE.scrollLeft=0;fireScroll();
var a=[NAV.dataset.l||"",NAV.dataset.r||""];
SIDE.scrollLeft=90;fireScroll();var b=[NAV.dataset.l||"",NAV.dataset.r||""];
SIDE.scrollLeft=180;fireScroll();var c=[NAV.dataset.l||"",NAV.dataset.r||""];
SIDE.scrollWidth=200;SIDE.scrollLeft=0;fireScroll();var d=[NAV.dataset.l||"",NAV.dataset.r||""];
console.log(JSON.stringify([a,b,c,d]));''')
        self.assertEqual(got, [["", "1"], ["1", "1"], ["1", ""], ["", ""]])

    @unittest.skipUnless(NODE, "需要 node")
    def test_selected_tab_auto_revealed_on_click_reopen_font_and_width(self):
        got = self.run_js('''click(SET);click(TABS[5]);var a=SIDE.scrollLeft;
SIDE.scrollLeft=0;click(CLOSE);click(SET);var b=SIDE.scrollLeft;
SIDE.scrollLeft=0;layout(84,524,200);click(UI[4]);var c=[SIDE.scrollLeft,document.documentElement.style.props["--ui"],document.documentElement.dataset.ui];
SIDE.scrollLeft=0;SIDE.clientWidth=120;fireResize();var d=SIDE.scrollLeft;
SIDE.scrollLeft=0;SIDE.clientWidth=140;fireRO();var e=SIDE.scrollLeft;
console.log(JSON.stringify([a,b,c,d,e]));''')
        self.assertGreater(got[0], 0)
        self.assertEqual(got[1], got[0])
        self.assertGreater(got[2][0], 0)
        self.assertEqual(got[2][1], 1.45)
        self.assertEqual(got[2][2], 145)
        self.assertGreater(got[3], 0)
        self.assertGreater(got[4], 0)

    @unittest.skipUnless(NODE, "需要 node")
    def test_no_auto_scroll_on_desktop_and_never_scrolls_page(self):
        got = self.run_js('''mobile=false;click(SET);click(TABS[5]);
console.log(JSON.stringify([SIDE.scrollLeft,NAV.dataset.l||"",NAV.dataset.r||"",window.scrollX||0,window.scrollY||0,document.documentElement.scrollLeft||0]));''')
        self.assertEqual(got, [0, "", "", 0, 0, 0])

    @unittest.skipUnless(NODE, "需要 node")
    def test_chat_scroll_does_not_requery_dialog(self):
        got = self.run_js('''click(SET);var a=QUERIES;fireScroll();var b=QUERIES-a;var other=new El("div");QUERIES=0;fireScroll(other);
console.log(JSON.stringify([a, b, QUERIES]));''')
        self.assertEqual(got[1], 1)
        self.assertEqual(got[2], 0)

    @unittest.skipUnless(NODE, "需要 node")
    def test_css_keeps_mobile_scroll_and_themed_hints_inside_mobile_media(self):
        import re
        mobile = stg.CSS.split("@media (max-width:899px)", 1)[1]
        self.assertIn("overflow-x:auto", mobile)
        self.assertIn("overscroll-behavior:contain", mobile)
        self.assertIn(".stg-nav", mobile)
        self.assertIn('data-l="1"', mobile)
        self.assertIn('data-r="1"', mobile)
        self.assertIn("var(--sunk)", mobile)
        self.assertIn('content:"‹"', mobile)
        self.assertIn('content:"›"', mobile)
        self.assertNotIn("\\2039", stg.CSS)
        self.assertNotIn("transition", mobile)
        self.assertIn("opacity:1", mobile)
        own = stg.CSS.split("@media (max-width:899px)", 1)[0].split(".stg-body{flex:1", 1)[1]
        self.assertNotIn("white-space:nowrap", own)
        self.assertNotIn("::before", stg.CSS.split("@media (max-width:899px)", 1)[0])
        self.assertIn('.stg-nav{flex:none', stg.CSS)

    @unittest.skipUnless(NODE, "需要 node")
    def test_settings_hash_opens_closes_and_preserves_history_state(self):
        import json, re, subprocess
        script = next(s for s in re.findall(r'<script>(.*?)</script>', stg.JS, re.S) if '__tnSet' in s)
        probe = f"""
        const listeners = {{}}, wlisteners = {{}};
        const dlg = {{ hidden: true, parentNode: null, querySelectorAll: () => [], querySelector: () => null, closest: () => null }};
        const body = {{ appendChild: (el) => {{ el.parentNode = body; }} }};
        dlg.parentNode = body;
        global.window = {{ matchMedia: () => ({{ matches: false }}), addEventListener: (k, f) => (wlisteners[k] ||= []).push(f) }};
        global.document = {{ body, documentElement: {{ style: {{ setProperty() {{}} }}, dataset: {{}} }}, querySelectorAll: () => [dlg], addEventListener: (k, f) => (listeners[k] ||= []).push(f) }};
        global.localStorage = {{ getItem: () => '100', setItem() {{}} }};
        global.location = {{ hash: '#settings', pathname: '/s', search: '' }};
        let replaced = null;
        global.history = {{ state: {{ keep: 1 }}, replaceState: (st, _, url) => {{ replaced = [st, url]; global.location.hash = ''; }} }};
        {script}
        const opened = !dlg.hidden;
        (listeners.keydown || []).forEach(f => f({{ key: 'Escape' }}));
        const closed = dlg.hidden;
        global.location.hash = '#settings';
        (wlisteners.hashchange || []).forEach(f => f());
        const reopened = !dlg.hidden;
        global.location.hash = '';
        (wlisteners.hashchange || []).forEach(f => f());
        const backClosed = dlg.hidden;
        console.log(JSON.stringify({{ opened, closed, replaced, reopened, backClosed }}));
        """
        r = subprocess.run([self.NODE, "-e", probe], capture_output=True, text=True, timeout=5)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), dict(opened=True, closed=True, replaced=[dict(keep=1), "/s"], reopened=True, backClosed=True))
