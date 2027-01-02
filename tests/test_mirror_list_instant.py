"""手机上回会话列表、从列表进会话：看板再慢也先出画面，不重下整页；后台预取不算「看过」。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as sess
from tests import test_mirror_part_nonav as N
from tower_app.features.web.core import mirror_nav


def panes():
    return [dict(N._pane(f"w1:p{i}", f"线{i}"), status="在跑", color="run", mt=100.0 + i, message_mt=100.0 + i) for i in range(12)]


class TestPeek(unittest.TestCase):
    """后台预取带 X-Part-Warm：不能把没打开过的会话记成已看，否则未读点会自己消失。"""

    def marks(self, **kw):
        pane = dict(N._pane(), mt=100.0)
        with mock.patch.object(sess, "sessions", return_value=[("W1", [pane])]), \
             mock.patch.object(sess, "transcript_path", return_value=None), \
             mock.patch.object(sess, "_chat", return_value=""), \
             mock.patch.object(sess.mirror_wait, "token", return_value="t1"), \
             mock.patch.object(sess.mirror_wait, "statuses", return_value={}), \
             mock.patch.object(sess.session_seen, "mark") as mark:
            sess.feed(pane["id"], part="tok", nonav=True, **kw)
        return mark.call_count

    def test_open_marks_seen_but_prefetch_does_not(self):
        self.assertEqual(self.marks(), 1)
        self.assertEqual(self.marks(peek=True), 0)

    def test_open_stopped_session_marks_voice_read_but_running_or_peek_does_not(self):
        for status, peek, want in (("等你", False, 1), ("停着", False, 1), ("在跑", False, 0), ("等你", True, 0)):
            pane = dict(N._pane(), mt=100.0, status=status)
            with mock.patch.object(sess, "sessions", return_value=[("W1", [pane])]), \
                 mock.patch.object(sess, "transcript_path", return_value=None), \
                 mock.patch.object(sess, "_chat", return_value=""), \
                 mock.patch.object(sess.mirror_wait, "token", return_value="t1"), \
                 mock.patch.object(sess.mirror_wait, "statuses", return_value={}), \
                 mock.patch.object(sess.session_seen, "mark"), \
                 mock.patch("tower_plugins.voice.talk.voice_follow.read") as read:
                sess.feed(pane["id"], part="tok", nonav=True, peek=peek)
            self.assertEqual(read.call_count, want, (status, peek))


def fixtures():
    """真实页面：列表整页、一个会话的整页、每个会话的切换首包。"""
    rows = panes()
    with mock.patch.object(sess, "sessions", return_value=[("W1", rows)]), \
         mock.patch.object(sess, "transcript_path", return_value=None), \
         mock.patch.object(sess.mirror_wait, "token", return_value="t1"), \
         mock.patch.object(sess.mirror_wait, "statuses", return_value={}):
        return {"nav": mirror_nav.head("/s", "/s"), "home": sess.page(None, "tk"), "one": sess.page("w1:p1", "tk"),
                "parts": {p["id"]: sess.feed(p["id"], part="tok", nonav=True) for p in rows}}


DRIVE = r"""
const assert=require("node:assert/strict");const {createRequire}=require("node:module");
const fs=require("node:fs");const D=JSON.parse(fs.readFileSync(process.argv[1],"utf8"));
const {chromium}=createRequire(D.pw+"/")("playwright");
let hold=false,mode="",warm=[],gate=null;  // 看板卡住时是一直不回，所以下面等几秒都能证明「没等看板」，不拿 1 秒卡电脑快慢
  // hold：看板卡住一直不回；gate：先扣住回应，等它放行；mode：断网 / 已关
// 真的小服务来回答，转址才和线上一样由浏览器自己跟过去
const srv=require("node:http").createServer((q,r)=>{const u=new URL(q.url,"http://x"),m=/^\/s\/([^/]+)$/.exec(u.pathname),part=/part=main/.test(u.search);
  const send=(code,type,body,extra)=>{r.writeHead(code,{"content-type":type+"; charset=utf-8",...extra});r.end(body)},json=o=>send(200,"application/json",JSON.stringify(o));
  if(u.pathname==="/s")return send(200,"text/html",D.home);
  if(m&&mode==="已关")return setTimeout(()=>send(302,"text/plain","",{location:"/s"}),part?400:0);
  if(m&&part){const id=decodeURIComponent(m[1]);if(q.headers["x-part-warm"]==="1")warm.push(id);return json({...D.parts[id],nav:q.headers["x-part-nonav"]==="1"?"":D.nav})}
  if(m)return send(200,"text/html",D.one);
  if(u.pathname==="/observer/m")return json([]);
  if(/\/m$/.test(u.pathname))return u.search.includes("wait=")?0:json(D.parts["w1:p1"]);
  send(404,"text/plain","")});
