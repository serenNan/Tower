"""右栏「产物」页签与手机面板列表：node 里跑注入的 JS（假 DOM、假闭包变量），再核对装配与布局规则。"""
import re
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_diff as diff
import tower_app.features.web.chat.mirror_ui_subcards as codex
import tower_app.features.web.chat.mirror_ui_arts as ui_arts
import tower_app.features.web.chat.mirror_ui_pending as pend
import tower_app.features.web.chat.mirror_sessions_ui as page
import tower_plugins.docs.mirror_ui_docpane as docpane
from tests.test_mirror_ui_pending import SETUP as PEND_SETUP

NODE = shutil.which("node")

SETUP = r'''
var P="p",RT="work",wide=true,hooks=[],mounts=[],handlers={},log=[],CXHTML="",GOALH="";
var TG={ime:false},RAIL_EXT=TG;function RAIL(){return wide}function rail(){log.push("rail")}function matClose(){log.push("matClose")}
function tgRailHtml(){return ""}
function esc(t){return String(t).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
var els={};function $(i){return els[i]||null}
function swapHtml(el,h){el.dataset.h=h;el.innerHTML=h}
var location={href:""},opened=[],fetches=[],window={tnDocPane:null,tnComposer:null,open:function(u){opened.push(u)}};
function fetch(u,o){fetches.push([u,o&&o.method,o&&o.body]);return Promise.resolve({ok:true})}
var document={addEventListener:function(k,fn){(handlers[k]=handlers[k]||[]).push(fn)},documentElement:{classList:{contains:function(){return false}}},body:{dataset:{csrf:"tok"},classList:{add:function(c){log.push('body+'+c)}}}};
function fire(k,e){(handlers[k]||[]).forEach(function(f){f(e)})}
function btn(attr,id,text){var b={dataset:{},textContent:text||"",classList:{add:function(){log.push("add")},remove:function(){}}};b.dataset[attr]=id;
  b.closest=function(sel){return sel==="["+(attr==="aopen"?"data-aopen":attr==="aprev"?"data-aprev":"data-aref")+"]"?b:null};return b}
function click(b){var e={target:b,prevented:false,preventDefault:function(){e.prevented=true}};fire("click",e);return e}
function setTimeout(fn){fn();return 1}
var A=[{id:"d:tower/a.md",kind:"doc",title:"方案 <b>",url:"/f/tower/a.md",reader_url:"/docs/r?doc=tower%2Fa.md",path:"~/h/a.md",size:2048,ext:"md",mt:Date.now()/1000-7200,unread:true},
{id:"f:delivery/r.pdf",kind:"file",title:"报价.pdf",url:"/session-file/s/delivery/r.pdf",reader_url:"",path:"~/Desktop/发客户/r.pdf",size:5242880,ext:"pdf",mt:Date.now()/1000-86400*3,unread:false},
{id:"f:delivery/s.png",kind:"image",title:"s.png",url:"/session-file/s/delivery/s.png?preview=1",reader_url:"",path:"~/Desktop/发客户/s.png",size:900,ext:"png",mt:Date.now()/1000-30,unread:false}];
function many(n){var o=[];for(var i=0;i<n;i++)o.push({id:"f:"+i,kind:"file",title:"文件"+i+(i===3?"-需求":""),url:"/u"+i,path:"~/x/"+i,mt:1000+i,unread:false});return o}
'''


