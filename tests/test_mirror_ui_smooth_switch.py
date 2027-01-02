"""切会话的过渡：左栏底色滑到新行、消息区浮上来只在点进来时演一次；Git 那行先摆上次的，输入框不被晚到的一行顶开。"""
import json
import re
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms  # noqa: F401  初始化 scripts 导入路径
import tower_app.features.web.chat.mirror_ui_a as mirror_ui_a
import tower_app.features.web.core.mirror_ui_reload as mirror_ui_reload
from tower_app.features.web.chat.mirror_ui_ctl import CTL_CSS, CTL_JS

SEL = CTL_JS[CTL_JS.index("function sideSel("):CTL_JS.index("function selSlide(")]
SLIDE = CTL_JS[CTL_JS.index("function selSlide("):CTL_JS.index("var NAV=0;function go(")]
SG0 = "globalThis.location={href:'http://h/s'};" + next(x for x in CTL_JS.splitlines() if x.startswith("function sg0(")) + ";"
GITROW = mirror_ui_a.JS[mirror_ui_a.JS.index("var GITM={}"):mirror_ui_a.JS.index("// ---- 整页拖入文件")]

ROWS = r"""
function row(top,shown=true){const cls=new Set(),on=[],v={};return{cls,v,on,classList:{add:c=>cls.add(c),remove:c=>cls.delete(c)},style:{setProperty:(k,x)=>{v[k]=x}},
 getClientRects:()=>shown?[1]:[],getBoundingClientRect:()=>({top}),addEventListener:(n,f)=>on.push(f),removeEventListener:(n,f)=>on.splice(on.indexOf(f),1),
 end(name,target){on.slice().forEach(f=>f({target:target||this,animationName:name}))}}}
globalThis.matchMedia=()=>({matches:globalThis.still===true});
globalThis.getComputedStyle=()=>({backgroundColor:'rgb(1, 2, 3)',boxShadow:'none'});
"""


def node(code):
    p = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise AssertionError(p.stderr[-800:])
    return json.loads(p.stdout)


