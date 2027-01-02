"""一级页面短缓存与触屏预取：内存 HTTP 请求不占端口，JS 用 Node 假 DOM 验证。"""
import io
import json
import subprocess
import tempfile
import unittest
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_mirror_server import KEY, srv  # 先导入：它把脚本目录放进查找路径，下面几行才导得进来
import tower_plugins.docs.mirror_docs_view as _docs_view
import tower_app.features.web.core.mirror_nav as nav
from tests.feature_file import needs, plugin
mirror_company = plugin('company', 'mirror_company')


class Socket:
    def __init__(self, data):
        self.r, self.w = io.BytesIO(data), io.BytesIO()

    def makefile(self, *a):
        return self.r

    def sendall(self, data):
        self.w.write(data)


class TestPageCache(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f = Path(t.name) / "a.png"
        self.f.write_bytes(b"\x89PNG")
        self.q = "/s/w1%3Ap1"
        patches = (mock.patch.object(srv, "read_key", return_value=KEY),
                   mock.patch.object(srv.Handler, "log_message"),
                   mock.patch.object(srv.timing, "server"),
                   mock.patch.object(srv.sess, "page", return_value="<html>sessions</html>"),
                   mock.patch.object(srv.sess, "sessions", return_value=[("test", [{"id": "w1:p1"}])]),
                   mock.patch.object(srv.sess, "feed", return_value={"tok": "a" * 16}),
                   *([] if mirror_company is None else [mock.patch.object(mirror_company, "get", side_effect=lambda p, *a: ("{}", "application/json") if p.endswith("/m") else ("<html>company</html>", "text/html"))]),
                   mock.patch.object(_docs_view, "get", side_effect=lambda p, *a: ("{}", "application/json") if p.endswith("/m") else ("<html>docs</html>", "text/html")),
                   mock.patch.object(srv.docs, "locate", return_value=str(self.f)))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def req(self, method, path, host="test", hosts=None):
        s = Socket(f"{method} {path} HTTP/1.0\r\nHost: {host}\r\nContent-Length: 0\r\n\r\n".encode())
        srv.Handler(s, ("127.0.0.1", 0), SimpleNamespace(hosts=hosts or {"test"}))
        status, rest = s.w.getvalue().split(b"\r\n", 1)
        return int(status.split()[1]), BytesParser().parsebytes(rest, headersonly=True)

    def test_primary_get_html_cached_for_five_seconds(self):
        code, r = self.req("GET", "/")
        self.assertEqual((code, r["Location"], r["Cache-Control"]), (302, "/s", "no-store"))
        for path in ("/s", *(["/c"] if mirror_company else []), "/docs"):
            with self.subTest(path=path):
                code, r = self.req("GET", path)
                self.assertEqual(code, 200)
                self.assertTrue(r["Content-Type"].startswith("text/html"))
                self.assertEqual(r["Cache-Control"], "private, max-age=5")

    def test_feeds_secondary_and_files_stay_no_store(self):
        for path in (*(["/c/m?wait=0"] if mirror_company else []), "/docs/m", self.q, self.q + "/m?wait=0",
                     "/docs/r", "/f/tower/a.png"):
            with self.subTest(path=path):
                code, r = self.req("GET", path)
                self.assertEqual(code, 200)
                self.assertEqual(r["Cache-Control"], "no-store")

    @needs('company')
    def test_json_on_primary_path_stays_no_store(self):
        with mock.patch.object(mirror_company, "get", return_value=("{}", "application/json")):
            code, r = self.req("GET", "/c")
        self.assertEqual((code, r["Content-Type"], r["Cache-Control"]), (200, "application/json", "no-store"))

    def test_primary_responses_are_private_and_rendered_per_host_request(self):
        hosts = {"one.test", "two.test"}
        with mock.patch.object(srv.sess, "page", side_effect=lambda pane, token, *a: token) as page:
            for host in sorted(hosts):
                with mock.patch.object(srv, "read_key", return_value=host):
                    code, r = self.req("GET", "/s", host=host, hosts=hosts)
                self.assertEqual(code, 200)
                self.assertEqual(r["Cache-Control"], "private, max-age=5")
                self.assertEqual(r.get_payload(), srv.csrf(host))
        self.assertEqual(page.call_count, 2)

    def test_head_post_and_error_responses_stay_no_store(self):
        for path in ("/", "/s", "/c", "/docs"):
            with self.subTest(path=path):
                self.assertEqual(self.req("HEAD", path)[1]["Cache-Control"], "no-store")
                self.assertEqual(self.req("POST", path)[1]["Cache-Control"], "no-store")
                code, r = self.req("GET", path, host="evil.example")
                self.assertEqual((code, r["Cache-Control"]), (404, "no-store"))
        with mock.patch.object(srv, "read_key", return_value=""):
            code, r = self.req("GET", "/")
        self.assertEqual((code, r["Cache-Control"]), (503, "no-store"))
        code, r = self.req("GET", "/docs?k=old")
        self.assertEqual((code, r["Cache-Control"]), (302, "no-store"))

    def test_quota_html_short_cache_and_json_no_store(self):
        import tower_plugins.quota.mirror_quota as _mq
        with mock.patch.object(_mq, "line", return_value="QCARDS"):
            code, r = self.req("GET", "/quota")
            self.assertEqual((code, r["Cache-Control"]), (200, "private, max-age=5"))
            code, r = self.req("GET", "/quota/m")
        self.assertEqual((code, r["Content-Type"], r["Cache-Control"]), (200, "application/json", "no-store"))


class TestNavPrefetch(unittest.TestCase):
    def test_nav_keeps_speculation_and_has_passive_touch_hover_and_dedup(self):
        h = nav.tabs("/")
        for s in (nav.SPEC, '"touchstart"', '"mouseover"', "passive:true", 'credentials:"same-origin"',
                  "5000", "location.pathname"):
            self.assertIn(s, h)

    def test_prefetch_targets_dedup_expiry_current_page_and_failure(self):
        h = nav.tabs("/")
        self.assertIn("<script>", h)
        self.assertIn(nav.PREFETCH, h)
        js = nav.PREFETCH.removeprefix("<script>").removesuffix("</script>")
        check = """
const assert=require("assert"),vm=require("vm"),handlers={},calls=[];
let now=10000,fail=false;
const ctx={location:{pathname:"/"},Date:{now:()=>now},
 document:{addEventListener:(k,f,o)=>{handlers[k]={f,o}}},
 fetch:(u,o)=>{calls.push([u,o.credentials]);return fail?Promise.reject(Error("offline")):Promise.resolve({})}};
vm.runInNewContext(JS,ctx);
assert.strictEqual(handlers.touchstart.o.passive,true);
function fire(k,u){handlers[k].f({target:{closest:s=>s===".tn a"&&u?{getAttribute:()=>u}:null}})}
fire("touchstart",null);fire("mouseover","/");assert.deepStrictEqual(calls,[]);
for(const u of ["/s/w1%3Ap1","/s/m","/docs/r","#","https://evil.example/"]){fire("mouseover",u)}
assert.deepStrictEqual(calls,[]);
fire("touchstart","/s");fire("mouseover","/s");fire("touchstart","/s");
fire("mouseover","/quota");fire("touchstart","/docs");
assert.deepStrictEqual(calls,[["/s","same-origin"],["/quota","same-origin"],["/docs","same-origin"]]);
now+=4999;fire("mouseover","/s");assert.strictEqual(calls.length,3);
now++;fire("touchstart","/s");assert.strictEqual(calls.length,4);
ctx.location.pathname="/s";now+=5000;fire("touchstart","/s");assert.strictEqual(calls.length,4);
ctx.location.pathname="/s/w1%3Ap1";fire("mouseover","/s");assert.strictEqual(calls.length,5);
fail=true;fire("touchstart","/quota");fire("mouseover","/quota");assert.strictEqual(calls.length,6);
""".replace("JS", json.dumps(js))
        r = subprocess.run(["node", "--unhandled-rejections=strict", "-e", check], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)


class TestQuotaNav(unittest.TestCase):
    def test_quota_tab_listed_and_current_on_quota_page(self):
        h = nav.tabs("/quota")
        self.assertIn('<a href="/quota" aria-current=page aria-label="额度">', h)
        self.assertNotIn('<a href="/" aria-current=page', h)
        self.assertIn('<a href="/quota" aria-label="额度">', nav.tabs("/"))

    def test_quota_in_speculation_and_prefetch_lists(self):
        self.assertIn('"/quota"', nav.SPEC)
        self.assertIn('"/quota"', nav.PREFETCH)

    def test_quota_touch_prefetch_fires_once(self):
        js = nav.PREFETCH.removeprefix("<script>").removesuffix("</script>")
        check = """
const assert=require("assert"),vm=require("vm"),handlers={},calls=[];
const ctx={location:{pathname:"/"},Date:{now:()=>0},
 document:{addEventListener:(k,f,o)=>{handlers[k]={f,o}}},
 fetch:(u,o)=>{calls.push([u,o.credentials]);return Promise.resolve({})}};
vm.runInNewContext(JS,ctx);
handlers.touchstart.f({target:{closest:s=>s===".tn a"?{getAttribute:()=>"/quota"}:null}});
assert.deepStrictEqual(calls,[["/quota","same-origin"]]);
""".replace("JS", json.dumps(js))
        r = subprocess.run(["node", "--unhandled-rejections=strict", "-e", check], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
