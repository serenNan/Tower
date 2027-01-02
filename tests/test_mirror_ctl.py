"""对话页新功能（服务端）：PWA、图片、翻页、活动行、停止、遮账密、列表摘要。复用 test_mirror_server 的假服务。"""
import base64, http.client, json, re, sys, unittest
from unittest import mock

from tests import test_mirror_server as T
import tower_app.features.web.chat.mirror_act as mirror_act
import tower_app.features.web.chat.mirror_img as mirror_img
import tower_app.features.web.core.mirror_routes_s as routes_s
import mirror_server as srv

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nxx").decode()


class Ctl(T.TestSessionsPage):
    def setUp(self):
        super().setUp()
        self.f = next(self.tmp.rglob("s1.jsonl"))

    def put(self, o):
        with open(self.f, "a") as fh:
            fh.write(json.dumps(o) + "\n")

    def say(self, role, text, ts):
        self.put({"type": role, "message": {"role": role, "content": [{"type": "text", "text": text}] if role == "assistant" else text}, "timestamp": ts})

    def feed(self, q=""):
        code, body, _ = self.req("GET", "/s/w1%3Ap1/m" + q)
        self.assertEqual(code, 200)
        return json.loads(body)

    def post(self, path, body="{}", token="ok", origin="ok"):
        c = http.client.HTTPConnection(self.host, timeout=5)
        h = {"Content-Type": "application/json", "Origin": "http://" + self.host if origin == "ok" else origin}
        if token:
            h["X-Board-Token"] = srv.csrf(T.KEY) if token == "ok" else token
        c.request("POST", path, body=body, headers=h)
        r = c.getresponse()
        out = r.status, r.read().decode()
        c.close()
        return out


class TestPwa(Ctl):
    def test_routes(self):
        code, body, r = self.req("GET", "/manifest.webmanifest")
        m = json.loads(body)
        self.assertEqual((code, m["short_name"], m["display"], m["start_url"]), (200, "Tower", "standalone", "/s"))  # 主屏打开默认进会话
        self.assertEqual(m["icons"][0]["sizes"], "180x180")
        for p in ("/apple-touch-icon.png", "/icon-512.png"):
            code, _, r = self.req("GET", p)
            self.assertEqual((code, r.getheader("Content-Type")), (200, "image/png"))

    def test_png_valid(self):
        """图标必须是能解码的 PNG：CRC 对、zlib 能解开、像素数据长度对（iOS/Chrome 解不开会显示破图）。"""
        import struct, zlib
        for path, n in (("/apple-touch-icon.png", 180), ("/icon-512.png", 512)):
            c = http.client.HTTPConnection(self.host)
            c.request("GET", path)
            d = c.getresponse().read()
            self.assertEqual(d[:8], b"\x89PNG\r\n\x1a\n")
            i, idat, w = 8, b"", None
            while i < len(d):
                ln, t = struct.unpack(">I4s", d[i:i + 8])
                body = d[i + 8:i + 8 + ln]
                self.assertEqual(struct.unpack(">I", d[i + 8 + ln:i + 12 + ln])[0], zlib.crc32(t + body) & 0xffffffff)
                w = struct.unpack(">II", body[:8]) if t == b"IHDR" else w
                idat += body if t == b"IDAT" else b""
                i += 12 + ln
            self.assertEqual(w, (n, n))
            self.assertEqual(len(zlib.decompress(idat)), n * (n * 3 + 1))

    def test_head_tags_on_pages(self):
        for p in ("/s/w1%3Ap1", "/s", "/docs"):
            body = self.req("GET", p)[1]
            for t in ('rel="manifest"', 'rel="apple-touch-icon"', "apple-mobile-web-app-capable", "black-translucent", 'name="theme-color"'):
                self.assertIn(t, body, (p, t))
        self.tower_html = next(self.tmp.rglob("#8 y.html"))
        self.tower_html.write_text("<html><head></head><body>p</body></html>")
        self.assertIn('rel="manifest"', self.req("GET", "/f/tower/%238%20y.html")[1])  # 讲解页

    def test_home_screen_page_reaches_the_bottom(self):
        """从主屏图标打开时，iOS 先给一块少了状态栏那么高的画面，页面要到整屏高它才撑满；不要的话底部导航下面空一截。"""
        rule = "@media (display-mode:standalone),(display-mode:fullscreen){html{min-height:100vh}}"
        for p in ("/s/w1%3Ap1", "/s", "/docs"):
            self.assertTrue(rule in self.req("GET", p)[1], p)

    def test_other_methods_still_read_only(self):
        self.assertEqual(self.req("PUT", "/manifest.webmanifest")[0], 405)


