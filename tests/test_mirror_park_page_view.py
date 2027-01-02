"""停放页（/parking 整页 + fragment + feed）单测：白名单字段、原号只作历史、坏档单行降级、
恢复后给新会话入口、空态说明不占号、恶意标题与坏 park_id 不落 HTML/URL、带导航但不误亮入口；
两段脚本过 jsguard 并在 node 里真跑恢复/文档/轮询时序。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_nav as nav  # noqa: E402
import tower_plugins.parking.mirror_park_page as pkpage  # noqa: E402
from tests import jsguard  # noqa: E402

PANE = {"id": "w1:p1", "name": "#7 货描", "status": "空闲", "sid": "s1"}
DATA = {"msgs": [], "matdot": False, "hasdoc": False, "docbody": "x", "ring": {}, "git": None,
        "bgrun": [], "subs": [], "mat": "", "codex": ""}
UID = "8f1c2d4e-5a6b-4c7d-8e9f-0a1b2c3d4e5f"
ROW = {"park_id": UID, "task_id": 7, "title": "货代规则修复", "hub": "work", "company": "乙方", "cat": "fix",
       "stage": "parked", "status": "awaiting_manager", "reason": "等上级定稿交接文档",
       "waiting_for": "manager", "created": "2026-11-13T10:00:00", "model": "opus", "effort": "medium"}


def run_page_js(src, body):
    """在 node 里跑页面恢复/文档/轮询脚本：DOM 用小桩，fetch 记账，返回用例收集的 out。"""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    full = (src + ";\n(async function(){var out={};" + body
            + ";console.log(JSON.stringify(out));process.exit(0)"   # 页面脚本自己带 15 秒轮询，打印完立刻退，不等定时器
            + "})().catch(function(e){console.error(e.stack);process.exit(1)})")
    r = subprocess.run([node, "-e", full], capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise AssertionError(r.stderr[-1600:])
    return json.loads(r.stdout)


class TestPageScriptGuard(unittest.TestCase):
    def test_page_js_syntax_and_defined_names(self):
        blocks = jsguard.scripts(pkpage.JS)
        self.assertEqual(len(blocks), 1)
        js = blocks[0]
        self.assertEqual(jsguard.check_syntax(js), "")
        self.assertEqual([n for n in jsguard.undefined_calls(js) if n not in {"REPLY"}], [])

    def test_guard_catches_missing_function(self):
        js = jsguard.scripts(pkpage.JS)[0].replace("function pkSend(", "function pkSendGone(", 1)
        self.assertIn("pkSend", jsguard.undefined_calls(js))
    def test_doc_text_goes_through_textContent_and_poll_stops_when_hidden(self):
        js = jsguard.scripts(pkpage.JS)[0]
        self.assertIn("pre.textContent=t", js)  # 文档正文只走 textContent
        self.assertNotIn("innerHTML=t", js)
        self.assertIn("if(document.hidden||busy)return", js)  # 不可见不轮询
        self.assertIn("visibilitychange", js)
        self.assertIn("等待总管恢复", js)  # 不冒充已恢复
        self.assertIn("/parking/m", js)
        self.assertIn("setTimeout(pkPoll,15000)", js)
        self.assertNotIn("location.href=d", js)  # 不用 API 给的任意地址跳转


class TestPageHtml(unittest.TestCase):
    def test_row_shows_whitelisted_fields_only(self):
        h = pkpage.page([ROW], "TOKSTUB")
        for text in ("货代规则修复", "原#7", "等上级定稿", "原会话", "opus", "medium", "工作", "乙方"):
            self.assertIn(text, h)
        self.assertNotIn("nonce", h)
        self.assertEqual(h.count("TOKSTUB"), 1)  # 密钥只在 data-csrf 里出现一次
        self.assertIn('data-park-id="%s"' % UID, h)
        self.assertIn('title="原编号只是历史标识，不占号"', h)  # 原号只作历史
        self.assertNotIn('aria-current=page aria-label="停放"', h.split("</nav>")[0].split('href="/parking"')[0])

    def test_broken_row_degrades_alone(self):
        rows = [dict(ROW, park_id="11111111-2222-3333-4444-555555555555", status="broken", reason="停放目录里只能有一份 handover.md"),
                ROW]
        h = pkpage.fragment(rows)
        self.assertIn("data-broken=1", h)
        self.assertIn("文档损坏", h)
        self.assertIn("只能有一份 handover.md", h)
        self.assertIn("货代规则修复", h)  # 好的一条照常出
        self.assertNotIn('data-pk-resume="11111111-2222-3333-4444-555555555555"', h)  # 坏档不给恢复

    def test_restored_row_links_new_session_and_no_resume(self):
        h = pkpage.fragment([dict(ROW, status="restored",
                                  restored={"task_id": 9, "pane": "w3J:p9", "new_url": "/s/w3J%3Ap9"})])
        self.assertIn("已恢复为 #9", h)
        self.assertIn('href="/s/w3J%3Ap9"', h)  # 链接用后端给的 new_url
        self.assertNotIn("data-pk-resume", h)

    def test_empty_state_explains_numbering(self):
        h = pkpage.fragment([])
        self.assertIn("还没有停放记录", h)
        self.assertIn("停放不占编号", h)
        self.assertEqual(pkpage.feed([])["total"], 0)
        self.assertEqual(len(pkpage.feed([])["rows"]), 0)

    def test_hostile_title_is_escaped(self):
        h = pkpage.fragment([dict(ROW, title='<img src=x onerror="alert(1)">', reason="<script>bad</script>")])
        self.assertNotIn("<img src=x", h)
        self.assertNotIn("<script>bad", h)
        self.assertIn("&lt;img", h)

    def test_bad_park_id_never_becomes_a_url(self):
        h = pkpage.fragment([dict(ROW, park_id="../../etc/passwd")])
        self.assertNotIn("etc/passwd", h.split("data-pk")[0])
        self.assertNotIn('data-pk-resume="../../etc/passwd"', h)

    def test_page_keeps_the_nav_without_lighting_an_entry(self):
        """台账和停放都不在导航里：页面照样带整条导航，但不能误亮别的入口。"""
        h = pkpage.page([], "T")
        self.assertIn('class="tn', h)
        self.assertIn('href="/s"', h)
        for path in ("/ledger", "/parking"):
            self.assertNotIn(path, [t[0] for t in nav.TABS])
        self.assertEqual(h.count("aria-current=page"), 0)


class TestPageScript(unittest.TestCase):
    HARNESS = r"""
