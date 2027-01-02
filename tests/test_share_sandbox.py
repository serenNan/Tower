"""分享会话访客入口单测：硬隔离、token 校验与限流、发送闸门、审批/直连投递、净化。herdr / 会话 / 投递全 mock。"""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tests.test_mirror_server import srv
import tower_app.features.web.core.mirror_tunnel_auth as tunnel_auth
from tower_app.features.web.chat import session_files
from tower_app.features.web.core.mirror_csp import CSP_BOARD, CSP_EMBED
from tower_plugins.share import api, guest_body, guest_feed, guest_page, guest_send, guest_status, masking, sandbox_http as sb, store

PUB = "abc-def.trycloudflare.com"
HOSTS = {"127.0.0.1:8792"}
SECRET_HTML = ('<div class="b ai" data-id="a1" data-raw="sk-ant-abcdef1234567890" data-send-text="password=hunter2">'
               '<div class="in"><p>key sk-ant-abcdef1234567890 and password: hunter2 at /Users/tester/Projects/Tower/x.py</p>'
               '<a href="/s/w1:p1/img/1">内部链接</a><img src="/i/secret.png"><script>alert(1)</script>'
               '<span onclick="evil()">ok</span></div></div>')
TOOL_HTML = '<div class="b tg" data-id="t1"><details class="tool"><summary>Bash</summary>cat /etc/passwd</details></div>'


class Headers(dict):
    def get(self, k, d=None):
        for key, v in self.items():
            if key.lower() == k.lower():
                return v
        return d


class Resp:
    def __init__(self, h):
        self.code = h.code
        self.headers = h.out_headers
        self.body = h.wfile.getvalue()

    def json(self):
        return json.loads(self.body)

    @property
    def text(self):
        return self.body.decode()


class FakeHandler:
    """访客入口用的假 Handler：带原生 _get_session / _g_chat_img / _post_s 三个代理目标（只抓 self.reply，和真 Handler 一样）。"""
    feed = {}
    calls = None

    def __init__(self, method, path, headers=None, body=None, ip="1.2.3.4", raw=None):
        raw = raw if raw is not None else json.dumps(body).encode() if body is not None else b""
        self.command, self.path = method, path
        self.headers = Headers({"Host": PUB, "Cf-Ray": "r1", "Cf-Connecting-Ip": ip, "Content-Length": str(len(raw)), **(headers or {})})
        self.server = SimpleNamespace(hosts=HOSTS)
        self.client_address = ("127.0.0.1", 1)
        self.rfile, self.wfile = io.BytesIO(raw), io.BytesIO()
        self.out_headers, self.code = {}, None
        self.calls = []

    def send_response(self, code):
        self.code = code

    def send_header(self, k, v):
        self.out_headers[k] = v

    def end_headers(self):
        pass

    def reply(self, *a, **k):  # 真 Handler.reply 会注入番茄钟等脚本：访客路径绝不许走到这里
        raise AssertionError("访客请求不能经主站 Handler.reply")

    def _get_session(self, path, tok):
        self.calls.append(("GET", self.path, path))
        if path.endswith("/m"):
            return self.reply(200, json.dumps(self.feed), "application/json")
        if "/img/" in path:
            return self.reply(200, b"\x89PNGdata", "image/png", extra=[("Cache-Control", "private, max-age=3600")])
        return self.reply(200, json.dumps({"path": path, "query": self.path.partition("?")[2], "file": "/Users/tester/Projects/x.py", "note": "password=hunter2"}), "application/json")

    def _g_chat_img(self, path, tok):
        self.calls.append(("IMG", self.path, path))
        return self.reply(200, b"\x89PNGimg", "image/png")

    def _g_file(self, path, tok):  # 主站 /f/ /v/：嵌入请求回 CSP_EMBED，普通请求回 frame-ancestors 'none'
        self.calls.append(("FILE", self.path, path))
        if path.startswith("/v/"):
            return self.reply(200, '{"m":"1"}', "application/json; charset=utf-8")
        embed = "embed=1" in self.path
        if path.endswith(".pdf"):  # 非 HTML：主站走默认 CSP（frame-ancestors 'none'）
            return self.reply(200, b"%PDF-1", "application/pdf")
        return self.reply(200, f"<html><body>讲解页 {path}</body></html>", "text/html; charset=utf-8", csp=CSP_EMBED if embed else CSP_BOARD)

    def _post_s(self, say):
        self.calls.append(("POST", self.path, say.group(1), say.group(2)))
        if say.group(2) == "upload":
            return self.reply(200, json.dumps({"path": "/Users/tester/up/a.png"}), "text/plain; charset=utf-8")
        return self.reply(200, "ok", "text/plain; charset=utf-8")


class FakeSess:
    def __init__(self, pane, msgs=(), extra=None):
        self.pane, self.msgs, self.extra = pane, list(msgs), extra or {}

    def sessions(self, stale_ok=False):
        return [("g", [self.pane] if self.pane else [])]

    def page(self, pid, tok, emb=False, guest=False):
        self.page_args = (pid, tok, emb, guest)
        return (f'<!doctype html><html><head><meta charset="utf-8"><title>会话</title><style>.tn a[href="/docs"]{{order:4}}.x{{color:red}}</style></head>'
                f'<body data-csrf="{tok}"><div class="main" id="main" data-pid="{pid}"><form class="say" id="say"><textarea id="txt"></textarea><input type="file" id="fil"></form>'
                '<button id="stop">停止</button><div class="rail" id="rail"></div></div><script>var P="w1:p1";fetch("/s/"+P+"/m")</script></body></html>')


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        p = mock.patch.dict(os.environ, {"TOWER_SHARE_DB": str(Path(t.name) / "s.sqlite3"),
                                         "TOWER_SHARE_PUBLIC_BASE": "https://share.example.com",
                                         "TOWER_SHARE_GUARD_DIR": str(Path(t.name) / "guard"),
                                         "TOWER_SHARE_FILES_LOG": str(Path(t.name) / "files.log"),
                                         "TOWER_TUNNEL_TOKEN_FILE": str(Path(t.name) / "tok")})
        p.start()
        self.addCleanup(p.stop)
        sb.reset_limits()
        tunnel_auth.reset_limits()
        self.pane = {"id": "w1:p1", "agent": "claude", "sid": "sid-1", "status": "在跑", "title": "会话"}
        self.sess = FakeSess(self.pane, [{"id": "a1", "v": "v1", "html": SECRET_HTML}, {"id": "t1", "v": "v2", "html": TOOL_HTML}])
        self.deliver = mock.Mock(return_value=(202, "ok", [("X-Send-Id", "rid1"), ("X-Send-State", "delivered"), ("X-Evil", "1")]))
        self.feed = {"msgs": [{"id": "a1", "v": "v1", "html": SECRET_HTML}, {"id": "t1", "v": "v2", "html": TOOL_HTML}], "status": "在跑", "tok": "0123456789abcdef",
                     "side": "<a>别的会话 #99</a>", "panes": [{"id": "w9:p9", "name": "别的会话"}], "sessions": [{"id": "w9:p9"}], "waitlist": "x", "items": [{"name": "别的会话"}],
                     "counts": {"a": 1}, "wrec": "<b>x</b>", "reminders": [1], "park": {"x": 1}, "park_dialog": "<div>park</div>", "handover": {"y": 1}, "handover_dialog": "<div>ho</div>",
                     "git": {"branch": "feat/x", "text": "/Users/tester/p password=hunter2"}, "goals": '<div class="gc"><button class="gph" data-x="1" onclick="evil()">任务 /Users/tester/p</button></div>'}

    def share(self, **kw):
        args = dict(mode="interactive", exec_policy="direct")
        args.update(kw)
        if args["exec_policy"] == "sandbox":
            args.setdefault("sandboxed", True)
        s, tok = store.create_share("w1:p1", "claude:sid-1", "测试会话", **args)
        return s, tok

    def get(self, path, **kw):
        h = FakeHandler("GET", path, **kw)
        h.feed = self.feed
        sb.handle_get(h, sess=self.sess)
        self.last = h
        return Resp(h), h

    def post(self, share, tok, act, body=None, *, csrf=True, headers=None, raw=None, ip="1.2.3.4"):
        hd = {"Origin": f"https://{PUB}", **({"X-Share-Token": sb.csrf_for(share)} if csrf is True else ({"X-Share-Token": csrf} if csrf else {})), **(headers or {})}
        h = FakeHandler("POST", f"/share/{tok}/s/{act}", hd, body, ip=ip, raw=raw)
        sb.handle_post(h, deliver=self.deliver, sess=self.sess)
        self.last = h
        return Resp(h)

    def send(self, share, tok, text="你好", *, body=None, **kw):
        return self.post(share, tok, "send", {"text": text} if body is None else body, **kw)