class TestImages(Ctl):
    def add_img(self, ts="t5", media="image/png", data=PNG, wrap=False):
        blk = {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}
        if wrap:
            blk = {"type": "tool_result", "tool_use_id": "x", "content": [blk]}
        self.put({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "看图"}, blk] if not wrap else [blk]}, "timestamp": ts})

    def test_thumbnail_no_base64_no_data_id(self):
        self.add_img()
        d = self.feed()
        h = d["msgs"][-1]["html"]
        i = d["msgs"][-1]["id"]
        self.assertIn(f'src="/s/w1%3Ap1/img/{i}/0?s=1"', h)
        self.assertIn('loading="lazy"', h)
        self.assertNotIn(PNG, json.dumps(d))
        self.assertEqual(h.count(" data-id="), 1)  # .shot 上不带 data-id

    def test_serve_and_headers(self):
        self.add_img()
        i = self.feed()["msgs"][-1]["id"]
        first = self.req("GET", f"/s/w1%3Ap1/img/{i}/0")
        mirror_img._seen.clear()  # 第二次要从会话记录里取，两条路给的得一样
        code, body, r = self.req("GET", f"/s/w1%3Ap1/img/{i}/0")
        self.assertEqual((code, r.getheader("Content-Type")), (200, "image/png"))
        self.assertEqual(first[:2], (code, body))
        self.assertEqual(r.getheader("Cache-Control"), "private, max-age=604800, immutable")
        self.assertIn("img-src" in r.getheader("Content-Security-Policy") or "default-src 'self'", r.getheader("Content-Security-Policy"))
        self.assertEqual(self.req("GET", f"/s/w1%3Ap1/img/{i}/1")[0], 404)
        self.assertEqual(self.req("GET", "/s/w1%3Ap1/img/000000000000/0")[0], 404)
        self.assertEqual(self.req("GET", f"/s/w9%3Ap9/img/{i}/0")[0], 404)
        self.assertEqual(self.req("GET", f"/s/w1%3Ap1/img/{i}/../0")[0], 404)

    def test_small_copy_belongs_to_one_session(self):
        """窗口号会给新会话再用：小图认会话，不认窗口号，换了会话不能拿到上一个的图。"""
        self.add_img()
        i = self.feed()["msgs"][-1]["id"]
        asked = []
        with mock.patch.object(routes_s.small_img, "kept", lambda *key: asked.append(key)), \
                mock.patch.object(routes_s.small_img, "of_bytes", lambda data, *key: (b"small", "image/jpeg")):
            code, body, r = self.req("GET", f"/s/w1%3Ap1/img/{i}/0?s=1")
            self.assertEqual((code, body, r.getheader("Content-Type")), (200, "small", "image/jpeg"))
            self.assertNotEqual(self.req("GET", f"/s/w1%3Ap1/img/{i}/0")[1], "small")  # 点开看的是原图
        self.assertEqual(len(asked), 1)
        self.assertIn(self.f.stem, asked[0])  # 会话号

    def test_tool_result_image_only_bubble(self):
        self.add_img(ts="t6", wrap=True)
        d = self.feed()["msgs"][-1]
        self.assertIn('class="b ai', d["html"])
        self.assertEqual(self.req("GET", f"/s/w1%3Ap1/img/{d['id']}/0")[0], 200)

    def test_bad_media_and_too_big(self):
        self.add_img(ts="t7", media="image/svg+xml")
        self.assertNotIn("shots", self.feed()["msgs"][-1]["html"])
        self.add_img(ts="t8", data=base64.b64encode(b"x" * (10 * 1024 * 1024 + 8)).decode())
        i = self.feed()["msgs"][-1]["id"]
        self.assertEqual(self.req("GET", f"/s/w1%3Ap1/img/{i}/0")[0], 413)


