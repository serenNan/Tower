"""停放按钮（会话页顶栏 + 一次确认层）单测：位置、确认/取消、携钥 POST、失败原因可见、
缺资格即不可点、生产数据贯穿、只读/未就绪不给入口；脚本过 jsguard 并在 node 里真跑请求时序。"""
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
import tower_app.features.web.core.mirror_nav as nav  # noqa: E402
import tower_plugins.parking.mirror_park_button as pkbtn  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
from tests import jsguard  # noqa: E402

PANE = {"id": "w1:p1", "name": "#7 货描", "status": "空闲", "sid": "s1"}
DATA = {"msgs": [], "matdot": False, "hasdoc": False, "docbody": "x", "ring": {}, "git": None,
        "bgrun": [], "subs": [], "mat": "", "codex": ""}
UID = "8f1c2d4e-5a6b-4c7d-8e9f-0a1b2c3d4e5f"
ROW = {"park_id": UID, "task_id": 7, "title": "货代规则修复", "hub": "work", "company": "乙方", "cat": "fix",
       "stage": "parked", "status": "awaiting_manager", "reason": "等上级定稿交接文档",
       "waiting_for": "manager", "created": "2026-11-13T10:00:00", "model": "opus", "effort": "medium"}


def chat(tok="T", pane=None, data=None):
    pane, data = pane or PANE, data or DATA
    with mock.patch.object(view, "transcript_path", return_value=None), mock.patch.object(view.mirror_list, "dot", return_value=""), \
            mock.patch.object(view.mirror_pins, "load", return_value=[]), mock.patch("tower_plugins.git_changes.mirror_ui_git.badge", return_value=""), \
            mock.patch.object(view.mirror_ui_background, "render", return_value=""), mock.patch.object(view.mirror_subagents, "block", return_value=""):
        return view.render(pane, tok, data)


def run_button_js(src, body):
    """在 node 里跑按钮确认脚本：DOM 用小桩，fetch 记账，返回用例收集的 out。"""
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


class TestButtonScriptGuard(unittest.TestCase):
    def test_button_js_syntax_and_defined_names(self):
        blocks = jsguard.scripts(pkbtn.JS)
        self.assertEqual(len(blocks), 1)
        js = blocks[0]
        self.assertEqual(jsguard.check_syntax(js), "")
        self.assertEqual([n for n in jsguard.undefined_calls(js) if n not in {"REPLY"}], [])


def head_controls(h):
    """顶栏控件打开标签按 DOM 顺序（折叠钮 / 停放 / 标题 / 右侧动作区 / 右折叠钮）。"""
    head = h.split('<div class="head', 1)[1].split('<div class="cw">', 1)[0]
    return re.findall(r'<(?:button|div|span|details)\b[^>]*>', head)


def only(tags, needle):
    """唯一命中才算数：重复命中说明定位断言有歧义，直接失败而不是静默取第一个。"""
    hits = [i for i, t in enumerate(tags) if needle in t]
    assert len(hits) == 1, f"{needle} 命中 {len(hits)} 次（{hits}）"
    return hits[0]


def visible_text(fragment):
    """片段里的可见文本：去掉标签、<svg> 内容与属性，只看文本节点。"""
    body = re.sub(r"<svg\b.*?</svg>", "", fragment, flags=re.S)
    return re.sub(r"<[^>]*>", "", body).strip()


def rules(css):
    """[(selector, body)]：只取不带 @media 外壳的声明块。"""
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css)]


def button_parts(h):
    """(开标签, 内层 html)：属性与内容分开看，不把属性串当文本。"""
    after = h.split('id="parkbtn"', 1)[1]
    return after.split(">", 1)[0], after.split(">", 1)[1].split("</button>", 1)[0]


def dialog_html(h):
    """确认层整段（含内部标签），断言里面的文字别被截在 </button> 处。"""
    return h.split('id="pk-confirm"', 1)[1]


