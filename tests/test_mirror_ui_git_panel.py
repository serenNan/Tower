"""会话页 Git 面板：整页脚本守卫（语法、没定义的函数）、样式命名空间，以及用 node 跑真实面板脚本的行为用例
（摘要变化重取、失败不冒充干净、上/下一个不跨组、409 只重试一次、列表刷新不关正在看的文件、迟到响应丢弃）。"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_app.features.web.chat.mirror_ui_diff as diff
import tower_plugins.git_changes.mirror_ui_git_panel as panel
from tests import jsguard

PAGE_GLOBALS = {"tnCopy"}  # 顶栏脚本（mirror_nav）挂在 window 上的，会话页脚本直接用

HARNESS = r"""
var P="p1",RT="work",DV={wrap:true},VIEW="chat",WIDE=true,RAILHTML="",els={},calls=[],pend=[],L={};
var document={addEventListener:function(t,f){L[t]=f},activeElement:null,body:{dataset:{csrf:"tok"}},querySelector:function(){return null},querySelectorAll:function(){return []}},UNFOLDED=0;
function railUnfold(){UNFOLDED++}
function $(id){return els[id]||(els[id]={dataset:{},innerHTML:"",className:"",querySelector:function(){return null}})}
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function bn(p){return p.split("/").pop()}
function dn(p){var a=p.split("/");a.pop();return a.join("/")}
function RAIL(){return WIDE}
function rail(){RAILHTML=tgRailHtml()}
function view(){return VIEW}
function setView(v){VIEW=v}
function swapHtml(el,h){el.innerHTML=h}
function diffBody(f){return "DIFF"+JSON.stringify(f.hunks)}
function wrapSeg(){return ""}
function fetch(u){calls.push(u);return new Promise(function(res,rej){pend.push({u:u,res:res,rej:rej})})}
function tick(){return new Promise(function(r){setTimeout(r,0)})}
/* 回应最早一个还没回、且地址含 part 的请求 */
async function answer(part,code,body){var i=pend.findIndex(function(x){return x.u.indexOf(part)>=0});if(i<0)throw new Error("没有待回应的请求: "+part);
  var x=pend.splice(i,1)[0];if(code===0)x.rej(new Error("net"));else x.res({status:code,ok:code<400,json:function(){return Promise.resolve(body)}});await tick();await tick();await tick()}
function files(n,pre){var a=[];for(var i=0;i<n;i++)a.push({path:(pre||"src/f")+i+".py",status:"M",isNew:false,n:i});return a}
function listing(o){return Object.assign({state:"ok",error_code:"none",error:null,complete:true,limit_hit:false,root:"/r/repo",branch:"main",head:"a".repeat(40),detached:false,
  is_main_worktree:true,staged:[],unstaged:[],untracked:[],sig:"s1",shared:{n:1},upstream:null},o||{})}
function git(o){return Object.assign({head:"a".repeat(40),text:"main* !2",add:3,del:1,project:"repo",branch:"main"},o||{})}
function count(part){return calls.filter(function(u){return u.indexOf(part)>=0}).length}
/* 宽屏右栏 + 手机全屏页同时在 DOM：两份面板，一份 rect=0（隐藏），一份可见。
   P2HIDDEN 由用例配合 mkPanel() 填。 */
var P2HIDDEN=[];
document.querySelectorAll=function(sel){return sel===".tg-panel"?P2HIDDEN:[]};
function mkPanel(w,h){
  var btn={dataset:{tgwt:"1"},focus:function(){document.activeElement=btn},getAttribute:function(){return "false"}};
  var panel={getBoundingClientRect:function(){return{width:w,height:h,left:0,top:0}},querySelector:function(s){return s==="[data-tgwt]"?btn:null}};
  panel.parentNode={querySelector:function(s){return s==="[data-tgwt]"?btn:null}};
  return panel}
