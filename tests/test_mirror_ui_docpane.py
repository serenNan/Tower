"""mirror_ui_docpane 单测：会话页左侧就地阅读区（点讲解页入口 → 会话列表滑出渐隐、左侧变阅读区）的样式和脚本接进整页。"""
import json, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_plugins.docs.mirror_ui_docpane as dp  # noqa: E402


BOOT = r"""
const DP_JS = __DP_JS__;
function makeClassList(){
  const s=new Set();
  return {
    add:(...a)=>a.forEach(x=>s.add(x)),
    remove:(...a)=>a.forEach(x=>s.delete(x)),
    contains:x=>s.has(x),
    toggle:(x,f)=>{if(f===undefined){if(s.has(x)){s.delete(x);return false}s.add(x);return true}if(f)s.add(x);else s.delete(x);return !!f},
  };
}
function makeEl(tag){
  const el={
    tagName:tag.toUpperCase(),id:"",className:"",hidden:false,dataset:{},attributes:{},
    style:{_m:{},setProperty(k,v){this._m[k]=String(v)},getPropertyValue(k){return this._m[k]||""}},
    children:[],parentNode:null,isConnected:true,textContent:"",_ls:{},_rectW:480,
    classList:makeClassList(),
    setAttribute(k,v){this.attributes[k]=String(v)},
    getAttribute(k){return this.attributes[k]===undefined?null:this.attributes[k]},
    addEventListener(n,fn){(this._ls[n]=this._ls[n]||[]).push(fn)},
    removeEventListener(n,fn){this._ls[n]=(this._ls[n]||[]).filter(f=>f!==fn)},
    dispatch(n,ev){(this._ls[n]||[]).slice().forEach(f=>f(ev||{}))},
    appendChild(c){c.parentNode=this;this.children.push(c);return c},
    append(...cs){cs.forEach(c=>{if(typeof c==="string")this.textContent+=c;else this.appendChild(c)})},
    after(c){c.parentNode=this.parentNode;if(this.parentNode)this.parentNode.children.push(c)},
    contains(t){return t===this||this.children.some(c=>c.contains&&c.contains(t))},
    focus(){},scrollIntoView(){},setPointerCapture(){},
    getBoundingClientRect(){return{width:this._rectW,left:0,top:0,right:this._rectW,bottom:600}},
    querySelector(sel){
      if(sel===".dpx")return this._dpx;
      if(sel===".dprz")return this._dprz;
      if(sel===".dpf")return this._dpf;
      if(sel===".dpt")return this._dpt;
      if(sel===".dl-n")return this._dln;
      if(sel===".cw")return this._cw;
      if(sel===".head")return null;
      return null;
    },
    querySelectorAll(sel){
      if(sel===".wl-r")return this.children.filter(c=>c.className.indexOf("wl-r")>=0);
      return [];
    },
    closest(sel){return this.className.indexOf(sel.slice(1))>=0?this:null},
  };
  Object.defineProperty(el,"innerHTML",{set(v){
    if(v.indexOf("dpx")>=0){
      el._dpx=makeEl("button");el._dprz=makeEl("div");el._dpf=makeEl("iframe");el._dpt=makeEl("b");
    }
    if(v.indexOf("docslist")>=0){
      const b=makeEl("button");b._dln=makeEl("b");const p=makeEl("div");p.hidden=true;
      el.children=[b,p];el.firstChild=b;
    }
  }});
  return el;
}
function boot(store, throwStorage){
  const body=makeEl("body"),wrap=makeEl("div"),side=makeEl("aside"),main=makeEl("main"),cw=makeEl("div"),docbtn=makeEl("button");
  wrap.clientWidth=1400;main._cw=cw;wrap.appendChild(side);wrap.appendChild(main);
  const docLs={};
  const doc={
    body,activeElement:null,
    createElement:t=>makeEl(t),
    getElementById:id=>id==="main"?main:id==="docbtn"?docbtn:null,
    querySelector:sel=>sel===".wrap"?wrap:sel===".wrap>.side"?side:null,
    addEventListener:(n,fn)=>{(docLs[n]=docLs[n]||[]).push(fn)},
    dispatch:(n,ev)=>{(docLs[n]||[]).slice().forEach(f=>f(ev||{}))},
  };
  const win={
    matchMedia:()=>({matches:true}),
    addEventListener:()=>{},
    innerWidth:1400,innerHeight:900,
  };
  const ls={
    getItem:k=>{if(throwStorage)throw Error("denied");return Object.prototype.hasOwnProperty.call(store,k)?store[k]:null},
    setItem:(k,v)=>{if(throwStorage)throw Error("denied");store[k]=String(v)},
  };
  const ctx={
    window:win,self:win,top:win,document:doc,localStorage:ls,
    matchMedia:win.matchMedia,innerWidth:1400,innerHeight:900,
    setTimeout:fn=>{fn();return 1},clearTimeout:()=>{},location:{pathname:"/s/x",origin:"http://t"},
    $:id=>doc.getElementById(id),hooks:[],mounts:[],P:"",
  };
  const fn=new Function("ctx","with(ctx){\n"+DP_JS+"\n}");
  fn(ctx);
  function mountPane(pid,docs){
    ctx.P=pid;
    docbtn.dataset.docs=JSON.stringify(docs);
    ctx.mounts.forEach(f=>f());
  }
  function getDp(){return wrap.children.find(c=>c.id==="docpane")||null}
  function openDoc(idx){
    const dw=cw.children.find(c=>c.className.indexOf("dl")>=0);
    dw.firstChild.dispatch("click");
    const row=dw.children[1].querySelectorAll(".wl-r")[idx];
    dw.children[1].dispatch("click",{target:row,preventDefault(){}});
  }
  function dragWidth(w){
    const dp=getDp();const rz=dp._dprz;
    dp._rectW=480;
    rz.dispatch("pointerdown",{clientX:480,pointerId:1,preventDefault(){}});
    dp._rectW=w;
    rz.dispatch("pointermove",{clientX:w});
    rz.dispatch("pointerup",{clientX:w});
  }
  return {ctx,body,doc,mountPane,getDp,openDoc,dragWidth};
}
""".replace("__DP_JS__", json.dumps(dp.DP_JS))  # 假页面：够真实的 DP_JS 跑起来