class TestButtonHtml(unittest.TestCase):
    def test_confirmation_describes_self_handover_then_parent_confirmation(self):
        text = visible_text(pkbtn.dialog({'eligible': True}))
        self.assertIn('会话自己写交接文档并上报', text)
        self.assertIn('上级确认后关窗口', text)
        self.assertIn('窗口确认关掉之后才释放编号', text)
        self.assertNotIn('上级先写好交接文档', text)

    def test_button_sits_in_acts_with_dialog_tail(self):
        h = chat(data=dict(DATA, sleep={"pane": "w1:p1", "name": "demo", "sleeping": False}))
        left = h.split('<div class="hl">', 1)[0]
        self.assertNotIn('id="sleepbtn"', left)
        acts = h.split('class="acts"', 1)[1].split('<div class="cw">', 1)[0]
        self.assertIn('id="sleepbtn"', acts)
        self.assertIn('id="sl-confirm"', h)
        self.assertGreater(h.index('id="sl-confirm"'), h.index('id="fdr"'))
        box = pkbtn.dialog({"pane": "w1:p1", "eligible": True})
        for promise in ("交接文档", "释放编号", "工作目录", "原始会话记录", "重新分配编号"):
            self.assertIn(promise, box)
        self.assertNotIn("data-resume", h)

    def test_narrow_collapses_button_at_the_same_breakpoint_as_head(self):
        """窄屏 .head 变浮层（pointer-events:none）且 .hl 整个隐藏，顶栏这枚按钮必须同时收起走菜单，否则点不到还占位。"""
        brk = "(orientation:portrait),(max-width:820px)"
        self.assertIn(brk + "{", ui.CSS)  # 会话页自己就是这个断点
        self.assertIn(brk + "{.pkw{display:none}}", pkbtn.CSS)  # 同断点收起，宽屏才摆顶栏
        self.assertIn(".hl{flex:1;min-width:0", ui.CSS)  # 标题仍拿剩余宽度
        self.assertIn(".pkbtn{flex:none;", pkbtn.CSS)  # 图标定宽，不跟标题抢
        self.assertIn(".pkw{display:inline-flex", pkbtn.CSS)
        self.assertNotIn(".pk-why", pkbtn.CSS)  # 原因小字已去掉

    def test_park_is_icon_only_between_clock_and_terminal(self):
        """会话顶栏停放入口已由休眠按钮替代：按 DOM 顺序严格落在闹钟与终端之间。"""
        h = chat(data=dict(DATA, sleep={"pane": "w1:p1", "name": "demo", "sleeping": False}))
        order = head_controls(h)
        ring, sl, term = (only(order, 'class="pill remind-btn"'), only(order, 'id="sleepbtn"'),
                          only(order, 'title="跳到 Mac 终端里的这个会话"'))
        self.assertLess(ring, sl)
        self.assertLess(sl, term)
        self.assertEqual(term - sl, 1)
        self.assertGreater(ring, only(order, 'class="acts"'))
        self.assertIn('id="sl-confirm"', h)

    def test_blocked_hover_does_not_light_up_and_stays_disabled(self):
        """保留 mirror_park_button 模块自身的不可点样式约束。"""
        h = pkbtn.button("w1:p1", {"eligible": False, "status": "running", "reason": "还有子任务"})
        btn, _ = button_parts(h)
        self.assertIn("disabled", btn)
        self.assertIn('data-pk-state="blocked"', btn)
        base = dict(rules(pkbtn.CSS))[".pkbtn"]
        hover = dict(rules(pkbtn.CSS)).get(".pkbtn:hover", "")
        blocked = dict(rules(pkbtn.CSS)).get(".pkbtn[data-pk-state=blocked]", "")
        blocked_hover = dict(rules(pkbtn.CSS)).get(".pkbtn[data-pk-state=blocked]:hover", "")
        self.assertIn("color:var(--faint)", base)
        self.assertNotIn("var(--fg)", blocked)
        self.assertIn("cursor:not-allowed", blocked)
        self.assertIn("background:none", hover)
        self.assertIn("color:var(--faint)", blocked_hover)
        self.assertNotIn("onclick", btn)

    def test_no_park_data_renders_no_dialog(self):
        """park 缺字段 / 无 pane 时连确认层都不该出现：dialog 已和按钮拆开，这是新分支。"""
        for data in ({}, {"park": None}, {"park": {}}):
            h = chat(data=dict(DATA, **data))
            self.assertNotIn('id="pk-confirm"', h, data)
        self.assertEqual(pkbtn.button("", {"eligible": True}), "")  # 空 pane 什么都不输出
        self.assertNotIn("pk-cfm", pkbtn.button("", {"eligible": True}))

    def test_blocked_shows_reason_instead_of_hiding(self):
        h = pkbtn.button("w1:p1", {"eligible": False, "status": "running", "reason": "还有 2 个未结束的内部子任务"})
        self.assertIn('data-pk-state="blocked"', h)
        btn = h.split('id="parkbtn"')[1].split(">")[0]
        self.assertIn("disabled", btn)
        self.assertIn("还有 2 个未结束的内部子任务", btn)
        self.assertIn('id="parkbtn"', h)

    def test_missing_eligibility_is_blocked_not_ready(self):
        h = pkbtn.button("w1:p1", None)
        btn = h.split('id="parkbtn"', 1)[1].split(">", 1)[0]
        self.assertNotIn('data-pk-state="ready"', btn)
        self.assertIn('data-pk-state="blocked"', btn)
        self.assertIn("disabled", btn)
        self.assertIn("资格未知", btn)

    def test_eligible_none_and_empty_are_blocked(self):
        self.assertEqual(pkbtn._eligible(None), (False, "资格未知，暂时不能停放"))
        self.assertEqual(pkbtn._eligible({}), (False, "资格未知，暂时不能停放"))
        self.assertEqual(pkbtn._eligible("weird"), (False, "资格未知，暂时不能停放"))

    def test_only_explicit_true_is_clickable(self):
        self.assertEqual(pkbtn._eligible({"eligible": True}), (True, ""))
        ok, why = pkbtn._eligible({"eligible": False, "reason": "证据不足：还有未结束的子任务"})
        self.assertFalse(ok)
        self.assertIn("未结束的子任务", why)
        ok, why = pkbtn._eligible({"eligible": False})   # 后端没给理由也不能空白
        self.assertFalse(ok)
        self.assertTrue(why)

    def test_production_data_park_reaches_button(self):
        """生产装配的 sleep 入口已替代停放按钮贯穿顶栏与窄屏菜单。"""
        h = chat(data=dict(DATA, sleep={"pane": "w1:p1", "name": "demo", "sleeping": False}))
        self.assertIn('id="sleepbtn"', h)
        menu = h.split('<details class="menu">')[1].split("</details>")[0]
        self.assertIn('data-sl-more="w1:p1"', menu)

    def test_readonly_and_pending_have_no_button(self):
        self.assertNotIn('id="sleepbtn"', chat(tok=""))
        self.assertNotIn('id="sleepbtn"', chat(pane=dict(PANE, sid="")))
        self.assertNotIn('id="sleepbtn"', chat(pane=dict(PANE, readonly=True)))
        self.assertNotIn('id="parkbtn"', pkbtn.button("", {}))

    def test_narrow_menu_has_proxy_and_escape_does_not_leak(self):
        menu = chat().split('<details class="menu">')[1].split("</details>")[0]
        self.assertIn('data-sl-more="w1:p1"', menu)
        self.assertIn("休眠会话", menu)
        self.assertIn("@media (orientation:portrait),(max-width:820px){.pkw{display:none}}", pkbtn.CSS)
        self.assertIn(pkbtn.CSS, nav.tabs("/"))
        self.assertTrue(pkbtn.JS in nav.tabs("/"))


