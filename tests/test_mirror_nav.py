"""统一导航、资料入口、阅读视图链接、/open 与讲解页嵌入的页面级单测：真起 127.0.0.1 随机端口，herdr / 子进程全 mock。"""
import html
import http.client
import json
import re
import os
import sys
import tempfile
import time
import unittest
from tests.feature_file import needs, here, has
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mirror_server import KEY, Base, srv  # noqa: E402

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.core.mirror_nav as nav  # noqa: E402
import tower_app.features.sessions.launch.mirror_open as mirror_open  # noqa: E402
import tower_app.features.web.chat.mirror_materials as mat  # noqa: E402
if '/issues' in nav.plugins.PAGES:
    from tests.test_mirror_issues_nav import TestIssueNavDot  # noqa: E402,F401
PANE = "w1:p1"
Q = "w1%3Ap1"

from tests.test_mirror_nav_unit import TestNavUnit  # noqa: E402,F401


class Pages(Base):
    def setUp(self):
        super().setUp()
        proj = self.tmp / "proj" / "p"
        proj.mkdir(parents=True)
        (proj / "s1.jsonl").write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "问"}, "timestamp": "t"}) + "\n"
                                       + json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "答"}]}, "timestamp": "t"}) + "\n")
        panes = {"result": {"panes": [{"pane_id": PANE, "workspace_id": "w1", "label": "#7 货描", "agent_status": "idle",
                                       "agent_session": {"value": "s1"}, "agent": "claude"}]}}
        spaces = {"result": {"workspaces": [{"workspace_id": "w1", "label": "一号", "number": 1}]}}
        self.repo = self.tmp / "repo"
        (self.repo / ".local" / "handoff").mkdir(parents=True)
        self.h = self.repo / ".local" / "handoff"
        os.environ["TOWER_MIRROR_ROOTS"] = json.dumps({"tower": str(self.h), "kehu": str(self.tmp / "kehu")})
        self.tasks = self.tmp / "tasks.json"
        env = {"TOWER_CLAUDE_PROJECTS": str(self.tmp / "proj"), "TOWER_TASKS_FILE": str(self.tasks), "TOWER_DOCS_SEEN": str(self.tmp / "seen.json"),
               "TOWER_COMPANIES_FILE": str(self.tmp / "co.md"), "TOWER_COMPANIES_DIR": str(self.tmp / "cos"), "TOWER_ISSUES_DIR": str(self.tmp / "issues")}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(srv.sess.pb, "_herdr", lambda *a: json.dumps(panes if a[0] == "pane" else spaces))):
            p.start()
            self.addCleanup(p.stop)

    def line(self, **kw):
        self.tasks.write_text(json.dumps({"tasks": [{"id": 7, "pane": PANE, "repo": str(self.repo), "title": "货描", "state": "open",
                                                     "created": time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - 3600)), **kw}]}))

    def doc(self, name="#7 方案.html", age=60):
        f = self.h / name
        f.write_text("<h1>x</h1>")
        os.utime(f, (time.time() - age, time.time() - age))

    def post(self, path, body, token=True, origin=True):
        hdr = {"Content-Type": "application/json"}
        if origin:
            hdr["Origin"] = "http://" + self.host
        if token:
            hdr["X-Board-Token"] = srv.csrf(KEY)
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request("POST", path, body=body, headers=hdr)
        r = c.getresponse()
        out = r.status, r.read().decode()
        c.close()
        return out


