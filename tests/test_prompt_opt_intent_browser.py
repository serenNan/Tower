"""语音输入法说完就按发送、再立刻切走：真浏览器里走一遍，必须发且只发一次；自己打字、粘贴、拼音打一半按回车不能误发。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_sessions  # noqa: E402,F401 先把核心加载起来
from tower_plugins.prompt_opt import hooks, web  # noqa: E402

STUB = r"""var P="w1:p1",f,t,note,hooks=[],mounts=[],atts=[],parkedAttachments=new Map(),pdMem={};window.LOG=[];
var $=function(i){return document.getElementById(i)};function dk(){return"draft:"+P}function pdKey(){return"pd:"+P}function scIdentity(){return"id:"+P}function scTopic(){return null}function pdPick(){return[]}function poll(){}
function core(){note=$("saymsg");f=$("say");t=$("txt");t.value=sessionStorage.getItem(dk())||"";
t.addEventListener("input",function(){t.value?sessionStorage.setItem(dk(),t.value):sessionStorage.removeItem(dk())});
t.addEventListener("keydown",function(e){if(e.key!=="Enter"||e.shiftKey||e.isComposing||e.keyCode===229)return;e.preventDefault();f.requestSubmit()});
f.addEventListener("submit",function(e){e.preventDefault();var v=t.value;if(!v.trim())return;LOG.push("core:"+P+":"+v);fetch("/s/"+P+"/send",{method:"POST",body:JSON.stringify({text:v})});t.value="";sessionStorage.removeItem(dk())})}
mounts.push(core);window.go=function(p){P=p;document.getElementById("main").innerHTML=HTML;mounts.forEach(function(x){x()})};
"""
SAID = "我讲完话以后立刻按发送然后马上切到别的会话去"
FORM = '<div id="saymsg"></div><div id="atts" hidden></div><form id="say" data-tok="t"><textarea id="txt" rows="2" cols="60"></textarea><button type="submit">发</button></form>'
DRIVER = r"""
import { resolveShell, loadPlaywright } from '__SHELL__';
import fs from 'node:fs';
const html = fs.readFileSync(process.argv[2], 'utf8'), b = await loadPlaywright().chromium.launch({ executablePath: resolveShell().shell }), out = [];
const S='我讲完话以后立刻按发送然后马上切到别的会话去';
const comp=c=>c.send('Input.imeSetComposition',{text:S,selectionStart:S.length,selectionEnd:S.length});
const say=async(c,x)=>{await c.send('Input.imeSetComposition',{text:x,selectionStart:x.length,selectionEnd:x.length});await c.send('Input.insertText',{text:x})};
const mac=(p,s,keyed)=>p.evaluate(([s,keyed])=>{const t=document.getElementById('txt'),k=(n,o)=>t.dispatchEvent(new CompositionEvent(n,{bubbles:true,data:o})),key=(key,code)=>t.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key,code,keyCode:229}));if(keyed)key('Process','KeyN');k('compositionstart','');t.value=s;t.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true,inputType:'insertFromComposition'}));k('compositionend',s);key('Enter','Enter')},[s,keyed]);
const esc=async(p,c,keyed)=>{await c.send('Input.insertText',{text:S});await p.click('button[type=submit]');await p.waitForTimeout(100);await p.focus('#txt');const k=(key,code)=>c.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key,code,windowsVirtualKeyCode:229});if(keyed)await k('Process','KeyN');await c.send('Input.imeSetComposition',{text:'还有',selectionStart:2,selectionEnd:2});await k('Escape','Escape');await c.send('Input.imeSetComposition',{text:'',selectionStart:0,selectionEnd:0})};
const C={
 '说完马上点发送':async(p,c)=>{await comp(c);await p.click('button[type=submit]')},
 '说完马上按回车':async(p,c)=>{await comp(c);await c.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:229});await c.send('Input.insertText',{text:S})},
 '先点发送字后到':async(p,c)=>{await p.click('button[type=submit]');await p.waitForTimeout(300);await p.focus('#txt');await c.send('Input.insertText',{text:S})},
 '点发送后输入法改字':async(p,c)=>{await c.send('Input.insertText',{text:S.slice(0,-2)});await p.click('button[type=submit]');await p.waitForTimeout(100);await p.focus('#txt');await c.send('Input.insertText',{text:'会话去了'})},
 '点发送后输入法重组':async(p,c)=>{await c.send('Input.insertText',{text:S});await p.click('button[type=submit]');await p.waitForTimeout(100);await p.focus('#txt');await c.send('Input.imeSetComposition',{text:'还有一句',selectionStart:4,selectionEnd:4});await c.send('Input.insertText',{text:'还有一句'})},
 'x拼音打一半回车':async(p,c)=>{const k=x=>c.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Process',code:x,windowsVirtualKeyCode:229});await k('KeyN');await c.send('Input.imeSetComposition',{text:'你好世界明天见ni',selectionStart:9,selectionEnd:9});await k('KeyI');await c.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:229});await c.send('Input.insertText',{text:'你好世界明天见你好吗'})},
 'x空框按发送后自己打字':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await p.keyboard.type('hello world again')},
 'x空框按发送后粘贴':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await p.evaluate(s=>{document.execCommand('insertText',false,s)},'');await p.evaluate(async s=>{const d=new DataTransfer();d.setData('text/plain',s);const t=document.getElementById('txt');t.value=s;t.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertFromPaste'}))},S)},
 'x排队后自己改字':async(p,c)=>{await c.send('Input.insertText',{text:S});await p.click('button[type=submit]');await p.waitForTimeout(100);await p.focus('#txt');await p.keyboard.type('ab')},
 '分两段到':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await c.send('Input.insertText',{text:S});await p.waitForTimeout(450);await c.send('Input.insertText',{text:'还有后半句不要漏'})},
 '关着润色分两段到':async(p,c)=>{await p.evaluate(()=>tnPromptOpt.toggleAuto(true));await p.click('button[type=submit]');await p.focus('#txt');await c.send('Input.insertText',{text:S});await p.waitForTimeout(300);await c.send('Input.insertText',{text:'还有后半句不要漏'})},
 '短句分两段组字':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await say(c,'可以');await p.waitForTimeout(300);await say(c,'但是先别部署等我看完')},
 'x等字时按Esc':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await c.send('Input.insertText',{text:S});await p.waitForTimeout(100);await p.keyboard.press('Escape')},
 'x等字时点提示':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await c.send('Input.insertText',{text:S});await p.evaluate(()=>document.getElementById('saymsg').click())},
 'x等字时点星标':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await c.send('Input.insertText',{text:S});await p.evaluate(()=>document.getElementById('poBtn').click())},
 'x等字时自己接着打':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await c.send('Input.insertText',{text:S});await p.waitForTimeout(100);await p.keyboard.type('ab')},
 'x Mac App 按键组字':async(p,c)=>{await mac(p,S,1)},
 'x安卓拼音回车':async(p,c)=>{await c.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Unidentified',code:'',windowsVirtualKeyCode:229});await comp(c);await c.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Enter',code:'',windowsVirtualKeyCode:229});await c.send('Input.insertText',{text:S})},
 '+连点两下再说下一句':async(p,c)=>{await c.send('Input.insertText',{text:'好的'});await p.click('button[type=submit]');await p.click('button[type=submit]');await p.focus('#txt');await c.send('Input.insertText',{text:S})},
 '润色慢-过了很久输入法才改字':async(p,c)=>{await c.send('Input.insertText',{text:S});await p.click('button[type=submit]');await p.waitForTimeout(2800);await p.focus('#txt');await c.send('Input.insertText',{text:'还有一句'})},
 'x润色慢-过了很久自己改字':async(p,c)=>{await c.send('Input.insertText',{text:S});await p.click('button[type=submit]');await p.waitForTimeout(2800);await p.focus('#txt');await p.keyboard.type('ab')},
 '按回车后很久才上屏':async(p,c)=>{await comp(c);await c.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:229});await p.waitForTimeout(3000);await c.send('Input.insertText',{text:S})},
 '排队后组字中切走':async(p,c)=>{await c.send('Input.insertText',{text:S});await p.click('button[type=submit]');await p.waitForTimeout(100);await p.focus('#txt');await c.send('Input.imeSetComposition',{text:'还有一句',selectionStart:4,selectionEnd:4});await p.evaluate(()=>go('w1:p2'))},
 'x排队后拼音打一半切走':async(p,c)=>{await c.send('Input.insertText',{text:S});await p.click('button[type=submit]');await p.waitForTimeout(100);await p.focus('#txt');await c.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Process',code:'KeyN',windowsVirtualKeyCode:229});await c.send('Input.imeSetComposition',{text:'ni',selectionStart:2,selectionEnd:2});await p.evaluate(()=>go('w1:p2'))},
 'x排队后组字时按Esc':async(p,c)=>{await esc(p,c,0)},
 'x排队后拼音打一半按Esc':async(p,c)=>{await esc(p,c,1)},
 '>排队后组字中整页离开':async(p,c)=>{await c.send('Input.insertText',{text:S});await p.click('button[type=submit]');await p.waitForTimeout(100);await p.focus('#txt');await c.send('Input.imeSetComposition',{text:'还有一句',selectionStart:4,selectionEnd:4});await p.evaluate(()=>window.dispatchEvent(new Event('pagehide')))},
 '>短句等字时整页离开':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await c.send('Input.insertText',{text:'可以'});await p.evaluate(()=>window.dispatchEvent(new Event('pagehide')))},
 '>等字时整页离开':async(p,c)=>{await p.click('button[type=submit]');await p.focus('#txt');await c.send('Input.insertText',{text:S});await p.waitForTimeout(100);await p.evaluate(()=>window.dispatchEvent(new Event('pagehide')))},
 'Mac App 先上屏后给回车':async(p,c)=>{await mac(p,S,0)},
 '润色中电脑端按回车IME残留229':async(p,c)=>{await c.send('Input.insertText',{text:S});await p.waitForTimeout(950);await p.evaluate(()=>{document.getElementById('txt').dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,cancelable:true,key:'Process',code:'Enter',keyCode:229}))})},
 '润色中电脑端按小键盘回车':async(p,c)=>{await c.send('Input.insertText',{text:S});await p.waitForTimeout(950);await p.evaluate(()=>{document.getElementById('txt').dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,cancelable:true,key:'Enter',code:'NumpadEnter',keyCode:13}))})},
 '关着润色非组字按回车IME残留229':async(p,c)=>{await p.evaluate(()=>tnPromptOpt.toggleAuto(true));await c.send('Input.insertText',{text:S});await p.waitForTimeout(200);await p.evaluate(()=>{document.getElementById('txt').dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,cancelable:true,key:'Process',code:'Enter',keyCode:229}))})},
 'x斜杠面板开着按回车IME残留229':async(p,c)=>{await p.evaluate(()=>{window.inOpen=()=>true});await c.send('Input.insertText',{text:'/co'});await p.waitForTimeout(200);await p.evaluate(()=>{document.getElementById('txt').dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,cancelable:true,key:'Process',code:'Enter',keyCode:229}))})},
};
const jobs=Object.entries(C).flatMap(([n,act])=>(/切走|离开|很久/.test(n)?[0]:[0,50,1000]).map(sw=>[n,act,sw]));
async function one([n,act,sw]){
  const p=await(await b.newContext()).newPage(),sent=[],errors=[],trace=[],runs=[],hands=[];p.setDefaultTimeout(5000);p.on('pageerror',e=>errors.push(e.message));
  await p.route('**/*',async r=>{const u=new URL(r.request().url()).pathname,json=o=>r.fulfill({contentType:'application/json',body:JSON.stringify(o)}).catch(()=>{});
    if(u==='/prompt-opt/run'){runs.push(r.request().postDataJSON().draft);await new Promise(x=>setTimeout(x,n.includes('润色慢')&&runs.length<2?4500:900));return json({ok:true,prompt:'润色好的：讲完就发'})}
    if(u==='/prompt-opt/handoff'){hands.push(r.request().postDataJSON());return json({ok:true})}
    if(u==='/prompt-opt/trace'){trace.push(r.request().postDataJSON());return json({ok:true})}
    if(u.endsWith('/send')){sent.push([decodeURIComponent(u),r.request().postDataJSON().text]);return r.fulfill({status:202,body:''})}
    return r.fulfill({contentType:'text/html',body:html})});
  await p.goto('http://tower.test/');await p.focus('#txt');const c=await p.context().newCDPSession(p);await act(p,c);
  if(sw){await p.waitForTimeout(sw);await p.evaluate(()=>go('w1:p2'))}await p.waitForTimeout(2300);
  out.push({n,sw,sent,hands,runs,errors,trace,draft:await p.evaluate(()=>sessionStorage.getItem('draft:w1:p1'))});await p.close();
}
await Promise.all([0,1,2,3,4,5].map(async()=>{let j;while(j=jobs.shift())await one(j)}));
await b.close(); console.log(JSON.stringify(out));
"""


class SayThenSend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        page = f"<!doctype html><meta charset=utf-8><style>{hooks.chat_css()}</style><div id=main></div><script>(function(){{var HTML={json.dumps(FORM)};{STUB}{hooks.chat_js()};go(P)}})()</script>"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "page.html").write_text(page, encoding="utf-8")
            (Path(tmp) / "drive.mjs").write_text(DRIVER.replace("__SHELL__", (ROOT / "tests/tools/playwright_shell.mjs").as_uri()), encoding="utf-8")
            done = subprocess.run(["node", str(Path(tmp) / "drive.mjs"), str(Path(tmp) / "page.html")], capture_output=True, text=True, timeout=100)
        if done.returncode:
            raise AssertionError(done.stderr[-2000:])
        cls.got = json.loads(done.stdout)

    def test_sends_exactly_once_or_never(self):
        self.assertEqual(len(self.got), 86)
        whole = {"分两段到": SAID + "还有后半句不要漏", "短句分两段组字": "可以但是先别部署等我看完", "说完马上按回车": SAID, "按回车后很久才上屏": SAID,
                 "润色慢-过了很久输入法才改字": SAID + "还有一句", "排队后组字中切走": SAID + "还有一句"}
        left = {">等字时整页离开": (SAID, False), ">排队后组字中整页离开": (SAID + "还有一句", False), ">短句等字时整页离开": ("可以", True)}
        for row in self.got:
            with self.subTest(case=row["n"], leave=row["sw"]):
                self.assertEqual(row["errors"], [])
                if row["n"].startswith("x"):
                    self.assertEqual(row["sent"], [])
                    self.assertTrue(row["draft"])  # 没发的字都还在
                    continue
                if row["n"].startswith(">"):  # 交给服务端润色投递，页面自己不再发
                    self.assertEqual((row["sent"], [(h["pane"], h["draft"], h["plain"]) for h in row["hands"]]), ([], [("w1:p1", *left[row["n"]])]))
                    continue
                if row["n"].startswith("+"):  # 连点的第二下不算「要发」，下一句留着
                    self.assertEqual(row["sent"], [["/s/w1:p1/send", "好的"]])
                    self.assertTrue(row["draft"])
                    continue
                if row["n"] in ("关着润色分两段到", "关着润色非组字按回车IME残留229"):
                    want = SAID + "还有后半句不要漏" if row["n"] == "关着润色分两段到" else SAID
                    self.assertEqual(row["sent"], [["/s/w1:p1/send", want]])
                else:
                    self.assertEqual(row["sent"], [["/s/w1:p1/send", "润色好的：讲完就发"]])
                    self.assertEqual(row["runs"][-1], whole.get(row["n"], row["runs"][-1]))  # 送去润色的是整句，不是前半截
                self.assertIsNone(row["draft"])

    def test_steps_are_recorded_without_words(self):
        steps = [t for row in self.got for t in row["trace"]]
        self.assertTrue({"want_enter", "fire_enter", "want_empty", "fire_change", "queued", "left_queued", "flush"} <= {t["ev"] for t in steps})
        for step in steps:
            self.assertEqual(set(step), {"ev", "pane", "n"})
            self.assertTrue(web.TRACE.fullmatch(step["ev"]), step)

    def test_trace_route_takes_only_known_steps(self):
        class Handler:
            def _json(self, _limit):
                return self.body

            def reply(self, code, _text, _kind):
                return code
        handler, logged = Handler(), []
        with mock.patch.object(web.llm, "_log", lambda *a: logged.append(a)):
            handler.body = {"ev": "queued", "pane": "w1:p1", "n": 12}
            self.assertEqual(web.post_trace(handler, "", None), 200)
            for bad in (None, [], {"ev": "别的", "pane": "w1:p1", "n": 1}, {"ev": "queued", "pane": "w1\nx", "n": 1}, {"ev": "queued", "pane": "w1:p1", "n": "1"}, {"ev": "queued\n", "pane": "w1:p1", "n": 1}):
                handler.body = bad
                self.assertEqual(web.post_trace(handler, "", None), 400)
        self.assertEqual(logged, [("page", "queued", "pane=w1:p1 len=12")])


if __name__ == "__main__":
    unittest.main()
