"""外观偏好多端同步：服务端按项合并和鉴权，两个独立浏览器连同一台服务真联动。"""
import http.client
import json
import os
import subprocess
import threading
import unittest
from unittest import mock

from tests import test_mirror_nav_perf as nav_perf
from tests.test_mirror_server import KEY, Base, srv
from tests.test_mirror_server_tunnel import PUB
from tests.test_mirror_server_tunnel import Base as TunnelBase
from tower_app.features.web.core import mirror_preview, mirror_ui_reload, mirror_wait, ui_prefs


class PrefsBase(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"TOWER_UI_PREFS": str(self.tmp / "ui-prefs.json")})
        p.start()
        self.addCleanup(p.stop)

    def push(self, body, tok=None, **hdr):
        raw = json.dumps(body).encode()
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request("POST", "/ui-prefs", raw, {"Origin": f"http://{self.host}", "Content-Type": "application/json", "X-Board-Token": srv.csrf(KEY) if tok is None else tok, **hdr})
        r = c.getresponse()
        text = r.read().decode()
        c.close()
        return r.status, text


class StoreTest(PrefsBase):
    def test_merge_by_key_and_only_grow_on_real_change(self):
        a = ui_prefs.save({"tn-theme": "starry"})["rev"]
        b = ui_prefs.save({"tn-appearance": "dark"})["rev"]
        self.assertGreater(b, a)
        self.assertEqual(ui_prefs.save({"tn-theme": "starry", "tn-appearance": "dark"})["rev"], b, "值没变不涨版本，否则各端会来回写")
        self.assertEqual(ui_prefs.since(a), {"rev": b, "vals": {"tn-appearance": "dark"}})
        self.assertEqual(ui_prefs.since(0)["vals"], {"tn-theme": "starry", "tn-appearance": "dark"})

    def test_seed_fills_gaps_but_never_overwrites(self):
        ui_prefs.save({"tn-theme": "starry", "tn-nav": None})
        code, got = ui_prefs.post({"set": {"tn-theme": "opus", "tn-nav": '{"o":[],"h":[]}', "tn-pins": '["docs"]'}, "seed": True, "since": 0})
        self.assertEqual((code, got["vals"]), (200, {"tn-theme": "starry", "tn-nav": None, "tn-pins": '["docs"]'}))

    def test_bad_items_dropped_without_blocking_others(self):
        code, got = ui_prefs.post({"set": {"tn-tabs": "[]", "x": "1", "tower-tb": "[1]", "tn-pins": "{", "tn-ui": "120", "tn-theme": "a" * 9000, "tn-ui@phone": "120", "tn-chat-style": 3}})
        self.assertEqual((code, got["vals"]), (200, {"tn-ui@phone": "120"}))
        for bad in (None, [], {}, {"set": []}, {"set": {}, "since": "1"}, {"set": {}, "since": True}):
            self.assertEqual(ui_prefs.post(bad)[0], 400, bad)

    def test_broken_or_lost_file_recovers_with_newer_rev(self):
        old = ui_prefs.save({"tn-theme": "starry"})["rev"]
        ui_prefs.path().write_text('{"rev":')
        with mock.patch.object(ui_prefs.fail_log, "note") as note:
            self.assertEqual(ui_prefs.since(0), {"rev": 0, "vals": {}})
        note.assert_called()
        self.assertGreater(ui_prefs.save({"tn-theme": "opus"})["rev"], old)
        self.assertEqual(ui_prefs.path().with_name("ui-prefs.json.bad").read_text(), '{"rev":')
        ui_prefs.path().write_text('{"rev":1e999,"keys":{}}')
        with mock.patch.object(ui_prefs.fail_log, "note"):
            self.assertEqual(ui_prefs.rev(), 0)
        ui_prefs.path().unlink()
        self.assertEqual(ui_prefs.rev(), 0)

    def test_many_writers_lose_nothing(self):
        keys = sorted(ui_prefs.KEYS - set(ui_prefs.AS_JSON))
        ts = [threading.Thread(target=ui_prefs.save, args=({k: "1"},)) for k in keys]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(set(ui_prefs.since(0)["vals"]), set(keys))


