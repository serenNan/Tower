"""讲解页改动对比：真服务 + 真浏览器。标得对、收得回、只看改动、改回原话进对的地方、翻旧版能回来、不影响批注目录和复制。"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_mirror_nav import Pages
from tower_plugins.docs import mirror_ver_store as store

ROOT = Path(__file__).resolve().parents[1]
NAME, HTML, ONCE = "#9 报名页 · 方案.md", "#8 网页版.html", "#7 只有一版.md"
V1 = """<!-- 讲解页 -->
# 活动报名页改版方案

一句话：把报名页改短，手机上**三步**填完。

## 为什么改

现在要填的格子太多，手机上要滑四屏。

- 最多人停在选场次那一步。
- 填到一半退出去，再进来要从头填。

## 怎么改

- 场次按日期分组，加一个搜索框。
- 报名成功后发一条短信。

```
第一行命令
第二行命令
```

## 工期

| 事项 | 几天 |
|-|-|
| 手机页面 | 3 |
| 电脑页面 | 不做 |
| 测试上线 | 1 |

## 上线安排

先给一个小活动试两天。
"""
V2 = (V1.replace("**三步**", "**两步**").replace("- 报名成功后发一条短信。\n", "").replace("第二行命令", "第二行改过的命令").replace("| 手机页面 | 3 |", "| 手机页面 | 2 |")
      .replace("| 测试上线 | 1 |\n", "| 测试上线 | 1 |\n| 写说明 | 1 |\n| 培训客服 | 2 |\n").replace("## 上线安排", "这一段整段都是新加的。\n\n## 上线步骤"))
TRICK = "#6 难标的.md"
T1 = """<!-- 讲解页 -->
# 难标的

## 甲节

两节都有的同一句话。

- 先做 **手机** 页
  - 旧的子项说明
  - 不动的子项

看 [说明](/a) 这里。

![](/a.png)

<svg width="40" height="20"><text>旧</text></svg>

| 事项 | 几天 | 费用 |
|-|-|-|
| 页面 | 3 | 六千 |
| 上线 | 1 | 一千 |

## 乙节

