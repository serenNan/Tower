"""原生浏览器桥：用 Node 执行 UA 分流、会话切换与外链点击，不接触真实会话。"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_keys as keys
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_plugins.browser.mirror_ui_browser as browser


@unittest.skipUnless(shutil.which("node"), "没装 node")
class BrowserTest(unittest.TestCase):
    def run_js(self, app=True, actions=""):
        setup = r'''
Object.defineProperty(globalThis,"navigator",{value:{userAgent:UA},configurable:true});var P="w1:p7",mounts=[],hooks=[],sidelist=null,sent=[],listeners={},buttons=[];
var window=globalThis,location=new URL("http://localhost:8792/s/w1:p7");
var webkit={messageHandlers:{tower:{postMessage:m=>sent.push(m)}}};
var head={appendChild:b=>{buttons.push(b);return b}},acts={appendChild:b=>buttons.push(b),querySelector:()=>buttons[0]};
var document={createElement:()=>({setAttribute:function(k,v){this[k]=v}}),
 getElementById:i=>i==="sidelist"?sidelist:null,
 querySelector:s=>s===".main .head"?head:s===".head .acts"?acts:null,
 addEventListener:(k,f)=>listeners[k]=f};
function click(href,chat=true){var ev={prevented:false,stopped:false,
 target:{closest:s=>chat?{href:href}:null},
 preventDefault:function(){this.prevented=true},stopImmediatePropagation:function(){this.stopped=true}};
 if(listeners.click)listeners.click(ev);return ev.prevented}
'''
        source = setup.replace("UA", json.dumps("Mozilla TowerApp/1.0" if app else "Mozilla iPad Safari"))
        source += browser.JS + '\nmounts.forEach(f=>f());\n' + actions
        source += '\nconsole.log(JSON.stringify({buttons:buttons,sent:sent,handled:typeof tnBrowser!=="undefined"}));'
        result = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_button_and_bridge_only_in_app(self):
        app = self.run_js(actions='buttons[0].onclick();')
        self.assertEqual(len(app["buttons"]), 1)
        self.assertEqual(app["buttons"][0]["title"], "浏览器（⌘⇧B）")
        self.assertIn("<svg", app["buttons"][0]["innerHTML"])
        self.assertIn("<circle", app["buttons"][0]["innerHTML"])
        self.assertNotIn("<rect", app["buttons"][0]["innerHTML"])
        self.assertEqual(app["sent"], [dict(type="browser", op="toggle", pane="w1:p7")])
        web = self.run_js(app=False, actions='if(click("https://example.com"))throw Error("intercepted");')
        self.assertEqual(web, dict(buttons=[], sent=[], handled=False))

    def test_lite_uses_its_own_bridge(self):
        lite = ('globalThis.window=globalThis;Object.defineProperty(navigator,"userAgent",{value:"Mozilla TowerLite/0.1"});'
                'webkit.messageHandlers={towerBrowser:{postMessage:m=>sent.push(m)}};')
        with mock.patch.object(browser, "JS", lite + browser.JS):
            data = self.run_js(actions='buttons[0].onclick();click("https://example.com/path");')
        self.assertEqual([m["op"] for m in data["sent"]], ["toggle", "open"])
        # 会话浮窗里没有这个口，不放按钮
        with mock.patch.object(browser, "JS", lite.replace("towerBrowser", "other") + browser.JS):
            self.assertEqual(self.run_js(actions=""), dict(buttons=[], sent=[], handled=False))

    def test_external_message_links_and_session_switch(self):
        actions = '''
if(!click("https://example.com/path"))throw Error("external not handled");
for(var href of ["http://localhost:8792/s/w1:p8","http://localhost:8792/docs","towermirror://open?path=/s","mailto:a@b.c"])
 if(click(href))throw Error("internal/scheme intercepted");
if(click("https://example.org",false))throw Error("outside chat intercepted");
P="w1:p8";mounts.forEach(f=>f());tnBrowser();
'''
        data = self.run_js(actions=actions)
        self.assertEqual(len(data["buttons"]), 1)
        self.assertEqual(data["sent"], [dict(type="browser", op="open", pane="w1:p7", url="https://example.com/path"),
                                        dict(type="browser", op="toggle", pane="w1:p8")])

    def test_iframe_delegates_external_link_to_top_or_falls_through(self):
        # 会话开在右侧格子的 iframe 里（self !== top）：原生只收主帧 messageHandler，不能在子帧里吞掉点击。
        # 顶层有 tnBrowserOpen则转发给顶层；顶层没有则放行给原生 <a>。
        actions = '''
globalThis.self = window;
var topOpened = [];
globalThis.top = { tnBrowserOpen: u => { topOpened.push(u); return true; } };
if (!click("https://example.com/preview.html")) throw Error("should delegate to top");
if (sent.length !== 0) throw Error("must not postMessage from subframe");
if (topOpened[0] !== "https://example.com/preview.html") throw Error("top not called");
globalThis.top = {};
if (click("https://example.com/preview.html")) throw Error("must not swallow click when top has no bridge");
if (sent.length !== 0) throw Error("still must not postMessage from subframe");
globalThis.top = { get tnBrowserOpen() { throw new Error("SecurityError"); } };
if (click("https://example.com/preview.html")) throw Error("must not swallow click on cross-origin error");
'''
        data = self.run_js(actions=actions)
        self.assertEqual(data["sent"], [])

    # 侧栏 DOM 不全（折叠子会话无行），只认服务端给的 panes：首屏 #sidelist[data-panes] 与轮询 d.panes。
    SIDE = '''var attr=null;sidelist={getAttribute:()=>attr,setAttribute:(k,v)=>{attr=v}};'''

    def test_live_session_list_is_reported_once_and_only_in_app(self):
        actions = self.SIDE + '''
attr='["b","a","a"]';mounts.forEach(f=>f());mounts.forEach(f=>f());     // 首屏：去重、排序、内容不变不重发
hooks.forEach(h=>h({side:"<x>"}));hooks.forEach(h=>h({panes:"a"}));      // 旧服务端(无 panes)/非数组不发
hooks.forEach(h=>h({panes:["a","b"]}));                                  // 轮询同内容不重发
hooks.forEach(h=>h({panes:["a","b","c"]}));                              // 列表变了才再发
hooks.forEach(h=>h({panes:[]}));                                         // 空列表视为可疑，不发
mounts.forEach(f=>f());                                                  // 挂载读到的是轮询刷新过的最新列表，不会回头报过期首屏
'''
        sent = [m for m in self.run_js(actions=actions)["sent"] if m["op"] == "panes"]
        self.assertEqual(sent, [dict(type="browser", op="panes", panes=["a", "b"]),
                                dict(type="browser", op="panes", panes=["a", "b", "c"])])
        web = self.run_js(app=False, actions=self.SIDE + "attr='[\"a\"]';hooks.forEach(h=>h({panes:[\"a\"]}));")
        self.assertEqual(web, dict(buttons=[], sent=[], handled=False))

    def test_mount_without_server_panes_sends_nothing(self):
        data = self.run_js(actions=self.SIDE + "mounts.forEach(f=>f());attr='oops';mounts.forEach(f=>f());")
        self.assertEqual([m for m in data["sent"] if m["op"] == "panes"], [])

    def test_session_menu_includes_folded_children_and_clicks_them(self):
        script = r"""
