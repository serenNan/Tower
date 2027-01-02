import html
import json
import re
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms
from tower_app.features.web.chat import mirror_sessions_ui as ui


class ToolTurnTest(unittest.TestCase):
    def outcomes(self, tools):
        from tower_app.features.web.chat import mirror_tools_html
        markup = mirror_tools_html.group(tools, 'sample', False, False)
        match = re.search(r'data-outcomes="([^"]+)"', markup)
        self.assertIsNotNone(match)
        return json.loads(html.unescape(match[1]))

    def test_safe_reason_and_exact_retry(self):
        from tests.test_mirror_tools import run, use, res
        command = 'npm run preview'
        output = 'private text\nError: listen EADDRINUSE: address already in use :::3000\nsecret tail'
        tools, _ = run([use('a', 'Bash', command=command), res('a', output, True),
                        use('b', 'Bash', command=command, description='重试启动'), res('b'),
                        use('c', 'Bash', command='cat .env'), res('c', output, True),
                        use('d', 'Bash', command=command)])
        failed, retry, private = self.outcomes(tools)
        self.assertEqual(failed[1], '启动失败：端口 3000 已被占用')
        self.assertTrue(failed[0])
        self.assertEqual(retry, [failed[0], ''])
        self.assertEqual(private[1], '命令执行失败')

    def test_running_codex_is_not_recovery(self):
        from tower_app.features.web.chat.mirror_tools import _status
        prefix = 'Chunk ID: a123\nWall time: 0.034 seconds\n'
        for header, expected in [('Process running with session ID 123', 'run'),
                                 ('Process exited with code 0', 'ok'),
                                 ('Process exited with code 2', 'err')]:
            output = prefix + header + '\nOriginal token count: 3\nOutput:\nExit code: 9'
            self.assertEqual(_status({'output':output}, None, True), expected)

    def test_codex_workdir_and_full_input_distinguish_retries(self):
        from tests.test_mirror_tools import run
        events = []
        for index, (directory, suffix) in enumerate([('/a','1'),('/b','1'),('/a','2'),('/a','1')]):
            args = dict(cmd='echo ' + 'x' * 210 + suffix, workdir=directory)
            for payload in [dict(type='function_call', name='exec_command', arguments=json.dumps(args)),
                            dict(type='function_call_output', output='Process exited with code 1\nOutput:\nPermission denied')]:
                events.append(dict(type='response_item', payload=dict(payload, call_id=str(index))))
        tools, _ = run(events)
        outcomes = self.outcomes(tools)
        self.assertEqual(len({item[0] for item in outcomes}), 3)
        self.assertEqual(outcomes[0], outcomes[-1])
        self.assertTrue(outcomes[0][1])

    @unittest.skipUnless(shutil.which('node'), '需要 Node')
    def test_retry_only_clears_matching_failures(self):
        self.run_script(r'''
const failed=['one','连接超时'], other=['two','权限不足'], why=list=>toolFailure(list).reason;
assert.equal(why([failed,['two','']]),'连接超时');
assert.equal(why([failed,other,['two','']]),'连接超时');
assert.equal(why([failed,['one','']]),'');
assert.equal(why([['one',''],failed]),'连接超时');
assert.equal(why([['','后台命令失败'],['','']]),'后台命令失败');
assert.match(why([failed,other]),/权限不足.*2/);
assert.deepEqual([toolFailure([failed,other]).count,toolFailure([failed,['one','']]).count,toolFailure([]).count],[2,0,0]);
assert.deepEqual([toolFailure([['one',''],failed]).last,toolFailure([failed,['two','']]).last,toolFailure([]).last],[true,false,false]);
''')

    def test_page_wiring(self):
        self.assertIn('turns();foldToolTurns(root);', ui.JS)
        self.assertIn('.tool-summary', ui.CSS)

    def run_script(self, body):
        from tower_app.features.web.chat.mirror_tool_turn import JS
        script = 'const hooks=[];' + JS + "\nconst assert = require('node:assert/strict');\n" + body
        result = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which('node'), '需要 Node')
    def test_grouping(self):
        self.run_script(r'''
function row(kind, phase='') {
    return {kind, classList:{contains:name=>kind===name},
            querySelector:selector=>selector==='.phase' && phase ? {textContent:phase} : null};
}
const first=row('tg'), second=row('tg','进行中'), last=row('tg'), background=row('bg');
const groups=toolTurns([first,row('ai'),row('peer'),row('tg','待确认'),second,
                        row('done'),background,row('me'),last,row('ai')]);
assert.deepEqual(groups,[[first,second],[background],[last]]);
assert.deepEqual(toolTurns([row('ai'),row('me'),row('tg','待确认')]),[]);
''')

    @unittest.skipUnless(shutil.which('node'), '需要 Node')
    def test_live_turn_keeps_one_button_and_open_state(self):
        self.run_script(r'''
const state={}, tget=()=>state, tkey=key=>key, tset=(key,value)=>state[key]=value;
const sync=()=>{}, c={scrollTop:0,children:[]};
function classes(...initial){
  const active=new Set(initial);
  return {contains:name=>active.has(name),toggle:(name,on)=>on?active.add(name):active.delete(name)}
}
const document={createElement:()=>({classList:classes(),focus(){},setAttribute(key,value){this[key]=value},
  getBoundingClientRect:()=>({top:0}),remove(){this.host.button=null}})};
function tool(id,status){
  return {dataset:{id},status,classList:classes('tg'),prepend(button){button.host=this;this.button=button},
    querySelector(selector){
      if(selector==='.tool-summary')return this.button;
      if(selector==='.grp.err')return this.status==='失败';
      if(selector==='.phase')return {textContent:this.status};
    }}
}
const first=tool('one','进行中'), second=tool('two','失败'), waiting=tool('three','待确认');
c.children.push(first);foldToolTurns(c);assert.match(first.button.textContent,/进行中/);
first.status='';c.children.push(second,waiting);foldToolTurns(c);
assert.equal(first.button,null);assert(first.classList.contains('tool-hidden'));
assert.equal(second.button.textContent,'执行过程 · 2 组操作 · 1 组失败');
assert(!waiting.classList.contains('tool-hidden'));assert(!waiting.button);
second.button.onclick();foldToolTurns(c);assert.equal(first.button['aria-expanded'],'true');
assert(!second.button);assert(!second.classList.contains('tool-closed'));
first.button.onclick();assert.equal(second.button['aria-expanded'],'false');
// 展开着往上补出这一轮更早的步骤：保持展开；之后还能收起
second.button.onclick();const earlier=tool('zero','');c.children.unshift(earlier);foldToolTurns(c);
assert.equal(earlier.button['aria-expanded'],'true');assert(!first.classList.contains('tool-hidden'));
earlier.button.onclick();foldToolTurns(c);assert.equal(second.button['aria-expanded'],'false');
''')

    @unittest.skipUnless(shutil.which('node'), '需要 Node')
    def test_red_only_when_the_turn_stopped_on_a_failure(self):
        self.run_script(r'''
function classes(...initial){
  const active=new Set(initial);
  return {contains:name=>active.has(name),toggle:(name,on)=>on?active.add(name):active.delete(name)}
}
const node=()=>({textContent:'',replaceChildren(...parts){this.textContent=parts.map(x=>x.textContent??x).join('')}});
const document={createElement:()=>Object.assign(node(),{classList:classes(),setAttribute(){}})};
const FAIL='命令执行失败';
function tool(outcomes){
  return {classList:classes('tg'),prepend(button){this.button=button},querySelector(selector){
    if(selector==='.tool-summary')return this.button;
    if(selector==='.grp')return {dataset:{outcomes:JSON.stringify(outcomes)}}}}
}
let page={};
function title(steps,...after){
  const rows=steps.map(step=>tool([step])),line=[...rows,...after.map(kind=>({classList:classes(...kind.split(' '))}))];
  line.forEach((row,index)=>{row.nextElementSibling=line[index+1];row.parentNode=page});
  const button=paintToolTurn(rows,false,'turn');
  return [button.textContent,button.classList.contains('has-error')]
}
const ok=['a',''], bad=['b',FAIL], worse=['c',FAIL];
assert.deepEqual(title([ok,bad,ok],'ai','done'),['执行过程 · 3 组操作 · 1 步没成',false]);
assert.deepEqual(title([bad,worse,ok],'ai','done'),['执行过程 · 3 组操作 · 2 步没成',false]);
assert.deepEqual(title([bad,['b','']],'ai','done'),['执行过程 · 2 组操作',false]);
assert.deepEqual(title([ok,bad]),['执行过程 · 2 组操作 · 1 步没成',false]);
assert.deepEqual(title([ok,bad],'ai'),['执行过程 · 2 组操作 · 1 步没成',false]);
assert.deepEqual(title([ok,bad],'ai','done'),[FAIL+' 2 组操作',true]);
const red=[FAIL+' 2 组操作',true], gray=['执行过程 · 2 组操作 · 1 步没成',false];
assert.deepEqual(title([ok,bad],'ai','done','me'),red);
for(const said of [[],['ai']])                                                // 做到一半插话，插话前说没说过话都一样：还没收工
  assert.deepEqual(title([ok,bad],...said,'me','tg','ai','done'),gray);
assert.deepEqual(title([ok,bad],'me pend'),gray);
page={toolIdle:true};
assert.deepEqual(title([ok,bad],'ai','me'),gray);
assert.deepEqual(title([ok,bad],'ai'),red);                                   // 没有完成行的会话：答完停下就算收工
assert.deepEqual(title([ok,bad]),gray);
assert.deepEqual(title([ok,bad],'ai img'),gray);
''')

    @unittest.skipUnless(shutil.which('node'), '需要 Node')
    def test_repaints_only_when_the_session_stops_or_starts(self):
        self.run_script(r'''
let c={children:[]},painted=0;foldToolTurns=()=>painted++;
const tell=data=>hooks.forEach(hook=>hook(data));
tell({status:'在跑'});tell({});tell({status:'等确认'});assert.equal(painted,0);  // 等批准也是还没做完
tell({status:'空闲'});tell({status:'待你指示'});tell({});assert.deepEqual([painted,c.toolIdle],[1,true]);
tell({status:'在跑'});assert.deepEqual([painted,c.toolIdle],[2,false]);
c=null;tell({status:'空闲'});assert.equal(painted,2);
''')

    @unittest.skipUnless(shutil.which('node'), '需要 Node')
    def test_fill_only_short_current_chat_and_bound_requests(self):
        self.run_script(r'''
let c={clientHeight:600,scrollHeight:600},loading=false,moreOld=true,calls=0;
const pending=[],requestAnimationFrame=callback=>pending.push(callback),older=()=>calls++;
const root=c;
function run(){fillToolHistory(root);while(pending.length)pending.shift()()}
fillToolHistory(root);c={};run();assert.equal(calls,0);
c=root;c.scrollHeight=900;run();assert.equal(calls,0);
c.scrollHeight=600;loading=true;run();loading=false;moreOld=false;run();assert.equal(calls,0);
moreOld=true;run();assert.equal(calls,1);
for(let index=0;index<10;index++)run();assert.equal(calls,5);
''')
