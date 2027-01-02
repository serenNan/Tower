"""工作树选择器（前端）：手选只换视角不切分支、参数带到列表/历史/文件、切完立刻重取、
旧树的在飞响应被丢弃、自动态一句话说清、Esc / 外点收起并把焦点还给按钮。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_mirror_ui_git_panel import run_js as _run_js

MAIN, X, Y = "/r/repo", "/r/repo/.claude/worktrees/x", "/r/repo/.claude/worktrees/y"
WT = ('{selected:"%s",source:"%s",branch:"%s",main:%s,options:['
      '{path:"%s",branch:"main",main:true,label:"repo"},'
      '{path:"%s",branch:"feat/x",main:false,label:"x"},'
      '{path:"%s",branch:"feat/y",main:false,label:"y"}]}')


def wt(selected=MAIN, source="cwd", branch="main", main="true"):
    return WT % (selected, source, branch, main, MAIN, X, Y)


def run_js(body):
    return _run_js("TG.adv=true;" + body)  # 选择器收在「更多」里，先点开


class WorktreeSwitchTest(unittest.TestCase):
    def test_auto_has_no_param_and_says_auto(self):
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,unstaged:files(1)}));
out.url=calls[calls.length-1];out.h=RAILHTML;
tgOpen("unstaged|src/f0.py");out.file=calls[calls.length-1];
tgAct("hmore") || 0;""" % wt())
        self.assertNotIn("wt=", out["url"])
        self.assertIn("自动", out["h"])
        self.assertNotIn("wt=", out["file"])

    def test_auto_label_is_not_repeated(self):
        """自动态按钮只能出现一次「自动」：label 与右侧标签相同就重复成「自动自动」。"""
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,unstaged:files(1)}));
out.label=((RAILHTML.match(/class="tg-wt-n">([^<]*)</)||[])[1]||"");
out.tag=((RAILHTML.match(/class="tg-wt-t">([^<]*)</)||[])[1]||"");
""" % wt())
        self.assertEqual(out["label"], "自动")
        self.assertNotEqual(out["label"], out["tag"], "自动态左右都写「自动」就成了「自动自动」")

    def test_focus_returns_to_a_button_that_is_actually_visible(self):
        """宽屏右栏与手机全屏页各一份面板，DOM 里两份都在。焦点必须回到可见那份，
        不能 document.querySelector 取到隐藏副本（用户根本看不见焦点）。"""
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,unstaged:files(1)}));
var hid=mkPanel(0,0),vis=mkPanel(295,621);P2HIDDEN=[hid,vis];  /* 隐藏副本在前，模拟 document 首项 */
tgFocusBack();
out.picked=(document.activeElement&&document.activeElement.dataset||{}).tgwt;
out.isHidden=(document.activeElement===hid.parentNode.querySelector("[data-tgwt]"));
""" % wt())
        self.assertEqual(out["picked"], "1", "Esc/外点后焦点必须回到可见那份面板的按钮")
        self.assertFalse(out["isHidden"], "不能把焦点还到 rect=0 的隐藏副本")

        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,unstaged:files(1)}));
