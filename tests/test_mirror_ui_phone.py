"""手机导航（<900px）：data-tabs 标记、tnLayer 返回栈、样式隔离、对话内额度卡片。"""
import json
import re
import shutil
import subprocess
import unittest

from tests.feature_file import here
from tests import test_mirror_ui_dock  # noqa: F401  先把 scripts 目录挂上，单独跑这份也能导入
from tower_plugins.quota import mirror_ui_quotacard as qcard
from tower_app.features.web.core import mirror_nav as nav, mirror_ui_dock as dock, mirror_ui_phone as phone

NODE = shutil.which("node")


def run_node(code):
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True, timeout=15)
    return json.loads(r.stdout)


def run_head(phone_on=True, wide_on=False, tabs=None, pins=None, rail=None):
    store = {k: v for k, v in (("tn-tabs", tabs), ("tn-pins", pins), ("tn-rail", rail)) if v is not None}
    js = dock.HEAD.removeprefix("<script>").removesuffix("</script>")
    code = f"""const store={json.dumps(store)},vars={{}},data={{}},qs={{}};globalThis.window=globalThis;
globalThis.localStorage={{getItem:k=>k in store?store[k]:null}};
globalThis.matchMedia=q=>{{const m={{matches:q.includes("max-width:899px")?{json.dumps(phone_on)}:{json.dumps(wide_on)},cbs:[],
  addEventListener(_,f){{this.cbs.push(f)}}}};qs[q.includes("max-width:899px")?"phone":"wide"]=m;return m}};
globalThis.document={{documentElement:{{dataset:data,style:{{setProperty:(k,v)=>vars[k]=v}}}}}};
{js}
const snap=()=>({{tabs:data.tabs??null,dock:data.dock??null,vars:{{...vars}}}});
const first=snap();
qs.phone.matches=!qs.phone.matches;qs.wide.matches=!qs.wide.matches;qs.phone.cbs.forEach(f=>f());
console.log(JSON.stringify([first,snap()]))"""
    return run_node(code)