var calls=[],handlers={},visible=true,errs={},docs={},rows={},sets={};
function mk(init){var n=Object.assign({textContent:"",hidden:true,disabled:false,attrs:{},dataset:{},children:[]},init||{});
 n.setAttribute=function(k,v){this.attrs[k]=v};n.appendChild=function(c){this.children.push(c)};
 n.closest=function(s){return this.row&&s===".pk-row"?this.row:null};n.querySelector=function(s){return this.q&&this.q[s]||null};
 n.replaceChildren=function(c){this.children=[c]};return n}
var root={innerHTML:"",querySelector:function(){return null}};
var sumN={querySelector:function(){return {textContent:""}}};
var refreshBtn={textContent:"",addEventListener:function(t,f){handlers["refresh"]=f}};
function rowFor(id){return mk({row:null,querySelector:function(s){return s.indexOf(".pk-doc")>=0?docs[id]:null}})}
// 页面内确认层（#pk-confirm-park）：标题 / 正文 / 错误行 / 取消 / 确定，各一个桩
var cfmBox=(function(){var q={"[data-pk-cfm-title]":mk(),"[data-pk-cfm-text]":mk(),"[data-pk-cfm-err]":mk(),".pk-ok":mk(),".pk-cancel":mk()};
 return {hidden:true,attrs:{},q:q,setAttribute:function(k,v){this.attrs[k]=v},removeAttribute:function(k){delete this.attrs[k]},
  focus:function(){},querySelector:function(s){return q[s]||null},querySelectorAll:function(){return [q[".pk-ok"],q[".pk-cancel"]]}}})();
var document={hidden:false,body:{dataset:{csrf:"TOK"}},
 getElementById:function(id){return id==="pk-list"?root:id==="pk-sum"?sumN:id==="pk-refresh"?refreshBtn:id==="pk-confirm-park"?cfmBox:null},
 querySelector:function(sel){if(sel.indexOf("pk-confirm")>=0)return cfmBox;
   var m=/data-park-id="([^"]+)"/.exec(sel);if(!m)return null;
   if(sel.indexOf("pk-doc")>=0)return docs[m[1]];return errs[m[1]]||(errs[m[1]]=mk())},
 querySelectorAll:function(){return []},addEventListener:function(t,f){handlers[t]=f},
 createElement:function(){return mk()},createTextNode:function(t){return mk({text:t})}};
var window=globalThis;window.scrollTo=function(){};
var replies=[],calls2=[];
function fetch(u,o){calls2.push({u:u,o:o});var r=replies.shift()||{ok:true,status:200,text:function(){return Promise.resolve("doc")},json:function(){return Promise.resolve({rows:[],html:"<p>x</p>"})}};
 return Promise.resolve(r)}
function tick(){return new Promise(function(r){setTimeout(r,0)})}
function okJson(d){return {ok:true,status:200,json:function(){return Promise.resolve(d)},text:function(){return Promise.resolve("")}}}
function bad(code,d){return {ok:false,status:code,json:function(){return Promise.resolve(d)},text:function(){return Promise.resolve("")}}}
function ev(attr,val){var b=mk({dataset:{},disabled:false});b.dataset[attr]=val;b.row={querySelector:function(){return null}};
 return {preventDefault:function(){},target:{closest:function(s){return s.indexOf(attr)>=0?b:null}}}}
