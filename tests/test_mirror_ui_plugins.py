"""设置里的「插件」一栏：内容打开时现取、点一行就地展开、搜索筛选、直达入口、连带关闭先问。"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_mirror_server import Base  # noqa: E402
from tower_app.features.web.core import mirror_nav as nav, mirror_plugins as plugins, mirror_plugins_list as rows, mirror_ui_dock as dock, mirror_ui_plugins as ui  # noqa: E402
from tower_app.features.web.core.ui_theme import TOKENS  # noqa: E402
from tests import test_mirror_nav_perf as nav_perf  # noqa: E402  只借它起浏览器那段

MADE = [plugins.parse(name, {"id": name, "name": title, "api": 1, "category": "docs", "description": about, "requires": needs}) for name, title, about, needs in
        (("one", "甲插件", "看文件", []), ("two", "乙插件", "写文件", ["one"]), ("three", "丙插件", "别的", []))]


class PluginsPanel(Base):
    def test_old_address_goes_to_settings(self):
        code, _, got = self.req("GET", "/plugins")
        self.assertEqual((code, got.getheader("Location")), (302, "/s#plugins"))

    def test_list_is_fetched_not_shipped_with_every_page(self):
        data = json.loads(self.req("GET", "/plugins/m")[1])
        self.assertEqual(set(data), {"html", "token", "off", "trouble"})
        self.assertIn('<li class="plg" data-id="voice"', data["html"])
        home = self.req("GET", "/s")[1]
        self.assertIn('id="plgList"></div>', home)
        self.assertNotIn('<li class="plg"', home)
        self.assertNotIn('<a href="/plugins"', home)

    def go(self, actions, viewport=None):
        with mock.patch.object(plugins, "ALL", MADE), mock.patch.object(plugins, "BAD", {}):
            html = rows.body()
        bar = nav.tabs("/s")
        page = ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' + dock.HEAD + "<style>" + TOKENS + nav.CSS
                + '</style></head><body class="tn-pad"><header class="bar">' + bar + "</header></body></html>")
        return nav_perf.PerfDockLayoutTest.run_browser(self, "const html=" + json.dumps(html) + ",page_=" + json.dumps(page) + """,posts=[];let off=[],fail=false;
const c=await browser.newContext({viewport:VP}),p=await c.newPage();p.setDefaultTimeout(8000);const errors=[];p.on('pageerror',e=>errors.push(e.message));
await p.route('**/*',r=>{const q=r.request(),u=new URL(q.url());if(u.pathname==='/s')return r.fulfill({contentType:'text/html',body:page_});
if(u.pathname==='/plugins/m')return fail?r.fulfill({status:500,body:''}):r.fulfill({json:{html,token:'t',off,trouble:{three:'炸了'}}});
if(u.pathname==='/plugins'){if(fail)return r.fulfill({status:500,body:''});const d=q.postDataJSON();posts.push(d);if(d.id==='one'&&!d.on&&!d.all)return r.fulfill({status:409,json:{also:['乙插件']}});off=d.on?[]:d.id==='one'?['one','two']:[d.id];return r.fulfill({json:{token:'t',off,trouble:{}}})}
return r.fulfill({status:404,body:''})});
const seen=()=>p.evaluate(()=>[...document.querySelectorAll('.plg')].filter(x=>x.getClientRects().length).map(x=>x.dataset.id).join()),
at=()=>p.evaluate(()=>[!document.getElementById('stg').hidden,document.querySelector('.stg-tab[aria-selected=true]').dataset.cat,location.hash]);
""".replace("VP", json.dumps(viewport or {"width": 1280, "height": 800})) + actions, viewport, "<!doctype html>")

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_settings_search_sits_above_the_categories(self):
        """电脑上设置的搜索在左栏分类上方，结果只盖右边；窄屏在标题那一行。换分类时搜索收起。"""
        ask = """await p.goto('http://t.test/s#plugins');await p.waitForSelector('.plg');await p.evaluate(()=>document.documentElement.style.setProperty('--ui',1.45));await p.fill('#stgSearch','乙插');
