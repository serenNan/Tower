"""新建会话弹框行为；Node DOM/网络替身，不启动真实 agent。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.launch.mirror_ui_new_session as ui

DOM = r'''
class El {
 constructor(){this.value='';this.checked=false;this.textContent='';this.hidden=false;this.disabled=false;this.children=[];this.events={};this.attrs={};this.classList={toggle(){}}}
 addEventListener(k,f){this.events[k]=f}
 appendChild(e){this.children.push(e);if(this.children.length===1)this.value=e.value;return e}
 replaceChildren(){this.children=[];this.value=''}
 setAttribute(k,v){this.attrs[k]=v}
 focus(){focused=this}
}
var ids=['ns-open','ns-modal','ns-form','ns-runtime','ns-location','ns-wt','ns-wt-wrap','ns-wt-box','ns-wt-tip','ns-branch','ns-name','ns-prompt','ns-info','ns-error','ns-submit','ns-cancel','ns-existing','ns-first'];
var els=Object.fromEntries(ids.map(k=>[k,new El()])),focused=null,docEvents={},calls=[],pending=[];
els['ns-modal'].hidden=true;els['ns-runtime'].value='claude';
var document={body:{dataset:{csrf:'csrf-token'}},getElementById:k=>els[k],createElement:()=>new El(),addEventListener:(k,f)=>{docEvents[k]=f}};
var location={href:''},window=globalThis;
function fetch(url,options){calls.push({url,options});return new Promise((resolve,reject)=>pending.push({resolve,reject}))}
function reply(i,status,data){pending[i].resolve({ok:status>=200&&status<300,status,json:()=>Promise.resolve(data)})}
function event(extra={}){return {preventDefault(){},target:null,...extra}}
async function flush(){for(let i=0;i<20;i++)await Promise.resolve()}
async function open(){els['ns-open'].events.click(event());reply(calls.length-1,200,{tools:[{key:'claude',name:'Claude'},{key:'codex',name:'Codex'},{key:'opencode',name:'OpenCode',note:'DeepSeek · high',first:true},{key:'pi',name:'DeepSeek（Pi）',note:'DeepSeek V4.1 Flash · high'},{key:'agy',name:'Gemini（Agy）',note:'Gemini 4 Neon · Medium'}],locations:[{workspace:'w1',cwd:'/project',label:'Tower <img>'}]});await flush()}
function submit(){els['ns-form'].events.submit(event())}
'''


class RuntimeListTest(unittest.TestCase):
    def test_dialog_offers_all_five_runtimes(self):
        from tower_app.features.sessions.launch.mirror_new_session import tools
        names = {one['key']: one['name'] for one in tools()}
        self.assertEqual(set(names), {'claude', 'codex', 'opencode', 'pi', 'agy'})
        self.assertEqual((names['pi'], names['agy'], names['opencode']), ('DeepSeek（Pi）', 'Gemini（Agy）', 'OpenCode'))

@unittest.skipUnless(shutil.which("node"), "没有 node")
class NewSessionUiTest(unittest.TestCase):
    def run_js(self, action):
        source = DOM + ui.JS.removeprefix("<script>").removesuffix("</script>")
        source += "\n(async()=>{" + action + "})().catch(e=>{console.error(e);process.exit(1)});"
        out = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_options_are_text_and_runtime_high_is_visible(self):
        got = self.run_js('''await open();els['ns-runtime'].value='opencode';els['ns-runtime'].events.change(event());
console.log(JSON.stringify([els['ns-location'].children[0].textContent,els['ns-info'].textContent,els['ns-modal'].hidden,els['ns-submit'].disabled]));''')
        self.assertEqual(got, ["Tower <img>", "DeepSeek · high", False, True])

    def test_submit_exact_body_csrf_and_duplicate_click_is_suppressed(self):
        got = self.run_js('''await open();els['ns-runtime'].value='opencode';els['ns-name'].value='  新任务  ';els['ns-prompt'].value='第一条消息';
submit();submit();let busy=els['ns-submit'].disabled;reply(1,201,{pane:'w1:p2',message:'会话已创建',url:'/s/w1%3Ap2'});await flush();
console.log(JSON.stringify([calls.length,calls[1],busy,location.href]));''')
        self.assertEqual(got[0], 2)
        call = got[1]
        self.assertEqual(call["url"], "/sessions/new")
        self.assertEqual(call["options"]["headers"]["X-Board-Token"], "csrf-token")
        body = json.loads(call["options"]["body"])
        self.assertEqual(set(body), {"runtime", "workspace", "cwd", "name", "prompt"})
        self.assertEqual([body[k] for k in ("runtime", "workspace", "cwd", "name")], ["opencode", "w1", "/project", "新任务"])
        self.assertEqual(body['prompt'], '第一条消息')
        self.assertTrue(got[2])
        self.assertEqual(got[3], "")

    def test_partial_failure_keeps_pane_message_without_guessing_a_link(self):
        got = self.run_js('''await open();submit();reply(1,502,{error:'启动失败',pane:'w1:p2'});await flush();
console.log(JSON.stringify([calls.length,els['ns-error'].textContent,els['ns-existing'].hidden,els['ns-submit'].disabled,location.href]));''')
        self.assertEqual(got[0], 2)
        self.assertIn("启动失败", got[1])
        self.assertIn("保留", got[1])
        self.assertIn("w1:p2", got[1])
        self.assertTrue(got[2])
        self.assertFalse(got[3])
        self.assertEqual(got[4], "")

    def test_success_without_sid_displays_message_without_polling(self):
        got = self.run_js('''await open();submit();reply(1,201,{pane:'w1:p2',message:'已启动，稍后会在看板出现'});await flush();
console.log(JSON.stringify([els['ns-error'].textContent,els['ns-submit'].disabled,els['ns-existing'].hidden,calls.length,location.href]));''')
        self.assertEqual(got, ['已启动，稍后会在看板出现', False, True, 2, ''])

    def test_discoverable_url_is_only_offered_as_a_normal_link(self):
        got = self.run_js('''await open();submit();reply(1,201,{pane:'w1:p2',message:'会话已创建',url:'/s/w1%3Ap2'});await flush();
console.log(JSON.stringify([els['ns-error'].textContent,els['ns-existing'].href,els['ns-existing'].hidden,location.href,calls.length]));''')
        self.assertEqual(got, ['会话已创建', '/s/w1%3Ap2', False, '', 2])

    def test_network_error_ends_busy_without_automatic_retry(self):
        got = self.run_js('''await open();submit();pending[1].reject(Error('offline'));await flush();
console.log(JSON.stringify([els['ns-error'].textContent,els['ns-submit'].disabled,calls.length]));''')
        self.assertTrue(got[0])
        self.assertFalse(got[1])
        self.assertEqual(got[2], 2)

    def test_cancel_and_escape_close_and_restore_button_focus(self):
        got = self.run_js('''await open();els['ns-cancel'].events.click(event());let cancelled=els['ns-modal'].hidden;
await open();docEvents.keydown(event({key:'Escape'}));
console.log(JSON.stringify([cancelled,els['ns-modal'].hidden,focused===els['ns-open'],calls.length]));''')
        self.assertEqual(got, [True, True, True, 2])

    def test_escape_from_a_field_closes_once_and_ime_escape_does_not(self):
        got = self.run_js('''const esc=x=>event(Object.assign({key:'Escape'},x));
let idle=window.tnEsc(esc());await open();els['ns-prompt'].value='写了一半';
let ime=[window.tnEsc(esc({isComposing:true})),els['ns-modal'].hidden];
let one=[window.tnEsc(esc()),els['ns-modal'].hidden,els['ns-prompt'].value];
console.log(JSON.stringify([idle,ime,one]));''')
        self.assertEqual(got, [False, [True, False], [True, True, '写了一半']])

    def test_options_error_or_empty_list_disables_creation(self):
        got = self.run_js('''els['ns-open'].events.click(event());reply(0,503,{error:'herdr 不可用'});await flush();
let failed=[els['ns-error'].textContent,els['ns-submit'].disabled];
els['ns-open'].events.click(event());reply(1,200,{locations:[],tools:[{key:'claude',name:'Claude'},{key:'codex',name:'Codex'},{key:'opencode',name:'OpenCode',note:'DeepSeek · high',first:true},{key:'pi',name:'DeepSeek（Pi）',note:'DeepSeek V4.1 Flash · high'},{key:'agy',name:'Gemini（Agy）',note:'Gemini 4 Neon · Medium'}]});await flush();submit();
console.log(JSON.stringify([failed,els['ns-error'].textContent,els['ns-submit'].disabled,calls.length]));''')
        self.assertEqual(got[0], ["herdr 不可用", True])
        self.assertTrue(got[1])
        self.assertTrue(got[2])
        self.assertEqual(got[3], 2)

    def test_pi_and_agy_are_selectable_with_their_model_hint(self):
        got = self.run_js("""await open();