class TestButtonScript(unittest.TestCase):
    HARNESS = r"""
var calls=[],handlers={},boxHidden=true,btnDis={},errText="",okText="ok btn";
function mkNode(){return {textContent:"",hidden:true,disabled:false,attrs:{},setAttribute:function(k,v){this.attrs[k]=v},
  appendChild:function(){},closest:function(){return null}}}
var err=mkNode(),ok=mkNode(),cancel=mkNode(),btn=mkNode();
btn.getAttribute=function(k){return k==="data-pk-pane"?"w1:p1":""};btn.setAttribute=function(k,v){this.attrs[k]=v};btn.disabled=false;
var box={hidden:true,querySelector:function(s){return s==="[data-pk-error]"?err:s===".pk-ok"?ok:null},
  querySelectorAll:function(){return [ok,cancel]}};
var HUBRADIOS=[];
var document={body:{dataset:{csrf:"TOKSTUB"},contains:function(){return true}},
  getElementById:function(id){return id==="pk-confirm"?box:id==="parkbtn"?btn:null},
  querySelectorAll:function(s){return s.indexOf("pk-hub")>=0?(typeof HUBRADIOS!=="undefined"?HUBRADIOS:[]):[]},  // 缺归属时才有单选
  querySelector:function(s){return null},
  addEventListener:function(t,f){handlers[t]=f},createTextNode:function(t){return {text:t}},createElement:function(){return mkNode()}};
function ev(sel){var t={closest:function(s){return s.split(",").indexOf(sel)>=0?t:null}};
 return {preventDefault:function(){},target:t}}
var reply={ok:true,status:202,json:function(){return Promise.resolve({park_id:"pid",stage:"check"})}};
function fetch(u,o){calls.push({u:u,o:o});var r=REPLY();return Promise.resolve(r)}
var REPLY=function(){return reply};
function tick(){return new Promise(function(r){setTimeout(r,0)})}
"""
    PAGE_JS = pkbtn.JS.replace("<script>", "").replace("</script>", "")

    def js(self, body, reply="reply"):
        return run_button_js(self.HARNESS + self.PAGE_JS, "REPLY=function(){return " + reply + "};" + body)

    def test_confirm_posts_once_with_token_and_confirm_flag(self):
        out = self.js("""
handlers.click(ev("#parkbtn"));out.open=!box.hidden;
handlers.click(ev("#pk-confirm .pk-ok"));await tick();await tick();await tick();
out.calls=calls.map(function(c){return {u:c.u,m:c.o.method,tok:c.o.headers["X-Board-Token"],body:c.o.body}});
out.msg=err.textContent;out.state=btn.attrs["data-pk-state"];""")
        self.assertTrue(out["open"])
        self.assertEqual(len(out["calls"]), 1)  # 只有确认这一次
        got = out["calls"][0]
        self.assertEqual(got["u"], "/s/w1%3Ap1/park")
        self.assertEqual(got["m"], "POST")
        self.assertEqual(got["tok"], "TOKSTUB")
        self.assertEqual(json.loads(got["body"]), {"confirm": True})
        self.assertIn("已提交", out["msg"])
        self.assertEqual(out["state"], "blocked")  # 受理后按钮收紧，防重复点

    def test_cancel_and_escape_send_nothing(self):
        out = self.js("""
handlers.click(ev("#parkbtn"));handlers.click(ev("#pk-confirm .pk-cancel"));
out.afterCancel=box.hidden;
handlers.click(ev("#parkbtn"));handlers.keydown({key:"Escape",isComposing:false,preventDefault:function(){}});
out.afterEsc=box.hidden;out.n=calls.length;""")
        self.assertTrue(out["afterCancel"])
        self.assertTrue(out["afterEsc"])
        self.assertEqual(out["n"], 0)  # 取消 / Esc 零请求

    def test_pk_busy_is_defined_once(self):
        """同名函数只留一份：后面那份会按提升规则盖掉前面，失败回弹时又会把「确认停放」点亮。"""
        self.assertEqual(self.PAGE_JS.count('function pkBusy('), 1)

    def test_failure_keeps_confirm_disabled_when_hub_not_chosen(self):
        out = self.js("""
HUBRADIOS=[{value:"work"},{value:"personal"}];
handlers.click(ev("#parkbtn"));
var bad={ok:false,status:409,json:function(){return Promise.resolve({reason:"请选择工作或个人"})}};
REPLY=function(){return bad};
handlers.click(ev("#pk-confirm .pk-ok"));await tick();await tick();await tick();
out.disabled=ok.disabled;out.why=err.textContent;""")
        self.assertEqual(out["why"], "请选择工作或个人")
        self.assertTrue(out["disabled"], '失败回弹不能把未选归属的确认键重新点亮')

    def test_missing_hub_blocks_confirm_until_a_choice_is_made(self):
        """缺归属：单选出现时确认键是灰的；点了也不发请求，只在原地写原因。"""
        out = self.js("""
HUBRADIOS=[{value:"work"},{value:"personal"}];
handlers.click(ev("#parkbtn"));out.disabled=ok.disabled;
handlers.click(ev("#pk-confirm .pk-ok"));await tick();await tick();
out.blocked=calls.length;out.why=err.textContent;""")
        self.assertTrue(out["disabled"], '未选归属就不该能确认')
        self.assertEqual(out["blocked"], 0, '未选归属不能发请求')
        self.assertEqual(out["why"], '请选择工作或个人')

    def test_choice_is_sent_with_the_confirm_click(self):
        out = self.js("""
HUBRADIOS=[{value:"work"},{value:"personal"}];
var picked=null;  // 先把单选当未选，再模拟用户点一下
document.querySelector=function(s){return s.indexOf("pk-hub")>=0?picked:null};
handlers.click(ev("#parkbtn"));out.disabled=ok.disabled;
picked={value:"personal"};handlers.change({target:{name:"pk-hub"}});out.afterPick=ok.disabled;
handlers.click(ev("#pk-confirm .pk-ok"));await tick();await tick();await tick();
out.body=JSON.parse(calls[0].o.body);""")
        self.assertTrue(out["disabled"], '单选出现但没选前是灰的')
        self.assertFalse(out["afterPick"], '选了就要能确认')
        self.assertEqual(out["body"], {"confirm": True, "hub": "personal"})

    def test_rejection_reason_is_visible_not_silent(self):
        out = self.js("""
handlers.click(ev("#parkbtn"));handlers.click(ev("#pk-confirm .pk-ok"));await tick();await tick();await tick();
out.err=err.textContent;out.disabled=ok.disabled;out.label=ok.textContent;""",
            reply='{ok:false,status:409,json:function(){return Promise.resolve({reason:"还有 2 个未结束的内部子任务"})}}')
        self.assertEqual(out["err"], "还有 2 个未结束的内部子任务")
        self.assertFalse(out["disabled"])  # 失败后确认键恢复可点，不假成功
        self.assertEqual(out["label"], "确认停放")

    def test_network_failure_is_stated(self):
        out = self.js("""
handlers.click(ev("#parkbtn"));handlers.click(ev("#pk-confirm .pk-ok"));await tick();await tick();await tick();
out.err=err.textContent;""", reply='Promise.reject(Error("net"))')
        self.assertIn("网络不通", out["err"])


