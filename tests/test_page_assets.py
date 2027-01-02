"""大块样式/脚本单独成文件：只引用浏览器存过的、顺序与属性不变、令牌不外泄、重启后还取得到、开关一关逐字节还原。"""
import gzip
import hashlib
import http.client
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from tests.feature_file import has
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import mirror_server as srv
import tower_app.features.web.chat.mirror_sessions as sess
from tests import test_mirror_part_nonav as N
from tower_app.features.web.core import mirror_plugins, page_assets as pa

BIG = "/*大*/" + "".join(f".a{hashlib.md5(str(i).encode()).hexdigest()}{{color:red}}" for i in range(pa.MIN // 40))  # 不好压缩，压完仍超过 1KB
JS = "/*脚本*/" + "x();" * (pa.MIN // 3)
DOC = ('<!doctype html><html><head><meta charset="utf-8"><script>first()</script>'
       f'<style id="tokens">{BIG}</style><script id="rt" data-csrf="t">{JS}</script><style>b{{}}</style></head>'
       f'<body data-csrf="tok-1"><script>{JS}//2</script><p>正文</p></body></html>')
TAG = re.compile(r'<link rel="stylesheet"((?: [\w-]+="[^"]*")*) href="(/_a/\w+\.css)">|<script((?: [\w-]+="[^"]*")*) src="(/_a/\w+\.js)"></script>')


HELPER = re.compile(r'<script id="tn-assets">.*?</script>', re.S)


class Every:
    """浏览器什么都存过。"""

    def __contains__(self, _):
        return True


def names(text):
    return [m[2] or m[4] for m in TAG.finditer(text)]


def missing(text):
    return json.loads(re.search(r"var L=(\[.*?\])", HELPER.search(text)[0])[1])


def back(text):
    """把外置的块按文件内容放回去，再去掉附带的小段脚本，应与原文逐字相同。"""
    def fill(m):
        kind, attrs, url = ("style", m[1], m[2]) if m[2] else ("script", m[3], m[4])
        return f"<{kind}{attrs}>{gzip.decompress(pa.get(url)[0]).decode()}</{kind}>"
    return TAG.sub(fill, HELPER.sub("", text, count=1).replace(pa.SETTLE, "", 1))


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="tower-test-assets-")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"TOWER_PAGE_ASSETS_DIR": tmp.name, "TOWER_PAGE_ASSETS": "1"})
        env.start()
        self.addCleanup(env.stop)
        pa.reset()
        self.addCleanup(pa.reset)