Object.defineProperty(globalThis,"navigator",{value:{userAgent:"Mozilla TowerApp/1.0"},configurable:true});
var P="w1:p1",mounts=[],hooks=[],sent=[],clicked=[],listeners={};
var window=globalThis,location=new URL("http://localhost:8792/s/w1:p1");
var webkit={messageHandlers:{tower:{postMessage:m=>sent.push(m)}}};
function cls(){const s=new Set();return{add:c=>s.add(c),remove:(...a)=>a.forEach(x=>s.delete(x)),contains:c=>s.has(c),toggle:(c,on)=>on===undefined?(s.has(c)?s.delete(c):s.add(c)):(on?s.add(c):s.delete(c))}}
function el(tag){const e={tagName:String(tag).toUpperCase(),children:[],attrs:{},classList:cls(),dataset:{},listeners:{},style:{},hidden:false,
 setAttribute(k,v){this.attrs[k]=v},getAttribute(k){return this.attrs[k]===undefined?null:this.attrs[k]},removeAttribute(k){delete this.attrs[k]},
 addEventListener(k,f){(this.listeners[k]??=[]).push(f)},prepend(c){this.children.unshift(c)},after(){},
 getBoundingClientRect:()=>({left:10,bottom:20}),focus(){},
 click(){clicked.push(this.dataset.pid||this.dataset.sub);if(this.onclick)this.onclick()},
 getPopover:()=>{},hidePopover(){},setPointerCapture(){},releasePointerCapture(){},hasPointerCapture:()=>false};
 Object.defineProperty(e,"textContent",{get(){return this._t||""},set(v){this._t=v}});
 e.appendChild=function(c){e.children.push(c);return c};
 e.replaceChildren=function(){e.children=[]};
 e.querySelector=s=>s===".nm"?e._nm:null;
 e.querySelectorAll=s=>{
  if(s.indexOf("a[data-pid]")>=0)return [rowA,rowB];
  if(s.indexOf("subw[data-sub]")>=0)return [sub];
  return []};
 return e}
var rowA=el("a"),rowB=el("a"),sub=el("span");
rowA.dataset.pid="w1:p2N4";rowA._nm={textContent:"#1 审核"};rowA.onclick=()=>clicked.push("click:w1:p2N4");
rowB.dataset.pid="w1:p2";rowB._nm={textContent:"#2 审核"};rowB.onclick=()=>clicked.push("click:w1:p2");
sub.dataset.sub="w3J:p7X";sub.attrs["data-sub-name"]="#1 审核";sub.dataset.pid=undefined;
sub.onclick=()=>clicked.push("click-sub:w3J:p7X");
var side=el("aside"),header=el("header"),wrap=el("div");wrap.children.push(side);wrap.querySelector=()=>null;side.parentElement=wrap;
var document={documentElement:el("html"),body:el("body"),createElement:el,
 querySelector:s=>s===".wrap>.side"?side:s===".main .head"?header:s===".head .acts"?null:null,
 getElementById:()=>null,addEventListener:(k,f)=>listeners[k]=f};