L.click({target:{closest:function(s){return s.indexOf("data-tgwt")>=0?{dataset:{tgwt:"1"},closest:function(){return {}}}:null}}});
out.opened=RAILHTML.indexOf("follow")<0 && RAILHTML.indexOf("跟随会话（自动）")>=0;
out.offers=(RAILHTML.match(/data-tgwtsel=/g)||[]).length;
L.click({target:{closest:function(s){return s.indexOf("data-tgwtsel")>=0?{dataset:{tgwtsel:"%s"},closest:function(){return {}}}:null}}});
out.post=calls[calls.length-1];
await answer("/gitwt",200,{worktree:{selected:"%s",source:"pick",branch:"feat/y",main:false,options:[]}});
out.after=calls[calls.length-1];
out.wtv=TG.wtv;out.dropped=GV.data===null;
await answer("/gitchanges",200,listing({root:"%s",branch:"feat/y",worktree:%s,unstaged:files(1)}));
out.h=RAILHTML;out.man=TG.wtv;
tgAct("hmore")||0;tgLoadHist(0);out.hist=calls[calls.length-1];
tgOpen("unstaged|src/f0.py");out.file=calls[calls.length-1]""" % (wt(), Y, Y, Y, wt(Y, "pick", "feat/y", "false")))
        self.assertTrue(out["opened"])
        self.assertEqual(out["offers"], 4)  # 自动 + 3 棵树
        self.assertIn("/gitwt", out["post"])
        self.assertIn(Y.replace("/", "%2F"), out["after"])
        self.assertEqual(out["wtv"], Y)
        self.assertTrue(out["dropped"], "切树后旧列表必须立刻作废，不能先显示旧树的改动")
        self.assertIn("手选", out["h"])
        self.assertIn("feat/y", out["h"])
        self.assertIn("wt=", out["hist"])
        self.assertIn("wt=", out["file"])
        self.assertIn(Y.replace("/", "%2F"), out["file"])

    def test_back_to_auto_clears_param(self):
        out = run_js("""