@unittest.skipUnless(shutil.which("node"), "需要 node")
class SmoothSwitch(unittest.TestCase):
    def test_selected_background_slides_from_the_old_row_once(self):
        got = node(ROWS + SLIDE + "const a=row(100),b=row(220);selSlide(a,b);const on=[...b.cls],v=b.v;b.end('other');b.end('glide',{});const still=[...b.cls];"
                   "b.end('glide');console.log(JSON.stringify([on,v,still,[...b.cls],b.on.length,[...a.cls]]))")
        self.assertEqual(got, [["glide"], {"--gl-bg": "rgb(1, 2, 3)", "--gl-sh": "none", "--gl-y": "-120px"}, ["glide"], [], 0, []])

    def test_no_slide_without_a_visible_old_row(self):
        got = node(ROWS + SLIDE + "const a=row(1),b=row(2),h=row(3,false);selSlide(null,b);selSlide(b,null);selSlide(b,b);selSlide(h,b);"
                   "console.log(JSON.stringify([...a.cls,...b.cls,...h.cls]))")
        self.assertEqual(got, [])

    def test_quick_switching_never_leaves_two_lit_rows(self):
        got = node(ROWS + SEL + SLIDE + """const R={a:row(0),b:row(50),c:row(90)};for(const r of Object.values(R)){r.classList.remove=(...c)=>c.forEach(x=>r.cls.delete(x));r.removeAttribute=()=>{}}
const sl={querySelectorAll:()=>Object.values(R).filter(r=>r.cls.has('sel')),querySelector:q=>q==='a.sel'?Object.values(R).find(r=>r.cls.has('sel')):R[q.match(/pid="(.)"/)[1]]};
globalThis.getComputedStyle=r=>({backgroundColor:r.cls.has('glide')?'transparent':'lit',boxShadow:'none'});
const to=p=>{const was=sl.querySelector('a.sel');selSlide(was,sideSel(p));return Object.entries(R).map(([k,r])=>k+[...r.cls].join('')).join()};
console.log(JSON.stringify([to('a'),to('b'),to('a'),R.a.v['--gl-bg'],to('b'),to('c')]))""")
        self.assertEqual(got, ["asel,b,c", "a,bselglide,c", "aselglide,b,c", "lit", "a,bselglide,c", "a,b,cselglide"])

    def test_heavy_page_is_opened_afresh_unless_something_is_going_on(self):
        """电脑版说这页占内存太多，点进会话就整页打开；正忙着（没发的附件、语音）、消息还在路上、小对话开着、后退，都照旧在页里换。"""
        ask = next(x for x in CTL_JS.splitlines() if x.startswith("function mayRenew("))
        turn = next(x for x in CTL_JS.splitlines() if "towerHeavy" in x and x.startswith("if("))
        got = node("const window=globalThis;let scFlights=[];" + SG0 + ask + """
const go=(set,push=true,sg='w1:p1',from='/s/w1%3Ap9',state=null)=>{scFlights=[];window.towerHeavy=1;window.tnSideChat={isOpen:()=>false};window.__tnBusy=()=>false;set&&set();
 const history={state},location={href:'',pathname:from,replace:u=>{location.href='换掉 '+u}};(function(url){""" + turn + """
})('/s/x');return location.href};
console.log(JSON.stringify([go(),go(()=>{delete window.tnSideChat}),go(null,true,'w1:p1','/s/w1%3Ap9',{tnFrom:1}),go(null,true,'w1:p1','/s',{tnFrom:1}),
 go(()=>{window.towerHeavy=0}),go(()=>{delete window.towerHeavy}),go(()=>{window.__tnBusy=()=>true}),go(()=>{delete window.__tnBusy}),go(()=>{scFlights=[{}]}),
 go(()=>{window.tnSideChat={isOpen:()=>true}}),go(null,false),go(null,true,'')]))""")
        self.assertEqual(got, ["/s/x", "/s/x", "换掉 /s/x", "/s/x"] + [""] * 8)
        self.assertIn("__tnBusy=busy;", mirror_ui_reload.JS)  # 问的那一声真有人答；没人答就一直不换

    def test_reduced_motion_leaves_nothing_behind(self):
        got = node(ROWS + SLIDE + "still=true;const a=row(1),b=row(2);selSlide(a,b);playOnce(a,'rise');console.log(JSON.stringify([[...a.cls,...b.cls],a.on.length+b.on.length]))")
        self.assertEqual(got, [[], 0])

    def test_opening_a_session_fades_in_once_even_when_it_was_ready(self):
        """备好的会话也要柔和地换上；同一条会话刷新、后退都不再演一遍。"""
        line = next(x for x in CTL_JS.splitlines() if '"#chat"].forEach' in x)
        act = re.search(r'if\(!sp&&push.*?\}\);', line)[0]
        for sp, push, want in ((False, True, [[".head .hl", 0.25], ["#chat", 0.25]]), (False, False, []), (True, True, [])):
            with self.subTest(sp=sp, push=push):
                got = node(f"const seen=[],window={{tnSoft:(e,f)=>seen.push([e,f])}},m={{querySelector:q=>q}},sp={json.dumps(sp)},push={json.dumps(push)};{act}console.log(JSON.stringify(seen))")
                self.assertEqual(got, want)

    def test_motion_only_touches_place_and_opacity_and_can_be_turned_off(self):
        block = CTL_CSS[CTL_CSS.index("@media (prefers-reduced-motion:no-preference)"):CTL_CSS.index(".side a .sm:empty")]
        self.assertEqual(CTL_CSS.count("animation:glide"), block.count("animation:glide"))
        for frames in re.findall(r"@keyframes glide\{from\{([^}]*)\}\}", block):
            self.assertLessEqual({d.split(":")[0] for d in frames.split(";")}, {"transform", "opacity"})
        self.assertEqual(len(re.findall(r"@keyframes glide", block)), 1)

    def git_row(self, body, store="{}"):
        return node(f"var hooks=[],mounts=[],P='a',drawn=[],box={{'tn-gitrow':{json.dumps(store)}}},sets=0;"
                    "globalThis.localStorage={getItem:k=>box[k]??null,setItem(k,v){sets++;box[k]=v}};function stSet(d){drawn.push(d.session_git)}"
                    + GITROW + "const feed=d=>hooks.forEach(f=>f(d)),open=p=>{P=p;mounts.forEach(f=>f())};" + body)

    def test_last_git_row_is_back_before_the_new_one_arrives(self):
        got = self.git_row("open('a');feed({msgs:[]});feed({session_git:{branch:'main'}});feed({session_git:{branch:'main'}});open('b');open('a');"
                           "console.log(JSON.stringify([drawn,sets,JSON.parse(box['tn-gitrow'])]))")
        self.assertEqual(got, [[{"branch": "main"}], 1, {"a": {"branch": "main"}}])  # 没见过的会话不乱摆；没变不重写

    def test_git_rows_remember_no_git_and_stay_small(self):
        got = self.git_row("feed({session_git:null});open('a');for(let i=0;i<45;i++){P='p'+i;feed({session_git:{branch:'x'+i}})}"
                           "const k=Object.keys(JSON.parse(box['tn-gitrow']));console.log(JSON.stringify([drawn,k.length,k[0],k[39]]))")
        self.assertEqual(got, [[None], 40, "p5", "p44"])

    def test_broken_storage_does_not_stop_the_page(self):
        for store in ("坏的", "1", '"x"', "true", "[]", "null"):
            with self.subTest(store=store):
                got = self.git_row("open('a');feed({session_git:{branch:'m'}});open('a');console.log(JSON.stringify([drawn,box['tn-gitrow']]))", store=store)
                self.assertEqual(got, [[{"branch": "m"}], '{"a":{"branch":"m"}}'])


if __name__ == "__main__":
    unittest.main()