@unittest.skipUnless(NODE, "需要 node")
class ArtsJs(unittest.TestCase):
    def run_js(self, action):
        src = SETUP + ui_arts.ARTS_JS + "\n" + action
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_list_rows_unread_and_escaping(self):
        got = self.run_js('''artSet(A);var h=artsHtml();console.log(JSON.stringify([(h.match(/class="art-row/g)||[]).length,h.includes("art-dot"),
h.includes("方案 &lt;b&gt;"),h.includes("方案 <b>"),h.includes("art-q"),h.includes("2 小时前"),h.includes("3 天前"),h.includes("刚刚"),artUnread(),artCount()]))''')
        self.assertEqual(got, [3, True, True, False, False, True, True, True, 1, 3])

    def test_unread_count_and_empty_state(self):
        got = self.run_js('''artSet(A.slice(1));var a=artUnread();artSet([]);var h=artList();console.log(JSON.stringify([a,artCount(),h.includes("还没有产物"),h.includes("art-row")]))''')
        self.assertEqual(got, [0, 0, True, False])

    def test_active_doc_highlights_matching_artifact_row(self):
        got = self.run_js('''var cur="tower/a.md";window.tnDocPane={open:function(){},active:function(){return cur}};artSet(A);
var on=artsHtml();cur="";var off=artsHtml();
console.log(JSON.stringify([on.includes('class="art-row un cur"'),on.includes('aria-current="true"'),off.includes(" cur"),off.includes("aria-current"),typeof window.tnArtsSync]))''')
        self.assertEqual(got, [True, True, False, False, "function"])

    def test_color_kind_badges_map_all_artifact_types(self):
        got = self.run_js('''var items=[
{id:"1",kind:"link",ext:"预览",title:"127.0.0.1:18792",url:"http://127.0.0.1:18792/",mt:0},
{id:"2",kind:"link",ext:"URL",title:"gh",url:"https://github.com",mt:0},
{id:"3",kind:"doc",ext:"md",title:"报告",url:"/f/a",mt:1},
{id:"4",kind:"file",ext:"docx",title:"a.docx",url:"/u",mt:1},
{id:"5",kind:"file",ext:"xlsx",title:"b.xlsx",url:"/u",mt:1},
{id:"6",kind:"file",ext:"pptx",title:"c.pptx",url:"/u",mt:1},
{id:"7",kind:"file",ext:"pdf",title:"d.pdf",url:"/u",mt:1},
{id:"8",kind:"image",ext:"png",title:"e.png",url:"/u",mt:1},
{id:"9",kind:"file",ext:"zip",title:"f.zip",url:"/u",mt:1}];
console.log(JSON.stringify(items.map(artKindKey)))''')
        self.assertEqual(got, ["preview", "link", "doc", "word", "excel", "ppt", "pdf", "image", "file"])

    def test_category_pills_show_only_when_multiple_kinds_and_filter_rows(self):
        got = self.run_js('''artSet(many(4));var single=artsHtml().includes("art-cats");
artSet(A.concat([{id:"u:http://127.0.0.1:18792/",kind:"link",title:"127.0.0.1:18792",url:"http://127.0.0.1:18792/",path:"http://127.0.0.1:18792/",ext:"预览",mt:0,unread:false}]));
var all=artsHtml();var c=btn("akat","image");c.closest=function(s){return s==="[data-akat]"?c:null};click(c);var imgs=artsHtml();
console.log(JSON.stringify([single,all.includes("全部 4"),all.includes("地址 1"),all.includes("讲解页 1"),all.includes("文档 1"),all.includes("图片 1"),(imgs.match(/class="art-row/g)||[]).length,imgs.includes("s.png"),imgs.includes("报价.pdf")]))''')
        self.assertEqual(got, [False, True, True, True, True, True, 1, True, False])

    def test_rail_list_caps_at_five_and_expands_in_place(self):
        got = self.run_js('''artSet(many(7));var rows=function(h){return (h.match(/art-row/g)||[]).length},a=artsHtml(),sheet=artList();
var tg=btn("axtog","1");tg.closest=function(s){return s==="[data-axtog]"?tg:null};click(tg);var b=artsHtml();click(tg);var c=artsHtml();AQ="文件";var d=artsHtml();
console.log(JSON.stringify([rows(a),a.includes("展开其余 2 份"),rows(sheet),sheet.includes("art-more"),rows(b),b.includes("收起"),rows(c),rows(d),d.includes("art-more"),AX]))''')
        self.assertEqual(got, [5, True, 7, False, 7, True, 5, 7, False, False])  # 手机面板照旧全列；有过滤词时显示全部、不出按钮

    def test_five_or_fewer_has_no_expand_button_and_mount_resets_expand(self):
        got = self.run_js('''artSet(many(5));var a=artsHtml().includes("art-more");artSet(many(7));AX=true;els.artsrc={dataset:{arts:"[]"}};mounts.forEach(function(f){f()});console.log(JSON.stringify([a,AX]))''')
        self.assertEqual(got, [False, False])

    def test_search_box_only_above_eight_and_filters_title_and_path(self):
        got = self.run_js('''artSet(many(8));var a=artsHtml().includes("art-q");artSet(many(9));var b=artsHtml();AQ="需求";var c=artsHtml();AQ="~/x/7";var d=artsHtml();AQ="没有这个";var e=artsHtml();
console.log(JSON.stringify([a,b.includes("art-q"),(c.match(/art-row/g)||[]).length,(d.match(/art-row/g)||[]).length,e.includes("没有匹配"),c.includes('value="需求"')]))''')
        self.assertEqual(got, [False, True, 1, 1, True, True])

    def test_mount_reads_first_paint_json_and_feed_replaces_it(self):
        got = self.run_js('''els.artsrc={dataset:{arts:JSON.stringify(A.slice(0,1))}};els.artm={dataset:{},innerHTML:""};AQ="x";mounts.forEach(function(f){f()});var a=[ARTS.length,AQ,els.artm.innerHTML.includes("产物 · 1")];
hooks.forEach(function(f){f({arts:A})});var b=ARTS.length;hooks.forEach(function(f){f({})});els.artsrc={dataset:{arts:"{坏"}};mounts.forEach(function(f){f()});
console.log(JSON.stringify([a,b,ARTS.length,log.includes("rail")]))''')
        self.assertEqual(got, [[1, "", True], 3, 0, True])

    def test_wide_click_routes_by_kind_and_contextmenu_opens_app_picker(self):
        got = self.run_js('''var calls=[],appended=[];window.tnDocPane={open:function(k,u,t){calls.push([k,u,t])}};
document.body.appendChild=function(el){appended.push(el)};document.createElement=function(tag){var b={tag:tag,children:[],style:{},offsetWidth:160,offsetHeight:90,appendChild:function(c){b.children.push(c)},insertAdjacentHTML:function(){},remove:function(){}};return b};
document.createTextNode=function(t){return{text:t}};var innerWidth=1200,innerHeight=800;
window.tnOpen={load:function(cb){cb({apps:[{id:"finder",name:"Finder",kind:"app"},{id:"wps",name:"WPS",kind:"app"}]})},icon:function(){return""}};
artSet(A);var e1=click(btn("aopen","d:tower/a.md"));var e2=click(btn("aopen","f:delivery/r.pdf"));
var cm={target:btn("aopen","d:tower/a.md"),clientX:100,clientY:120,preventDefault:function(){}};fire("contextmenu",cm);
var labels=appended[0].children.map(function(b){return b.children[0].text});appended[0].children[0].onclick();appended[0].children[1].onclick();
console.log(JSON.stringify([calls,fetches,labels,e1.prevented,e2.prevented,ARTS[0].unread]))''')
        self.assertEqual(got, [[["tower/a.md", "/f/tower/a.md", "方案 <b>"]],
                               [["/open", "POST", '{"open_art":"f:delivery/r.pdf"}'],
                                ["/open", "POST", '{"open_art":"d:tower/a.md","how":"finder"}'],
                                ["/open", "POST", '{"open_art":"d:tower/a.md","how":"app","app":"wps"}']],
                               ["在 Finder 中显示", "用 WPS 打开", "用系统默认方式打开"], True, True, False])

    def test_doc_click_narrow_goes_to_reader_page(self):
        got = self.run_js('''wide=false;window.tnDocPane={open:function(){throw Error("narrow must not inline")}};artSet(A);click(btn("aopen","d:tower/a.md"));console.log(JSON.stringify(location.href))''')
        self.assertEqual(got, "/docs/r?doc=tower%2Fa.md")

    def test_image_opens_lightbox_and_narrow_file_opens_signed_link(self):
        got = self.run_js('''var seen=[],tnViewer={open:function(x){seen.push(x)}};artSet(A);
click(btn("aopen","f:delivery/s.png"));wide=false;click(btn("aopen","f:delivery/r.pdf"));console.log(JSON.stringify([seen,opened,log.includes("matClose")]))''')
        self.assertEqual(got, [[["/session-file/s/delivery/s.png?preview=1"]], ["/session-file/s/delivery/r.pdf"], True])

    def test_link_artifact_opens_url_and_contextmenu_has_browser_and_copy(self):
        got = self.run_js('''var appended=[],copied=[],browserIn=[];
document.body.appendChild=function(el){appended.push(el)};document.createElement=function(tag){var b={tag:tag,children:[],style:{},offsetWidth:160,offsetHeight:90,appendChild:function(c){b.children.push(c)},insertAdjacentHTML:function(){},remove:function(){}};return b};
document.createTextNode=function(t){return{text:t}};var innerWidth=1200,innerHeight=800,navigator={userAgent:"Mozilla"};
window.tnBrowserOpen=function(u){browserIn.push(u)};window.tnCopy=function(u){copied.push(u)};
artSet([{id:"u:http://127.0.0.1:18792/",kind:"link",title:"127.0.0.1:18792",url:"http://127.0.0.1:18792/",path:"http://127.0.0.1:18792/",ext:"预览",mt:0,unread:false}]);
var h=artsHtml();click(btn("aopen","u:http://127.0.0.1:18792/"));
fire("contextmenu",{target:btn("aopen","u:http://127.0.0.1:18792/"),clientX:50,clientY:60,preventDefault:function(){}});
var labels=appended[0].children.map(function(b){return b.children[0].text});
appended[0].children[0].onclick();appended[0].children[1].onclick();appended[0].children[2].onclick();
console.log(JSON.stringify([h.includes("art-local")&&h.includes("art-pill")&&h.includes(">预览<")&&!h.includes("<small>")&&!h.includes("title="),opened,labels,browserIn,fetches,copied]))''')
        self.assertEqual(got, [True, ["http://127.0.0.1:18792/"], ["用内部浏览器打开", "用外部浏览器打开", "复制链接"],
                               ["http://127.0.0.1:18792/"], [["/open", "POST", '{"url":"http://127.0.0.1:18792/","how":"browser_out"}']],
                               ["http://127.0.0.1:18792/"]])

    def test_reference_inserts_title_and_path_and_closes_drawer(self):
        got = self.run_js('''var ins=[];window.tnComposer={insert:function(t){ins.push(t);return true}};artSet(A);var b=btn("aref","f:delivery/r.pdf","引用"),e=click(b);
console.log(JSON.stringify([ins,e.prevented,log.includes("matClose"),b.textContent]))''')
        self.assertEqual(got, [["产物《报价.pdf》：~/Desktop/发客户/r.pdf"], True, True, "引用"])

    def test_reference_reports_when_composer_cannot_take_it(self):
        got = self.run_js('''window.tnComposer={insert:function(){return false}};artSet(A);var b=btn("aref","d:tower/a.md","引用");click(b);
console.log(JSON.stringify([b.textContent,log.includes("matClose"),log.includes("add")]))''')
        self.assertEqual(got, ["引用", False, True])  # setTimeout 立即执行，文字已还原；没关抽屉、加过提示样式

    def test_phone_entry_button_shows_with_arts_and_opens_drawer_at_the_list(self):
        got = self.run_js('''var b={hidden:true},d={hidden:true},sc=[];els.artbtn=b;els.artdot=d;els.artm={dataset:{},scrollIntoView:function(o){sc.push(o.block)}};
artSet([]);var a=b.hidden;artSet(A);var s1=[b.hidden,d.hidden];artSet(A.slice(1));var s2=[b.hidden,d.hidden];
var e={target:{closest:function(s){return s==="#artbtn"?{}:null}},preventDefault:function(){}};fire("click",e);console.log(JSON.stringify([a,s1,s2,log.includes("body+matopen"),sc]))''')
        self.assertEqual(got, [True, [False, False], [False, True], True, ["start"]])

    def test_unknown_id_and_unrelated_clicks_are_ignored(self):
        got = self.run_js('''artSet(A);var e=click(btn("aopen","nope"));var e2={target:{closest:function(){return null}},preventDefault:function(){throw Error("x")}};fire("click",e2);
console.log(JSON.stringify([e.prevented,opened.length,location.href]))''')
        self.assertEqual(got, [False, 0, ""])

    def test_filter_input_events_repaint_and_respect_ime(self):
        got = self.run_js('''artSet(many(12));var inp={value:"需求",classList:{contains:function(c){return c==="art-q"}}};log.length=0;
fire("input",{target:inp,isComposing:true});var a=[AQ,log.length];fire("compositionstart",{target:inp});var ime=TG.ime;fire("input",{target:inp,isComposing:true});var b=AQ;
fire("compositionend",{target:inp});console.log(JSON.stringify([a,ime,b,TG.ime,AQ]))''')
        self.assertEqual(got, [["", 0], True, "", False, "需求"])  # 输入法选词中不重画；上屏后才过滤


