"""右栏拖边线调大小：沿用 Node 跑 RAILSIZE_JS（最小 DOM 桩）；宽度/上下比例存 localStorage、双击恢复、读写异常照常用。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_app.features.web.chat.mirror_ui_diff as diff
from tower_app.features.web.chat import mirror_ui_railsize as rs

NODE = shutil.which("node")
SETUP = r'''
var store={},lsBroken=false,rafs=[],mounts=[],listeners={};
var localStorage={getItem:k=>{if(lsBroken)throw new Error("x");return k in store?store[k]:null},
 setItem:(k,v)=>{if(lsBroken)throw new Error("x");store[k]=String(v)},removeItem:k=>{if(lsBroken)throw new Error("x");delete store[k]}};
var props={};var innerWidth=1500;
function cls(){var s=new Set();return {add:k=>s.add(k),remove:k=>s.delete(k),contains:k=>s.has(k),has:k=>s.has(k)}}
var main={getBoundingClientRect:()=>({width:1100,right:1500}),appendChild:function(c){this.kids.push(c)},kids:[],querySelector:function(s){return this.kids[0]||null}};
var rtop={getBoundingClientRect:()=>({top:100,height:400})},rbot={getBoundingClientRect:()=>({top:520,height:400})};
var docEl={style:{setProperty:(k,v)=>{props[k]=String(v)},removeProperty:k=>{delete props[k]}}};
var body={classList:cls()};var railEl=null;
var document={documentElement:docEl,body:body,createElement:()=>({setAttribute(){},className:"",title:""}),
 addEventListener:(t,f)=>{(listeners[t]=listeners[t]||[]).push(f)},querySelector:s=>s===".rtop"?rtop:s===".rbot"?rbot:s===".rail"?railEl:null};
var window={addEventListener:(t,f)=>{(listeners["w:"+t]=listeners["w:"+t]||[]).push(f)}};
function addEventListener(t,f){window.addEventListener(t,f)}
function requestAnimationFrame(f){rafs.push(f);return rafs.length}
function runRaf(){var j=rafs.splice(0);j.forEach(f=>f())}
function $(id){return id==="main"?main:null}
var fetchCalls=0;function fetch(){fetchCalls++}
function target(kind){var captured=[];return {kind,closest:s=>s.split(",").map(x=>x.trim()).includes("."+kind)?target.last:null,
 setPointerCapture:i=>captured.push(i),releasePointerCapture:()=>{captured.length=0},hasPointerCapture:()=>captured.length>0}}
function fire(type,e){e=Object.assign({pointerId:1,button:0,preventDefault(){}},e);(listeners[type]||[]).forEach(f=>f(e))}
function handle(kind){var t=target(kind);t.closest=s=>s.split(",").map(x=>x.trim()).includes("."+kind)?t:null;return t}
'''


def run(js):
    code = SETUP + rs.RAILSIZE_JS + "\n" + js
    out = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=20)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "需要 node")
class RailResizeJsTest(unittest.TestCase):
    def test_width_drag_clamped_persisted_and_no_network(self):
        got = run('''mounts.forEach(f=>f());var h=handle("rrz");
fire("pointerdown",{target:h,clientX:1180});fire("pointermove",{target:h,clientX:1100});runRaf();var mid=props["--rw"];
fire("pointermove",{target:h,clientX:100});runRaf();var big=props["--rw"];
fire("pointermove",{target:h,clientX:1495});runRaf();var small=props["--rw"];
fire("pointerup",{target:h,clientX:1495});
console.log(JSON.stringify({mid,big,small,saved:store["tower-rail-w"],drag:body.classList.contains("rz-drag"),fetchCalls,rafLeft:rafs.length}))''')
        self.assertEqual(got["mid"], "400px")            # 右边缘 1500 - 鼠标 1100
        self.assertEqual(got["big"], "560px")            # 最大 560（中间栏要留 >= 460：1100-460=640 > 560）
        self.assertEqual(got["small"], "260px")          # 最小 260
        self.assertEqual(got["saved"], "260")
        self.assertFalse(got["drag"])
        self.assertEqual(got["fetchCalls"], 0)

    def test_center_column_keeps_room_on_narrow_window(self):
        got = run('''main.getBoundingClientRect=()=>({width:800,right:1500});mounts.forEach(f=>f());var h=handle("rrz");
fire("pointerdown",{target:h});fire("pointermove",{target:h,clientX:0});runRaf();
console.log(JSON.stringify({w:props["--rw"]}))''')
        self.assertEqual(got["w"], "340px")  # 800 - 460

    def test_split_drag_min_120_and_persist(self):
        got = run('''mounts.forEach(f=>f());var h=handle("rsp");
fire("pointerdown",{target:h,clientY:500});fire("pointermove",{target:h,clientY:100+200});runRaf();var a=[props["--rt"],props["--rb"]];
fire("pointermove",{target:h,clientY:5});runRaf();var top=props["--rt"];
fire("pointermove",{target:h,clientY:9999});runRaf();var bot=props["--rt"];
fire("pointerup",{target:h,clientY:9999});
console.log(JSON.stringify({a,top,bot,saved:store["tower-rail-split2"]}))''')
        self.assertEqual([float(x) for x in got["a"]], [0.25, 0.75])   # 上半 200 / 总 800
        self.assertEqual(float(got["top"]), 0.15)                       # 上半最小 120 / 800
        self.assertEqual(float(got["bot"]), 0.85)
        self.assertEqual(float(got["saved"]), 0.85)

    def test_restores_after_reload_and_survives_remount(self):
        got = run('''store["tower-rail-w"]="410";store["tower-rail-split2"]="0.3";mounts.forEach(f=>f());mounts.forEach(f=>f());
console.log(JSON.stringify({w:props["--rw"],rt:props["--rt"],rb:props["--rb"],kids:main.kids.length}))''')
        self.assertEqual((got["w"], float(got["rt"]), float(got["rb"])), ("410px", 0.3, 0.7))
        self.assertEqual(got["kids"], 1)  # 重复 mount 不重复建手柄

    def test_old_split_key_migrates_once_inverted(self):
        """旧键存的是「任务卡（当时在上）占比」；对调后上半是 Git，换算成 1-旧值写新键并删旧键，任务卡大小不变。"""
        got = run('''store["tower-rail-split"]="0.8";mounts.forEach(f=>f());var a=[props["--rt"],props["--rb"],store["tower-rail-split2"],"tower-rail-split" in store];
store["tower-rail-split2"]="0.4";store["tower-rail-split"]="0.9";mounts.forEach(f=>f());
console.log(JSON.stringify({a,kept:store["tower-rail-split2"]}))''')
        self.assertEqual([float(got["a"][0]), float(got["a"][1]), float(got["a"][2]), got["a"][3]], [0.2, 0.8, 0.2, False])
        self.assertEqual(float(got["kept"]), 0.4)  # 新键已有值时不再用旧键覆盖

    def test_double_click_resets(self):
        got = run('''store["tower-rail-w"]="410";store["tower-rail-split2"]="0.3";mounts.forEach(f=>f());
fire("dblclick",{target:handle("rrz")});var a=["--rw" in props,"tower-rail-w" in store,"--rt" in props];
fire("dblclick",{target:handle("rsp")});
console.log(JSON.stringify({a,rt:"--rt" in props,rb:"--rb" in props,s:"tower-rail-split2" in store}))''')
        self.assertEqual(got["a"], [False, False, True])  # 双击宽度手柄只恢复宽度
        self.assertEqual((got["rt"], got["rb"], got["s"]), (False, False, False))

    def test_storage_failures_and_garbage_fall_back_to_default(self):
        got = run('''lsBroken=true;mounts.forEach(f=>f());var h=handle("rrz");
fire("pointerdown",{target:h});fire("pointermove",{target:h,clientX:1200});runRaf();fire("pointerup",{target:h});fire("dblclick",{target:h});
lsBroken=false;store["tower-rail-w"]="abc";store["tower-rail-split2"]="7";props={};mounts.forEach(f=>f());
console.log(JSON.stringify({props}))''')
        self.assertEqual(got["props"], {})  # 取不到/乱值都用默认，不抛

    def test_window_resize_reclamps_stored_width(self):
        got = run('''store["tower-rail-w"]="560";mounts.forEach(f=>f());var a=props["--rw"];
main.getBoundingClientRect=()=>({width:900,right:1300});(listeners["w:resize"]||[]).forEach(f=>f());runRaf();
console.log(JSON.stringify({a,b:props["--rw"],kept:store["tower-rail-w"]}))''')
        self.assertEqual((got["a"], got["b"], got["kept"]), ("560px", "440px", "560"))  # 缩窗只改显示，不改存的值

    def test_only_left_button_drags(self):
        got = run('''mounts.forEach(f=>f());var h=handle("rrz");fire("pointerdown",{target:h,button:2});fire("pointermove",{target:h,clientX:1000});runRaf();
console.log(JSON.stringify({props,drag:body.classList.contains("rz-drag")}))''')
        self.assertEqual(got["props"], {})
        self.assertFalse(got["drag"])


@unittest.skipUnless(NODE, "需要 node")
class RailResizeClickAndBlurTest(unittest.TestCase):
    def test_plain_click_changes_nothing_and_saves_nothing(self):
        got = run('''railEl={getBoundingClientRect:()=>({left:1100})};mounts.forEach(f=>f());
var h=handle("rrz");fire("pointerdown",{target:h,clientX:1104});fire("pointerup",{target:h,clientX:1104});var w1=[props["--rw"],store["tower-rail-w"]];
var s=handle("rsp");fire("pointerdown",{target:s,clientY:505});fire("pointerup",{target:s,clientY:505});
console.log(JSON.stringify({w1,split:[props["--rt"],store["tower-rail-split2"]],drag:body.classList.contains("rz-drag")}))''')
        self.assertEqual(got["w1"], [None, None])      # 点一下不动：宽度不跳、不写 localStorage
        self.assertEqual(got["split"], [None, None])
        self.assertFalse(got["drag"])

    def test_width_drag_keeps_grab_offset(self):
        got = run('''railEl={getBoundingClientRect:()=>({left:1100})};mounts.forEach(f=>f());var h=handle("rrz");
fire("pointerdown",{target:h,clientX:1105});fire("pointermove",{target:h,clientX:1105});runRaf();var same=props["--rw"];
fire("pointermove",{target:h,clientX:1005});runRaf();var wider=props["--rw"];fire("pointerup",{target:h,clientX:1005});
console.log(JSON.stringify({same,wider,saved:store["tower-rail-w"]}))''')
        self.assertEqual((got["same"], got["wider"], got["saved"]), ("400px", "500px", "500"))  # 抓手偏移 5px 保持，不跳

    def test_blur_ends_drag_at_last_position(self):
        got = run('''mounts.forEach(f=>f());var h=handle("rrz");
fire("pointerdown",{target:h,clientX:1180});fire("pointermove",{target:h,clientX:1100});
(listeners["w:blur"]||[]).forEach(f=>f());var after=[body.classList.contains("rz-drag"),props["--rw"],store["tower-rail-w"]];
fire("pointermove",{target:h,clientX:900});runRaf();fire("pointerup",{target:h,clientX:900});
console.log(JSON.stringify({after,final:props["--rw"],saved:store["tower-rail-w"]}))''')
        self.assertEqual(got["after"], [False, "400px", "400"])   # 失焦：按最后一次有效位置落定并存盘
        self.assertEqual((got["final"], got["saved"]), ("400px", "400"))  # 之后的 move 不再生效

    def test_lost_pointer_capture_ends_drag_and_is_idempotent(self):
        got = run('''mounts.forEach(f=>f());var h=handle("rsp");
fire("pointerdown",{target:h,clientY:500});fire("pointermove",{target:h,clientY:300});
fire("lostpointercapture",{target:h});fire("lostpointercapture",{target:h});(listeners["w:blur"]||[]).forEach(f=>f());
console.log(JSON.stringify({drag:body.classList.contains("rz-drag"),rt:props["--rt"],saved:store["tower-rail-split2"]}))''')
        self.assertFalse(got["drag"])
        self.assertEqual((float(got["rt"]), float(got["saved"])), (0.25, 0.25))


class RailResizeWiringTest(unittest.TestCase):
    def test_widths_come_from_var_and_splitter_between_halves(self):
        self.assertNotIn("320px;overflow-y", diff.DIFF_CSS)
        self.assertIn("padding-right:var(--rw,320px)", diff.DIFF_CSS)
        self.assertIn("right:var(--rw,320px)", diff.DIFF_CSS)
        self.assertIn("var s=secHtml()", diff.DIFF_JS)  # 右栏改成三个分区堆叠，不再有上下对半的 .rsp 分隔线
        self.assertNotIn('class="rsp"', diff.DIFF_JS)

    def test_latest_button_not_shifted_by_rail_width(self):
        """↓最新 的包含块是 .cw（右栏打开时已被 padding 收窄），再按 --rw 左移会偏离对话栏中心 rw/2，最宽时贴边盖字。"""
        self.assertNotIn("railon .latest{left:calc(", diff.DIFF_CSS)

    def test_css_js_are_bundled_and_no_timers_or_requests(self):
        self.assertIn(rs.RAILSIZE_CSS, ui.CSS)
        self.assertIn(rs.RAILSIZE_JS, ui.JS)
        for banned in ("setInterval", "setTimeout", "fetch(", "XMLHttpRequest"):
            self.assertNotIn(banned, rs.RAILSIZE_JS)
        self.assertIn("min-height:120px", __import__("tower_app.features.web.chat.mirror_ui_railsec", fromlist=["RAILSEC_CSS"]).RAILSEC_CSS)
        self.assertIn("touch-action:none", rs.RAILSIZE_CSS)
        self.assertEqual(rs.RAILSIZE_CSS.count("@media (min-width:1100px) and (orientation:landscape)"), 1)