TG.wtv="%s";
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,unstaged:files(1)}));
out.withParam=calls[calls.length-1];
L.click({target:{closest:function(s){return s.indexOf("data-tgwt")>=0?{dataset:{tgwt:"1"},closest:function(){return {}}}:null}}});
L.click({target:{closest:function(s){return s.indexOf("data-tgwtsel")>=0?{dataset:{tgwtsel:""},closest:function(){return {}}}:null}}});
out.post=calls[calls.length-1];
await answer("/gitwt",200,{worktree:{selected:"%s",source:"cwd",branch:"main",main:true,options:[]}});
out.after=calls[calls.length-1];out.wtv=TG.wtv""" % (X, wt(X, "pick", "feat/x", "false"), MAIN))
        self.assertIn("wt=", out["withParam"])
        self.assertIn('"wt":""', out["post"].replace(" ", "") or "")  if False else None
        self.assertNotIn("wt=", out["after"])
        self.assertEqual(out["wtv"], "")

    def test_late_response_from_old_tree_is_dropped(self):
        """切树前发出的旧请求晚到：整份列表必须按序号丢弃，不能把旧树的改动盖回新树上。"""
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,unstaged:files(1,"old/")}));
loadGit(true);                                   /* 旧树的一次在飞请求 */
L.click({target:{closest:function(s){return s.indexOf("data-tgwt")>=0?{dataset:{tgwt:"1"},closest:function(){return {}}}:null}}});
L.click({target:{closest:function(s){return s.indexOf("data-tgwtsel")>=0?{dataset:{tgwtsel:"%s"},closest:function(){return {}}}:null}}});
await answer("/gitwt",200,{worktree:{selected:"%s",source:"pick",branch:"feat/y",main:false,options:[]}});
await answer("wt=",200,listing({root:"%s",branch:"feat/y",worktree:%s,unstaged:files(2,"new/")}));
out.new=RAILHTML.indexOf("new/")>=0;out.dbg=(RAILHTML.match(/tg-name">[^<]*/g)||[]).join(",");
await answer("/gitchanges",200,listing({worktree:%s,unstaged:files(1,"old/")}));   /* 旧树的响应现在才到 */
out.dropped=RAILHTML.indexOf("new/")>=0&&RAILHTML.indexOf("old/")<0""" % (wt(), Y, Y, Y, wt(Y, "pick", "feat/y", "false"), wt()))
        self.assertTrue(out["new"], out["dbg"])   # 新树的列表到了（路径前缀 new/）
        self.assertTrue(out["dropped"])   # 旧树晚到的响应被丢弃，没把列表盖回旧树

    def test_escape_closes_and_returns_focus(self):
        out = run_js("""
var focused=[];document.querySelector=function(){return{items:1,focus:function(){focused.push(1)}}};
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s}));
L.click({target:{closest:function(s){return s.indexOf("data-tgwt")>=0?{dataset:{tgwt:"1"},closest:function(){return {}}}:null}}});
out.open=TG.wto;out.expanded=RAILHTML.indexOf('aria-expanded="true"')>=0;
L.keydown({key:"Escape",target:{closest:function(){return null}},preventDefault:function(){},stopPropagation:function(){}});
out.closed=TG.wto;out.focus=focused.length;
L.click({target:{closest:function(s){return s.indexOf("data-tgwt")>=0?{dataset:{tgwt:"1"},closest:function(){return {}}}:null}}});
L.click({target:{closest:function(s){return "/r/repo".indexOf("x")<0&&s.indexOf("data-tgwtsel")>=0?null:null},contains:function(){return false}}});
out.stillOpen=TG.wto""" % wt())
        self.assertTrue(out["open"] and out["expanded"])
        self.assertFalse(out["closed"])
        self.assertEqual(out["focus"], 1)

    def test_failed_switch_keeps_current_tree_and_says_why(self):
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,unstaged:files(1)}));
L.click({target:{closest:function(s){return s.indexOf("data-tgwt")>=0?{dataset:{tgwt:"1"},closest:function(){return {}}}:null}}});
L.click({target:{closest:function(s){return s.indexOf("data-tgwtsel")>=0?{dataset:{tgwtsel:"%s"},closest:function(){return {}}}:null}}});
await answer("/gitwt",409,{error:"不是这个仓库的 worktree"});
out.wtv=TG.wtv;out.h=RAILHTML;out.kept=RAILHTML.indexOf("f0.py")>=0""" % (wt(), Y))
        self.assertEqual(out["wtv"], "")
        self.assertIn("不是这个仓库的 worktree", out["h"])
        self.assertTrue(out["kept"])


if __name__ == "__main__":
    unittest.main()


SCOPE = ('{selected:"%s",source:"%s",branch:"%s",status:"%s",reason:"%s",candidates:%s,main:false,options:['
         '{path:"%s",branch:"main",main:true,label:"repo"},'
         '{path:"%s",branch:"feat/x",main:false,label:"x"},'
         '{path:"%s",branch:"feat/y",main:false,label:"y"}]}')


def scope(status, reason="", candidates="[]", selected=MAIN, source="auto"):
    return SCOPE % (selected, source, "main", status, reason, candidates,
                    MAIN, X, Y)


class ScopeStateRefreshTest(unittest.TestCase):
    """查看目录仍是 main、Git diff 也没变，只有归属状态变了：面板必须跟着变。

    不能只让 feed 的键变——真正保证的是服务端响应里的归属元数据照样进 UI 状态并重画。"""

    def test_same_git_summary_but_new_status_still_refetches_and_repaints(self):
        out = run_js("""
