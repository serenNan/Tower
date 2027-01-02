"""Mac 外壳里少占内存：页面底层不单独成一整层，换页不留整窗截图；手机、浏览器照旧，进出语音页照样过渡。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import test_mirror_list_instant as L
from tests.test_mirror_nav_perf import ShellUnavailable, cached_shell

DRIVE = r"""
const {createRequire}=require("node:module"),D=JSON.parse(require("node:fs").readFileSync(process.argv[1],"utf8"));
const {chromium}=createRequire(D.pw+"/")("playwright");
let mark="";const seen=()=>'<script>'+mark+'addEventListener("pagereveal",e=>{window.turned=!!e.viewTransition})</script>';
const srv=require("node:http").createServer((q,r)=>{const p=new URL(q.url,"http://x").pathname,page=p==="/s"?D.home:p==="/voice"||p==="/docs"?"<!doctype html><title>x</title><style>@view-transition{navigation:auto}</style><body>"+D.nav:"";
  r.writeHead(page?200:404,{"content-type":"text/html; charset=utf-8"});r.end(page&&page.replace("<title>",seen()+"<title>"))});
srv.listen(0,"127.0.0.1",async()=>{const base="http://127.0.0.1:"+srv.address().port,b=await chromium.launch({executablePath:D.shell}),out={};
  for(const [name,mac,width] of [["mac",1,1280],["narrow",1,600],["web",0,1280]]){
    const page=await b.newPage({viewport:{width,height:800}});mark=mac?"document.documentElement.classList.add('mac-titlebar');":"";
    const go=async(from,to)=>{await page.goto(base+from,{waitUntil:"load"});await page.evaluate(u=>{setTimeout(()=>location.href=u,50)},to);await page.waitForURL(base+to);await page.waitForFunction(()=>window.turned!==undefined);return page.evaluate(()=>window.turned)};
    const o=out[name]={plain:await go("/docs","/s")};
    o.body=await page.evaluate(()=>{const r=document.body.getBoundingClientRect();scrollTo(0,99);return [getComputedStyle(document.body).position,r.left,r.top,r.right,r.bottom,scrollY]});
    o.toVoice=await go("/s","/voice");o.fromVoice=await go("/voice","/s");await page.close()}
  console.log(JSON.stringify(out));await b.close();srv.close()});
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestMacLayers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("TOWER_TEST_SKIP_HEAVY") == "1":
            raise unittest.SkipTest("TOWER_TEST_SKIP_HEAVY=1：跳过真浏览器")
        try:
            shell, playwright = cached_shell()
        except ShellUnavailable as exc:
            raise unittest.SkipTest(f"真浏览器不可用：{exc}")
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "d.json"
            fix = L.fixtures()
            data.write_text(json.dumps({"pw": playwright, "shell": shell, "home": fix["home"], "nav": fix["nav"]}))
            run = subprocess.run(["node", "-e", DRIVE, str(data)], capture_output=True, text=True, timeout=90)
        assert run.returncode == 0, run.stderr[-1500:]
        cls.got = json.loads(run.stdout)

    def test_mac_shell_keeps_no_page_snapshot(self):
        self.assertFalse(self.got["mac"]["plain"])
        self.assertTrue(self.got["web"]["plain"], "浏览器里照旧淡入")

    def test_ball_still_flies_to_and_from_voice(self):
        for name in ("mac", "web"):
            self.assertEqual((self.got[name]["toVoice"], self.got[name]["fromVoice"]), (True, True), name)

    def test_body_is_not_a_layer_of_its_own_on_mac(self):
        """换了定位，大小、位置一点不变，也滚不动。"""
        self.assertEqual(self.got["mac"]["body"], ["relative", 64, 0, 1280, 800, 0])
        self.assertEqual(self.got["web"]["body"], ["fixed", 64, 0, 1280, 800, 0])
        self.assertEqual(self.got["narrow"]["body"], ["fixed", 0, 0, 600, 800, 0])


if __name__ == "__main__":
    unittest.main()