class TestOlder(Ctl):
    def test_before_paging(self):
        for n in range(100):
            self.say("assistant", f"消息{n}", f"u{n:03d}")
        a = self.feed()
        self.assertEqual(len(a["msgs"]), 30)  # 首屏只给最近 30 条
        old = self.feed("?before=" + a["msgs"][0]["id"])
        self.assertEqual(len(old["msgs"]), 72)  # 总共 102 条
        self.assertFalse(old["more"])
        self.assertNotIn("side", old)
        ids = [m["id"] for m in old["msgs"]] + [m["id"] for m in a["msgs"]]
        self.assertEqual(len(set(ids)), 102)
        self.assertTrue(self.feed("?before=" + a["msgs"][0]["id"])["msgs"][-1]["id"] != a["msgs"][0]["id"])

    def test_before_more_and_unknown(self):
        for n in range(200):
            self.say("assistant", f"消息{n}", f"u{n:03d}")
        a = self.feed()
        o = self.feed("?before=" + a["msgs"][0]["id"])
        self.assertEqual((len(o["msgs"]), o["more"]), (80, True))
        code, body, _ = self.req("GET", "/s/w1:p1/m?before=" + "0" * 12)
        self.assertEqual(code, 409)  # 未知锚点显式要求重载，不能伪称历史到头。
        self.assertTrue(json.loads(body)["reload"])
        self.assertEqual(self.req("GET", "/s/w1:p1/m?before=zzz")[0], 400)


class TestActivityAndMask(Ctl):
    def test_activity_running(self):
        self.put({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "npm test password=hunter2"}}]}, "timestamp": "t9"})
        d = self.feed()
        self.assertEqual(d["act"], {"k": "正在执行命令", "v": "npm test password=***"})
        self.assertEqual(d["status"], "在跑")

    def test_activity_hidden_when_not_running(self):
        panes = json.loads(self.fake("pane"))
        panes["result"]["panes"][0]["agent_status"] = "done"
        spaces = self.fake("ws")
        with mock.patch.object(srv.sess.pb, "_herdr", lambda *a: json.dumps(panes) if a[0] == "pane" else spaces):
            self.assertIsNone(self.feed()["act"])

    def test_activity_not_in_chat_and_not_data_id(self):
        body = self.req("GET", "/s/w1%3Ap1")[1]
        self.assertIn('id="act"', body)
        chat = body[body.index('id="chat"'):body.index('id="act"')]
        self.assertNotIn('id="act"', chat)
        self.assertEqual(len(re.findall(r'<[^<>]* data-id="[^"\'+]+"', re.sub(r"<script.*?</script>", "", body, flags=re.S))), 2)

    def test_bubble_and_summary_masked(self):
        self.say("assistant", "这是 token=sk-secretvalue12345 和 密码：hunter2", "t9")
        d = self.feed()
        self.assertIn("hunter2", json.dumps(d, ensure_ascii=False))  # 展示原文（用户明确要求不隐藏）
        self.assertIn("secretvalue", json.dumps(d, ensure_ascii=False))
        self.assertIn('data-search="', d["side"])
        self.assertIn("token=sk-secretvalue12345", d["side"])  # 摘要同样展示原文（0cebc14）
        self.assertIn("hunter2", self.req("GET", "/s/w1%3Ap1")[1])

    def test_list_summary_and_no_ago(self):
        d = self.feed()
        self.assertIn('data-search="一号 · 答"', d["side"])
        self.assertNotIn("刚刚", d["side"])  # 左栏不再显示更新时间
        self.assertIn('class="tx"', d["side"])


