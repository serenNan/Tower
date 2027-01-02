"""分享会话前端（主人端弹窗 + 顶栏入口 + 访客页）单测：入口显隐、脚本/样式注入与 CSP、CSRF 头、XSS 转义、访客页权限标签与不泄漏主站令牌。"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_chat_view as view  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_app.features.web.core.mirror_csp as csp  # noqa: E402
import tower_plugins.share.guest_page as guest  # noqa: E402
import tower_plugins.share.ui_modal as modal  # noqa: E402
from tests import jsguard  # noqa: E402

PANE = {"id": "w1:p1", "name": "#7 货描", "status": "空闲", "sid": "s1"}
DATA = {"msgs": [], "matdot": False, "hasdoc": False, "docbody": "x", "ring": {}, "git": None,
        "bgrun": [], "subs": [], "mat": "", "codex": ""}


def chat(tok="T", pane=None):
    with mock.patch.object(view, "transcript_path", return_value=None), mock.patch.object(view.mirror_list, "dot", return_value=""), \
            mock.patch.object(view.mirror_pins, "load", return_value=[]), mock.patch("tower_plugins.git_changes.mirror_ui_git.badge", return_value=""), \
            mock.patch.object(view.mirror_ui_background, "render", return_value=""), mock.patch.object(view.mirror_subagents, "block", return_value=""):
        return view.render(pane or PANE, tok, DATA)


def run_shim(body):
    """在极简 DOM 桩里跑 SHARE_SHIM_JS，再跑 body；body 里 out(obj) 的结果以 JSON 返回。"""
    if not shutil.which("node"):
        raise unittest.SkipTest("no node")
    stub = r"""
function mkEl(tag){var e={tagName:tag,attrs:{},closest:function(sel){return this.tagName==='A'&&sel==='a[href]'?this:null},
  setAttribute:function(k,v){this.attrs[k]=v},getAttribute:function(k){return this.attrs[k]===undefined?null:this.attrs[k]}};return e}
function Element(){}Element.prototype.setAttribute=function(k,v){this.attrs[k]=v};Element.prototype.getAttribute=function(k){return this.attrs[k]===undefined?null:this.attrs[k]};
function HTMLImageElement(){}HTMLImageElement.prototype=Object.create(Element.prototype);
function HTMLIFrameElement(){}HTMLIFrameElement.prototype=Object.create(Element.prototype);
[HTMLImageElement,HTMLIFrameElement].forEach(function(C){Object.defineProperty(C.prototype,'src',{configurable:true,enumerable:true,get:function(){return this.attrs.src},set:function(v){this.attrs.src=v}})});
var listeners={};
global.document={createElement:function(t){var C=t==='IFRAME'?HTMLIFrameElement:t==='IMG'?HTMLImageElement:Element;var e=Object.create(C.prototype);e.tagName=t;e.attrs={};e.closest=function(s){return t==='A'&&s==='a[href]'?e:null};return e},
  querySelector:function(){return {content:'CSRF'}},getElementById:function(){return null},addEventListener:function(n,f){listeners[n]=f},
  fire:function(n,t){var ev={target:t,prevented:false,preventDefault:function(){this.prevented=true},stopPropagation:function(){}};listeners[n](ev);return ev},body:{classList:{add(){},remove(){}}}};
