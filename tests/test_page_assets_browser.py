"""样式/脚本单独成文件后，真浏览器里：第一次照旧，之后不重下；缺一个文件能自己恢复、不丢字、不循环；固定深色时不闪浅色。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import mirror_server as srv
import tower_app.features.web.chat.mirror_sessions as sess
from tests import test_mirror_part_nonav as N
from tests.test_page_assets import missing
from tower_app.features.web.core import page_assets as pa
HITS = []
SCRIPT = srv.reload_ui.script


class Handler(srv.Handler):
    """只放行页面本身、外置文件和探测图标；别的接口一律 404，不碰本机真实数据。"""

    def log_message(self, *a):
        pass

    def route(self, path, tok):
        if path in ("/hits", "/restart", "/ping"):  # 测试用：读一下请求次数并清零 / 假装服务重启换了版本
            if path == "/restart":
                now = srv.reload_ui.VERSION = srv.reload_ui.VERSION + "1"
                srv.reload_ui.script = lambda version=now: SCRIPT(version)  # 响应头和页面里的版本号要一起换
            got = json.dumps(HITS)
            if path != "/ping":
                HITS.clear()
            return self.reply(200, got, "application/json")
        HITS.append("文件" if path.startswith("/_a/") else path)
        if not (path.startswith(("/_a/", "/s/")) and not path.endswith("/m") or path in ("/s", "/apple-touch-icon.png")):
            return self.reply(404, "not found", "text/plain; charset=utf-8")
        return super().route(path, tok)


DRIVE = r"""
const assert=require("node:assert/strict");const {createRequire}=require("node:module");
const D=JSON.parse(process.argv[1]);const {chromium}=createRequire(D.pw+"/")("playwright");
const T=D.base,sleep=t=>new Promise(r=>setTimeout(r,t));
const kinds={样式:u=>/\/_a\/\w+\.css$/.test(u),脚本:u=>u.pathname.endsWith(D.main)};
(async()=>{const browser=await chromium.launch({headless:true,executablePath:D.shell});
const cookie={name:"tn_have",value:D.all,url:T};
// stored：当作这台浏览器存过全部文件
const open=async({stored=true,...opt}={})=>{const ctx=await browser.newContext({viewport:{width:390,height:800},...opt}),page=await ctx.newPage();if(stored)await ctx.addCookies([cookie]);page.errs=[];page.docs=0;
  page.on("pageerror",e=>page.errs.push(String(e)));page.on("request",q=>{if(q.resourceType()==="document")page.docs++});return page};
const refs=p=>p.evaluate(()=>document.querySelectorAll('[src^="/_a/"],[href^="/_a/"]').length);
const works=async p=>{await p.waitForFunction(()=>window.tnAppearance&&document.querySelector("#sidelist a[data-pid]")&&!document.querySelector('[src^="/_a/"],[href^="/_a/"]'),null,{timeout:20000});
  await p.waitForLoadState("load");assert.equal(await p.evaluate(()=>getComputedStyle(document.querySelector("header.bar")).display),"flex")};
const sizes=p=>p.evaluate(()=>performance.getEntriesByType("resource").filter(e=>e.name.includes("/_a/")&&e.initiatorType!=="fetch").map(e=>e.transferSize));
const cases={
 async 第一次照旧之后不重下(){const p=await open({stored:false});await p.goto(T+"/s",{waitUntil:"load"});assert.equal(await refs(p),0,"第一次和以前一样整页给");
  await p.waitForFunction(n=>(document.cookie.match(/tn_have=([^;]*)/)||["",""])[1].split(".").length>=n,D.n,{timeout:25000});
  // 换一个会话、回列表都共用
  for(const path of ["/s/w1%3Ap1","/s"]){await p.goto(T+path,{waitUntil:"load"});assert.ok(await refs(p)>=D.n);const got=await sizes(p);assert.ok(got.length>=D.n&&got.every(x=>x===0),path+" 不该再下 "+got)}
  await p.goto(T+"/s/w1%3Ap1",{waitUntil:"load"});assert.equal(await p.evaluate(()=>document.getElementById("main").dataset.pid),"w1:p1");assert.deepEqual(p.errs,[]);
  assert.equal(p.docs,4,"不能自己刷新")},
 async 只有改过的那块重下(){const p=await open({stored:false});await p.context().addCookies([{...cookie,value:D.all.split(".").filter(x=>!D.main.startsWith(x)).join(".")}]);await p.goto(T+"/s",{waitUntil:"load"});
  assert.equal(await refs(p),D.n-1);assert.equal(await p.locator(`script[src$="${D.main}"]`).count(),0);assert.deepEqual(p.errs,[]);
  await p.waitForFunction(id=>document.cookie.includes(id),D.main.slice(0,8),{timeout:25000});const n=await p.evaluate(()=>/tn_have=([^;]*)/.exec(document.cookie)[1].split("."));assert.equal(new Set(n).size,n.length)},
 async 有张图一直下不完(){const p=await open({stored:false});await p.addInitScript(()=>document.addEventListener("DOMContentLoaded",()=>{const i=new Image();i.src="/stuck.png";document.body.append(i)}));await p.route("**/stuck.png",()=>{});
  await p.goto(T+"/s",{waitUntil:"domcontentloaded"});await p.waitForFunction(n=>((/tn_have=([^;]*)/.exec(document.cookie)||["",""])[1]).split(".").length>=n,D.n,{timeout:25000});assert.notEqual(await p.evaluate(()=>document.readyState),"complete")},
 async 别的图片取不到不算(){const p=await open();await p.goto(T+"/s",{waitUntil:"load"});await p.evaluate(()=>{for(const src of ["/i/x/_a/no.png","/_a/no.png"]){const i=new Image();i.src=src;document.body.append(i)}});
  await sleep(600);assert.equal(p.docs,1);assert.equal(await p.locator("#tn-half").count(),0);assert.ok(await p.evaluate(()=>document.cookie.includes("tn_have")))},
 async 缺样式(){await lost("样式")},async 缺脚本(){await lost("脚本")},
 async 服务在重启(){const p=await open();let tries=0;await p.route(kinds.脚本,r=>r.abort());await p.route("**/apple-touch-icon.png?t=*",r=>++tries<3?r.abort():r.continue());
  await p.goto(T+"/s");await works(p);assert.equal(tries,3);assert.equal(p.docs,2)},
 async 写着字(){const p=await open();let drop;await p.route(kinds.脚本,r=>{drop=()=>r.abort()});await p.goto(T+"/s/w1%3Ap1",{waitUntil:"commit"});
  await p.locator("#txt").fill("写了一半");while(!drop)await sleep(20);await drop();await p.waitForSelector("#tn-half");await sleep(400);
  assert.equal(p.docs,1,"写着字不能自动重开");assert.equal(await p.locator("#txt").inputValue(),"写了一半");assert.match(await p.locator("#tn-half").innerText(),/先复制/);
  await p.locator("#tn-half button").click();await works(p);assert.equal(p.docs,2)},
 async 一直失败(){const p=await open();await p.addInitScript(()=>Object.defineProperty(document,"cookie",{get:()=>"",set(){}}));await p.route(kinds.脚本,r=>r.abort());  // 记录清不掉
  await p.goto(T+"/s");await p.waitForFunction(()=>document.querySelector("#tn-half"),null,{timeout:20000});await sleep(2500);assert.equal(p.docs,2,"只自动重开一次");assert.equal(await p.locator("#tn-half").count(),1)},
 async 加载中途走开(){const p=await open();await p.route(kinds.脚本,()=>{});await p.goto(T+"/s",{waitUntil:"commit"});await p.waitForSelector("#sidelist a[data-pid]",{state:"attached"});await p.unroute(kinds.脚本);
  await p.evaluate(()=>{location.href="/s/w1%3Ap2"});await p.waitForURL("**/s/w1%3Ap2");await sleep(500);
  assert.equal(new URL(p.url()).pathname,"/s/w1%3Ap2");assert.equal(p.docs,2);assert.ok(await refs(p)>=D.n,"没坏就不该清记录")},
 async 固定深浅色(){for(const [mode,sys] of [["dark","light"],["light","dark"]]){const seen={};
  for(const stored of [false,true]){const p=await open({stored,colorScheme:sys});
   await p.addInitScript(m=>{localStorage.setItem("tn-appearance",m);window.frames_=[];const f=()=>{if(document.body)frames_.push(getComputedStyle(document.body).backgroundColor);if(frames_.length<60)requestAnimationFrame(f)};requestAnimationFrame(f)},mode);
   await p.route(kinds.样式,async r=>{await sleep(250);await r.continue()});await p.goto(T+"/s",{waitUntil:"load"});await p.waitForFunction(()=>frames_.length>=20);
   seen[stored]=[...new Set(await p.evaluate(()=>frames_))];assert.equal(await p.locator('link[href^="/_a/"]').count()>0,stored);await p.context().close()}
  assert.equal(seen[false].length,1);assert.deepEqual(seen[true],seen[false],mode+" 首帧颜色 "+JSON.stringify(seen))}}};
async function lost(kind){const p=await open();await p.route(kinds[kind],r=>r.abort());await p.goto(T+"/s");await works(p);
  assert.equal(p.docs,2,"只重开一次");await sleep(300);assert.equal(p.docs,2);assert.equal(await p.locator("#tn-half").count(),0)}
let bad=0;await Promise.all(Object.entries(cases).map(async([n,f])=>{try{await f();console.log("过 "+n)}catch(e){bad++;console.log("挂 "+n+": "+String(e&&e.message||e).slice(0,500))}}));
await browser.close();process.exitCode=bad?1:0})().catch(e=>{console.error(e);process.exitCode=1});
"""


WEBKIT = r"""
const assert=require("node:assert/strict"),{createRequire}=require("node:module");const D=JSON.parse(process.argv[1]);const {webkit}=createRequire(D.pw+"/")("playwright");
(async()=>{const c=await webkit.launchPersistentContext(D.dir,/* 要有磁盘缓存才和真机一样 */{executablePath:D.shell,viewport:{width:390,height:800}}),p=await c.newPage(),errs=[];p.on("pageerror",e=>/due to access control checks/.test(e)||errs.push(String(e)));  // 刷新时没跑完的请求被中断，WebKit 会这样报，不带引用的整页也一样
try{const hits=async()=>{const h=await (await c.request.get(D.base+"/hits")).json();return{页面:h.filter(x=>x==="/s").length,文件:h.filter(x=>x==="文件").length}};
 const refs=()=>p.evaluate(()=>document.querySelectorAll('[src^="/_a/"],[href^="/_a/"]').length),again=async f=>{await hits();const w=p.waitForEvent("load");await f();await w;await p.waitForTimeout(500)};
 await p.goto(D.base+"/s",{waitUntil:"load"});await p.waitForFunction(n=>((/tn_have=([^;]*)/.exec(document.cookie)||["",""])[1]).split(".").length>=n,D.n,{timeout:20000});
 await again(()=>p.goto(D.base+"/s?2"));assert.ok(await refs()>=D.n);assert.deepEqual(await hits(),{页面:1,文件:0},"存过的直接用");
 // 脚本刷新：给整页，不逐个重下
 await again(()=>p.evaluate(()=>{location.reload()}));assert.equal(await refs(),0);assert.deepEqual(await hits(),{页面:1,文件:0},"reload");
 // 服务重启后：前台弹更新浮窗不强行打断，点「立即更新」拿到新页面，存过的照用
 await again(()=>p.goto(D.base+"/s"));await p.waitForTimeout(6100);await p.evaluate(()=>{fetch("/restart").catch(()=>{})});
 await p.waitForSelector("#tn-upd .tn-upd-go",{timeout:5000});await again(()=>p.locator("#tn-upd .tn-upd-go").click());
 assert.ok(await refs()>=D.n);assert.deepEqual(await hits(),{页面:1,文件:0},"自动刷新");await p.waitForTimeout(800);assert.deepEqual(await hits(),{页面:0,文件:0},"只刷一次");
 // 另一个窗口刚打开过同一页：重开会拿到短缓存里的旧页，这时再补一次整页刷新，拿到新页面，不循环
 const q=await c.newPage();await p.bringToFront();await p.goto(D.base+"/todo-none").catch(()=>{});await p.goto(D.base+"/s",{waitUntil:"load"});await p.waitForTimeout(6100);await q.goto(D.base+"/s",{waitUntil:"load"});await q.close();await hits();   /* 取完就关：它自己也会跟着换新，会算进次数 */
 const ver=t=>/version="([^"]+)"/.exec(t)[1],mine=async()=>ver(await p.evaluate(()=>document.getElementById("mirror-autoreload").textContent).catch(()=>'version="0"')),before=await mine();
 let pages=0;const poll=async n=>{for(let i=0;i<n;i++){await p.evaluate(()=>{fetch("/ping").catch(()=>{})}).catch(()=>{});await p.waitForTimeout(500);pages+=(await hits()).页面}};  // 真页面本来就隔几秒有请求
 await p.evaluate(()=>{fetch("/restart").catch(()=>{})});await p.waitForSelector("#tn-upd .tn-upd-go",{timeout:5000});await p.locator("#tn-upd .tn-upd-go").click();await p.waitForTimeout(500);await poll(6);
 assert.equal(await mine(),before+"1","停在旧版本");assert.equal(pages,1,"换到新版就停");
 assert.deepEqual(errs,[]);console.log("WEBKIT OK")}finally{await c.close()}})().catch(e=>{console.error(e);process.exitCode=1});
