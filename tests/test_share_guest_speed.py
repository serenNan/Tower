"""访客分享页首屏：对话随页面一起到、加载中/没取到/真没有三种说法分清、大块拆成只认本分享令牌的缓存文件、主人专用插件不下发。"""
import gzip
import json
import re
import unittest
from unittest import mock

from tests.test_share_sandbox import Base, FakeSess, Resp, FakeHandler
from tests.test_share_ui import MINE, OTHER, SHARE, run_shim
from tests import jsguard
import tower_app.features.web.chat.mirror_sessions as real
import tower_app.features.web.chat.mirror_sessions_ui as ui
from tower_app.features.web.core import mirror_plugins as plugins
from tower_plugins.share import guest_assets, guest_page, sandbox_http as sb, store

LOADING, EMPTY = "正在加载对话…", "（还没有对话文字）"
ASSET = re.compile(r'<script[^>]* src="(/share/[^"]+/_a/[0-9a-f]{20}\.js)"')


def native(tok="SHARE-CSRF", guest=True):
    with mock.patch.object(real, "sessions", return_value=[("g", [MINE, OTHER])]), mock.patch.object(real, "_enrich"), mock.patch.object(real.mc, "warm"), \
            mock.patch.object(real.mirror_pins, "load", return_value=[]):
        return real.page("w1:p1", tok, False, guest=guest)


class RealPage(FakeSess):
    def page(self, pid, tok, emb=False, guest=False):
        return native(tok)


class Speed(Base):
    def setUp(self):
        super().setUp()
        guest_assets.reset()
        self.addCleanup(guest_assets.reset)
        self.sess = RealPage(self.pane)

    def body(self, page):
        return page.split("<body", 1)[1]

    def test_first_page_already_carries_the_sanitized_conversation(self):
        _, tok = self.share()
        feed = self.get(f"/share/{tok}/s/m")[0].json()
        t = self.get(f"/share/{tok}")[0].text
        chat = self.body(t).split('id="chat"', 1)[1]
        for m in feed["msgs"]:
            self.assertIn(m["html"], chat)
        self.assertNotIn(LOADING + "</div>", chat)
        block = re.search(r'id="share-first">(.*?)</script>', t, re.S)[1]
        self.assertEqual(json.loads(block)["msgs"], feed["msgs"])  # 与访客自己取的那份同一条净化的路
        self.assertNotIn("<", block)
        for leak in ("别的会话", "w9:p9", "hunter2", "/Users/tester"):
            self.assertNotIn(leak, t)
        self.assertLess(t.index('id="share-first"'), t.index("window.__shBoot&&__shBoot()"))
        self.assertLess(t.index("window.__shBoot&&__shBoot()"), ASSET.search(t).start())  # 都赶在大脚本前面

    def test_text_that_looks_like_a_script_tag_never_gets_the_nonce(self):
        first = json.dumps({"msgs": [{"id": "a", "html": '<div data-id="a"><script>x()</script></div>'}]})
        t = guest_page.build(native(), SHARE, "SHARE-CSRF", "n0nce", first=first)
        self.assertIn("<script>x()</script>", t)

    def test_loading_and_empty_are_told_apart(self):
        _, tok = self.share()
        self.feed["msgs"] = []
        self.assertIn(EMPTY + "</div>", self.body(self.get(f"/share/{tok}")[0].text))
        for broken in ({"side_effect": OSError("x")}, {"return_value": (502, "bad", "text/plain", [])}, {"return_value": (200, '{"msgs":null}', "application/json", [])}):
            with mock.patch.object(sb.sandbox_proxy, "get", **broken), mock.patch.object(sb.fail_log, "note"):
                r = self.get(f"/share/{tok}")[0]
            self.assertEqual(r.code, 200)
            self.assertIn(f">{LOADING}</div>", self.body(r.text))
            self.assertNotIn(EMPTY + "</div>", self.body(r.text))

    def test_big_scripts_are_cached_files_only_this_share_can_fetch(self):
        share, tok = self.share()
        t = self.get(f"/share/{tok}")[0].text
        self.assertLess(len(self.body(t)), 60000)  # 大脚本不再写在页面里
        url = ASSET.search(t)[1]
        r, h = self.get(url, headers={"Accept-Encoding": "gzip, br"})
        self.assertEqual((r.code, r.headers["Content-Encoding"]), (200, "gzip"))
        self.assertIn("immutable", r.headers["Cache-Control"])
        self.assertIn("private", r.headers["Cache-Control"])
        js = gzip.decompress(h.wfile.getvalue()).decode()
        self.assertIn("function mount()", js)
        self.assertNotIn(sb.csrf_for(share), js)
        self.assertEqual(self.get(url)[0].text, js)  # 不认压缩的给原文
        name = url.rsplit("/", 1)[1]
        for bad in (f"/share/{tok}/_a/{'0' * 20}.js", f"/share/{tok}/_a/../{name}", f"/share/{tok}/_a/{name}/x", f"/share/{'z' * 40}/_a/{name}"):
            self.assertEqual(self.get(bad)[0].code, 404, bad)
        sb.reset_limits()
        guest_assets.reset()  # 服务重启：手上是空的，补做一遍仍取得到
        self.assertEqual(self.get(url)[0].text, js)
        store.revoke_share(share["id"])
        self.assertEqual(self.get(url)[0].code, 404)

    def test_styles_are_inline_first_and_a_file_once_the_browser_has_them(self):
        _, tok = self.share()
        t = self.get(f"/share/{tok}")[0].text
        names = re.search(r'name="share-keep" content="([^"]+)"', t)[1].split(" ")
        self.assertNotIn('rel="stylesheet" href="/share/', t)
        have = {"Cookie": "a=1; sh_a=" + ".".join(n[:8] for n in names)}
        t2 = self.get(f"/share/{tok}", headers=have)[0].text
        for n in names:
            self.assertIn(f'<link rel="stylesheet" href="/share/{tok}/_a/{n}">', t2)
            self.assertIn("{", self.get(f"/share/{tok}/_a/{n}")[0].text)
        self.assertNotIn("share-keep\" content", t2)
        self.assertLess(len(t2), len(t) / 3)
        self.assertNotIn('a[href="/docs"]', t + self.get(f"/share/{tok}/_a/{names[0]}")[0].text)

    def test_page_and_feed_are_compressed_when_the_browser_can(self):
        _, tok = self.share()
        self.feed["msgs"] = self.feed["msgs"] * 8
        for path in (f"/share/{tok}", f"/share/{tok}/s/m"):
            r, h = self.get(path, headers={"Accept-Encoding": "gzip"})
            self.assertEqual(r.headers.get("Content-Encoding"), "gzip", path)
            self.assertEqual(int(r.headers["Content-Length"]), len(h.wfile.getvalue()))
            self.assertIn(b"msgs", gzip.decompress(h.wfile.getvalue()))
            self.assertNotIn("Content-Encoding", self.get(path)[0].headers)


