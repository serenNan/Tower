"""网页版「连不上 Mac」提示条：结构断言 + node 真跑 mirrored offline JS（连续失败计数 / 成功隐藏 / offline 事件 / 4xx 不计）。"""
import json, shutil, subprocess, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_embed as mirror_embed  # noqa: E402
import tower_plugins.docs.mirror_live as mirror_live  # noqa: E402
import tower_app.features.web.core.mirror_nav as mirror_nav  # noqa: E402
import tower_app.features.web.core.mirror_offline as mirror_offline  # noqa: E402


def seg():
    s = mirror_offline.JS
    return s[s.index(">") + 1: s.rindex("</script>")]


NODE_HARNESS = r"""const vm=require("vm");
const SEG=__SEG__;
function mk(){
  const listeners={}; const timers=[]; const intervals=[];
  const classes=new Set();
  const calls=[];
  function el(tag){return {tagName:tag.toUpperCase(),children:[],attrs:{},style:{},hidden:false,textContent:"",
    className:"",classList:{add:c=>classes.add(c),remove:c=>classes.delete(c),contains:c=>classes.has(c)},
    setAttribute(k,v){this.attrs[k]=v},appendChild(c){c.parentNode=this;c.isConnected=true;this.children.push(c)},
    removeChild(c){this.children=this.children.filter(x=>x!==c);c.parentNode=null;c.isConnected=false},
    addEventListener(t,f){this["on_"+t]=f}}}
  const body=el("body");
  const pre=el("div"); pre.id="tn-off"; pre.isConnected=false; pre.parentNode=null;
  const doc={body,createElement:el,getElementById:(i)=>i==="tn-off"?pre:null,
    addEventListener(t,f){(listeners[t]=listeners[t]||[]).push(f)}};
  const loc={href:"http://h/",origin:"http://h"};
  const win={navigator:{onLine:true},location:loc,Event:function(n){this.type=n},fetch,
    addEventListener(t,f){(listeners[t]=listeners[t]||[]).push(f)},dispatchEvent(e){ (listeners[e.type]||[]).forEach(f=>f(e)) }};
  function res(ok,status){return {ok,status}}
  let behavior=(u)=>Promise.resolve({ok:true,status:200});
  function fetch(u,init){calls.push(u);try{return behavior(u)}catch(e){return Promise.reject(e)}}
  let now=10000;
  const FakeDate={now:()=>now};
  const ctx={window:win,navigator:win.navigator,location:loc,document:doc,URL,Promise,console,Error,Date:FakeDate,
    setInterval:(f,ms)=>{intervals.push(f);return f},setTimeout:(f,ms)=>{timers.push(f);return f},clearTimeout:()=>{},
    fetch,Event:win.Event};
  ctx.self=ctx.window; ctx.globalThis=ctx;
  ctx.addEventListener=(t,f)=>{(listeners[t]=listeners[t]||[]).push(f)};
  vm.createContext(ctx);
  vm.runInContext(SEG,ctx);
  if(typeof win.fetch!=='function')win.fetch=fetch;  // 脚本只包已有 fetch
  return {ctx,win,doc,listeners,timers,intervals,calls,classes,res,setBehavior:b=>behavior=b,
          advance:ms=>{now+=ms},
          fetch:(u,i)=>win.fetch(u,i),
          fire:(t,data)=>(listeners[t]||[]).forEach(f=>f(data||{})),
          bar:()=>pre};
}
const out={};
const tick=()=>new Promise(r=>setTimeout(r,0));  // 让 offline 脚本挂在 fetch 上的 then 回调都跑完
(async()=>{
  // 1 重启 5 秒宽限期内 3 次失败不闪断连条，超过 5 秒才显示
  let a=mk(); a.setBehavior(()=>Promise.reject(new Error("x")));
  for(let i=0;i<3;i++){ try{ await a.fetch("/s/m") }catch(e){} }
  await tick();
  out.s1_grace_hidden = !a.classes.has("on");
  a.advance(5100);
  try{ await a.fetch("/s/m") }catch(e){}
  await tick();
  out.s1_shown = a.classes.has("on"); out.stage1=[...a.classes];
  // 2 成功后隐藏（/mirror/version 探通）
  a.setBehavior(()=>Promise.resolve(a.res(true,200)));
  await a.fetch("/mirror/version"); await tick();
  out.s2_hidden = !a.classes.has("on");
  // 3 offline 事件立即显示
  let b=mk(); b.fire("offline");
  out.s3_offline = b.classes.has("on");
  // 4 4xx 不计数（连着 5 次 404 仍不显示）
  let c=mk(); c.setBehavior(()=>Promise.resolve(c.res(false,404)));
  for(let i=0;i<5;i++){ await c.fetch("/s/m"); }
  await tick();
  out.s4_4xx = !c.classes.has("on");
  // 5 5xx 计数：超 5 秒后 3 次 500 显示
  let d=mk(); d.setBehavior(()=>Promise.resolve(d.res(false,500)));
  for(let i=0;i<3;i++){ await d.fetch("/s/m"); }
  d.advance(5100);
  await d.fetch("/s/m");
  await tick();
  out.s5_5xx = d.classes.has("on");
  // 6 跨域不计数
  let e=mk(); e.setBehavior(()=>Promise.reject(new Error("x")));
  for(let i=0;i<4;i++){ try{ await e.fetch("http://other/x") }catch(e){} }
  await tick();
  out.s6_cross = !e.classes.has("on");
  // 7 重试按钮触发探针
  let f=mk(); f.fire("offline"); f.setBehavior(()=>Promise.resolve(f.res(true,200)));
  const btn=f.bar().children.find(x=>x.className==="tn-off-b"); btn.on_click(); await tick();
  out.s7_retry_hidden = !f.classes.has("on");
  // 8 连续 3 次 AbortError（长轮询切换会 abort）不计数、不显示
  let g=mk(); g.setBehavior(()=>{const e=new Error("aborted");e.name="AbortError";throw e});
  for(let i=0;i<3;i++){ try{ await g.fetch("/s/x/m") }catch(e){} }
  await tick();
  out.s8_abort = !g.classes.has("on");
  console.log(JSON.stringify(out));
})();
"""