"""


def webkit():
    """本机缓存里版本号最接近的一对 WebKit 和 Playwright（差太多接口对不上就不用）；没有返回 None，不下载。"""
    pairs = []
    for conf in Path.home().glob(".npm/_npx/*/node_modules/playwright-core/browsers.json"):
        want = next((int(b["revision"]) for b in json.loads(conf.read_text())["browsers"] if b["name"] == "webkit"), 0)
        for exe in Path.home().glob("Library/Caches/ms-playwright/webkit-*/pw_run.sh"):
            pairs.append((abs(want - int(exe.parent.name.split("-")[1])), str(exe), str(conf.parents[1] / "playwright")))
    best = min(pairs, default=None)
    return best[1:] if best and best[0] <= 50 else None


class TestPageAssetsBrowser(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_real_pages(self):
        if os.environ.get("TOWER_TEST_SKIP_HEAVY") == "1":
            self.skipTest("TOWER_TEST_SKIP_HEAVY=1：跳过真浏览器")
        from tests.test_mirror_nav_perf import ShellUnavailable, cached_shell

        try:
            shell, playwright = cached_shell()
        except ShellUnavailable as exc:
            self.skipTest(f"真浏览器不可用：{exc}")
        got = self.drive(DRIVE, shell, playwright)
        self.assertEqual(got.stdout.count("过 "), 11, got.stdout)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_webkit_never_downloads_stored_files_again(self):
        if os.environ.get("TOWER_TEST_SKIP_HEAVY") == "1":
            self.skipTest("TOWER_TEST_SKIP_HEAVY=1：跳过真浏览器")
        found = webkit()
        if not found:
            self.skipTest("本机没有缓存的 WebKit")
        self.assertIn("WEBKIT OK", self.drive(WEBKIT, *found).stdout)

    def drive(self, script, shell, playwright):
        """起真服务（会话数据是假的），把页面交给 node 里的浏览器去走。"""
        rows = [N._pane(f"w1:p{i}", f"线{i}") for i in range(1, 5)]
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {"TOWER_PAGE_ASSETS_DIR": tmp + "/a", "TOWER_PAGE_ASSETS": "1", "TOWER_MIRROR_KEY_FILE": tmp + "/key"}), \
             mock.patch.object(srv.reload_ui, "VERSION", srv.reload_ui.VERSION), \
             mock.patch.object(srv.reload_ui, "script", SCRIPT), \
             mock.patch.object(sess, "sessions", return_value=[("W1", rows)]), \
             mock.patch.object(sess, "transcript_path", return_value=None), \
             mock.patch.object(sess.mirror_wait, "token", return_value="t1"), \
             mock.patch.object(sess.mirror_wait, "statuses", return_value={}):
            Path(tmp, "key").write_text("k" * 32)
            pa.reset()
            self.addCleanup(pa.reset)
            server = srv.Server(("127.0.0.1", 0), Handler)
            base = f"127.0.0.1:{server.server_address[1]}"
            server.hosts = {base}
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                files = missing(urllib.request.urlopen(f"http://{base}/s", timeout=20).read().decode())
                data = {"base": "http://" + base, "shell": shell, "pw": playwright, "dir": tmp + "/profile", "n": len(files), "all": ".".join(u[4:12] for u in files),
                        "main": max(Path(tmp, "a").glob("*.js"), key=lambda f: f.stat().st_size).name}
                got = subprocess.run(["node", "-e", script, json.dumps(data)], capture_output=True, text=True, timeout=240)
            finally:
                server.shutdown()
                server.server_close()
        self.assertEqual(got.returncode, 0, (got.stdout + got.stderr)[-3000:])
        return got


if __name__ == "__main__":
    unittest.main()