class TestNavPages(Pages):
    def test_every_primary_page_has_nav_with_right_current(self):
        code, _, r = self.req("GET", "/")  # 初始首页重定向到会话界面 /s
        self.assertEqual((code, r.getheader("Location")), (302, "/s"))
        code, _, r = self.req("GET", "/b")  # 看板页已下线：旧书签、旧版 App 菜单也落到会话列表
        self.assertEqual((code, r.getheader("Location")), (302, "/s"))
        for path, cur in ((f"/{k}", f"/{k}") for k in here(("c", "s", "docs"))):
            body = self.req("GET", path)[1]
            self.assertIn('<nav class="tn"', body, path)
            self.assertIn(f'<a href="{cur}" aria-current=page aria-label=', body, path)
            self.assertEqual(body.count("aria-current=page"), 1, path)
            self.assertIn('<body class="tn-pad"' if path != "/s" else '<body class="home tn-pad"', body, path)  # 窄屏给底栏留位置
            self.assertNotIn('class="back"', body, path)  # 零散的「‹ 看板」没了
            self.assertNotIn('class="nav"', body, path)

    def test_chat_is_secondary_with_back_to_sessions(self):
        body = self.req("GET", "/s/" + Q)[1]
        self.assertIn('<a class="bk" href="/s"', body)
        self.assertIn('<nav class="tn sec"', body)
        self.assertIn("<body data-csrf", body)  # 二级页面不给底栏留位置（窄屏标签栏是隐藏的）
        marked = {p: " data-list>" in re.search(r"<body[^>]*>", self.req("GET", p)[1])[0] for p in ("/s", "/s/" + Q, "/docs", *(["/c"] if has("company") else []))}
        self.assertEqual(marked, {"/s": True, "/s/" + Q: True, "/docs": False, **({"/c": False} if has("company") else {})})  # 只有带会话列表的页面，入口才躺到列表底下
        self.assertIn('<a href="/s" aria-current=page aria-label="会话">', body)

    def test_reader_route_opens_directly(self):
        self.line()
        self.doc()
        for p in ("/docs/r?pane=" + Q + "&from=%2F", "/docs/r?doc=tower%2F%237%20%E6%96%B9%E6%A1%88.html"):
            code, body, r = self.req("GET", p)
            self.assertEqual(code, 200, p)
            self.assertIn('id="dd"', body)
            self.assertIn("connect-src 'self'", r.getheader("Content-Security-Policy"))
            self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))  # 页面自己不让别人嵌

    @needs('issues')
    def test_issues_routes_are_readonly_and_only_html_is_cached(self):
        import tower_plugins.issues.mirror_issues as issues
        with mock.patch.object(issues, "get") as get:
            for path, body, ctype, cache in (
                ("/issues", '<html><head></head><body>问题记录</body></html>', "text/html; charset=utf-8", "private, max-age=5"),
                ("/issues/m", '{"issues":[]}', "application/json", "no-store"),
            ):
                get.return_value = body, ctype
                code, actual, response = self.req("GET", path + "?q=test")
                self.assertEqual(code, 200)
                self.assertIn(body.split("<head>")[0], actual)
                self.assertEqual(response.getheader("Content-Type"), ctype)
                self.assertEqual(response.getheader("Cache-Control"), cache)
                self.assertIn("connect-src 'self'", response.getheader("Content-Security-Policy"))
                get.assert_called_with(path, path + "?q=test", srv.csrf(KEY))
            self.assertEqual(self.post("/issues", "{}")[0], 404)

    def test_cached_primary_html_keeps_device_settings_and_fresh_stuck_feed(self):
        self.line()
        body = self.req("GET", "/s")[1]
        self.assertIn(nav.stg.HEAD, body)  # 缓存 HTML 每次从当前 origin 的 localStorage 读字号
        f = self.tmp / "proj" / "p" / "s1.jsonl"
        def say(text):
            with f.open("a") as out:
                out.write(json.dumps({"type": "assistant", "message": {"role": "assistant",
                    "content": [{"type": "text", "text": text}]}}) + "\n")
        say("API Error: Connection lost mid-response.")
        for stuck in (True, False):
            code, data, r = self.req("GET", "/side/m")
            self.assertEqual((code, r.getheader("Cache-Control")), (200, "no-store"))
            self.assertEqual('class="stk"' in json.loads(data)["side"], stuck)
            say("恢复了")