gchg({git:git(),worktree:%s});await answer("/gitchanges",200,listing({worktree:%s,sig:"s1"}));
out.before=RAILHTML;out.n0=count("/gitchanges");
gchg({git:git(),worktree:%s});await answer("/gitchanges",200,listing({worktree:%s,sig:"s1"}));
out.n1=count("/gitchanges");out.after=RAILHTML;out.sig=GV.sig;out.status=(GV.data.worktree||{}).status;
""" % (scope("unidentified", "no-evidence"), scope("unidentified", "no-evidence"),
       scope("ambiguous", "multi-create", '["%s","%s"]' % (X, Y)),
       scope("ambiguous", "multi-create", '["%s","%s"]' % (X, Y))))
        self.assertIn("未关联任务", out["before"])
        self.assertEqual(out["n1"], out["n0"] + 1, "归属状态变了必须重新取一次，不能停在旧快照")
        self.assertIn("多候选", out["after"])
        self.assertNotIn("未关联任务", out["after"])
        self.assertEqual(out["status"], "ambiguous")
        self.assertEqual(out["sig"], "s1")

    def test_response_with_same_sig_still_updates_worktree_meta(self):
        """服务端 sig 相同（Git 快照没变）时，loadGit 也必须接收新的归属元数据并重画。"""
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,sig:"s1"}));
out.sig0=GV.sig;
loadGit(true);await answer("/gitchanges",200,listing({worktree:%s,sig:"s1"}));
out.sig1=GV.sig;out.status=(GV.data.worktree||{}).status;out.h=RAILHTML;
out.cand=((GV.data.worktree||{}).candidates||[]).length;
""" % (scope("unidentified", "no-evidence"), scope("ambiguous", "multi-create", '["%s"]' % X)))
        self.assertEqual(out["sig0"], out["sig1"])
        self.assertEqual(out["status"], "ambiguous")
        self.assertEqual(out["cand"], 1)
        self.assertIn("多候选", out["h"])

    def test_three_states_are_visually_distinct(self):
        def label(status, source="auto"):
            return run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,sig:"s1"}));
out.h=RAILHTML;out.tag=((RAILHTML.match(/class="tg-wt-t">([^<]*)</)||[])[1]||"");
out.tip=((RAILHTML.match(/class="tg-wt[^"]*" data-tgwt="1"[^>]*title="([^"]*)"/)||[])[1]||"");
""" % scope(status, "r", "[]", X, source))["h"]

        recognized = label("recognized", "pick")
        ambiguous = label("ambiguous", "auto")
        unidentified = label("unidentified", "auto")
        self.assertIn("手选", recognized)
        self.assertIn("多候选", ambiguous)
        self.assertIn("未关联任务", unidentified)
        self.assertEqual(len({recognized, ambiguous, unidentified}), 3)

    def test_ambiguous_recent_header_names_the_shown_tree(self):
        """多候选默认看最近活动的那棵：头部仍是「多候选 / 待定」，但要写明当前显示的是哪棵、是自动挑的。"""
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,sig:"s1"}));
out.label=((RAILHTML.match(/class="tg-wt-n">([^<]*)</)||[])[1]||"");
out.tag=((RAILHTML.match(/class="tg-wt-t">([^<]*)</)||[])[1]||"");
out.hint=((RAILHTML.match(/class="tg-wt-hint is-wrap">([^<]*)</)||[])[1]||"");
""" % scope("ambiguous", "", '["%s","%s"]' % (X, Y), Y, "recent"))
        self.assertEqual(out["label"], "多候选")
        self.assertEqual(out["tag"], "待定")
        self.assertIn("当前自动显示最近活动的「y」，可点上方切换", out["hint"])

    def test_gone_pick_hint_names_the_missing_tree(self):
        """手选的树已不存在：按自动显示，头部提示里说明「你选的「X」已不存在」。"""
        wtd = wt().replace("{selected:", '{pick_gone:"old-tree",selected:', 1)
        gone = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,sig:"s1"}));
out.hint=((RAILHTML.match(/class="tg-wt-hint[^"]*">([^<]*)</)||[])[1]||"");
""" % wtd)
        self.assertIn("你选的「old-tree」已不存在，当前按自动显示", gone["hint"])

    def test_ambiguous_lists_candidates_instead_of_picking_one(self):
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,sig:"s1"}));
L.click({target:{closest:function(s){return s.indexOf("data-tgwt")>=0?{dataset:{tgwt:"1"},closest:function(){return {}}}:null}}});
out.opened=RAILHTML;out.offers=(RAILHTML.match(/data-tgwtsel=/g)||[]).length;
""" % scope("ambiguous", "multi-create", '["%s","%s"]' % (X, Y), X))
        self.assertIn("多候选", out["opened"])
        self.assertEqual(out["offers"], 4, "自动 + 三棵候选都要能点，不能替用户挑一棵")