var localStorage={getItem:()=>null,setItem(){},removeItem(){}};
var matchMedia=()=>({matches:false}),innerWidth=1000,innerHeight=700;
""" + browser.JS + """
mounts.forEach(f=>f());
var button=side.parentElement&&null;
// 找到 mounted 菜单：从 header 里取按钮，从 body 里取 menu
var btn=header.children.filter(c=>c.className==="browser-session-button")[0];
var menu=document.body.children.filter(c=>c.className==="browser-session-menu")[0];
if(!btn||!menu){console.log(JSON.stringify({error:"no menu"}));process.exit(0)}
menu.listeners.beforetoggle.forEach(f=>f({newState:"open"}));
var texts=menu.children.map(c=>c.textContent);
var childItem=menu.children.filter(c=>c.textContent==="#1 审核 · p7X")[0];
// 侧栏轮询后整批换掉 .subw 节点：菜单项不能拿着旧闭包里的旧节点点
var fresh=el("span");fresh.dataset.sub="w3J:p7X";fresh.attrs["data-sub-name"]="#1 审核";
fresh.onclick=()=>clicked.push("click-fresh:w3J:p7X");
side.querySelectorAll=s=>s.indexOf("subw[data-sub]")>=0?[fresh]:s.indexOf("a[data-pid]")>=0?[rowA,rowB]:[];
if(childItem)childItem.onclick();
console.log(JSON.stringify({texts:texts,clicked:clicked}));
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        got = json.loads(result.stdout)
        self.assertIn("#1 审核 · p2N4", got["texts"])       # 同名才带 pane 短号
        self.assertIn("#1 审核 · p7X", got["texts"])
        self.assertIn("#2 审核", got["texts"])               # 编号已在标题里，不重复拼，也不退化为 pane 短号
        self.assertIn("click-fresh:w3J:p7X", got["clicked"])  # 节点被替换后按 data-sub 查当前节点点击


class ServerPanesTest(unittest.TestCase):
    """服务端给的 panes：首屏 SSR 与轮询同一份 groups 展平，含折叠子会话，不另跑 herdr。"""

    def test_page_embeds_panes_from_the_same_groups(self):
        import json as j
        import tower_app.features.web.chat.mirror_sessions as sess
        groups = [("s", [dict(id="a", name="#J", status="空闲", line="idle", line_label="空闲"),
                         dict(id="c", name="#J DS", status="空闲", owner="a", nested=True, parent_depth=1)])]
        for embed, expect in ((False, ["a", "c"]), (True, None)):
            with mock.patch.object(sess, "sessions", return_value=groups), mock.patch.object(sess, "_enrich"), \
                    mock.patch.object(sess.mc, "warm"), mock.patch.object(sess, "_chat", return_value=""), \
                    mock.patch.object(sess.mirror_pins, "load", return_value=[]), \
                    mock.patch.object(sess.mirror_settings, "inject", side_effect=lambda h: h):
                html_ = sess.page("a", "tok", embed=embed)
            m = re.search(r"<div id=\"sidelist\"(?: data-panes='([^']*)')?>", html_)
            self.assertIsNotNone(m)
            got = j.loads(__import__("html").unescape(m.group(1))) if m.group(1) else None
            self.assertEqual(got, expect, embed)

    def test_wiring_and_shortcut(self):
        self.assertIn(browser.JS, ui.page_js())
        self.assertIn(("browser", "⌘ ⇧ B", "会话页：开关右侧浏览器", True), keys.KEYS)
        self.assertIn('else if(id==="browser")', keys.JS)


