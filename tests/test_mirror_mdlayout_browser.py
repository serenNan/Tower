"""讲解页版式：真服务 + 真浏览器。阅读页点选能存下、会话页左侧阅读区点选进待发列表、单独打开点不动；点说明亮对应的框；手机不溢出、按钮够高；改动对比能标在版式里。"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_mirror_nav import Pages
from tests.test_mirror_mdlayout import HEAD, PINS, ROW, TIME, VS
from tower_plugins.docs import mirror_annot_store as annots, mirror_ver_store as store

ROOT = Path(__file__).resolve().parents[1]
NAME = "#D 样例 · 方案.md"
DOC = HEAD + VS + "\n" + PINS.replace("2. 没框的一条", "2. 第二处：在这。{50,50,20,20}") + "\n" + TIME + "\n" + ROW
DRIVER = r"""
import { resolveShell, loadPlaywright } from '__SHELL__';
const [base,name]=JSON.parse(process.argv[2]),b=await loadPlaywright().chromium.launch({executablePath:resolveShell().shell}),R={},errors=[],E=encodeURIComponent,F=base+'/f/tower/'+E(name);
const open=async(u,w=1200)=>{const c=await b.newContext({viewport:{width:w,height:800}});await c.addInitScript(()=>Object.defineProperty(navigator,'webdriver',{get:()=>false}));const p=await c.newPage();p.setDefaultTimeout(8000);p.on('pageerror',e=>errors.push(e.message));if(u)await p.goto(u);return p};
const jobs={
 async read(){const p=await open(base+'/docs/r?doc='+E('tower/'+name)),f=p.frameLocator('iframe');await f.locator('.dc-o').first().waitFor();await f.locator('.dc-card[data-hyd]').first().waitFor();
  const q=await f.locator('.dc-q').count();await Promise.all([p.waitForResponse(r=>r.url().endsWith('/annot')&&r.request().method()==='POST'&&r.ok()),f.locator('.dc-o').nth(1).click()]);
  await p.mouse.move(2,2);R.read={q,on:await f.locator('.dc-o.on').allTextContents(),copy:await f.locator('.ask .cpb').count(),same:await f.locator('.decide').evaluate(d=>getComputedStyle(d.querySelector('.dc-o.on')).backgroundColor!==getComputedStyle(d.querySelector('.dc-o:not(.on)')).backgroundColor)}},
 async chat(){const p=await open();await p.route('**/stub',r=>r.fulfill({contentType:'text/html',body:'<script>window.Q=[];window.tnComposer={can:()=>true,addQuote:(...a)=>(Q.push(a),true)}</script><iframe style="width:900px;height:700px" src="'+F+'?embed=1"></iframe>'}));await p.goto(base+'/stub');
  const f=p.frameLocator('iframe');await f.locator('.ao').first().dblclick();await f.locator('.ao').nth(1).click();R.chat={q:await p.evaluate(()=>Q),on:await f.locator('.ao.on').allTextContents()}},
 async alone(){const p=await open(F);R.alone={off:await p.locator('.ao:disabled').count(),pin:[]};const on=()=>p.locator('.ly-pin.on').evaluateAll(x=>x.map(e=>e.dataset.n).join());
  R.alone.pin.push(await on());await p.locator('.ly-notes li').nth(1).click();R.alone.pin.push(await on());await p.locator('.ly-notes li').first().focus();await p.keyboard.press('Enter');R.alone.pin.push(await on())},
 async phone(){const p=await open(F+'?embed=1',375);R.phone=await p.evaluate(()=>({over:document.documentElement.scrollWidth-innerWidth,btn:Math.min(...[...document.querySelectorAll('.ao')].map(x=>x.offsetHeight)),stack:document.querySelectorAll('.ly-side')[1].offsetTop>document.querySelectorAll('.ly-side')[0].offsetTop+20}))},
 async diff(){const p=await open(F);await p.locator('.dv-bar').waitFor();R.diff=await p.evaluate(()=>({ins:[...document.querySelectorAll('ins.dv')].map(x=>[x.textContent,(x.closest('.ly-side,.ly-bar,.ly-notes')||{}).className]),del:[...document.querySelectorAll('del.dv')].map(x=>x.textContent)}))}};
const done=await Promise.allSettled(Object.values(jobs).map(j=>j()));done.forEach((d,i)=>{if(d.status==='rejected')errors.push(Object.keys(jobs)[i]+': '+d.reason)});
await b.close();console.log(JSON.stringify({R,errors}));
"""


class InBrowser(Pages):
    def test_everything(self):
        p = mock.patch.dict(os.environ, {"TOWER_ANNOT_DIR": str(self.tmp / "annot"), "TOWER_DOCS_VERSIONS": str(self.tmp / "vers")})
        p.start()
        self.addCleanup(p.stop)
        f = self.h / NAME
        f.write_text(DOC.replace("等都停了再亮", "停了就亮").replace("先等 60 秒", "先等 30 秒"), encoding="utf-8")
        store.record(f, 1000)
        store.see(f, 1, 1000)
        f.write_text(DOC, encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "drive.mjs"
            js.write_text(DRIVER.replace("__SHELL__", (ROOT / "tests/tools/playwright_shell.mjs").as_uri()), encoding="utf-8")
            r = subprocess.run(["node", str(js), json.dumps(["http://" + self.host, NAME])], capture_output=True, text=True, timeout=90)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        out = json.loads(r.stdout)
        self.assertEqual(out["errors"], [])
        r = out["R"]
        with self.subTest("阅读页点选存成草稿，问题不重复显示"):
            self.assertEqual(r["read"], {"q": 0, "on": ["先不合"], "copy": 0, "same": True})
            self.assertEqual([(x["kind"], x["text"], x["pick"], x["state"]) for x in annots.load(NAME)], [("decide", "合并", "先不合", "draft")])
        with self.subTest("会话页进待发列表，改选说明以哪条为准"):
            self.assertEqual([q[:2] for q in r["chat"]["q"]], [["合并", "选：合（建议）"], ["合并", "改选：先不合（以这条为准）"]])
            self.assertEqual(r["chat"]["on"], ["先不合"])
        with self.subTest("单独打开只看不点；点说明、按回车亮对应的框"):
            self.assertEqual(r["alone"], {"off": 2, "pin": ["1", "2", "1"]})
        with self.subTest("手机"):
            self.assertLessEqual(r["phone"]["over"], 0)
            self.assertGreaterEqual(r["phone"]["btn"], 40)
            self.assertTrue(r["phone"]["stack"])
        with self.subTest("改动标在版式里"):
            self.assertIn(["60", "ly-bar"], r["diff"]["ins"])
            self.assertIn("30", r["diff"]["del"])
            self.assertTrue(any(c == "ly-side" for _, c in r["diff"]["ins"]), r["diff"])


if __name__ == "__main__":
    unittest.main()
