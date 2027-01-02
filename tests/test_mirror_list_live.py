"""停在会话列表页（没选会话）时列表自己更新：以前轮询只在打开会话后才跑，手机上看到的一直是刚打开那一刻的状态。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_list_instant as instant
from tower_app.features.web.core import mirror_route_table, mirror_routes_get, mirror_wait

sess = instant.sess


class SideFeedTest(unittest.TestCase):
    def feed(self, groups, statuses="a"):
        with mock.patch.object(sess, "sessions", return_value=groups), mock.patch.object(sess, "transcript_path", return_value=None), \
             mock.patch.object(mirror_wait, "statuses", return_value=statuses), mock.patch.object(sess.time, "time", return_value=90.0):
            return sess.side_feed()

    def test_token_follows_status_and_rows_are_rendered(self):
        rows = instant.panes()[:2]
        one, same, other = self.feed([("W1", rows)]), self.feed([("W1", rows)]), self.feed([("W1", rows)], "b")
        self.assertRegex(one["tok"], r"^[0-9a-f]{16}$")  # 长轮询只认 16 位十六进制
        self.assertEqual(one, same)
        self.assertNotEqual(one["tok"], other["tok"])
        self.assertIn('data-pid="w1:p1"', one["side"])

    def test_herdr_down_keeps_the_last_list(self):
        self.assertIsNone(self.feed(None))
        self.assertEqual(self.route(None), 503)

    def test_route_waits_then_answers(self):
        self.assertEqual(mirror_route_table.GET_EXACT["/side/m"], "_g_side")
        self.assertEqual(self.route({"tok": "0" * 16, "side": ""}), 200)

    def route(self, data):
        page = mock.Mock(path="/side/m?wait=20&since=" + "0" * 16)
        with mock.patch.object(mirror_routes_get.wait, "hold") as hold, mock.patch.object(mirror_routes_get.sess, "side_feed", return_value=data):
            next(c for c in vars(mirror_routes_get).values() if hasattr(c, "_g_side"))._g_side(page, "/side/m", "t")
        self.assertEqual(hold.call_args[0][:3], ("side", "0" * 16, 20))
        return page.reply.call_args[0][0]


DRIVE = r"""
const assert=require("node:assert/strict");const {createRequire}=require("node:module");const fs=require("node:fs");const D=JSON.parse(fs.readFileSync(process.argv[1],"utf8"));
const {chromium}=createRequire(D.pw+"/")("playwright");let ver=1,asked=[],waiting=[],full=false;  // full：开的页面多，没挂住就立刻回来
const push=()=>{ver++;waiting.splice(0).forEach(f=>f())};
const srv=require("node:http").createServer((q,r)=>{const u=new URL(q.url,"http://x"),json=o=>{r.writeHead(200,{"content-type":"application/json"});r.end(JSON.stringify(o))};
  if(u.pathname==="/s"){r.writeHead(200,{"content-type":"text/html; charset=utf-8"});return r.end(D.home)}
  if(u.pathname==="/side/m"){asked.push(u.search);const tok=()=>String(ver).padStart(16,"0"),go=()=>json({tok:tok(),side:D.side.replace("线1",ver===1?"线1":"改名"+ver)+'<details class="stale" data-hub="work"><summary>2 个旧会话</summary><p>旧的在这</p></details>'});
    return !full&&u.searchParams.get("since")===tok()?waiting.push(go):go()}
  if(/part=main/.test(u.search))return json(D.parts[decodeURIComponent(u.pathname.slice(3))]);
  if(u.pathname==="/observer/m")return json([]);
  if(/^\/s\/.+\/m$/.test(u.pathname))return u.search.includes("wait=")?0:json(D.parts["w1:p1"]);
  r.writeHead(404);r.end()});