class MacBrowserColumnsTest(unittest.TestCase):
    def test_folded_skip_rest_clears_toolbar(self):
        from tests.test_mirror_model_line_layout import fixture
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        from tower_plugins.pomodoro import mirror_ui_pomodoro as pomo

        markup = fixture().replace('</style>', pomo.CSS + '</style>', 1).replace('</header>', pomo.HTML + '</header>')
        result = PerfDockLayoutTest.run_browser(self, """
await page.evaluate(()=>{
 const mask=document.querySelector('#tnPomoMask');mask.hidden=false;mask.dataset.awake='1';
 document.querySelector('.head').insertAdjacentHTML('beforeend','<button class="pill">工具</button>');
});
const root=page.locator('html'),skip=page.locator('#tnPomoMask [data-pomo-act=skip]');
const initial=await skip.boundingBox();
const above=[];
for(const [width,manual] of [[380,false],[720,true]]) {
 await page.setViewportSize({width,height:750});
 await root.evaluate((el,fold)=>{el.classList.add('mac-browser-open');el.classList.toggle('browser-side-folded',fold)},manual);
 const bounds=await skip.boundingBox(),header=await page.locator('.head').boundingBox();
 above.push(bounds.y>=0&&bounds.y+bounds.height<=header.y);
 await skip.click({timeout:1200});
 await page.locator('.head .pill').first().click({timeout:1200});
}
await root.evaluate(el=>el.classList.remove('browser-side-folded'));
return [above,(await skip.boundingBox()).y===initial.y];
""", {'width': 380, 'height': 750}, markup)
        self.assertEqual(result, [[True, True], True])

    def test_closed_picker_allows_chat_escape_shortcuts(self):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        from tower_app.features.web.chat.mirror_ui_rewind import REW_JS

        fixture = """<!doctype html><meta charset="utf-8"><body><div class="wrap"><aside class="side">
            <div id="sidelist"></div></aside><main class="main"><header class="head"></header>
            <article tabindex="0">会话正文</article></main></div><script>
            Object.defineProperty(navigator,'userAgent',{value:'TowerApp/1.0'});
            var mounts=[],hooks=[],P='test',inC=null,inOpen=()=>false,f={dataset:{}},t={},LAST={status:'在跑'};
            """ + browser.JS + ";mounts.forEach(f=>f());" + REW_JS + """
            var calls=[];rwInterrupt=()=>calls.push('stop');rwAfterStop=()=>calls.push('rewind');
            </script>"""
        result = PerfDockLayoutTest.run_browser(self, """
const chat=page.locator('article'),toggle=page.getByRole('button',{name:'切换会话'});
await chat.focus();await page.keyboard.press('Escape');await page.keyboard.press('Escape');
const first=await page.evaluate(()=>calls.splice(0));
await toggle.click({timeout:1500});await page.keyboard.press('Escape');
const during=await page.evaluate(()=>calls.splice(0));
await chat.focus();await page.keyboard.press('Escape');await page.keyboard.press('Escape');
return [first,during,await page.evaluate(()=>calls)];
""", fixture=fixture)
        self.assertEqual(result, [['stop','rewind'], [], ['stop','rewind']])

    def test_float_shows_chat_at_every_width_and_restores_sidebar(self):
        from tests.test_mirror_model_line_layout import fixture
        from tests.test_mirror_nav_perf import PerfDockLayoutTest

        markup = fixture().replace('</header>', '<button id="sw">切换会话</button></header>').replace(
            '</body>', '<nav class="tn">导航</nav></body>')
        result = PerfDockLayoutTest.run_browser(self, """
await page.evaluate(()=>{
 const root=document.documentElement; root.classList.add('mac-browser-open');
 root.style.setProperty('--browser-side-width','175px');
 window.originalSidebarWidth=document.querySelector('.side').getBoundingClientRect().width;
 root.classList.add('browser-side-folded','mac-session-float');
 document.querySelector('.head').insertAdjacentHTML('afterbegin','<button class="browser-session-button">会话列表</button><div class="acts"><button id="test-action">操作</button></div>');
 document.querySelector('.side').insertAdjacentHTML('afterend','<div class="browser-side-grip"></div><div class="left-resize"></div>');
});
for(const width of [1000,700,400]){
 await page.setViewportSize({width,height:720});
 for(const selector of ['.side','.tn','.browser-side-grip','.browser-session-button','.left-resize'])
   if(await page.locator(selector).first().isVisible())throw Error(selector+' visible at '+width);
 const title=await page.locator('.head .hl .nm').boundingBox();
 if(!title||title.y<0||title.width<=0||title.height<=0)throw Error('浮窗标题不可见');
 await page.locator('#test-action').click({timeout:1500});
 const bounds=await page.locator('.main').boundingBox();
 if(!bounds || bounds.x>2 || bounds.width<width-4)throw Error('chat width at '+width);
}
await page.setViewportSize({width:1000,height:720});
await page.evaluate(()=>document.documentElement.classList.remove('mac-session-float'));
if(await page.locator('.side').isVisible())throw Error('主窗折叠状态丢失');
await page.evaluate(()=>document.documentElement.classList.remove('browser-side-folded'));
const restored=await page.locator('.side').boundingBox();
return restored?.width===await page.evaluate(()=>window.originalSidebarWidth) && await page.locator('.tn').isVisible();
""", {'width': 1000, 'height': 720}, markup)
        self.assertTrue(result)

    def test_float_centers_chat_and_keeps_history_navigation_without_sidebar_fog(self):
        from tests.test_mirror_model_line_layout import fixture
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        from tower_app.features.web.home.mirror_ui_jump import JUMP_JS

        boot = """<script>(function(){
const c=document.getElementById('chat'), mounts=[], hooks=[];
function railSide(){return {left:parseFloat(getComputedStyle(c).paddingLeft)}}
function turns(){}
""" + JUMP_JS + "\nmounts.forEach(fn=>fn());})();</script>"
        markup = fixture().replace('<div class="b ai">', '<div class="b me"><div class="in">第一问</div></div>'
                                   '<div class="b me"><div class="in">第二问</div></div><div class="b ai">')
        markup = markup.replace('</body>', boot + '</body>')
        result = PerfDockLayoutTest.run_browser(self, """
const fog=()=>page.locator('.wrap').evaluate(el=>getComputedStyle(el).backgroundImage);
const before=await fog();
await page.evaluate(()=>document.documentElement.classList.add('mac-browser-open','mac-session-float'));
const cols=await page.evaluate(()=>['.chat .me','.say'].map(selector=>{
 const r=document.querySelector(selector).getBoundingClientRect();
 return [Math.round(r.width),Math.round(r.left+r.right-innerWidth)];
}));
const clear=await fog()==='none';
const tick=page.locator('.qrb button').nth(1);
await tick.waitFor({state:'visible',timeout:1500});
const box=await tick.boundingBox();
await page.mouse.click(box.x+3,box.y+box.height/2);
const jumped=await page.locator('.me.qhi').innerText();
await page.evaluate(()=>document.documentElement.classList.remove('mac-session-float'));
return [cols,clear,jumped,before!=='none' && await fog()===before];
""", {'width': 1600, 'height': 800}, markup)
        self.assertEqual(result, [[[760, 0], [760, 0]], True, '第二问', True])

    def test_drag_session_edge_and_restore_git(self):
        from tests.test_mirror_model_line_layout import fixture
        from tests.test_mirror_nav_perf import PerfDockLayoutTest

        boot = ("<script>Object.defineProperty(navigator,'userAgent',{value:'TowerApp/1.0'});"
                "var P='test';" + browser.JS + ";mounts.forEach(f=>f())</script>")
        result = PerfDockLayoutTest.run_browser(self, """
await page.evaluate(()=>{
    document.documentElement.classList.add('mac-browser-open');
    document.body.classList.add('nofl');
    document.querySelector('.main').classList.add('railon');
    document.querySelector('#rail').hidden=false;
});
const side=page.locator('.wrap>.side'),grip=page.locator('.browser-side-grip');
const before=await side.boundingBox(),handle=await grip.boundingBox();
const hit=await side.evaluate(el=>el.contains(document.elementFromPoint(30,el.getBoundingClientRect().top+25)));
await page.mouse.move(handle.x+3,handle.y+30);await page.mouse.down();
await page.mouse.move(handle.x-37,handle.y+30);await page.mouse.up();
const after=await side.boundingBox();
const resized=await grip.boundingBox();
await page.mouse.move(resized.x+3,resized.y+30);await page.mouse.down();
await page.mouse.move(20,resized.y+30);await page.mouse.up();
const toggle=page.getByRole('button',{name:'切换会话'});
const folded=await toggle.isVisible() && !(await side.isVisible());
await page.locator('#sidelist a').first().evaluate(a=>{a.dataset.pid='w1:p2';
 a.onclick=e=>{e.preventDefault();window.picked=a.dataset.pid}});
await toggle.click({timeout:1500});
await page.getByRole('button',{name:'#1 测试会话'}).click();
if(await side.isVisible() || await page.evaluate(()=>window.picked)!=='w1:p2')throw Error('选会话时侧栏应保持收起');
await toggle.click();await page.getByRole('button',{name:'展开侧栏'}).click();
const expanded=await side.boundingBox();
await page.setViewportSize({width:1300,height:780});
await page.setViewportSize({width:500,height:780});
if(!await toggle.isVisible()||await side.isVisible())throw Error('浏览器变宽时缺少切换入口');
await page.evaluate(()=>window.picked=null);
await toggle.click({timeout:1500});
await page.getByRole('button',{name:'#1 测试会话'}).click();
if(await page.evaluate(()=>window.picked)!=='w1:p2')throw Error('自动折叠后未切换会话');
const title=page.locator('.head .hl .nm'),box=await title.boundingBox();
if(!box||box.y<0||box.width<=0||await title.innerText()!=='#1 测试会话')throw Error('当前会话标题不可见');
await page.setViewportSize({width:1300,height:780});
const gitHidden=!(await page.locator('#rail').isVisible());
await page.evaluate(()=>document.documentElement.classList.remove('mac-browser-open'));
return [hit,folded,expanded.width===after.width,before.width-after.width,gitHidden,await page.locator('#rail').isVisible(),
        await side.isVisible(),await grip.isVisible()];
""", {'width': 680, 'height': 780}, fixture().replace('</header>', '<button id="sw" class="sw">会话</button></header>')
            .replace('</body>', boot + '</body>'))
        self.assertEqual(result, [True, True, True, 40, True, True, False, False])