let pi=null,agy=null,required=[];
for(const rt of ['pi','agy']){els['ns-runtime'].value=rt;els['ns-runtime'].events.change(event());
  required.push(els['ns-prompt'].required);
  if(rt==='pi')pi=els['ns-info'].textContent;else agy=els['ns-info'].textContent}
els['ns-prompt'].value='';submit();
console.log(JSON.stringify([pi,agy,required,els['ns-error'].textContent,calls.length]));""")
        self.assertEqual(got[0], 'DeepSeek V4.1 Flash · high')
        self.assertEqual(got[1], 'Gemini 4 Neon · Medium')
        self.assertEqual(got[2], [False, False])
        self.assertEqual(got[3], '')
        self.assertEqual(got[4], 2)

    def test_pi_submit_body_keeps_only_the_existing_fields(self):
        got = self.run_js("""await open();els['ns-runtime'].value='agy';els['ns-runtime'].events.change(event());
els['ns-prompt'].value='读任务书';submit();
console.log(JSON.stringify([calls.length,JSON.parse(calls[1].options.body),els['ns-info'].textContent]));""")
        self.assertEqual(got[0], 2)
        self.assertEqual(got[1], {"runtime": "agy", "workspace": "w1", "cwd": "/project",
                                  "name": "", "prompt": "读任务书"})
        self.assertEqual(got[2], 'Gemini 4 Neon · Medium')

    def test_opencode_prompt_is_required_and_all_prompts_have_length_limit(self):
        got = self.run_js('''await open();els['ns-runtime'].value='opencode';submit();let empty=els['ns-error'].textContent;
els['ns-prompt'].value='x'.repeat(4001);submit();let long=els['ns-error'].textContent;
els['ns-prompt'].value='开始';submit();
console.log(JSON.stringify([empty,long,calls.length,JSON.parse(calls[1].options.body).prompt]));''')
        self.assertIn('首条消息', got[0])
        self.assertIn('4000', got[1])
        self.assertEqual(got[2:], [2, '开始'])

    def test_worktree_checkbox_and_branch_validation_and_real_git_creation(self):
        import os, tempfile
        from unittest import mock
        import tower_app.features.sessions.launch.mirror_new_session as mns

        # 1. 前端：勾选独立工作树提交带 worktree/branch
        got = self.run_js("""await open();