EXTRA = ("var wrapEl=mkNode();wrapEl.className='pkw';wrapEl.attrs={'data-pk-state':'blocked',title:'还有子任务'};\n"
         "var moreEl=mkNode();moreEl.className='mi pkproxy';moreEl.attrs={'data-pk-state':'blocked',title:'还有子任务'};\n")


class TestBlockedFeedback(unittest.TestCase):
    """不可点时点下去必须有可见反馈：手机上 hover 不出 title，disabled 按钮又把点击吞掉。"""

    HARNESS = r"""
var calls=[],handlers={},boxHidden=true;
function matches(n,part){var m=part.match(/^(\w*)(?:\[(\w+)=([^\]]+)\])?$/);if(!m)return false;
var cls=m[1]&&n.className&&(" "+n.className+" ").indexOf(" "+m[1]+" ")>=0;
if(m[1]&&!cls)return false;
if(m[2])return (n.attrs&&n.attrs[m[2]]||"")===m[3];return true}
function mkNode(cls){var n={className:cls||"",textContent:"",hidden:true,disabled:false,attrs:{},parentNode:null,
  setAttribute:function(k,v){this.attrs[k]=v},getAttribute:function(k){return this.attrs[k]||""},
  appendChild:function(c){c.parentNode=this},removeChild:function(c){c.parentNode=null}};
n.closest=function(sel){var parts=sel.split(",");for(var e=n;e;e=e.parentNode){
  for(var i=0;i<parts.length;i++){var p=parts[i].trim();
    if(p[0]==="#"){if(e===n&&p.slice(1)==="parkbtn")return e;continue}
    if(matches(e,p))return e}}
  return null};return n}
var err=mkNode(),ok=mkNode(),cancel=mkNode(),btn=mkNode();
btn.attrs={"data-pk-pane":"w1:p1","data-pk-state":"blocked",title:"还有子任务"};btn.disabled=true;
var box={hidden:true,querySelector:function(x){return x==="[data-pk-error]"?err:x===".pk-ok"?ok:null},
  querySelectorAll:function(){return [ok,cancel]}};
var bodyKids=[];
var body={dataset:{csrf:"TOKSTUB"},kids:bodyKids,contains:function(){return true},
  appendChild:function(n){bodyKids.push(n)},removeChild:function(n){var i=bodyKids.indexOf(n);if(i>=0)bodyKids.splice(i,1)}};
var document={body:body,getElementById:function(id){return id==="pk-confirm"?box:id==="parkbtn"?btn:null},
  querySelectorAll:function(){return []},querySelector:function(){return null},
  addEventListener:function(t,f){handlers[t]=f},createTextNode:function(t){return {text:t}},
  createElement:function(c){return mkNode(c.endsWith("pktip")?"pktip":c)}};
""" + EXTRA + r"""
function attrNode(node,sel){var t={closest:function(x){return x.split(",").indexOf(sel)>=0?node:null}};
 return {preventDefault:function(){},target:t}}
// 点击目标按选择器直接取节点；closest 只按「这段选择器里提到了我这个节点」来回答，
// 够验证委托逻辑，又不假装成真的 CSS 引擎
function ev(sel){var node=sel==="#parkbtn"?btn:sel.indexOf("pk-more")>=0?moreEl:wrapEl;
 return {preventDefault:function(){},target:{closest:function(x){
   var parts=x.split(","),own=node===btn?"#parkbtn":node===wrapEl?"pkw":"pk-more";
   for(var i=0;i<parts.length;i++){if(parts[i].indexOf(own)>=0)return node}
   return null}}}}
function tips(){return bodyKids.filter(function(n){return n.className==="pktip"}).map(function(n){return n.textContent})}
var reply={ok:true,status:202,json:function(){return Promise.resolve({park_id:"pid",stage:"check"})}};
function fetch(u,o){calls.push({u:u,o:o});return Promise.resolve(reply)}
function tick(){return new Promise(function(r){setTimeout(r,0)})}
"""
    PAGE_JS = pkbtn.JS.replace("<script>", "").replace("</script>", "")

    def js(self, body):
        return run_button_js(self.HARNESS + self.PAGE_JS, body)

    def test_blocked_button_hands_pointer_to_wrapper(self):
        """disabled 的 <button> 自己吞点击、也不派发事件：把命中让给外层 span，才收得到这一下。"""
        blocked = dict(rules(pkbtn.CSS)).get(".pkbtn[data-pk-state=blocked]", "")
        self.assertIn("pointer-events:none", blocked)
        self.assertIn("data-pk-state=\"blocked\"", pkbtn.button("w1:p1", {"eligible": False, "reason": "还有子任务"}))

    def test_blocked_menu_proxy_still_receives_click(self):
        """窄屏菜单项：disabled 收不到点击，改用 aria-disabled 表达「不能停」，按下去要能说出原因。"""
        item = pkbtn.menu_item("w1:p1", {"eligible": False, "status": "running", "reason": "还有 2 个未结束的内部子任务"})
        self.assertIn('data-pk-state="blocked"', item)
        self.assertIn('aria-disabled="true"', item)
        self.assertNotIn(" disabled", item.replace("aria-disabled", ""))   # 不加 disabled，否则点了什么都不发生
        self.assertIn('title="还有 2 个未结束的内部子任务"', item)

    def test_blocked_tap_shows_reason_and_sends_nothing(self):
        out = self.js("""
handlers.click(ev(".pkw[data-pk-state=blocked]"));out.tip=tips();
handlers.click(ev("[data-pk-more][data-pk-state=blocked]"));out.tip2=tips();
out.n=calls.length;out.open=box.hidden;""")
        self.assertEqual(out["tip"][-1], "还有子任务")   # 原因原样贴出，不模糊成「不能停放」
        self.assertEqual(out["tip2"][-1], "还有子任务")
        self.assertEqual(out["n"], 0)                 # 一个请求都不发
        self.assertTrue(out["open"])                   # 也不假装打开确认层

    def test_ready_tap_opens_confirm_without_tip(self):
        out = self.js("""
btn.disabled=false;btn.attrs["data-pk-state"]="ready";
handlers.click(ev("#parkbtn"));out.open=!box.hidden;out.tips=tips();out.n=calls.length;""")
        self.assertTrue(out["open"])
        self.assertEqual(out["tips"], [])
        self.assertEqual(out["n"], 0)


class TestMenuProxySync(unittest.TestCase):
    """切会话时后端下发的停放状态：窄屏菜单项不能被重新设成 disabled，aria 也不能残留。"""

    def test_hook_never_disables_menu_proxy_and_clears_aria(self):
        js = ui.page_js()
        self.assertIn('m.removeAttribute("disabled")', js)   # blocked → ready 也要能点
        self.assertIn('m.setAttribute("aria-disabled"', js)
        self.assertIn('m.removeAttribute("aria-disabled")', js)
        self.assertNotIn('m.disabled=!ok', js)


if __name__ == "__main__":
    unittest.main()