@unittest.skipUnless(NODE, "需要 node")
class ComposerInsert(unittest.TestCase):
    def run_js(self, action):
        r = subprocess.run([NODE, "-e", PEND_SETUP + pend.PEND_JS + "\nmountAll();\n" + action], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_insert_at_cursor_fires_input_and_focuses(self):
        got = self.run_js('''document.body.appendChild(t);t.value="请改一下";t.selectionStart=t.selectionEnd=4;var ev=0;t.addEventListener("input",function(){ev++});
var ok=window.tnComposer.insert("  产物《A》：~/a.md \\r\\n"),v1=t.value;t.value="";t.selectionStart=t.selectionEnd=0;window.tnComposer.insert("产物《B》：~/b.md");
console.log(JSON.stringify([ok,v1,ev,t.value,document.activeElement===t]))''')
        self.assertEqual(got, [True, "请改一下\n产物《A》：~/a.md ", 2, "产物《B》：~/b.md ", True])

    def test_insert_refuses_blank_text_and_unusable_composer(self):
        got = self.run_js('''document.body.appendChild(t);var a=window.tnComposer.insert("   ");t.readOnly=true;var b=window.tnComposer.insert("x");console.log(JSON.stringify([a,b,t.value]))''')
        self.assertEqual(got, [False, False, ""])


class Assembly(unittest.TestCase):
    def test_page_wires_arts_after_docpane_and_defines_styles(self):
        js = page.page_js()
        self.assertIn(ui_arts.ARTS_JS, js)
        self.assertLess(js.index(docpane.DP_JS), js.index(ui_arts.ARTS_JS))
        self.assertIn(ui_arts.ARTS_CSS, page.page_css())
        self.assertIn("window.tnDocPane={open:openInline,active:", docpane.DP_JS)
        self.assertIn("insert:function(text)", pend.PEND_JS)

    def test_whole_page_script_still_parses(self):
        if not NODE:
            self.skipTest("需要 node")
        body = page.page_js().removeprefix("<script>").split("</script>", 1)[0]
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(body)
        r = subprocess.run([NODE, "--check", f.name], capture_output=True, text=True)
        Path(f.name).unlink()
        self.assertEqual(r.returncode, 0, r.stderr[:600])

    def test_rail_uses_stacked_sections_not_an_arts_tab(self):
        self.assertIn("var s=secHtml()", diff.DIFF_JS)
        self.assertIn("railSet(r,h+s,!(h||s)||!RAIL())", diff.DIFF_JS)  # 三区全空且没 Codex 页签：右栏照旧藏着
        self.assertNotIn("artTab", codex.JS)
        self.assertNotIn('data-rt="arts"', ui_arts.ARTS_JS)

    def test_core_js_without_plugins_defines_rt_and_matclose_and_renders_rail(self):
        """不自造 RT / matClose：纯核心 JS（关掉所有插件）执行 rail() 不得报 ReferenceError。"""
        if not NODE:
            self.skipTest("需要 node")
        rt = re.search(r'var RT="work",MATH="";', page.JS)[0]  # 用核心自己的定义，不在测试里另造
        self.assertIn("function matClose(", page.JS)
        script = (
            'var P="p",mounts=[],hooks=[],CXHTML="",GOALH="",SECD=false,CG=null,TG={ime:false};\n'
            'function RAIL(){return true}\n'
            'function codexTabs(){return ""}\n'
            'function secHtml(){return "<div class=rsec>ok</div>"}\n'
            'function tgReset(){}function loadGit(){}\n'
            'var railEl={dataset:{},innerHTML:"",hidden:true,querySelector:function(){return null},querySelectorAll:function(){return []}};\n'
            'var mainEl={dataset:{view:"chat"},classList:{toggle:function(){}}};\n'
            'function $(id){return id==="rail"?railEl:id==="main"?mainEl:null}\n'
            'var window={addEventListener:function(){}};\n'
            'var document={activeElement:null,documentElement:{classList:{contains:function(){return false}}},body:{classList:{remove:function(){},toggle:function(){}}},addEventListener:function(){}};\n'
            'function MutationObserver(){this.observe=function(){}}\n'
        )
        # 提取纯核心 page.JS 中 DIFF_JS 和（应留在核心的）matClose/RT 片段直接运行
        core_body = page.JS.removeprefix("<script>(function(){").split("mount()})()</script>", 1)[0]
        self.assertIn("function matClose(", core_body)
        r = subprocess.run([NODE, "-e", script + rt + diff.DIFF_JS + "\nrail();console.log(railEl.innerHTML,railEl.hidden)"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("<div class=rsec>ok</div>", r.stdout)

    def test_filter_keeps_focus_across_repaint(self):
        self.assertIn('["tg-q","art-q"].filter', diff.DIFF_JS)
        self.assertIn('querySelector("."+q)', diff.DIFF_JS)

    def test_narrow_sheet_list_hides_with_codex_view_and_wide_drawer(self):
        self.assertIn("#matbody[hidden]+#artm{display:none}", ui_arts.ARTS_CSS)
        self.assertIn("function artSheet()", ui_arts.ARTS_JS)

    def test_module_is_small(self):
        self.assertLessEqual(len(Path(ui_arts.__file__).read_text().splitlines()), 300)
        for fn in ui_arts.ARTS_JS.split("\nfunction ")[1:]:
            self.assertLessEqual(len(fn.split("\n")), 50)


if __name__ == "__main__":
    unittest.main()