class TestStop(Ctl):
    def run_ok(self, *a, **k):
        self.calls.append(a[0])
        return mock.Mock(returncode=0, stdout="", stderr="")

    def go(self, *a, **k):
        self.calls = []
        with mock.patch.object(mirror_act.subprocess, "run", self.run_ok):
            return self.post(*a, **k)

    def test_stop_working_sends_esc_only(self):
        self.assertEqual(self.go("/s/w1%3Ap1/stop"), (202, "已发送停止"))
        self.assertEqual(self.calls, [["herdr", "pane", "send-keys", "w1:p1", "esc"]])
        self.assertEqual(self.go("/s/w1%3Ap1/stop", "")[0], 202)  # 空 body 也行

    def test_rejections_send_nothing(self):
        P = "/s/w1%3Ap1/stop"
        for kw in ({"token": None}, {"token": "bad"}, {"origin": "http://evil.com"}):
            self.assertEqual(self.go(P, **kw)[0], 403, kw)
            self.assertEqual(self.calls, [])
        self.assertEqual(self.go(P, '{"n": 1}')[0], 400)
        self.assertEqual(self.go(P, "[]")[0], 400)
        self.assertEqual(self.go(P, "{" + " " * 70 + "}")[0], 400)  # >64 字节
        self.assertEqual(self.go("/s/w9%3Ap9/stop")[0], 404)
        self.assertEqual(self.go("/s/..%2f/stop")[0], 404)
        self.assertEqual(self.calls, [])

    def test_not_running_409(self):
        panes = json.loads(self.fake("pane"))
        panes["result"]["panes"][0]["agent_status"] = "blocked"
        spaces = self.fake("ws")
        with mock.patch.object(srv.sess.pb, "_herdr", lambda *a: json.dumps(panes) if a[0] == "pane" else spaces):
            self.assertEqual(self.go("/s/w1%3Ap1/stop")[0], 409)
        self.assertEqual(self.calls, [])

    def test_page_has_stop_ui_hidden_unless_running(self):
        body = self.req("GET", "/s/w1%3Ap1")[1]
        self.assertIn('id="stop"', body)
        self.assertNotIn('id="stop" hidden', body)
        self.assertIn('id="cfm" hidden', body)


if __name__ == "__main__":
    unittest.main()