class HttpTest(PrefsBase):
    def test_owner_reads_writes_and_sees_rev_on_every_reply(self):
        self.assertEqual(self.req("GET", "/mirror/version")[2].getheader("X-Tower-Prefs"), "0")
        code, text = self.push({"set": {"tn-theme": "starry"}, "since": 0})
        rev = json.loads(text)["rev"]
        self.assertEqual(code, 200)
        self.assertEqual(self.req("GET", "/mirror/version")[2].getheader("X-Tower-Prefs"), str(rev))
        self.assertEqual(json.loads(self.req("GET", f"/ui-prefs?since={rev}")[1]), {"rev": rev, "vals": {}})
        self.assertEqual(json.loads(self.req("GET", "/ui-prefs?since=x")[1])["vals"], {"tn-theme": "starry"})

    def test_write_needs_token_and_own_origin(self):
        for kw in ({"tok": ""}, {"tok": "bad"}, {"Origin": "http://evil.example"}):
            self.assertEqual(self.push({"set": {"tn-theme": "x"}}, **kw)[0], 403, kw)
        self.assertEqual(ui_prefs.rev(), 0)

    def test_page_carries_values_first_in_head_and_escaped(self):
        self.push({"set": {"tn-theme": "</script><b>"}})
        body = self.req("GET", "/s")[1]
        self.assertNotIn("</script><b>", body)
        self.assertLess(body.index("__tnPrefsBoot="), body.index("mirror-themes"))
        self.assertLess(body.index('id="mirror-ui-prefs"'), body.index("mirror-themes"))

    def test_change_wakes_waiting_pages(self):
        before = mirror_wait.statuses(list, ttl=0)
        ui_prefs.save({"tn-theme": "starry"})
        self.assertNotEqual(mirror_wait.statuses(list, ttl=0), before)

    def test_preview_never_writes_the_live_file(self):
        with mock.patch.object(mirror_preview, "active", return_value=True):
            self.assertTrue(mirror_preview.post_allowed("/ui-prefs"))
            with mock.patch.dict(os.environ):
                del os.environ["TOWER_UI_PREFS"]
                self.assertFalse(mirror_preview.post_allowed("/ui-prefs"))


class GuestTest(TunnelBase):
    def test_public_visitor_can_neither_read_nor_write(self):
        for headers in ({"Host": PUB}, {"Host": PUB, "Cookie": "tower_tunnel=wrong"}):
            h, routed = self.get(headers, "/ui-prefs")
            routed.assert_not_called()
            self.assertEqual(h.reply.call_args[0][0], 404)
            with mock.patch.object(ui_prefs, "save") as save:
                h, _ = self.post({**headers, "Origin": f"https://{PUB}", "X-Board-Token": srv.csrf("k")}, "/ui-prefs", {"set": {"tn-theme": "x"}})
            save.assert_not_called()
            self.assertEqual(h.reply.call_args[0][0], 404)


    def test_share_page_has_no_sync_script(self):
        page = "<html><head></head><body></body></html>"
        self.assertEqual(mirror_ui_reload.inject(page, "/share/abc"), page)
        self.assertIn("mirror-ui-prefs", mirror_ui_reload.inject(page, "/s"))
        panel = '<html><head></head><body><div id="stg"></div></body></html>'
        self.assertIn("__tnPrefsOwn", mirror_ui_reload.inject(panel, "/command"), "有设置面板的主人页都要带上")


TWO = r"""
const {createRequire}=require('node:module');const {chromium}=createRequire(PW+'/')('playwright');
(async()=>{const browser=await chromium.launch({headless:true,executablePath:SHELL});try{
const open=async(ls,extra={},path='/s')=>{const c=await browser.newContext({viewport:{width:1200,height:700},colorScheme:'light',...extra});await c.addInitScript(ls=>{if(!localStorage.__i){for(const k in ls)localStorage.setItem(k,ls[k]);localStorage.__i='1'}},ls);const p=await c.newPage();p.navs=0;p.posts=0;
p.on('framenavigated',()=>p.navs++);p.on('request',r=>{if(r.method()==='POST'&&r.url().endsWith('/ui-prefs'))p.posts++});await p.goto(URL_+path,{waitUntil:'load'});return p};
const ls=(p,k)=>p.evaluate(k=>localStorage.getItem(k),k),until=(p,k,v)=>p.waitForFunction(([k,v])=>localStorage.getItem(k)===v,[k,v],{timeout:15000,polling:50}).then(()=>true,()=>false);
const root=(p,k,v)=>p.waitForFunction(([k,v])=>(document.documentElement.dataset[k]||'')===v,[k,v],{timeout:15000,polling:50}).then(()=>true,()=>false);
const out=await (async()=>{ACTIONS})();console.log(JSON.stringify(out))}finally{await browser.close()}})().catch(e=>{console.error(e);process.exit(1)});
"""