(async()=>{await new Promise(ok=>srv.listen(0,"127.0.0.1",ok));const browser=await chromium.launch({headless:true,executablePath:D.shell});
try{const page=await (await browser.newContext({viewport:{width:390,height:800}})).newPage(),errs=[];page.on("pageerror",e=>errs.push(String(e)));
  const text=()=>page.locator("#sidelist").innerText(),has=n=>page.waitForFunction(n=>document.getElementById("sidelist").innerText.includes(n),n,{timeout:4000});
  await page.goto("http://127.0.0.1:"+srv.address().port+"/s");await page.waitForSelector("#sidelist a[data-pid]");
  while(!waiting.length)await page.waitForTimeout(50);assert.equal(asked[0],"","首次立即取");assert.equal(asked.at(-1),"?wait=20&since=0000000000000001","之后挂着等");
  await page.waitForTimeout(300);const n=asked.length;await page.waitForTimeout(700);assert.equal(asked.length,n,"没变化时不反复请求");
  push();await has("改名2");
  // 展开着的「旧会话」换列表后还开着
  await page.locator("details.stale summary").click();push();await has("改名3");await page.waitForTimeout(100);
  assert.ok(await page.locator("details.stale p").isVisible(),"旧会话被收起了");
  // 手指按着某一行时不换掉它，不然这一下就点空了；按着期间又变了一次，松手后直接是最新的，扣着的那份不再拿出来
  const row=()=>page.locator('#sidelist a[data-pid="w1:p3"]'),b=await row().boundingBox();await page.mouse.move(b.x+60,b.y+10);
  await page.evaluate(()=>{window.__row=document.querySelector('#sidelist a[data-pid="w1:p3"]');__row.addEventListener("click",e=>{e.preventDefault();e.stopImmediatePropagation();window.__hit=1},true);
    window.__seen=[];const l=document.getElementById("sidelist");new MutationObserver(()=>{const m=/改名\d+/.exec(l.innerText);if(m)__seen.push(m[0])}).observe(l,{childList:true,subtree:true})});
  await page.mouse.down();push();await page.waitForTimeout(500);assert.ok((await text()).includes("改名3"),"按着的时候列表没动");ver++;
  await page.mouse.up();assert.equal(await page.evaluate(()=>window.__hit),1,"点到的还是原来那一行");await has("改名5");
  assert.ok(!(await page.evaluate(()=>window.__seen)).includes("改名4"),"旧的那份又冒出来了");
  // 左滑露着「置顶」时也不换，点别处收起后补上
  const touch=(type,id,dx)=>page.evaluate(([type,id,dx])=>{const el=document.querySelector(`#sidelist a[data-pid="${id}"]`),r=el.getBoundingClientRect(),t=new Touch({identifier:1,target:el,clientX:r.left+200+dx,clientY:r.top+10});
    el.dispatchEvent(new TouchEvent(type,{bubbles:true,cancelable:true,touches:type==="touchend"?[]:[t],changedTouches:[t]}))},[type,id,dx]);
  await touch("touchstart","w1:p4",0);await touch("touchmove","w1:p4",-60);await touch("touchend","w1:p4",-60);assert.equal(await page.locator("#sidelist .pact").count(),1);
  push();await page.waitForTimeout(500);assert.equal(await page.locator("#sidelist .pact").count(),1,"左滑出来的按钮被换掉了");
  await touch("touchstart","w1:p5",0);await touch("touchend","w1:p5",0);await has("改名6");
  // 左滑着的那行已经不在页面里了（列表被别处换掉），不能一直等它
  await touch("touchstart","w1:p4",0);await touch("touchmove","w1:p4",-60);await touch("touchend","w1:p4",-60);await page.evaluate(()=>document.querySelector("#sidelist .pact").remove());push();await has("改名7");
  // 进会话后不再单独取左栏，回到列表接着更新
  await touch("touchstart","w1:p1",0);await touch("touchend","w1:p1",0);await page.locator('#sidelist a[data-pid="w1:p1"]').click({noWaitAfter:true});await page.waitForFunction(()=>document.getElementById("main").dataset.pid==="w1:p1");
  asked.length=0;push();await page.waitForTimeout(600);assert.deepEqual(asked,[],"会话页不另取");
  await page.locator("header.bar a.bk").click();await page.waitForFunction(()=>document.body.classList.contains("home"));await has("改名8");
  // 没挂住就回来的（同时开着很多页）隔几秒再问；看不到列表的页面不问
  while(!waiting.length)await page.waitForTimeout(50);full=true;waiting.splice(0).forEach(f=>f());await page.waitForTimeout(400);asked.length=0;await page.waitForTimeout(2000);assert.ok(asked.length<=1,"请求太密 "+asked.length);
  asked.length=0;await page.evaluate(()=>{document.body.classList.remove("home");dispatchEvent(new Event("online"))});await page.waitForTimeout(500);assert.deepEqual(asked,[],"没有列表的页面不该取");
  assert.deepEqual(errs,[]);console.log("LIST LIVE OK")}
finally{await browser.close();srv.close();srv.closeAllConnections()}})().catch(e=>{console.error(e);process.exitCode=1});
"""


class ListLiveBrowserTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_list_page_keeps_up_without_an_open_session(self):
        if os.environ.get("TOWER_TEST_SKIP_HEAVY") == "1":
            self.skipTest("TOWER_TEST_SKIP_HEAVY=1：跳过真浏览器")
        from tests.test_mirror_nav_perf import ShellUnavailable, cached_shell

        try:
            shell, playwright = cached_shell()
        except ShellUnavailable as exc:
            self.skipTest(f"真浏览器不可用：{exc}")
        data = instant.fixtures()
        with mock.patch.object(sess, "sessions", return_value=[("W1", instant.panes())]), mock.patch.object(sess, "transcript_path", return_value=None), \
             mock.patch.object(mirror_wait, "statuses", return_value="a"):
            data["side"] = sess.side_feed()["side"]
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "data.json"
            f.write_text(json.dumps({**data, "pw": playwright, "shell": shell}), encoding="utf-8")
            got = subprocess.run(["node", "-e", DRIVE, str(f)], capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 0, (got.stderr or got.stdout)[:1500])
        self.assertIn("LIST LIVE OK", got.stdout)


if __name__ == "__main__":
    unittest.main()
