"""执行真实刷新脚本，虚拟时间验证输入保护、轮询复用与防循环。"""
import json
import shutil
import subprocess
import sys
import unittest
from unittest import mock
from tests.feature_file import here, needs
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.core.mirror_ui_hold as hold
import tower_app.features.web.core.mirror_ui_reload as reload_ui
import tower_app.features.web.core.page_assets as page_assets

NODE = shutil.which('node')
SETUP = r'''
const vm=require('vm');
let now=10000, jobs=[], store={}, reloads=0, calls=[], frames=[], selected=false;
let response={ok:true,url:'http://mirror/b/m',headers:{get:()=> 'new'}};
function doc(){return {listeners:{},activeElement:null,get defaultView(){return this===document?window:null},
 addEventListener(k,f){(this.listeners[k]??=[]).push(f)},
 querySelectorAll(s){return s==='iframe'?frames:[]},querySelector(){return null},
 getElementById(k){return (this.fields||{})[k]||null},
 getSelection(){return {isCollapsed:!this.selected}},selected:false}}
let document=doc();
function emit(d,k,e={}){(d.listeners[k]||[]).forEach(f=>f(e))}
const window={document,location:{origin:'http://mirror',pathname:'/s/w1:p1',href:'http://mirror/s/w1:p1',reload(){reloads++}},
 sessionStorage:{getItem(k){return store[k]||null},setItem(k,v){store[k]=v},removeItem(k){delete store[k]}},
 fetch(u,o){calls.push([u,o]);return response instanceof Error?Promise.reject(response):Promise.resolve(response)},
 addEventListener(k,f){document.addEventListener(k,f)}};
const rawFetch=window.fetch;
document.location=window.location;window.window=window;window.parent=window;window.top=window;
const context={window,document,location:window.location,sessionStorage:window.sessionStorage,URL,Set,WeakSet,
 Date:{now:()=>now},setTimeout(f,ms){let j={f,at:now+ms};jobs.push(j);return j},
 clearTimeout(j){jobs=jobs.filter(x=>x!==j)},console};
vm.createContext(context);
function boot(){vm.runInContext(SCRIPT,context)}
async function flush(){for(let i=0;i<8;i++)await Promise.resolve()}
async function tick(ms){now+=ms;let due=jobs.filter(x=>x.at<=now);jobs=jobs.filter(x=>x.at>now);
 due.forEach(j=>j.f());await flush()}
async function get(){await window.fetch('/b/m');await flush()}
'''