class TestSubagentPages(Ctl):
    def setUp(self):
        super().setUp()
        self.sub = self.f.with_suffix("") / "subagents"
        self.sub.mkdir(parents=True)
        brief = "你是子代理，任务书很长：" + "细节说明。" * 40 + " password=hunter2"
        self.af = self.sub / "agent-a1b2c3d4e5.jsonl"
        self.af.write_text("".join(json.dumps(o) + "\n" for o in [
            {"type": "user", "isSidechain": True, "message": {"role": "user", "content": brief}, "timestamp": "a1"},
            {"type": "assistant", "isSidechain": True, "message": {"role": "assistant", "content": [{"type": "text", "text": "开始查"}]}, "timestamp": "a2"},
            {"type": "assistant", "isSidechain": True, "message": {"role": "assistant", "content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": "/x/a.py"}}]}, "timestamp": "a3"}]))
        (self.sub / "agent-a1b2c3d4e5.meta.json").write_text(json.dumps({"description": "查找调用方", "toolUseId": "tu1", "model": "claude-sonnet"}))
        self.A = "/s/w1%3Ap1/a/a1b2c3d4e5"

    def test_main_page_pill_and_sheet(self):
        body = self.req("GET", "/s/w1%3Ap1")[1]
        self.assertIn("⧉ Subagent · 1 个在跑", body)
        self.assertIn(f'href="{self.A}"', body)
        self.assertIn("查找调用方", body)
        chat = body[body.index('id="chat"'):body.index('id="latest"')]
        self.assertNotIn("细节说明", chat)  # subagent 对话不混进主对话
        self.assertEqual(len(re.findall(r'<[^<>]* data-id="[^"\'+]+"', re.sub(r"<script.*?</script>", "", body, flags=re.S))), 2)

    def test_feed_has_subs(self):
        d = self.feed()
        self.assertEqual(d["subs"]["pill"], "⧉ Subagent · 1 个在跑")
        self.assertIn("正在读文件：/x/a.py", re.sub(r"<[^>]+>", "", d["subs"]["list"]))  # 路径外面包了一层标记，访客页靠它摘掉；看画出来的字

    def test_no_subagents_hidden(self):
        import shutil
        shutil.rmtree(self.f.with_suffix(""))
        self.assertIsNone(self.feed()["subs"])
        self.assertIn('id="subs" hidden', self.req("GET", "/s/w1%3Ap1")[1])

    def test_agent_page_readonly_folded_masked(self):  # 名称沿用；展示原文，口径见 mirror_mask.display
        code, body, r = self.req("GET", self.A)
        self.assertEqual(code, 200)
        shown = re.sub(r"<script.*?</script>", "", body, flags=re.S)  # 脚本里会提到这些名字，只看真画出来的
        self.assertIn('id="chat"', shown)
        for no in ('id="say"', '<form class="say"', 'id="stop"', 'id="appr"', 'id="txt"'):
            self.assertNotIn(no, shown)
        self.assertIn('<a class="bk" href="/s/w1%3Ap1"', body)  # 二级页面：左上角「‹」回所属对话
        self.assertIn('class="tn sec"', body)
        self.assertIn('href="/s/w1%3Ap1"', body)
        self.assertIn('data-feed="/s/w1%3Ap1/a/a1b2c3d4e5/m"', body)
        self.assertIn("class=\"b me fold\"", body)  # 任务书折叠
        self.assertIn("展开全文", body)
        self.assertIn("开始查", body)
        self.assertIn("hunter2", body)
        self.assertIn("connect-src 'self'", r.getheader("Content-Security-Policy"))

    def test_agent_feed_polls_and_appends(self):
        code, body, _ = self.req("GET", self.A + "/m")
        d = json.loads(body)
        self.assertEqual((d["status"], d["act"]["k"]), ("在跑", "正在读文件"))
        self.assertEqual(len(d["msgs"]), 3)  # 含一个工具行
        self.assertNotIn("appr", d)
        with open(self.af, "a") as fh:
            fh.write(json.dumps({"type": "assistant", "isSidechain": True, "message": {"role": "assistant", "content": [{"type": "text", "text": "查完了"}]}, "timestamp": "a4"}) + "\n")
        self.assertEqual(len(json.loads(self.req("GET", self.A + "/m")[1])["msgs"]), 4)

    def test_agent_404s(self):
        for p in ("/s/w1%3Ap1/a/a999999999", "/s/w9%3Ap9/a/a1b2c3d4e5", "/s/w1%3Ap1/a/..%2f..%2fs1", "/s/w1%3Ap1/a/A1B2C3D4E5",
                  "/s/w1%3Ap1/a/a1b2c3d4e5/x", "/s/w1%3Ap1/a/a12"):
            self.assertEqual(self.req("GET", p)[0], 404, p)

    def test_agent_pages_have_no_post_route(self):
        for p in (self.A, self.A + "/m"):
            self.assertEqual(self.post(p)[0], 404, p)

    def test_older_in_agent(self):
        with open(self.af, "a") as fh:
            for n in range(100):
                fh.write(json.dumps({"type": "assistant", "isSidechain": True, "message": {"role": "assistant", "content": [{"type": "text", "text": f"步骤{n}"}]}, "timestamp": f"b{n:03d}"}) + "\n")
        d = json.loads(self.req("GET", self.A + "/m")[1])
        self.assertEqual(len(d["msgs"]), 80)
        o = json.loads(self.req("GET", self.A + "/m?before=" + d["msgs"][0]["id"])[1])
        self.assertEqual((len(o["msgs"]), o["more"]), (23, False))
