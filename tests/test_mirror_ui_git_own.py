"""改动面板的三种新显示：分支已合并、在别的树里干活、共用主树里没有本会话的改动；手选和旧服务端照旧。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_mirror_ui_git_panel import run_js

MAIN, X = "/r/repo", "/r/repo/.claude/worktrees/x"
PRE = """
TG.adv=true;  /* 看哪棵树的说明收在「更多」里 */
function wt(o){return Object.assign({selected:"%s",source:"cwd",status:"recognized",reason:"main",branch:"main",main:true,last:"",candidates:[],involved:[],pick_gone:"",
  options:[{path:"%s",branch:"main",main:true,label:"repo"},{path:"%s",branch:"",main:false,detached:true,head:"abc1234",label:"x"}]},o||{})}
var MG={branch:"worktree-E-role",at:Math.floor(new Date().setHours(10,9,0,0)/1000),tip:"t",base:"b",commits:2,add:175,del:27,files:[{path:"src/new.py",status:"A",add:43,del:0},{path:"src/old.py",status:"M",add:1,del:1}]};
async function show(o){gchg({git:git({add:160,del:1})});await answer("/gitchanges",200,listing(Object.assign({worktree:wt(),shared:{n:14},upstream:{name:"origin/main",ahead:11,behind:0},
  unstaged:[{path:"lib/push.py",status:"M"}],untracked:[{path:"x_none",status:"?"}]},o)));return RAILHTML}
function txt(h){return h.replace(/<[^>]*>/g," ").replace(/\\s+/g," ").trim()}
function click(d){L.click({target:{closest:function(s){return s.indexOf("data-tgkey")>=0?{dataset:d,closest:function(){return {}}}:null}}})}
""" % (MAIN, MAIN, X)


def js(body):
    return run_js(PRE + body)


class OwnPanelTest(unittest.TestCase):
    def test_nothing_of_mine(self):
        out = js("""out.t=txt(await show({own:{split:true,mine:[],merged:null}}));
click({tgfold:"rest"});out.open=txt(RAILHTML)""")
        self.assertIn("repo main ↑11 收起 ↻ 自动 主树", out["t"])
        self.assertIn("本会话没有改动。", out["t"])
        self.assertIn("主树未提交", out["t"])
        self.assertIn("14 个会话共用这个目录", out["t"])
        for gone in ("push.py", "暂按主树", "+160", "未暂存"):
            self.assertNotIn(gone, out["t"])
        self.assertIn("push.py", out["open"])
        self.assertIn("x_none", out["open"])

    def test_merged_branch(self):
        out = js("""out.t=txt(await show({own:{split:true,mine:[],merged:MG}}));
tgOpen("merged|src/new.py");out.u=calls[calls.length-1];await answer("/gitchanges/merged/",200,{file:"src/new.py",add:43,del:0,hunks:[1]});
out.keys=TG.work.ctx.keys;out.body=$("shd").innerHTML""")
        self.assertIn("repo E-role 收起 ↻ 自动 已合并", out["t"])
        self.assertIn("共改 +175 −27", out["t"])
        self.assertIn("10:09 合进 main", out["t"])
        self.assertIn("本会话上次改的", out["t"])
        self.assertIn("new.py", out["t"])
        for gone in ("push.py", "↑11", "+160"):
            self.assertNotIn(gone, out["t"])
        self.assertTrue(out["u"].startswith("/s/p1/gitchanges/merged/src%2Fnew.py"), out["u"])
        self.assertEqual(out["keys"], ["merged|src/new.py", "merged|src/old.py"])
        self.assertIn("DIFF[1]", out["body"])

    def test_committed_straight_in_main_keeps_main(self):
        t = js("""MG.branch="";MG.at-=3*86400;out.t=txt(await show({own:{split:true,mine:[],merged:MG}}))""")["t"]
        self.assertIn("repo main ↑11 收起 ↻ 自动 主树", t)
        self.assertRegex(t, r"\d\d-\d\d 10:09 提交")
        self.assertNotIn("已合并", t)

    def test_mine_first_then_rest(self):
        out = js("""out.t=txt(await show({own:{split:true,mine:["lib/push.py"],merged:MG}}));
tgOpen("unstaged|lib/push.py");out.mine=TG.work.ctx;tgOpen("untracked|x_none");out.rest=TG.work.ctx""")
        self.assertIn("未暂存", out["t"])
        self.assertIn("push.py", out["t"])
        self.assertIn("repo main ↑11 收起 ↻ 自动 主树", out["t"])
        self.assertNotIn("x_none", out["t"])
        self.assertNotIn("new.py", out["t"])
        self.assertEqual(out["mine"]["keys"], ["unstaged|lib/push.py"])
        self.assertEqual((out["rest"]["keys"], out["rest"]["label"]), (["untracked|x_none"], "主树未提交"))

    def test_search_reaches_the_folded_group(self):
        t = js("""await show({own:{split:true,mine:[],merged:null}});TG.q="x_no";tgPaint();out.t=txt(RAILHTML)""")["t"]
        self.assertIn("x_none", t)

    def test_working_in_another_tree(self):
        t = js("""out.t=txt(await show({worktree:wt({selected:"%s",source:"auto",reason:"cmd",main:false,branch:""}),root:"%s",branch:"",detached:true,
  is_main_worktree:false,shared:{n:1},upstream:null,unstaged:[],untracked:[],own:null}))""" % (X, X))["t"]
        self.assertIn("repo x 收起 ↻ 自动 正在干活", t)
        self.assertIn("临时目录，没挂分支", t)
        self.assertIn("只有本会话在用", t)
        self.assertNotIn("游离", t)

    def test_left_but_unmerged_tree(self):
        t = js("""out.t=txt(await show({worktree:wt({selected:"%s",source:"auto",reason:"last",main:false,branch:"worktree-x"}),root:"%s",branch:"worktree-x",
  is_main_worktree:false,shared:{n:1},upstream:null,own:null}))""" % (X, X))["t"]
        self.assertIn("worktree-x 收起 ↻ 自动 上次在这", t)

    def test_without_own_block_it_looks_as_before(self):
        solo = js("""out.t=txt(await show({own:{split:false,mine:[],merged:null}}))""")["t"]
        self.assertIn("暂按主树", solo)  # 这个目录只有它一个会话：标签照旧
        for own in ("", ",own:null", ",own:{split:false,mine:[],merged:null}"):
            with self.subTest(own=own):
                t = js("out.t=txt(await show({shared:{n:14}%s}))" % own)["t"]
                self.assertIn("未提交 +160 −1", t)
                self.assertIn("push.py", t)
                self.assertIn("x_none", t)

    def test_names_are_escaped(self):
        h = js("""MG.branch='worktree-<img src=x>';MG.files=[{path:'<b>x',status:"M"}];out.h=await show({own:{split:true,mine:[],merged:MG}})""")["h"]
        self.assertNotIn("<img", h)
        self.assertNotIn("<b>x", h)

    def test_leaving_a_tree_reloads_the_list(self):
        out = js("""await show({});var n=count("/gitchanges");gchg({git:git({add:160,del:1}),worktree:wt()});await tick();out.same=count("/gitchanges")-n;
n=count("/gitchanges");gchg({git:git({add:160,del:1}),worktree:wt({last:"worktree-x"})});await tick();out.changed=count("/gitchanges")-n""")
        self.assertEqual(out["changed"], 1)


if __name__ == "__main__":
    unittest.main()
