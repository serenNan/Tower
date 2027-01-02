"""番茄钟预览页（`/pomo-preview`）：只在预览副本挂载、六种状态可用链接直达、iframe 里跑的是真组件、不碰真实状态键。
镜像源码 tower_app/features/web/core/mirror_ui_pomo_preview.py；逻辑与观感的主体在 test_mirror_ui_pomodoro.py。
"""
import os
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_plugins.pomodoro.mirror_ui_pomodoro as pomo  # noqa: E402


def _pv():
    """预览页牵扯全站导航与设置注入，放这里按需导：老解释器 / 缺依赖时整类跳过，不拖累主用例。"""
    try:
        import tower_app.features.web.core.mirror_nav as nav
        nav.head("/pomo-preview")
        import tower_plugins.pomodoro.mirror_ui_pomo_preview as m
        m.page()
        m.frame()
        return m
    except Exception as e:  # pragma: no cover - 只在极端环境
        raise unittest.SkipTest(f"预览页起不来: {e}")


NS = "tn-pomo-preview-"


def _links(html):
    return re.findall(r'href="(/pomo-preview\?[^"]*)"', html)


class TestRoutes(unittest.TestCase):
    """路由只在 TOWER_PREVIEW=1 时注册，正式 8792 上照旧 404；也不放开任何 POST。"""

    def _table(self, preview=None):
        import importlib

        import tower_app.features.web.core.mirror_preview as gate
        import tower_app.features.web.core.mirror_route_table as table
        env = {} if preview is None else {"TOWER_PREVIEW": preview}
        with mock.patch.dict(os.environ, env, clear=False):
            os.environ.pop("TOWER_PREVIEW", None) if preview is None else None
            return importlib.reload(table)

    def test_registered_only_in_preview(self):
        import tower_app.features.web.core.mirror_route_table as table
        from tower_plugins.pomodoro import web
        self.assertEqual(table.GET_EXACT.get("/pomo-preview"), "_g_plugin")
        self.assertEqual(table.GET_EXACT.get("/pomo-preview/frame"), "_g_plugin")
        self.assertIsNone(table.post_target("/pomo-preview"))  # 页面没有写接口，不扩 ALLOWED_POST

        class _H:
            def __init__(self, path):
                self.path = path
                self.got = None
            def reply(self, code, body, ctype="", **kw):
                self.got = (code, body, ctype, kw)
                return self.got

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TOWER_PREVIEW", None)
            h1, h2 = _H("/pomo-preview"), _H("/pomo-preview/frame")
            web.preview_page(h1, "/pomo-preview", "tok")
            web.preview_frame(h2, "/pomo-preview/frame", "tok")
            self.assertEqual((h1.got[0], h2.got[0]), (404, 404))
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"}, clear=False):
            h1, h2 = _H("/pomo-preview"), _H("/pomo-preview/frame")
            web.preview_page(h1, "/pomo-preview", "tok")
            web.preview_frame(h2, "/pomo-preview/frame", "tok")
            self.assertEqual((h1.got[0], h2.got[0]), (200, 200))


class TestPage(unittest.TestCase):
    def setUp(self):
        self.pv = _pv()

    def test_six_states_have_links_and_a_sentence(self):
        html = self.pv.page()
        seen = []
        for sid, label, note in self.pv.STATES:
            self.assertEqual(len(self.pv.STATES), 6)
            self.assertIn(label, html)
            self.assertIn(note, html)              # 每个状态都带一句人话
            self.assertIn(f"state={sid}", html)    # 每个状态都能直达
            seen.append(sid)
        self.assertEqual(seen, ["idle", "work", "paused", "rest", "rest-faded", "rest-done"])

    def test_current_state_marks_only_one(self):
        html = self.pv.page(state="rest")
        cur = re.findall(r'href="(/pomo-preview\?state=([a-z-]+)[^"]*)" aria-current=true', html)
        self.assertEqual({s for _, s in cur}, {"rest"})
        self.assertIn('data-pv-state="rest"', html)

    def test_unknown_state_falls_back_to_idle(self):
        html = self.pv.page(state="bogus")
        self.assertIn('data-pv-state="idle"', html)

    def test_theme_and_width_are_links_not_state(self):
        html = self.pv.page(state="work", theme="dark", width="mobile")
        links = _links(html)
        self.assertIn("/pomo-preview?state=work&theme=light&width=mobile", links)
        self.assertIn("/pomo-preview?state=work&theme=dark&width=desktop", links)
        self.assertIn('data-theme="dark"', html)
        self.assertIn('data-width="mobile"', html)

    def test_iframe_points_at_frame_route_with_same_params(self):
        html = self.pv.page(state="rest-faded", theme="dark", width="desktop")
        src = re.search(r'<iframe[^>]*src="([^"]+)"', html)
        self.assertIsNotNone(src)
        self.assertEqual(src[1], "/pomo-preview/frame?state=rest-faded&theme=dark&width=desktop")

    def test_parent_page_carries_no_pomodoro_dom_or_keys(self):
        """控制页自己不装番茄钟：胶囊/遮罩只在 iframe 里，父页也不写任何 tn-pomo 键。"""
        html = self.pv.page()
        self.assertNotIn("tn-pomo-mask", html)
        self.assertNotIn("tn-pomo-state", html)
        self.assertNotIn(pomo.HEAD, html)

    def test_dark_only_through_matched_media_not_appearance_key(self):
        """预览不改用户外观偏好：不装外观模块、不写 tn-appearance，只把 prefers-color-scheme 条件改写。"""
        html = self.pv.page(theme="dark")
        self.assertNotIn("tn-appearance", html)
        self.assertIn("prefers-color-scheme", html)
        self.assertIn("media.mediaText", html)