class OwnerOnly(unittest.TestCase):
    def test_owner_only_plugins_are_left_out_for_guests_only(self):
        off = {p.id for p in plugins.ALL if not p.guest}
        self.assertLessEqual({"bookmarks", "sidechat", "chat_search", "prompt_opt", "quota", "sleep"}, off)
        self.assertFalse(off & {"share", "docs", "git_changes", "task_list", "tool_summary"})  # 访客看得到、用得上的留着
        for hook, build in (("chat.js", ui.page_js), ("chat.css", ui.page_css)):
            rows = {pid: s for pid, s in plugins.ask_all(hook) if s}
            for pid, s in rows.items():
                self.assertIn(s, build(), pid)
                (self.assertNotIn if pid in off else self.assertIn)(s, build(True), pid)

    def test_guest_script_calls_nothing_that_was_left_out(self):
        lost = set(jsguard.undefined_calls(ui.page_js(True))) - set(jsguard.undefined_calls(ui.page_js()))
        self.assertEqual(lost, set())

    def test_manifest_field_must_be_a_boolean(self):
        base = {"id": "p1", "name": "P", "api": 1}
        self.assertTrue(plugins.parse("p1", base).guest)
        self.assertFalse(plugins.parse("p1", {**base, "guest": False}).guest)
        with self.assertRaises(plugins.Bad):
            plugins.parse("p1", {**base, "guest": "no"})


