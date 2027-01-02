"""mirror_ui_morebtn 单测：手机窄屏顶栏只留返回/标题/···/停止，其余 5 个原按钮（终端/看屏/提醒/Bark/讲解页）由 CSS 藏起，菜单里有对应代理项；宽屏不变。"""
import json, re, shutil, subprocess, sys, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_chat_view as view  # noqa: E402
import tower_app.features.web.core.mirror_ui_morebtn as mb  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402

PANE = {"id": "w1:p1", "name": "#1 测试", "status": "空闲"}
DATA = {"msgs": [], "matdot": False, "hasdoc": True, "docbody": "x", "ring": {}, "git": None, "bgrun": [], "subs": [], "mat": "", "codex": ""}


def page(tok, guest=False):
    with mock.patch.object(view, "transcript_path", return_value=None), mock.patch.object(view.mirror_list, "dot", return_value=""), \
            mock.patch.object(view.mirror_pins, "load", return_value=[]), mock.patch("tower_plugins.git_changes.mirror_ui_git.badge", return_value=""), \
            mock.patch.object(view.mirror_ui_background, "render", return_value=""), mock.patch.object(view.mirror_subagents, "block", return_value=""):
        return view.render(PANE, tok, DATA, guest=guest)


class TestMoreBtn(unittest.TestCase):
    def test_narrow_css_hides_four_originals(self):
        wide, narrow = mb.CSS.split("@media (max-width:600px)")
        for sel in (".remind-btn", ".bark-btn", "#docbtn", ".acts>.macbtn", ".acts>.sc-btn"):
            self.assertIn(".head.hm " + sel, narrow)
            self.assertNotIn(".head.hm " + sel, wide)  # 宽屏不动原按钮
        self.assertIn(':has(.mproxy[data-m="lite"]) .acts>.wt-btn', narrow)
        self.assertIn(':has(.mproxy[data-m="task"]) #gbtn', narrow)
        self.assertIn("display:none!important", narrow)
        self.assertNotIn(".stop", narrow)  # 停止钮留着
        self.assertIn(mb.CSS, ui.CSS)
        self.assertIn(mb.JS, ui.JS)
        self.assertRegex(narrow, r"\.head\.hm \.menu>\.pop\{position:fixed;[^}]*max-height:")
        self.assertIn("overflow-y:auto", narrow)

    def test_menu_has_five_proxies_in_existing_menu(self):
        h = page("T")
        self.assertEqual(h.count('<details class="menu">'), 1)  # 不新造第二个菜单
        menu = h.split('<details class="menu">')[1]
        for t, m in (("终端", "term"), ("看屏", "screen"), ("提醒", "rm"), ("通知", "bark"), ("讲解页", "doc")):
            self.assertIn(f'<span class="mt">{t}</span>', menu)
            self.assertIn(f'data-m="{m}"', menu)
        self.assertEqual(menu.count('class="mi mproxy"'), 6)
        self.assertEqual(re.findall(r'class="mi mproxy mtile" data-m="(\w+)"', menu),
                         ["bm", "ig", "side", "recap", "arts", "pomo", "globe", "term", "screen"])
        self.assertIn('class="rdot mdot"', menu)
        self.assertIn('class="head hm"', h)
        for t, m in (("在 Lite 打开", "lite"), ("任务", "task"), ("全部功能", "all")):
            self.assertIn(f'<span class="mt">{t}</span>', menu)
            self.assertIn(f'data-m="{m}"', menu)
        self.assertIn('data-m="lite" data-for=".head .acts>.wt-btn"', menu)
        self.assertIn('data-m="task" data-for="#gbtn"', menu)
        self.assertIn('data-m="all" data-for="#tnAll"', menu)
        self.assertIn('class="tcnt" id="mtcn" hidden', menu)
        self.assertIn('<i class="tcnt mscn" hidden></i>', h.split("</summary>")[0])
        self.assertIn("--acc-fg", mb.CSS)
        self.assertIn(".head.hm .menu>summary:has(.mscn:not([hidden])) .mdot", mb.CSS)
        self.assertIn("right:auto;left:4px", mb.CSS)
        self.assertIn("#gsn", mb.JS)
        self.assertIn('querySelector(".tcnt")', mb.JS)
        self.assertIn('m.querySelector("summary .mscn")', mb.JS)
        self.assertIn("e.textContent!==v", mb.JS)
        guest = page("T", guest=True)
        self.assertNotIn("mproxy", guest)
        self.assertIn(":has(.mproxy", mb.CSS.split("@media (max-width:600px)")[1])

    def test_every_kind_of_session_gets_a_stand_in_for_each_hidden_button(self):
        """原按钮在手机上一律藏起，OpenCode、只读会话也要有全套替身，不然那几样就点不到了；只读会话本来就没有终端和 Lite，不出。"""
        want = re.findall(r'data-m="(\w+)"', mb.items())
        for extra in ({"agent": "opencode"}, {"readonly": True}):
            with self.subTest(extra), mock.patch.dict(PANE, extra):
                menu = page("T").split('<details class="menu">')[1]
                gone = ("term", "lite") if "readonly" in extra else ()
                self.assertEqual(re.findall(r'mproxy(?: mtile)?" data-m="(\w+)"', menu), [k for k in want if k not in gone])

    def test_phone_toolbar_keeps_only_title_search_and_more(self):
        """标题以前被一排图标挤没：手机上这些原按钮收进「更多」，只有菜单里真有替身时才藏；搜索和停止留着。"""
        wide, narrow = mb.CSS.split("@media (max-width:600px)")
        self.assertIn(".head.hm:has(.mtiles) #artbtn", narrow)
        css = ui.page_css()
        for sel, key in (("#bmOpenBtn", "bm"), ("#schOpenBtn", "side"), ("#srOpenBtn", "recap"), (".browserbtn", "globe")):
            self.assertIn(mb.tuck(sel, key), css)
            self.assertIn(f'data-m="{key}"', mb.items())
        self.assertTrue(mb.tuck("#x", "x").strip().startswith("@media (max-width:600px){:where(html:not(.mac-browser-open)) "))
        self.assertIn(".mbg,.mhd,.mtiles,.mdots{display:none}", wide)  # 电脑上这几样都不出现
        self.assertNotIn("mtiles", page("T", guest=True))  # 访客没有「更多」，原按钮照旧

    def test_plugin_tiles_come_and_go_with_the_plugin_and_a_bad_one_is_dropped_alone(self):
        ok = {"rank": 15, "key": "mine", "label": "我的", "for": "#mine", "icon": "bookmark"}
        bad = [{"key": "x"}, ("50", "<b>"), {**ok, "key": "y", "icon": "没有这个图标"}, {**ok, "key": "z", "rank": None}]
        rows = [("a", ok)] + [(f"b{i}", x) for i, x in enumerate(bad)] + [("c", None)]
        with mock.patch.object(mb.mirror_plugins, "ask_all", return_value=rows), mock.patch.object(mb.fail_log, "note") as note:
            keys = re.findall(r'mtile" data-m="(\w+)"', mb.items())
        self.assertEqual(keys, ["mine", "arts", "term", "screen"])
        self.assertEqual(note.call_count, len(bad))

    def test_phone_bubble_row_stays_out_of_the_mac_split_view(self):
        """Mac 分栏时窗口也可能不到 600 宽，那里照电脑的样子，不能套手机排法。"""
        from tower_app.features.web.chat.mirror_ui_edit_menu import EDIT_MENU_CSS
        from tower_plugins.bookmarks.ui import CSS as BM_CSS
        self.assertRegex(EDIT_MENU_CSS, r"@media\(max-width:600px\)\{html:not\(\.mac-browser-open\)")
        for rule in re.findall(r'html[^{}]*\.chat>\.b\.me[^{}]*\{', EDIT_MENU_CSS):
            self.assertIn(":not(.mac-browser-open)", rule)
        self.assertIn("@media (max-width:600px){:where(html:not(.mac-browser-open)) body{", BM_CSS)

    def test_sheet_backdrop_and_close_button_have_their_own_click_handlers(self):
        """iPhone 只给真挂了点击的元素发点击，遮罩靠 document 上的代理会点了没反应。"""
        h = page("T").split('<details class="menu">')[1]
        self.assertIn('class="mbg"', h)
        self.assertIn('class="mx" aria-label="关闭"', h)
        self.assertRegex(mb.JS, r'\[q\("\.head\.hm \.mbg"\),q\("\.head\.hm \.mx"\)\]\.forEach\(function\(e\)\{if\(e\)e\.addEventListener\("click"')

    def test_menu_no_longer_offers_mac_open_items(self):
        menu = page("T").split('<details class="menu">')[1]
        self.assertNotIn("Mac 上打开本页", menu)  # 用户截图点名删除
        self.assertNotIn("Mac 上打开会话", menu)
        self.assertNotIn('class="mi macbtn"', menu)  # 菜单里不再有「在 Mac 打开」按钮（data-for 里的终端选择器不算）
        self.assertFalse(re.search(r'data-body="[^"]*web', menu))
        self.assertIn('class="mi pinbtn"', menu)  # 置顶还在：删的是两项，不是把菜单清空

    def test_wide_and_readonly_unchanged(self):
        self.assertTrue(mb.CSS.startswith(".mproxy{display:none"))  # 代理项默认不显示，只有窄屏 .hm 才显示
        h = page("")
        self.assertNotIn("mproxy", h)
        self.assertIn('class="head"', h)

    def test_proxy_forwards_click_and_dots(self):
        self.assertIn("o.click()", mb.JS)
        self.assertIn("#docdot", mb.JS)
        self.assertIn("通知（", mb.JS)

    def test_doc_item_has_unread_dot_synced(self):
        menu = page("T").split('<details class="menu">')[1]
        doc = menu.split('data-m="doc"')[1].split("</button>")[0]
        all_item = menu.split('data-m="all"')[1].split("</button>")[0]
        self.assertIn('<i class="rdot mrd" hidden></i>', doc)  # 默认隐藏，讲解页和全部功能项带红点
        self.assertIn('<i class="rdot mrd" hidden></i>', all_item)
        self.assertEqual(menu.count("mrd"), 3)  # 讲解页、全部功能、产物
        self.assertIn('p.querySelector(".mrd")', mb.JS)
        self.assertIn('setv(p.querySelector(".mrd"),un)', mb.JS)
        self.assertIn('setv(p.querySelector(".mrd"),!!(nw&&!nw.hidden))', mb.JS)
        self.assertIn(".mproxy .mrd{position:static", mb.CSS)

    def test_summary_count_default_hidden_and_mobile_only(self):
        wide, narrow = mb.CSS.split("@media (max-width:600px)")
        m = re.search(r"summary \.mscn\{[^}]*\}", wide)
        self.assertIsNotNone(m)
        self.assertIn("display:none", m.group(0))
        self.assertNotIn("display:block", wide.split("summary .mscn")[1].split("}")[1][:80])
        self.assertIn(".head.hm .mscn:not([hidden]){display:block}", narrow)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_count_badge_toggles_on_change_and_tracks_task_number(self):
        source = mb.JS
        helpers = re.search(r"function sett\([^\n]*\nfunction setv\([^\n]*\nfunction setc\([^\n]*", source).group(0)
        status = "fixed" if "e.hidden!==!show" in source and "setv(e,!!v)" in source else "bug"
        script = helpers + """
var writes=0,badge={hidden:true,text:"",get textContent(){return this.text},set textContent(value){writes++;this.text=value}};
setc(badge,"3");setc(badge,"3");var shown=[badge.hidden,badge.textContent,writes];
setc(badge,"");var cleared=[badge.hidden,badge.textContent,writes];
setc(null,"x");var missing=[badge.hidden,badge.textContent,writes];
console.log(JSON.stringify({shown:shown,cleared:cleared,missing:missing,status:"%s"}));
""" % status
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual(got["status"], "fixed")
        self.assertEqual(got["shown"], [False, "3", 1])
        self.assertEqual(got["cleared"], [True, "", 2])
        self.assertEqual(got["missing"], [True, "", 2])
        sync = mb.JS.split("function sync()")[1].split("document.addEventListener")[0]
        for raw in (".hidden=", "p.hidden=", "r.hidden=", "dot.hidden="):
            self.assertNotIn(raw, sync)
        self.assertIn("setv(p,false)", sync)
        self.assertIn("setv(p,!o.hidden)", sync)
        self.assertIn('setv(p.querySelector(".mrd"),un)', sync)
        self.assertIn('setv(p.querySelector(".mrd"),!!(nw&&!nw.hidden))', sync)
        self.assertIn('setc(p.querySelector(".tcnt"),tn)', sync)
        self.assertIn('setc(m.querySelector("summary .mscn"),tn)', sync)
        self.assertIn("setv(dot,red||amber)", sync)
        self.assertIn('dot.classList.toggle("red",!!red)', sync)
        self.assertNotIn("setc(p", sync.replace('setc(p.querySelector(".tcnt")', ""))

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_proxy_content_survives_sync(self):
        source = mb.JS.split("document.addEventListener")[0].replace("(function(){", "", 1)
        script = """
var nodes={},writes=[];
function make(name,text){var element={name:name,hidden:true,_hidden:"",_text:text,children:{},classList:{toggle:function(){}},get textContent(){return this._text},
set textContent(value){this._text=value},querySelector:function(selector){return this.children[selector]||null}};
Object.defineProperty(element,"hidden",{get:function(){return this._hidden},set:function(value){writes.push(name+":"+value);this._hidden=!!value}});
return element}
var menu=make("menu",""),summary=make("summary",""),summaryDot=make("mdot",""),summaryCount=make("mscn","");
summary.children[".mdot"]=summaryDot;summary.children[".mscn"]=summaryCount;
menu.querySelector=function(selector){return selector===".mdot"?summaryDot:selector===".mscn"?summaryCount:null};
var proxy=make("proxy","<i class=x></i>"),label=make("mt","终端"),proxyDot=make("mrd",""),proxyCount=make("tcnt","");
proxy.children[".mt"]=label;proxy.children[".mrd"]=proxyDot;proxy.children[".tcnt"]=proxyCount;
proxy.dataset={m:"doc",for:".orig"};
var original=make("orig","");original._hidden=false;
var goalCount=make("gsn","");goalCount._hidden=true;goalCount._text="2";
var docDot=make("docdot","");docDot._hidden=false;
nodes[".head.hm .menu"]=menu;nodes[".orig"]=original;nodes["#gsn"]=goalCount;nodes["#docdot"]=docDot;
menu.querySelectorAll=function(){return [proxy]};
var document={querySelector:function(selector){return nodes[selector]||null},addEventListener:function(){},body:{}};
var MutationObserver=function(){};MutationObserver.prototype.observe=function(){};
var mounts=[],GOALH="";
""" + source + """
sync();
console.log(JSON.stringify({text:proxy._text,label:label._text,hidden:proxy._hidden,proxyDot:proxyDot._hidden,summaryDot:summaryDot._hidden,writes:writes}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual(got["text"], "<i class=x></i>")
        self.assertEqual(got["label"], "终端")
        self.assertIn("proxy:false", got["writes"])
        self.assertEqual(got["hidden"], False)
        self.assertEqual(got["proxyDot"], False)
        self.assertEqual(got["summaryDot"], False)


if __name__ == "__main__":
    unittest.main()