class CompactSidebarTest(unittest.TestCase):
    def test_hover_progress_and_right_click_pin(self):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        from tower_app.features.web.home import mirror_ui_linetag, mirror_ui_pin
        from tower_plugins.forecast import observer_ui
        markup = (f'<meta charset="utf-8"><style>{ui.page_css()}</style><body><div class="side"><div id="sidelist">'
                  '<div class="pr"><a data-pid="one" data-id="task"><span class="dot" data-k="codex" title="原提示" aria-label="在跑" style="background:var(--run)"></span>'
                  '<span class="tx"><span class="nm">开发</span><span class="row-bottom">进行中</span></span></a>'
                  '<button class="pin" data-pin="one" data-on="1">置顶</button></div>'
                  '<div class="pr pinned"><a data-pid="two">验证</a>'
                  '<button class="pin" data-pin="two" data-on="0">取消置顶</button></div></div></div>'
                  '<script>var sl=document.getElementById("sidelist"),fresh=sl.innerHTML;window.fetch=async()=>new Response(JSON.stringify('
                  '[{id:"one",anchor:"one",turn:"old",percent:85,state:"推进中",eta:"1–3分钟"},{id:"two",anchor:"two",percent:null,state:"推进中",assessment:"评估中"},'
                  '{anchor:"wait",percent:100,state:"等你点选"},{anchor:"done",percent:null,state:"本轮已停"}]));'
                  + mirror_ui_pin.PIN_JS + mirror_ui_linetag.LT_JS + '</script>' + observer_ui.HTML
                  + '<div id="main" class="main"><form id="say" class="say" data-observer="one">'
                  '<textarea>草稿</textarea><span class="ctxr"></span><button type="submit">发送</button></form></div>')
        result = PerfDockLayoutTest.run_browser(self, '''
const first=page.locator('[data-pid=one]');await first.hover();
const hover=[await page.locator('.pr .pin:visible').count(),await page.locator('#sidelist .obs-ring').count(),await first.locator(':scope > .dot[data-obs-fill]').count()];
hover.push(await first.evaluate(async link=>{
  const row=link.parentElement,side=row.parentElement;
  const layout=()=>JSON.stringify(['a','.dot','.nm','.pin'].map(key=>side.querySelector(key).getBoundingClientRect()));
  const stable=async()=>{
    side.innerHTML=fresh;side.querySelector('.pr').classList.add('pact');
    const before=layout();await Promise.resolve();
    return before===layout()&&!!side.querySelector('a > .dot[data-obs-fill]');
  };
  const wide=await stable();
  side.style.cssText='container:browser-side / inline-size;width:180px';
  const narrow=await stable()&&side.querySelector('.dot').getBoundingClientRect().width===14;
  side.style.cssText='';
  const dot=side.querySelector('a > .dot');if(!dot)return false;
  const parent=dot.closest('.pr');
  const normal=wide&&narrow&&getComputedStyle(dot).maskImage!=='none'&&
    dot.parentElement.style.getPropertyValue('--obs-bar')==='85%'&&dot.parentElement.querySelector('.row-bottom').dataset.obsTip==='本轮预计1–3分钟后需要你介入，85%';
  const pin=parent.querySelector('.pin'),rect=pin.getBoundingClientRect();
  const hit=pin.contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2));
  parent.classList.remove('pact');return normal&&hit&&dot.title==='本轮预计1–3分钟后需要你介入，85%'&&
    dot.getAttribute('aria-label')==='在跑，'+dot.title;
}));
const gradient=async colorScheme=>{
  await page.emulateMedia({colorScheme});
  return first.evaluate(link=>getComputedStyle(link.querySelector('.row-bottom'),'::after').backgroundImage+'|'+getComputedStyle(link.querySelector('.dot')).backgroundImage);
};
const light=await gradient('light'),dark=await gradient('dark');
hover.push(light!==dark&&[light,dark].every(image=>image.startsWith('conic-gradient')&&image.includes('85%')&&!image.split('|')[1].includes('gradient')));
hover.push(await first.evaluate(link=>{const nm=link.querySelector('.nm'),bottom=link.querySelector('.row-bottom'),shown=(el,at)=>getComputedStyle(el,at).content!=='none';
  const below=shown(bottom,'::after')&&!shown(nm,'::after')&&getComputedStyle(bottom,'::after').order==='1';bottom.remove();const beside=shown(nm,'::after');link.querySelector('.tx').append(bottom);return below&&beside}));
await page.locator('[data-pid=one] .row-bottom').hover();
const shown=await page.evaluate(()=>{const t=document.querySelector('.obs-tip');return !!t&&!t.hidden&&t.textContent.endsWith('85%')});
const tipState=()=>page.evaluate(()=>document.querySelector('.obs-tip').hidden);
await page.mouse.down();await page.mouse.up();const clicked=await tipState();
await page.locator('[data-pid=one] .row-bottom').hover();await page.mouse.move(5,5);
const left=await tipState();
await page.locator('[data-pid=one] .row-bottom').hover();
const gone=await page.evaluate(()=>{const side=document.querySelector('#sidelist');side.innerHTML=side.innerHTML;return new Promise(r=>setTimeout(()=>{const t=document.querySelector('.obs-tip'),host=document.querySelector('[data-pid=one] .row-bottom');r(t.hidden||host.isConnected&&t.textContent===host.dataset.obsTip)},50))});
hover.push(shown&&clicked&&left&&gone);
const composer=await page.evaluate(async()=>{
  const main=document.querySelector('#main'),form=main.querySelector('#say'),ring=main.querySelector('.obs-ring');
  if(!ring)return [];
  const arc=()=>getComputedStyle(ring,'::before').backgroundColor;  // 输入框里是一个跟着主题色走的小圆点加百分比
  const original=arc();document.documentElement.style.setProperty('--acc','rgb(123, 45, 67)');
  const result=[ring.textContent,original!==arc()&&getComputedStyle(ring,'::before').width==='6px',form.querySelector('textarea').value];
  const box=ring.parentElement,send=form.querySelector('[type=submit]');
  result.push(box.parentElement===form&&box.nextElementSibling===send,box.textContent,
              ring.getBoundingClientRect().right<=send.getBoundingClientRect().left&&ring.getBoundingClientRect().top<send.getBoundingClientRect().bottom&&ring.getBoundingClientRect().bottom>send.getBoundingClientRect().top);
  main.innerHTML='<form id="say" data-observer="two"></form>';await Promise.resolve();
  result.push(main.querySelectorAll('.obs-ring').length,main.querySelector('.obs-estimate')?.textContent);
  main.innerHTML='<form id="say" data-observer="one"></form>';await Promise.resolve();
  result.push(main.querySelector('.obs-ring')?.textContent,main.querySelector('.obs-ring')?.title);
  main.innerHTML='<form id="say" data-observer="wait"></form>';await Promise.resolve();
  result.push(main.querySelector('.obs-ring')?.textContent,main.querySelector('.obs-ring')?.title);
  main.innerHTML='<form id="say" data-observer="done"></form>';await Promise.resolve();
  result.push(main.querySelectorAll('.obs-estimate').length);
  main.innerHTML='<div id="chat"></div><form id="say" data-observer="one"></form>';await Promise.resolve();
  let release;
  window.fetch=()=>new Promise(resolve=>{release=resolve});
  const poll=()=>document.dispatchEvent(new Event('visibilitychange'));
  const flush=()=>new Promise(resolve=>setTimeout(resolve,10));
  const response=turn=>new Response(JSON.stringify([{anchor:'one',turn,state:'推进中',percent:turn==='old'?85:20}]));
  poll();main.querySelector('#chat').innerHTML='<div class="b me pend" data-send-id="1"></div>';await Promise.resolve();
  const value=()=>main.querySelector('.obs-ring')?.textContent||'';
  result.push(value());release(response('old'));await flush();result.push(value());
  for(const turn of ['old','new']){poll();release(response(turn));await flush();result.push(value())}
  const handoff=turn=>new Response(JSON.stringify([{anchor:'one',turn,state:'待你指示',percent:100}]));
  poll();release(handoff('first'));await flush();result.push(value());
  main.querySelector('#chat').innerHTML='<div class="b me pend" data-send-id="2"></div>';await Promise.resolve();
  for(const turn of ['first','second']){poll();release(handoff(turn));await flush();result.push(value())}
  main.querySelector('#chat').innerHTML='<div class="b me pend" data-send-id="3"></div>';await Promise.resolve();
  for(const assessment of ['评估中','空心环']){  // 刚发完、新一轮还没读到：两种「没结果」都先不显示
    poll();release(new Response(JSON.stringify([{anchor:'one',turn:null,state:'推进中',percent:null,assessment}])));await flush();
    result.push(main.querySelectorAll('.obs-estimate').length);
  }
  let plain='';
  for(const [state,percent,slow] of [['推进中',68],['推进中',68,true],['空闲',68],['后台运行',0],['推进中',null]]){
    poll();release(new Response(JSON.stringify([{id:'one',anchor:'one',turn:'third',state,percent,slow:!!slow,assessment:'空心环'}])));await flush();
    const dot=document.querySelector('#sidelist a > .dot');
    const active=state!=='空闲'&&percent!==null;
    if(dot.hasAttribute('data-obs-fill')!==active||dot.style.getPropertyValue('--obs-dot-fill')!=='')throw Error('fill');
    const link=dot.parentElement,host=link.querySelector('.row-bottom'),ring=getComputedStyle(host,'::after');
    if(link.hasAttribute('data-obs-bar')!==active||link.style.getPropertyValue('--obs-bar')!==(active?percent+'%':'')
      ||(ring.content!=='none')!==active||active&&(ring.width!=='9px'||!ring.backgroundImage.startsWith('conic-gradient')))throw Error('ring');
    if(active&&(link.hasAttribute('data-obs-slow')!==!!slow||(host.dataset.obsTip||'').startsWith('本轮已比平常久')!==!!slow||!host.dataset.obsTip.endsWith(percent+'%')))throw Error('slow');
    if(active&&!slow)plain=ring.backgroundImage;else if(active&&ring.backgroundImage===plain)throw Error('slow color');
    if(!active&&(host.hasAttribute('data-obs-tip')||host.hasAttribute('title')||link.hasAttribute('data-obs-slow')))throw Error('host restore');
    if(!active&&(dot.title!=='原提示'||dot.getAttribute('aria-label')!=='在跑'||getComputedStyle(dot).backgroundImage!=='none'))throw Error('restore');
  }
  const empty=main.querySelector('.obs-ring');
  result.push(empty?.textContent,empty?.style.getPropertyValue('--obs-fill'),empty?.title);
  return result;
});
const menus=[];
for(const row of [first,page.locator('[data-pid=two]')]){
  await row.click({button:'right'});
  menus.push(await page.locator('.lt-menu button').allTextContents());
  await page.keyboard.press('Escape');
}
return [hover,menus,composer];''', {'width': 1280, 'height': 800}, markup)
        self.assertEqual(result, [[0, 0, 1, True, True, True, True], [['急资源优先', '普通', '稍后', '改名', '置顶'], ['改名', '移到个人', '取消置顶']],
                                  ['85%', True, '草稿', True, '85%', True, 0, '评估中', '85%',
                                   '本轮预计1–3分钟后需要你介入', '100%', '现在需要你点选', 0, '', '', '', '20%',
                                   '100%', '', '100%', 0, 0, '', '0%', '本轮暂时无法判断何时需要你介入']])

    def test_second_row_keeps_agents_left_and_everything_else_right(self):
        """闹钟、静音、火苗都是前端后插的，插在哪都得靠右；左边只留 Agent。"""
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        from tower_app.features.web.home import mirror_ui_linetag
        row = ('<div class="pr"><a data-pid="{0}" data-tag="normal"><span class="dot" data-k="claude"></span><span class="tx"><span class="row-top"><span class="nm">'
               '<b class="row-no">#4</b> 开发</span></span><span class="sm row-bottom">{1}</span></span></a></div>')
        agents = '<span class="subagents"><span class="dot" data-k="codex"></span></span>'
        marks = '<i class="ct ut shared">享</i><small>归属失效</small><i class="ct ut notify-mark">静</i>'
        markup = (f'<meta charset="utf-8"><style>{ui.page_css()}</style><body><div class="side"><div id="sidelist">'
                  + row.format("full", agents + marks) + row.format("alarm", "") + row.format("empty", "") + row.format("words", '<small>归属失效</small>')
                  + f'</div></div><script>{mirror_ui_linetag.LT_JS}</script>')
        result = PerfDockLayoutTest.run_browser(self, """
return await page.evaluate(()=>{
  const at=pid=>document.querySelector(`[data-pid=${pid}]`),box=el=>el.getBoundingClientRect();
  const alarm=pid=>{const i=document.createElement('i');i.className='remind-icon';i.textContent='钟';at(pid).querySelector('.row-bottom').append(i);return i};
  const lone=alarm('alarm');alarm('full');ltMark(at('full'),'urgent');
  const bottom=at('full').querySelector('.row-bottom'),b=box(bottom),agents=box(bottom.querySelector('.subagents'));
  const order=['.shared','small','.notify-mark','.remind-icon','.urgent'].map(s=>box(bottom.querySelector(s)));
  const no=getComputedStyle(at('full').querySelector('.row-no')),nm=getComputedStyle(at('full').querySelector('.nm'));
  const heights=ui=>{document.documentElement.style.setProperty('--ui',ui);return ['full','alarm','words','empty'].map(pid=>+box(at(pid)).height.toFixed(1))};
  const same=hs=>hs.every(h=>Math.abs(h-hs[3])<=.5),small=at('words').querySelector('small'),height=[1,1.3].map(heights);
  const uncut=box(small).height>=parseFloat(getComputedStyle(small).fontSize);heights(1);
  return [Math.abs(agents.left-b.left)<1,order.every((r,i)=>!i||r.left>=order[i-1].right),Math.abs(order.at(-1).right-b.right)<1,
          order[0].left-agents.right>40,Math.abs(box(lone).right-box(at('alarm').querySelector('.row-bottom')).right)<1,
          no.fontSize===nm.fontSize&&no.color===nm.color&&no.fontWeight==='700',height.every(same)&&uncut&&box(at('empty').querySelector('.row-bottom')).height>10||height];
});
""", {'width': 1280, 'height': 800}, markup)
        self.assertEqual(result, [True] * 7)

    def test_labels_and_session_title_fit_narrow_sidebar(self):
        from tests.test_mirror_model_line_layout import fixture
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        from tower_app.features.web.home import mirror_ui_hub
        tabs = mirror_ui_hub.tabs({"work": [], "personal": []}, {"personal"}, parked=1)
        row = '<div class="pr pinned"><a><i class="dot"></i><span class="tx"><span class="nm">#B 浏览器布局</span></span><small>等待回复</small></a></div>'
        markup = fixture().replace('id="sidelist">', 'id="sidelist">' + tabs + row)
        result = PerfDockLayoutTest.run_browser(self, """
return await page.evaluate(()=>{
  const root=document.documentElement;root.classList.add('mac-browser-open');
  root.style.setProperty('--browser-side-width','100px');
  const side=document.querySelector('.wrap>.side'), name=side.querySelector('.pinned .nm');
  const status=side.querySelector('.pinned small'), tab=side.querySelector('[data-hub-tab]');
  return [side.scrollWidth<=side.clientWidth, name.clientWidth>=60,
          status.getBoundingClientRect().top>=name.getBoundingClientRect().bottom,
          getComputedStyle(tab).whiteSpace==='nowrap'];
});
""", {'width': 680, 'height': 780}, markup)
        self.assertEqual(result, [True, True, True, True])