@unittest.skipUnless(NODE, "需要 node")
class PhoneNavTests(unittest.TestCase):
    def test_tabs_and_dock_marks_are_mutually_exclusive(self):
        """≤899 套 data-tabs（默认三项，读 tn-tabs 最多 3 个并过滤无效/重复）；≥900 横屏套 data-dock；两者不同时在。"""
        first, flipped = run_head(phone_on=True, wide_on=False)
        three = here(("docs", "steward", "quota", "todo"))[:3]
        self.assertEqual(first["tabs"], " ".join(three))
        self.assertIsNone(first["dock"])
        self.assertEqual(first["vars"], {f"--d-{k}": i for i, k in enumerate(three, 1)})
        self.assertIsNone(flipped["tabs"])
        self.assertEqual(flipped["dock"], " ".join(here(("docs", "steward", "issues", "quota", "todo", "command"))[:4]))

        custom, _ = run_head(phone_on=True, tabs='["todo","todo","不存在","s","voice","radar","task"]')
        self.assertEqual(custom["tabs"], here("todo voice radar"))
        self.assertIsNone(custom["dock"])
        self.assertEqual(custom["vars"], {f"--d-{k}": i for i, k in enumerate(here(("todo", "voice", "radar")), 1)})

        bad, _ = run_head(phone_on=True, tabs="坏的")
        self.assertEqual(bad["tabs"], " ".join(three))
        neither, _ = run_head(phone_on=False, wide_on=False)
        self.assertEqual((neither["tabs"], neither["dock"]), (None, None))
        rail, _ = run_head(phone_on=False, wide_on=True, rail="1")
        self.assertEqual((rail["tabs"], rail["dock"]), (None, None))

    def test_tn_layer_history_stack_and_reload_cleanup(self):
        """tnLayer：push 只记一条；popstate 调关法并拦后续监听；pop(then) 先退再做；带标记刷新自动退掉。"""
        js = phone.JS.removeprefix("<script>").removesuffix("</script>")
        code = f"""function boot(initState){{
  const log=[],stack=[initState],cap=[],bub=[];
  globalThis.window=globalThis;delete globalThis.tnLayer;delete globalThis.tnSwipe;
  globalThis.addEventListener=(ev,fn,useCap)=>{{if(ev==="popstate")(useCap?cap:bub).push(fn)}};
  function firePop(){{let stop=false;const e={{stopImmediatePropagation(){{stop=true}}}};
    for(const fn of cap){{fn(e);if(stop)return}}for(const fn of bub){{fn(e);if(stop)return}}}}
  globalThis.history={{get state(){{return stack[stack.length-1]}},
    pushState(s){{stack.push(s);log.push("push:"+stack.length)}},
    back(){{if(stack.length>1)stack.pop();log.push("back:"+stack.length);firePop()}}}};
  {js}
  return {{log,stack,cap,bub,firePop}};
}}
const a=boot(null);let other=0,shuts=[];
a.cap.push(()=>other++);a.bub.push(()=>other++);
window.tnLayer.push(()=>shuts.push("first"));
window.tnLayer.push(()=>shuts.push("second"));  // 已有浮层：不重复 push
const afterPush=[a.stack.length,a.log.slice()];
a.stack.pop();a.firePop();  // 用户右滑/按返回
const afterSwipe=[shuts.slice(),other,a.stack.length];

window.tnLayer.push(()=>shuts.push("never"));
const order=[];
window.tnLayer.pop(()=>order.push("then:"+a.stack.length));
const afterPop=[order.slice(),shuts.slice(),a.stack.length,a.log.slice()];

// 页面自己跳走后，tnLayer 不再在栈顶：pop 不调用 history.back，直接执行 then
window.tnLayer.push(()=>shuts.push("away"));
a.stack.push({{other:1}});
const beforeAway=a.log.length;
window.tnLayer.pop(()=>order.push("away-then"));
const awayOk=[a.log.length===beforeAway,order[order.length-1]];

// 带着 tnLayer 记录刷新：自动退掉多出来的那条
const c=boot({{tnLayer:1}});
console.log(JSON.stringify({{afterPush,afterSwipe,afterPop,awayOk,reload:c.log}}))"""
        got = run_node(code)
        self.assertEqual(got["afterPush"], [2, ["push:2"]])
        self.assertEqual(got["afterSwipe"], [["second"], 0, 1])
        self.assertEqual(got["afterPop"], [["then:1"], ["second"], 1, ["push:2", "push:2", "back:1"]])
        self.assertEqual(got["awayOk"], [True, "away-then"])
        self.assertEqual(got["reload"], ["back:1"])

    def test_tn_layer_survives_quick_taps_and_page_moving_underneath(self):
        """浏览器退记录是异步的：没退完又开、又关，不能多退一步或把新开的关掉；开着时页面换了地址，再返回要让页面跟着换。"""
        js = phone.JS.removeprefix("<script>").removesuffix("</script>")
        got = run_node("""globalThis.window=globalThis;const cap=[],log=[];let stack=[null],queue=[];
globalThis.addEventListener=(ev,fn)=>{if(ev==="popstate")cap.push(fn)};
globalThis.history={get state(){return stack[stack.length-1]},pushState(s){stack.push(s)},back(){queue.push(1)}};
let passed=0;const settle=()=>{while(queue.length){queue.shift();stack.pop();let stop=false;const e={state:stack[stack.length-1],stopImmediatePropagation(){stop=true}};for(const f of cap)f(e);if(!stop)passed++}};
""" + js + """
tnLayer.push(()=>log.push("关甲"));tnLayer.pop(()=>log.push("甲之后"));tnLayer.push(()=>log.push("关乙"));settle();
const reopened=[stack.length,log.slice()];
tnLayer.pop();tnLayer.pop();settle();const twice=stack.length;
tnLayer.push(()=>log.push("关丙"));tnLayer.pop();tnLayer.push(()=>log.push("不该开"));tnLayer.pop();settle();const cancelled=stack.length;
tnLayer.push(()=>log.push("关丁"));stack.push({page:"B"});history.back();settle();
console.log(JSON.stringify({reopened,twice,cancelled,passed,log}))""")
        self.assertEqual(got["reopened"], [2, ["甲之后"]])  # 乙还开着，占着一条记录
        self.assertEqual((got["twice"], got["cancelled"]), (1, 1))
        self.assertEqual((got["passed"], got["log"]), (1, ["甲之后", "关丁"]))

    def test_phone_css_scoped_to_data_tabs(self):
        """样式规则全以 html[data-tabs] 起头（.ta-bg{display:none} 和 @media 外壳除外）。"""
        css = re.sub(r"/\*.*?\*/", "", phone.CSS, flags=re.S)
        css = re.sub(r"@media[^{]+\{([^{}]*\{[^{}]*\})\}", r"\1", css)
        rules = re.findall(r"([^{}]+)\{([^{}]*)\}", css)
        self.assertTrue(rules)
        for sel, body in rules:
            s = sel.strip()
            if s == ".ta-bg":
                self.assertEqual(body.strip(), "display:none")
                continue
            for one in re.split(r",(?![^(]*\))", s):
                self.assertTrue(one.strip().startswith("html[data-tabs]"), f"越界选择器：{one}")
        self.assertIn(phone.CSS, nav.CSS)

    def test_quotacard_open_guards_and_phone_open(self):
        """额度卡片：非 /quota、无会话、电脑宽时 open 返回 false；手机 + 会话 + /quota 返回 true。"""
        code = f"""const mounts=[],pushed=[],gone=[];let P="w1:p1",isPhone=true;
function mk(tag){{const e={{tagName:tag,className:"",style:{{}},hidden:false,children:[],listeners:{{}},
  setAttribute(){{}},addEventListener(k,f){{(this.listeners[k]??=[]).push(f)}},
  append(...xs){{this.children.push(...xs)}},remove(){{gone.push(this.className)}},focus(){{}},
  querySelector(s){{if(s==="iframe")return this._if||(this._if=mk("iframe"));
    if(s===".qc-h")return this._h||(this._h=mk("div"));
    if(s===".qc-x")return this._x||(this._x=mk("button"));
    if(s===".qc-r")return this._r||(this._r=mk("button"));return null}}}};return e}}
const wrap={{inert:false}},body=mk("body");
globalThis.window=globalThis;
globalThis.tnSide={{link(){{}},esc(){{}}}};
globalThis.tnLayer={{push(f){{pushed.push(f)}},pop(t){{if(t)t()}}}};
globalThis.tnSwipe=()=>{{}};
globalThis.__tnBar={{phone:{{get matches(){{return isPhone}}}}}};
globalThis.document={{body,createElement:mk,querySelector:s=>s===".wrap"?wrap:null,addEventListener(){{}}}};
globalThis.addEventListener=()=>{{}};
{qcard.JS}
const r1=window.tnCard.open({{href:"http://t/todo"}});
P="";const r2=window.tnCard.open({{href:"http://t/quota"}});
P="w1:p1";isPhone=false;const r3=window.tnCard.open({{href:"http://t/quota"}});
isPhone=true;const r4=window.tnCard.open({{href:"http://t/quota?t=used#x"}});
const src=body.children[1]._if.src;
const inert=wrap.inert,n=pushed.length;
let hid=0;globalThis.tnBar={{open:()=>true,hide:()=>hid++}};window.tnCard.close();const closed=[wrap.inert,gone.length];
window.tnCard.open({{href:"http://t/quota"}});P="w2:p2";mounts.forEach(f=>f());const moved=[wrap.inert,gone.length,hid];
let stop=0;window.tnCard.open({{href:"http://t/quota"}});const ate=window.tnEsc({{key:"Escape",preventDefault(){{stop++}},stopImmediatePropagation(){{stop++}}}});
console.log(JSON.stringify({{r1,r2,r3,r4,src,inert,pushed:n,closed,moved,esc:[ate,stop,wrap.inert],after:window.tnEsc({{key:"Escape"}})}}))"""
        got = run_node(code)
        self.assertEqual(got, {"r1": False, "r2": False, "r3": False, "r4": True,
                               "src": "/quota?t=used&embed=1#x", "inert": True, "pushed": 1,
                               "closed": [False, 2], "moved": [False, 4, 1], "esc": [True, 2, False], "after": False})  # 关了、换了会话、按 Esc：对话都能再点


if __name__ == "__main__":
    unittest.main()