const got=await p.evaluate(()=>{const b=s=>document.querySelector(s).getBoundingClientRect(),f=b('#stgSearch'),h=b('.stg-h'),n=b('.stg-side'),r=b('#stgResults');return [f.top>=h.bottom&&f.bottom<=n.top&&f.left>=n.left&&f.right<=n.right,f.top>=h.top&&f.bottom<=h.bottom,Math.abs(r.left-n.right)<=1,Math.abs(r.top-h.bottom)<=1]});
await p.evaluate(()=>document.querySelector('.stg-tab[data-cat=look]').click());return [...got,await p.isHidden('#stgResults')]"""
        self.assertEqual(self.go(ask), [True, False, True, True, True])
        self.assertEqual(self.go(ask, {"width": 390, "height": 800}), [False, True, False, True, True])

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_every_way_in_lands_on_the_list(self):
        """地址带 #plugins、「全部」里点、设置里点，都直接看到列表；标题不被搜索栏盖住；窄屏一样。"""
        for viewport in ({"width": 1280, "height": 800}, {"width": 390, "height": 800}):
            got = self.go("""const out={};await p.goto('http://t.test/s#plugins');await p.waitForSelector('.plg');out.hash=await at();out.rows=await seen();
out.clear=await p.evaluate(()=>document.querySelector('.plg-g h5').getBoundingClientRect().top>=document.querySelector('.plg-top').getBoundingClientRect().bottom);
await p.goto('http://t.test/s?2');await p.click('#tnAll');await p.click('.ta-r[data-do=plugins]');await p.waitForSelector('.plg');out.all=await at();
await p.goto('http://t.test/s?3');await p.evaluate(()=>{document.getElementById('tnSet').click();document.querySelector('.stg-tab[data-cat=plugins]').click()});await p.waitForSelector('.plg');out.set=await at();out.errors=errors;return out""", viewport)
            here = [True, "plugins", ""]
            self.assertEqual(got, {"hash": here, "rows": "one,two,three", "clear": True, "all": here, "set": here, "errors": []})

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_open_search_filter_and_switch(self):
        got = self.go("""const out={},text=s=>p.locator(s).innerText();await p.goto('http://t.test/s#plugins');await p.waitForSelector('.plg');
await p.click('.plg[data-id=one] .plg-o');out.more=await p.isVisible('.plg[data-id=one] .plg-d');await p.click('.plg[data-id=one] [data-go=two]');out.jump=await p.isVisible('.plg[data-id=two] .plg-d');
await p.fill('#plgFind','文件');out.find=await seen();await p.press('#plgFind','Escape');out.esc=[await seen(),(await at())[0]];await p.press('#plgFind','Escape');out.shut=!(await at())[0];await p.evaluate(()=>tnPlugins());await p.fill('#plgFind','没有这个');out.none=await text('.plg-none');await p.fill('#plgFind','');
fail=true;await p.click('.plg[data-id=three] .tn-sw');await p.waitForSelector('#plgMsg[data-bad]');out.lost=[await text('#plgMsg'),await p.isChecked('.plg[data-id=three] .tn-sw')];fail=false;
await p.evaluate(()=>{const g=document.getElementById('stg'),n=g.cloneNode(true);n.hidden=true;n.querySelector('#plgList').replaceChildren();delete n.querySelector('#plgList').dataset.got;g.remove();document.querySelector('.bar').append(n);tnPlugins()});await p.waitForSelector('.plg');out.swap=[await seen(),await p.isVisible('#plgMsg')];
await p.click('[data-show=bad]');out.bad=[await seen(),await text('.plg[data-id=three] small')];await p.click('[data-show=all]');
await p.click('.plg[data-id=one] .tn-sw');out.ask=await p.locator('button:text-is("取消")').evaluate(b=>getComputedStyle(b).borderRadius!=='0px');await p.click('button:text-is("取消")');await p.waitForTimeout(300);out.kept=await p.isChecked('.plg[data-id=one] .tn-sw');
await p.click('.plg[data-id=one] .tn-sw');await p.click('button:text-is("一起关掉")');await p.waitForSelector('#plgMsg button');await p.click('[data-show=off]');out.off=await seen();out.posts=posts;
await p.click('#plgMsg button');await p.waitForSelector('.plg');out.back=await at();
await p.fill('#stgSearch','乙插');await p.click('#stgResults button:has(small:text("插件"))');out.hit=await p.locator('.plg.stg-hit').getAttribute('data-id');
fail=true;await p.goto('http://t.test/s?4#plugins');await p.waitForSelector('.plg-none button');await p.fill('#plgFind','x');await p.fill('#plgFind','');fail=false;await p.click('.plg-none button');await p.waitForSelector('.plg');out.retry=await seen();out.errors=errors;return out""")
        self.assertEqual(got, {"more": True, "jump": True, "find": "one,two", "esc": ["one,two,three", True], "shut": True, "none": "没有符合的插件", "bad": ["three", "最近出过错"], "lost": ["没保存上，请再点一次", True], "swap": ["one,two,three", False], "ask": True, "kept": True, "off": "one,two",
                               "posts": [{"id": "one", "on": False}, {"id": "one", "on": False}, {"id": "one", "on": False, "all": True}], "back": [True, "plugins", ""], "hit": "two",
                               "retry": "one,two,three", "errors": []})

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_script_parses(self):
        code = re.fullmatch(r"<script>(.*)</script>", ui.JS, re.S)[1]
        done = subprocess.run(["node", "--check", "-"], input=code, text=True, capture_output=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
