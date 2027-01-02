"""工作/个人页签：服务端 hub 的呈现、真实筛选脚本与轮询重绘。"""
import json
import shutil
import subprocess
import unittest
from html.parser import HTMLParser
from unittest import mock

from tests.test_mirror_list import listing


class Markup(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class TestGroupFoldRemoved(unittest.TestCase):
    def test_no_company_group_folding_but_tags_kept(self):
        import tower_app.features.web.home.mirror_ui_hub as mirror_ui_hub
        self.assertNotIn("grpFold", mirror_ui_hub.JS)
        self.assertNotIn("h3.grp", mirror_ui_hub.CSS)
        self.assertIn(".side .ct", mirror_ui_hub.CSS)


class TestHubMarkup(unittest.TestCase):
    def render(self, pins=("w1:p1", "w1:p2")):
        panes = [dict(id="w1:p" + str(i), name=name, hub=hub, status=status, color="#000")
                 for i, name, hub, status in ((1, "#9 工作", "work", "做完"),
                                             (2, "#2 个人", "personal", "做完"),
                                             (3, "#1 工作", "work", "在跑"))]
        items = [dict(id=p["id"], tier=1 if p["id"] == "w1:p2" else 3) for p in panes]
        with mock.patch.object(listing.prio, "build", return_value=items), \
                mock.patch.object(listing.tiers, "qtier", side_effect=lambda it: it["tier"]):
            return listing.side([("Tower", panes)], "w1:p2", pins)

    def test_tabs_counts_and_single_original_list(self):
        text = self.render()
        tags = Markup(text).tags
        tabs = [a for t, a in tags if t == "button" and "data-hub-tab" in a]
        self.assertEqual([a["data-hub-tab"] for a in tabs], ["all", "work", "personal"])
        self.assertEqual([a["aria-selected"] for a in tabs], ["true", "false", "false"])
        for key, count in (("all", 3), ("work", 2), ("personal", 1)):
            self.assertIn(f'data-hub-count="{key}">{count}</span>', text)
        self.assertNotIn("hub-section", text)
        self.assertNotIn("hub-heading", text)
        # 同一 space 内逐行消费服务端归属，不能由 space 推断。
        rows = [a for t, a in tags if t == "div" and "data-hub" in a]
        self.assertEqual([a["data-hub"] for a in rows], ["work", "personal", "work"])
        self.assertIn('data-hub-wait="personal"', text)

    def test_original_pin_and_number_order_across_hubs(self):
        text = self.render()
        rows = [a for t, a in Markup(text).tags if t == "a" and "data-pid" in a]
        self.assertEqual([a["data-pid"] for a in rows], ["w1:p1", "w1:p2", "w1:p3"])
        self.assertEqual(text.count('<h3>置顶</h3>'), 1)
        self.assertEqual(text.count('<h3>全部会话</h3>'), 1)
        self.assertEqual(text.count('class="pin"'), 3)

    def test_orange_marker_uses_final_existing_indicator(self):
        with mock.patch.object(listing, "indicator", return_value=("var(--old)", "等你点选")):
            tags = Markup(self.render()).tags
        markers = [a for _, a in tags if "data-hub-wait" in a]
        self.assertEqual(markers, [])

    def test_without_pins_original_number_order_crosses_hubs(self):
        text = self.render(pins=())
        rows = [a for t, a in Markup(text).tags if t == "a" and "data-pid" in a]
        self.assertEqual([a["data-pid"] for a in rows], ["w1:p3", "w1:p2", "w1:p1"])
        self.assertNotIn("<h3>", text)

    def test_counts_lines_not_executors(self):
        from tower_app.features.web.home import mirror_ui_hub as hub
        ps = [{"id": "L", "line_root": "L"}, {"id": "X", "line_root": "L"}, {"id": "R"}]  # X 是 L 线的执行者
        text = hub.tabs({"work": [("s", ps)], "personal": []}, set())
        self.assertIn('data-hub-count="work">2</span>', text)
        self.assertIn('data-hub-count="all">2</span>', text)

    def test_empty_list_still_has_three_tabs_and_zero_counts(self):
        with mock.patch.object(listing.prio, "build", return_value=[]):
            text = listing.side([], None)
        self.assertEqual(text.count('role="tab"'), 3)
        self.assertEqual(text.count('>0</span>'), 3)

    def test_all_view_renders_work_and_personal_badges_without_nesting(self):
        import tower_app.features.web.home.mirror_ui_hub as mirror_ui_hub
        text = self.render()
        self.assertEqual(text.count('class="hb-pill"'), 3)
        self.assertEqual(text.count('>工作</span>'), 2)
        self.assertEqual(text.count('>个人</span>'), 1)
        # 子会话不重复打归属标签；无副行与有副行均只放各自正确位置
        nested = listing._row(dict(id="w1:p9", name="子任务", hub="work", status="在跑", color="#000", nested=True), None, (), {"w1:p9": "run"})
        self.assertNotIn('hb-pill', nested)
        single = listing._row(dict(id="w1:p8", name="单行会话", hub="personal", status="做完", color="#000"), None, (), {"w1:p8": "idle"})
        self.assertNotIn('row-bottom', single)
        self.assertIn('class="hb-pill"', single)
        self.assertIn('.side a .row-bottom>.hb-pill{order:-1}', mirror_ui_hub.CSS)
        self.assertIn('[data-hub-view="all"] .hb-pill', mirror_ui_hub.CSS)
        self.assertIn('.side .pr[data-hub="work"] .hb-pill', mirror_ui_hub.CSS)
        self.assertIn('.side .pr[data-hub="personal"] .hb-pill', mirror_ui_hub.CSS)


SETUP = r'''
var hooks=[],mounts=[],P='',pdU=0,lastSide='',saved=[],stored=START;
var localStorage={getItem(){if(THROW_READ)throw Error('denied');return stored},setItem(k,v){if(THROW_WRITE)throw Error('full');saved.push([k,v]);stored=v}};
function row(s,key,search){return {tagName:'DIV',textContent:s,dataset:{hub:key,search:search},style:{}}}
function head(){return {tagName:'H3',style:{}}}
var rows=[row('工作甲','work'),row('个人甲','personal'),row('工作乙','work')],heads=[head(),head()];
var tabs=['all','work','personal'].map(key=>({dataset:{hubTab:key},attrs:{},setAttribute(k,v){this.attrs[k]=v}}));
var listeners={},sl={dataset:{},children:[{tagName:'DIV',dataset:{}},heads[0],rows[0],rows[1],heads[1],rows[2]],querySelectorAll(s){return s==='[data-hub-tab]'?tabs:[]},addEventListener(k,f){listeners[k]=f}};
function filt(){hubFilter()};function click(key){var b=tabs.find(b=>b.dataset.hubTab===key);listeners.click({target:{closest(){return b}},preventDefault(){}})};
'''


@unittest.skipUnless(shutil.which("node"), "需要 node 执行真实页签脚本")
class TestHubScript(unittest.TestCase):
    def run_js(self, action="", start=None, read_error=False, write_error=False):
        import tower_app.features.web.home.mirror_ui_hub as mirror_ui_hub
        setup = (SETUP.replace("START", json.dumps(start)).replace("THROW_READ", str(read_error).lower())
                 .replace("THROW_WRITE", str(write_error).lower()))
        finish = action + ";console.log(JSON.stringify({heads:heads.map(h=>h.style.display),rows:rows.map(r=>r.style.display),tabs:tabs.map(b=>b.attrs['aria-selected']),hubView:sl.dataset.hubView,saved}))"
        result = subprocess.run(["node", "-e", setup + mirror_ui_hub.JS + finish], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_default_all_and_invalid_saved_value(self):
        for value in (None, "unknown"):
            data = self.run_js(start=value)
            self.assertEqual(data["rows"], ["", "", ""])
            self.assertEqual(data["tabs"], ["true", "false", "false"])

    def test_saved_selection_is_restored_and_can_switch(self):
        self.assertEqual(self.run_js(start="personal")["rows"], ["none", "", "none"])
        self.assertEqual(self.run_js(start="personal")["hubView"], "personal")
        self.assertEqual(self.run_js("click('work')")["hubView"], "work")
        self.assertEqual(self.run_js("click('work');click('all')")["hubView"], "all")
        data = self.run_js("click('work')")
        self.assertEqual(data["rows"], ["", "none", ""])
        self.assertEqual(data["saved"], [["tower.sessionHub", "work"]])

    def test_storage_read_and_write_failures_keep_ui_working(self):
        self.assertEqual(self.run_js(read_error=True)["rows"], ["", "", ""])
        data = self.run_js("click('personal')", write_error=True)
        self.assertEqual(data["rows"], ["none", "", "none"])

    def test_sidebar_shortcut_uses_tab_storage(self):
        from tests import jsguard
        from tower_app.features.web.chat import mirror_keys
        data = self.run_js('''
var window={},self={},top=self,navigator={userAgent:''},events={};
var document={getElementById:id=>id==='sidelist'?sl:null};
function addEventListener(key,fn){events[key]=fn}
tabs.forEach(tab=>{tab.click=()=>click(tab.dataset.hubTab);tab.getAttribute=key=>tab.attrs[key]});
''' + jsguard.scripts(mirror_keys.JS)[0] + ''';
events.keydown({key:'ArrowRight',code:'ArrowRight',metaKey:true,preventDefault(){},stopImmediatePropagation(){}});
''')
        self.assertEqual(data['saved'], [['tower.sessionHub', 'work']])
        self.assertEqual(data['rows'], ['', 'none', ''])

    def test_replacement_list_uses_current_selection(self):
        data = self.run_js("click('personal');rows=[row('新工作','work'),row('新个人','personal')];sl.children=[heads[0],...rows];filt()")
        self.assertEqual(data["rows"], ["none", ""])
        self.assertEqual(data["tabs"], ["false", "false", "true"])


PIN_SETUP = r'''
var listeners={},saved=[],lp=null,held=false,lastSide='',navigator={},q=null;
function pinned(id,key,y){return {tagName:'DIV',dataset:{hub:key},style:{},
  classList:{add(){},remove(){}},querySelector(){return {dataset:{pid:id}}},
  getBoundingClientRect(){return {top:y,height:10}}}}
var rows=[pinned('w1','work',0),pinned('p1','personal',10),pinned('w2','work',20),pinned('p2','personal',30)];
var sl={children:rows.slice(),closest(){return null},classList:{add(){},remove(){}},scrollTop:0,
  querySelectorAll(s){return s==='.pr.pinned'?this.children:[]},addEventListener(k,f){listeners[k]=f},
  getBoundingClientRect(){return {top:0,bottom:100}},setPointerCapture(){},releasePointerCapture(){},
  insertBefore(r,ref){this.children.splice(this.children.indexOf(r),1);var i=this.children.indexOf(ref);this.children.splice(i<0?this.children.length:i,0,r)}};
rows.forEach(r=>{r.parentNode=sl;Object.defineProperty(r,'nextSibling',{get(){return sl.children[sl.children.indexOf(r)+1]||null}})});
function drag(id,y){var r=rows.find(r=>r.querySelector().dataset.pid===id),target={closest(s){return s==='.pr.pinned'?r:null}},e={target,button:0,clientX:0,clientY:50,pointerId:1,pointerType:'mouse'};
  listeners.pointerdown(e);listeners.pointermove({...e,clientY:y});listeners.pointerup({...e,clientY:y})}
'''


@unittest.skipUnless(shutil.which("node"), "需要 node 执行真实置顶脚本")
class TestHubPinSort(unittest.TestCase):
    def test_touch_source_stays_visible_at_origin_and_cancel_clears_target(self):
        from tower_app.features.web.home.mirror_ui_pinsort import SORT_JS
        gesture = r"""
rows.forEach(row=>{
  const names=new Set();
  row.classList={add(...xs){xs.forEach(x=>names.add(x))},
    remove(...xs){xs.forEach(x=>names.delete(x))},contains(x){return names.has(x)}};
});
const source=rows[0],target={closest(s){return ['.pr.pinned','.pin-grip'].includes(s)?source:null}};
const e={target,button:0,clientX:40,clientY:5,pointerId:7,pointerType:'touch'};
listeners.pointerdown(e);
listeners.pointermove({...e,clientY:22});
const markers=rows.filter(r=>r.classList.contains('ins-b')||r.classList.contains('ins-a'));
const marked=source.classList.contains('lift') && markers.length===1 && markers[0]===rows[2]
  && rows[2].classList.contains('ins-b');
const translated=source.style.transform;
listeners.pointercancel(e);
console.log(JSON.stringify([marked,translated||'',dg,pdU,rows.some(r=>
  ['lift','ins-b','ins-a'].some(c=>r.classList.contains(c))),pIds()]));
"""
        result = subprocess.run(["node", "-e", PIN_SETUP + SORT_JS + gesture],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         [True, "", None, 0, False, ["w1", "p1", "w2", "p2"]])

    def test_drag_all_and_filtered_keeps_hidden_pins_and_visible_order(self):
        import tower_app.features.web.home.mirror_ui_hub as mirror_ui_hub
        import tower_app.features.web.home.mirror_ui_pinsort as mirror_ui_pinsort
        # 覆盖全部/类别/搜索过滤、隐藏目标、仅一行可见及向后拖动。
        cases = [("", "p2", -10, ["p2", "w1", "p1", "w2"]),
                 ("rows.filter(r=>r.dataset.hub==='personal').forEach(r=>r.style.display='none');",
                  "w2", -10, ["w2", "w1", "p1", "p2"]),
                 ("rows[2].style.display='none';", "p2", -10, ["p2", "w1", "p1", "w2"]),
                 ("rows[0].style.display='none';", "p2", -10, ["w1", "p2", "p1", "w2"]),
                 ("rows.filter(r=>r!==rows[2]).forEach(r=>r.style.display='none');", "w2", -10, None),
                 ("", "w1", 100, ["p1", "w2", "p2", "w1"]),
                 ("rows[3].style.display='none';", "w1", 100, ["p1", "w2", "w1", "p2"])]
        for filtering, pid, y, expected in cases:
            with self.subTest(pid=pid, filtering=filtering):
                # 筛选单独执行已测真实 hubFilter；此处运行真实 pointer 拖拽及 pIds。
                script = (PIN_SETUP + mirror_ui_hub.JS + mirror_ui_pinsort.SORT_JS
                          + "pSave=function(ids){saved.push(ids)};" + filtering
                          + f"drag('{pid}',{y});console.log(JSON.stringify(saved))")
                result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), [expected] if expected else [])