class Shim(unittest.TestCase):
    """外壳脚本：首份对话只交一次、三种说法、失败给重试。"""
    DOM = r"""
var hint={textContent:'正在加载对话…',children:[],appendChild:function(b){this.children.push(b)}},has=false,events=[],reloaded=0;
var chat={querySelector:function(s){return s==='[data-id]'?(has?{}:null):hint},appendChild:function(){},scrollHeight:9};
var first=null;document.getElementById=function(i){return i==='chat'?chat:i==='share-first'?first:null};
document.createElement=function(){return {addEventListener:function(n,f){this.click=f},setAttribute:function(){}}};
window.dispatchEvent=function(e){events.push(e.type)};global.Event=function(t){this.type=t};global.CustomEvent=function(t){this.type=t};
location.reload=function(){reloaded++};document.body.classList={add(){},remove(){}};document.querySelector=function(){return null};
var wait=function(){return new Promise(function(r){setTimeout(r,20)})};
"""

    def run_(self, reply, body):
        prog = self.DOM + body
        with mock.patch.object(guest_page, "SHARE_SHIM_JS", "var seq,net=[],due={},_st=setTimeout;setTimeout=function(f,n){if(n>1000){due[n]=f;return 0}return _st(f,n)};function J(o,s){return new Response(JSON.stringify(o),{status:s||200})}window.fetch=function(u){net.push(u);return (" + reply + ")(u)};" + guest_page.SHARE_SHIM_JS):
            return run_shim("(async function(){" + prog + "})().then(function(){console.log(JSON.stringify(R))});R=0;process.on('exit',function(){});var _l=console.log;var n=0;console.log=function(x){if(n++)_l(x)};")

    def test_first_batch_is_served_from_the_page_then_the_network(self):
        got = self.run_("function(){return Promise.resolve(J({msgs:[]}))}",
                        "net.length=0;first={textContent:'{\"msgs\":[{\"id\":\"a\"}],\"tok\":\"t\"}',remove:function(){first=null}};"
                        "var d=await (await fetch('/s/w1/m')).json();await fetch('/s/w1/m?wait=20&since=t');out([d.msgs.length,net])")
        self.assertEqual(got, [1, ["/share/TOK/s/m?wait=20&since=t"]])

    def test_failures_say_why_and_offer_a_retry_that_recovers(self):
        for reply, words in (("function(){return Promise.reject(new TypeError('x'))}", "网络断了"), ("function(){return Promise.resolve(J({},502))}", "服务暂时没有回应"),
                             ("function(){return Promise.resolve(J({},410))}", "已失效")):
            got = self.run_(reply, "try{await fetch('/s/w1/m')}catch(e){}await wait();var b=hint.children[0],t=hint.textContent;b.click();out([t,b.textContent,hint.textContent,events,reloaded])")
            self.assertIn(words, got[0])
            self.assertEqual(got[1:], ["重试", LOADING, ["online"], 0])

    def test_a_failure_clears_itself_on_the_next_successful_poll(self):
        """空会话断一次网、刚建好还没记录的会话：恢复后不用手点，也不留着过时的话。"""
        for start, later, want in (("{msgs:[]}", "{status:'x'}", EMPTY), ("{msgs:null}", "{msgs:[]}", EMPTY), ("{msgs:null}", "{status:'x'}", "还没有对话记录，有了会自动出现")):
            got = self.run_("function(){return seq.shift()()}",
                            "seq=[function(){return Promise.resolve(J(" + start + "))},function(){return Promise.reject(new TypeError('x'))},function(){return Promise.resolve(J(" + later + "))}];"
                            "await fetch('/s/w1/m');await wait();try{await fetch('/s/w1/m?since=t')}catch(e){}var mid=hint.textContent;await fetch('/s/w1/m?since=t');await wait();out([mid,hint.textContent])")
            self.assertEqual(got, ["网络断了，对话没取到", want])

    def test_page_copy_is_dropped_once_something_newer_arrived(self):
        got = self.run_("function(){return Promise.resolve(J({msgs:[{id:'b'}]}))}",
                        "net.length=0;first={textContent:'{\"msgs\":[{\"id\":\"a\"}]}',remove:function(){first=null}};var id=async function(u){return (await (await fetch(u)).json()).msgs[0].id};"
                        "var a=[await id('/s/w1/m'),await id('/s/w1/m')];await id('/s/w1/m?since=t');await wait();a.push(await id('/s/w1/m'));out([a,net.length])")
        self.assertEqual(got, [["a", "a", "b"], 2])

    def test_a_page_that_never_finishes_says_so_and_clears_itself_when_the_script_arrives(self):
        got = self.run_("function(){return new Promise(function(){})}",
                        "await 0;due[12000]();var a=[hint.textContent,hint.children[0].textContent];hint.children[0].click();fetch('/s/w1/m');out([a,reloaded,hint.textContent])")
        self.assertEqual(got, [["网络有点慢，页面还没加载完", "重新加载"], 1, LOADING])

    def test_aborted_poll_is_not_a_failure_and_existing_messages_stay(self):
        abort = "function(){return Promise.reject(Object.assign(new Error('x'),{name:'AbortError'}))}"
        self.assertEqual(self.run_(abort, "try{await fetch('/s/w1/m')}catch(e){}out(hint.textContent)"), LOADING)
        got = self.run_("function(){return Promise.resolve(J({},502))}", "has=true;await fetch('/s/w1/m');out([hint.textContent,hint.children.length])")
        self.assertEqual(got, [LOADING, 0])

    def test_only_a_really_empty_session_says_there_is_no_conversation(self):
        for data, want in (("{msgs:[]}", EMPTY), ("{msgs:null}", "还没有对话记录，有了会自动出现"), ("{status:'x'}", LOADING)):
            got = self.run_("function(){return Promise.resolve(J(" + data + "))}", "await fetch('/s/w1/m');await wait();out(hint.textContent)")
            self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