class TestMaterialsUi(Pages):
    def test_feed_carries_doc_list_for_side_reader(self):
        """feed 带 docs：该会话的讲解页清单（最新在前），会话页左侧阅读区靠它出 iframe 和多份切换；没讲解页是空列表。"""
        clock = self.enterContext(mock.patch.object(mat.time, "monotonic", return_value=100))
        self.line()
        self.assertEqual(json.loads(self.req("GET", "/s/" + Q + "/m")[1])["docs"], [])
        self.doc()
        clock.return_value += 3.1
        docs = json.loads(self.req("GET", "/s/" + Q + "/m")[1])["docs"]
        self.assertEqual(len(docs), 1)
        self.assertEqual(set(docs[0]), {"key", "url", "title", "old", "unread", "mt"})  # mt：讲解页条 hover 显示修改时间、按它排最新在前
        self.assertTrue(docs[0]["url"].startswith("/f/"))
        page = self.req("GET", "/s/" + Q)[1]  # 首屏就带清单（data-docs），点入口不用等 feed，没拿到清单才会退回整页跳转
        raw = re.search(r'id="docbtn"[^>]*? data-docs="([^"]*)"', page).group(1)
        self.assertEqual(json.loads(html.unescape(raw)), docs)

    def test_doc_button_back_in_acts_title_row_clean(self):
        """手机/窄屏的讲解页入口回到右上 .acts 里（宽屏由 CSS 藏起、改用标题栏下的讲解页条）；标题 .hl 恢复原样，不再带第二行胶囊。"""
        self.line()
        self.doc()
        body = self.req("GET", "/s/" + Q)[1]
        hl = re.search(r'<div class="hl"[^>]*>(.*?)<div class="acts">', body, re.S).group(1)
        self.assertNotIn("docbtn", hl)
        self.assertNotIn("讲解页", hl)
        acts = body.split('<div class="acts">', 1)[1].split('id="matbtn"', 1)[0]
        self.assertIn('id="docbtn"', acts)
        self.assertIn(' data-docs="', acts)
        self.assertNotIn('class="tx">讲解页', acts)

    def test_doc_button_hidden_or_shown(self):
        clock = self.enterContext(mock.patch.object(mat.time, "monotonic", return_value=100))
        self.line()
        body = self.req("GET", "/s/" + Q)[1]
        self.assertIn('id="docbtn"', body)
        self.assertRegex(body, r'id="docbtn"[^>]*hidden')  # 没讲解页：藏起来
        self.doc()
        clock.return_value += 3.1
        body = self.req("GET", "/s/" + Q)[1]
        self.assertNotRegex(body, r'id="docbtn"[^>]*hidden')
        self.assertIn(f'href="/docs/r?pane={Q}&amp;from=%2Fs%2F{Q.replace("%", "%25")}"', body)  # 直达阅读视图，返回回对话
        self.assertRegex(body, r'id="docdot"(?! hidden)')  # 没读过：红点
        feed = json.loads(self.req("GET", "/s/" + Q + "/m")[1])
        self.assertTrue(feed["hasdoc"] and feed["matdot"])

    def test_doc_folder_button(self):
        clock = self.enterContext(mock.patch.object(mat.time, "monotonic", return_value=100))
        self.line()
        body = self.req("GET", "/s/" + Q)[1]
        self.assertRegex(body, r'id="docdir"[^>]*hidden')  # 没讲解页：藏起来
        self.doc("#7 货描 · 方案.html", 60)
        clock.return_value += 3.1
        body = self.req("GET", "/s/" + Q)[1]
        self.assertNotRegex(body, r'id="docdir"[^>]*hidden')
        self.assertIn("&quot;reveal&quot;: &quot;tower/#7 货描 · 方案.html&quot;", body)  # 最新一份的 栏目/相对路径，走 /open 白名单
        feed = json.loads(self.req("GET", "/s/" + Q + "/m")[1])
        self.assertEqual(json.loads(feed["docbody"]), {"reveal": "tower/#7 货描 · 方案.html"})

    @needs('company')
    def test_panel_contents(self):
        self.line(company="乙方", repo=str(self.repo))
        self.doc("#7 货描 · 修改方案.html", 60)
        self.doc("#7 旧稿（旧版）.html", 120)
        (self.tmp / "cos").mkdir()
        (self.tmp / "cos" / "乙方.html").write_text("x")
        os.environ["TOWER_MIRROR_ROOTS"] = json.dumps({"tower": str(self.h), "companies": str(self.tmp / "cos")})
        body = self.req("GET", "/s/" + Q)[1]
        self.assertIn("修改方案", body)  # 优先显示「 · 」后的子题，同时是类型标签
        self.assertIn("旧版 1 份", body)  # 旧版收起
        self.assertIn("公司 · 乙方", body)
        self.assertIn("/f/companies/%E4%B9%99%E6%96%B9.html", body)
        self.assertIn("&quot;doc&quot;: &quot;companies/乙方.html&quot;", body)  # 公司讲解页的 Mac 上打开
        self.assertIn('data-body="{&quot;doc&quot;: &quot;tower/#7 货描 · 修改方案.html&quot;}"', body)

    def test_menu_has_pin_and_park_but_no_mac_open(self):
        self.line()
        body = self.req("GET", "/s/" + Q)[1]
        self.assertIn(f'data-csrf="{srv.csrf(KEY)}"', body)
        # 会话页「⋯」菜单不再提供「Mac 上打开本页 / 打开会话」（用户点名删除）；顶层终端图标钮保留
        menu = body.split('<details class="menu">')[1].split("</details>")[0]
        self.assertNotIn(f'data-body="{{&quot;web&quot;: &quot;/s/{Q}&quot;}}"', menu)
        self.assertNotIn("Mac 上打开会话", menu)
        self.assertNotIn("Mac 上打开本页", menu)
        self.assertNotIn('class="mi macbtn"', menu)
        self.assertIn('class="mi pinbtn"', menu)  # 置顶与休眠（替代原停放）两个入口保留
        self.assertIn("data-sl-more", menu)