两节都有的同一句旧话。
"""
T2 = (T1.replace("旧的子项说明", "新的子项说明").replace("(/a)", "(/b)").replace("/a.png", "/b.png").replace("<text>旧", "<text>新").replace("同一句旧话", "同一句话")
      .replace(" 费用 |", "").replace("|-|-|-|", "|-|-|").replace(" 六千 |", "").replace(" 一千 |", ""))
PICS = "#4 图.html"
P1 = "<!doctype html><body><svg width=30 height=20><rect width=9 height=9 /></svg><p>第一段话在这里</p><p><img src=a.png></p><p>第二段话在这里</p><p><img src=gone.png></p><p>第三段话在这里</p></body>"
P2 = P1.replace("width=9", "width=8").replace("a.png", "b.png").replace("<p><img src=gone.png></p>", "").replace("第三段话在这里</p>", "第三段话在这里</p><p><img src=new.png></p>")
NAV = "#5 带导航.html"
N1 = "<!doctype html><html><head><style>body{margin:0}nav{position:sticky;top:0;height:50px;background:#eee}#f{position:fixed;top:10px;right:0}#mask{position:fixed;inset:0;display:none}#side{position:fixed;top:0;left:0;height:100vh;width:90px}</style></head><body><nav>导航</nav><b id=f>钮</b><div id=mask></div><div id=side>侧栏</div><p>旧字</p><div style='height:3000px'></div><script>var x=1</script></body></html>"
N2 = N1.replace("旧字", "新字")
H1 = "<!doctype html><html><head><style>.c{display:flex}</style></head><body><div class='c'><div>左边 <b>三</b> 天</div><div>右边不变</div></div><p id=js></p><p>要删的这段话</p><section><p>尾巴</p></section><script>document.getElementById('js').textContent='脚本写的 '+Date.now()</script></body></html>"
H2 = H1.replace("<b>三</b>", "<b>五</b>").replace("<p>要删的这段话</p>", "")
DRIVER = r"""
import { resolveShell, loadPlaywright } from '__SHELL__';
import fs from 'node:fs';
const [base,dir,name,html,once,trick,nav,pics]=JSON.parse(process.argv[2]),b=await loadPlaywright().chromium.launch({executablePath:resolveShell().shell}),R={},errors=[];
const E=encodeURIComponent,F=n=>base+'/f/tower/'+E(n),open=async(u,w=1100)=>{const c=await b.newContext({viewport:{width:w,height:800}});await c.grantPermissions(['clipboard-read','clipboard-write'],{origin:base});await c.addInitScript(()=>Object.defineProperty(navigator,'webdriver',{get:()=>window.name==='bot'}));const p=await c.newPage();p.setDefaultTimeout(8000);p.on('pageerror',e=>errors.push(e.message));await p.goto(u);return p};
const marks=f=>f.evaluate(()=>({ins:[...document.querySelectorAll('ins.dv')].map(x=>x.textContent.trim()),del:[...document.querySelectorAll('del.dv')].map(x=>x.textContent.trim()),label:document.querySelector('.dv-bar b')?.textContent||'',at:[...document.querySelectorAll('.dv-rm')].map(x=>[x.parentElement.tagName,x.previousElementSibling?.tagName||'']),rows:[...document.querySelectorAll('tr')].map(x=>x.textContent.replace(/\s+/g,' ').trim()),lis:[...document.querySelectorAll('li')].map(x=>x.textContent)}));
const clean=f=>f.evaluate(()=>{const m=document.querySelector('main').cloneNode(true);return m.innerHTML.replace(/ class=""/g,'')});
const bar=f=>f.locator('.dv-bar'),press=(f,t)=>bar(f).getByRole('button',{name:t,exact:true}).click();
const S={
 async md(){const p=await open(F(name));await bar(p).waitFor();R.md=await marks(p);
  await press(p,'下一处改动');R.cur1=await p.evaluate(()=>[document.querySelector('.dv-cur').tagName,document.querySelector('.dv-nav span').textContent]);R.undoAlone=await bar(p).getByText('改回原话').count();
  await press(p,'上一处改动');R.curLast=await p.evaluate(()=>document.querySelector('.dv-nav span').textContent);
  await p.locator('tr',{hasText:'手机页面'}).locator('td').nth(1).click();R.copied=await p.evaluate(()=>navigator.clipboard.readText());
  await press(p,'只看改动');R.only=await p.evaluate(()=>({seen:[...document.querySelectorAll('main h2,main p,main li,main tr,main pre')].filter(x=>x.getClientRects().length).map(x=>x.textContent.replace(/\s+/g,' ').trim()),gaps:document.querySelectorAll('.dv-gap').length}));
  await press(p,'不标');R.plain=await clean(p);R.plainMarks=await marks(p);
  await p.reload();await bar(p).waitFor();R.keptPlain=(await marks(p)).ins.length;R.fresh=await clean(p);await p.context().close()},
 async raw(){const p=await open(F(name)+'?nodv');await p.evaluate(()=>0);R.raw=await p.evaluate(async u=>{const d=new DOMParser().parseFromString(await(await fetch(u)).text(),'text/html');return d.querySelector('main').textContent.replace(/\s+/g,'')},'/docs/ver?doc='+E('tower/'+name)+'&n=2');await p.context().close()},
 async page(){const p=await open(F(html));await bar(p).waitFor();R.html=await marks(p);await p.context().close()},
 async once(){const p=await open(F(once));await p.waitForTimeout(700);R.once=await bar(p).count();
  fs.appendFileSync(dir+'/'+once,'\n后来补的一段话。\n');await bar(p).waitFor({timeout:9000});R.live=await marks(p);await p.context().close()},
 async away(){const f=dir+'/'+once,ver=async()=>(await(await fetch(base+'/docs/ver?doc='+E('tower/'+once))).json()).list;const p=await open(F(once));await p.waitForTimeout(600);const n0=(await ver()).length;
  for(let i=0;i<3;i++){fs.appendFileSync(f,'\n没人看时改的第'+i+'遍。\n');await p.waitForTimeout(3800)}R.away=[n0,(await ver()).map(x=>!!x.seen)];R.awayLabel=(await marks(p)).ins;
  await p.mouse.wheel(0,50);await p.waitForTimeout(500);R.awayBack=(await ver()).map(x=>!!x.seen);await p.context().close()},
 async trick(){const p=await open(F(trick));await bar(p).waitFor();R.trick=await marks(p);R.trickTags=await p.evaluate(()=>[...document.querySelectorAll('.dv-tag')].map(x=>x.textContent));R.cols=await p.evaluate(()=>[...document.querySelectorAll('tr')].map(r=>r.children.length));
  await press(p,'只看改动');R.nest=await p.evaluate(()=>[...document.querySelectorAll('li')].filter(x=>x.getClientRects().length).map(x=>x.innerText.replace(/\s+/g,' ').trim()));R.offHidden=await p.evaluate(()=>document.querySelectorAll('.tn-off.dv-hide').length);await p.context().close()},
 async where(){const p=await open(base+'/docs/r?doc='+E('tower/'+trick));const f=p.frameLocator('iframe.fr');await f.locator('.dv-bar').waitFor();await f.getByRole('button',{name:'上一处改动'}).click();await f.getByRole('button',{name:'改回原话'}).click();await f.locator('mark.an-mk').first().waitFor();
  R.where=await p.evaluate(()=>{const d=document.querySelector('iframe.fr').contentDocument,m=d.querySelector('mark.an-mk');return[...d.querySelectorAll('h2')].filter(h=>h.compareDocumentPosition(m)&4).pop().textContent});R.whereNote=await p.evaluate(async k=>(await(await fetch('/annot?doc='+k)).json()).items.map(x=>x.note),E('tower/'+trick));await p.context().close()},
 async pics(){const p=await open('about:blank');await p.route('**/stub',r=>r.fulfill({contentType:'text/html',body:'<script>window.Q=[];window.tnComposer={can:()=>true,addQuote:(...a)=>(a[0].trim()&&Q.push(a),!!a[0].trim())}</script><iframe style="width:900px;height:700px" src="'+F(pics)+'?embed=1"></iframe>'}));await p.goto(base+'/stub');
  const f=p.frameLocator('iframe');await f.locator('.dv-bar').waitFor();R.svgTag=await f.locator('.dv-tag').first().evaluate(x=>x.previousElementSibling.tagName);const n=+(await f.locator('.dv-nav span').textContent()).split('/')[1];
  for(let i=0;i<n;i++){await f.getByRole('button',{name:'下一处改动'}).click();await f.getByRole('button',{name:'改回原话'}).click();await p.waitForTimeout(60)}R.pics=await p.evaluate(()=>Q.map(x=>x.slice(0,2)));await p.context().close();
  const q=await open(base+'/docs/r?doc='+E('tower/'+pics)),g=q.frameLocator('iframe.fr');await g.locator('.dv-bar').waitFor();for(let i=0;i<2;i++)await g.getByRole('button',{name:'下一处改动'}).click();await g.getByRole('button',{name:'改回原话'}).click();await g.locator('mark.an-mk').waitFor();R.picMark=await g.locator('mark.an-mk').textContent();await q.context().close()},
 async stale(){const k='/docs/ver?doc='+E('tower/'+nav),p=await open('about:blank');await p.route('**'+'/docs/ver?doc=*',async r=>{if(/&/.test(r.request().url().split('doc=')[1]))return r.continue();const x=await r.fetch(),j=await x.json(),l=j.list[j.list.length-1];l.at-=3*86400;l.seen=R.staleSeen?l.at:0;return r.fulfill({json:j})});
  R.stale=[];for(R.staleSeen of [0,1]){await p.goto(F(nav));await bar(p).waitFor();R.stale.push((await marks(p)).ins.length)}await p.context().close()},
 async bot(){const ver=async()=>(await(await fetch(base+'/docs/ver?doc='+E('tower/'+pics))).json()).list.pop().seen;fs.appendFileSync(dir+'/'+pics,'<p>又加一段</p>');const p=await open('about:blank');await p.evaluate(()=>{window.name='bot'});await p.goto(F(pics));await bar(p).waitFor();await p.mouse.wheel(0,40);await p.waitForTimeout(400);R.bot=[await ver()];await p.evaluate(()=>{window.name=''});await p.goto(F(pics));await p.waitForTimeout(700);R.bot.push(!!(await ver()));await p.context().close()},
 async nav(){const p=await open(F(nav));await bar(p).waitFor();R.nav=await p.evaluate(async()=>{const q=s=>document.querySelector(s).getBoundingClientRect(),h=q('.dv-bar').bottom,a=[q('nav').top>=h,q('#f').top>=h,getComputedStyle(document.querySelector('#mask')).top];scrollTo(0,500);await new Promise(r=>setTimeout(r,200));return[...a,q('nav').top>=h,q('#side').top>=h-1,q('#side').bottom<=innerHeight+1]});await p.context().close()},
 async script(){fs.writeFileSync(dir+'/'+nav,fs.readFileSync(dir+'/'+nav,'utf8').replace('var x=1','var x=2'));const p=await open(F(nav));await bar(p).waitFor();R.script=(await marks(p)).label;await p.context().close()},
 async find(){const p=await open(base+'/docs/r?doc='+E('tower/'+name));const f=p.frameLocator('iframe.fr');await f.locator('ins.dv').first().waitFor();await p.keyboard.press('ControlOrMeta+f');const q=async t=>{await p.fill('#fndq',t);await p.waitForTimeout(400);return p.textContent('#fndc')};
  R.find=[await q('第二行改过的命令'),await q('报名成功后')];await p.press('#fndq','Escape');await p.waitForTimeout(300);R.findBack=await f.locator('ins.dv').count();await p.context().close()},
 async oldNote(){const p=await open(base+'/docs/r?doc='+E('tower/'+name));const f=p.frameLocator('iframe.fr');await f.locator('.dv-bar').waitFor();await f.locator('.dv-bar select').selectOption('v1');await f.getByText('回到最新版').waitFor();await p.waitForTimeout(400);
  await f.locator('main p').first().evaluate(e=>{const d=e.ownerDocument;d.getSelection().selectAllChildren(e);d.dispatchEvent(new Event('mouseup'))});await p.waitForTimeout(400);R.oldNote=await p.evaluate(()=>[document.getElementById('an-fab').hidden,document.getElementById('anbar').hidden]);
  await f.getByText('回到最新版').click();await f.locator('ins.dv').first().waitFor();await p.waitForTimeout(300);R.noteAgain=await p.evaluate(()=>document.getElementById('anbar').hidden);await p.context().close()},
 async share(){const p=await open('about:blank'),hit=[];const body=await(await fetch(F(name))).text();await p.route('**/*',r=>{const u=new URL(r.request().url());if(u.pathname.includes('/docs/'))hit.push(u.pathname);return u.pathname.startsWith('/share/')&&u.pathname.includes('/f/')?r.fulfill({contentType:'text/html',body}):r.fulfill({status:404,body:''})});await p.goto(base+'/share/tok/f/tower/'+E(name));await p.waitForTimeout(900);R.share=[hit,await bar(p).count()];await p.context().close()},
 async old(){const p=await open(F(name)+'?embed=1');await bar(p).waitFor();await p.selectOption('.dv-bar select','v1');await p.getByText('回到最新版').waitFor();
  R.old=await p.evaluate(()=>[document.querySelector('.dv-bar b').textContent.slice(0,9),document.querySelector('main').textContent.includes('报名成功后发一条短信'),document.querySelectorAll('ins.dv').length]);
  await press(p,'回到最新版');await p.locator('ins.dv').first().waitFor();R.backUrl=p.url().endsWith('?embed=1');await p.context().close()},
 async chat(){const p=await open('about:blank');await p.route('**/stub',r=>r.fulfill({contentType:'text/html',body:'<script>window.Q=[];window.tnComposer={can:()=>true,addQuote:(...a)=>(Q.push(a),true)}</script><iframe style="width:900px;height:700px" src="'+F(name)+'?embed=1"></iframe>'}));await p.goto(base+'/stub');
  const f=p.frameLocator('iframe');await f.locator('.dv-bar').waitFor();const nx=f.getByRole('button',{name:'下一处改动'}),un=f.getByRole('button',{name:'改回原话'});
  const n=await f.locator('.dv-nav span').textContent();for(let i=0;i<+n.split('/')[1];i++){await nx.click();await un.click();await p.waitForTimeout(60)}
  R.quotes=await p.evaluate(()=>Q);R.tags=await f.locator('.dv-tag').count();R.undoGone=await un.count();await p.context().close()},
 async reader(){const p=await open(base+'/docs/r?doc='+E('tower/'+name));const f=p.frameLocator('iframe.fr');await f.locator('.dv-bar').waitFor();
  R.toc=await p.evaluate(()=>[...document.querySelectorAll('#toc a')].map(x=>x.textContent));
  await f.getByRole('button',{name:'下一处改动'}).click();await f.getByRole('button',{name:'改回原话'}).click();await f.locator('mark.an-mk').first().waitFor();
  R.annot=await p.evaluate(async k=>(await(await fetch('/annot?doc='+k)).json()).items.map(x=>[x.text,x.note,x.state]),E('tower/'+name));R.lost=await p.locator('.an-lost').count();
  R.afterAnnot=await p.evaluate(()=>{const d=document.querySelector('iframe.fr').contentDocument;return[d.querySelectorAll('del.dv .an-mk').length,d.querySelector('mark.an-mk').textContent.length>0]});
  await f.getByRole('button',{name:'不标',exact:true}).click();R.annotStays=await f.locator('mark.an-mk').count();await p.context().close()},
 async phone(){const p=await open(F(name)+'?embed=1',390);await bar(p).waitFor();await press(p,'下一处改动');
  R.phone=await p.evaluate(()=>({over:document.documentElement.scrollWidth-innerWidth,small:[...document.querySelectorAll('.dv-bar button,.dv-bar select')].filter(x=>x.offsetHeight<40).length,pad:parseFloat(getComputedStyle(document.body).paddingTop)>=document.querySelector('.dv-bar').offsetHeight}));await p.context().close()},
};
try{for(const k of Object.keys(S)){try{await S[k]()}catch(e){errors.push(k+': '+String(e.message||e).slice(0,400))}}}finally{await b.close()}
console.log(JSON.stringify({...R,errors}));
"""


class InBrowser(Pages):
    def test_everything(self):
        p = mock.patch.dict(os.environ, {"TOWER_ANNOT_DIR": str(self.tmp / "annot")})
        p.start()
        self.addCleanup(p.stop)
        for name, olds in ((NAME, (V1, V2)), (HTML, (H1, H2)), (ONCE, (V1,)), (TRICK, (T1, T2)), (NAV, (N1, N2)), (PICS, (P1, P2))):
            for i, text in enumerate(olds):
                (self.h / name).write_text(text, encoding="utf-8")
                if i < len(olds) - 1:
                    store.record(self.h / name, 1000 + i)
                    store.see(self.h / name, i + 1, 1000 + i)
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "drive.mjs"
            js.write_text(DRIVER.replace("__SHELL__", (ROOT / "tests/tools/playwright_shell.mjs").as_uri()), encoding="utf-8")
            done = subprocess.run(["node", str(js), json.dumps(["http://" + self.host, str(self.h), NAME, HTML, ONCE, TRICK, NAV, PICS])], capture_output=True, text=True, timeout=220)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        r = json.loads(done.stdout)
        self.assertEqual(r["errors"], [])
        with self.subTest("标在原文里"):
            m = r["md"]
            self.assertEqual(m["label"], "改了 7 处")
            self.assertEqual(m["del"], ["三步", "报名成功后发一条短信。", "3", "安排"])
            for w in ("两步", "改过的", "2", "写说明", "培训客服", "这一段整段都是新加的。"):
                self.assertTrue(any(w in x for x in m["ins"]), (w, m["ins"]))
            self.assertEqual([x for x in m["rows"] if "说明" in x or "培训" in x], ["写说明 1", "培训客服 2"])
            self.assertEqual(m["at"], [["UL", "LI"]])
            self.assertEqual(m["lis"][-1], "报名成功后发一条短信。")  # 删掉的列表项回到原列表里
        with self.subTest("一处处跳、复制"):
            self.assertEqual(r["cur1"], ["P", "1/7"])
            self.assertEqual(r["curLast"], "7/7")
            self.assertEqual(r["undoAlone"], 0)  # 单独打开没有地方可交，不出按钮
            self.assertEqual(r["copied"], "2")  # 复制不带划掉的旧字
        with self.subTest("只看改动"):
            seen = " | ".join(r["only"]["seen"])
            self.assertNotIn("为什么改", seen)
            self.assertNotIn("电脑页面", seen)
            for w in ("怎么改", "工期", "事项 几天", "写说明"):
                self.assertIn(w, seen)
            self.assertGreaterEqual(r["only"]["gaps"], 1)
        with self.subTest("不标就和原来一样"):
            self.assertEqual((r["plainMarks"]["ins"], r["plainMarks"]["del"], r["keptPlain"]), ([], [], 0))
            self.assertEqual(r["plain"], r["fresh"])
        with self.subTest("网页版，脚本现写的不算"):
            self.assertEqual((r["html"]["label"], r["html"]["ins"], r["html"]["del"]), ("改了 2 处", ["五"], ["三", "要删的这段话"]))
            self.assertEqual(r["html"]["at"], [["BODY", "DIV"]])  # 放回正文，不塞进并排的两栏里
        with self.subTest("第一次看没有条，开着时改了会标"):
            self.assertEqual(r["once"], 0)
            self.assertEqual((r["live"]["label"], r["live"]["ins"]), ("改了 1 处", ["后来补的一段话。"]))
        with self.subTest("翻旧版"):
            self.assertEqual(r["old"], ["正在看第 1 版 ", True, 0])
            self.assertTrue(r["backUrl"])
        with self.subTest("改回原话：会话页进待发"):
            q = [(a, b) for a, b, _ in r["quotes"]]
            self.assertEqual((len(q), r["tags"], r["undoGone"]), (7, 7, 0))
            self.assertEqual(q[0], ("一句话：把报名页改短，手机上两步填完。", "把这处改回原来的：「一句话：把报名页改短，手机上三步填完。」"))
            self.assertEqual(q[1], ("场次按日期分组，加一个搜索框。", "这段后面原来还有这些，请放回来：「报名成功后发一条短信。」"))
            self.assertIn(("写说明 1\n培训客服 2", "这处新加的不要，删掉"), q)
        with self.subTest("改回原话：阅读页进批注"):
            self.assertEqual([(x[0], x[2]) for x in r["annot"]], [("一句话：把报名页改短，手机上两步填完。", "draft")])
            self.assertEqual((r["lost"], r["afterAnnot"]), (0, [0, True]))
            self.assertGreater(r["annotStays"], 0)
            self.assertIn("上线步骤", r["toc"])  # 目录里没有划掉的旧字
        with self.subTest("没人看时改的，不顶掉看过的"):
            self.assertEqual(r["away"][1][-2:], [True, False])
            self.assertEqual(len(r["away"][1]), r["away"][0] + 1)
            self.assertEqual(r["awayLabel"], ["没人看时改的第0遍。", "没人看时改的第1遍。", "没人看时改的第2遍。"])
            self.assertEqual(r["awayBack"][-1], True)
        with self.subTest("链接、图、列、嵌套列表"):
            self.assertEqual(r["trickTags"], ["链接换了", "图换了", "图换了"])
            self.assertEqual([x for x in r["trick"]["del"] if x in ("费用", "六千", "一千")], ["费用", "六千", "一千"])
            self.assertEqual(r["cols"], [3, 3, 3])
            self.assertIn("先做 手机 页", r["nest"][0])
            self.assertNotIn("不动的子项", " ".join(r["nest"]))
            self.assertEqual(r["offHidden"], 0)
        with self.subTest("同一句话两处：批注落在改过的那节"):
            self.assertEqual(r["where"], "乙节")
            self.assertTrue(r["whereNote"][0].startswith("（「乙节」这一节里的）"), r["whereNote"])
        with self.subTest("不盖网页自己的导航；只动脚本也说一声"):
            self.assertEqual(r["nav"], [True, True, "0px", True, True, True])
            self.assertEqual(r["script"], "文字没变，版式或脚本有改动")
        with self.subTest("图也能改回，引用不空"):
            self.assertEqual(r["svgTag"].lower(), "svg")
            self.assertEqual(r["pics"], [
                ["［图片 一张图形］", "这处的图换回原来的"],
                ["第一段话在这里", "这段后面的图换回原来的。原来：a.png；现在：b.png"],
                ["第二段话在这里", "这段后面原来还有这些，请放回来：「［图片 gone.png］」"],
                ["第三段话在这里", "这段后面新加的［图片 new.png］不要，删掉"]])
            self.assertEqual(r["picMark"], "第一段话在这里")
        with self.subTest("没看过的旧改动照标；看过满一天才不标；自动化浏览器不算看过"):
            self.assertEqual((r["stale"][0] > 0, r["stale"][1]), (True, 0))
            self.assertEqual(r["bot"], [0, True])
        with self.subTest("查找"):
            self.assertEqual(r["find"], ["1/1", "无结果"])
            self.assertGreater(r["findBack"], 0)
        with self.subTest("旧版不给批注，回来照旧"):
            self.assertEqual((r["oldNote"], r["noteAgain"]), ([True, True], False))
        with self.subTest("分享页不启用"):
            self.assertEqual(r["share"], [[], 0])
        with self.subTest("手机"):
            self.assertEqual(r["phone"], {"over": 0, "small": 0, "pad": True})


if __name__ == "__main__":
    unittest.main()
