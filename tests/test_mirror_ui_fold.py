"""mirror_ui_fold 单测：会话页两栏折叠按钮、样式、localStorage 持久化都接进整页，嵌入面板不出按钮。"""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_app.features.web.chat.mirror_ui_fold as fd  # noqa: E402


class TestFold(unittest.TestCase):
    def test_buttons_have_ids_and_labels(self):
        self.assertIn('id="fdl"', fd.FOLD_BTN_L)
        self.assertIn('id="fdr"', fd.FOLD_BTN_R)
        self.assertIn("aria-label", fd.FOLD_BTN_L + fd.FOLD_BTN_R)

    def test_css_only_wide_and_wired_in(self):
        self.assertIn("margin-left:calc(-1 * var(--left-size))", fd.FOLD_CSS)
        self.assertIn("(min-width:1100px) and (orientation:landscape){#fdr", fd.FOLD_CSS)
        self.assertNotIn("position:fixed", fd.FOLD_CSS)
        self.assertNotIn("padding-top:44px", fd.FOLD_CSS)
        self.assertIn("b.hidden=!r||r.hidden", fd.FOLD_JS)
        self.assertIn("body.nofr .main.railon{padding-right:0}", fd.FOLD_CSS)
        self.assertIn(fd.FOLD_CSS, ui.CSS)
        self.assertIn(fd.FOLD_JS, ui.JS)

    def test_state_persisted_in_trycatch(self):
        for k in ("tower-fold-sessions", "localStorage.setItem", "localStorage.getItem", "catch(e)"):
            self.assertIn(k, fd.FOLD_JS)
        for old in ("tower-fold-l", "tower-fold-r"):
            self.assertNotIn(old, fd.FOLD_JS)

    def test_per_session_memory_runtime(self):
        """用 Node 跑真实 FOLD_JS：未动过默认两栏均显示、按会话隔离、切回/刷新恢复、railUnfold 只影响当前会话、emb 模式不折叠。"""
        import json, shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("需要 node")
        harness = r"""
const FOLD_JS = __FOLD_JS__;
function makeClassList(){
  const s=new Set();
  return {
    add:(...a)=>a.forEach(x=>s.add(x)),
    remove:(...a)=>a.forEach(x=>s.delete(x)),
    contains:x=>s.has(x),
    toggle:(x,f)=>{if(f===undefined){if(s.has(x)){s.delete(x);return false}s.add(x);return true}if(f)s.add(x);else s.delete(x);return !!f},
  };
}
function boot(store, emb, failSet){
  const body={classList:makeClassList()};
  if(emb)body.classList.add("emb");
  const btns={
    nofl:{dataset:{f:"nofl"},classList:makeClassList(),attrs:{},setAttribute(k,v){this.attrs[k]=v},closest:sel=>sel===".foldbtn"?btns.nofl:null},
    nofr:{dataset:{f:"nofr"},classList:makeClassList(),attrs:{},setAttribute(k,v){this.attrs[k]=v},closest:sel=>sel===".foldbtn"?btns.nofr:null},
  };
  const rail={hidden:false},docLs={};
  const doc={
    body,
    getElementById:id=>id==="fdr"?btns.nofr:id==="rail"?rail:null,
    querySelector:sel=>sel==='.foldbtn[data-f="nofl"]'?btns.nofl:sel==='.foldbtn[data-f="nofr"]'?btns.nofr:null,
    addEventListener:(n,fn)=>{(docLs[n]=docLs[n]||[]).push(fn)},
    clickBtn:k=>(docLs.click||[]).forEach(f=>f({target:btns[k]})),
  };
  const ls={
    getItem:k=>Object.prototype.hasOwnProperty.call(store,k)?store[k]:null,
    setItem:(k,v)=>{if(failSet)throw Error("QuotaExceededError");store[k]=String(v)},
  };
  const ctx={window:{},document:doc,localStorage:ls,$:id=>doc.getElementById(id),mounts:[],P:"",railUnfold:null,RAIL_EXT:{}};
  new Function("ctx","with(ctx){\n"+FOLD_JS+"\n}")(ctx);
  function mountPane(pid){ctx.P=pid;ctx.mounts.forEach(f=>f())}
  function st(){return[body.classList.contains("nofl"),body.classList.contains("nofr")]}
  return {ctx,doc,mountPane,st};
}
// 1. 即使存在旧全局键 tower-fold-r="1"，未动过的会话仍默认两栏都显示
const store={"tower-fold-l":"1","tower-fold-r":"1"};
const app1=boot(store,false,false);
app1.mountPane("paneA");
const initA=app1.st();
// 2. 会话 A 折叠右栏 -> 切到 B（B 仍默认显示）-> 切回 A（A 恢复折叠右栏）
app1.doc.clickBtn("nofr");
const aFolded=app1.st();
app1.mountPane("paneB");
const bDefault=app1.st();
app1.mountPane("paneA");
const aBack=app1.st();
// 3. 模拟刷新页面（保留 localStorage）
const app2=boot(store,false,false);
app2.mountPane("paneA");
const aReload=app2.st();
app2.mountPane("paneB");
const bReload=app2.st();
// 4. 在 B 折左栏，回 A 调 railUnfold 只展开 A 的右栏、不影响 B
app2.doc.clickBtn("nofl");
app2.mountPane("paneA");
app2.ctx.railUnfold();
const aAfterUnfold=app2.st();
app2.mountPane("paneB");
const bStillLeftFolded=app2.st();
// 5. emb 嵌入面板始终不吃折叠状态
const embApp=boot(store,true,false);
embApp.mountPane("paneB");
const embState=embApp.st();
// 6. 上限 200 条裁剪
const big={};for(let i=0;i<205;i++)big["p"+i]={r:1,t:i+1};
store["tower-fold-sessions"]=JSON.stringify(big);
app2.mountPane("p_new");app2.doc.clickBtn("nofr");
const pruned=JSON.parse(store["tower-fold-sessions"]);
const prunedCount=Object.keys(pruned).length;
const oldestDropped=!Object.prototype.hasOwnProperty.call(pruned,"p0");
// 7. setItem 抛 QuotaExceededError 时退回内存记忆（getItem 正常也不回退旧存储）
const app3=boot({},false,true);
app3.mountPane("paneA");app3.doc.clickBtn("nofr");
app3.mountPane("paneB");
const quotaB=app3.st();
app3.mountPane("paneA");
const quotaA=app3.st();
console.log(JSON.stringify({initA,aFolded,bDefault,aBack,aReload,bReload,aAfterUnfold,bStillLeftFolded,embState,prunedCount,oldestDropped,quotaA,quotaB}));
""".replace("__FOLD_JS__", json.dumps(fd.FOLD_JS))
        out = subprocess.check_output([node, "-e", harness], text=True)
        res = json.loads(out)
        self.assertEqual(res["initA"], [False, False])
        self.assertEqual(res["aFolded"], [False, True])
        self.assertEqual(res["bDefault"], [False, False])
        self.assertEqual(res["aBack"], [False, True])
        self.assertEqual(res["aReload"], [False, True])
        self.assertEqual(res["bReload"], [False, False])
        self.assertEqual(res["aAfterUnfold"], [False, False])
        self.assertEqual(res["bStillLeftFolded"], [True, False])
        self.assertEqual(res["embState"], [False, False])
        self.assertEqual(res["prunedCount"], 200)
        self.assertTrue(res["oldestDropped"])
        self.assertEqual(res["quotaA"], [False, True])
        self.assertEqual(res["quotaB"], [False, False])

    def test_page_has_buttons_not_embed(self):
        import tower_app.features.web.chat.mirror_chat_view as view
        src = Path(view.__file__).read_text(encoding="utf-8")
        self.assertIn("head = f'{FOLD_BTN_L}<div class=\"hl\"", src)  # 后面可能带 {ident} 等属性
        self.assertIn("head += FOLD_BTN_R", src)
        self.assertIn('classList.contains("emb")', fd.FOLD_JS)  # 嵌入面板不吃折叠状态

    def test_class_names_unique(self):
        import glob
        ROOT = Path(__file__).resolve().parents[1]
        for n in ("nofl", "nofr", "foldbtn"):
            hits = [f for f in glob.glob(str(ROOT / "skills/central-hub/scripts/*.py")) + glob.glob(str(ROOT / "tower_app/features/**/*.py"), recursive=True) if n in open(f, encoding="utf-8").read() and "mirror_ui_fold" not in f and not (n, Path(f).name) in {("nofl", "mirror_ui_cc.py"), ("foldbtn", "mirror_sessions_ui.py"), ("nofl", "mirror_ui_sidepane.py"), ("nofl", "mirror_ui_dock.py"), ("nofl", "mirror_ui_skin_opus.py"), ("nofl", "mirror_ui_skin_starry.py"), ("nofl", "mirror_ui_skin_tivano.py"), ("foldbtn", "mirror_ui_skin_tivano.py")}]  # 这几处是有意引用：功能格量左栏还在不在、底部五格看列表收没收起、侧栏玻璃样式带 :not(.nofl)（382af32），头部样式给 .foldbtn 上色
            self.assertEqual(hits, [], n)


if __name__ == "__main__":
    unittest.main()