class TestEmbedAndSeen(Pages):
    def test_csp_only_opened_for_embed(self):
        self.doc()
        u = "/f/tower/%237%20%E6%96%B9%E6%A1%88.html"
        csp = self.req("GET", u)[2].getheader("Content-Security-Policy")
        self.assertIn("frame-ancestors 'none'", csp)
        code, body, r = self.req("GET", u + "?embed=1")
        self.assertIn("frame-ancestors 'self'", r.getheader("Content-Security-Policy"))
        self.assertNotIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))
        self.assertNotIn("对话 ›", body)  # 嵌在阅读视图里不再叠一个「对话 ›」
        self.assertIn("embed", body)  # 注入脚本里 embed 不跳 latest
        for p in ("/docs", "/s", "/c", "/"):
            self.assertIn("frame-ancestors 'none'", self.req("GET", p)[2].getheader("Content-Security-Policy"), p)
        self.assertIn("frame-ancestors 'none'", self.req("GET", "/f/tower/a.png")[2].getheader("Content-Security-Policy"))

    def test_open_writes_seen_but_head_and_404_do_not(self):
        self.doc()
        u = "/f/tower/%237%20%E6%96%B9%E6%A1%88.html"
        self.req("HEAD", u)
        self.req("GET", "/f/tower/nope.html")
        self.assertFalse((self.tmp / "seen.json").exists())
        self.req("GET", u + "?embed=1")
        self.assertIn("tower/#7 方案.html", json.loads((self.tmp / "seen.json").read_text()))


class TestOpenEndpoint(Pages):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(mirror_open, "_spawn", return_value=(202, "ok"))
        self.spawn = p.start()
        self.addCleanup(p.stop)

    def test_doc_opens_via_open_html_only_inside_roots(self):
        self.doc()
        self.assertEqual(self.post("/open", json.dumps({"doc": "tower/#7 方案.html"}))[0], 202)
        self.assertEqual(self.spawn.call_args[0][0][0], mirror_open.OPEN_HTML)
        self.spawn.reset_mock()
        for bad in ({"doc": "tower/../../x.html"}, {"web": "http://evil"}, {"task": 7}, {"a": 1, "b": 2}):
            self.assertEqual(self.post("/open", json.dumps(bad))[0], 400, bad)
        self.spawn.assert_not_called()

    def test_csrf_origin_and_size_still_enforced(self):
        body = json.dumps({"web": "/"})
        self.assertEqual(self.post("/open", body, token=False)[0], 403)
        self.assertEqual(self.post("/open", body, origin=False)[0], 403)
        self.assertEqual(self.post("/open", json.dumps({"web": "/", "x": "a" * 1100}))[0], 400)  # body 不超过 1KB
        self.assertEqual(self.post("/open", "not json")[0], 400)
        self.assertEqual(self.post("/open", "")[0], 400)
        self.spawn.assert_not_called()
        self.assertEqual(self.post("/open", body)[0], 202)


if __name__ == "__main__":
    unittest.main()