global.location={pathname:'/share/TOK',href:'http://h/share/TOK',origin:'http://h'};
var fetched=[];global.window=global;window.fetch=function(u){fetched.push(u);return Promise.resolve({})};window.open=function(){};window.addEventListener=function(){};
window.__fetched=function(u){var n=fetched.length;window.fetch(u);return fetched[n]};
"""
    prog = stub + guest.SHARE_SHIM_JS + "\nvar R;function out(o){R=o}\n" + body + "\nconsole.log(JSON.stringify(R));\n"
    r = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=20)
    if r.returncode:
        raise AssertionError(r.stderr[:800])
    return json.loads(r.stdout.strip().splitlines()[-1])


def node_check(js):
    if not shutil.which("node"):
        raise unittest.SkipTest("no node")
    return jsguard.check_syntax(js)


class TestTopbarEntry(unittest.TestCase):
    def test_normal_session_has_share_button_and_menu_item(self):
        html = chat()
        self.assertEqual(html.count('class="pill ico sharebtn"'), 1)
        self.assertIn('data-share-pane="w1:p1"', html)
        self.assertIn("分享这个会话", html)
        self.assertEqual(html.count('class="mi shproxy"'), 1)

    def test_share_button_keeps_park_and_terminal_adjacent(self):
        # 停放与终端钮的相邻关系是既有约束：分享钮不能插进它们中间
        html = chat()
        head = html[:html.index("</div></div>")]
        self.assertIn("sharebtn", head)
        if "pkbtn" in head and "macbtn" in head:
            lo, hi = sorted((head.index("pkbtn"), head.index("macbtn")))
            self.assertNotIn("sharebtn", head[lo:hi])

    def test_pending_session_has_no_share_entry(self):
        html = chat(pane={**PANE, "sid": ""})
        self.assertNotIn("sharebtn", html)
        self.assertNotIn("shproxy", html)

    def test_no_token_has_no_share_entry(self):
        html = chat(tok="")
        self.assertNotIn("sharebtn", html)

    def test_button_helpers_escape_and_skip_empty(self):
        self.assertEqual(modal.button(""), "")
        self.assertEqual(modal.menu_item(None), "")
        self.assertNotIn('"><', modal.button('x"><script>').split("data-share-pane=")[1].split(">")[0])
        self.assertIn("&quot;", modal.button('x"y'))


class TestModalAssets(unittest.TestCase):
    def test_page_injects_modal_js_and_css(self):
        self.assertIn("__tnShare", ui.page_js())
        self.assertIn(".sh-ov{", ui.page_css())
        self.assertIn(modal.JS, ui.page_js())
        from tower_app.features.web.core import mirror_features as features
        with mock.patch.object(features, "disabled", return_value=frozenset({"share"})):
            self.assertNotIn("__tnShare", ui.page_js())
            self.assertNotIn(".sh-ov{", ui.page_css())
        self.assertIn("__tnShare", ui.page_js())  # 重新打开后缓存自动失效并恢复

    def test_js_syntax_and_no_undefined_calls(self):
        err = node_check(modal.JS)
        self.assertEqual(err, "")
        self.assertEqual(jsguard.undefined_calls(modal.JS), ["towerAsk"])  # 只借用会话页的共用弹框
        self.assertIn("function towerAsk(", ui.page_js())
        self.assertIn("window.tnCopy=", ui.page_js())
        for block in jsguard.scripts(ui.page_js()):  # 拼进整页脚本后每块仍能过语法检查
            self.assertEqual(node_check(block), "")

    def test_csp_compatible_with_session_page(self):
        # 会话页 CSP 放行内联脚本/样式，且只放开同源 fetch；弹窗不引任何外部资源
        self.assertIn("'unsafe-inline'", csp.CSP_BOARD)
        self.assertIn("connect-src 'self'", csp.CSP_BOARD)
        for src in (modal.JS, modal.CSS):
            self.assertIsNone(re.search(r"https?://|//cdn|@import|url\(", src))
        self.assertNotIn("<script", modal.JS)

    def test_all_posts_carry_csrf_header_and_use_known_routes(self):
        self.assertIn('o.headers["X-Board-Token"]=tok()', modal.JS)
        self.assertIn("body.dataset.csrf", modal.JS.replace("b.dataset.csrf", "body.dataset.csrf"))
        self.assertEqual(len(re.findall(r'\bfetch\(', modal.JS)), 1)  # 只有 api() 一处发请求，POST 无法绕过 CSRF 头
        for route in ("/api/shares?pane=", '"/api/shares"', "/api/shares/update", "/api/shares/revoke", "/api/shares/approve"):
            self.assertIn(route, modal.JS)

    def test_dynamic_text_never_goes_through_innerhtml(self):
        for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(bad, modal.JS)

    def test_form_has_three_way_permission_and_few_options(self):
        for text in ("只读", "审批后发送", "直接发送", "对话风格", "隐藏敏感信息", "1 小时", "24 小时", "7 天", "永不过期", "有效期",
                     "公网未连通，朋友暂无法访问", "一键复制", "已复制", "同意投递", "拒绝", "撤销", "暂停", "恢复", "待审批消息", "切换权限"):
            self.assertIn(text, modal.JS, text)
        self.assertIn('exp.value="24"', modal.JS)  # 默认 24 小时；脱敏默认开
        self.assertIn('x[0]==="chat",x[2]', modal.JS)  # 新建默认纯聊天
        self.assertIn('check("隐藏敏感信息",true', modal.JS)

    def test_removed_options_are_gone(self):
        for text in ("最大轮数", "每分钟限流", "受限无工具会话", "自动新建独立受限会话", "我确认对方高度可信", "confirm_direct", "max_turns", "rate_limit",
                     "create_sandbox_session", "剩余 ", "轮数不限", "修改权限", "自定义标题"):
            self.assertNotIn(text, modal.JS, text)

    def test_three_permissions_post_mode_and_policy(self):
        self.assertIn('{mode:v==="readonly"?"readonly":"interactive",exec_policy:v==="direct"?"direct":"approve"}', modal.JS)
        self.assertIn('PERMS=[["readonly"', modal.JS)
        self.assertIn("permBody(x[0])", modal.JS)  # 已分享列表一键切换三种权限

    def test_size_limits(self):
        for name in ("ui_modal.py", "ui_modal_js.py", "guest_page.py"):
            n = len((Path(modal.__file__).parent / name).read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(n, 300, name)


OTHER = {"id": "w9:p9", "name": "#99 别家机密会话", "status": "空闲", "sid": "s9", "agent": "claude", "color": "x", "group": "g"}
MINE = {"id": "w1:p1", "name": "#7 货描", "status": "空闲", "sid": "s1", "agent": "claude", "color": "x", "group": "g"}
SHARE = {"id": "ab12", "title": "货描 <b>", "mode": "interactive", "exec_policy": "direct", "paused": 0}


class TestGuestPage(unittest.TestCase):
    """用真的 mirror_sessions.page(guest=True) 生成原生会话页，再过访客外壳：验证「原生页一模一样，只是少了左栏/顶栏/主人按钮」。"""

    @classmethod
    def setUpClass(cls):
        import tower_app.features.web.chat.mirror_sessions as sess
        with mock.patch.object(sess, "sessions", return_value=[("g", [MINE, OTHER])]), mock.patch.object(sess, "_enrich"), mock.patch.object(sess.mc, "warm"), \
                mock.patch.object(sess.mirror_pins, "load", return_value=[]):
            cls.native = sess.page("w1:p1", "SHARE-CSRF", False, guest=True)
            cls.owner = sess.page("w1:p1", "OWNER-TOK", False)
        cls.html = guest.build(cls.native, SHARE, "SHARE-CSRF", "n0nce")

    def test_keeps_native_composer_paste_upload_and_rail(self):
        h = self.html
        for dom in ('class="say" id="say"', 'id="plus"', 'id="fil"', 'id="txt"', 'id="rail"', 'id="fdr"', 'id="stop"', 'id="appr"', 'id="chat"', 'id="latest"',
                    'class="modelbar"', 'id="mat"'):
            self.assertIn(dom, h, dom)
        self.assertIn("粘贴-", h)  # 原生粘贴图片重命名逻辑还在
        self.assertIn("/upload", h)

    def test_no_other_sessions_nav_or_owner_buttons_in_source(self):
        h = self.html
        self.assertIn("别家机密会话", self.owner)  # 对照：主人版是带左栏列表的
        for leak in ("别家机密会话", "w9:p9", "#99", 'href="/steward"', 'href="/docs"', 'href="/quota"', 'href="/task"', 'href="/ledger"', 'aria-label="主导航"', 'class="tn-pomo', 'id="tn-pomo',
                     "id=\"tnSet\"", 'id="stg"', "新建会话", "ns-title", "OWNER-TOK", "tower_t", 'class="menu"', 'data-share-pane="',
                     "data-panes="):
            self.assertNotIn(leak, h, leak)
        owner_btn = re.compile(r"<(?:button|a|span|div)[^>]*\b(?:pkbtn|macbtn|remind-btn|bark-btn|hobtn|sharebtn|pinbtn)\b")
        self.assertIsNotNone(owner_btn.search(self.owner))  # 对照：同一正则在主人版里命中，证明这条检查能失败
        self.assertIsNone(owner_btn.search(h))  # 主人专属按钮的标签一个都不渲染
        self.assertNotIn("X-Board-Token", h.replace("h.has('X-Board-Token')", "").replace("h.delete('X-Board-Token')", "").replace('"X-Board-Token"', "").replace("'X-Board-Token'", ""))

    def test_only_scoped_csrf_and_every_script_has_nonce(self):
        h = self.html
        self.assertIn('data-csrf="SHARE-CSRF"', h)
        self.assertIn('<meta name="share-csrf" content="SHARE-CSRF">', h)
        self.assertEqual(len(re.findall(r"<script(?![^>]*nonce=\"n0nce\")", h)), 0)
        self.assertGreaterEqual(h.count("<script nonce"), 3)

    def test_shell_hides_nav_side_and_owner_controls(self):
        for sel in (".bar,.side,.scrim,#fdl", "#gitbar,#modelbar,#stbar,#ctxr", ".qrb,#artbtn,#matbtn,.wt-btn", "body:not(.sh-dev) #rail", "#waitlist", ".tn-pomo-mask", ".sharebtn", ".pkbtn", "#docbtn",
                    "body{margin-left:0!important}", "body.tn-pad{padding-bottom:0!important}",
                    "body .say::before{display:none!important}", 'window.tnChatStyleDefault="bubble"',
                    "body.sh-ro .say", "body.sh-ap #stop", "body.sh-pause .say"):
            self.assertIn(sel, self.html, sel)
        self.assertLess(self.html.index('id="share-shell"'), self.html.index("<body"))

    def test_shim_runs_before_native_scripts_and_maps_requests(self):
        h = self.html
        shim = h.index("window.fetch=function")
        first_native = h.index("<script nonce", h.index("</head>"))
        self.assertLess(shim, first_native)
        for text in ("X-Share-Token", "B+'/s/'", "p.indexOf('/i/')===0", "X-Share-Queued", "已提交，等待管理员审批通过后送达", "empty()", "HTMLImageElement.prototype"):
            self.assertIn(text, h, text)

    def test_body_class_and_title_escaped(self):
        self.assertIn('<body class="sh-std sh-dr"', self.html)
        self.assertIn("<title>货描 &lt;b&gt;</title>", self.html)
        ro = guest.build(self.native, {**SHARE, "mode": "readonly"}, "c", "n")
        self.assertIn("sh-ro", ro)
        ap = guest.build(self.native, {**SHARE, "exec_policy": "approve", "paused": 1}, "c", "n")
        self.assertIn("sh-pause sh-ap", ap)

    def test_csp_is_nonce_only_and_same_origin(self):
        c = guest.csp("abc")
        self.assertIn("script-src 'nonce-abc'", c)
        self.assertNotIn("script-src 'unsafe", c)
        self.assertIn("default-src 'none'", c)
        self.assertIn("connect-src 'self'", c)
        self.assertIn("img-src 'self' data: blob:", c)
        self.assertIn("frame-ancestors 'none'", c)

    def test_csp_allows_same_origin_iframe_for_doc_pane(self):
        c = guest.csp("abc")
        self.assertIn("frame-src 'self'", c)
        self.assertIn("frame-ancestors 'none'", c)  # 访客页自己仍不许被别人嵌

    def test_shell_keeps_doc_pane_entry_button(self):
        css = guest.SHARE_SHELL_CSS
        self.assertNotRegex(css, r"\.wl-btn(?![\w-]|:not\(\.dl-btn\))")  # 讲解页入口钮同时带 wl-btn，不能被整类隐藏
        self.assertIn(".wl-btn:not(.dl-btn)", css)
        self.assertNotIn("#docpane", css)
        self.assertIn('class="side"', self.html)  # 阅读区 build() 要挂在 .wrap>.side 后面，外壳只隐藏不删

    def test_shim_maps_doc_iframe_and_links(self):
        shim = guest.SHARE_SHIM_JS
        for text in ("HTMLIFrameElement.prototype", "'IFRAME'", "/(?:f|v|session-file)\\//"):
            self.assertIn(text, shim, text)
        out = run_shim("""