class TestCut(Base):
    def test_first_visit_keeps_everything_inline_and_lists_what_to_store(self):
        out = pa.cut(DOC, "/s", "tok-1")
        self.assertEqual(names(out), [])
        self.assertEqual(HELPER.sub("", out, count=1), DOC, "除了那段小脚本，和以前逐字相同")
        self.assertEqual(missing(out), names(pa.cut(DOC, "/s", "tok-1", Every())))
        self.assertTrue(all(pa.get(u) for u in missing(out)))

    def test_only_stored_blocks_are_referenced(self):
        want = missing(pa.cut(DOC, "/s", ""))
        out = pa.cut(DOC, "/s", "", {want[0][4:12], want[2][4:12]})
        self.assertEqual(names(out), [want[0], want[2]])
        self.assertEqual(missing(out), [want[1]])
        self.assertEqual(back(out), DOC)
        # 上新版只改了一块：只有那块重新内联
        new = pa.cut(DOC.replace("/*大*/", "/*改*/"), "/s", "", {u[4:12] for u in want})
        self.assertEqual(names(new), want[1:])
        self.assertEqual(len(missing(new)), 1)

    def test_blocks_move_out_in_place_and_come_back_identical(self):
        out = pa.cut(DOC, "/s", "tok-1", Every())
        self.assertEqual(len(names(out)), 3)
        self.assertEqual(missing(out), [])
        self.assertLess(len(HELPER.sub("", out)), 700)
        self.assertIn('<link rel="stylesheet" id="tokens" href="/_a/', out)
        self.assertRegex(out, r'<script id="rt" data-csrf="t" src="/_a/\w+\.js"></script>')
        self.assertIn("<script>first()</script>", out, "小块不动")
        self.assertIn("<style>b{}</style>", out)
        self.assertEqual(back(out), DOC)
        self.assertTrue(out.startswith('<!doctype html><html><head><script id="tn-assets">'), "兜底要先于第一个文件")
        self.assertLess(out.rindex("<link"), out.index(pa.SETTLE))

    def test_same_content_same_name_changed_content_new_name(self):
        one, two = pa.cut(DOC, "/s", "", Every()), pa.cut(DOC.replace("正文", "别的"), "/todo", "", Every())
        self.assertEqual(names(one), names(two))
        three = names(pa.cut(DOC.replace("/*大*/", "/*改*/"), "/s", "", Every()))
        self.assertNotEqual(names(one)[0], three[0])
        self.assertEqual(names(one)[1:], three[1:], "只有改过的那块换名")

    def test_token_and_unknown_attributes_stay_inline(self):
        secret = DOC.replace("/*脚本*/", 'var T="tok-1";', 1)
        out = pa.cut(secret, "/s", "tok-1", Every())
        self.assertIn('var T="tok-1"', out)
        self.assertFalse([p for p in self.dir.iterdir() if b"tok-1" in gzip.decompress(p.read_bytes())])
        for attr in (' type="application/json" id="dd"', ' type="module"', ' src="/x.js"', " nonce=1", ' media="print"'):
            kind = "style" if "media" in attr else "script"
            doc = f"<html><head></head><body><{kind}{attr}>{JS}</{kind}></body></html>"
            self.assertEqual(pa.cut(doc, "/s", "", Every()), doc, attr)

    def test_other_pages_and_fragments_untouched(self):
        for path in ("/f/报关/x.html", "/v/1/a.html", "/radar/report", "/task/site/", "/share/abc", "/session-file/x", "/s/w1:p1/m", "/docs/m"):
            self.assertEqual(pa.cut(DOC, path, "", Every()), DOC, path)
        piece = f"<div><style>{BIG}</style></div>"
        self.assertEqual(pa.cut(piece, "/s", "", Every()), piece)
        for path in ("/s", "/", "/s/w1%3Ap1", "/s/w1:p1", "/s/w1%3Ap1/a/abc1", *(["/steward", "/steward/life"] if has("steward") else []), "/todo", "/docs", "/docs/r", "/b", *(["/c"] if has("company") else [])):
            self.assertEqual(len(names(pa.cut(DOC, path, "", Every()))), 3, path)

    def test_markup_inside_a_script_or_attribute_is_not_a_block(self):
        inner = f"<script>var h='<style>{BIG}<\\/style>';</script>"
        out = pa.cut(f"<html><head></head><body>{inner}</body></html>", "/s", "", Every())
        self.assertNotIn("<link", out)
        quoted = f'<html><head></head><body><iframe srcdoc="<style>{BIG}</style>"></iframe></body></html>'
        self.assertEqual(pa.cut(quoted, "/s", "", Every()), quoted)

    def test_switch_off_is_byte_identical(self):
        with mock.patch.dict(os.environ, {"TOWER_PAGE_ASSETS": "0"}):
            self.assertIs(pa.cut(DOC, "/s", "", Every()), DOC)
        self.assertEqual(list(self.dir.iterdir()), [])