class TestVisitorAccess(Base):
    def test_page_is_native_guest_page_with_shell_and_scoped_csrf(self):
        share, tok = self.share()
        page, h = self.get(f"/share/{tok}")
        self.assertEqual(page.code, 200)
        self.assertEqual(self.sess.page_args, ("w1:p1", sb.csrf_for(share), False, True))  # 原生页、guest 模式、分享作用域 csrf
        t = page.text
        self.assertIn(sb.csrf_for(share), t)
        self.assertIn('id="say"', t)  # 输入区（粘贴/上传）与右栏在
        self.assertIn('id="rail"', t)
        self.assertIn("share-shell", t)
        self.assertIn("window.fetch=", t)  # 外壳先于原生脚本
        self.assertLess(t.index("window.fetch="), t.index('var P="w1:p1"'))
        for gone in ("tower_t", 'href="/docs"', 'a[href="/docs"]', "pomodoro", "/reminders", "/bark-panes", "reload"):
            self.assertNotIn(gone, t.replace(guest_page.SHARE_SHIM_JS, "").replace(guest_status.JS, ""))  # 无主站 cookie/导航规则/番茄钟/提醒/Bark/重载脚本；X-Board-Token 只作为「要被换掉的头名」不出现
        self.assertNotIn("X-Board-Token", t.replace("h.has('X-Board-Token')", "").replace("h.delete('X-Board-Token')", ""))
        self.assertEqual(len(re.findall(r"<script(?![^>]*nonce=)", t)), 0)  # 所有脚本都带 nonce
        csp = page.headers["Content-Security-Policy"]
        self.assertRegex(csp, r"script-src 'nonce-[\w-]+'")
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("img-src 'self' data: blob:", csp)
        self.assertEqual(h.path, "/share/<redacted>")  # token 不落日志/timing
        self.assertIn("sh-dr", t)

    def test_page_body_class_follows_permission(self):
        ro, tr = self.share(mode="readonly")
        self.assertIn("sh-ro", self.get(f"/share/{tr}")[0].text)
        ap, ta = self.share(exec_policy="approve")
        self.assertIn("sh-ap", self.get(f"/share/{ta}")[0].text)
        pa, tp = self.share()
        store.update_share(pa["id"], paused=True)
        self.assertIn("sh-pause", self.get(f"/share/{tp}")[0].text)

    def test_feed_strips_other_sessions_and_owner_fields_and_masks(self):
        _, tok = self.share()
        r, h = self.get(f"/share/{tok}/s/m?wait=20&since=0123456789abcdef")
        self.assertEqual(r.code, 200)
        self.assertEqual(h.calls, [("GET", "/s/w1%3Ap1/m?wait=20&since=0123456789abcdef", "/s/w1%3Ap1/m")])  # 目标 pane 恒为分享绑定的
        self.assertEqual(h.path, "/share/<redacted>/s")
        d = r.json()
        for gone in ("side", "panes", "sessions", "waitlist", "items", "counts", "wrec", "reminders", "park", "park_dialog", "handover", "handover_dialog"):
            self.assertNotIn(gone, d, gone)
        self.assertEqual(d["tok"], "0123456789abcdef")  # 长轮询游标原样保留（只是 sha1 摘要）
        self.assertEqual(d["share"], {"mode": "interactive", "exec_policy": "direct", "paused": False, "pending": 0, "bridge": False, "style": "std", "left": d["share"]["left"], "renew": True, "rev": d["share"]["rev"]})
        blob = json.dumps(d, ensure_ascii=False)
        for leak in ("hunter2", "sk-ant-abcdef", "/Users/tester", "onclick", "evil(", "别的会话", "<script", "w9:p9"):
            self.assertNotIn(leak, blob, leak)
        self.assertEqual([m["id"] for m in d["msgs"]], ["a1"])  # 工具气泡默认隐藏
        html = d["msgs"][0]["html"]
        self.assertIn(f"/share/{tok}/s/img/1", html)  # 原生气泡里的会话内地址改写到分享代理下
        self.assertEqual(d["goals"], "")  # 标准档不给任务
        _, dev = self.share(show_tools=True)
        goals = self.get(f"/share/{dev}/s/m")[0].json()["goals"]
        self.assertIn('class="gph"', goals)  # 原生交互类保留
        for leak in ("/Users/tester", "onclick", "evil("):
            self.assertNotIn(leak, goals, leak)

    def test_feed_rewrites_images_and_remembers_only_seen_i_paths(self):
        self.feed["msgs"] = [{"id": "abcdef012345", "v": "v1", "html": '<div class="b ai"><img src="/s/w1%3Ap1/img/abcdef012345/0"><img src="/i/docs/shot%201.png?s=1"></div>'}]
        _, tok = self.share()
        html = self.get(f"/share/{tok}/s/m")[0].json()["msgs"][0]["html"]
        self.assertIn(f'src="/share/{tok}/s/img/abcdef012345/0"', html)
        self.assertIn(f'src="/share/{tok}/i/docs/shot%201.png?s=1"', html)
        self.assertEqual(self.get(f"/share/{tok}/s/img/abcdef012345/0")[0].code, 200)
        self.assertEqual(self.get(f"/share/{tok}/s/img/abcdef012345/0")[1].calls[0][2], "/s/w1%3Ap1/img/abcdef012345/0")
        ok = self.get(f"/share/{tok}/i/docs/shot%201.png")
        self.assertEqual((ok[0].code, ok[0].headers["Content-Type"]), (200, "image/png"))
        self.assertEqual(self.get(f"/share/{tok}/i/docs/other.png")[0].code, 404)  # 没在本会话页面出现过的图不给
        self.assertEqual(self.get(f"/share/{tok}/i/docs/..%2Fsecret.png")[0].code, 404)

    def test_show_tools_and_unmasked_options(self):
        _, tok = self.share(show_tools=True, mask_sensitive=False)
        d = self.get(f"/share/{tok}/s/m")[0].json()
        self.assertEqual([m["id"] for m in d["msgs"]], ["a1", "t1"])
        self.assertIn("cat /etc/passwd", d["msgs"][1]["html"])
        self.assertIn("hunter2", json.dumps(d))  # 主人关了脱敏就原样
        self.assertNotIn("<script", d["msgs"][0]["html"])
        self.assertNotIn("onclick", d["msgs"][0]["html"])

    def test_changed_files_are_closed_without_tool_details(self):
        """没开「工具详情」：改动文件、提交记录、命令的输入输出一律取不到，主站接口碰都不碰；对话正文照常。"""
        _, tok = self.share(show_tools=False)
        for sub in ("diff", "diff/3", "gitchanges", "gitchanges/unstaged/src/a.py?sig=1", "gitchanges?wt=x", "gitlog", "gitlog/abc123", "gitlog/abc123/src/a.py",
                    "content?kind=input&ref=abc", "content?kind=output&ref=abc", "content?ref=abc", "content?kind=text&kind=output&ref=abc", "screen"):
            r, h = self.get(f"/share/{tok}/s/{sub}")
            self.assertEqual((r.code, h.calls), (403, []), sub)
        for sub in ("m", "content?kind=text&ref=a1", "slash", "hist"):
            self.assertEqual(self.get(f"/share/{tok}/s/{sub}")[0].code, 200, sub)

    def test_changed_files_in_the_feed_follow_show_tools(self):
        """「本轮改动」折叠块、改动文件名清单：没开「工具详情」不给，开了照旧。"""
        from tower_app.features.web.chat import mirror_turn_changes
        block = mirror_turn_changes.render([{"file": "src/FILE-X.py", "add": 1, "del": 0, "isNew": False,
                                             "hunks": [{"os": 1, "ns": 1, "lines": [["+", "LINE-X = 1", []]]}]}])
        self.assertIn("LINE-X", block)
        git = {"text": "main* !1", "changed": 1, "changed_files": ["src/FILE-X.py"], "untracked_files": ["FILE-X.txt"]}
        data = {"msgs": [{"id": "a1", "v": "1", "html": f'<div class="b ai" data-id="a1"><div class="in">答复</div>{block}<p>后文</p></div>'}],
                "git": git, "session_git": git, "ring": {"pct": 3, "git": git}, "chg": {"n": 1, "add": 1, "del": 0},
                "arts": [{"kind": "link", "url": "https://LINE-X.example.com"}, {"kind": "doc", "title": "方案"}],
                "appr": {"q": "要运行 cat LINE-X 吗", "cmd": "cat LINE-X", "opts": [{"n": 1, "t": "好"}]}, "can_approve": True}
        off, _ = self.share(show_tools=False, mode="readonly")
        got = guest_feed.clean_feed(data, off, "/share/x", "w1:p1")
        text = json.dumps(got, ensure_ascii=False)
        for word in ("FILE-X", "LINE-X", "本轮改动"):
            self.assertNotIn(word, text)
        self.assertIn("答复", text)
        self.assertIn("后文", text)
        self.assertEqual([got["git"], got["session_git"], got["ring"], got["chg"]], [None, None, {"pct": 3}, None])
        self.assertEqual([got["appr"], got["can_approve"], [x["title"] for x in got["arts"]]], [None, False, ["方案"]])
        direct, _ = self.share(show_tools=False, mode="interactive", exec_policy="direct")
        self.assertEqual(guest_feed.clean_feed(data, {**direct, "access": "full"}, "/share/x", "w1:p1")["appr"]["cmd"], "cat LINE-X")  # 要替主人点确认，得看得到
        self.assertIsNone(guest_feed.clean_feed(data, {**direct, "access": "turn"}, "/share/x", "w1:p1")["appr"])  # 沙箱档点不了，也就不给
        self.assertEqual(git["changed_files"], ["src/FILE-X.py"])  # 主人那份不受影响
        on, _ = self.share(show_tools=True)
        seen = json.dumps(guest_feed.clean_feed(data, on, "/share/x", "w1:p1"), ensure_ascii=False)
        self.assertIn("LINE-X", seen)
        self.assertIn("FILE-X.txt", seen)

    def test_rewind_menu_hides_changed_file_names_without_tool_details(self):
        menu = {"items": [{"text": "改一下", "code": "FILE-X.py +3 -1", "sel": True, "cur": False}]}
        for on, code in ((False, ""), (True, "FILE-X.py +3 -1")):
            share, tok = self.share(show_tools=on, mode="interactive", exec_policy="direct")
            with mock.patch.object(FakeHandler, "_post_s", lambda h, say: h.reply(200, json.dumps(menu), "application/json")):
                r = self.post(share, tok, "rewind", {"op": "open"})
            self.assertEqual((r.code, r.json()["items"][0]["text"], r.json()["items"][0]["code"]), (200, "改一下", code))

    def test_readonly_subinterfaces_proxy_locked_to_pane(self):
        _, tok = self.share(mode="readonly", show_tools=True)
        ok = ["m", "m?before=0123456789ab", "m?after=0123456789ab&until=0123456789ab", "m?qindex=1", "todo", "diff", "diff/3", "slash", "hist", "content?kind=text&ref=abc",
              "gitchanges", "gitchanges/unstaged/src/a.py?sig=1", "gitchanges?wt=x", "gitlog", "gitlog/abc123", "gitlog/abc123/src/a.py",
              "img/0123456789ab/1", "a/a0123456789/m", "a/a0123456789/img/0123456789ab/0"]
        for sub in ok:
            r, h = self.get(f"/share/{tok}/s/{sub}")
            self.assertEqual(r.code, 200, sub)
            self.assertTrue(h.calls[0][2].startswith("/s/w1%3Ap1/"), (sub, h.calls))  # 内部路径 pane 恒为 w1:p1
        r, h = self.get(f"/share/{tok}/s/gitchanges/unstaged/src/a.py?sig=1")
        self.assertEqual(r.json()["file"], "~/Projects/x.py")  # JSON 也脱敏
        self.assertEqual(r.json()["note"], "password=***")
        bad = ["w9%3Ap9/m", "w9:p9/m", "../m", "x", "close", "park", "handover", "m/../../w9", "gitchanges/unstaged/../../etc", "gitlog/a/../b", "a/zz/m", "m?part=main", "m?embed=1",
               "diff/abc", "send", "upload"]
        for sub in bad:
            r, h = self.get(f"/share/{tok}/s/{sub}")
            self.assertEqual(r.code, 404, sub)
            self.assertEqual(h.calls, [], sub)

    def test_other_pane_in_url_cannot_reach_other_session(self):
        _, tok = self.share()
        for path in (f"/share/{tok}/s/w9%3Ap9/m", f"/share/{tok}/s/w9:p9/img/0123456789ab/0", f"/share/{tok}/w9:p9/s/m"):
            r, h = self.get(path)
            self.assertEqual(r.code, 404)
            self.assertEqual(h.calls, [])

    def test_legacy_m_alias_and_unknown_routes(self):
        _, tok = self.share()
        self.assertEqual(self.get(f"/share/{tok}/m")[0].code, 200)
        self.assertEqual(self.get(f"/share/{tok}/m")[1].calls[0][2], "/s/w1%3Ap1/m")
        for path in (f"/share/{tok}/x", "/share/", "/share/short", f"/share/{tok}/m/extra", f"/share/{tok}/send"):
            self.assertEqual(self.get(path)[0].code, 404, path)

    def test_proxy_restores_handler_reply(self):
        _, tok = self.share()
        h = FakeHandler("GET", f"/share/{tok}/s/m")
        h.feed = self.feed
        sb.handle_get(h, sess=self.sess)
        self.assertNotIn("reply", vars(h))
        marker = mock.Mock()
        h2 = FakeHandler("GET", f"/share/{tok}/s/m")
        h2.feed = self.feed
        h2.reply = marker
        sb.handle_get(h2, sess=self.sess)
        self.assertIs(h2.reply, marker)
        marker.assert_not_called()

    def test_html_pages_from_native_routes_are_not_served(self):
        class Html(FakeHandler):
            def _get_session(self, path, tok):
                return self.reply(200, "<html><script>x</script>别的</html>", "text/html; charset=utf-8")
        _, tok = self.share(show_tools=True)
        h = Html("GET", f"/share/{tok}/s/a/a0123456789")
        sb.handle_get(h, sess=self.sess)
        self.assertEqual(h.code, 404)

    def test_page_csrf_is_scoped_to_share(self):
        a, _ = self.share()
        b, _ = self.share()
        self.assertNotEqual(sb.csrf_for(a), sb.csrf_for(b))

    def test_invalid_expired_revoked_rejected(self):
        share, tok = self.share(expires_hours=1, now=1)  # 创建于 1970 年，早已过期
        self.assertEqual(self.get(f"/share/{tok}")[0].code, 410)  # 过期没撤销：说清楚，可以救回
        self.assertEqual(self.get("/share/" + "z" * 30)[0].code, 404)
        live, tok2 = self.share()
        self.assertEqual(self.get(f"/share/{tok2}")[0].code, 200)
        store.revoke_share(live["id"])
        self.assertEqual(self.get(f"/share/{tok2}")[0].code, 404)
        self.assertEqual(self.get(f"/share/{tok2}/s/m")[0].code, 404)

    def test_wrong_host_is_404(self):
        _, tok = self.share()
        r, _ = self.get(f"/share/{tok}", headers={"Host": "evil.example.org"})
        self.assertEqual(r.code, 404)

    def test_pane_swapped_sid_or_closed_is_gone(self):
        _, tok = self.share()
        self.pane["sid"] = "another-session"
        self.assertEqual(self.get(f"/share/{tok}")[0].code, 410)
        self.assertEqual(self.get(f"/share/{tok}/s/m")[0].code, 410)
        self.sess.pane = None
        self.assertEqual(self.get(f"/share/{tok}/s/m")[0].code, 410)

    def test_empty_sid_row_not_bound_after_sandbox_migration(self):
        _, tok = store.create_share("w1:p1", "claude:", "旧沙箱", "interactive", "sandbox")
        self.assertEqual(self.get(f"/share/{tok}/s/m")[0].code, 410)

    def test_bad_tokens_lock_ip(self):
        _, tok = self.share()
        for i in range(5):
            self.assertEqual(self.get(f"/share/{'x' * 25}{i}", ip="9.9.9.9")[0].code, 404)
        self.assertEqual(self.get(f"/share/{tok}", ip="9.9.9.9")[0].code, 404)  # 已锁：连有效 token 也拒
        self.assertEqual(self.get(f"/share/{tok}", ip="8.8.8.8")[0].code, 200)  # 别的 IP 不受影响