var f=document.createElement('IFRAME');f.src='/f/handoff/a.html?embed=1';
var g=document.createElement('IFRAME');g.setAttribute('src','/v/handoff/a.html');
var h=document.createElement('IFRAME');h.src='/other/x';
var i=document.createElement('IFRAME');i.setAttribute('src','https://evil.example/x');
var a=document.createElement('A');a.attrs.href='/session-file/'+'a'.repeat(64)+'/delivery/r.pdf?share=1';
document.fire('click',a);
var b=document.createElement('A');b.attrs.href='/f/handoff/a.html';document.fire('click',b);
var c=document.createElement('A');c.attrs.href='/docs/r?doc=x';var ev=document.fire('click',c);
out({f:f.src,g:g.attrs.src,h:h.src,h2:i.attrs.src,a:a.attrs.href,b:b.attrs.href,c:c.attrs.href,cPrevented:ev.prevented,
 fetchF:window.__fetched('/f/handoff/a.html?embed=1')});
""")
        self.assertEqual(out["f"], "/share/TOK/f/handoff/a.html?embed=1")
        self.assertEqual(out["g"], "/share/TOK/v/handoff/a.html")
        self.assertEqual(out["h"], "/other/x")  # 非文档地址不改
        self.assertEqual(out["h2"], "https://evil.example/x")
        self.assertEqual(out["a"], "/share/TOK/session-file/" + "a" * 64 + "/delivery/r.pdf?share=1")
        self.assertEqual(out["b"], "/share/TOK/f/handoff/a.html")
        self.assertTrue(out["cPrevented"])  # 站内其它路径照旧拦
        self.assertEqual(out["fetchF"], "/share/TOK/f/handoff/a.html?embed=1")

    def test_shim_and_inline_scripts_have_valid_syntax(self):
        self.assertEqual(node_check(guest.SHARE_SHIM_JS), "")
        for block in jsguard.scripts(self.html):
            self.assertEqual(node_check(block), "")

    def test_native_page_without_guest_flag_is_unchanged(self):
        o = self.owner
        for keep in ('aria-label="主导航"', 'id="tnSet"', "别家机密会话", 'data-share-pane="', "ns-title"):
            self.assertIn(keep, o, keep)

    def test_size_limits(self):
        for name in ("guest_page.py", "guest_feed.py", "sandbox_http.py", "guest_send.py", "switch.py", "held.py", "past.py", "sandbox_proxy.py", "masking.py"):
            n = len((Path(modal.__file__).parent / name).read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(n, 300, name)

    def test_guest_bubble_uses_distinct_style_and_strips_prefix(self):
        import tower_app.features.web.chat.mirror_bubbles as mb
        import tower_app.features.web.chat.mirror_sessions_ui as sess_ui
        _, html_g = mb._bubble("me", "", "[外部访客] 帮我改一下标题", "2026-12-16T05:45:00Z")
        self.assertIn('class="b me guest"', html_g)
        self.assertIn('<div class="wm">访客', html_g)
        self.assertIn("帮我改一下标题", html_g)
        self.assertNotIn("> [外部访客]", html_g)
        self.assertNotIn(">[外部访客]", html_g)
        _, html_s = mb._bubble("me", "", "[外部访客·沙箱 0a1b2c3d4e5f] 沙箱里的话", "2026-12-16T05:45:00Z")
        self.assertIn('class="b me guest"', html_s)
        self.assertIn("<p>沙箱里的话</p>", html_s)
        _, html_m = mb._bubble("me", "", "管理员自己的消息", "2026-12-16T05:45:00Z")
        self.assertIn('class="b me"', html_m)
        self.assertNotIn(" guest", html_m)
        self.assertIn('<div class="wm">你', html_m)
        self.assertIn(".b.me.guest{", sess_ui.CSS)

    def test_sidebar_shows_shared_badge_only_for_active_shares(self):
        import os, tempfile
        from unittest import mock
        import tower_app.features.web.home.mirror_list as mlist
        from tower_plugins.share import store
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"TOWER_SHARE_DB": str(Path(td) / "s.sqlite3")}):
            s, _ = store.create_share("w1:p1", "claude:s1", "分享测试", "readonly", "approve")
            groups = [("Tower", [
                {"id": "w1:p1", "name": "#A 已分享", "status": "空闲", "hub": "personal"},
                {"id": "w1:p2", "name": "#B 未分享", "status": "空闲", "hub": "personal"},
            ])]
            out = mlist.side(groups, "w1:p1")
            self.assertEqual(out.count('class="ct ut shared"'), 1)
            self.assertNotIn('class="ct ut sh"', out)
            self.assertIn('title="分享中"', out)
            store.revoke_share(s["id"])
            out2 = mlist.side(groups, "w1:p1")
            self.assertNotIn('class="ct ut shared"', out2)

    def test_sidebar_shared_badge_avoids_diff_header_sh_class(self):
        import tower_app.features.web.chat.mirror_ui_diff as mirror_ui_diff
        import tower_app.features.web.home.mirror_ui_linetag as linetag
        self.assertIn(".sh{", mirror_ui_diff.DIFF_CSS)
        self.assertIn(".side .ct.ut.shared{", linetag.LT_CSS)
        self.assertNotIn(".side .ct.ut.sh{", linetag.LT_CSS)


if __name__ == "__main__":
    unittest.main()