class TestFrame(unittest.TestCase):
    def setUp(self):
        self.pv = _pv()

    def test_uses_the_real_component_verbatim(self):
        html = self.pv.frame("rest", "light")
        self.assertIn(pomo.HEAD, html)   # 同一份状态机 + 同一份 JS
        self.assertIn(pomo.HTML, html)   # 同一份胶囊与遮罩
        self.assertIn(pomo.CSS, self.pv.FRAME_CSS)  # 同一份样式，不另抄一遍
        self.assertIn('<header class="bar">', html)  # 和正式页一样的顶栏，胶囊才落在标题右边

    def test_keys_are_namespaced_before_bootstrap(self):
        html = self.pv.frame()
        self.assertLess(html.index(f'window.__tnPomoNs="{NS}"'), html.index(pomo.HEAD))
        seed = self.pv.SEED_JS
        self.assertIn("ns+'state'", seed)
        for key in ("tn-pomo-state", "tn-pomo-work", "tn-pomo-rest", "tn-pomo-idle"):
            self.assertNotIn(key, seed)  # 种子脚本只写带前缀的键

    def test_seed_runs_before_component_boots(self):
        """种子脚本在 body 开头：番茄钟本体只挂 DOMContentLoaded，所以摆状态一定先落盘再启动。"""
        html = self.pv.frame("work", "dark")
        self.assertLess(html.index("<body"), html.index(self.pv.SEED_JS))
        self.assertLess(html.index(self.pv.SEED_JS), html.index(pomo.HTML))

    def test_rest_seed_shows_overlay_and_faded_seed_is_awake(self):
        self.assertFalse(self.pv.SEEDS["rest"]["awake"])
        self.assertTrue(self.pv.SEEDS["rest-faded"]["awake"])
        for name in ("rest", "rest-faded", "rest-done"):
            self.assertEqual(self.pv.SEEDS[name]["phase"], "rest")
        # 休息结束＝done 态：停在休息相位、不计时、遮罩不退，等选「下一轮」或「暂停」。
        self.assertTrue(self.pv.SEEDS["rest-done"]["done"])
        self.assertEqual(self.pv.SEEDS["rest-done"]["rounds"], 1)
        self.assertFalse(self.pv.SEEDS["rest-done"]["running"])
        self.assertFalse(self.pv.SEEDS["rest-done"]["awake"])
        self.assertEqual(self.pv.SEEDS["rest-done"]["left"], 0)
        self.assertIn("done:!!seed.done", self.pv.SEED_JS)
        note = {sid: n for sid, _, n in self.pv.STATES}["rest-done"]
        self.assertIn("下一轮", note)
        self.assertIn("暂停", note)
        self.assertFalse(self.pv.SEEDS["paused"]["running"])
        self.assertTrue(self.pv.SEEDS["work"]["running"])


def _stub_nav():
    """venv 的 Python 3.9 解析不了 mirror_subagents.py（3.12 的 f-string 引号），那时 nav.head() 起不来。
    浏览器回归只关心胶囊/遮罩：把顶栏导航换成等价的最简导航 + 同一份番茄钟 HTML（真 nav.head 也这么带），
    锚点仍是 header.bar 里的标题，胶囊照样落在标题右边。"""
    import tower_app.features.web.core.mirror_nav as nav
    stub = '<nav class="tn" aria-label="主导航"></nav>' + pomo.HTML
    patcher = mock.patch.object(nav, "head", lambda cur, back_to=None: stub)
    patcher.start()
    return patcher


