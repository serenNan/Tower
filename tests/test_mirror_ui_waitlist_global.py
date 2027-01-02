"""「待你指示」全页圆钮：GET /waitlist/m 字段与颜色口径、全页脚本注入非会话页、会话页不重复、embed 不出、样式不重复。herdr 等外部全 mock。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as ms  # noqa: E402
import tower_app.features.web.chat.mirror_ui_waitlist as wl  # noqa: E402
import tower_app.features.web.core.mirror_nav as nav  # noqa: E402
import tower_app.features.web.core.mirror_route_table as routes  # noqa: E402
import tower_app.features.web.core.mirror_ui_waitlist_global as wlg  # noqa: E402
from test_mirror_nav import Pages  # noqa: E402
from tests.feature_file import plugin
from tests import jsguard  # noqa: E402
from tests.test_mirror_ui_waitlist import shortcut_events

PANE = "w1:p1"
Q = "w1%3Ap1"
ROWS = [{"line": "you", "target": "w1:p3", "id": "w1:p3", "name": "#3 急", "min": 2, "shell_min": None, "sum": "做完了", "tag": "urgent", "hub": "work", "tid": "3", "created": "c"},
        {"line": "you", "target": "w1:p4", "id": "w1:p4", "name": "#4 普", "min": 12, "shell_min": None, "sum": "", "tag": "normal", "hub": "personal"},
        {"line": "you", "target": "w1:p5", "id": "w1:p5", "name": "#5 稍", "min": 2, "shell_min": None, "sum": "", "tag": "later", "hub": "work"}]
FEED_FIELDS = {"waitlist", "wlcount", "wlhot", "wlidle", "items", "counts"}  # 会话页 feed 与 /waitlist/m 共有
CHAT_ONLY = {"wrec"}  # 只在会话页 feed：聊天栏顶部单行入口（/waitlist/m 不下发）
FIELDS = FEED_FIELDS | {"running"}  # running 只在 /waitlist/m（菜单栏数字）
LEGACY_FIELDS = {"waitlist", "wlcount", "wlhot", "wlidle"}  # 老前端/老测试只看这几个，必须原样保留


def setUpModule():
    """清单现在停用（wl.ON=False），代码还留着：这里在打开的状态下照常守着，停用的样子见 test_mirror_ui_bell_only。"""
    for on in (mock.patch.object(wl, "ON", True), mock.patch.object(wlg, "JS", wlg.script(True))):
        on.start()
        unittest.addModuleCleanup(on.stop)


class TestWaitlistData(unittest.TestCase):
    """waitlist_data 复用 sessions/enrich/_waitlist 链，不拼整页 feed。"""

    def feed(self, rows):
        with mock.patch.object(ms, "sessions", return_value=[("s", [])]), mock.patch.object(ms, "_enrich") as enrich, \
                mock.patch.object(ms.line_status, "waitlist", return_value=rows), mock.patch.object(ms, "_WL_CACHE", None):  # 每次调用都绕开缓存
            out = ms.waitlist_data()
        enrich.assert_called_once()
        return out

    def test_fields_match_session_feed(self):
        out = self.feed(ROWS)
        self.assertEqual(set(out), FIELDS)
        self.assertEqual(set(wl.data(ROWS)), FEED_FIELDS | CHAT_ONLY)  # 会话页 feed 里 **_waitlist 跟 /waitlist/m 同一份，只多聊天栏入口
        self.assertEqual({k: out[k] for k in LEGACY_FIELDS}, {k: wl.data(ROWS)[k] for k in LEGACY_FIELDS})  # 老字段不变

    def test_items_and_counts_are_structured(self):
        out = self.feed(ROWS)
        self.assertEqual([(i["id"], i["urgency"], i["hub"], i["age"]) for i in out["items"]],
                         [("3", "urgent", "work", "2 分钟"), ("", "normal", "personal", "12 分钟"), ("", "later", "work", "2 分钟")])
        self.assertEqual(out["items"][0]["title"], "#3 急")
        self.assertEqual(out["items"][0]["summary"], "做完了")
        self.assertEqual(out["items"][2]["summary"], "已完成当前步骤")  # 没摘要给兜底文字
        self.assertEqual(out["items"][0]["target"], "w1:p3")
        self.assertEqual(out["counts"], {"all": 3, "work": 2, "personal": 1})
        self.assertEqual(out["running"], 0)

    def test_running_counts_lines_only(self):
        groups = [("s", [{"id": "w1:r1", "line_root": "w1:r1", "line": "run"},  # 组长
                     {"id": "w1:r2", "line_root": "w1:r1", "line": "run"},  # 执行者不重复算
                     {"id": "w1:r3", "line_root": "w1:r3", "line": "you"}])]
        with mock.patch.object(ms, "sessions", return_value=groups), mock.patch.object(ms, "_enrich"), \
                mock.patch.object(ms.line_status, "waitlist", return_value=ROWS), mock.patch.object(ms, "_WL_CACHE", None):
            self.assertEqual(ms.waitlist_data()["running"], 1)

    def test_items_group_by_urgency_with_blocked_as_urgent(self):
        blocked = {"line": "old", "target": "w1:p9", "id": "w1:p9", "name": "等你点选", "min": None,
                   "shell_min": None, "sum": "", "tag": "normal", "hub": "work", "tid": "9"}
        it = wl.items([blocked])[0]
        self.assertEqual((it["urgency"], it["age"], it["summary"]), ("urgent", "弹框待点", "权限框 / 选择题"))  # 弹框归急、不当「刚停」

    def test_age_text_thresholds(self):
        self.assertEqual([wl.age_text(m) for m in (None, 0, 7, 59, 60, 300)], ["", "刚停", "7 分钟", "59 分钟", "1 小时", "5 小时"])

    def test_items_empty_when_no_rows(self):
        self.assertEqual(self.feed([])["items"], [])
        self.assertEqual(self.feed([])["counts"], {"all": 0, "work": 0, "personal": 0})

    def test_color_rules(self):
        hot = self.feed(ROWS)  # 有急的：红，只数急的
        self.assertEqual((hot["wlcount"], hot["wlhot"], hot["wlidle"]), ("1", True, False))
        yellow = self.feed(ROWS[1:])  # 无急有普通：黄，只数普通
        self.assertEqual((yellow["wlcount"], yellow["wlhot"], yellow["wlidle"]), ("1", False, False))
        grey = self.feed(ROWS[2:])  # 只剩稍后：灰
        self.assertEqual((grey["wlcount"], grey["wlhot"], grey["wlidle"]), ("1", False, True))
        none = self.feed([])
        self.assertEqual((none["waitlist"], none["wlcount"]), ("", ""))


class TestWaitlistCache(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ms, "_WL_CACHE", None)
        p.start()
        self.addCleanup(p.stop)

    def test_cached_within_ttl_then_recomputed(self):
        with mock.patch.object(ms, "sessions", return_value=[("s", [])]) as sessions, mock.patch.object(ms, "_enrich"), \
                mock.patch.object(ms.line_status, "waitlist", return_value=ROWS), mock.patch.object(ms.time, "monotonic") as clock:
            clock.return_value = 100.0
            first = ms.waitlist_data()
            clock.return_value = 103.9
            self.assertEqual(ms.waitlist_data(), first)  # 4 秒内不再算
            self.assertEqual(sessions.call_count, 1)
            clock.return_value = 104.1
            ms.waitlist_data()
            self.assertEqual(sessions.call_count, 2)  # 过期重算

    def test_concurrent_calls_compute_once(self):
        import threading
        import time
        def slow(*a, **k):
            time.sleep(0.2)
            return [("s", [])]
        with mock.patch.object(ms, "sessions", side_effect=slow) as sessions, mock.patch.object(ms, "_enrich"), \
                mock.patch.object(ms.line_status, "waitlist", return_value=ROWS):
            out = []
            ts = [threading.Thread(target=lambda: out.append(ms.waitlist_data())) for _ in range(5)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual(sessions.call_count, 1)  # 多标签页并发只算一次
        self.assertEqual(len(out), 5)
        self.assertTrue(all(o == out[0] for o in out))

    def test_failure_not_cached(self):
        with mock.patch.object(ms, "sessions", side_effect=[RuntimeError("x"), [("s", [])]]), mock.patch.object(ms, "_enrich"), \
                mock.patch.object(ms.line_status, "waitlist", return_value=ROWS):
            with self.assertRaises(RuntimeError):
                ms.waitlist_data()
            self.assertEqual(ms.waitlist_data()["wlcount"], "1")  # 失败不进缓存，下次照常算

    def test_returns_copy(self):
        with mock.patch.object(ms, "sessions", return_value=[("s", [])]), mock.patch.object(ms, "_enrich"), \
                mock.patch.object(ms.line_status, "waitlist", return_value=ROWS):
            ms.waitlist_data()["wlcount"] = "x"
            self.assertEqual(ms.waitlist_data()["wlcount"], "1")
            ms.waitlist_data()["items"].append({})  # 嵌套列表也不能被调用方改坏缓存
            self.assertEqual(len(ms.waitlist_data()["items"]), 3)


class TestRoute(Pages):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(ms, "_WL_CACHE", None)  # 接口用例不吃别的用例留下的 4 秒缓存
        p.start()
        self.addCleanup(p.stop)

    def test_route_registered_without_token_like_palette(self):
        self.assertEqual(routes.GET_EXACT["/waitlist/m"], "_g_waitlist")
        self.assertNotIn("/waitlist/m", routes.POST_EXACT)

    def test_endpoint_returns_json_fields(self):
        with mock.patch.object(ms.line_status, "waitlist", return_value=ROWS):
            code, body, r = self.req("GET", "/waitlist/m")
        self.assertEqual(code, 200)
        self.assertIn("application/json", r.getheader("Content-Type"))
        d = json.loads(body)
        self.assertEqual(set(d), FIELDS)
        self.assertEqual((d["wlcount"], d["wlhot"]), ("1", True))
        self.assertIn('href="/s/w1%3Ap3"', d["waitlist"])
        self.assertEqual(d["counts"]["all"], 3)  # 原生弹窗顶栏胶囊
        self.assertEqual(d["items"][0]["pane"], "w1:p3")

    def test_endpoint_error_is_503_without_traceback(self):
        import io
        from contextlib import redirect_stderr
        err = io.StringIO()
        with mock.patch.object(ms, "waitlist_data", side_effect=RuntimeError("boom")), redirect_stderr(err):
            code, body, _ = self.req("GET", "/waitlist/m")
        self.assertEqual(code, 503)
        self.assertNotIn("Traceback", body + err.getvalue())  # 不打 traceback 刷屏

    def test_endpoint_rejects_foreign_host(self):
        import http.client
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request("GET", "/waitlist/m", headers={"Host": "evil.example"})
        self.assertEqual(c.getresponse().status, 404)  # 跟其他 GET 一样先过 Host 校验


class TestInjection(Pages):
    def test_script_on_non_session_pages(self):
        for path in ("/", "/c", "/s", "/docs", "/todo", "/quota", "/ledger"):
            code, body, _ = self.req("GET", path)
            if code != 200:
                continue
            self.assertIn("window.__tnWlg", body, path)
            self.assertIn('fetch("/waitlist/m"', body, path)
            self.assertIn("#waitlist.wlg-pop", body, path)

    def test_session_page_has_single_button_and_single_list_css(self):
        body = self.req("GET", "/s/" + Q)[1]
        self.assertEqual(body.count(".wl-btn{width:38px"), 1)  # 样式只一份：会话页只补定位，列表样式随 NAV_CSS
        self.assertEqual(body.count("#waitlist{position:absolute"), 1)
        self.assertEqual(body.count('document.querySelector("#main .cw")'), 2)  # 原圆钮挂载 + 全页版让位检测
        self.assertIn("function wlgSession(){return !!document.querySelector(\"#main .cw\")}", body)
        self.assertIn("if(wlgSession()){wlOpen(false);WLW.remove();WL.remove();return false}", body)  # 会话页：全页版自行撤掉

    def test_embed_and_iframe_skip(self):
        self.assertIn('self!==top||/[?&]embed=1/.test(location.search)', wlg.JS)


class TestScript(unittest.TestCase):
    def test_js_syntax_and_no_dangling_calls(self):
        js = jsguard.scripts(wlg.JS)[0]
        self.assertEqual(jsguard.check_syntax(js), "")
        self.assertEqual([n for n in jsguard.undefined_calls(js) if n.startswith(("wl", "$"))], [])
        self.assertNotIn("__WLI__", js)
        self.assertNotIn("__SPRITE__", js)

    def test_behaviour_hooks(self):
        js = wlg.JS
        self.assertIn("function wlGo(a){location.href=a.getAttribute(\"href\")}", js)  # 点一行整页跳转
        self.assertIn("document.body.dataset.csrf", js)  # 改标签令牌
        self.assertIn('fetch("/sessions/tag"', js)
        self.assertIn('e.code==="KeyU"', js)  # ⌘U 复用
        self.assertIn("if(document.hidden||wlgBusy||!wlgPlace())return", js)  # 页面隐藏暂停
        self.assertIn("setInterval(wlgPoll,10000)", js)  # 10 秒一次
        self.assertIn('pomo.closest(".bar")', js)  # 有顶栏排末尾，没有就浮在同一个位置
        self.assertIn('bar.lastElementChild!==WLW', js)

    def test_error_keeps_last_data(self):
        js = wlg.JS
        self.assertIn("if(!r.ok)throw 0;return r.json()}).then(wlData).catch(function(){})", js)  # 503 / 网络错误什么都不动：圆钮保留上次数据

    def test_shortcuts_without_recommendation(self):
        self.assertEqual(shortcut_events(wlg.JS, False), [
            'prevent', 'blur', 'close', 'go:first', 'prevent', 'blur', 'open', 'selected',
            'prevent', 'close', 'prevent', 'blur'])

    def test_cmd_u_only_intercepted_when_button_visible(self):
        js = wl.CORE
        i = js.index('e.code==="KeyU"')
        seg = js[i:js.index("return}", i) + 7]
        self.assertLess(seg.index('WLW.classList.contains("none"))return'), seg.index("e.preventDefault()"))  # 先判圆钮存在且可见，再拦截

    def test_popup_below_settings_overlay(self):
        z = int(wlg.CSS.split("#waitlist.wlg-pop{")[1].split("z-index:")[1].split("}")[0])
        self.assertLess(z, 2147483000)
        self.assertGreater(z, 44)  # 高于番茄钟休息遮罩以外的页面层

    def test_nav_carries_script_and_css_once(self):
        self.assertEqual(nav.tabs("/").count("window.__tnWlg=1"), 1)
        self.assertEqual(nav.CSS.count(".wl-btn{width:38px"), 1)

    def test_button_is_small_but_keeps_44px_touch_area(self):
        self.assertIn(".wlg .wl-btn{position:relative;width:26px;height:26px;font-size:12px}", wlg.CSS)
        self.assertIn('@media (pointer:coarse){.wlg .wl-btn::after{content:"";position:absolute;inset:-9px}}', wlg.CSS)

    def test_floating_spot_matches_header_spot(self):
        self.assertIn('.wlg[data-at="float"],.wlg[data-at="page"]{position:fixed;top:calc(env(safe-area-inset-top) + 10px);right:12px;margin:0}', wlg.CSS)
        self.assertIn('@media (max-width:899px){.wlg[data-at="page"]{position:fixed}', wlg.CSS)
        self.assertNotIn("right:56px", wlg.CSS)  # 手机右上角不再摆设置齿轮
        self.assertNotIn("padding-right:56px", wlg.CSS)


class TestSameSpot(unittest.TestCase):
    """红圈在每种页头上都落在同一处，不压齿轮、铃铛、番茄钟，也不压页面自己的按钮。"""
    BAR = "<style>.bar{display:flex;align-items:center;min-height:52px;padding:0 12px 0 16px}.ttl{flex:1}</style>"
    HEADS = {  # 三种摆法：排进顶栏末尾 / 额度页钉在页面上 / 没有标题时浮着
        "bar": '<header class="bar">NAV<b class="ttl">问题记录</b><button class="own">刷新</button></header>',
        "page": '<main style="padding:6px 12px"><header class="qh" style="display:flex;align-items:center;min-height:52px"><h1>额度总览</h1></header></main>NAV',
        "float": '<header class="bar"><button class="own">雷达</button></header>NAV',
    }

    def spots(self, viewport, count=7, pomo_on=True):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        from tower_plugins.notify import mirror_ui_notify_inbox as inbox
        from tower_plugins.pomodoro import mirror_ui_pomodoro as pomo
        out = {}
        for kind, head in self.HEADS.items():
            off = "" if pomo_on else "document.documentElement.dataset.pomoOff='1';"
            fixture = ('<!doctype html><head><meta charset="utf-8"><style>*{margin:0;box-sizing:border-box}</style>' + self.BAR
                       + "<style>" + nav.CSS + inbox.CSS + "</style><script>" + off
                       + "window.fetch=async url=>new Response(JSON.stringify(url==='/waitlist/m'?{waitlist:'',wlcount:" + str(count)
                       + ",wlhot:1,wlidle:0}:{items:[],unread:0}))</script>" + pomo.HEAD
                       + '</head><body class="tn-pad">' + head.replace("NAV", nav.tabs("/todo")) + inbox.JS + "</body>")
            out[kind] = PerfDockLayoutTest.run_browser(self, """
              await page.waitForFunction(()=>document.querySelector('.wlg .ni-bell')&&document.querySelector('.tn-pomo')?.dataset.host);
              await page.waitForTimeout(2200);
              return page.evaluate(()=>{const box=e=>{const r=e.getBoundingClientRect();return {l:r.left,t:r.top,r:r.right,b:r.bottom}};
                const shown=e=>e.checkVisibility()&&e.getBoundingClientRect().width>0;
                const w=document.querySelector('.wlg'),btn=w.querySelector('.wl-btn'),bell=w.querySelector('.ni-bell'),gear=document.querySelector('#tnSet');
                const spot=e=>{const r=box(e);return [Math.round(innerWidth-r.r),Math.round((r.t+r.b)/2)]};
                const all=[btn,bell,gear,...document.querySelectorAll('.own,.ttl,h1,.tn-pomo')].filter(shown),clash=[];
                all.forEach((x,i)=>all.slice(i+1).forEach(y=>{const p=box(x),q=box(y);
                  if(p.r>q.l+.5&&p.l<q.r-.5&&p.b>q.t&&p.t<q.b)clash.push([x.className||x.id||x.tagName,y.className||y.id||y.tagName])}));
                return {at:w.dataset.at,btn:shown(btn)?spot(btn):null,bell:spot(bell),size:Math.round(btn.getBoundingClientRect().width),clash}});
            """, viewport, fixture)
        return out

    def check(self, *args, **kw):
        spots = self.spots(*args, **kw)
        self.assertEqual({kind: s["at"] for kind, s in spots.items()}, {kind: kind for kind in self.HEADS})  # 三种摆法都真的走到
        self.assertEqual([s["clash"] for s in spots.values()], [[], [], []])
        self.assertEqual(len({json.dumps([s["btn"], s["bell"]]) for s in spots.values()}), 1, spots)
        return spots["bar"]

    def test_phone(self):
        got = self.check({"width": 390, "height": 844}, count=12)
        self.assertEqual((got["size"], got["bell"][0]), (26, 12))  # 手机右上角不再摆齿轮，铃铛靠右 12px

    def test_desktop(self):
        self.assertEqual(self.check({"width": 1280, "height": 800})["bell"][0], 12)

    def test_no_count_keeps_bell_in_place(self):
        got = self.check({"width": 390, "height": 844}, count=0)
        self.assertEqual((got["btn"], got["bell"][0]), (None, 12))

    def test_pomodoro_off_still_pins_right(self):
        self.assertEqual(self.check({"width": 390, "height": 844}, pomo_on=False)["bell"][0], 12)

    def test_notch_and_scroll_never_cover_page_tabs(self):
        """带刘海的手机上，额度页和停放页滚到哪，右上角的钮都只压在垫了底色的页头上，不压切换栏 / 筛选。"""
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        from tower_plugins.quota import mirror_quota_page as quota
        from tower_plugins.notify import mirror_ui_notify_inbox as inbox
        from tower_plugins.parking import mirror_park_page as park
        from tower_plugins.pomodoro import mirror_ui_pomodoro as pomo
        tabs = "".join(f'<button class="row" style="flex:1;min-height:44px">{t}</button>' for t in ("总览", "消耗排行", "派活分工"))
        for name, css, main in (("额度", quota.CSS, "qp"), ("停放", park.CSS, "lg-wrap pk")):
            fixture = ("<!doctype html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,viewport-fit=cover'><style>"
                       + css + inbox.CSS + "</style><script>window.fetch=async url=>new Response(JSON.stringify(url==='/waitlist/m'"
                       "?{waitlist:'',wlcount:6,wlhot:1,wlidle:0}:{items:[],unread:2}))</script>" + pomo.HEAD
                       + f'</head><body class="tn-pad"><main class="{main}"><header class="qh"><h1>标题</h1></header>'
                       + f'<nav style="display:flex">{tabs}</nav><div style="height:2400px"></div></main>' + nav.tabs("/quota") + inbox.JS + "</body>")
            got = PerfDockLayoutTest.run_browser(self, """
              const cdp=await page.context().newCDPSession(page);
              await cdp.send('Emulation.setSafeAreaInsetsOverride',{insets:{top:59,topMax:59,bottom:34,bottomMax:34}});
              await page.waitForFunction(()=>document.querySelector('.wlg .ni-bell')&&document.querySelector('.tn-pomo')?.dataset.host==='qh');
              await page.waitForTimeout(1500);
              return page.evaluate(async()=>{const out={title:document.querySelector('h1').getBoundingClientRect().top,hit:[]};
                for(const y of [0,20,40,60,90,200]){scrollTo(0,y);await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                  for(const sel of ['.wlg .wl-btn','.wlg .ni-bell']){const r=document.querySelector(sel).getBoundingClientRect();
                    for(let dx=2;dx<r.width;dx+=6)for(let dy=2;dy<r.height;dy+=6){const s=document.elementsFromPoint(r.left+dx,r.top+dy);
                      const row=s.findIndex(e=>e.classList.contains('row')),head=s.findIndex(e=>e.classList.contains('qh'));
                      if(row>=0&&(head<0||head>row)){out.hit.push(sel+'@'+y);dx=1e9;break}}}}
                return out});
            """, {"width": 395, "height": 858}, fixture)
            with self.subTest(name):
                self.assertGreaterEqual(got["title"], 59)   # 标题不钻进状态栏
                self.assertEqual(got["hit"], [])

    def test_bar_stays_put_when_page_scrolls(self):
        """公司 / 讲解页往下滚，顶栏留在原位垫着右上角的钮；body 一旦成了滚动容器，顶栏就跟着滑走、齿轮压内容。"""
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        company = plugin('company', 'mirror_company_ui')
        from tower_plugins.notify import mirror_ui_notify_inbox as inbox
        from tower_plugins.pomodoro import mirror_ui_pomodoro as pomo
        from tower_plugins.docs import mirror_docs_ui as docs
        rows = '<div class="row" style="display:block;height:40px;width:130vw">一行内容</div>' * 60   # 比屏幕宽：横向仍不许滚
        for name, css in ((("公司", company.CSS),) if company else ()) + (("讲解", docs.CSS),):
            fixture = ("<!doctype html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,viewport-fit=cover'><style>"
                       + css + inbox.CSS + "</style><script>window.fetch=async url=>new Response(JSON.stringify(url==='/waitlist/m'"
                       "?{waitlist:'',wlcount:6,wlhot:1,wlidle:0}:{items:[],unread:2}))</script>" + pomo.HEAD
                       + f'</head><body class="tn-pad"><header class="bar">{nav.tabs("/c")}<span class="ttl">标题</span></header>'
                       + f"<main>{rows}</main>" + inbox.JS + "</body>")
            got = PerfDockLayoutTest.run_browser(self, """
              const cdp=await page.context().newCDPSession(page);
              await cdp.send('Emulation.setSafeAreaInsetsOverride',{insets:{top:59,topMax:59,bottom:34,bottomMax:34}});
              await page.waitForFunction(()=>document.querySelector('.wlg .ni-bell'));
              await page.waitForTimeout(1500);
              return page.evaluate(async()=>{const out={bar:[],hit:[]};
                for(const y of [0,20,40,70,110,300]){scrollTo(50,y);await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                  out.bar.push([scrollX,scrollY-y,Math.round(document.querySelector('.bar').getBoundingClientRect().top)]);
                  for(const sel of ['.wlg .wl-btn','.wlg .ni-bell']){const r=document.querySelector(sel).getBoundingClientRect();
                    const s=document.elementsFromPoint(r.left+r.width/2,r.top+r.height/2),row=s.findIndex(e=>e.classList.contains('row')),bar=s.findIndex(e=>e.classList.contains('bar'));
                    if(r.bottom<=0||row>=0&&(bar<0||bar>row))out.hit.push(sel+'@'+y)}}
                return out});
            """, {"width": 395, "height": 858}, fixture)
            with self.subTest(name):
                self.assertEqual(got, {"bar": [[0, 0, 0]] * 6, "hit": []})

    def test_body_never_becomes_scroll_container(self):
        """不跑真浏览器也拦得住：body 用 clip 截横向溢出，用 hidden 会让顶栏的 sticky 失效。"""
        company = plugin('company', 'mirror_company_ui')
        from tower_plugins.docs import mirror_docs_ui as docs
        for css in ([company.CSS] if company else []) + [docs.CSS]:
            self.assertIn("html{overflow-x:hidden}body{overflow-x:clip}", css)
            self.assertNotRegex(css, r"(^|[},])\s*body\{[^}]*overflow-x:hidden")


if __name__ == "__main__":
    unittest.main()
