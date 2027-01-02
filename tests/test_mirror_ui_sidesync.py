"""切到某会话后左栏要跟着切：行高亮、被页签/搜索藏起来的行放出来、折叠的旧会话展开、滚到可见。
入口（待你指示列表 wlGo、讲解页/提醒跳转、浏览器前进后退）都走 go()，go() 收尾的 mount() 里统一同步左栏。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.chat.mirror_sessions_ui import JS as PAGE_JS  # noqa: E402
from tower_app.features.web.home.mirror_ui_hub import JS as HUB_JS  # noqa: E402


def _func(js, name):
    """从内联脚本里按花括号配对抠出 function name(...){...} 全文。"""
    i = js.index("function " + name + "(")
    j = js.index("{", i)
    depth = 0
    for k in range(j, len(js)):
        depth += js[k] == "{"
        depth -= js[k] == "}"
        if not depth:
            return js[i:k + 1]
    raise AssertionError(name)


HARNESS = r"""
var log=[],store={},localStorage={setItem:function(k,v){store[k]=v}};
function mk(o){var e={style:{},dataset:{},parentNode:null,open:true};Object.assign(e,o);return e}
var sl=mk({});
function row(hub,opts){opts=opts||{};var pr=mk({dataset:{hub:hub},parentNode:opts.details||sl});
  var a=mk({parentNode:pr,scrollIntoView:function(o){log.push("scroll:"+o.block)},
    closest:function(s){return s==="[data-hub]"?pr:s==="details"?(opts.details||null):null}});
  a.pr=pr;return a}
var hubChoice="all",q=null;
function hubFilter(){log.push("filter:"+hubChoice)}
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestSideReveal(unittest.TestCase):
    def run_js(self, code):
        script = HARNESS + _func(HUB_JS, "sideReveal") + "\n" + code
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_other_hub_row_switches_tab_and_scrolls(self):
        got = self.run_js('hubChoice="work";var a=row("personal");sideReveal(a);'
                          'console.log(JSON.stringify([hubChoice,store["tower.sessionHub"],log]))')
        self.assertEqual(got, ["personal", "personal", ["filter:personal", "scroll:nearest"]])

    def test_same_hub_or_all_keeps_tab(self):
        got = self.run_js('hubChoice="all";sideReveal(row("personal"));hubChoice="work";sideReveal(row("work"));'
                          'console.log(JSON.stringify([hubChoice,log]))')
        self.assertEqual(got, ["work", ["scroll:nearest", "scroll:nearest"]])

    def test_parked_tab_leaves_for_live_row_hub(self):
        got = self.run_js('hubChoice="parked";sideReveal(row("work"));console.log(JSON.stringify(hubChoice))')
        self.assertEqual(got, "work")

    def test_closed_stale_fold_is_opened(self):
        got = self.run_js('var d=mk({open:false});sideReveal(row("work",{details:d}));console.log(JSON.stringify(d.open))')
        self.assertTrue(got)

    def test_missing_row_is_noop(self):
        self.assertEqual(self.run_js('sideReveal(null);console.log(JSON.stringify(log))'), [])


class TestSideSel(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_child_select_clears_old_and_returns_parent_anchor(self):
        fn = _func(PAGE_JS[PAGE_JS.index("function sideSel("):], "sideSel")
        prep = r"""
function el(o){o=Object.assign({cls:{},attrs:{}},o);o.classList={add:function(c){o.cls[c]=1},remove:function(){for(var i=0;i<arguments.length;i++)delete o.cls[arguments[i]]},contains:function(c){return !!o.cls[c]}};
o.setAttribute=function(k,v){o.attrs[k]=v};o.removeAttribute=function(k){delete o.attrs[k]};return o}
var oldA=el(),oldW=el({cls:{subsel:1}}),parent=el({},{}),newW=el({},{});newW.closest=function(){return parent};
var map={'a.sel,.subw.subsel':[oldA,oldW],'a[data-pid="p"]':null,'.subw[data-sub="d"]':newW};
var sl={querySelectorAll:function(){return map['a.sel,.subw.subsel']},querySelector:function(q){return map[q]||null}};
"""
        r = subprocess.run(["node", "-e", prep + fn + ';var got=sideSel("d");console.log(JSON.stringify([oldA.cls.sel,oldW.cls.subsel,newW.cls.subsel,newW.attrs["aria-current"],got===parent]))'],
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [None, None, 1, "true", True])


class TestWiring(unittest.TestCase):
    def test_every_switch_ends_in_sync(self):
        js = PAGE_JS
        mounts = js[js.index('mounts.push(function(){ap=$("appr")'):]
        self.assertIn("mark();sideSync()", mounts[:200])  # go() 收尾 mount() 与首次加载都同步
        side_hook = js[js.index("hooks.push(function(d){if(d.side==null"):][:260]
        self.assertIn("sideSync()", side_hook)  # 执行者行要等 feed 里的新左栏才出现，到了再同步
        go = _func(js[js.index("var NAV=0;"):], "go")
        self.assertIn('a[data-pid="', go)  # 没带左栏链接（待你指示等入口）也立刻高亮，不等新页取回
        self.assertIn("sideReveal", go)

    def test_switch_clears_old_highlight_and_lights_child_icon(self):
        fn = _func(PAGE_JS[PAGE_JS.index("function sideSel("):], "sideSel")
        self.assertIn('.subw[data-sub="', fn)
        self.assertIn("a.sel,.subw.subsel", fn)
        self.assertIn("sideSel(tpid)", _func(PAGE_JS[PAGE_JS.index("var NAV=0;"):], "go"))
        self.assertIn("sideSync()", PAGE_JS[PAGE_JS.index("mounts.push(function(){ap=$("):][:200])
        # 点.subw[data-sub]走子会话局部go，不落到父链接
        click = PAGE_JS[PAGE_JS.index('if(sl)sl.addEventListener("click"'):]
        self.assertLess(click.index('.subw[data-sub]'), click.index('closest("a")'))
        self.assertIn('go("/s/"+encodeURIComponent(sid),true,', click)

    def test_mark_and_popstate_sync_child_highlight(self):
        js = PAGE_JS
        self.assertIn('querySelectorAll(".subw")', _func(js, "mark"))
        self.assertIn("popstate", js)
        self.assertIn("sideSel(tpid)", _func(js[js.index("var NAV=0;"):], "go"))

    def test_phone_sheet_reveals_selected_row(self):
        self.assertIn("sideReveal", PAGE_JS[PAGE_JS.index('if(sw)sw.addEventListener("click"'):][:200])

    def test_sync_only_scrolls_once_per_session(self):
        fn = _func(PAGE_JS, "sideSync")
        self.assertIn("sideSeen", fn)
        self.assertIn("a.sel", fn)


if __name__ == "__main__":
    unittest.main()
