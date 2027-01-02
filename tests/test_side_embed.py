"""功能页装进会话页右侧格子（?embed=1）：只留内容；不带标记、或别的路径带标记，输出一字不变。"""
import io
import json
import subprocess
import unittest
from tests.feature_file import needs, here
from unittest import mock

from tests.test_mirror_server import srv
from tower_plugins.quota import mirror_quota_page
from tower_app.features.web.core import mirror_nav, mirror_settings, mirror_ui_layout as layout, side_embed
from tower_app.features.web.core.mirror_csp import CSP_BOARD

HTML = "<!doctype html><html><head><title>x</title></head><body>正文</body></html>"


class SideEmbedTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(side_embed.mark, "/", "")

    def test_only_listed_pages_with_the_mark(self):
        for path, query, want in (("/quota", "embed=1", True), ("/docs/r", "f=a&embed=1", True), ("/quota", "", False),
                                  ("/quota", "embed=0", False), ("/c", "embed=1", True), ("/ledger", "view=parked&embed=1", False), ("/radar", "embed=1", True), ("/ledger/m", "embed=1", False),
                                  ("/steward", "embed=1", True), ("/steward/life/sleep", "day=2026-12-24&embed=1", True), ("/steward/m", "embed=1", False),
                                  ("/creator", "embed=1", True), ("/task", "embed=1", True), ("/s/w1:p1", "embed=1", False), ("/voice", "embed=1", False), ("/b", "embed=1", False)):
            if want and not here([path.split('/')[1]]):
                continue
            with self.subTest(path=path, query=query):
                side_embed.mark(path, query)
                self.assertIs(side_embed.on(), want)

    def reply(self, path):
        h = object.__new__(srv.Handler)
        h.command, h.path, h.headers, h._remind_csrf = "GET", path, {}, "tok"
        h.wfile, sent = io.BytesIO(), {}
        h.send_response, h.end_headers = mock.Mock(), mock.Mock()
        h.send_header = sent.__setitem__
        side_embed.mark(*(path.split("?") + [""])[:2])
        h.reply(200, HTML, csp=CSP_BOARD)
        return h.wfile.getvalue().decode(), sent["Content-Security-Policy"]

    def test_embedded_reply_has_bridge_and_may_be_framed_by_tower_only(self):
        page, csp = self.reply("/quota?embed=1")
        self.assertIn(side_embed.BRIDGE, page)
        self.assertLess(page.index(side_embed.BRIDGE), page.index("<title>"))  # 赶在页面自己的脚本前面
        self.assertIn(side_embed.CSS, page)
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertEqual(csp.replace("frame-ancestors 'self'", "frame-ancestors 'none'"), CSP_BOARD)
        for runtime in ("reminderCsrf", "bark-"):
            self.assertNotIn(runtime, page)

    def test_plain_reply_is_untouched(self):
        page, csp = self.reply("/quota")
        self.assertEqual(csp, CSP_BOARD)
        self.assertNotIn("tnSide", page)
        with mock.patch.object(side_embed, "wrap", side_effect=AssertionError), mock.patch.object(side_embed, "csp", side_effect=AssertionError):
            self.assertEqual(self.reply("/quota")[0], page)
            self.reply("/s/w1:p1?embed=1")

    @needs('radar')
    def test_radar_fills_the_pane(self):
        """整页时给左侧竖条留 64px、给底栏留 54px；装进格子两样都没有。"""
        from tower_plugins.radar import report
        side_embed.mark("/radar", "embed=1")
        page = report.page("tok")
        self.assertNotIn('<nav class="tn', page)
        self.assertRegex(side_embed.CSS, r"main\.ts\{left:0!important;bottom:0!important\}")
        self.assertRegex(side_embed.CSS, r"\.bar\{left:0!important\}")

    @needs('radar')
    def test_escape_inside_the_radar_report_reaches_the_pane(self):
        """热点报告关在沙盒里，外面听不到它的按键：由它自己递一声，只认插件声明的子页，外站页面递的不算。"""
        from pathlib import Path
        from tower_plugins.radar import report
        page = report.frame_document()
        self.assertIn("parent.postMessage('tower-esc','*')", page)
        # 报告自己的小浮层、帮助窗、搜索框先吃掉这一下，格子留着
        self.assertIn(".popover-active,.fab-help-wrap.open", page)
        self.assertIn("/^(INPUT|TEXTAREA)$/.test(e.target.tagName)", page)
        self.assertIn("e.data==='tower-esc'", side_embed.BRIDGE)
        self.assertIn('"/radar/report"', side_embed.BRIDGE)
        self.assertNotIn("/radar/report", Path(side_embed.__file__).read_text(encoding="utf-8"))

    @needs('radar')
    def test_command_stays_full_page_while_radar_embeds(self):
        """指挥台声明 embed=false 整页打开，雷达照旧可装进右侧小窗。"""
        from tower_app.features.web.chat import mirror_ui_sidepane as sidepane
        self.assertNotIn("/command", side_embed.PATHS)
        self.assertIn("/radar", side_embed.PATHS)
        self.assertNotIn("command", sidepane.JS.split("__SUB__", 1)[0])

    def test_company_note_drafts_survive_closing_the_pane(self):
        """整页时离开才会丢；格子按一下 Esc 就收起，写到一半的批注要留到下次打开。"""
        script = f"""const kept={{}},box=(name,value)=>({{dataset:{{company:name}},querySelector:()=>one[name]}}),one={{甲:{{value:'',dispatchEvent(){{}}}},乙:{{value:'',dispatchEvent(){{}}}}}};
const sessionStorage={{getItem:k=>k in kept?kept[k]:null,setItem:(k,v)=>{{kept[k]=String(v)}},removeItem:k=>{{delete kept[k]}}}},document={{querySelectorAll:()=>[box('甲'),box('乙')]}};
class Event{{}};{side_embed.NOTES}
kept['mirror-draft:/c']='{{"乙":"旧的"}}';keepNotes();const early=kept['mirror-draft:/c'];backNotes();one.乙.value='';
one.甲.value='写到一半';keepNotes();one.甲.value='';backNotes();const back=one.甲.value,left=JSON.stringify(kept);
one.甲.value='';backNotes();console.log(JSON.stringify([early,back,left,one.甲.value]))"""
        out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ['{"乙":"旧的"}', "写到一半", "{}", ""])  # 还没取回就关掉：不拿空的盖掉存着的； 取回一次就删：发出去以后再载入，不会又冒出来
        self.assertIn("addEventListener('pagehide',keepNotes)", side_embed.BRIDGE)  # 整页刷新时没有外层来叫，自己存

    def test_sleep_page_header_fits_the_pane(self):
        """手机上标题栏右边给浮着的按钮留了 116px，格子里没有那些按钮，不去掉「上一晚」会被挤成竖排。"""
        self.assertIn(".sbar{padding-right:2px!important}", side_embed.CSS)

    def test_back_inside_the_pane_never_leaves_the_session(self):
        """运营的写稿对话、大图，接单的详情在窄版里靠「后退」收起：在格子里只退自己开的那几层，绝不带着整个会话页后退。"""
        script = f"""const out=[],told=[];let native=0;
globalThis.PopStateEvent=class{{constructor(type,o){{this.type=type;this.state=o.state}}}};globalThis.dispatchEvent=e=>told.push([e.type,e.state,history.state]);
globalThis.history={{back(){{native++}},pushState(){{throw Error('写进了真的后退记录')}},replaceState(){{throw Error('改了真的后退记录')}}}};
{side_embed.PAST}
history.pushState({{cr:'chat'}},'');history.pushState({{cr:'zoom'}},'');out.push(history.state);history.back();
setTimeout(()=>{{out.push(history.state);history.replaceState({{cr:'b'}},'');out.push(history.state);history.back();
setTimeout(()=>{{out.push(history.state,native);history.back();out.push(native);console.log(JSON.stringify([out,told]))}},5)}},5)"""
        out, told = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [{"cr": "zoom"}, {"cr": "chat"}, {"cr": "b"}, None, 0, 1])  # 自己开的都退完了，才轮到真的后退（看稿页靠地址里的 #）
        self.assertEqual(told, [["popstate", {"cr": "chat"}, {"cr": "chat"}], ["popstate", None, None]])

    def test_layers_that_take_escape_first(self):
        """运营的写稿对话没标成弹层：不列出来，按一下 Esc 会连格子一起关。任务中控里面那层开着弹窗也一样，要连里层一起看。"""
        self.assertRegex(side_embed.BRIDGE, r"var SHEETS='[^']*\.cr-chat[^']*'")
        self.assertIn("busy=sheet()||sheet(d)", side_embed.BRIDGE)

    def test_hash_links_stay_out_of_the_real_history(self):
        script = f"""let native=0;const jumps=[],scrolls=[];globalThis.scrollY=70;globalThis.scrollTo=(x,y)=>scrolls.push(y);globalThis.PopStateEvent=class{{}};globalThis.dispatchEvent=()=>jumps.push('pop');
globalThis.location={{hash:'',replace(h){{jumps.push(h);this.hash=h}}}};globalThis.history={{back(){{native++}},pushState(){{}},replaceState(){{}}}};
{side_embed.PAST}
history.jump('#d-1');history.pushState({{cr:'zoom'}},'');history.back();history.back();setTimeout(()=>console.log(JSON.stringify([jumps,scrolls,native,history.state])),5)"""
        out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [["#d-1", "pop", "#"], [70], 0, None])  # 看稿页退回列表：地址复原、滚动位置不动

    def test_scripted_jumps_are_taken_over_too(self):
        """脚本里直接改地址（运营的「去会话页」）点击那一层拦不到：不接管就是一片白，因为会话页不许装在格子里。"""
        self.assertIn("navigation.addEventListener('navigate'", side_embed.BRIDGE)

    def test_embedded_page_has_no_nav_and_follows_the_pane_width(self):
        side_embed.mark("/quota", "embed=1")
        inside = mirror_quota_page.page("tok")
        side_embed.mark("/quota", "")
        plain = mirror_quota_page.page("tok")
        self.assertIn('<nav class="tn', plain)
        self.assertNotIn('<nav class="tn', inside)
        self.assertIn(layout.HEAD, plain)
        self.assertNotIn(layout.HEAD, inside)  # 不套用「强制电脑/手机版式」的设置
        self.assertLess(len(inside), len(plain))
        self.assertIn('id="qrf"', inside)  # 刷新钮还在页里，由格子顶栏代按

    def test_every_get_sets_its_own_mark(self):
        """标记由 do_GET 写：同一条线程上先来一个内嵌页，后面的普通请求不能还算内嵌。"""
        seen = []
        for path in ("/quota?embed=1", "/s", "/quota", "/docs/r?doc=a&embed=1", "/s/w1%3Ap1?embed=1"):
            h = object.__new__(srv.Handler)
            h.command, h.path, h.headers, h.client_address = "GET", path, {"Host": "127.0.0.1:8792"}, ("127.0.0.1", 1)
            h.reply, h.server = mock.Mock(), mock.Mock(hosts={"127.0.0.1:8792"})
            h.route = lambda *a, **k: seen.append(side_embed.on())
            with mock.patch.object(srv, "read_key", return_value="k"), mock.patch.object(srv.tunnel_auth, "gate", return_value=True):  # 不依赖本机密钥：别的测试会改它的位置
                h.do_GET()
        self.assertEqual(seen, [True, False, False, True, False])


if __name__ == "__main__":
    unittest.main()