class TestOfflineModule(unittest.TestCase):
    def test_text_matches_ios(self):
        self.assertIn("连不上 Mac", mirror_offline.TEXT)
        self.assertIn("Tailscale", mirror_offline.TEXT)

    def test_css_styles(self):
        self.assertIn("env(safe-area-inset-top)", mirror_offline.CSS)
        self.assertIn("min-height:44px", mirror_offline.CSS)
        # hidden 必须压过 CONTRAST 那条 body:has(.bar) 规则，否则提示条一直浮在页面上
        self.assertIn(".tn-off[hidden]{display:none!important}", mirror_offline.CSS)

    def test_injected_in_nav_tabs(self):
        h = mirror_nav.tabs("/")
        self.assertIn(mirror_offline.HTML, h)
        self.assertIn("__tnOffline", h)
        self.assertIn(mirror_offline.CSS, mirror_nav.CSS)

    def test_injected_in_embed_js(self):
        h = mirror_embed.js()
        self.assertIn(mirror_offline.HTML, h)

    def test_injected_in_live_pages(self):
        out = mirror_live.inject(b"<html><body>x</body></html>", None, False).decode()
        self.assertIn(mirror_offline.HTML, out)
        self.assertIn(mirror_offline.CSS, out)

    def test_mk_reuses_markup(self):
        # mk 用页面上已有的 #tn-off，不再重复 append（否则会出现 2 条提示条）
        self.assertIn("getElementById('tn-off')", mirror_offline.JS)
        self.assertIn("if(!bar.isConnected)", mirror_offline.JS)

    def test_probe_route_exists(self):
        self.assertEqual(mirror_offline.PROBE, "/mirror/version")

    def test_node_behavior(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("没有 node")
        harness = NODE_HARNESS.replace("__SEG__", json.dumps(seg()))
        r = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(out["s1_grace_hidden"], "5 秒重启宽限期内不应闪断连条")
        self.assertTrue(out["s1_shown"], "超过 5 秒宽限期后应显示")
        self.assertTrue(out["s2_hidden"], "探通后应隐藏")
        self.assertTrue(out["s3_offline"], "offline 事件应显示")
        self.assertTrue(out["s4_4xx"], "4xx 不应计数")
        self.assertTrue(out["s5_5xx"], "3 次 5xx 应显示")
        self.assertTrue(out["s6_cross"], "跨域请求不应计数")
        self.assertTrue(out["s7_retry_hidden"], "重试成功后应隐藏")
        self.assertTrue(out["s8_abort"], "3 次 AbortError 不应显示（长轮询切换会 abort）")


if __name__ == "__main__":
    unittest.main()