const look=p=>p.evaluate(()=>{const q=s=>document.querySelector(s),v=e=>!!e&&getComputedStyle(e).display!=="none"&&e.getClientRects().length>0;
  return {home:document.body.classList.contains("home"),pad:document.body.classList.contains("tn-pad"),back:v(q("header.bar a.bk")),tabs:v(q("header.bar nav.tn")),
  sec:q("header.bar nav.tn").classList.contains("sec"),cur:(q("header.bar nav.tn a[aria-current]")||{getAttribute(){}}).getAttribute("href"),bks:document.querySelectorAll("header.bar a.bk").length,
  navs:document.querySelectorAll("header.bar nav.tn").length,pid:document.getElementById("main").dataset.pid,main:document.getElementById("main").innerText.trim().slice(0,20),
  sw:document.getElementById("sw").innerText.trim(),list:v(q("#sidelist a[data-pid]")),sel:document.querySelectorAll("#sidelist a.sel").length,path:location.pathname}});
(async()=>{await new Promise(ok=>srv.listen(0,"127.0.0.1",ok));const T="http://127.0.0.1:"+srv.address().port;const browser=await chromium.launch({headless:true,executablePath:D.shell});
try{for(const width of [390,1200]){
  const phone=width<900,ctx=await browser.newContext({viewport:{width,height:800}}),page=await ctx.newPage(),errs=[],hits=[];hold=false;mode="";warm=[];
  page.on("pageerror",e=>errs.push(String(e)));
  await ctx.route("**/*",r=>{const q=r.request(),u=new URL(q.url()),doc=q.resourceType()==="document",sw=!doc&&/^\/s(\/[^/]+)?$/.test(u.pathname);
    if(q.headers()["x-part-warm"]==="1")return r.continue().catch(()=>{});  // 后台预取第 5 秒自己启动，跟正在测的点按无关：不计数、不跟着卡
    if(doc||sw)hits.push((doc?"整页 ":"")+u.pathname+u.search);
    if(sw&&gate)return gate.then(()=>r.continue()).catch(()=>{});if(sw&&hold)return;if(sw&&mode==="断网")return r.abort();return r.continue().catch(()=>{})});
  await page.goto(T+"/s");await page.waitForSelector("#sidelist a[data-pid]",{state:"attached"});
  const home=await look(page);assert.ok(home.home&&home.pad&&home.tabs&&home.list&&!home.back,JSON.stringify(home));
  const row=id=>page.locator(`#sidelist a[data-pid="${id}"]`).first();
  // 从列表进会话（没取过的要等看板），再返回：看板卡死也马上回到列表，而且没有再下整页
  await row("w1:p1").click();await page.waitForFunction(()=>document.getElementById("main").dataset.pid==="w1:p1");
  let s=await look(page);assert.ok(!s.home&&!s.pad&&s.sec&&s.bks===1&&s.navs===1&&s.back===phone,"进会话后的顶栏 "+JSON.stringify(s));
  hold=true;hits.length=0;
  const back=async()=>{if(phone)await page.locator("header.bar a.bk").click();else await page.goBack();await page.waitForFunction(()=>document.body.classList.contains("home"),null,{timeout:8000})};
  await back();s=await look(page);
  assert.deepEqual({...s,path:"/s"},home,width+" 返回后应和刚打开的列表页一样");assert.deepEqual(hits,[],"返回列表不该再请求页面");
  // 再点刚看过的会话：看板还卡着，先显示上次的内容
  await row("w1:p1").click();await page.waitForFunction(()=>document.getElementById("main").dataset.pid==="w1:p1",null,{timeout:8000});
  s=await look(page);assert.ok(!s.home&&s.sec&&s.bks===1&&s.back===phone&&s.path==="/s/w1%3Ap1",JSON.stringify(s));
  // 手机侧滑 / 浏览器后退前进也一样
  await page.goBack();await page.waitForFunction(()=>document.body.classList.contains("home"),null,{timeout:8000});
  await page.goForward();await page.waitForFunction(()=>document.getElementById("main").dataset.pid==="w1:p1",null,{timeout:8000});
  await page.goBack();await page.waitForFunction(()=>document.body.classList.contains("home"),null,{timeout:8000});
  assert.deepEqual({...(await look(page)),path:"/s"},home);
  hold=false;
  // 停在列表页时后台取好前 8 条，都标明是预取
  // 重新打开再量：预取只在打开满 5 秒时启动一次，电脑慢的话前面几步早就过了那个点
  assert.ok(!hits.some(x=>x.startsWith("整页")),"中途整页重载 "+hits);await page.goto(T+"/s");warm.length=0;hits.length=0;await page.waitForFunction(()=>performance.now()>5200);
  for(let i=0;i<60&&warm.length<5;i++)await page.waitForTimeout(1000);
  for(let n=-1;n!==warm.length;){n=warm.length;await page.waitForTimeout(5000)}
  assert.ok(warm.length>=5&&new Set([...warm,"w1:p1","w1:p2"]).size<=10,width+" 预取了 "+warm);assert.equal(new Set(warm).size,warm.length,"同一条不重复取");
  hold=true;const id=warm.find(x=>x!=="w1:p1"&&x!=="w1:p2");await row(id).click();
  await page.waitForFunction(id=>document.getElementById("main").dataset.pid===id,id,{timeout:8000});
  // 看过的会话后来断网：旧内容留着；已经关掉：不挂着旧内容，回到列表
  await page.goBack();await page.waitForFunction(()=>document.body.classList.contains("home"));
  hold=false;mode="断网";await row("w1:p1").click();await page.waitForFunction(()=>document.getElementById("main").dataset.pid==="w1:p1"&&!document.getElementById("main").classList.contains("busy"));
  assert.equal((await look(page)).path,"/s/w1%3Ap1");await back();
  assert.deepEqual(errs,[]);assert.ok(!hits.some(x=>x.startsWith("整页")),"中途整页重载 "+hits);
  // 已关但正写着字：不踢走，字还在
  let pass;gate=new Promise(k=>pass=k);mode="已关";await row("w1:p1").click();await page.waitForFunction(()=>document.getElementById("main").dataset.pid==="w1:p1");await page.locator("#txt").fill("写了一半");gate=null;pass();
  await page.waitForFunction(()=>!document.getElementById("main").classList.contains("busy"));await page.waitForTimeout(200);
  assert.equal((await look(page)).path,"/s/w1%3Ap1");assert.equal(await page.locator("#txt").inputValue(),"写了一半");await page.locator("#txt").fill("");await back();
  await row("w1:p1").click();await page.waitForURL("**/s");await page.waitForFunction(()=>document.body.classList.contains("home"));
  // 直接打开某个会话（通知、收藏进来）再返回：同样不重下
  mode="";await page.goto(T+"/s/w1%3Ap1");hits.length=0;hold=true;
  await page.evaluate(()=>document.querySelector('header.bar a[href="/s"]').click());await page.waitForFunction(()=>document.body.classList.contains("home"),null,{timeout:8000});
  assert.deepEqual({...(await look(page)),path:"/s"},home,"直接进会话再返回");assert.deepEqual(hits,[]);assert.deepEqual(errs,[]);
  await ctx.close()}
  console.log("LIST INSTANT OK")}
finally{await browser.close();srv.close();srv.closeAllConnections()}})().catch(e=>{console.error(e);process.exitCode=1});
"""


class TestListInstantBrowser(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_list_and_session_paint_without_board(self):
        if os.environ.get("TOWER_TEST_SKIP_HEAVY") == "1":
            self.skipTest("TOWER_TEST_SKIP_HEAVY=1：跳过真浏览器")
        from tests.test_mirror_nav_perf import ShellUnavailable, cached_shell

        try:
            shell, playwright = cached_shell()
        except ShellUnavailable as exc:
            self.skipTest(f"真浏览器不可用：{exc}")
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data.json"
            data.write_text(json.dumps({**fixtures(), "pw": playwright, "shell": shell}), encoding="utf-8")
            got = subprocess.run(["node", "-e", DRIVE, str(data)], capture_output=True, text=True, timeout=240)
        self.assertEqual(got.returncode, 0, (got.stderr or got.stdout)[:1500])
        self.assertIn("LIST INSTANT OK", got.stdout)


if __name__ == "__main__":
    unittest.main()