@unittest.skipUnless(NODE, '需要 node')
class ReloadBehaviorTest(unittest.TestCase):
    def run_js(self, actions):
        script = reload_ui.script('old').split('>', 1)[1].rsplit('</script>', 1)[0]
        code = 'const SCRIPT=' + json.dumps(script) + ';\n' + SETUP
        code += '\n(async()=>{boot();' + actions + '})().catch(e=>{console.error(e);process.exit(1)})'
        got = subprocess.run([NODE, '-e', code], text=True, capture_output=True, timeout=10)
        self.assertEqual(got.returncode, 0, got.stderr)
        return json.loads(got.stdout)

    def test_existing_get_triggers_reload_once_even_after_stale_html_boot(self):
        self.assertEqual(self.run_js('await get();boot();await get();console.log(JSON.stringify(reloads))'), 1)

    def test_webkit_reopens_same_address_instead_of_reload(self):
        """苹果内核 reload() 会把存好的文件重下一遍；重开同一地址不会。会丢位置或拿到旧页时仍用 reload。"""
        run = lambda ua, extra="", age=9000: self.run_js(f"""let same=[];location_=window.location;location_.hash='';location_.replace=u=>same.push(u);
context.navigator={{userAgent:{ua!r}}};context.performance={{now:()=>{age}}};window.scrollY=0;{extra};await get();const first=[same.length,reloads];
boot();await get();boot();await get();console.log(JSON.stringify([first,[same.length,reloads],same[0]||""]))""".replace("location_", "loc").replace("let same=[];", "let same=[],loc;"))
        safari, chrome = "AppleWebKit/605.1.15 Safari/604.1", "AppleWebKit/537.36 Chrome/140.0 Safari/537.36"
        # 重开后仍是旧页（别的窗口刚打开过同一页，短缓存是新的）：补一次 reload，之后不再动
        self.assertEqual(run(safari), [[1, 0], [1, 1], "http://mirror/s/w1:p1"])
        for case in (run(chrome), run(safari, "window.scrollY=300"), run(safari, "loc.hash='#x'"), run(safari, age=3000)):
            self.assertEqual(case, [[0, 1], [0, 1], ""])

    SAFARI = """context.navigator={userAgent:'AppleWebKit/605.1.15 Safari/604.1'};context.performance={now:()=>9000};
window.scrollY=0;window.location.hash='';let same=0;window.location.replace=()=>same++;"""

    def test_late_answers_do_not_turn_a_reopen_into_reload(self):
        got = self.run_js(self.SAFARI + """await Promise.all([get(),get(),get()]);await tick(9000);await get();const a=[same,reloads];
await tick(30000);await get();console.log(JSON.stringify([a,[same,reloads]]))""")
        self.assertEqual(got, [[1, 0], [1, 1]], "换页途中不再刷；半分钟还没换成才补一次")

    def test_draft_is_not_overwritten_before_it_is_restored(self):
        got = self.run_js(self.SAFARI + """let ta={value:'没发的字',id:'ta'};document.fields={ta};await get();
ta.value='';document.readyState='loading';document.listeners={};boot();await get();await tick(600);const early=reloads;
document.readyState='interactive';emit(document,'DOMContentLoaded');await tick(600);
console.log(JSON.stringify([same,early,reloads,ta.value,store['mirror-draft:/todo']]))""")
        self.assertEqual(got, [1, 0, 1, "没发的字", "没发的字"])

    def test_typing_defers_until_three_seconds_idle(self):
        got = self.run_js('''emit(document,'keydown');await get();let a=reloads;
await tick(2999);let b=reloads;await tick(1001);console.log(JSON.stringify([a,b,reloads]))''')
        self.assertEqual(got, [0, 0, 1])

    def test_composition_waits_until_end_and_idle(self):
        got = self.run_js('''emit(document,'compositionstart');await get();await tick(5000);let a=reloads;
emit(document,'compositionend');await tick(2999);let b=reloads;await tick(1001);
console.log(JSON.stringify([a,b,reloads]))''')
        self.assertEqual(got, [0, 0, 1])

    def test_document_and_input_selection_defer(self):
        for guard, clear in [('document.selected=true', 'document.selected=false'),
                             ('document.activeElement={selectionStart:0,selectionEnd:2}',
                              'document.activeElement.selectionEnd=0')]:
            with self.subTest(guard=guard):
                got = self.run_js(guard + ';await get();await tick(5000);let a=reloads;' + clear +
                                  ';await tick(1000);console.log(JSON.stringify([a,reloads]))')
                self.assertEqual(got, [0, 1])

    def test_iframe_composition_typing_and_selection_protect_parent(self):
        got = self.run_js('''let child=doc();frames.push({contentDocument:child});
emit(document,'load',{target:frames[0]});emit(child,'compositionstart');await get();
await tick(5000);let a=reloads;emit(child,'compositionend');emit(child,'keydown');
child.selected=true;await tick(5000);let b=reloads;child.selected=false;await tick(1000);
console.log(JSON.stringify([a,b,reloads]))''')
        self.assertEqual(got, [0, 0, 1])

    def test_errors_missing_version_same_version_and_foreign_get_are_ignored(self):
        got = self.run_js('''for(let r of [new Error('offline'),{ok:false,headers:{get:()=> 'new'}},
{ok:true,headers:{get:()=>null}},{ok:true,headers:{get:()=> 'old'}}]){
response=r;try{await get()}catch(e){}};
response={ok:true,headers:{get:()=> 'new'}};await window.fetch('http://foreign/x');await flush();
await window.fetch('/write',{method:'POST'});await flush();console.log(JSON.stringify(reloads))''')
        self.assertEqual(got, 0)

    def test_fallback_is_readonly_once_per_minute_and_reuses_successful_polls(self):
        got = self.run_js('''response={ok:true,headers:{get:()=> 'old'}};
await tick(59000);let a=calls.length;await tick(1000);let b=calls.length;
await tick(30000);await get();await tick(30000);let c=calls.length;
console.log(JSON.stringify([a,b,c,calls[0]]))''')
        self.assertEqual(got[:3], [0, 1, 2])
        self.assertEqual(got[3][0], '/mirror/version')
        self.assertEqual(got[3][1]['cache'], 'no-store')
        self.assertNotIn('method', got[3][1])

    def test_child_version_check_reloads_top_instead_of_stealing_shared_marker(self):
        got = self.run_js('''let child=doc(),childReloads=0;
let sub={...window,fetch:rawFetch,document:child,top:window,parent:window,
 location:{...window.location,reload(){childReloads++}}};
vm.runInNewContext(SCRIPT,{...context,document:child,window:sub,location:sub.location});
await sub.fetch('/s/w1:p1/m');await flush();await get();
console.log(JSON.stringify([reloads,childReloads]))''')
        self.assertEqual(got, [1, 0])

    def test_todo_draft_survives_automatic_reload(self):
        got = self.run_js('''let ta={value:'待办草稿'};document.fields={ta};
await get();let saved=store['mirror-draft:/todo'];ta.value='';
emit(document,'DOMContentLoaded');
console.log(JSON.stringify([reloads,saved,ta.value]))''')
        self.assertEqual(got, [1, '待办草稿', '待办草稿'])

    def test_background_attachments_defer_reload(self):
        got = self.run_js('''document.hasParkedAttachments=true;await get();let before=reloads;
document.hasParkedAttachments=false;await tick(500);console.log(JSON.stringify([before,reloads]));''')
        self.assertEqual(got, [0, 1])

    def test_unsaved_annotation_and_attachment_defer_reload(self):
        for kind in ('annotation', 'attachment'):
            with self.subTest(kind=kind):
                setup = "let held=true;"
                if kind == 'annotation':
                    setup += "document.getElementById=k=>held&&k==='an-ta'?{value:'批注',readOnly:false}:null;"
                else:
                    setup += "document.querySelector=s=>held&&s.includes('.atts')?{}:null;"
                got = self.run_js(setup + '''await get();await tick(4000);let a=reloads;
held=false;await tick(1000);console.log(JSON.stringify([a,reloads]))''')
                self.assertEqual(got, [0, 1])

    def test_page_can_hold_until_it_is_free(self):
        """语音正说着、正念着就先别换；它闲下来自己换。"""
        self.assertEqual(self.run_js("""let talking=true;window.__towerHold=()=>talking;await get();await tick(9000);const held=reloads;
talking=false;await tick(500);console.log(JSON.stringify([held,reloads]))"""), [0, 1])

    def test_page_in_the_side_pane_is_asked_too(self):
        """电脑上接单台装在会话页的格子里：外层要换，也得问格子里那一页。"""
        self.assertEqual(self.run_js("""const child=doc();let unsent=true;Object.defineProperty(child,'defaultView',{value:{__towerHold:()=>unsent}});frames=[{contentDocument:child}];
await get();await tick(9000);const held=reloads;unsent=false;await tick(500);console.log(JSON.stringify([held,reloads]))"""), [0, 1])

    def hold(self, actions):
        """那一页自己答现在能不能换：true 是先别换。"""
        code = 'const SCRIPT=' + json.dumps(hold.JS) + r""";let on,touch,ok=true,reply={},shows=[];const field=(value,type='textarea',within='')=>({value,type,defaultValue:'',isConnected:true,closest:s=>within&&s.includes(within)?{}:null});
global.document={addEventListener(k,f){k==='input'?on=f:touch=f},querySelectorAll:()=>shows};global.window={fetch:async()=>({ok,clone:()=>({json:async()=>reply})})};const said=[];
(async()=>{eval(SCRIPT);const type=f=>on({target:f}),settle=()=>new Promise(r=>setTimeout(r,5)),ask=()=>said.push(window.__towerHold()),save=async body=>{await window.fetch('/x',{method:'POST',body});await settle()};
""" + actions + "\nconsole.log(JSON.stringify(said))})().catch(e=>{console.error(e);process.exit(1)})"
        got = subprocess.run([NODE, '-e', code], text=True, capture_output=True, timeout=10)
        self.assertEqual(got.returncode, 0, got.stderr)
        return json.loads(got.stdout)

    def test_unsent_words_hold_until_sent_or_cleared(self):
        self.assertEqual(self.hold("""ask();const f=field('写了一半');type(f);ask();f.value='';ask();
f.value='第一行\\n第"二"行';type(f);await save(JSON.stringify({other:'无关'}));ask();ok=false;await save(JSON.stringify({rows:['第一行','第"二"行']}));ask();
ok=true;await save(JSON.stringify({rows:['第一行','第"二"行']}));ask();type(f);const late=save(JSON.stringify({text:f.value}));f.value+='又写了';await late;ask();"""),
                         [False, True, False, True, True, False, True])

    def test_failed_save_and_a_trial_do_not_count_as_saved(self):
        """接单台没存成也回 200，里面写着 ok:false；「试判」只是把表单拿去试。"""
        self.assertEqual(self.hold("""const f=field('新规矩');type(f);reply={ok:false};await save(JSON.stringify({text:'新规矩'}));ask();
reply={ok:true};await save(JSON.stringify({action:'try',text:'新规矩'}));ask();await save(JSON.stringify({action:'rules',text:'新规矩'}));ask();"""), [True, True, False])

    def test_putting_it_back_lets_go(self):
        """点「放弃修改」，脚本把原来的字填回去：没有要丢的了。"""
        self.assertEqual(self.hold("""const f=field('原来的规矩');touch({target:f});f.value='改了';type(f);ask();touch({target:f});f.value='原来的规矩';ask();"""), [True, False])

    def test_search_box_and_closed_panels_never_hold(self):
        """过滤框一直留着字、关掉的弹窗里剩着字：拦着就永远换不了，还连带外层会话页。"""
        self.assertEqual(self.hold("""type(field('论文','search'));ask();type(field('旧字','text','dialog:not([open])'));ask();type(field('旧字','textarea','.sheet[hidden]'));ask();"""), [False] * 3)

    def test_any_visible_dialog_holds(self):
        self.assertEqual(self.hold("""let seen=true;shows=[{checkVisibility:()=>seen}];ask();seen=false;ask();"""), [True, False])

    def test_script_stays_inside_the_page(self):
        """带着版本号的脚本拆成文件，每重启一次就多存一份。"""
        self.assertLess(len(reload_ui.script()), page_assets.MIN)

    def test_every_page_left_open_gets_the_script(self):
        page = '<html><head></head><body></body></html>'
        for path in ('/s', '/s/w1:p1', *('/' + k for k in here(('todo', 'quota', 'voice', 'steward', 'orders', 'creator', 'radar')))):
            self.assertIn('mirror-autoreload', reload_ui.inject(page, path), path)
        for path in ('/voice/ball', '/voice/log', '/f/tower/x.html'):
            self.assertNotIn('mirror-autoreload', reload_ui.inject(page, path), path)

    @needs('hub')
    def test_ledger_brings_its_own_script(self):
        """台账不在导航里，但还能直接打开：照样要跟着新版自己刷新；取数据的接口不能混进脚本。"""
        from tower_plugins.hub import web
        for body, kind, want in (('<head><meta charset="utf-8"></head>', 'text/html; charset=utf-8', 1), ('{"html":"<meta charset=\\"utf-8\\">"}', 'application/json', 0)):
            handler = mock.Mock(path='/ledger')
            with mock.patch.object(web.ledger_page_mod, 'get', return_value=(body, kind)):
                web.ledger_page(handler, '/ledger', '')
            for one in ('mirror-autoreload', 'mirror-hold'):
                self.assertEqual(handler.reply.call_args.args[1].count(f'id="{one}"'), want, (kind, one))

    def test_storage_denial_never_loops(self):
        self.assertEqual(self.run_js('window.sessionStorage.setItem=()=>{throw Error()};'
                                     'await get();await tick(5000);console.log(JSON.stringify(reloads))'), 0)

    def test_response_is_returned_unchanged(self):
        got = self.run_js('''let r=await window.fetch('/b/m');await flush();
console.log(JSON.stringify([r===response,reloads]))''')
        self.assertEqual(got, [True, 1])