class TestDocpane(unittest.TestCase):
    def test_wired_into_page(self):
        self.assertIn(dp.DP_CSS, ui.page_css())
        self.assertIn(dp.DP_JS, ui.page_js())

    def test_css_slides_side_out_and_respects_motion_and_width(self):
        css = dp.DP_CSS
        self.assertIn("body.dpo .side", css)
        self.assertIn("body.dpo .left-resize{display:none}", css)
        for k in ("translateX(", "opacity:0", "animation:"):
            self.assertIn(k, css)
        self.assertIn("prefers-reduced-motion:reduce", css)
        self.assertIn("(min-width:900px) and (orientation:landscape)", css)  # 手机/窄屏不出阅读区
        self.assertNotIn("position:fixed", css.split(".dptip")[0] + css.split(".dptip.on{opacity:.92}")[1])  # 阅读区自己不 fixed（轻提示条除外）

    def test_js_state_in_trycatch_and_entry_intercept(self):
        js = dp.DP_JS
        for k in ("tower-docpane-sessions", "localStorage.setItem", "localStorage.getItem", "catch(e)"):
            self.assertIn(k, js)
        for old in ("tower-docpane-open", "tower-docpane-w"):
            self.assertNotIn(old, js)
        self.assertIn("#docbtn", js)
        self.assertIn("preventDefault", js)
        self.assertIn("?embed=1", js)
        self.assertIn('"Escape"', js)
        self.assertNotIn("tnEsc", js)  # 输入框里的 Esc 是给终端用的（打断 agent），阅读区和胶囊浮层都不接管 tnEsc 链
        self.assertIn("d.docs", js)  # 跟随当前会话的清单

    def test_per_session_memory_runtime(self):
        """用 Node 跑真实 DP_JS：默认隐藏、按会话隔离、切回/刷新恢复（开关+宽度+所选文档）、关闭保留宽度、200 条上限与异常兜底。"""
        import json, shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("需要 node")
        harness = BOOT + r"""
const docsA=[
  {key:"a/new.md",url:"/f/a/new.md",title:"最新",mt:200,unread:true},
  {key:"a/old.md",url:"/f/a/old.md",title:"旧版",mt:100,unread:false},
];
const docsB=[
  {key:"b/one.md",url:"/f/b/one.md",title:"B方案",mt:300,unread:true},
];
// 1. 即使存在旧全局键 tower-docpane-open="1"，未动过的会话仍默认隐藏
const store={"tower-docpane-open":"1","tower-docpane-w":"650"};
const app1=boot(store,false);
app1.mountPane("paneA",docsA);
const initA=app1.body.classList.contains("dpo");
// 2. 在 A 打开第 2 份讲解页（index=1，a/old.md）并拖宽到 600
app1.openDoc(1);
app1.dragWidth(600);
const aOpen=[app1.body.classList.contains("dpo"),app1.getDp().style.getPropertyValue("--dpw"),app1.getDp()._dpf.getAttribute("src")];
// 3. 切到有讲解页的 B：B 必须隐藏，且不带 dpan
app1.mountPane("paneB",docsB);
const bHidden=[app1.body.classList.contains("dpo"),app1.body.classList.contains("dpan")];
// 4. 切回 A：自动恢复展开、600px、a/old.md
app1.mountPane("paneA",docsA);
const aBack=[app1.body.classList.contains("dpo"),app1.getDp().style.getPropertyValue("--dpw"),app1.getDp()._dpf.getAttribute("src")];
// 5. 模拟刷新页面（重新 boot，保留 localStorage）
const app2=boot(store,false);
app2.mountPane("paneA",docsA);
const aReload=[app2.body.classList.contains("dpo"),app2.getDp().style.getPropertyValue("--dpw"),app2.getDp()._dpf.getAttribute("src")];
app2.mountPane("paneB",docsB);
const bReload=app2.body.classList.contains("dpo");
// 6. 在 A 按 Esc 关闭，切回/刷新仍关闭；再打开仍记住 600px
app2.mountPane("paneA",docsA);
app2.doc.dispatch("keydown",{key:"Escape",preventDefault(){}});
const aClosed=app2.body.classList.contains("dpo");
app2.openDoc(0);
const aReopenW=app2.getDp().style.getPropertyValue("--dpw");
// 7. 上限 200 条裁剪
const big={};for(let i=0;i<205;i++)big["p"+i]={o:1,t:i+1};
store["tower-docpane-sessions"]=JSON.stringify(big);
app2.mountPane("p_new",docsA);app2.openDoc(0);
const pruned=JSON.parse(store["tower-docpane-sessions"]);
const prunedCount=Object.keys(pruned).length;
const oldestDropped=!Object.prototype.hasOwnProperty.call(pruned,"p0");
// 8. localStorage 抛异常时仍不崩且同页隔离
const app3=boot({},true);
app3.mountPane("paneA",docsA);app3.openDoc(0);
const memA=app3.body.classList.contains("dpo");
app3.mountPane("paneB",docsB);
const memB=app3.body.classList.contains("dpo");
console.log(JSON.stringify({initA,aOpen,bHidden,aBack,aReload,bReload,aClosed,aReopenW,prunedCount,oldestDropped,memA,memB}));
"""
        out = subprocess.check_output([node, "-e", harness], text=True)
        res = json.loads(out)
        self.assertFalse(res["initA"])
        self.assertEqual(res["aOpen"], [True, "600px", "/f/a/old.md?embed=1"])
        self.assertEqual(res["bHidden"], [False, False])
        self.assertEqual(res["aBack"], [True, "600px", "/f/a/old.md?embed=1"])
        self.assertEqual(res["aReload"], [True, "600px", "/f/a/old.md?embed=1"])
        self.assertFalse(res["bReload"])
        self.assertFalse(res["aClosed"])
        self.assertEqual(res["aReopenW"], "600px")
        self.assertEqual(res["prunedCount"], 200)
        self.assertTrue(res["oldestDropped"])
        self.assertTrue(res["memA"])
        self.assertFalse(res["memB"])

    def test_document_outside_the_list_stays_open(self):
        """没标记的文档不在讲解页清单里：新消息带来的清单不能把它换掉或收起，刷新后还在，收起后才离开清单。"""
        import json, shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("需要 node")
        harness = BOOT + r"""
const docs=[{key:"a/new.md",url:"/f/a/new.md",title:"最新",mt:200,unread:true}];
const store={};let app=boot(store,false);
const look=()=>{const d=app.getDp();return [app.body.classList.contains("dpo"),d&&d._dpf.getAttribute("src"),d&&d._dpt.textContent]};
const feed=x=>app.ctx.hooks.forEach(f=>f({docs:x})),pane=()=>app.ctx.window.tnDocPane;
const rows=()=>{const dw=app.body&&app.ctx.document.querySelector(".wrap").children[1]._cw.children.find(c=>c.className.indexOf("dl")>=0);return dw?dw.firstChild._dln.textContent:0};
app.mountPane("paneA",docs);
pane().open("tower/#9 记录.md","/f/tower/%239%20%E8%AE%B0%E5%BD%95.md","#9 记录.md");
const opened=look();feed(docs);const afterFeed=look();feed([]);const afterEmpty=look();feed(docs);
app.mountPane("paneB",[]);const other=look()[0];app.mountPane("paneA",docs);const back=look();
app=boot(store,false);app.mountPane("paneA",docs);const reload=look();feed(docs);const reloadFeed=look();
app=boot(store,false);app.ctx.location.pathname="/share/TOK/view";app.mountPane("paneA",docs);const guest=look();
app=boot(store,false);app.mountPane("paneA",docs);const countOpen=rows();pane().close();feed(docs);const closed=[look()[0],rows()];
pane().open("tower/#9 记录.md","/f/tower/x.md","x");app.openDoc(1);const picked=look();app=boot(store,false);app.mountPane("paneA",docs);const pickedReload=look();
feed([{key:"a/newer.md",url:"/f/a/newer.md",title:"更新",mt:300}]);const removed=look();
pane().open("tower/方案(v2).md","/f/tower/%E6%96%B9%E6%A1%88%28v2%29.md","方案(v2).md");const first=look()[1];feed(docs);const same=first===look()[1];
console.log(JSON.stringify({opened,afterFeed,afterEmpty,other,back,reload,reloadFeed,guest,countOpen,closed,picked,pickedReload,removed,same}));
"""
        res = json.loads(subprocess.check_output([node, "-e", harness], text=True))
        note = [True, "/f/tower/%239%20%E8%AE%B0%E5%BD%95.md?embed=1", "#9 记录.md"]
        for step in ("opened", "afterFeed", "afterEmpty", "back", "reload", "reloadFeed"):
            self.assertEqual(res[step], note, step)
        self.assertFalse(res["other"])
        self.assertEqual(res["guest"], [True, "/share/TOK" + note[1], note[2]])
        self.assertEqual((res["countOpen"], res["closed"]), (2, [False, 1]))
        self.assertEqual(res["picked"], [True, "/f/a/new.md?embed=1", "最新"])
        self.assertEqual(res["pickedReload"], res["picked"])
        self.assertEqual(res["removed"], [True, "/f/a/newer.md?embed=1", "更新"])  # 清单里的讲解页没了，照旧换成最新一份
        self.assertTrue(res["same"], "来新消息时地址写法变了会整页重载，读到一半跳回顶上")

    def test_entry_is_left_round_button_with_waitlist_style_popup(self):
        """宽屏入口 = .cw 左上角圆钮（Lucide book-open 原样路径、角标=份数、有未读变橙）+ 「待你指示」同款浮层（#docslist，复用 waitlist 的 LIST_CSS 与 .wl-* 类）；
        ↑↓ 选 / Enter 开 / Esc 关 / 点外面关 / 再点钮收起；没讲解页不显示；旧的悬浮卡片/胶囊/目录条代码都已撤。"""
        css, js = dp.DP_CSS, dp.DP_JS
        wide = css.split("@media (min-width:900px) and (orientation:landscape){", 1)[1]
        self.assertIn("#main #docbtn{display:none}", wide)
        for k in (".wl-w.dl{left:14px;right:auto}", "#docslist{left:0;right:auto}", ".dl-btn.un{background:var(--wait)", ".dl-n{position:absolute;top:-4px;right:-4px"):
            self.assertIn(k, wide)
        for k in ('"wl-w dl none"', 'class="wl-btn dl-btn"', 'id="docslist"', '"wl-r', '"wl-i"', '"wl-n"', '"wl-s"', '"wl-a"', '"wl-h"', '"wl-tip"',
                  "M12 5v16", "M20.001 19A2 2 0 0022 17V5", "m.querySelector(\".cw\")", "cw.appendChild(e)", "e.classList.remove(\"none\")", "DWB.classList.toggle(\"un\"",
                  '"ArrowDown"', '"Enter"', '"Escape"', "e.stopPropagation()", "!DW.contains(e.target)", "(b.mt||0)-(a.mt||0)", "pick(i)", "ago(x.mt)", "self!==top"):
            self.assertIn(k, js)
        self.assertNotIn("document.querySelector(\"#main .cw\")", js)  # 全页版「让位检测」按这个串计数，不能多出一处
        for gone in ("dcard", "dcn", "dch", "place()", "ResizeObserver", "docbar", "tower-docs-card-fold", "insertBefore(e,c.firstChild)"):
            self.assertNotIn(gone, css + js)
        self.assertNotIn(".chat>", css.replace(".chat>.tpw", ""))  # 不往消息区塞东西：会话内容位置/宽度不变

    def test_popup_reuses_waitlist_css(self):
        """浮层样式不另写一套：waitlist 的 LIST_CSS 后代规则同时覆盖 #docslist，浮层盒子规则同步一份。"""
        import tower_app.features.web.chat.mirror_ui_waitlist as wl
        self.assertIn("#docslist{position:absolute;top:46px;right:0", wl.LIST_CSS)
        self.assertIn(":is(#waitlist,#docslist) .wl-r", wl.LIST_CSS)
        self.assertIn("#waitlist[hidden],#docslist[hidden]{display:none}", wl.LIST_CSS)
        self.assertEqual(wl.LIST_CSS.count("#waitlist{position:absolute"), 1)

    def test_older_history_insert_untouched(self):
        """卡片已移出 #chat，加载更早消息的插入恢复原样（afterbegin）。"""
        self.assertIn('c.insertAdjacentHTML("afterbegin",h);restore(c)', ui.JS)
        self.assertNotIn("f0.insertAdjacentHTML", ui.JS)

    def test_esc_guard_for_inputs_find_box_and_zoom(self):
        """iframe 内也守卫：输入框/查找框里、放大图 .zm 开着时不收阅读区；iframe 内走捕获阶段（放大图的 Esc 会先把 .zm 移掉）。"""
        js = dp.DP_JS
        self.assertIn("function busy(d)", js)
        self.assertIn("INPUT|TEXTAREA|SELECT", js)
        self.assertIn('querySelector(".zm")', js)
        self.assertIn("if(!busy(f.contentDocument))esc(e)},true)", js)
        self.assertIn("if(!busy(document))esc(e)", js)

    def test_add_quote_failure_shows_tip_not_silent(self):
        js = dp.DP_JS
        self.assertIn("if(!(window.tnComposer&&tnComposer.addQuote(a.text,v,title)))tip(", js)
        self.assertIn("function tip(", js)
        self.assertNotIn("alert(", js)

    def test_annotation_flows_to_parent_composer_not_send(self):
        """阅读区里选字 → 「批注」钮 → 小输入框 → tnComposer.addQuote（待发列表）；不直接 /send，也不碰独立 /docs 页的 Annot。"""
        js = dp.DP_JS
        for k in ("getSelection", "tnannot", "pdOpen(", "tnComposer.addQuote(", "tnComposer.can()"):
            self.assertIn(k, js)
        self.assertNotIn("/send", js)
        self.assertNotIn("/annot", js)

    def test_doclink_click_opens_left_docpane_without_navigation(self):
        """宽屏点击消息里的 a.doclink：阻止整页跳转，直接在左侧 #docpane 展开对应讲解页（不在列表时也能临时加载）。"""
        import json, shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("需要 node")
        harness = r"""
const DP_JS = __DP_JS__;
function makeClassList(){const s=new Set();return{add:(...a)=>a.forEach(x=>s.add(x)),remove:(...a)=>a.forEach(x=>s.delete(x)),contains:x=>s.has(x),toggle:(x,f)=>{if(f===undefined){if(s.has(x)){s.delete(x);return false}s.add(x);return true}if(f)s.add(x);else s.delete(x);return !!f}}}
function makeEl(tag){
  const el={tagName:tag.toUpperCase(),id:"",className:"",hidden:false,dataset:{},attributes:{},
    style:{_m:{},setProperty(k,v){this._m[k]=String(v)},getPropertyValue(k){return this._m[k]||""}},
    children:[],parentNode:null,isConnected:true,textContent:"",_ls:{},classList:makeClassList(),
    setAttribute(k,v){this.attributes[k]=String(v)},getAttribute(k){return this.attributes[k]===undefined?null:this.attributes[k]},
    addEventListener(n,fn){(this._ls[n]=this._ls[n]||[]).push(fn)},removeEventListener(){},
    appendChild(c){c.parentNode=this;this.children.push(c);return c},append(...cs){cs.forEach(c=>{if(typeof c!=="string")this.appendChild(c)})},
    after(c){c.parentNode=this.parentNode;if(this.parentNode)this.parentNode.children.push(c)},
    contains(t){return t===this||this.children.some(c=>c.contains&&c.contains(t))},focus(){},scrollIntoView(){},
    querySelector(sel){if(sel===".dpx")return this._dpx;if(sel===".dprz")return this._dprz;if(sel===".dpf")return this._dpf;if(sel===".dpt")return this._dpt;if(sel===".dl-n")return this._dln;if(sel===".cw")return this._cw;return null},
    querySelectorAll(){return[]},
    closest(sel){return sel===".chat .in a.doclink"&&this._isDoclink?this:null}};
  Object.defineProperty(el,"innerHTML",{set(v){if(v.indexOf("dpx")>=0){el._dpx=makeEl("button");el._dprz=makeEl("div");el._dpf=makeEl("iframe");el._dpt=makeEl("b")}if(v.indexOf("docslist")>=0){const b=makeEl("button");b._dln=makeEl("b");const p=makeEl("div");p.hidden=true;el.children=[b,p];el.firstChild=b}}});
  return el;
}
function run(isWide){
  const body=makeEl("body"),wrap=makeEl("div"),side=makeEl("aside"),main=makeEl("main"),cw=makeEl("div"),docbtn=makeEl("button");
  wrap.clientWidth=isWide?1400:400;main._cw=cw;wrap.appendChild(side);wrap.appendChild(main);
  const docLs={};
  const doc={body,activeElement:null,createElement:t=>makeEl(t),getElementById:id=>id==="main"?main:id==="docbtn"?docbtn:null,
    querySelector:sel=>sel===".wrap"?wrap:sel===".wrap>.side"?side:null,
    addEventListener:(n,fn)=>{(docLs[n]=docLs[n]||[]).push(fn)},dispatch:(n,ev)=>{(docLs[n]||[]).slice().forEach(f=>f(ev))}};
  const win={matchMedia:()=>({matches:isWide}),addEventListener:()=>{},innerWidth:isWide?1400:400,innerHeight:900};
  const store={};
  const ls={getItem:k=>store[k]||null,setItem:(k,v)=>{store[k]=String(v)}};
  const ctx={window:win,self:win,top:win,document:doc,localStorage:ls,matchMedia:win.matchMedia,innerWidth:win.innerWidth,innerHeight:900,
    setTimeout:fn=>{fn();return 1},clearTimeout:()=>{},$:id=>doc.getElementById(id),hooks:[],mounts:[],P:"p1"};
  new Function("ctx","with(ctx){\n"+DP_JS+"\n}")(ctx);
  docbtn.dataset.docs=JSON.stringify([]);ctx.mounts.forEach(f=>f());
  const a=makeEl("a");a._isDoclink=true;a.dataset={docKey:"tower/#D 方案.md",docUrl:"/f/tower/%23D%20%E6%96%B9%E6%A1%88.md",docTitle:"方案"};
  let prevented=false;
  doc.dispatch("click",{target:a,button:0,defaultPrevented:false,preventDefault(){prevented=true}});
  const dp=wrap.children.find(c=>c.id==="docpane")||null;
  return{prevented,open:body.classList.contains("dpo"),src:dp?dp._dpf.getAttribute("src"):null,title:dp?dp._dpt.textContent:null};
}
console.log(JSON.stringify({wide:run(true),narrow:run(false)}));
""".replace("__DP_JS__", json.dumps(dp.DP_JS))
        res = json.loads(subprocess.check_output([node, "-e", harness], text=True))
        self.assertEqual(res["wide"], {"prevented": True, "open": True, "src": "/f/tower/%23D%20%E6%96%B9%E6%A1%88.md?embed=1", "title": "方案"})
        self.assertEqual(res["narrow"], {"prevented": False, "open": False, "src": None, "title": None})

    def test_embedded_doclink_asks_parent_instead_of_hitting_frame_ancestors(self):
        """在管家/健康会话 iframe（self !== top）里点 .doclink：不就地展开、也不跳 /docs/r（那边 frame-ancestors 'none' 会白屏），
        改成同源 postMessage({type:"tn-open-doc"}) 交给父页开宽敞阅读器；父页够不着时兜底新窗打开。"""
        import json, shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("需要 node")
        harness = r"""
const DP_JS = __DP_JS__;
function makeClassList(){const s=new Set();return{add:(...a)=>a.forEach(x=>s.add(x)),remove:(...a)=>a.forEach(x=>s.delete(x)),contains:x=>s.has(x),toggle:(x,f)=>{if(f===undefined){if(s.has(x)){s.delete(x);return false}s.add(x);return true}if(f)s.add(x);else s.delete(x);return !!f}}}
function makeEl(tag){
  const el={tagName:tag.toUpperCase(),id:"",className:"",hidden:false,dataset:{},attributes:{},
    style:{_m:{},setProperty(k,v){this._m[k]=String(v)},getPropertyValue(k){return this._m[k]||""}},
    children:[],parentNode:null,isConnected:true,textContent:"",_ls:{},classList:makeClassList(),
    setAttribute(k,v){this.attributes[k]=String(v)},getAttribute(k){return this.attributes[k]===undefined?null:this.attributes[k]},
    addEventListener(n,fn){(this._ls[n]=this._ls[n]||[]).push(fn)},removeEventListener(){},
    appendChild(c){c.parentNode=this;this.children.push(c);return c},append(...cs){cs.forEach(c=>{if(typeof c!=="string")this.appendChild(c)})},
    after(c){c.parentNode=this.parentNode;if(this.parentNode)this.parentNode.children.push(c)},
    contains(t){return t===this||this.children.some(c=>c.contains&&c.contains(t))},focus(){},scrollIntoView(){},
    querySelector(sel){if(sel===".dpx")return this._dpx;if(sel===".dprz")return this._dprz;if(sel===".dpf")return this._dpf;if(sel===".dpt")return this._dpt;if(sel===".dl-n")return this._dln;if(sel===".cw")return this._cw;return null},
    querySelectorAll(){return[]},
    closest(sel){return sel===".chat .in a.doclink"&&this._isDoclink?this:null}};
  Object.defineProperty(el,"innerHTML",{set(v){if(v.indexOf("dpx")>=0){el._dpx=makeEl("button");el._dprz=makeEl("div");el._dpf=makeEl("iframe");el._dpt=makeEl("b")}if(v.indexOf("docslist")>=0){const b=makeEl("button");b._dln=makeEl("b");const p=makeEl("div");p.hidden=true;el.children=[b,p];el.firstChild=b}}});
  return el;
}
// embedded=true 模拟 /s/<pane>?embed=1 在 iframe 里（self !== top）
function run(embedded, parentBroken, takes=true){
  const body=makeEl("body"),wrap=makeEl("div"),side=makeEl("aside"),main=makeEl("main"),cw=makeEl("div"),docbtn=makeEl("button");
  wrap.clientWidth=1400;main._cw=cw;wrap.appendChild(side);wrap.appendChild(main);
  const docLs={}, posted=[], opened=[];
  const doc={body,activeElement:null,createElement:t=>makeEl(t),getElementById:id=>id==="main"?main:id==="docbtn"?docbtn:null,
    querySelector:sel=>sel===".wrap"?wrap:sel===".wrap>.side"?side:null,
    addEventListener:(n,fn)=>{(docLs[n]=docLs[n]||[]).push(fn)},dispatch:(n,ev)=>{(docLs[n]||[]).slice().forEach(f=>f(ev))}};
  // 预览成新窗打开：window.open 一定拒绝
  const selfWin={matchMedia:()=>({matches:true}),addEventListener:()=>{},innerWidth:1400,innerHeight:900,open:()=>{throw new Error("blocked")},location:{href:""}};
  const parent={tnOpensDoc:takes,postMessage(msg,origin){if(parentBroken)throw new Error("cross-origin");posted.push([msg,origin])}};
  const win={matchMedia:selfWin.matchMedia,addEventListener:()=>{},innerWidth:1400,innerHeight:900,
    parent:embedded?parent:undefined,open:(u,t,f)=>{opened.push([u,t,f])}};
  const store={};
  const ls={getItem:k=>store[k]||null,setItem:(k,v)=>{store[k]=String(v)}};
  const ctx={window:win,self:embedded?win:selfWin,top:selfWin,document:doc,localStorage:ls,matchMedia:win.matchMedia,innerWidth:1400,innerHeight:900,
    setTimeout:fn=>{fn();return 1},clearTimeout:()=>{},$:id=>doc.getElementById(id),hooks:[],mounts:[],P:"p1",
    location:{origin:"https://tower.test"}};
  new Function("ctx","with(ctx){\n"+DP_JS+"\n}")(ctx);
  docbtn.dataset.docs=JSON.stringify([]);ctx.mounts.forEach(f=>f());
  const a=makeEl("a");a._isDoclink=true;  // href 是 /docs/r?doc=...，在 iframe 里点了会被 frame-ancestors 拦
  a.attributes.href="/docs/r?doc=tower%2F%23D%20%E6%96%B9%E6%A1%88.md&from=%2Fs%2Fw9%3Ap1";
  a.dataset={docKey:"tower/#D 方案.md",docUrl:"/f/tower/%23D%20%E6%96%B9%E6%A1%88.md",docTitle:"方案"};
  let prevented=false;
  doc.dispatch("click",{target:a,button:0,defaultPrevented:false,preventDefault(){prevented=true}});
  const dp=wrap.children.find(c=>c.id==="docpane")||null;
  return{prevented,open:body.classList.contains("dpo"),src:dp?dp._dpf.getAttribute("src"):null,posted,opened,top:selfWin.location.href};
}
console.log(JSON.stringify({embedded:run(true,false),broken:run(true,true),alone:run(true,false,false),plain:run(false,false)}));
""".replace("__DP_JS__", json.dumps(dp.DP_JS))
        res = json.loads(subprocess.check_output([node, "-e", harness], text=True))
        embedded = res["embedded"]
        self.assertTrue(embedded["prevented"], "iframe 里必须拦掉默认跳转，否则浏览器会去 /docs/r 撞 frame-ancestors")
        self.assertFalse(embedded["open"], "iframe 里不就地展开左侧阅读区（那是整页会话视图的能力）")
        self.assertIsNone(embedded["src"])
        self.assertEqual(len(embedded["posted"]), 1)
        message, origin = embedded["posted"][0]
        self.assertEqual(origin, "https://tower.test")  # 只发给同源父页
        self.assertEqual(message["type"], "tn-open-doc")
        self.assertEqual(message["url"], "/f/tower/%23D%20%E6%96%B9%E6%A1%88.md")  # 给父页的是 /f/ 站内只读路径，不是 /docs/r
        self.assertEqual(message["title"], "方案")
        self.assertIn("/docs/r?doc=", message["href"])
        self.assertEqual(embedded["opened"], [])
        self.assertEqual(embedded["top"], "")
        # 接单页右栏、看板停靠面板也嵌着会话，但不会开文档：发消息没人理，点了像坏的；直接整页去阅读页
        alone = res["alone"]
        self.assertEqual((alone["prevented"], alone["posted"], alone["opened"], alone["open"]), (True, [], [], False))
        self.assertTrue(alone["top"].startswith("/docs/r?doc="), alone["top"])
        # 父页够不着（跨源 postMessage 抛异常）：兜底新窗打开，也不在 iframe 内跳 /docs/r
        broken = res["broken"]
        self.assertTrue(broken["prevented"])
        self.assertEqual(broken["posted"], [])
        self.assertFalse(broken["open"])
        # 没嵌 iframe 的整页会话视图：行为不变，点卡片就地展开
        plain = res["plain"]
        self.assertTrue(plain["prevented"])
        self.assertTrue(plain["open"])
        self.assertEqual(plain["src"], "/f/tower/%23D%20%E6%96%B9%E6%A1%88.md?embed=1")
        self.assertEqual(plain["posted"], [])

    def test_class_names_unique(self):
        import glob
        ROOT = Path(__file__).resolve().parents[1]
        for n in ("docpane", "dpan", "dpdrag"):
            # guest_files_ui 只查询复用原生 .docpane 标题栏插下载按钮，未重定义样式
            hits = [f for f in glob.glob(str(ROOT / "skills/central-hub/scripts/*.py")) + glob.glob(str(ROOT / "tower_app/features/**/*.py"), recursive=True)
                    if n in Path(f).read_text(encoding="utf-8") and not any(k in f for k in ("mirror_ui_docpane", "mirror_sessions_ui", "guest_files_ui", "test_"))]
            self.assertEqual(hits, [], n)


if __name__ == "__main__":
    unittest.main()
