"""「看屏」：终端实时快照接口 + CrossDesk 远程桌面页 + 顶栏按钮/浮层接线。

钉住四件事：
1. GET /s/<pane>/screen 复用只读脱敏读屏（200/404/502），不发按键、不落盘；
2. `.local/crossdesk.env` 与环境变量的优先级、未配置安全降级、非法 URL scheme 防护；
3. 远程页 CSP 只放行配置的源站，CSP / CSP_BOARD 一个字都不放宽；
4. /remote/crossdesk 页面内容（iframe、复制按钮、未配置提示、没密码不泄密）与路由/顶栏接线。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tower_plugins.remote_desktop.crossdesk as cd  # noqa: E402
import tower_app.features.web.chat.mirror_screen as mirror_screen  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_plugins.remote_desktop.ui_screen as sc  # noqa: E402
import tower_app.features.web.chat.mirror_ui_toolbar as tb  # noqa: E402
import tower_app.features.web.core.mirror_csp as csp  # noqa: E402
import tower_app.features.web.core.mirror_route_table as routes  # noqa: E402
import tower_app.features.web.core.mirror_ui_morebtn as mb  # noqa: E402
from tests import jsguard  # noqa: E402

PANE = "w3J:p1SK"


def envfile(values):
    """临时 crossdesk.env（不进仓库）；返回 (path, TOWER_CROSSDESK_ENV 值)。"""
    d = tempfile.mkdtemp()
    path = Path(d, "crossdesk.env")
    path.write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n", encoding="utf-8")
    return path


class TestScreenRoute(unittest.TestCase):
    """GET /s/<pane>/screen：只读脱敏画面，三种状态码。"""

    def test_ok_returns_text_at_state(self):
        with mock.patch.object(mirror_screen, "read_screen", return_value="queued message\n$ git status") as read:
            code, out = mirror_screen.get({"id": PANE, "sid": "s1"})
        self.assertEqual(code, 200)
        self.assertEqual(out["state"], "ok")
        self.assertEqual(out["text"], "queued message\n$ git status")
        self.assertTrue(out["at"])
        read.assert_called_once_with(PANE, cached=True)

    def test_missing_pane_is_404_without_reading(self):
        with mock.patch.object(mirror_screen, "read_screen") as read:
            code, out = mirror_screen.get(None)
        self.assertEqual(code, 404)
        self.assertEqual(out["state"], "missing")
        read.assert_not_called()

    def test_unreadable_is_502_not_blank_ok(self):
        with mock.patch.object(mirror_screen, "read_screen", return_value=None):
            code, out = mirror_screen.get({"id": PANE, "sid": "s1"})
        self.assertEqual(code, 502)
        self.assertEqual(out["state"], "unavailable")
        self.assertIn("error", out)

    def test_route_is_registered_under_session_and_stays_read_only(self):
        self.assertEqual(routes.get_name(f"/s/{PANE}/screen"), "_g_session")
        self.assertNotIn("/screen", routes.POST_EXACT)  # 快照接口没有写入口
        self.assertIsNone(routes.post_target(f"/s/{PANE}/screen"))


class TestCrossdeskConfig(unittest.TestCase):
    """优先级：环境变量 > .local/crossdesk.env > 空；URL 只认 http/https。"""

    def setUp(self):
        self.path = envfile({"CROSSDESK_URL": "https://rd.example.com", "CROSSDESK_DEVICE_ID": "FILE-DEV",
                             "CROSSDESK_PASSWORD": "file-pass"})
        patcher = mock.patch.dict(os.environ, {"TOWER_CROSSDESK_ENV": str(self.path)}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in ("CROSSDESK_URL", "CROSSDESK_DEVICE_ID", "CROSSDESK_PASSWORD"):
            os.environ.pop(key, None)
            self.addCleanup(os.environ.pop, key, None)

    def test_file_is_default_source(self):
        cfg = cd.config()
        self.assertEqual((cfg["url"], cfg["device"], cfg["password"]), ("https://rd.example.com", "FILE-DEV", "file-pass"))
        self.assertEqual(cfg["env"], str(self.path))

    def test_env_var_wins_over_file(self):
        os.environ["CROSSDESK_DEVICE_ID"] = "ENV-DEV"
        os.environ["CROSSDESK_URL"] = "http://lan.example.com:8899"
        cfg = cd.config()
        self.assertEqual((cfg["device"], cfg["url"]), ("ENV-DEV", "http://lan.example.com:8899"))
        self.assertEqual(cfg["password"], "file-pass")  # 文件里的其余键照读

    def test_empty_env_var_disables_value(self):
        os.environ["CROSSDESK_DEVICE_ID"] = ""
        self.assertEqual(cd.config()["device"], "")

    def test_env_path_override_and_missing_file(self):
        with mock.patch.dict(os.environ, {"TOWER_CROSSDESK_ENV": "/tmp/no-such-crossdesk.env"}):
            cfg = cd.config()
        self.assertEqual(cfg["url"], cd.DEFAULT_URL)
        self.assertEqual((cfg["device"], cfg["password"]), ("", ""))
        self.assertEqual(cfg["env"], "/tmp/no-such-crossdesk.env")

    def test_default_path_is_repo_local_and_behind_worktree(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TOWER_CROSSDESK_ENV", None)
            path = cd.env_path()
        self.assertEqual(path.name, "crossdesk.env")
        self.assertEqual(path.parent.name, ".local")
        self.assertNotIn("/.claude/worktrees/", str(path))  # worktree 里截回主仓库，和 tower.env 一致

    def test_unsafe_scheme_falls_back_to_default(self):
        for bad in (
            "javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "",
            "https://user:pw@host/x",
            "https://a.com;default-src", "https://a.com evil.com/x", "https://a.com'unsafe-inline'/x",
        ):
            with self.subTest(bad=bad):
                os.environ["CROSSDESK_URL"] = bad
                cfg = cd.config()
                self.assertEqual(cfg["url"], cd.DEFAULT_URL)
                self.assertEqual(cfg["origin"], "https://web.crossdesk.cn")

    def test_origin_and_trailing_slash(self):
        os.environ["CROSSDESK_URL"] = "https://dev.crossdesk.cn/app/"
        cfg = cd.config()
        self.assertEqual(cfg["url"], "https://dev.crossdesk.cn/app")
        self.assertEqual(cfg["origin"], "https://dev.crossdesk.cn")

    def test_password_never_logged_or_echoed_by_module(self):
        src = Path(cd.__file__).read_text(encoding="utf-8")
        self.assertNotIn("print(", src)
        self.assertNotIn("logging", src)
        self.assertNotIn("log.", src)
        # 密码只由页面渲染拿出去；config() 之外的公开函数不另外拼它
        self.assertEqual(cd.origin(cd.config()["url"]), "https://rd.example.com")


class TestCsp(unittest.TestCase):
    """CSP_REMOTE 只在 CSP_BOARD 上放行一条 frame-src，别的一律不动。"""

    def test_remote_policy_only_adds_frame_src(self):
        policy = csp.csp_remote("https://web.crossdesk.cn")
        self.assertEqual(policy, csp.CSP_BOARD + "; frame-src https://web.crossdesk.cn")
        self.assertEqual(csp.CSP_REMOTE, csp.csp_remote("https://web.crossdesk.cn"))

    def test_base_policies_untouched(self):
        self.assertEqual(csp.CSP, "default-src 'self' 'unsafe-inline' data: blob:; connect-src 'none'; "
                                  "form-action 'self'; frame-ancestors 'none'")
        self.assertEqual(csp.CSP_BOARD, csp.CSP.replace("connect-src 'none'", "connect-src 'self'"))
        self.assertEqual(csp.CSP_EMBED, csp.CSP_BOARD.replace("frame-ancestors 'none'", "frame-ancestors 'self'"))
        self.assertEqual(csp.CSP_TASK, csp.CSP_EMBED + "; frame-src 'self'")
        for base in (csp.CSP, csp.CSP_BOARD, csp.CSP_EMBED, csp.CSP_TASK):  # 新增策略不回流到旧常量
            self.assertNotIn("crossdesk", base)

    def test_page_csp_uses_configured_origin(self):
        policy = cd.csp({"origin": "https://dev.crossdesk.cn"})
        self.assertTrue(policy.startswith(csp.CSP_BOARD))
        self.assertTrue(policy.endswith("frame-src https://dev.crossdesk.cn"))


class TestCrossdeskPage(unittest.TestCase):
    """/remote/crossdesk 渲染：iframe / 复制按钮 / 未配置提示 / 没密码不泄密。"""

    def cfg(self, **kw):
        base = {"url": "https://web.crossdesk.cn", "origin": "https://web.crossdesk.cn",
                "device": "", "password": "", "env": "/repo/.local/crossdesk.env"}
        base.update(kw)
        return base

    def test_frame_and_controls(self):
        h = cd.page(PANE, self.cfg(device="DEV-123", password="s3cret"))
        self.assertIn('src="https://web.crossdesk.cn"', h)
        self.assertIn('allow="clipboard-write; fullscreen"', h)
        self.assertNotIn("clipboard-read", h)  # 不让远端 iframe 无手势读剪贴板密码
        self.assertIn('href="/s/w3J:p1SK"', h)  # 返回会话
        self.assertIn('data-copy="DEV-123"', h)  # 复制 ID
        self.assertNotIn("rd-dev", h)  # 顶部不展示明文设备号，保持单行紧凑
        self.assertIn('data-copy="s3cret"', h)  # 配了密码才有复制密码
        self.assertIn("env(safe-area-inset-top)", h)  # iPhone 灵动岛/刘海顶部安全区留白
        self.assertIn("env(safe-area-inset-top)", sc.CSS)  # 快照浮层同样避让安全区
        self.assertIn("复制密码", h)
        self.assertIn('target="_blank" rel="noopener noreferrer"', h)  # 新窗口打开官方页兜底
        self.assertNotIn("还没配置设备 ID", h)

    def test_no_password_means_no_password_button(self):
        h = cd.page(PANE, self.cfg(device="DEV-123"))
        self.assertNotIn("复制密码", h)
        self.assertNotIn('data-copy=""', h)
        self.assertIn('data-copy="DEV-123"', h)

    def test_unconfigured_device_shows_hint_not_error(self):
        h = cd.page("", self.cfg())
        self.assertIn("还没配置设备 ID", h)
        self.assertIn("CROSSDESK_DEVICE_ID", h)
        self.assertIn("/repo/.local/crossdesk.env", h)  # 告诉用户写哪个文件
        self.assertIn('href="/s"', h)  # 没 pane 时返回会话列表
        self.assertIn("<iframe", h)  # 仍可先去官方页手动登录
        self.assertNotIn("复制密码", h)

    def test_escapes_config_values(self):
        h = cd.page(PANE, self.cfg(device='"><script>x</script>', password="a<b"))
        self.assertNotIn("<script>x</script>", h)
        self.assertIn("&quot;&gt;&lt;script&gt;", h)
        self.assertIn('data-copy="a&lt;b"', h)


class TestCrossdeskRoute(unittest.TestCase):
    """路由分发与整体接线。"""

    def test_exact_route_registered(self):
        self.assertEqual(routes.GET_EXACT.get("/remote/crossdesk"), "_g_plugin")
        self.assertIsNone(routes.post_target("/remote/crossdesk"))

    def test_handler_renders_page_with_pane_and_csp(self):
        from tests.test_mirror_server_routes import _get_handler
        h = _get_handler()
        h.path = f"/remote/crossdesk?pane={PANE}"
        with mock.patch.object(cd, "config", return_value={"url": "https://web.crossdesk.cn", "origin": "https://web.crossdesk.cn",
                                                          "device": "D1", "password": "", "env": "/e"}), \
                mock.patch.object(cd, "page", return_value="<html>rd</html>") as page, \
                mock.patch.object(cd, "csp", return_value="POLICY") as csp_mock:
            h.route("/remote/crossdesk", "tok")
            page.assert_called_once()
            self.assertEqual(page.call_args.args[0], PANE)
        self.assertEqual(h.reply.call_args.args[0], 200)
        self.assertEqual(h.reply.call_args.kwargs["csp"], "POLICY")
        self.assertTrue(csp_mock.called)

    def test_bad_pane_is_ignored_not_500(self):
        from tests.test_mirror_server_routes import _get_handler
        h = _get_handler()
        h.path = "/remote/crossdesk?pane=<script>"
        with mock.patch.object(cd, "page", return_value="x") as page:
            h.route("/remote/crossdesk", "tok")
        self.assertEqual(page.call_args.args[0], "")


class TestToolbarWiring(unittest.TestCase):
    """顶栏按钮、窄屏菜单、脚本接进会话页。"""

    def test_toolbar_registers_screen_icon(self):
        self.assertIn('["screen",".head .acts>.sc-btn","看屏"]', tb.JS)
        self.assertNotIn('"screen"', tb.JS.split("DH=")[1].split("]")[0])  # 默认宽屏直接可见，右键可隐藏

    def test_narrow_menu_has_screen_proxy(self):
        self.assertIn(('看屏', ".head .acts>.sc-btn", "screen"), [(x['label'], x['for'], x['key']) for x in mb.TILES])
        self.assertRegex(mb.CSS, r"\.head\.hm \.acts>\.sc-btn[^{}]*\{display:none!important\}")
        self.assertIn('data-m="screen"', mb.items())

    def test_wired_into_session_page(self):
        self.assertIn(tb.JS, ui.JS)
        self.assertIn(sc.JS, ui.page_js())
        self.assertIn(sc.CSS, ui.page_css())

    def test_button_js_contract(self):
        self.assertIn(".head .acts", sc.JS)  # 注入会话页顶栏
        self.assertIn('className="pill ico sc-btn"', sc.JS)
        self.assertIn('fetch("/focus"', sc.JS)  # 切远程桌面先聚焦终端
        self.assertIn("X-Board-Token", sc.JS)
        self.assertIn('"/remote/crossdesk?pane="', sc.JS)
        self.assertIn("/screen", sc.JS)
        self.assertIn('class="sc-pre"', sc.JS)  # 等宽 pre 展示画面
        self.assertIn("sc-refresh", sc.JS)
        self.assertIn("sc-remote", sc.JS)
        for name in ("localStorage", "document.cookie"):
            self.assertNotIn(name, sc.JS)  # 不缓存画面、不读 cookie
        self.assertNotIn("innerHTML=d", sc.JS)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax_and_defined_names(self):
        self.assertEqual(jsguard.check_syntax(sc.JS), "")
        self.assertEqual(jsguard.check_syntax(tb.JS), "")
        self.assertEqual(jsguard.check_syntax(mb.JS), "")
        # 并进会话闭包后只用页面里已有的名字
        page = jsguard.scripts(ui.JS)[0]
        missing = set(jsguard.undefined_calls(page)) - {"$", "c", "gap", "down", "hooks", "mounts", "tnCopy", "P",
                                                        "ordereds", "REPLY"} - set(jsguard.undefined_calls(sc.JS))
        self.assertTrue(missing - {n for n in missing if n in page} == set())

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_snapshot_flow_in_node(self):
        """点按钮 → GET /s/<pane>/screen 一次 → pre 里出现画面；切远程桌面先 POST /focus 再跳。"""
        src = r'''
var P="w3J:p1SK",mounts=[],hooks=[],fetched=[],added=null,nav=null,docL={},pre=null,msg=null,at=null,btn=null;
function el(tag){var e={tagName:(tag||"div").toUpperCase(),style:{},dataset:{},children:[],hidden:false,textContent:"",className:"",id:"",
 innerHTML:"",setAttribute:function(k,v){this[k]=v},appendChild:function(c){this.children.push(c);return c},remove:function(){}};
 e.classList={add:function(){},remove:function(){},toggle:function(){},contains:function(){return false}};
 e.querySelector=function(s){if(s===".sc-pre")return pre;if(s===".sc-msg")return msg;
  if(s===".sc-at")return at;return null};
 e.querySelectorAll=function(){return[]};e.closest=function(){return null};return e}
var body=new el("body");body.dataset={csrf:"TOK"};body.appendChild=function(c){added=c;return c};
var head=new el("div");head.className="head";
var acts=new el("div");acts.querySelector=function(){return null};
var main=new el("div");main.dataset={pid:"w3J:p1SK"};
function $(id){return id==="main"?main:null}
var document={body:body,createElement:el,
 querySelector:function(s){if(s===".main .head")return head;if(s===".head .acts")return acts;return null},
 getElementById:$,addEventListener:function(k,f){(docL[k]=docL[k]||[]).push(f)}};
var window=globalThis,opened=[],location={href:"http://h:8792/s/w3J:p1SK"};
window.open=function(u,t,f){opened.push({u:u,t:t,f:f});return {}};
var resp={ok:true,status:200,json:function(){return Promise.resolve({text:"queued\n$ git status",at:"2026-01-02T03:04:05+00:00",state:"ok"})}};
function fetch(u,o){fetched.push({u:u,o:o});return Promise.resolve(resp)}
pre=el("pre");msg=el("p");at=el("span");  // 浮层内部节点（innerHTML 由浏览器补，这里手工给桩）
'''
        def run(actions):
            r = subprocess.run(["node", "-e", src + sc.JS + actions], capture_output=True, text=True, timeout=30)
            if r.returncode:
                raise AssertionError(r.stderr[-1200:])
            return json.loads(r.stdout) if r.stdout.strip().startswith("{") else None
        # 1) 注入按钮 → 点击 → 只发一次 GET /screen，画面进 pre，时间进 at
        out = run(r'''
mounts.forEach(function(f){f()});
if(!acts.children.length)throw Error("没注入看屏按钮");
btn=acts.children[0];
if(btn.className.indexOf("sc-btn")<0)throw Error("按钮类名不对:"+btn.className);
if(btn.innerHTML.indexOf("<svg")<0)throw Error("按钮没图标");
if(btn.title!=="看屏")throw Error("按钮标题不对");
docL.click.forEach(function(f){f({target:{closest:function(s){return s===".sc-btn"?{}:null}},preventDefault:function(){}})});
setTimeout(function(){
 console.log(JSON.stringify({urls:fetched.map(function(x){return x.u}),method:fetched[0].o.method||"GET",
  layerHidden:added.hidden,pre:pre&&pre.textContent,at:at&&at.textContent,btnTitle:btn.title}));
 process.exit(0)},30);
''')
        self.assertEqual(out["urls"], ["/s/w3J%3Ap1SK/screen"])
        self.assertEqual(out["method"], "GET")
        self.assertEqual(out["layerHidden"], False)
        self.assertIn("queued", out["pre"])
        self.assertIn("2026-01-02 03:04:05", out["at"])
        # 2) 切远程桌面：发 POST /focus（带 CSRF）并同步新窗打开，切会话不销毁远程连接
        out = run(r'''
mounts.forEach(function(f){f()});
docL.click.forEach(function(f){f({target:{closest:function(s){return s===".sc-btn"?{}:null}},preventDefault:function(){}})});
setTimeout(function(){
 docL.click.forEach(function(f){f({target:{closest:function(s){return s===".sc-remote"?{}:null}},preventDefault:function(){}})});
 setTimeout(function(){
  console.log(JSON.stringify({focus:fetched.filter(function(x){return x.u==="/focus"}).map(function(x){return {method:x.o.method,tok:x.o.headers["X-Board-Token"],body:x.o.body}}),
   opened:opened,href:location.href}));
  process.exit(0)},30)},10);
''')
        self.assertEqual(len(out["focus"]), 1)
        self.assertEqual(out["focus"][0]["method"], "POST")
        self.assertEqual(out["focus"][0]["tok"], "TOK")
        self.assertEqual(json.loads(out["focus"][0]["body"]), {"pane": "w3J:p1SK"})
        self.assertEqual(len(out["opened"]), 1)
        self.assertEqual(out["opened"][0]["u"], "/remote/crossdesk?pane=w3J%3Ap1SK")
        self.assertEqual(out["opened"][0]["t"], "_blank")
        self.assertEqual(out["href"], "http://h:8792/s/w3J:p1SK")  # 原会话页不跳转

if __name__ == "__main__":
    unittest.main()
