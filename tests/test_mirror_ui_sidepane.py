"""会话页右侧功能格：样式和脚本接进整页、只在宽屏横屏生效、装在 Esc 链最外面。真实交互在无头浏览器里验。"""
import json
import re
import unittest

from tests.feature_file import has, plugin
from tests.test_mirror_server import srv  # noqa: F401  先把脚本目录放进搜索路径
import tower_app.features.web.chat.mirror_keys as keys
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_app.features.web.chat.mirror_ui_sidepane as sp
from tower_app.features.web.core import mirror_plugins as plugins, mirror_ui_dock as dock, mirror_ui_phone as phone, mirror_ui_soft as soft, side_embed
from tower_app.features.web.core.ui_theme import TOKENS
from tests import test_mirror_nav_perf as nav_perf  # 只借它起浏览器那段；整模块引入，别把它的用例再收一遍


class SidePaneTests(unittest.TestCase):
    def test_wired_into_session_page_once(self):
        self.assertEqual(ui.CSS.count(sp.CSS), 1)
        self.assertEqual(ui.JS.count(sp.JS), 1)

    def test_outermost_of_the_escape_chain(self):
        """别的弹层都先装，格子最后包：第一下 Esc 才能先问到它，绝不落到「停止当前这轮」。"""
        at = ui.JS.index(sp.JS)
        after = ui.JS[at + len(sp.JS):]
        self.assertNotIn("window.tnEsc=", after)
        self.assertIn("window.tnEsc=", ui.JS[:at])

    def test_only_wide_landscape(self):
        want = "(min-width:900px) and (orientation:landscape)"
        self.assertIn(want, sp.JS)
        outside, inside = sp.CSS.split("@media " + want + "{", 1)
        self.assertEqual(outside.strip(), ".sidepane{display:none}.sp-in{z-index:36}")
        self.assertEqual(inside.count("{") + 1, inside.count("}"))

    def test_same_pages_on_both_ends(self):
        there = {"/" + n for names in re.findall(r'"([a-z ]+)"\.split', sp.JS) for n in names.split()}
        self.assertEqual(there | {"/docs/r", *plugins.SUBPAGES}, set(side_embed.PATHS))

    def test_page_switched_off_never_opens_beside(self):
        """业务开关关掉的页左边没有入口：点不到，也不能靠「刷新后接着打开」把它请求出来。"""
        self.assertIn("""querySelector('.tn a[href="'+p+'"]')""", sp.JS)
        self.assertRegex(sp.JS, r"function open\(url\)\{[^\n]*!has\(path\)")

    def test_switching_keeps_the_old_page_until_the_new_one_is_ready(self):
        """换页不闪白：旧的先盖着，新的画出来（或等太久）才撤；内嵌页自己报「画好了」。"""
        self.assertIn("window.tnSide={", sp.JS)
        self.assertRegex(sp.JS, r"ready:ready")
        self.assertIn("host.tnSide.ready(", side_embed.BRIDGE)
        self.assertIn(".sp-o", sp.CSS)
        self.assertIn("setTimeout(ready,2000)", sp.JS)
        self.assertIn(".sp-w{opacity:0;pointer-events:none}", sp.CSS)  # 看着旧页点下去，不能点中底下还看不见的新页
        self.assertIn("animation:sp-w 1s .8s backwards", sp.CSS)  # 「正在打开…」零点八秒后才露

    def test_back_to_sessions_just_closes_the_pane(self):
        """管家左上角的「‹」指向 /s：在格子里就是收起，不能把正看着的会话带走。"""
        self.assertIn('if(u.pathname==="/s")return', sp.JS)

    def test_works_before_a_session_is_picked(self):
        self.assertNotRegex(sp.JS, r"if\(!P\|\|!has")

    def test_prefetch_only_what_the_browser_may_reuse(self):
        """只预取有 5 秒缓存的页：别的取了也用不上，白请求一次；运营页一打开就会收稿，更不能替用户先开。"""
        import inspect
        warm = {"/" + n for n in re.search(r'"([a-z ]+)"\.split[^\n]*"warm"', sp.JS)[1].split()}
        cached = set(re.findall(r'"(/[a-z]*)"', re.search(r'text/html" and urlsplit\(self\.path\)\.path in \(([^)]*)\)', inspect.getsource(srv))[1])) | set(plugins.WARM)
        self.assertTrue(warm)
        self.assertLessEqual(warm, cached)
        self.assertNotIn("/creator", warm)

    def test_escape_in_the_nested_chat_closes_the_pane_instead_of_stopping_it(self):
        """管家、运营里嵌着自己的对话：开在格子里时，本来会停掉它的那一下 Esc 改成收格子。"""
        import tower_app.features.web.chat.mirror_ui_rewind as rewind
        self.assertEqual(rewind.REW_JS.count('r.act==="interrupt"&&rwInSide()'), 2)

    def test_voice_ball_measures_the_box_that_is_really_on_screen(self):
        """窄窗口里格子不占位（占位那层宽 0）、直接盖住对话：小球要按真正显示的那层找空处，不然落在格子内容上。打开的动画也不能挪动它。"""
        from tower_plugins.voice.ui import mirror_voice_mini as mini
        self.assertIn("document.querySelector('.sp-in')?.getBoundingClientRect", mini.UI_JS)
        self.assertRegex(sp.CSS, r"\.sp-in\{animation:sp-in [^}]*\}@keyframes sp-in\{from\{opacity:0\}\}")

    def test_floating_bell_and_timer_make_room(self):
        """没选会话时铃铛和番茄钟浮在屏幕右上角：格子开着要让到左边，放大时收起来，不能压住放大和关闭钮。"""
        self.assertIn('body.spo .wlg[data-at="float"]{right:calc(var(--sp-w,420px) + 12px)}', sp.CSS)
        self.assertIn('body.spx .wlg[data-at="float"],body.spx .tn-pomo[data-host="float"]{display:none}', sp.CSS)
        self.assertIn('document.body.style.setProperty("--sp-w"', sp.JS)

    def test_colours_come_from_theme(self):
        self.assertNotRegex(sp.CSS + side_embed.CSS, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")

    def test_frame_gets_the_shared_shortcuts(self):
        self.assertIn(".sp-f", keys.JS)

    def test_no_placeholder_left(self):
        self.assertNotRegex(sp.JS, r"__[A-Z]+__")
        self.assertEqual(sp.JS.count("<svg"), 6)

    def test_sidepane_warm_pool_lifecycle_and_rapid_switch(self):
        """右侧功能格常驻池：warm 页命中瞬切、连点打断不删池内垫底页、未载完页不占槽、LRU 淘汰与 close 均清理。"""
        import shutil, subprocess
        if not shutil.which("node"):
            self.skipTest("需要 node")
        script = r"""
var byes=[];
function mkEl(tag){
  var e={tagName:tag.toUpperCase(),className:"",dataset:{},style:{setProperty(){}},children:[],parentNode:null,
    attributes:{},listeners:{},inert:false,isConnected:true,offsetWidth:420,offsetHeight:46,clientWidth:1440,
    setAttribute(k,v){this.attributes[k]=v},getAttribute(k){return this.attributes[k]||""},
    appendChild(c){c.parentNode=this;c.isConnected=true;this.children.push(c);return c},
    remove(){if(this.parentNode){var i=this.parentNode.children.indexOf(this);if(i>=0)this.parentNode.children.splice(i,1)}this.parentNode=null;this.isConnected=false},
    after(n){n.parentNode=wrapEl;n.isConnected=true;wrapEl.children.push(n)},
    addEventListener(k,f){(this.listeners[k]=this.listeners[k]||[]).push(f)},
    contains(){return false},closest(){return null},focus(){},
    classList:{add(c){var a=e.className.split(/\s+/).filter(Boolean);if(a.indexOf(c)<0)a.push(c);e.className=a.join(" ")},
      remove(c){e.className=e.className.split(/\s+/).filter(x=>x&&x!==c).join(" ")},
      contains(c){return e.className.split(/\s+/).indexOf(c)>=0},
      toggle(c,on){on?this.add(c):this.remove(c)}},
    querySelector(s){return this.querySelectorAll(s)[0]||null},
    querySelectorAll(s){
      var res=[];
      (function walk(n){
        (n.children||[]).forEach(c=>{
          if((s===".sp-f"&&c.classList.contains("sp-f"))||(s===".sp-o"&&c.classList.contains("sp-o"))||(s===".sp-b"&&c.classList.contains("sp-b"))||(s===".sp-r"&&c.classList.contains("sp-r"))||(s===".sp-rz"&&c.classList.contains("sp-rz"))||(s===".sp-h"&&c.classList.contains("sp-h"))||(s==="b"&&c.tagName==="B")||(s===".head"&&c.classList.contains("head")))res.push(c);
          walk(c);
        });
      })(this);
      return res;
    }
  };
  if(tag==="iframe"){e.contentWindow={tnSideBye(){byes.push(e.dataset.spKey)}};e.contentDocument={querySelector(){return null}}}
  Object.defineProperty(e,"innerHTML",{set(){
    var spIn=mkEl("div");spIn.className="sp-in";
    var rz=mkEl("div");rz.className="sp-rz";
    var h=mkEl("div");h.className="sp-h";var b=mkEl("b");var r=mkEl("button");r.className="sp-r";h.appendChild(b);h.appendChild(r);
    var body=mkEl("div");body.className="sp-b";
    spIn.appendChild(rz);spIn.appendChild(h);spIn.appendChild(body);
    e.children=[spIn];
  },get(){return ""}});
  return e;
}
var wrapEl=mkEl("div");wrapEl.className="wrap";
var mainEl=mkEl("main");mainEl.id="main";var headEl=mkEl("div");headEl.className="head";mainEl.appendChild(headEl);wrapEl.appendChild(mainEl);
var navLinks=["/quota","/todo","/orders","/issues","/plugins","/docs","/creator"].map(h=>{var a=mkEl("a");a.setAttribute("href",h);return a});
globalThis.self=globalThis.top=globalThis;
globalThis.location={href:"http://t.test/s/w1:p1",origin:"http://t.test",pathname:"/s/w1:p1",search:""};
globalThis.matchMedia=()=>({matches:true});
globalThis.MutationObserver=function(){this.observe=function(){};this.disconnect=function(){}};
globalThis.requestAnimationFrame=f=>f();
globalThis.Event=function(n){this.type=n};
globalThis.localStorage={getItem(){return null},setItem(){},removeItem(){}};
globalThis.sessionStorage={getItem(){return null},setItem(){},removeItem(){}};
globalThis.document={
  body:mkEl("body"),documentElement:mkEl("html"),activeElement:null,
  createElement:mkEl,addEventListener(){},
  getElementById(id){return id==="main"?mainEl:null},
  querySelector(s){if(s===".wrap")return wrapEl;var m=/\.tn a\[href="([^"]+)"\]/.exec(s);if(m)return navLinks.find(a=>a.getAttribute("href")===m[1])||null;return null},
  querySelectorAll(s){return s===".tn a[href]"?navLinks:[]}
};
globalThis.window=globalThis;window.addEventListener=function(){};window.dispatchEvent=function(){};
var $=id=>document.getElementById(id),P="w1:p1",mounts=[],rwOn=false,inC=null;function inOpen(){return false}
""" + sp.JS + r"""
// 1. 打开 warm 页 /quota 并完成加载
window.tnSide.link("http://t.test/quota");
var boxEl=wrapEl.children.find(c=>c.className==="sidepane");
var spB=boxEl.querySelector(".sp-b");
var fQuota=spB.children[0];
fQuota.listeners.load[0]();
// 2. 切未缓存页 /todo（未 load 完）-> 立刻切回 /quota（必须复用 fQuota，不能白屏删掉它）
window.tnSide.link("http://t.test/todo");
if(!fQuota.classList.contains("sp-o"))throw new Error("A 应处于 .sp-o 垫底");
window.tnSide.link("http://t.test/quota");
if(!fQuota.isConnected||!fQuota.classList.contains("sp-f"))throw new Error("连点回切把 fQuota 删了");
if(spB.children.length!==1)throw new Error("未载完的 /todo 残留占槽: "+spB.children.length);
if(byes.indexOf("/todo?embed=1")<0||byes.indexOf("/quota?embed=1")>=0)throw new Error("bye 目标错: "+JSON.stringify(byes));
// 3. 连续打开 5 个不同 warm 页（带不同 query 参数即可稳测 4 槽 LRU 淘汰）
["/quota?v=1","/quota?v=2","/quota?v=3","/quota?v=4"].forEach(p=>{
  window.tnSide.link("http://t.test"+p);
  var curF=boxEl.querySelector(".sp-f");
  curF.listeners.load[0]();
});
if(spB.children.length!==4)throw new Error("LRU 槽位超 4: "+spB.children.length);
if(byes.indexOf("/quota?embed=1")<0)throw new Error("淘汰 /quota 未调 tnSideBye: "+JSON.stringify(byes));
// 4. 关闭格子清理全部常驻帧
window.tnSide.close();
if(byes.length<5)throw new Error("close 未清理全部池内帧: "+JSON.stringify(byes));
console.log(JSON.stringify({ok:true,byes:byes.length}));
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])



class DirectOpenBrowserTests(unittest.TestCase):
    """真浏览器：直接打开功能页会转到会话页、开在右边；开不了的退回整页，不丢页也不来回跳。"""

    def go(self, actions):
        banner = plugin('wb_login', 'banner')
        css, js = (banner.CSS, banner.JS) if banner else ('', '')
        links = "".join(f'<a href="/{n}"><span>{n}</span></a>' for n in ("s", "quota", "todo"))
        head = '<!doctype html><head><meta charset="utf-8">' + dock.HEAD + dock.HOME + '<style>.wrap{display:flex;height:800px}.side{width:300px}#main{flex:1}' + sp.CSS + css + '</style></head><body><nav class="tn">' + links + "</nav>"
        talk = (head + '<div class="wrap"><aside class="side"></aside><main id="main"><div class="head"></div><textarea id="txt"></textarea></main></div><div class="tn-wl"><a href="/quota#relogin">去续登</a></div>'
                '<script>var $=id=>document.getElementById(id),P=decodeURIComponent(location.pathname.slice(3)),mounts=[],rwOn=false,inC=null;function inOpen(){return false}</script>'
                "<script>" + sp.JS + ";mounts.forEach(f=>f())</script>" + js)
        func = head + '<p id="own">功能页</p><script>sessionStorage.ran=(sessionStorage.ran||"")+(self===top?"整":"格")</script>'
        setup = ("const nav=[],talk=" + json.dumps(talk) + ",func=" + json.dumps(func) + r""";
const fresh=async(init)=>{const c=await browser.newContext({viewport:{width:1440,height:900}}),p=await c.newPage();p.setDefaultTimeout(8000);if(init)await p.addInitScript(init);
await p.route('**/*',async r=>{const s=/^\/s(\/|$)/.test(new URL(r.request().url()).pathname);if(s)await new Promise(d=>setTimeout(d,300));await r.fulfill({contentType:'text/html',body:s?talk:func})});  // 会话页来得慢一点：等着的这会儿，被转走的那份不能接着跑

p.on('framenavigated',f=>{if(f===p.mainFrame()){const u=new URL(f.url());nav.push(u.pathname+u.search)}});return p};
const go=async(p,path)=>{nav.length=0;await p.goto('http://t.test'+path,{waitUntil:'commit'}).catch(()=>{});await p.waitForTimeout(1200)};
const at=p=>p.evaluate(()=>{const f=document.querySelector('.sp-f');return [location.pathname+location.search,f&&f.getAttribute('src'),document.body.classList.contains('spx')]});
""")
        return nav_perf.PerfDockLayoutTest.run_browser(self, setup + actions, {"width": 1440, "height": 900}, "<!doctype html>")

    def test_lands_beside_the_last_session(self):
        got = self.go("""const p=await fresh(),out={};await go(p,'/s/w1%3Ap2');await p.evaluate(()=>sessionStorage.setItem('tn-last','/s/w1%3Ap2'));await go(p,'/todo?x=1#tip');await p.waitForTimeout(800);out.side=await at(p);out.hops=nav.length;out.ran=await p.evaluate(()=>sessionStorage.ran);
if(BANNER){await p.click('.sp-x');await p.click('.tn-wl a');await p.waitForTimeout(800);out.banner=await at(p);out.hint=await p.locator('.tn-wl').isVisible();}
const q=await fresh();await go(q,'/quota');await q.waitForTimeout(800);out.fresh=await at(q);return out""".replace("BANNER", str(has("wb_login")).lower()))
        self.assertEqual(got["side"], ["/s/w1%3Ap2", "/todo?x=1&embed=1#tip", False])
        self.assertLessEqual(got["hops"], 2)
        self.assertEqual(got["ran"], "格")  # 被转走的那份整页一行都没跑：待办草稿还在
        if has("wb_login"):
            self.assertEqual(got["banner"], ["/s/w1%3Ap2", "/quota?embed=1#relogin", False])
            self.assertFalse(got["hint"])
        self.assertEqual(got["fresh"], ["/s", "/quota?embed=1", True])

    def test_new_page_fades_in_on_top_and_stays_there(self):
        """换页：新页淡进来以后一直在最上面，旧页不会盖回来；点回正看着的那页不再演一遍；连着点也只留最后看见的那页垫底。"""
        got = self.go("""const p=await fresh(),out={};await p.route('**/*slow=1*',async r=>{await new Promise(d=>setTimeout(d,500));await r.fulfill({contentType:'text/html',body:func})});await go(p,'/s/w1%3Ap2');
await p.addStyleTag({content:TOKENS});await p.evaluate(()=>{document.head.append(document.createRange().createContextualFragment(SOFT));
window.top1=()=>{const z=e=>+getComputedStyle(e).zIndex||0,f=[...document.querySelectorAll('.sp-b iframe')].filter(e=>getComputedStyle(e).display!=='none'&&+getComputedStyle(e).opacity>.02).reduce((a,b)=>a&&z(a)>z(b)?a:b,null);return f?[f.getAttribute('src').replace(/[?&]embed=1/,''),+(+getComputedStyle(f).opacity).toFixed(2),document.querySelectorAll('.sp-b .sp-o').length]:['',0,0]};
window.until=async f=>{for(let i=0;i<400&&!f();i++)await new Promise(r=>setTimeout(r,10))};const fr=()=>document.querySelector('.sp-f');
window.settle=()=>until(()=>fr()&&!fr().classList.contains('sp-w')&&!document.querySelector('.sp-b .sp-o'));
window.swap=async u=>{const end=new Promise(r=>document.addEventListener('animationend',e=>{if(e.animationName==='soft-in')r(top1())},{capture:true}));tnSide.link(u);await until(()=>fr().classList.contains('soft-in'));const on=fr().classList.contains('soft-in');return [on,await end]}});
await p.evaluate(async()=>{tnSide.link('/todo');await settle()});
out.swap=await p.evaluate(async()=>{const a=await swap('/quota');await settle();const done=top1(),x=document.createElement('iframe');x.className='sp-o';x.src='/todo?old=1';document.querySelector('.sp-b').append(x);const under=top1()[0];x.remove();return [...a,under,done]});
out.back=await p.evaluate(async()=>{tnSide.link('/todo?slow=1');const a=top1();tnSide.link('/quota');return [a,top1(),!!document.querySelector('.sp-b .soft-in')]});
out.chain=await p.evaluate(async()=>{tnSide.link('/todo');await until(()=>document.querySelector('.sp-f.soft-in'));tnSide.link('/quota?slow=1');const a=top1();await settle();return [a,top1()]});return out""".replace("TOKENS", json.dumps(TOKENS)).replace("SOFT", json.dumps(soft.HEAD).replace("</", "<\\/")))
        played, at_end, under, done = got["swap"]
        self.assertTrue(played)
        self.assertEqual([at_end[0], under, done], ["/quota", "/quota", ["/quota", 1, 0]])  # 淡完以后旧页还垫着的那一会儿，最上面也得是新页
        self.assertEqual(got["back"], [["/quota", 1, 1], ["/quota", 1, 0], False])
        self.assertEqual([got["chain"][0][0], got["chain"][0][2], got["chain"][1]], ["/todo", 1, ["/quota?slow=1", 1, 0]])

    def test_falls_back_to_the_whole_page(self):
        """Mac 内置浏览器占着右边：点入口直接整页，接着点别的也是；转过去才弹回来的，把要看的那页整页打开。"""
        got = self.go("""const out={},p=await fresh();await go(p,'/s/w1%3Ap2');await p.evaluate(()=>document.documentElement.classList.add('mac-browser-open'));nav.length=0;await p.click('.tn a[href="/quota"]');await p.waitForTimeout(500);out.click=[await at(p),nav.length];
await p.click('.tn a[href="/todo"]');await p.waitForTimeout(500);out.next=await at(p);await p.click('.tn a[href="/s"]');await p.waitForTimeout(300);await go(p,'/quota');out.back=await at(p);
await p.evaluate(()=>{document.documentElement.classList.add('mac-browser-open')});await p.waitForTimeout(500);out.late=await at(p);
const q=await fresh(()=>{const add=()=>{if(document.documentElement&&location.pathname[1]==='s')document.documentElement.classList.add('mac-browser-open')};add();document.addEventListener('readystatechange',add)});await go(q,'/quota');await q.waitForTimeout(500);out.never=[await at(q),nav.length<=4];
await q.evaluate(()=>sessionStorage.removeItem('tn-whole'));await go(q,'/todo?reminder=r1&reminder_at=9');await q.waitForTimeout(500);out.note=(await at(q))[0];return out""")
        self.assertEqual(got["click"], [["/quota?whole=1", None, False], 1])
        self.assertEqual(got["next"], ["/todo", None, False])
        self.assertEqual(got["back"][1], "/quota?embed=1")
        self.assertEqual(got["late"], ["/quota?whole=1", None, False])
        self.assertEqual(got["never"], [["/quota?whole=1", None, False], True])
        self.assertEqual(got["note"], "/todo?reminder=r1&reminder_at=9&whole=1")

    def test_session_beside_keeps_you_where_you_are(self):
        """右边开着一条会话：里面点链接由外层照原来的方式开，自己不跳；Esc、切过去、手机全屏和按返回都只管这个格子。"""
        got = self.go("""const out={},open='/s/w1%3Ap3?embed=1&from=w1%3Ap2&mail=m1';
const tail=`<div class="chat"><div class="in"><a id="x" href="/docs/7" class="doclink">讲解</a></div></div><script>window.log=[];window.tnLocate=(a,b)=>log.push([a,b]);document.addEventListener('click',e=>{const a=e.target.closest('.chat a');if(a){e.preventDefault();log.push(a.getAttribute('href')+' '+a.className)}})</scr`+`ipt>`;
const make=async(size)=>{const c=await browser.newContext({viewport:size}),p=await c.newPage();p.setDefaultTimeout(5000);await p.route('**/*',r=>r.fulfill({contentType:'text/html',body:talk+tail}));await p.goto('http://t.test/s/w1%3Ap2');
await p.evaluate(()=>{window.ev=0;document.addEventListener('tn-side',()=>ev++);window.layers=[];window.tnLayer={push:f=>layers.push(f),pop:()=>layers.pop()}});return p};
const now=p=>p.evaluate(()=>[location.pathname,tnSide.session(),!!document.querySelector('.sp-in'),document.querySelector('#main').inert]);
const p=await make({width:1440,height:900});out.self=await p.evaluate(()=>tnSide.open('/s/w1%3Ap2?embed=1','自己'));
out.open=await p.evaluate(u=>tnSide.open(u,'#3 乙线'),open);await p.waitForSelector('.sp-f:not(.sp-w)');out.at=await now(p);out.title=await p.locator('.sp-h b').innerText();
const f=()=>p.frames().find(x=>x.url().includes('p3'));await f().click('#x');out.link=[await p.evaluate(()=>log),await f().evaluate(()=>log),await now(p)];
await p.evaluate(()=>tnSide.open('/s/w1%3Ap3?embed=1&from=w1%3Ap2&mail=m9','#3 乙线'));out.again=[await f().evaluate(()=>log),await p.locator('.sp-b iframe').count()];
await p.reload();await p.waitForSelector('.sp-f');out.kept=await p.locator('.sp-f').getAttribute('src');
await p.fill('#txt','看下');await p.click('.sp-at');out.cite=await p.inputValue('#txt');
await f().evaluate(()=>document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}))).catch(()=>0);await p.waitForTimeout(100);out.esc=await now(p);
await p.evaluate(u=>{document.documentElement.classList.add('mac-browser-open');tnSide.open(u,'#3 乙线')},open);await p.waitForTimeout(200);out.browser=await now(p);
await p.evaluate(()=>{window.towerReminderNavigate=u=>log.push('go '+u);log.length=0});await p.click('.sp-go');out.go=[await p.evaluate(()=>log),(await now(p))[2]];
const m=await make({width:402,height:874});await m.evaluate(u=>tnSide.open(u,'#3 乙线'),open);await m.waitForSelector('.sp-f:not(.sp-w)');
out.phone=await m.evaluate(()=>{const r=document.querySelector('.sp-in').getBoundingClientRect();return [r.left,r.top,r.width,r.height,layers.length,document.querySelector('.sp-bk').offsetHeight]});
await m.evaluate(()=>layers.pop()());out.back=[await now(m),await m.evaluate(()=>[layers.length,ev,document.body.className])];
const r=await make({width:402,height:874});await r.evaluate(()=>{delete window.tnLayer});await r.addScriptTag({content:LAYER});await r.evaluate(u=>{window.towerReminderNavigate=u=>{log.push([u,!!(history.state||{}).tnLayer]);history.pushState({},'',u)};tnSide.open(u,'#3 乙线');tnSide.link('/s/w1%3Ap4')},open);await r.waitForTimeout(400);out.hop=[await r.evaluate(()=>log),(await now(r))[0]];
await p.evaluate(u=>tnSide.open(u,'#3 乙线'),open);await p.waitForSelector('.sp-f:not(.sp-w)');await p.evaluate(()=>{window.stops=0;addEventListener('keydown',e=>{if(e.key==='Escape')stops++});document.querySelector('#txt').addEventListener('keydown',e=>tnEsc(e))});
await f().evaluate(()=>document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}))).catch(()=>0);await p.waitForTimeout(150);
const held=n=>p.evaluate(n=>{document.querySelector('#txt').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',repeat:n,bubbles:true,cancelable:true}));return stops},n);out.held=[(await now(p))[2],await held(true)];
await p.evaluate(()=>dispatchEvent(new KeyboardEvent('keyup',{key:'Escape'})));out.held.push(await held(false));return out""".replace("LAYER", json.dumps(re.search(r"<script>(.*?)</script>", phone.JS, re.S)[1])))
        self.assertEqual(got["hop"], [[["/s/w1%3Ap4", False]], "/s/w1%3Ap4"])  # 手机全屏那层的后退记录先退完，再去别的会话
        self.assertEqual(got["held"], [False, 0, 1])  # 按住 Esc：格子关了，后面的重复键不落到外层会话；松手再按才算新的一下
        self.assertEqual((got["self"], got["open"], got["title"]), (False, True, "#3 乙线"))
        self.assertEqual(got["at"], ["/s/w1%3Ap2", "w1:p3", True, False])
        self.assertEqual(got["link"], [["/docs/7 doclink"], [], got["at"]])
        self.assertEqual(got["again"], [[["w1:p2", "m9"]], 1])  # 同一条不重开，只换到另一句
        self.assertEqual(got["kept"], "/s/w1%3Ap3?embed=1")
        self.assertEqual(got["cite"], "看下 @#3 乙线 ")
        self.assertEqual(got["esc"], ["/s/w1%3Ap2", "", False, False])
        self.assertTrue(got["browser"][2])
        self.assertEqual(got["go"], [["go /s/w1%3Ap3"], False])
        self.assertEqual(got["phone"], [0, 0, 402, 874, 1, 40])
        self.assertEqual(got["back"], [["/s/w1%3Ap2", "", False, False], [0, 2, ""]])


if __name__ == "__main__":
    unittest.main()