els['ns-wt'].checked=true;els['ns-wt'].events.change(event());
var shown=!els['ns-wt-box'].hidden;
els['ns-branch'].value='feat-wt-1';
submit();
console.log(JSON.stringify([shown,JSON.parse(calls[1].options.body)]));""")
        self.assertTrue(got[0])
        self.assertEqual(got[1]["worktree"], True)
        self.assertEqual(got[1]["branch"], "feat-wt-1")

        # 2. 后端：合法/非法分支名与 worktree 字段校验
        base = {"runtime": "claude", "workspace": "w1", "cwd": "/tmp", "name": "", "prompt": ""}
        self.assertTrue(mns._valid({**base, "worktree": True, "branch": "feat/demo-1"}))
        for bad in ({"worktree": "yes"}, {"worktree": True, "branch": "-evil"}, {"worktree": True, "branch": "a..b"},
                    {"worktree": True, "branch": "bad.lock"}, {"worktree": True, "branch": "a/"}):
            self.assertFalse(mns._valid({**base, **bad}), bad)

        # 3. 后端：真实临时 Git 仓建独立工作树并把 pane 起在工作树 cwd；非 Git 仓返 400
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            plain = Path(td) / "plain"
            repo.mkdir()
            plain.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
            (repo / "a.txt").write_text("hi")
            subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

            locs = [{"workspace": "w1", "cwd": os.path.realpath(str(repo)), "label": "w1", "is_git": True},
                    {"workspace": "w1", "cwd": os.path.realpath(str(plain)), "label": "w1", "is_git": False}]
            seen_cwd = []

            def fake_start(d, panes, fixed=None):
                seen_cwd.append(d["cwd"])
                return 201, json.dumps({"pane": "w1:p9", "message": "已启动", "url": "/s/w1%3Ap9"})

            with mock.patch.object(mns, "_inventory", return_value=(locs, [])), \
                    mock.patch.object(mns, "_start", side_effect=fake_start):
                code_bad, body_bad = mns.create({**base, "cwd": str(plain), "worktree": True})
                self.assertEqual(code_bad, 400)
                self.assertIn("不是 Git 仓库", body_bad)
                code_ok, body_ok = mns.create({**base, "cwd": str(repo), "worktree": True, "branch": "feat-wt-test"})
                self.assertEqual(code_ok, 201, body_ok)
                res = json.loads(body_ok)
                self.assertEqual(res["branch"], "feat-wt-test")
                self.assertTrue(os.path.isdir(res["worktree"]))
                self.assertEqual(seen_cwd[0], res["worktree"])
                self.assertIn(".worktrees/feat-wt-test", res["worktree"])

if __name__ == "__main__":
    unittest.main()