"""


def run_js(body):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    src = HARNESS + panel.PANEL_JS + "\n(async function(){var out={};" + body + ";console.log(JSON.stringify(out))})().catch(function(e){console.error(e.stack);process.exit(1)})"
    r = subprocess.run([node, "-e", src], capture_output=True, text=True, timeout=20)
    if r.returncode:
        raise AssertionError(r.stderr[-1500:])
    return json.loads(r.stdout)


class PageScriptGuardTest(unittest.TestCase):
    def test_every_script_block_parses(self):
        blocks = jsguard.scripts(ui.JS)
        self.assertGreaterEqual(len(blocks), 1)
        for js in blocks:
            self.assertEqual(jsguard.check_syntax(js), "")

    def test_no_call_to_a_function_that_is_not_defined(self):
        for js in jsguard.scripts(ui.JS):
            self.assertEqual([n for n in jsguard.undefined_calls(js) if n not in PAGE_GLOBALS], [])

    def test_guard_catches_a_missing_function(self):
        js = jsguard.scripts(ui.page_js())[0].replace("function tgPanelHtml(", "function tgPanelHtmlGone(", 1)
        self.assertIn("tgPanelHtml", jsguard.undefined_calls(js))

    def test_old_panel_and_session_edit_navigation_are_gone(self):
        js = jsguard.scripts(ui.JS)[0]
        for gone in ("gpPanelHtml", "gpNav", "GP.", "data-step", "data-gptab", "function renderFiles", "function gfrow", "会话操作记录"):
            self.assertNotIn(gone, js)
        self.assertNotIn(".gp-", ui.CSS)
        self.assertNotIn("DV.files||[]).length", diff.DIFF_JS)  # diff 的上/下一个不再走会话编辑记录

    def test_panel_only_writes_the_view_choice_never_the_working_tree(self):
        """只允许一个写请求：记住「看哪个树」的选择。不切分支、不改工作区。"""
        js = panel.PANEL_JS.replace("已 add", "").replace("还没 add", "")
        posts = re.findall(r'fetch\(([^,]+),[^;]*?method:"POST"', js)
        self.assertEqual([u.endswith('+"/gitwt"') for u in posts], [True])
        for word in ("git add", "git commit", "git checkout", "git switch", "git stash", "git reset"):
            self.assertNotIn(word, js)
        self.assertEqual(js.count('method:"POST"'), 1)


class PanelCssTest(unittest.TestCase):
    def test_selectors_are_namespaced_and_colors_come_from_theme(self):
        css = re.sub(r"/\*.*?\*/", "", panel.PANEL_CSS, flags=re.S)
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b", css), [])
        css = re.sub(r"@media[^{]*\{", "", css)
        for sel in re.findall(r"([^{}]+)\{", css):
            for one in sel.split(","):
                # 必须带 .tg- 前缀：裸 .tg 会套到对话里的工具组（class="b tg"）上，给每条工具行加边框
                self.assertRegex(one.strip(), r"^\.tg-[\w-]+", one)
                self.assertNotRegex(one, r"\.tg(?![\w-])", one)  # 后代位置也不许有裸 .tg

    def test_font_shorthand_has_no_px_line_height(self):
        self.assertEqual(re.findall(r"font:[^;}]*px/[\d.]+px", panel.PANEL_CSS), [])

    def test_open_worktree_menu_can_escape_panel_clip(self):
        self.assertIn(".tg-panel:has(.tg-wtp){overflow:visible}", panel.PANEL_CSS)


class PanelBehaviourTest(unittest.TestCase):
    def test_summary_change_refetches_list_and_same_summary_does_not(self):
        out = run_js("""