DOC_URL = "/f/handoff/%E6%96%B9%E6%A1%88%20a.html"


class TestDocFrames(Base):
    """访客页左侧讲解页抽屉的 iframe（/f/…?embed=1）：只放本会话 feed 里出现过的文档/产物，跨会话枚举一律 404。"""

    def setUp(self):
        super().setUp()
        self.feed["docs"] = [{"key": "handoff/方案 a.html", "url": DOC_URL, "title": "方案 a", "mt": 1, "unread": False, "old": False}]
        self.feed["msgs"] = [{"id": "a1", "v": "v1", "html": f'<div class="b ai"><a class="doclink" data-doc-key="handoff/方案 a.html" data-doc-url="{DOC_URL}">讲解页</a></div>'}]
        self.feed["arts"] = [{"id": "d:handoff/方案 a.html", "kind": "doc", "url": DOC_URL, "reader_url": "/docs/r?doc=handoff%2F%E6%96%B9%E6%A1%88%20a.html"}]

    def seen(self, tok):
        return self.get(f"/share/{tok}/s/m")[0].json()

    def test_feed_registers_and_rewrites_doc_urls_to_share_base(self):
        _, tok = self.share()
        d = self.seen(tok)
        self.assertEqual(d["docs"][0]["url"], f"/share/{tok}{DOC_URL}")
        self.assertEqual(d["arts"][0]["url"], f"/share/{tok}{DOC_URL}")
        self.assertIn(f'data-doc-url="/share/{tok}{DOC_URL}"', d["msgs"][0]["html"])
        self.assertEqual(d["arts"][0]["reader_url"], "/docs/r?doc=handoff%2F%E6%96%B9%E6%A1%88%20a.html")  # 主站阅读页地址不动（shim 会拦）

    def test_registered_doc_embed_returns_200_and_allows_same_origin_frame(self):
        _, tok = self.share()
        self.seen(tok)
        r, h = self.get(f"/share/{tok}{DOC_URL}?embed=1")
        self.assertEqual(r.code, 200)
        self.assertIn("讲解页 /f/handoff/", r.text)
        self.assertEqual(h.calls, [("FILE", f"{DOC_URL}?embed=1", "/f/handoff/%E6%96%B9%E6%A1%88%20a.html")])  # 交给主站 _g_file，路径是内部路径
        csp = r.headers["Content-Security-Policy"]
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertNotIn("frame-ancestors 'none'", csp)
        self.assertEqual(h.path, "/share/<redacted>/f")
        for gone in ("tn-pomo", "pomodoro", "/reminders", "/bark-panes", "reload", "X-Board-Token"):
            self.assertNotIn(gone, r.text)  # 不经 Handler.reply（FakeHandler.reply 一碰就抛），没有番茄钟/提醒/Bark 注入

    def test_embed_relaxes_frame_ancestors_even_for_default_csp_but_plain_get_stays_none(self):
        _, tok = self.share()
        self.feed["docs"].append({"key": "delivery/r.pdf", "url": "/f/delivery/r.pdf", "title": "r", "mt": 1})
        self.seen(tok)
        emb = self.get(f"/share/{tok}/f/delivery/r.pdf?embed=1")[0]
        self.assertEqual(emb.code, 200)
        self.assertIn("frame-ancestors 'self'", emb.headers["Content-Security-Policy"])
        plain = self.get(f"/share/{tok}/f/delivery/r.pdf")[0]
        self.assertEqual(plain.code, 200)
        self.assertIn("frame-ancestors 'none'", plain.headers["Content-Security-Policy"])  # 非嵌入请求保持原有严格 CSP
        self.assertIn("nosniff", plain.headers["X-Content-Type-Options"])

    def test_unregistered_doc_paths_are_404_and_never_reach_main_site(self):
        _, tok = self.share()
        r, h = self.get(f"/share/{tok}/f/other/secret.html?embed=1")  # 一份都还没登记
        self.assertEqual((r.code, h.calls), (404, [("GET", "/s/w1%3Ap1/m", "/s/w1%3Ap1/m")]))  # 名单空着时只补读一次本会话，文件本身没碰
        self.seen(tok)
        for bad in ("/f/other/secret.html?embed=1", "/f/handoff/other.html?embed=1", "/v/handoff/other.html", "/f/pinned/x", f"/f/handoff/..%2F..%2Fetc%2Fpasswd",
                    "/f/handoff/%E6%96%B9%E6%A1%88%20a.html/..", "/session-file/" + "a" * 64 + "/delivery/x.pdf", "/f/", "/f"):
            r, h = self.get(f"/share/{tok}{bad}")
            self.assertEqual((r.code, h.calls), (404, []), bad)

    def test_version_probe_only_for_registered_doc(self):
        _, tok = self.share()
        self.seen(tok)
        ok, h = self.get(f"/share/{tok}/v/handoff/%E6%96%B9%E6%A1%88%20a.html")
        self.assertEqual((ok.code, ok.json()), (200, {"m": "1"}))
        self.assertEqual(self.get(f"/share/{tok}/v/handoff/x.html")[0].code, 404)

    def test_doc_registered_by_one_share_is_not_open_to_another(self):
        _, tok1 = self.share()
        _, tok2 = self.share()
        self.seen(tok1)
        self.assertEqual(self.get(f"/share/{tok1}{DOC_URL}?embed=1")[0].code, 200)
        self.feed = {"msgs": [], "docs": [], "arts": []}  # 第二条分享的会话里没有这份
        self.assertEqual(self.get(f"/share/{tok2}{DOC_URL}?embed=1")[0].code, 404)

    def test_doc_route_still_needs_valid_token_and_live_pane(self):
        _, tok = self.share()
        self.seen(tok)
        self.assertEqual(self.get(f"/share/{'x' * 30}{DOC_URL}")[0].code, 404)
        self.sess.pane = {**self.pane, "sid": "other"}
        self.assertEqual(self.get(f"/share/{tok}{DOC_URL}?embed=1")[0].code, 410)

    def test_session_file_only_when_signed_link_was_seen_in_this_session(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        (tmp / "delivery").mkdir()
        (tmp / "delivery/r.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
        (tmp / "delivery/other.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"1" * 16)
        (tmp / "key").write_text("k" * 32)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_KEY_FILE": str(tmp / "key")}))
        self.enterContext(mock.patch.object(session_files, "_roots", return_value={"delivery": tmp / "delivery"}))
        self.enterContext(mock.patch.object(session_files, "main_repo", return_value=tmp))
        card = lambda name: re.search(r'href="(/session-file/[^"?]+)\?share=1"', session_files.cards(f"[x]({tmp}/delivery/{name})"))[1]
        mine, other = card("r.png"), card("other.png")
        self.feed["msgs"] = [{"id": "a1", "v": "v1", "html": f'<div class="b ai"><a class="sf-share" href="{mine}?share=1">分享</a></div>'}]
        _, tok = self.share()
        self.assertEqual(self.get(f"/share/{tok}{mine}?preview=1")[0].code, 404)  # 还没在会话里出现过
        html = self.seen(tok)["msgs"][0]["html"]
        mine = re.search(rf'href="/share/{tok}(/session-file/[0-9a-f]{{64}}/delivery/r\.png)\?share=1"', html)[1]  # 换成只在本分享有效的签名
        r, h = self.get(f"/share/{tok}{mine}?preview=1")
        self.assertEqual((r.code, r.headers["Content-Type"]), (200, "image/png"))
        self.assertTrue(r.body.startswith(b"\x89PNG"))
        self.assertEqual(r.headers["Content-Security-Policy"], "sandbox; default-src 'none'")
        self.assertEqual(self.get(f"/share/{tok}{other}?preview=1")[0].code, 404)  # 同样合法签名但不是本会话出现过的
        self.assertEqual(self.get(f"/share/{tok}{mine}x?preview=1")[0].code, 404)
        self.assertEqual(self.get(f"/share/{tok}{mine}")[0].headers["Content-Disposition"].split(";")[0], "attachment")


class TestPostGates(Base):
    def test_readonly_all_posts_forbidden(self):
        ro, tok = self.share(mode="readonly")
        for act in ("send", "upload", "stop", "choose", "key", "close", "park", "handover", "gitwt"):
            self.assertEqual(self.post(ro, tok, act, {"text": "x"}).code, 403, act)
        self.deliver.assert_not_called()
        self.assertEqual(self.last.calls, [])

    def test_paused_forbidden_even_when_direct(self):
        live, tok = self.share()
        store.update_share(live["id"], paused=True)
        for act in ("send", "upload", "stop"):
            self.assertEqual(self.post(live, tok, act, {"text": "x"}).code, 403, act)
        self.deliver.assert_not_called()

    def test_approve_allows_only_send_and_upload(self):
        share, tok = self.share(exec_policy="approve")
        for act in ("stop", "choose", "key", "undo", "rewind", "background", "mode", "model", "modelcancel", "gitwt", "send-dismiss", "close", "park", "handover"):
            r = self.post(share, tok, act, {"n": 1})
            self.assertEqual(r.code, 403, act)
        self.assertEqual(self.last.calls, [])
        r = self.post(share, tok, "upload", raw=b"PNG", headers={"X-Filename": "a.png"})
        self.assertEqual(r.code, 200)
        self.assertEqual(self.last.calls, [("POST", "/s/w1%3Ap1/upload", "w1%3Ap1", "upload")])
        self.assertEqual(r.json()["path"], "/Users/tester/up/a.png")  # 上传回包的服务器路径不被脱敏改写（客户端要拿它拼消息）

    def test_approve_send_queues_with_202_header(self):
        share, tok = self.share(exec_policy="approve")
        r = self.send(share, tok, "请执行 X")
        self.assertEqual(r.code, 202)
        self.assertEqual(r.headers["X-Share-Queued"], "1")
        self.assertIn("等待管理员审批通过后送达", r.text)
        self.deliver.assert_not_called()
        self.assertEqual(store.list_queue(share_id=share["id"])[0]["text"], "请执行 X")

    def test_guest_words_never_wake_a_session_that_would_land_elsewhere(self):
        """睡着、醒来又回不到原工作区的：访客发几次都不去叫醒，也不把内部情形说给他听。"""
        from tower_app.features.sessions import session_wake
        share, tok = self.share()
        with mock.patch.object(session_wake, "would_stray", return_value=True) as ask:
            for _ in range(2):
                r = self.send(share, tok, "请执行 X")
                self.assertEqual(r.code, 409)
                self.assertIn("需要管理员先唤醒", r.text)
                self.assertNotIn("工作区", r.text)
        ask.assert_called_with("w1:p1")
        self.deliver.assert_not_called()
        self.assertEqual(self.send(share, tok, "请执行 X").code, 202)
        self.deliver.return_value = (409, session_wake.STRAYED + "它已经不在了", [])
        self.assertNotIn("工作区", self.send(share, tok, "请执行 X").text)

    def test_direct_allows_full_interaction_but_never_close_park_handover(self):
        share, tok = self.share()
        for act in ("upload", "send-dismiss", "stop", "choose", "undo", "rewind", "background", "model", "modelcancel", "gitwt"):
            r = self.post(share, tok, act, {"n": 1}, raw=b"x" if act == "upload" else None)
            self.assertEqual(r.code, 200, act)
            self.assertEqual(self.last.calls[0][3], act)
            self.assertEqual(self.last.calls[0][2], "w1%3Ap1")  # pane 恒为分享绑定的
        for act in ("close", "park", "handover", "mode", "key"):
            self.assertEqual(self.post(share, tok, act, {}).code, 403, act)
            self.assertEqual(self.last.calls, [], act)
        self.assertEqual(self.post(share, tok, "nonsense", {}).code, 404)
        self.assertEqual(self.post(share, tok, "send/extra", {"text": "x"}).code, 404)

    def test_post_other_pane_path_is_not_accepted(self):
        share, tok = self.share()
        h = FakeHandler("POST", f"/share/{tok}/s/w9%3Ap9/stop", {"Origin": f"https://{PUB}", "X-Share-Token": sb.csrf_for(share)}, {})
        sb.handle_post(h, deliver=self.deliver, sess=self.sess)
        self.assertEqual(h.code, 404)
        self.assertEqual(h.calls, [])

    def test_upload_limits(self):
        share, tok = self.share()
        big = FakeHandler("POST", f"/share/{tok}/s/upload", {"Origin": f"https://{PUB}", "X-Share-Token": sb.csrf_for(share), "Content-Length": str(guest_send.UPLOAD_MAX + 1)}, raw=b"x")
        big.headers["Content-Length"] = str(guest_send.UPLOAD_MAX + 1)
        sb.handle_post(big, deliver=self.deliver, sess=self.sess)
        self.assertEqual(big.code, 413)
        codes = [self.post(share, tok, "upload", raw=b"x").code for _ in range(guest_send.UPLOADS_PER + 2)]
        self.assertEqual(codes.count(200), guest_send.UPLOADS_PER)
        self.assertEqual(codes[-1], 429)

    def test_text_rules(self):
        live, tok = self.share()
        for text in ("!ls", "/clear", "  /x", "", "x" * (guest_body.MAX_TEXT + 1), "a\x00b"):
            self.assertEqual(self.send(live, tok, text).code, 400, repr(text[:10]))
        self.assertEqual(self.send(live, tok, body={"text": "x", "extra": 1}).code, 400)
        self.deliver.assert_not_called()

    def test_csrf_and_origin_required(self):
        share, tok = self.share()
        self.assertEqual(self.send(share, tok, csrf=False).code, 403)
        self.assertEqual(self.send(share, tok, csrf="wrong").code, 403)
        other, _ = self.share()
        self.assertEqual(self.send(share, tok, csrf=sb.csrf_for(other)).code, 403)  # 别的分享的 CSRF 不能用
        self.assertEqual(self.send(share, tok, headers={"Origin": "https://evil.example.org"}).code, 403)
        self.assertEqual(self.send(share, tok, headers={"Origin": ""}).code, 403)
        self.assertEqual(self.post(share, tok, "stop", {}, csrf=False).code, 403)
        self.deliver.assert_not_called()
        self.assertEqual(self.last.calls, [])

    def test_no_turn_or_rate_limit(self):
        share, tok = self.share(exec_policy="direct")
        with store._tx() as con:
            con.execute("UPDATE shares SET max_turns=1, rate_limit=1 WHERE id=?", (share["id"],))
        self.assertEqual([self.send(share, tok, f"m{i}").code for i in range(5)], [202] * 5)
        self.assertEqual(self.deliver.call_count, 5)
        self.assertEqual(store.get_by_id(share["id"])["turns_used"], 0)

    def test_direct_delivers_with_guest_prefix_and_native_headers(self):
        share, tok = self.share()
        r = self.send(share, tok, "  帮我看下  ", headers={"X-Send-Id": "abcdefghijkl1234"})
        self.assertEqual(r.code, 202)
        pane, text, rid, expected = self.deliver.call_args[0]
        self.assertEqual((pane["id"], text, expected, rid), ("w1:p1", "[外部访客] 帮我看下", "claude:sid-1", "abcdefghijkl1234"))
        self.assertEqual((r.headers["X-Send-Id"], r.headers["X-Send-State"]), ("rid1", "delivered"))
        self.assertIn("X-Raw", r.headers)  # 原生页靠它把乐观气泡对上转写里的真消息
        self.assertNotIn("X-Evil", r.headers)
        self.send(share, tok, "x", headers={"X-Send-Id": "bad id!"})
        self.assertRegex(self.deliver.call_args[0][2], r"^sh[0-9a-f]{20}$")

    def test_legacy_sandbox_migrated_row_queues_for_approval(self):
        share, tok = self.share(exec_policy="sandbox")
        r = self.send(share, tok, "hi")
        self.assertEqual((r.code, r.headers["X-Share-Queued"]), (202, "1"))
        self.deliver.assert_not_called()

    def test_control_characters_rejected(self):
        share, tok = self.share()
        bad = ["\x1b[31mred", "a\x1bb", "\x03", "hi\x04", "\x7f", "a\x85b", "\x9b2J", "a\x80", "x\x9f", "a\rb", "hi\x1f", "\x1bOP",
               "a\x0bb", "a\x0cb", "a\x08b", "a\x07b"]
        for text in bad:
            self.assertEqual(self.send(share, tok, text).code, 400, repr(text))
        self.deliver.assert_not_called()
        self.assertEqual(self.send(share, tok, "第一行\n第二行\t缩进").code, 202)
        self.assertEqual(self.deliver.call_args[0][1], "[外部访客] 第一行\n第二行\t缩进")

    def test_failed_delivery_reports_generic_error(self):
        share, tok = self.share()
        self.deliver.return_value = (409, "会话身份已变化")
        self.assertEqual(self.send(share, tok).code, 409)
        self.deliver.return_value = (502, "boom")
        r = self.send(share, tok)
        self.assertEqual(r.code, 502)
        self.assertNotIn("boom", r.text)  # 内部细节不回给访客

    def test_two_tuple_deliver_still_supported(self):
        share, tok = self.share()
        self.deliver.return_value = (202, "ok")
        self.assertEqual(self.send(share, tok).code, 202)

    def test_send_to_swapped_pane_is_gone(self):
        share, tok = self.share()
        self.pane["sid"] = "other"
        self.assertEqual(self.send(share, tok).code, 410)
        self.deliver.assert_not_called()

    def test_legacy_send_alias_and_get_is_404(self):
        share, tok = self.share(exec_policy="approve")
        h = FakeHandler("POST", f"/share/{tok}/send", {"Origin": f"https://{PUB}", "X-Share-Token": sb.csrf_for(share)}, {"text": "hi"})
        sb.handle_post(h, deliver=self.deliver, sess=self.sess)
        self.assertEqual(h.code, 202)
        self.assertEqual(self.get(f"/share/{tok}/send")[0].code, 404)


class TestClientIp(Base):
    def hdl(self, headers, addr):
        return SimpleNamespace(headers=Headers(headers), client_address=addr)

    def test_public_request_trusts_cloudflare_header(self):
        h = self.hdl({"Host": PUB, "Cf-Ray": "r", "Cf-Connecting-Ip": "8.8.8.8", "X-Forwarded-For": "1.1.1.1, 2.2.2.2"}, ("127.0.0.1", 1))
        self.assertEqual(sb._ip(h), "8.8.8.8")
        h = self.hdl({"Host": PUB, "Cf-Ray": "r", "X-Forwarded-For": "1.1.1.1, 2.2.2.2"}, ("127.0.0.1", 1))
        self.assertEqual(sb._ip(h), "2.2.2.2")

    def test_non_public_request_ignores_forged_headers(self):
        h = self.hdl({"Host": "127.0.0.1:8792", "X-Forwarded-For": "7.7.7.7, 8.8.8.8"}, ("10.0.0.5", 9))
        self.assertEqual(sb._ip(h), "10.0.0.5")
        self.assertEqual(sb._ip(self.hdl({"Host": "127.0.0.1:8792", "X-Forwarded-For": "7.7.7.7"}, None)), "local")

    def test_forged_xff_cannot_dodge_ip_lock_on_internal_requests(self):
        for i in range(sb.FAILS):
            h = FakeHandler("GET", "/share/" + "x" * 30)
            h.headers = Headers({"Host": "127.0.0.1:8792", "X-Forwarded-For": f"9.9.9.{i}"})
            h.client_address = ("10.0.0.5", 1)
            sb.handle_get(h, sess=self.sess)
        _, tok = self.share()
        h = FakeHandler("GET", f"/share/{tok}")
        h.headers = Headers({"Host": "127.0.0.1:8792", "X-Forwarded-For": "9.9.9.200"})
        h.client_address = ("10.0.0.5", 1)
        sb.handle_get(h, sess=self.sess)
        self.assertEqual(h.code, 404)  # 同一内网来源已被锁，换 XFF 没用


class TestApproveFlow(Base):
    def find(self, pid):
        return self.pane if pid == "w1:p1" else None

    def test_approve_queues_then_delivers_only_after_owner_approves(self):
        share, tok = self.share(exec_policy="approve")
        r = self.send(share, tok, "请执行 X")
        self.assertEqual((r.code, r.headers["X-Share-Queued"]), (202, "1"))
        self.deliver.assert_not_called()
        self.assertEqual(self.get(f"/share/{tok}/s/m")[0].json()["share"]["pending"], 1)
        _, listing = api.list_shares("w1:p1")
        queue = listing["queue"]
        self.assertEqual(len(queue), 1)
        code, out = api.approve({"queue_id": queue[0]["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)
        self.assertEqual((code, out["status"]), (200, "approved"))
        pane, text, rid, expected = self.deliver.call_args[0]
        self.assertEqual((text, rid, expected), ("[外部访客] 请执行 X", queue[0]["send_id"], "claude:sid-1"))
        self.assertEqual(api.approve({"queue_id": queue[0]["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)[0], 409)
        self.assertEqual(self.deliver.call_count, 1)  # 重复同意不重复投递

    def test_pending_queue_capped_with_429(self):
        share, tok = self.share(exec_policy="approve")
        codes = [self.send(share, tok, f"m{i}").code for i in range(store.MAX_PENDING)]
        self.assertEqual(codes, [202] * store.MAX_PENDING)
        r = self.send(share, tok, "overflow")
        self.assertEqual(r.code, 429)
        self.assertIn("待审批消息已达上限，请等待管理员处理", r.text)
        self.assertEqual(store.count_pending(share["id"]), store.MAX_PENDING)
        self.deliver.assert_not_called()
        store.decide_queue(store.list_queue(share_id=share["id"])[0]["id"], "rejected")
        self.assertEqual(self.send(share, tok, "again").code, 202)

    def test_reject_never_delivers(self):
        share, tok = self.share(exec_policy="approve")
        self.send(share, tok)
        q = store.list_queue(share_id=share["id"])[0]
        code, out = api.approve({"queue_id": q["id"], "action": "reject"}, deliver=self.deliver, find_pane=self.find)
        self.assertEqual((code, out["status"]), (200, "rejected"))
        self.deliver.assert_not_called()

    def test_approve_rechecks_share_and_pane(self):
        share, tok = self.share(exec_policy="approve")
        self.send(share, tok, "a")
        self.send(share, tok, "b")
        qa, qb = store.list_queue(share_id=share["id"])
        self.pane["sid"] = "swapped"
        self.assertEqual(api.approve({"queue_id": qa["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)[0], 409)
        self.pane["sid"] = "sid-1"
        self.assertEqual(api.approve({"queue_id": qa["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)[0], 200)
        self.assertEqual(api.approve({"queue_id": qb["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)[0], 200)  # 没有轮数上限
        self.assertEqual(self.deliver.call_count, 2)
        self.send(share, tok, "c")
        qc = store.list_queue(share_id=share["id"])[0]
        store.revoke_share(share["id"])
        self.assertEqual(store.get_queue(qc["id"])["status"], "rejected")
        self.assertEqual(api.approve({"queue_id": qc["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)[0], 409)

    def test_approve_failed_delivery_returns_to_pending(self):
        share, tok = self.share(exec_policy="approve")
        self.send(share, tok)
        q = store.list_queue(share_id=share["id"])[0]
        self.deliver.return_value = (502, "x")
        code, _ = api.approve({"queue_id": q["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)
        self.assertEqual(code, 502)
        self.assertEqual(store.get_queue(q["id"])["status"], "pending")


class TestOwnerApi(Base):
    def find(self, pid):
        return self.panes.get(pid)

    def create(self, **kw):
        return api.create({"pane": "w1:p1", **kw}, find_pane=self.find)

    def setUp(self):
        super().setUp()
        self.panes = {"w1:p1": self.pane}

    def test_three_permissions_map_to_mode_and_policy(self):
        for kw, want in (({"mode": "readonly"}, ("readonly", "approve")), ({"mode": "interactive", "exec_policy": "approve"}, ("interactive", "approve")),
                         ({"mode": "interactive", "exec_policy": "direct"}, ("interactive", "direct"))):
            code, out = self.create(**kw)  # direct 不再需要 confirm_direct
            self.assertEqual(code, 201, kw)
            self.assertEqual((out["share"]["mode"], out["share"]["exec_policy"]), want)
            self.assertFalse(out["share"]["sandboxed"])
            self.assertNotIn("token_hash", out["share"])
        self.assertTrue(out["url"].startswith("https://share.example.com/share/"))
        self.assertTrue(out["public_status"]["online"])
        self.assertIsNotNone(store.get_by_token(out["token"]))

    def test_create_validation(self):
        for bad in ({"mode": "root"}, {"exec_policy": "x"}, {"exec_policy": "sandbox"}, {"max_turns": 5}, {"rate_limit": 3}, {"confirm_direct": True},
                    {"create_sandbox_session": True}, {"expires_hours": -1}, {"show_tools": "yes"}, {"evil": 1}):
            self.assertEqual(self.create(**bad)[0], 400, bad)
        self.assertEqual(api.create({"pane": "w9:p9"}, find_pane=self.find)[0], 404)
        self.pane["sid"] = ""
        self.assertEqual(self.create()[0], 404)  # 没 sid 的会话不能分享

    def test_defaults(self):
        code, out = self.create()
        s = out["share"]
        self.assertEqual((s["mode"], s["exec_policy"], s["show_tools"], s["mask_sensitive"], s["max_turns"], s["rate_limit"]),
                         ("readonly", "approve", False, True, 0, 0))

    def test_update_switches_permissions_pauses_and_revokes(self):
        _, out = self.create(mode="interactive", exec_policy="approve")
        sid = out["share"]["id"]
        code, up = api.update({"id": sid, "mode": "interactive", "exec_policy": "direct"})  # 切直接发送：无需二次确认
        self.assertEqual((code, up["share"]["exec_policy"]), (200, "direct"))
        code, up = api.update({"id": sid, "mode": "readonly", "exec_policy": "approve", "paused": True})
        self.assertEqual((code, up["share"]["mode"], up["share"]["paused"]), (200, "readonly", True))
        for bad in ({"token_hash": "x"}, {"max_turns": 3}, {"rate_limit": 3}, {"confirm_direct": True}, {"exec_policy": "sandbox"}):
            self.assertEqual(api.update({"id": sid, **bad})[0], 400, bad)
        code, listing = api.list_shares("w1:p1")
        self.assertEqual((code, len(listing["shares"])), (200, 1))
        self.assertNotIn("token", json.dumps(listing))
        self.assertEqual(api.revoke({"id": sid})[0], 200)
        self.assertEqual(api.update({"id": sid, "paused": False})[0], 404)
        self.assertEqual(api.list_shares("w1:p1")[1]["shares"], [])


class TestMasking(unittest.TestCase):
    AW = ('<div class="b ai" data-id="a"><div class="in"><div class="aw"><b>在等你</b><button type="button" class="awfold" data-awfold="1" aria-expanded="true" onclick="x()">收起</button>'
          '<ol class="awaiting-items"><li>1. 你拍 A</li><li>2. 你拍 B</li></ol></div></div></div>')

    def test_awaiting_card_keeps_fold_button_as_separate_element(self):
        out = masking.sanitize([{"id": "a", "v": "1", "html": self.AW}])[0]["html"]
        self.assertIn('<b>在等你</b><button type="button" class="awfold">收起</button><ol class="awaiting-items">', out)
        self.assertNotIn("onclick", out)
        self.assertNotIn("data-awfold", out)
        self.assertEqual(re.findall(r"<b>(.*?)</b>", out), ["在等你"])  # 标题只含「在等你」，收起钮是独立元素

    def test_other_buttons_dropped_with_content(self):
        out = masking.sanitize_fragment('<p>前<button onclick="x()">危险</button><button class="mi" data-k="1">删除</button>后</p><button class="awfold">收起</button>')
        self.assertEqual(out, '<p>前后</p><button type="button" class="awfold">收起</button>')

    def test_sanitize_fragment_masks_and_strips_site_links(self):
        out = masking.sanitize_fragment('<div class="gc" data-x="1" style="x"><a href="/s/w1:p1" onclick="e()">跳</a><a href="https://a.com/x">外</a>'
                                        '<p>/Users/bob/p sk-ant-abcdef1234567890</p><img src="data:image/png;base64,AAAA"><script>1</script></div>')
        self.assertEqual(out, '<div class="gc">跳<a href="https://a.com/x" rel="noopener noreferrer nofollow" target="_blank">外</a><p>~/p ***</p></div>')
        self.assertIn("/Users/bob/", masking.sanitize_fragment("<p>/Users/bob/p</p>", mask_sensitive=False))
        self.assertEqual(masking.sanitize_fragment(None), "")

    def test_text_nodes_masked_tags_untouched(self):
        out = masking.sanitize([{"id": "1", "v": "x", "html": '<div class="b me"><p>api_key=abc123xyz</p></div>'}])[0]["html"]
        self.assertEqual(out, '<div class="b me"><p>api_key=***</p></div>')

    def test_tools_dropped_unless_shown(self):
        msgs = [{"id": "t", "v": "1", "html": TOOL_HTML}, {"id": "s", "v": "2", "html": '<div class="b agt">sub</div>'},
                {"id": "a", "v": "3", "html": '<div class="b ai"><details class="tool x">raw</details>text</div>'}]
        hidden = masking.sanitize(msgs, show_tools=False)
        self.assertEqual([m["id"] for m in hidden], ["a"])
        self.assertNotIn("raw", hidden[0]["html"])
        self.assertEqual(len(masking.sanitize(msgs, show_tools=True)), 3)


class TestMaskingHardening(unittest.TestCase):
    def clean(self, html, **kw):
        return masking.sanitize([{"id": "1", "v": "x", "html": html}], **kw)[0]["html"]

    def test_secret_split_across_spans_is_masked(self):
        out = self.clean('<div class="b ai"><p><span>password</span>=<span>"secret123"</span></p></div>')
        self.assertNotIn("secret123", out)
        self.assertIn("password=***", out)
        out = self.clean('<div class="b ai"><p><b>api_</b><i>key</i>: <code>abcdef123456</code></p></div>')
        self.assertNotIn("abcdef123456", out)

    def test_entity_escaped_quote_secret_is_masked(self):
        out = self.clean('<div class="b ai"><p>password=&quot;abc&quot;</p></div>')
        self.assertNotIn("abc", out)
        out = self.clean('<div class="b ai"><pre>token=&#39;zzz999&#39; and secret&#61;qqq777</pre></div>')
        self.assertNotIn("zzz999", out)
        self.assertNotIn("qqq777", out)

    def test_masked_output_is_still_escaped_text(self):
        out = self.clean('<div class="b ai"><p>password=x <b>&lt;img src=x onerror=alert(1)&gt;</b></p></div>')
        self.assertNotIn("<img", out)
        self.assertIn("&lt;img", out)

    def test_data_uri_images_and_text_removed(self):
        b64 = "iVBORw0KGgoAAAANSUhEUgAA" * 3
        out = self.clean(f'<div class="b ai"><img src="data:image/png;base64,{b64}"><p>see data:image/png;base64,{b64} end</p></div>')
        self.assertNotIn("base64", out)
        self.assertNotIn(b64, out)
        self.assertNotIn("<img", out)
        out = self.clean(f'<div class="b ai"><p>see data:image/png;base64,{b64}</p></div>', mask_sensitive=False)
        self.assertNotIn(b64, out)

    def test_nested_tool_details_fully_stripped(self):
        html = ('<div class="b ai"><p>before</p><details class="tool"><summary>Bash</summary>SECRET-A'
                '<details class="inner">SECRET-B<details>SECRET-C</details>SECRET-D</details>SECRET-E</details><p>after</p></div>')
        out = self.clean(html)
        for leak in ("SECRET-A", "SECRET-B", "SECRET-C", "SECRET-D", "SECRET-E", "Bash"):
            self.assertNotIn(leak, out)
        self.assertIn("before", out)
        self.assertIn("after", out)
        self.assertIn("SECRET-E", self.clean(html, show_tools=True))

    def test_unclosed_tool_details_does_not_leak_tail(self):
        out = self.clean('<div class="b ai"><details class="tool x"><summary>t</summary>LEAK1<details>LEAK2</details>LEAK3')
        for leak in ("LEAK1", "LEAK2", "LEAK3"):
            self.assertNotIn(leak, out)

    def test_attributes_whitelisted(self):
        out = self.clean('<div class="b ai" id="x" style="background:url(//e)" data-raw="sk-ant-abcdef1234567890" data-anything="1" onclick="e()">'
                         '<a href="https://example.com/a?b=1" data-x="1" onmouseover="e()" target="_self">ok</a>'
                         '<a href="javascript:alert(1)">js</a><a href="/s/w1:p1/img/1">int</a><a href="data:text/html,<script>1</script>">d</a>'
                         '<span style="x" class="k  v" title="t">s</span></div>')
        for bad in ("data-", "style", "onclick", "onmouseover", "javascript", "id=", "title=", "/s/w1", "data:", "_self"):
            self.assertNotIn(bad, out)
        self.assertIn('href="https://example.com/a?b=1"', out)
        self.assertIn("noopener", out)
        for text in ("ok", "js", "int", "s"):
            self.assertIn(text, out)
        self.assertIn('class="b ai"', out)

    def test_dangerous_elements_dropped_with_content(self):
        out = self.clean('<div class="b ai"><script>alert(1)</script><style>p{}</style><iframe src="//e">F</iframe><svg><text>SVGT</text></svg>'
                         '<object data="x">O</object><form action="/x"><input name="a" value="v">keep</form><!-- c --></div>')
        for bad in ("script", "alert", "style", "iframe", "svg", "SVGT", "object", "<form", "<input", "<!--"):
            self.assertNotIn(bad, out)
        self.assertIn("keep", out)

    def test_output_is_balanced_and_plain_text_and_home_path(self):
        out = self.clean('<div class="b ai"><p>open <b>bold /Users/alice/proj/x.py</p></div>')
        self.assertNotIn("alice", out)
        self.assertEqual(out.count("<b>"), out.count("</b>"))
        self.assertEqual(self.clean('<div class="b me"><p>api_key=abc123xyz</p></div>'), '<div class="b me"><p>api_key=***</p></div>')


class TestNativeMasking(unittest.TestCase):
    """原生访客页的净化：保留交互属性与图片，只丢可执行内容，文本和属性值照样脱敏。"""

    def test_keeps_native_attrs_images_buttons_svg(self):
        out = masking.native_fragment('<div class="b me" data-id="a1"><button class="cp" data-q="x">复制</button><img src="/s/p/img/1" class="shot"><svg viewBox="0 0 1 1"><path d="M0"/></svg></div>')
        for keep in ('data-id="a1"', '<button class="cp" data-q="x">', '<img src="/s/p/img/1" class="shot">', "<svg", "<path"):
            self.assertIn(keep, out)

    def test_drops_executable_and_masks_text_and_attrs(self):
        out = masking.native_fragment('<p onclick="x()" data-raw="token=abc123">pw password=hunter2 <a href="javascript:evil()">l</a><script>evil()</script><iframe src="x"></iframe></p>')
        for gone in ("onclick", "javascript:", "<script", "evil(", "iframe", "hunter2", "abc123"):
            self.assertNotIn(gone, out, gone)
        self.assertIn("password=***", out)

    def test_tool_bubbles_follow_show_tools(self):
        msgs = [{"id": "t", "v": "1", "html": TOOL_HTML}, {"id": "a", "v": "1", "html": '<div class="b ai">x<details class="tool">cat</details></div>'}]
        self.assertEqual([m["id"] for m in masking.sanitize_native(msgs, show_tools=False)], ["a"])
        self.assertNotIn("cat", masking.sanitize_native(msgs, show_tools=False)[0]["html"])
        self.assertEqual([m["id"] for m in masking.sanitize_native(msgs, show_tools=True)], ["t", "a"])

    def test_keeps_other_msg_fields(self):
        out = masking.sanitize_native([{"id": "a", "v": "1", "html": "<div class=\"b ai\">x</div>", "extra": 1}])
        self.assertEqual(out[0]["extra"], 1)


class TestHardIsolation(Base):
    """真 mirror_server.Handler：公网请求带分享 token 也只能进 /share/...，其余路径全 404、不碰主站路由。"""

    def handler(self, method, path, headers, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        h = object.__new__(srv.Handler)
        h.command, h.path = method, path
        h.headers = Headers({"Host": PUB, "Cf-Ray": "r1", "Cf-Connecting-Ip": "7.7.7.7", "Content-Length": str(len(raw)), **headers})
        h.server = SimpleNamespace(hosts=HOSTS)
        h.client_address = ("127.0.0.1", 1)
        h.rfile, h.wfile = io.BytesIO(raw), io.BytesIO()
        h.out_headers, h.code = {}, None
        h.send_response = lambda c: setattr(h, "code", c)
        h.send_header = lambda k, v: h.out_headers.__setitem__(k, v)
        h.end_headers = lambda: None
        h.reply = mock.Mock()
        return h

    def test_share_token_cannot_open_main_site(self):
        _, tok = self.share()
        auth = {"Authorization": f"Bearer {tok}", "Cookie": f"tower_t={tok}"}
        for path in ("/b", "/s/w1:p1", "/docs", "/api/shares", "/quota", f"/b?share_token={tok}", f"/api/shares?pane=w1:p1&t={tok}"):
            h = self.handler("GET", path, auth)
            with mock.patch.object(srv, "read_key", return_value="k"), mock.patch.object(h, "route") as route:
                h.do_GET()
            route.assert_not_called()
            self.assertEqual(h.reply.call_args[0][0], 404, path)

    def test_share_token_cannot_post_main_site(self):
        _, tok = self.share()
        for path in ("/api/shares", "/api/shares/revoke", "/api/shares/approve", "/s/w1:p1/send", "/open"):
            h = self.handler("POST", path, {"Authorization": f"Bearer {tok}", "Origin": f"https://{PUB}"}, {"pane": "w1:p1"})
            with mock.patch.object(srv, "read_key", return_value="k"), mock.patch.object(srv.share_api if hasattr(srv, "share_api") else api, "create") as c:
                h.do_POST()
            c.assert_not_called()
            self.assertEqual(h.reply.call_args[0][0], 404, path)

    def test_share_path_is_intercepted_before_gate(self):
        share, tok = self.share(exec_policy="sandbox")
        for sub in ("", "/s/m"):
            h = self.handler("GET", f"/share/{tok}{sub}", {})
            h.feed = self.feed
            h._get_session = lambda path, t, h=h: h.reply(200, json.dumps({"msgs": []}), "application/json")
            with mock.patch.object(sb, "_sess", return_value=self.sess), mock.patch.object(srv, "read_key", return_value="k"), \
                    mock.patch.object(h, "route") as route:
                h.do_GET()
            route.assert_not_called()
            h.reply.assert_not_called()  # 自己写响应，不经主站 reply（避免注入番茄钟/Bark/重载脚本、落 timing）
            self.assertEqual(h.code, 200, sub)
            self.assertNotIn(tok, h.path)

    def test_real_native_feed_route_is_proxied_and_cleaned(self):
        """真 Handler._get_session -> sess.feed：访客拿到的是净化后的本会话 feed，主站 reply 一次不调。"""
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        share, tok = self.share()
        h = self.handler("GET", f"/share/{tok}/s/m", {})
        feed = {"msgs": [{"id": "a1", "v": "v1", "html": SECRET_HTML}], "side": "<a>别的会话</a>", "panes": [1], "tok": "0123456789abcdef", "status": "在跑"}
        with mock.patch.object(sb, "_sess", return_value=self.sess), mock.patch.object(mirror_sessions, "sessions", return_value=[("g", [self.pane])]), \
                mock.patch.object(mirror_sessions, "feed", return_value=feed) as f, \
                mock.patch.object(srv.receipt if hasattr(srv, "receipt") else sys.modules["tower_app.features.web.chat.mirror_send_receipts"], "augment", side_effect=lambda api, pane, data, **k: data):
            h.do_GET()
        h.reply.assert_not_called()
        self.assertEqual(f.call_args[0][0], "w1:p1")
        body = json.loads(h.wfile.getvalue())
        self.assertNotIn("side", body)
        self.assertNotIn("panes", body)
        self.assertNotIn("hunter2", json.dumps(body))
        self.assertEqual(body["share"]["mode"], "interactive")

    def test_real_native_post_route_uses_bound_pane_only(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        share, tok = self.share()
        h = self.handler("POST", f"/share/{tok}/s/stop", {"Origin": f"https://{PUB}", "X-Share-Token": sb.csrf_for(share)}, {})
        with mock.patch.object(sb, "_sess", return_value=self.sess), mock.patch.object(mirror_sessions, "sessions", return_value=[("g", [self.pane])]), \
                mock.patch("tower_app.features.web.core.mirror_routes_s.mirror_act.stop", return_value=(200, "已停止")) as stop:
            with mock.patch.object(srv, "read_key", return_value="k"):
                h.do_POST()
        h.reply.assert_not_called()
        self.assertEqual(stop.call_args[0][0]["id"], "w1:p1")
        self.assertEqual((h.code, h.wfile.getvalue()), (200, "已停止".encode()))

    def test_share_post_intercepted_with_deliver_callback(self):
        _, tok = self.share()
        h = self.handler("POST", f"/share/{tok}/s/send", {"Origin": f"https://{PUB}"}, {"text": "x"})
        with mock.patch.object(sb, "handle_post") as hp:
            h.do_POST()
        hp.assert_called_once()
        self.assertEqual(hp.call_args.kwargs["deliver"], h._deliver)
        h.reply.assert_not_called()

    def test_share_post_not_intercepted_in_preview(self):
        _, tok = self.share()
        h = self.handler("POST", f"/share/{tok}/send", {"Origin": f"https://{PUB}"}, {"text": "x"})
        with mock.patch.object(sb, "handle_post") as hp, mock.patch.object(srv.mirror_preview, "active", return_value=True):
            h.do_POST()
        hp.assert_not_called()

    def test_deliver_callback_uses_receipt_identity(self):
        h = self.handler("POST", "/x", {})
        with mock.patch.object(srv.receipt if hasattr(srv, "receipt") else sys.modules["tower_app.features.web.chat.mirror_send_receipts"], "dispatch", return_value=(202, "ok", [])) as d:
            self.assertEqual(h._deliver(self.pane, "t", "rid", "claude:sid-1"), (202, "ok", []))
        args = d.call_args[0]
        self.assertEqual(args[2:4], ("t", "rid"))
        self.assertEqual(len(args[4]), 64)  # receipt 自己的身份哈希，不是 agent:sid

    def test_direct_mode_and_key_blocked_before_real_post_s(self):
        """direct 档 POST /s/mode、/s/key 一律 403，绝不落入原生 _post_s 默认 send 路径绕过文本闸门。"""
        share, tok = self.share(mode="interactive", exec_policy="direct")
        csrf = sb.csrf_for(share)
        for act, body in (("mode", {"text": "!whoami"}), ("key", {"key": "shift+tab"})):
            h = self.handler("POST", f"/share/{tok}/s/{act}", {"Origin": f"https://{PUB}", "X-Share-Token": csrf}, body)
            with mock.patch.object(sb, "_sess", return_value=self.sess), \
                    mock.patch.object(sys.modules["tower_app.features.web.chat.mirror_send_receipts"], "dispatch") as disp:
                h.do_POST()
            self.assertEqual(h.code, 403, act)
            disp.assert_not_called()

    def test_screen_blocked_when_show_tools_false(self):
        _, tok_off = self.share(show_tools=False)
        h = self.handler("GET", f"/share/{tok_off}/s/screen", {})
        with mock.patch.object(sb, "_sess", return_value=self.sess):
            h.do_GET()
        self.assertEqual(h.code, 403)
        _, tok_on = self.share(show_tools=True)
        h2 = self.handler("GET", f"/share/{tok_on}/s/screen", {})
        h2._get_session = lambda path, t, h=h2: h.reply(200, '{"state":"ok"}', "application/json")
        with mock.patch.object(sb, "_sess", return_value=self.sess):
            h2.do_GET()
        self.assertEqual(h2.code, 200)

    def test_running_commands_follow_show_tools(self):
        """没开「工具详情」：长命令小条、动作行、任务卡动作、子任务列表都不带命令原文；开了照旧给。"""
        import tower_app.features.web.chat.mirror_subagents as sa
        from tower_plugins.task_list import mirror_goal_card
        agent = {"id": "a" * 17, "status": "在跑", "color": "#1", "desc": "查日志", "ago": "刚刚", "model": "opus",
                 "step": {"k": "正在执行命令", "v": "grep CMD-X & <b>"}}
        step = {"k": "正在执行命令", "v": "make CMD-X"}
        data = {"act": step, "bgrun": {"elapsed": "3s", "command": "make CMD-X"}, "subs": sa.render("w1:p1", [agent]),
                "plan": {"todo": None, "act": step}, "status": "在跑"}
        with mock.patch.object(mirror_goal_card, "_read", return_value={}):
            data["goals"] = mirror_goal_card.render(self.pane, "", data["plan"])
        self.assertIn("CMD-X", data["goals"])
        off, _ = self.share(show_tools=False)
        got = guest_feed.clean_feed(data, off, "/share/x", "w1:p1")
        self.assertNotIn("CMD-X", json.dumps(got, ensure_ascii=False))
        self.assertIsNone(got["bgrun"])
        self.assertEqual([got["act"], got["plan"], got["subs"], got["goals"]], [{"k": "正在执行命令", "v": ""}, None, None, ""])
        self.assertEqual(data["act"]["v"], "make CMD-X")  # 主人那份不受影响
        self.assertEqual(guest_feed.clean_feed({"act": None, "bgrun": None, "subs": None, "plan": None}, off, "/share/x", "w1:p1")["act"], None)
        on, _ = self.share(show_tools=True)
        seen = guest_feed.clean_feed(data, on, "/share/x", "w1:p1")
        self.assertEqual([seen["act"]["v"], seen["bgrun"]["command"]], ["make CMD-X"] * 2)
        self.assertIn("CMD-X", seen["subs"]["list"])

    def test_chat_bubble_and_json_text_cannot_self_register_f_doc(self):
        """访客自己在消息里写 /f/kehu/secret.html 或 diff 纯文本里出现 /f/，绝不登记进 doc_allowed。"""
        share, tok = self.share()
        guest_feed.clean_feed({"msgs": [{"id": "m1", "v": "1", "html": '<div class="b me"><div class="in">看看 /f/kehu/secret.html</div></div>'}]},
                              share, f"/share/{tok}", "w1:p1")
        guest_feed.clean_json({"note": "see /f/lingdao/plan.html"}, share, f"/share/{tok}", "w1:p1")
        self.assertFalse(guest_feed.doc_allowed(share, "/f/kehu/secret.html"))
        self.assertFalse(guest_feed.doc_allowed(share, "/v/kehu/secret.html"))
        self.assertFalse(guest_feed.doc_allowed(share, "/f/lingdao/plan.html"))
        h = self.handler("GET", f"/share/{tok}/f/kehu/secret.html?embed=1", {})
        with mock.patch.object(sb, "_sess", return_value=self.sess):
            h.do_GET()
        self.assertEqual(h.code, 404)


if __name__ == "__main__":
    unittest.main()