class TestStore(Base):
    def url(self):
        return names(pa.cut(DOC, "/s", "", Every()))[0]

    def test_survives_restart(self):
        url = self.url()
        pa.reset()  # 等于重启：内存全空，只剩盘上的
        data, kind = pa.get(url)
        self.assertEqual(gzip.decompress(data).decode(), BIG)
        self.assertEqual(kind, "text/css; charset=utf-8")

    def test_bad_names_and_damaged_file(self):
        url = self.url()
        for bad in ("/_a/../x.css", "/_a/zz.css", "/_a/", url + "x", url.replace(".css", ".js"), "/_a/" + "0" * 20 + ".css"):
            self.assertIsNone(pa.get(bad), bad)
        good = (self.dir / url[4:]).read_bytes()
        for bad in (b"broken", good[:len(good) // 2], good[:12] + b"\xff" * 20 + good[32:], gzip.compress("别的内容".encode())):
            pa.reset()
            (self.dir / url[4:]).write_bytes(bad)
            self.assertIsNone(pa.get(url), "写坏的文件当没有")
        self.assertEqual(self.url(), url)
        pa.reset()
        self.assertEqual(gzip.decompress(pa.get(url)[0]).decode(), BIG, "下次出页面时补好")

    def test_unwritable_dir_keeps_inline(self):
        with mock.patch.dict(os.environ, {"TOWER_PAGE_ASSETS_DIR": "/dev/null/x"}), mock.patch.object(pa.fail_log, "note") as note:
            self.assertEqual(pa.cut(DOC, "/s", "", Every()), DOC)
        self.assertTrue(note.called, "存不下要留痕")

    def test_failed_writes_leave_nothing_and_do_not_use_up_the_budget(self):
        with mock.patch.object(pa, "BUDGET", 4), mock.patch.object(pa.fail_log, "note"):
            with mock.patch.object(pa.safe_save.os, "replace", side_effect=OSError("盘满")):
                for _ in range(5):
                    self.assertEqual(names(pa.cut(DOC, "/s", "", Every())), [])
            self.assertEqual(list(self.dir.iterdir()), [], "没写成的不留下")
            self.assertEqual(len(names(pa.cut(DOC, "/s", "", Every()))), 3, "盘好了马上恢复")

    def test_total_size_is_capped(self):
        now = time.time()
        for i in range(6):
            p = self.dir / (str(i) * 20 + ".js")
            p.write_bytes(b"x" * 100)
            os.utime(p, (now - i * 60, now - i * 60))
        with mock.patch.object(pa, "LIMIT", 350):
            pa.prune()
        self.assertEqual(sorted(p.name[0] for p in self.dir.iterdir()), ["0", "1", "2"], "超了先删最旧的")

    def test_prune_drops_old_unused_only(self):
        used = self.dir / self.url()[4:]
        old, new = self.dir / ("1" * 20 + ".js"), self.dir / ("2" * 20 + ".js")
        for p in (old, new):
            p.write_bytes(b"x")
        other = self.dir / "别人的.txt"
        other.write_text("x")
        long_ago = time.time() - pa.KEEP - 60
        for p in (old, used, other):
            os.utime(p, (long_ago, long_ago))
        pa.prune()
        self.assertFalse(old.exists())
        self.assertTrue(new.exists() and used.exists() and other.exists(), "在用的、别人的都不删")

    def test_blocks_that_keep_changing_stop_making_files(self):
        with mock.patch.object(pa, "BUDGET", 5):
            for i in range(12):
                pa.cut(DOC.replace("/*大*/", f"/*{i}*/"), "/s", "")
        self.assertLessEqual(len(list(self.dir.iterdir())), 5)
        self.assertEqual(len(names(pa.cut(DOC.replace("/*大*/", "/*0*/"), "/s", "", Every()))), 3, "已有的照用")


class TestSessionPage(Base):
    def page(self, pid):
        rows = [N._pane("w1:p1", "线1"), N._pane("w1:p2", "线2")]
        with mock.patch.object(sess, "sessions", return_value=[("W1", rows)]), \
             mock.patch.object(sess, "transcript_path", return_value=None), \
             mock.patch.object(sess.mirror_wait, "token", return_value="t1"), \
             mock.patch.object(sess.mirror_wait, "statuses", return_value={}):
            return sess.page(pid, "tk")

    def test_sessions_and_list_share_every_file(self):
        got = [names(pa.cut(self.page(pid), "/s", "tk", Every())) for pid in ("w1:p1", "w1:p2", None)]
        self.assertGreater(len(got[0]), 10)
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[0], got[2])

    def test_main_script_reads_its_own_session_from_the_page(self):
        doc = self.page("w1:p2")
        self.assertIn('id="main" data-pid="w1:p2"', doc)
        self.assertNotIn("__PID__", doc)
        script = max(re.findall(r"<script[^>]*>(.*?)</script>", doc, re.S), key=len)
        self.assertNotIn("w1:p2", script)


class TestServer(Base):
    """真起服务：出口、文件路由、公网令牌、退回内联。"""

    def setUp(self):
        super().setUp()
        key = self.dir.parent / (self.dir.name + ".key")
        key.write_text("k" * 32)
        self.addCleanup(key.unlink)
        env = mock.patch.dict(os.environ, {"TOWER_MIRROR_KEY_FILE": str(key)})
        env.start()
        self.addCleanup(env.stop)
        page = mock.patch.object(sess, "page", return_value=DOC.replace("tok-1", srv.csrf("k" * 32)))
        page.start()
        self.addCleanup(page.stop)
        self.server = srv.Server(("127.0.0.1", 0), srv.Handler)
        self.port = self.server.server_address[1]
        self.server.hosts = {f"127.0.0.1:{self.port}"}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, method="GET", **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        c.request(method, path, headers={k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, body

    def cookie(self, body):
        return pa.COOKIE + "=" + ".".join(u[4:12] for u in missing(body))

    def test_first_page_then_file_then_short_page(self):
        code, head, body = self.ask("/s")
        self.assertEqual(code, 200)
        self.assertEqual(head["cache-control"], "private, max-age=5", "页面本身仍不长存")
        self.assertIn("x-tower-mirror-version", head)
        first = body.decode()
        self.assertEqual(names(first), [])
        self.assertGreaterEqual(len(missing(first)), 3)  # 页面自己的 3 块，外加出口统一注入的提醒脚本
        url = next(u for u in missing(first) if u.endswith(".css"))
        code, head, data = self.ask(url, Accept_Encoding="gzip")
        self.assertEqual((code, head["content-type"], head["content-encoding"]), (200, "text/css; charset=utf-8", "gzip"))
        self.assertEqual(head["cache-control"], "private, max-age=31536000, immutable")
        self.assertEqual((head["x-content-type-options"], head["vary"]), ("nosniff", "Accept-Encoding"))
        self.assertGreater(len(data), 1024)
        self.assertNotIn("x-tower-mirror-version", head, "存久了的旧版本号会让页面以为服务换了版本、自己刷新")
        self.assertEqual(gzip.decompress(data).decode(), BIG)
        code, head, data = self.ask(url)
        self.assertNotIn("content-encoding", head)
        self.assertEqual(data.decode(), BIG)
        self.assertEqual(self.ask(url, "HEAD", Accept_Encoding="gzip")[::2], (200, b""))
        code, head, _ = self.ask("/_a/" + "0" * 20 + ".css")
        self.assertEqual((code, head["cache-control"]), (404, "no-store"), "取不到不能被长存")
        second = self.ask("/s", Cookie="a=1; " + self.cookie(first) + "; b=2")[2].decode()
        self.assertEqual((names(second), missing(second)), (missing(first), []))
        self.assertLess(len(second), len(first) - 3 * pa.MIN + 1024, "至少省下存过的三大块")

    def test_script_reload_in_webkit_gets_the_whole_page(self):
        full = self.cookie(self.ask("/s")[2].decode())
        ask = lambda **h: self.ask("/s", Cookie=full, **h)[2].decode()
        safari, chrome = "Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Version/26.0 Safari/604.1", "Mozilla/5.0 AppleWebKit/537.36 Chrome/140.0 Safari/537.36"
        got = ask(User_Agent=safari, Cache_Control="max-age=0")
        self.assertNotIn("/_a/", got, "整页给一次，存过的不用再存")
        self.assertIn(BIG, got)
        self.assertTrue(names(ask(User_Agent=safari)))
        self.assertTrue(names(ask(User_Agent=chrome, Cache_Control="max-age=0")))

    def test_odd_cookies_mean_nothing_stored(self):
        full = self.cookie(self.ask("/s")[2].decode())
        for bad in ("x" + full, full.replace("=", "=<"), pa.COOKIE + "=", pa.COOKIE + "=" + "a" * 5000):
            self.assertEqual(names(self.ask("/s", Cookie=bad)[2].decode()), [], bad[:40])

    def test_public_page_carries_no_token(self):
        """插件的公开页谁都能打开，回包里不能带本机页面用的令牌。"""
        one = mirror_plugins.Plugin(id="pub", name="公开", public=mirror_plugins.Public("/pub", "web:g"))
        give = lambda _plugin, _call, handler: handler.reply(200, "<html><head></head><body>公开</body></html>", inject_ui=False)
        self.assertIn("x-tower-csrf", self.ask("/s")[1])
        with mock.patch.object(mirror_plugins, "PUBLIC", (("/pub", one, one.public),)), mock.patch.object(mirror_plugins, "on", return_value=True), \
                mock.patch.object(mirror_plugins, "run", side_effect=give):
            code, head, body = self.ask("/pub/a")
        self.assertEqual((code, "公开" in body.decode()), (200, True))
        self.assertNotIn("x-tower-csrf", head)

    def test_public_request_without_token_gets_404(self):
        url = missing(self.ask("/s")[2].decode())[0]
        with mock.patch.object(srv.tunnel_auth, "gate", return_value=False):
            self.assertEqual(self.ask(url)[0], 404)
        self.assertEqual(self.ask(url, Host="evil.example")[0], 404)


if __name__ == "__main__":
    unittest.main()