class TwoClientsTest(PrefsBase):
    def run_two(self, actions):
        if os.environ.get("TOWER_TEST_SKIP_HEAVY") == "1":
            self.skipTest("TOWER_TEST_SKIP_HEAVY=1：跳过真浏览器")
        try:
            shell, pw = nav_perf.cached_shell()
        except nav_perf.ShellUnavailable as exc:
            self.skipTest(str(exc))
        code = TWO.replace("PW", json.dumps(pw), 1).replace("SHELL", json.dumps(shell), 1).replace("URL_", json.dumps(f"http://{self.host}")).replace("ACTIONS", actions)
        r = subprocess.run([nav_perf.NODE, "-"], input=code, text=True, capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_first_run_merges_then_changes_follow_without_reload_or_echo(self):
        got = self.run_two("""const a=await open({'tn-appearance':'dark'}),b=await open({'tn-appearance':'light','tn-chat-style':'bubble'});
const idle=[await ls(b,'tn-appearance'),a.posts+b.posts];await a.mouse.click(900,600);const o={idle,theme:await root(b,'theme','dark'),old:JSON.parse(await ls(b,'tn-prefs-old'))};
await b.mouse.click(900,600);o.merged=await root(a,'chatStyle','bubble');
await a.evaluate(()=>tnThemes.set('starry'));o.skin=await root(b,'skin','starry');o.cookie=await b.evaluate(()=>document.cookie.includes('tn_theme=starry'));
await b.evaluate(()=>tnAppearance.set('light'));o.back=await root(a,'theme','light');
await a.evaluate(()=>{localStorage.setItem('tower-tb','{"v":3,"o":[],"h":["bark"]}')});o.tb=await until(b,'tower-tb','{"v":3,"o":[],"h":["bark"]}');
await a.evaluate(()=>localStorage.removeItem('tower-tb'));o.reset=await until(b,'tower-tb',null);
const n=a.posts+b.posts;await a.waitForTimeout(3000);o.echo=a.posts+b.posts-n;o.navs=[a.navs,b.navs];return o""")
        self.assertEqual(got, {"idle": ["light", 0], "theme": True, "old": {"tn-appearance": "light"}, "merged": True, "skin": True, "cookie": True,
                               "back": True, "tb": True, "reset": True, "echo": 0, "navs": [1, 1]})

    def test_device_only_settings_stay_and_phone_keeps_own_size(self):
        got = self.run_two("""const a=await open({}),p=await open({'tn-ui':'120','tn-tabs':'["docs"]'},{viewport:{width:390,height:844},screen:{width:390,height:844},isMobile:true,hasTouch:true});
await a.evaluate(()=>{localStorage.setItem('tn-ui','90');localStorage.setItem('tn-tabs','["quota"]');localStorage.setItem('tn-rail','1');localStorage.setItem('tn-theme','opus')});
const o=[await root(p,'skin','opus')];await p.touchscreen.tap(200,600);await p.waitForTimeout(1500);const b=await open({});
return [...o,await ls(p,'tn-ui'),await ls(p,'tn-tabs'),await ls(p,'tn-rail'),await ls(a,'tn-ui'),await ls(b,'tn-ui'),await ls(b,'tn-rail'),await b.evaluate(()=>document.documentElement.dataset.skin)]""")
        self.assertEqual(got, [True, "120", '["docs"]', None, "90", "90", None, "opus"])

    def test_size_nav_and_pins_really_apply(self):
        got = self.run_two("""const a=await open({}),b=await open({});
await a.evaluate(()=>{localStorage.setItem('tn-ui','110');localStorage.setItem('tn-nav',JSON.stringify({v:1,o:[],h:[__tnNav.keys.find(k=>k!=='s')]}));localStorage.setItem('tn-pins','[]')});
return [await root(b,'ui','110'),await b.waitForFunction(()=>document.documentElement.dataset.tnh===__tnNav.keys.find(k=>k!=='s')&&document.documentElement.dataset.dock==='',null,{timeout:15000}).then(()=>true,()=>false),b.navs]""")
        self.assertEqual(got, [True, True, 1])

    def test_late_old_reply_never_flips_back(self):
        got = self.run_two("""const a=await open({}),b=await open({});let n=0;
await b.route('**/ui-prefs?*',async r=>{if(n++)return r.continue();const x=await r.fetch();await new Promise(k=>setTimeout(k,2500));await r.fulfill({response:x})});
await b.evaluate(()=>{window.seen=[];new MutationObserver(()=>seen.push(document.documentElement.dataset.skin)).observe(document.documentElement,{attributes:true,attributeFilter:['data-skin']})});
await b.evaluate(()=>fetch('/mirror/version'));await a.evaluate(()=>tnThemes.set('opus'));for(let i=0;i<60&&!n;i++)await b.waitForTimeout(50);await b.waitForTimeout(400);
await b.evaluate(()=>tnThemes.set('starry'));await b.waitForTimeout(3500);return [n>0,(await b.evaluate(()=>seen)).filter(x=>x!=='starry'),await root(a,'skin','starry')]""")
        self.assertEqual(got, [True, [], True])

    def test_same_item_changed_on_both_ends_converges(self):
        """A 发送途中 B 改了同一项，A 的取差额先到、发送回包后到：三处最后要一样。"""
        got = self.run_two("""const a=await open({}),b=await open({});await a.evaluate(()=>fetch('/mirror/version'));let slow=true;
await a.route('**/ui-prefs',async r=>{if(r.request().method()!=='POST'||!slow)return r.continue();slow=false;const x=await r.fetch();await new Promise(k=>setTimeout(k,3000));await r.fulfill({response:x})});
await a.evaluate(()=>tnThemes.set('opus'));await root(b,'skin','opus');await b.evaluate(()=>tnThemes.set('starry'));
for(let i=0;i<5;i++){await a.waitForTimeout(500);await a.evaluate(()=>fetch('/mirror/version'))}
return [slow,await root(a,'skin','starry'),await root(b,'skin','starry'),await a.evaluate(()=>fetch('/ui-prefs').then(r=>r.json()).then(d=>d.vals['tn-theme']))]""")
        self.assertEqual(got, [False, True, True, "starry"])

    def test_failing_server_is_retried_ever_more_slowly(self):
        got = self.run_two("""const a=await open({});await a.route('**/ui-prefs*',r=>r.fulfill({status:500,body:'{}'}));let n=0;a.on('request',r=>{if(r.url().includes('/ui-prefs'))n++});
await a.evaluate(()=>tnThemes.set('opus'));for(let i=0;i<30;i++){await a.evaluate(()=>fetch('/mirror/version'));await a.waitForTimeout(200)}return n""")
        self.assertTrue(1 <= got <= 4, got)

    def test_dense_replies_do_not_hold_back_a_change(self):
        """心跳回包比合并等待还密：改动照样发得出去，不会被一次次往后推。"""
        got = self.run_two("""const a=await open({});await a.evaluate(()=>{window.h=setInterval(()=>fetch('/mirror/version'),50)});await a.waitForTimeout(300);
await a.evaluate(()=>tnThemes.set('opus'));const ok=await until(a,'tn-prefs-dirty','[]');return [ok,a.posts]""")
        self.assertEqual(got, [True, 1])

    def test_offline_change_is_kept_and_sent_later(self):
        got = self.run_two("""const a=await open({}),b=await open({});await a.evaluate(()=>tnThemes.set('opus'));await root(b,'skin','opus');
let cut=true;await a.route('**/ui-prefs*',r=>cut?r.abort():r.continue());await a.evaluate(()=>tnThemes.set('starry'));await a.waitForTimeout(800);
await b.evaluate(()=>tnAppearance.set('dark'));await a.waitForTimeout(1500);const mid=[await ls(a,'tn-theme'),await b.evaluate(()=>document.documentElement.dataset.skin)];
cut=false;await a.reload();return [mid,await root(b,'skin','starry'),await root(a,'theme','dark'),await ls(a,'tn-theme'),await until(a,'tn-prefs-dirty','[]')]""")
        self.assertEqual(got, [["starry", "opus"], True, True, "starry", True])


if __name__ == "__main__":
    unittest.main()