"""

    PAGE_JS = pkpage.JS.replace("<script>", "").replace("</script>", "")

    def js(self, body):
        return run_page_js(self.HARNESS + self.PAGE_JS, body)

    def test_resume_says_waiting_for_manager(self):
        out = self.js("""
await tick();calls2.length=0;replies=[okJson({ok:true,status:"awaiting_manager"})];
var b=mk({dataset:{pkResume:"%s"},disabled:false});var err=mk();errs["%s"]=err;rows["%s"]=b;
b.closest=function(){return {querySelector:function(){return b}}};
handlers.click({target:{closest:function(s){return s==="[data-pk-resume]"?b:null}}});
handlers.click({target:{closest:function(s){return s==="#pk-confirm-park .pk-ok"?mk():null}}});
await tick();await tick();await tick();
out.label=b.textContent;out.err=err.textContent;out.url=calls2[0].u;out.body=calls2[0].o.body;out.tok=calls2[0].o.headers["X-Board-Token"];
out.inBox=cfmBox.q["[data-pk-cfm-err]"].textContent;out.closed=cfmBox.hidden;""" % (UID, UID, UID))
        self.assertEqual(out["url"], "/parking/%s/resume" % UID)
        self.assertEqual(json.loads(out["body"]), {"confirm": True})
        self.assertEqual(out["tok"], "TOK")
        self.assertEqual(out["label"], "等待总管恢复")  # 不写「已恢复」
        self.assertIn("交给总管", out["err"])
        self.assertTrue(out["closed"])  # 成功收层
        self.assertEqual(out["inBox"], "")  # 结果落在行上，层里不留上一轮原因

    def test_resume_failure_stays_actionable(self):
        out = self.js("""
await tick();calls2.length=0;replies=[bad(409,{reason:"这条停放还没释放编号"})];
var b=mk({dataset:{pkResume:"%s"},disabled:false});var err=mk();errs["%s"]=err;rows["%s"]=b;
b.closest=function(){return {querySelector:function(){return b}}};
handlers.click({target:{closest:function(s){return s==="[data-pk-resume]"?b:null}}});
handlers.click({target:{closest:function(s){return s==="#pk-confirm-park .pk-ok"?mk():null}}});
await tick();await tick();await tick();
out.err=err.textContent;out.inBox=cfmBox.q["[data-pk-cfm-err]"].textContent;out.disabled=b.disabled;out.label=b.textContent;
out.closed=cfmBox.hidden;""" % (UID, UID, UID))
        self.assertEqual(out["inBox"], "这条停放还没释放编号")  # 原因可见且可再点
        self.assertFalse(out["disabled"])
        self.assertFalse(out["closed"])  # 失败留在层里，能改了主意

    def test_doc_preview_uses_textcontent(self):
        out = self.js("""
await tick();calls2.length=0;replies=[{ok:true,status:200,text:function(){return Promise.resolve("<b>交接正文</b>")}}];
var box=mk({hidden:true});box.dataset.docUrl="/parking/%s/doc";docs["%s"]=box;
var dbtn=mk({dataset:{pkDoc:"%s"}});
handlers.click({target:{closest:function(s){return s==="[data-pk-doc]"?dbtn:null}}});
await tick();await tick();await tick();
out.hidden=box.hidden;out.text=box.children[0]&&box.children[0].textContent;
out.url=calls2[0].u;""" % (UID, UID, UID))
        self.assertFalse(out["hidden"])
        self.assertEqual(out["url"], "/parking/%s/doc" % UID)
        self.assertEqual(out["text"], "<b>交接正文</b>")  # 原文按文本落地，不当 HTML 插

    def test_poll_stops_when_hidden_and_redraws_on_visible(self):
        out = self.js("""
await tick();calls2.length=0;document.hidden=true;handlers.visibilitychange();await tick();
out.calls=calls2.length;
document.hidden=false;handlers.visibilitychange();await tick();await tick();
out.after=calls2.length;""")
        self.assertEqual(out["calls"], 0)
        self.assertGreaterEqual(out["after"], 1)


    def test_refresh_on_empty_list_does_not_report_failure(self):
        # 空列表时摘要里没有 <b>：querySelector 返回 null，不能抛错把按钮改成「刷新失败」
        out = self.js("""
await tick();await tick();globalThis.window={scrollY:0,scrollTo:function(){}};sumN.querySelector=function(){return null};
replies=[okJson({total:0,html:"<p>x</p>"})];calls2.length=0;
handlers["refresh"]();await tick();await tick();await tick();
out.label=refreshBtn.textContent;out.calls=calls2.length;""")
        self.assertEqual(out["calls"], 1)
        self.assertEqual(out["label"], "刷新")


if __name__ == "__main__":
    unittest.main()