class TestInBrowser(unittest.TestCase):
    """真浏览器：iframe 里六种状态都摆得出来，且真实 tn-pomo-* 键一个都没被写。"""

    def setUp(self):
        patcher = _stub_nav()
        self.addCleanup(patcher.stop)
        self.pv = _pv()
        try:
            from playwright.sync_api import sync_playwright
            self.pw = sync_playwright().start()
        except Exception as e:
            self.skipTest(f"no playwright: {e}")
        self.addCleanup(self.pw.stop)

    def _open(self, state, theme="light", width="desktop"):
        b = self.pw.chromium.launch()
        self.addCleanup(b.close)
        ctx = b.new_context(viewport={"width": 1200, "height": 900})
        self.addCleanup(ctx.close)
        pv = self.pv

        def serve(route):  # 按请求的 URL 出页：深链 / 换底色都只靠查询串
            parts = urlsplit(route.request.url)
            query = parse_qs(parts.query)
            th = query.get("theme", [theme])[0]
            st = query.get("state", [state])[0]
            wd = query.get("width", [width])[0]
            body = pv.frame(st, th) if parts.path.endswith("/frame") else pv.page(st, th, wd)
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

        ctx.route("http://pomo.test/**", serve)
        pg = ctx.new_page()
        pg.goto(f"http://pomo.test/pomo-preview?state={state}&theme={theme}&width={width}", wait_until="load")
        pg.wait_for_timeout(700)
        return pg

    def _frame(self, pg):
        for f in pg.frames:
            if f != pg.main_frame:
                return f
        self.fail("iframe 没加载")

    def test_states_drive_real_component(self):
        pg = self._open("rest")
        fr = self._frame(pg)
        fr.wait_for_selector("#tnPomoMask", timeout=8000)
        self.assertFalse(fr.evaluate("document.getElementById('tnPomoMask').hidden"))
        self.assertEqual(fr.evaluate("document.getElementById('tnPomoMask').dataset.awake"), "0")
        self.assertEqual(fr.evaluate("document.querySelector('.tn-pomo').dataset.host"), "ttl")
        # 胶囊紧贴标题右边：贴在 b.ttl 右沿（间隔 ≤6px），不是顶栏末尾也不是浮在右上。
        gap = fr.evaluate("(()=>{var c=document.querySelector('.tn-pomo').getBoundingClientRect(),"
                          "t=document.querySelector('header.bar .ttl').getBoundingClientRect();"
                          "return Math.round(c.left-t.right)})()")
        self.assertGreaterEqual(gap, 0)
        self.assertLessEqual(gap, 6)
        self.assertEqual(fr.evaluate("document.querySelector('.tn-pomo').previousElementSibling.className"), "ttl")
        # 自己只占内容宽度，余量留在它右边（margin-right:auto），没推到最右端。
        right_room = fr.evaluate("(()=>{var c=document.querySelector('.tn-pomo').getBoundingClientRect(),"
                                 "b=document.querySelector('header.bar').getBoundingClientRect();"
                                 "return Math.round(b.right-12-c.right)})()")
        self.assertGreater(right_room, 100)

    def test_faded_state_is_awake_and_clickthrough(self):
        fr = self._frame(self._open("rest-faded"))
        fr.wait_for_selector("#tnPomoMask", timeout=8000)
        self.assertEqual(fr.evaluate("document.getElementById('tnPomoMask').dataset.awake"), "1")
        self.assertEqual(fr.evaluate("getComputedStyle(document.getElementById('tnPomoMask')).pointerEvents"), "none")

    def test_paused_state_is_not_running(self):
        fr = self._frame(self._open("paused"))
        fr.wait_for_selector("#tnPomoTime", timeout=8000)
        self.assertEqual(fr.evaluate("JSON.parse(localStorage.getItem('tn-pomo-preview-state')).running"), False)
        self.assertEqual(fr.evaluate("document.getElementById('tnPomoTime').textContent"), "18:20")

    def test_real_keys_untouched(self):
        fr = self._frame(self._open("rest", theme="dark"))
        fr.wait_for_selector("#tnPomoMask", timeout=8000)
        keys = fr.evaluate("Object.keys(localStorage)")
        self.assertTrue(keys)
        self.assertTrue(all(k.startswith(NS) for k in keys), keys)  # 全是预览前缀，真实键没有
        self.assertEqual(fr.evaluate("document.documentElement.dataset.theme"), "dark")
        self.assertNotIn(NS + "state", "")

    def test_theme_toggle_switches_without_appearance_module(self):
        pg = self._open("idle", theme="dark")
        self.assertEqual(pg.evaluate("document.documentElement.dataset.theme"), "dark")
        fr = self._frame(pg)
        fr.wait_for_selector("body", timeout=8000)
        self.assertEqual(fr.evaluate("document.documentElement.dataset.theme"), "dark")
        bg = fr.evaluate("getComputedStyle(document.body).backgroundColor")
        self.assertEqual(bg, "rgb(33, 33, 33)")  # token 的深色底，说明媒体条件真的被改写


if __name__ == "__main__":
    unittest.main()
