"""右栏分区壳（产物 / 任务 / 改动同屏堆叠）：node 里跑注入的 JS（假 DOM、假 localStorage），再核对装配。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_diff as diff
import tower_app.features.web.chat.mirror_sessions_ui as page
import tower_app.features.web.chat.mirror_ui_arts as ui_arts
import tower_app.features.web.chat.mirror_ui_railsec as sec

NODE = shutil.which("node")

SETUP = r'''
var P="p",RT="work",hooks=[],mounts=[],handlers={},log=[],GOALH="",GIT="",ARTS=[],store={};
function artUnread(){return ARTS.filter(function(x){return x.unread}).length}
function artsHtml(){return "<ARTS>"}
function tgRailHtml(){return GIT}
function tgData(){return GITD}var GITD=null;function tgNotRepo(){return false}function tgGroup(k){return GITD.g[k]||[]}function tgRows(k){return tgGroup(k).filter(function(f){return !f.rest})}
var RAIL_EXT={railHtml:tgRailHtml,railCount:function(){try{var d=tgData();if(!d||tgNotRepo(d))return 0;return tgRows("staged").length+tgRows("unstaged").length+tgRows("untracked").length}catch(e){return 0}}};
function $(id){return id==="rail"?railEl:null}
var secEls=[];function mkSec(k,top,h){var s={dataset:{sec:k},cls:{},getBoundingClientRect:function(){return{top:top,height:h}},
 classList:{add:function(){for(var i=0;i<arguments.length;i++)s.cls[arguments[i]]=1},remove:function(){for(var i=0;i<arguments.length;i++)delete s.cls[arguments[i]]}}};return s}
var railEl={querySelectorAll:function(){return secEls}};
var localStorage={getItem:function(k){return k in store?store[k]:null},setItem:function(k,v){store[k]=String(v)}};
var window={},document={addEventListener:function(k,fn){(handlers[k]=handlers[k]||[]).push(fn)},body:{classList:{add:function(c){log.push("+"+c)},remove:function(c){log.push("-"+c)}}}};
var railCalls=0;function rail(){railCalls++}
function fire(k,e){(handlers[k]||[]).forEach(function(f){f(e)})}
function head(k,drag){var s=mkSec(k,0,0),h={dataset:{sfold:k}};if(drag!==false)h.dataset.sdrag="1";
  h.closest=function(sel){return sel===".rsec-h"||(sel===".rsec-h[data-sdrag]"&&h.dataset.sdrag)?h:sel===".rsec"?s:null};return h}
var ALL=function(){ARTS=[{id:"a",unread:true},{id:"b"}];GOALH='<div class="rc gc"><h4>任务</h4><div class="gp">完成 2/5</div></div>';GITD={g:{staged:[1],unstaged:[1,2],untracked:[]}};GIT="<GIT>"};
function order(h){return (h.match(/data-sec="(\w+)"/g)||[]).map(function(x){return x.slice(10,-1)})}
'''


@unittest.skipUnless(NODE, "需要 node")
class RailSectionsJs(unittest.TestCase):
    def run_js(self, action, pre=""):
        src = SETUP + pre + sec.RAILSEC_JS + "\n" + action
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_default_order_is_arts_goals_git_with_summaries(self):
        got = self.run_js('''ALL();var h=secHtml();console.log(JSON.stringify([order(h),h.includes("2 份"),h.includes("art-dot"),h.includes('<span class="rsec-s">2/5</span>'),h.includes("3 个文件"),
h.includes("rsec-g"),(h.match(/data-sdrag="1"/g)||[]).length,h.includes("<ARTS>"),h.includes("<GIT>")]))''')
        self.assertEqual(got, [["arts", "goals", "git"], True, True, True, True, False, 3, True, False])  # 改动区默认只有一行，不画文件列表

    def test_git_summary_skips_other_peoples_files(self):
        got = self.run_js('''ALL();var h1=secSum("git");GITD.g={unstaged:[{path:"a"},{path:"b",rest:true}],untracked:[{path:"c",rest:true}]};var h2=secSum("git");
GITD.g={untracked:[{path:"c",rest:true}]};console.log(JSON.stringify([h1,h2,secSum("git")]))''')
        self.assertEqual(got, ["3 个文件", "1 个文件", ""])

    def test_git_is_one_line_until_opened_and_only_for_that_session(self):
        got = self.run_js('''ALL();store[SEC_KEY]=JSON.stringify({collapsed:{git:false}});SEC=secLoad();var o=[],woke=0,git=function(){return secHtml().includes("<GIT>")};
RAIL_EXT.wake=function(){woke++};RAIL_EXT.railSum=function(){return "<SUM>"};o.push(git(),secHtml().includes("<SUM>"));
window.tnRailSections.toggle("git");o.push(git(),woke);mounts.forEach(function(f){f()});o.push(git());
P="q";o.push(git());mounts.forEach(function(f){f()});P="p";o.push(git());console.log(JSON.stringify(o))''')
        # 旧设置里存着「展开」也不算；点开才画、才去查；同一会话重画不收起；换会话收成一行，切回来也是一行
        self.assertEqual(got, [False, True, True, 1, True, False, False])

    def test_empty_sections_are_not_rendered_and_all_empty_stays_hidden(self):
        got = self.run_js('''var a=secHtml();ALL();GOALH="";var b=order(secHtml());GIT="";ARTS=[];GOALH="x";var c=secHtml();console.log(JSON.stringify([a,b,order(c),c.includes("data-sdrag")]))''')
        self.assertEqual(got, ["", ["arts", "git"], ["goals"], False])  # 全空 → 空串（右栏藏着）；只剩一区不标可拖

    def test_cron_tasks_render_inside_goals_section_and_summary(self):
        got = self.run_js('''var esc=function(s){return String(s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})};
GOALH="";hooks.forEach(function(f){f({crons:[{id:"b1",title:"写今天的日报（工作日）",schedule:"工作日 22:42",recurring:true}]})});
var h=secHtml();console.log(JSON.stringify([order(h),h.includes("定时任务"),h.includes("写今天的日报（工作日）"),h.includes("工作日 22:42"),secSum("goals")]))''')
        self.assertEqual(got, [["goals"], True, True, True, "1 定时"])

    def test_goal_summary_falls_back_to_item_count(self):
        got = self.run_js('''GOALH='<ul><li>a</li><li>b</li></ul>';console.log(JSON.stringify([secSum("goals"),(GOALH="<div>x</div>",secSum("goals"))]))''')
        self.assertEqual(got, ["2 项", ""])

    def test_each_section_collapses_independently_and_persists(self):
        got = self.run_js('''ALL();var h0=head("goals");fire("click",{target:{closest:function(s){return s===".rsec-g"?null:s===".rsec-h"?h0:null}}});
var h=secHtml(),saved=JSON.parse(store[SEC_KEY]);var arts=h.split('data-sec="arts"')[1].split("</section>")[0],goals=h.split('data-sec="goals"')[1].split("</section>")[0];
SEC=secLoad();console.log(JSON.stringify([saved.collapsed,arts.includes("rsec-b"),goals.includes("rsec-b"),goals.includes('aria-expanded="false"'),SEC.collapsed.goals,railCalls]))''')
        self.assertEqual(got, [{"kids": False, "arts": False, "goals": True, "git": True}, True, False, True, True, 1])

    def test_drag_past_threshold_skips_click_fold_while_short_click_folds(self):
        got = self.run_js('''ALL();secEls=[mkSec("arts",0,100),mkSec("goals",100,100),mkSec("git",200,100)];
var h=head("arts");fire("pointerdown",{target:h,button:0,clientY:20});fire("pointermove",{clientY:22});fire("pointerup",{});fire("click",{target:h});var a=SEC.collapsed.arts;
fire("pointerdown",{target:h,button:0,clientY:20});fire("pointermove",{clientY:260});fire("pointerup",{});fire("click",{target:h});var b=[SEC.collapsed.arts,SEC.order.slice()];
console.log(JSON.stringify([a,b]))''')
        self.assertEqual(got, [True, [True, ["kids", "goals", "git", "arts"]]])

    def test_keyboard_toggle_and_reorder(self):
        got = self.run_js('''ALL();var h=head("git");fire("keydown",{key:"Enter",target:h,preventDefault:function(){}});var a=SEC.collapsed.git;
fire("keydown",{key:"ArrowUp",target:h,preventDefault:function(){}});var b=SEC.order.slice();fire("keydown",{key:"ArrowUp",target:h,preventDefault:function(){}});fire("keydown",{key:"ArrowUp",target:h,preventDefault:function(){}});var c=SEC.order.slice();
console.log(JSON.stringify([a,b,c,JSON.parse(store[SEC_KEY]).order]))''')
        self.assertEqual(got, [False, ["kids", "arts", "git", "goals"], ["kids", "git", "arts", "goals"], ["kids", "git", "arts", "goals"]])  # 到顶后再按 ↑ 不动

    def test_reorder_api_only_counts_visible_neighbours_and_persists(self):
        got = self.run_js('''ALL();GOALH="";var m=window.tnRailSections.move("arts",1);var o1=SEC.order.slice();var r=window.tnRailSections.reorder("goals","arts",true);
var o2=SEC.order.slice();var bad=window.tnRailSections.reorder("nope","arts",false);SEC=secLoad();console.log(JSON.stringify([m,o1,r,o2,bad,SEC.order]))''')
        self.assertEqual(got, [True, ["kids", "goals", "git", "arts"], True, ["kids", "git", "arts", "goals"], False, ["kids", "git", "arts", "goals"]])

    def test_pointer_drag_reorders_marks_target_and_pauses_rail(self):
        got = self.run_js('''ALL();secEls=[mkSec("arts",0,100),mkSec("goals",100,100),mkSec("git",200,100)];
var h=head("arts");fire("pointerdown",{target:h,button:0,clientY:20});var beforeMove=!!SECD;
fire("pointermove",{clientY:260});var dragging=!!SECD,mark=[secEls[2].cls["drop-b"]||0,secEls[2].cls["drop-a"]||0,secEls[0].cls.dragging||0];
fire("pointermove",{clientY:120});var mark2=[secEls[1].cls["drop-a"]||0,secEls[2].cls["drop-b"]||0];
fire("pointermove",{clientY:290});var before=railCalls;fire("pointerup",{});
console.log(JSON.stringify([beforeMove,dragging,mark,mark2,SEC.order,JSON.parse(store[SEC_KEY]).order,SECD,railCalls-before,log.indexOf("+rsec-drag")>=0,log.indexOf("-rsec-drag")>=0]))''')
        self.assertEqual(got, [False, True, [1, 0, 1], [1, 0], ["kids", "goals", "git", "arts"], ["kids", "goals", "git", "arts"], None, 1, True, True])

    def test_pointer_cancel_and_plain_pointerdown_do_nothing(self):
        got = self.run_js('''ALL();secEls=[mkSec("arts",0,100),mkSec("goals",100,100),mkSec("git",200,100)];
fire("pointerdown",{target:{closest:function(){return null}},button:0});var a=SECD;fire("pointerdown",{target:head("arts"),button:2});var b=SECD;
fire("pointerdown",{target:head("arts"),button:0,clientY:10});fire("pointermove",{clientY:290});fire("pointercancel",{});console.log(JSON.stringify([a,b,SECD,SEC.order,store[SEC_KEY]||null]))''')
        self.assertEqual(got, [None, None, None, ["kids", "arts", "goals", "git"], None])

    def test_bad_or_partial_storage_falls_back_and_fills_missing(self):
        got = self.run_js('''store[SEC_KEY]="{坏";var a=secLoad();store[SEC_KEY]=JSON.stringify({order:["git","x","git"],collapsed:{arts:1}});var b=secLoad();
console.log(JSON.stringify([a.order,a.collapsed,b.order,b.collapsed]))''')
        self.assertEqual(got, [["kids", "arts", "goals", "git"], {"kids": False, "arts": False, "goals": False, "git": True},
                               ["kids", "git", "arts", "goals"], {"kids": False, "arts": True, "goals": False, "git": True}])

    def test_repaint_keeps_order_collapse_and_arts_state(self):
        got = self.run_js('''ALL();window.tnRailSections.move("git",-1);window.tnRailSections.toggle("goals");var a=secHtml();hooks.length;ARTS=ARTS.slice();var b=secHtml();SEC=secLoad();var c=secHtml();
console.log(JSON.stringify([a===b,b===c,order(c)]))''')
        self.assertEqual(got, [True, True, ["arts", "git", "goals"]])  # 5 秒一轮的重画（含刷新页面重读 localStorage）顺序和折叠不变


class Assembly(unittest.TestCase):
    def test_page_wires_sections_after_arts_and_before_goal_card(self):
        js = page.JS
        self.assertIn(sec.RAILSEC_JS, js)
        self.assertLess(js.index(ui_arts.ARTS_JS), js.index(sec.RAILSEC_JS))
        self.assertIn(sec.RAILSEC_CSS, page.CSS)

    def test_rail_pauses_while_dragging_and_scroll_is_kept(self):
        self.assertIn("if(!r||RAIL_EXT.ime||SECD)return", diff.DIFF_JS)
        self.assertIn('querySelectorAll(".rsec-b")', diff.DIFF_JS)

    def test_storage_key_and_default_order(self):
        self.assertIn('SEC_KEY="tower-rail-sections-v1"', sec.RAILSEC_JS)
        self.assertIn('SEC_DEF=["kids","arts","goals","git"]', sec.RAILSEC_JS)

    def test_goals_section_fills_remaining_rail_height_with_summary_at_bottom(self):
        self.assertIn(".rail>.rsec[data-sec=goals]:not(.off){flex:1 1 0;min-height:160px}", sec.RAILSEC_CSS)
        self.assertIn(".rail>.rsec[data-sec=goals]:not(.off)>.rsec-b>.gc>.rv{margin-top:auto}", sec.RAILSEC_CSS)
        self.assertIn(".rail>.rsec:last-child{margin-bottom:0}", sec.RAILSEC_CSS)

    def test_module_is_small(self):
        self.assertLessEqual(len(Path(sec.__file__).read_text().splitlines()), 300)
        for fn in sec.RAILSEC_JS.split("\nfunction ")[1:]:
            self.assertLessEqual(len(fn.split("\n")), 50)


if __name__ == "__main__":
    unittest.main()