gchg({git:git()});out.first=count("/gitchanges");
await answer("/gitchanges",200,listing({unstaged:[]}));
out.clean=RAILHTML.indexOf("工作区干净")>=0;
gchg({git:git()});gchg({git:git()});out.same=count("/gitchanges");
gchg({git:git({text:"main* !3",add:9})});out.changed=count("/gitchanges");
await answer("/gitchanges",200,listing({unstaged:files(1),sig:"s2"}));
out.listed=RAILHTML.indexOf("f0.py")>=0&&RAILHTML.indexOf("工作区干净")<0;
gchg({git:git({text:"main* !3",add:9,head:"b".repeat(40)})});out.headChanged=count("/gitchanges")""")
        self.assertEqual((out["first"], out["same"], out["changed"], out["headChanged"]), (1, 1, 2, 3))
        self.assertTrue(out["clean"])
        self.assertTrue(out["listed"])

    def test_failure_or_non_repo_never_shows_clean(self):
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",0);
out.net=RAILHTML;
gchg({git:git()});out.noAutoRetry=count("/gitchanges");
L.click({target:{closest:function(s){return s.indexOf("data-tgact")>=0?{dataset:{tgact:"refresh"},closest:function(){return {}}}:null}}});
out.retry=count("/gitchanges");
await answer("/gitchanges",200,listing({state:"error",error_code:"not_git",error:"不是 git 仓库"}));
out.notRepoRail=RAILHTML;out.notRepoPage=tgPanelHtml();
loadGit(true);await answer("/gitchanges",200,listing({state:"error",error_code:"permission",error:"权限不足"}));
out.perm=RAILHTML;
loadGit(true);await answer("/gitchanges",200,listing({state:"stale",error:"Git 状态格式异常",complete:false}));
out.stale=RAILHTML""")
        self.assertIn("这不代表没有改动", out["net"])
        self.assertEqual((out["noAutoRetry"], out["retry"]), (1, 2))
        self.assertEqual(out["notRepoRail"], "")
        self.assertIn("不在 Git 仓库里", out["notRepoPage"])
        self.assertIn("权限不足", out["perm"])
        for html in (out["net"], out["notRepoPage"], out["perm"], out["stale"]):
            self.assertNotIn("工作区干净", html)

    def test_long_group_is_capped_filter_counts_and_text_is_escaped(self):
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({unstaged:files(40).concat([{path:"x/<img>.py",status:"M"}]),staged:[{path:"src/f1.py",status:"M"}],untracked:files(60,"new/n"),limit_hit:true}));
var h=RAILHTML;out.rows=(h.match(/data-tgkey="unstaged\\|/g)||[]).length;out.more=h.indexOf("显示其余 26 个")>=0;
out.both=(h.match(/两组/g)||[]).length;out.foldedUntracked=h.indexOf('data-tgkey="untracked|')<0;out.limit=h.indexOf("只列出前")>=0;
out.raw=h.indexOf("<img>")>=0;
L.click({target:{closest:function(s){return s.indexOf("data-tgmore")>=0?{dataset:{tgmore:"unstaged"},closest:function(){return {}}}:null}}});
out.rowsAfterMore=(RAILHTML.match(/data-tgkey="unstaged\\|/g)||[]).length;
L.input({target:{classList:{contains:function(){return true}},value:"F3"}});
out.filtered=(RAILHTML.match(/data-tgkey="unstaged\\|/g)||[]).length;out.count=RAILHTML.indexOf("11 / 41")>=0;
out.keys=tgKeys("unstaged").length""")
        self.assertEqual((out["rows"], out["rowsAfterMore"], out["filtered"], out["keys"]), (15, 41, 11, 11))
        self.assertTrue(out["more"] and out["foldedUntracked"] and out["limit"] and out["count"])
        self.assertEqual(out["both"], 2)  # 同一路径在已暂存、未暂存各一行，两行都标
        self.assertFalse(out["raw"])

    def test_prev_next_stay_inside_the_group_and_stop_at_the_end(self):
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({staged:files(2,"s/a"),unstaged:files(3),untracked:files(2,"n/n")}));
tgOpen("unstaged|src/f1.py");out.view=VIEW;out.url=calls[calls.length-1];
out.keys=TG.work.ctx.keys;out.label=TG.work.ctx.label;
await answer("/gitchanges/unstaged/",200,{add:2,del:1,hunks:[{os:1,ns:1,lines:[["+","a"]]}]});
out.pos1=$("shd").innerHTML.indexOf("未暂存 2 / 3")>=0;out.diff=$("shd").innerHTML.indexOf("DIFF")>=0;
tgStep(1);out.next=TG.work.key;await answer("/gitchanges/unstaged/",200,{add:0,del:0,hunks:[]});
var n=calls.length;tgStep(1);out.end=TG.work.key;out.noCall=calls.length===n;
out.nextDisabled=/data-tgact="next" disabled/.test($("shd").innerHTML);
tgStep(-1);tgStep(-1);var m=calls.length;tgStep(-1);out.start=TG.work.key;out.noCall2=calls.length===m;
tgBack();out.back=[VIEW,TG.work,TG.sel];WIDE=false;tgOpen("staged|s/a0.py");tgBack();out.backNarrow=VIEW""")
        self.assertEqual(out["view"], "diff")
        self.assertIn("/s/p1/gitchanges/unstaged/src%2Ff1.py?sig=s1", out["url"])
        self.assertEqual(out["keys"], ["unstaged|src/f0.py", "unstaged|src/f1.py", "unstaged|src/f2.py"])
        self.assertEqual(out["label"], "未暂存")
        self.assertTrue(out["pos1"] and out["diff"] and out["noCall"] and out["nextDisabled"] and out["noCall2"])
        self.assertEqual((out["next"], out["end"], out["start"]), ("unstaged|src/f2.py", "unstaged|src/f2.py", "unstaged|src/f0.py"))
        self.assertEqual(out["back"], ["chat", None, "unstaged|src/f0.py"])
        self.assertEqual(out["backNarrow"], "files")

    def test_409_refreshes_list_once_then_says_changed(self):
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({unstaged:files(2)}));
tgOpen("unstaged|src/f0.py");await answer("/gitchanges/unstaged/",409,{error:"改动已变化"});
out.relisted=count("/gitchanges")-count("/gitchanges/");
await answer("/gitchanges",200,listing({unstaged:files(2),sig:"s2"}));
out.retryUrl=calls[calls.length-1];
await answer("/gitchanges/unstaged/",409,{error:"改动已变化"});
out.state=TG.work.state;out.html=$("shd").innerHTML;out.total=calls.length;await tick();out.noLoop=calls.length===out.total;
tgOpen("unstaged|src/f1.py");await answer("/gitchanges/unstaged/",409,{});await answer("/gitchanges",200,listing({unstaged:files(1),sig:"s3"}));
out.gone=[TG.work.state,VIEW,/已经不在/.test($("shd").innerHTML)]""")
        self.assertEqual(out["relisted"], 2)
        self.assertIn("?sig=s2", out["retryUrl"])
        self.assertEqual(out["state"], "changed")
        self.assertIn("刚刚又变了", out["html"])
        self.assertTrue(out["noLoop"])
        self.assertEqual(out["gone"], ["error", "diff", True])

    def test_list_refresh_keeps_open_file_and_late_responses_are_dropped(self):
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({unstaged:files(3)}));
tgOpen("unstaged|src/f0.py");tgOpen("unstaged|src/f1.py");
await answer("f1.py",200,{add:1,del:0,hunks:[{os:1,ns:1,lines:[["+","one"]]}]});
await answer("f0.py",200,{add:5,del:5,hunks:[{os:1,ns:1,lines:[["+","zero"]]}]});
out.late=$("shd").innerHTML.indexOf("one")>=0&&$("shd").innerHTML.indexOf("zero")<0;
gchg({git:git({text:"main* !9"})});await answer("/gitchanges",200,listing({unstaged:files(3),sig:"s2"}));
out.quiet=calls[calls.length-1].indexOf("f1.py?sig=s2")>=0&&TG.work.state==="ok";
await answer("f1.py",200,{add:1,del:0,hunks:[{os:1,ns:1,lines:[["+","one"]]}]});
gchg({git:git({text:"main* !1"})});await answer("/gitchanges",200,listing({unstaged:[{path:"src/f2.py",status:"M"}],sig:"s3"}));
out.kept=[VIEW,TG.work.key,TG.work.gone,/已经不在「未暂存」里/.test($("shd").innerHTML),/data-tgact="next" disabled/.test($("shd").innerHTML)];
tgOpen("unstaged|src/f2.py");P="p2";tgReset();await answer("f2.py",200,{add:1,del:0,hunks:[]});
out.switched=[TG.work,GV.data]""")
        self.assertTrue(out["late"])
        self.assertTrue(out["quiet"])
        self.assertEqual(out["kept"], ["diff", "unstaged|src/f1.py", True, True, True])
        self.assertEqual(out["switched"], [None, None])

    def test_history_opens_commit_in_workbench_and_commit_files_have_own_range(self):
        out = run_js("""
var A="a".repeat(40),B="b".repeat(40);
gchg({git:git()});await answer("/gitchanges",200,listing());
L.click({target:{closest:function(s){return s.indexOf("data-tgtab")>=0?{dataset:{tgtab:"hist"},closest:function(){return {}}}:null}}});
out.histUrl=calls[calls.length-1];
await answer("/gitlog",200,{head:A,commits:[{sha:A,subject:"feat: <b>one</b>",author:"me",time:"2026-11-08T14:30:00+08:00",parents:[B],refs:[{name:"HEAD",kind:"head"},{name:"main",kind:"local"}]},
  {sha:B,subject:"Merge x",author:"me",time:"2026-11-07T10:00:00+08:00",parents:["c","d"],refs:[]}],more:true,next_offset:2});
out.rows=(RAILHTML.match(/tg-commit/g)||[]).length;out.merge=/tg-mg/.test(RAILHTML);out.noInline=RAILHTML.indexOf("tg-cv")<0;out.escaped=RAILHTML.indexOf("<b>one</b>")<0;
tgOpen("c|"+B);out.cUrl=calls[calls.length-1];
await answer("/gitlog/"+B,200,{sha:B,subject:"Merge x",body:"Merge x\\n\\nbody text",author:"me",time:"2026-11-07T10:00:00+08:00",parents:["c","d"],base:{kind:"first-parent",sha:"c".repeat(40)},
  total:{files:2,add:3,del:1},files:[{path:"a|b.py",status:"M",add:1,del:1},{path:"d/e.py",status:"A",add:2,del:0}]});
var h=$("shd").innerHTML;out.detail=[h.indexOf("body text")>=0,h.indexOf("第一个父提交")>=0,h.indexOf("提交 2 / 2")>=0,/data-tgact="next" disabled/.test(h)];
out.key=tgKey("cf|"+B+"|a|b.py");
tgOpen("cf|"+B+"|a|b.py");out.fUrl=calls[calls.length-1];out.fctx=[TG.work.ctx.label,TG.work.ctx.keys.length];out.sel=TG.sel==="c|"+B;
await answer("/gitlog/"+B+"/",200,{add:1,del:1,hunks:[]});out.pos=$("shd").innerHTML.indexOf("本提交文件 1 / 2")>=0;
tgStep(1);out.second=TG.work.path;tgBack();out.backTo=[TG.work.kind,VIEW];tgBack();out.closed=[TG.work,VIEW];
tgAct("hmore");out.moreUrl=calls[calls.length-1];await answer("offset=2",409,{error:"历史已变化"});out.restart=calls[calls.length-1]""")
        self.assertIn("/s/p1/gitlog?limit=40&offset=0", out["histUrl"])
        self.assertEqual(out["rows"], 2)
        self.assertTrue(out["merge"] and out["noInline"] and out["escaped"] and out["sel"] and out["pos"])
        self.assertTrue(out["cUrl"].endswith("/gitlog/" + "b" * 40))
        self.assertEqual(out["detail"], [True, True, True, True])
        self.assertEqual(out["key"], {"t": "cf", "a": "b" * 40, "b": "a|b.py"})
        self.assertTrue(out["fUrl"].endswith("/gitlog/" + "b" * 40 + "/a%7Cb.py"))
        self.assertEqual(out["fctx"], ["本提交文件", 2])
        self.assertEqual(out["second"], "d/e.py")
        self.assertEqual(out["backTo"], ["commit", "diff"])
        self.assertEqual(out["closed"], [None, "chat"])
        self.assertIn("offset=2&head=" + "a" * 40, out["moreUrl"])
        self.assertTrue(out["restart"].endswith("offset=0"))

    def test_detached_head_shared_worktree_and_line_counts_in_header(self):
        out = run_js("""
gchg({git:git({add:1042,del:156,project:"demo-docs-tools"})});
await answer("/gitchanges",200,listing({detached:true,branch:"",head:"1e57c07"+"0".repeat(33),root:"/r/.claude/worktrees/wt1",is_main_worktree:false,shared:{n:3},upstream:{name:"origin/x",ahead:3,behind:11},unstaged:files(1)}));
out.h=RAILHTML;showFiles();out.wide=[VIEW,UNFOLDED];WIDE=false;showFiles();out.view=VIEW;out.full=$("shf").innerHTML""")
        self.assertEqual(out["wide"], ["chat", 1])  # 宽屏：留在聊天，右栏收着就展开
        for want in ("游离 @1e57c07", "demo-docs-tools", "工作树 wt1", "+1042", "−156", "3 个会话共用", "↑3 ↓11"):
            self.assertIn(want, out["h"])
        self.assertEqual(out["view"], "files")
        self.assertIn('data-go="chat"', out["full"])
        self.assertIn("tg-fl", out["full"])

    def test_switch_session_uses_cache_instantly_and_skips_redundant_fetch(self):
        out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({unstaged:files(2),sig:"s1"}));
P="p2";tgReset();out.p2Empty=!tgData();
P="p1";tgReset();out.p1Instant=!!tgData()&&tgGroup("unstaged").length;
gchg({git:git()});out.sameSummaryCalls=count("/gitchanges");
gchg({git:git({add:99})});out.changedSummaryCalls=count("/gitchanges");""")
        self.assertTrue(out["p2Empty"])
        self.assertEqual(out["p1Instant"], 2)  # 切回 p1 0ms 秒显缓存
        self.assertEqual(out["sameSummaryCalls"], 1)  # 摘要没变不重拉
        self.assertEqual(out["changedSummaryCalls"], 2)  # 摘要真变才静默刷新

    def test_one_line_summary_comes_from_the_feed_without_fetching(self):
        out = run_js("""
globalThis.SEC={collapsed:{git:true}};out.unknown=[tgSum(),!!tgRailHtml()];
gchg({tok:"part",git:null});out.part=!!tgRailHtml();
gchg({git:git({branch:"worktree-<x>",changed:2,untracked:null,stats:{untracked:5},add:211,del:1})});out.sum=tgSum();
gchg({git:git({changed:0,add:0,del:0})});out.clean=tgSum();
gchg({git:git({detached:true,changed:1,add:0,del:0})});out.det=tgSum();
gchg({git:null});out.none=[tgSum(),tgRailHtml()];out.calls=calls.length;""")
        self.assertEqual(out["unknown"], ["", True])   # 刚切过来还不知道：先占住那一行，不等会儿冒出来
        self.assertTrue(out["part"])                   # 首包留空是「不知道」，不能当成没有
        self.assertIn(">&lt;x&gt;</span>", out["sum"])
        self.assertIn(">· 7 个文件</span>", out["sum"])
        self.assertIn("+211", out["sum"])
        self.assertIn("−1", out["sum"])
        self.assertIn("· 没有改动</span>", out["clean"])
        self.assertNotIn("tg-add", out["clean"])
        self.assertIn("游离 @aaaaaaa", out["det"])
        self.assertEqual(out["none"], ["", ""])        # 确认不是仓库：那一行不留
        self.assertEqual(out["calls"], 0)

    def test_history_filter_and_worktree_picker_live_under_more(self):
        out = run_js("""
var wt={source:"auto",status:"recognized",reason:"main",selected:"/r/repo",main:true,options:[{path:"/r/repo",main:true,label:"主目录"}]};
var has=function(){var h=tgPanelHtml();return[h.indexOf("data-tgtab")>=0,h.indexOf("tg-q")>=0,h.indexOf("data-tgwt=")>=0]};
gchg({git:git()});await answer("/gitchanges",200,listing({unstaged:files(20),worktree:wt}));
out.plain=has();tgAct("adv");out.more=has();TG.tab="hist";TG.q="f1";tgAct("adv");out.back=has();out.state=[TG.tab,TG.q];
GV.data.worktree=Object.assign({},wt,{status:"ambiguous",candidates:["/a","/b"]});out.ask=has();
GV.data.worktree=Object.assign({},wt,{source:"pick"});out.pick=has();""")
        self.assertEqual(out["plain"], [False, False, False])
        self.assertEqual(out["more"], [True, True, True])
        self.assertEqual(out["back"], [False, False, False])
        self.assertEqual(out["state"], ["changes", ""])
        self.assertEqual(out["ask"], [False, False, True])   # 要人选、或已经手选过：选择器不能藏
        self.assertEqual(out["pick"], [False, False, True])

    def test_hidden_or_collapsed_git_skips_fetch_until_expanded(self):
        out = run_js("""
globalThis.SEC={collapsed:{git:true}};
loadGit();gchg({git:git()});gchg({git:git({add:8})});out.collapsedCalls=count("/gitchanges");out.dirty=GV.dirty;
globalThis.SEC.collapsed.git=false;tgWake();out.afterExpand=count("/gitchanges");
await answer("/gitchanges",200,listing({unstaged:files(1),sig:"s2"}));
WIDE=false;VIEW="chat";P="p3";tgReset();
loadGit();gchg({git:git()});out.mobileChatCalls=count("/gitchanges");
showFiles();out.mobileFilesCalls=count("/gitchanges");""")
        self.assertEqual(out["collapsedCalls"], 0)
        self.assertTrue(out["dirty"])
        self.assertEqual(out["afterExpand"], 1)
        self.assertEqual(out["mobileChatCalls"], 1)  # 手机停在聊天页不发请求
        self.assertEqual(out["mobileFilesCalls"], 2)  # 点进全屏 Git 页才拉


class DiffMountResizeTest(unittest.TestCase):
    """B5：mounts 每次换页都会跑，window 的 resize 监听只能绑一次（不随 mount 累加）。"""

    def test_resize_listener_bound_once_across_mounts(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("no node")
        pre = ("var mounts=[],reg=[],P='w1:p0',DV,RD1,TG={},$=function(){return null},loadGit=function(){},RAIL=function(){return false},"
               "tgReset=function(){},setView=function(){},rail=function(){},view=function(){return'chat'};"
               "var window={addEventListener:function(t){reg.push(t)}},document={addEventListener:function(){}};\n")
        post = ("\nmounts.forEach(function(f){f()});mounts.forEach(function(f){f()});mounts.forEach(function(f){f()});"
                "console.log(JSON.stringify({resize:reg.filter(function(t){return t==='resize'}).length}))")
        r = subprocess.run([node, "-e", pre + diff.DIFF_JS + post], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertEqual(json.loads(r.stdout)["resize"], 1)


if __name__ == "__main__":
    unittest.main()
