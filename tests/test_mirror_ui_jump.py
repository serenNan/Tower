"""mirror_ui_jump 单测：跳转按钮/快捷键/目录脚本在页里，目录只列用户消息。"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_keys as keys  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
from tower_app.features.web.home.mirror_ui_jump import JUMP_CSS, JUMP_JS  # noqa: E402


NODE = shutil.which("node")
SETUP = r'''
var mounts=[],hooks=[],events={},timers=new Map(),serial=0,turnCount=0,scrolls=[];
var ROBE=[],roWatched=[];  // 记每次 observe 的容器和当前连着的个数：切会话后要指着新 .cw
function ResizeObserver(f){var me=this;ROBE.push(me);me.cb=f;me.targets=[];
 me.observe=function(t){if(me.targets.indexOf(t)<0)me.targets.push(t);roWatched=[].concat(...ROBE.map(x=>x.targets))};
 me.disconnect=function(){me.targets=[];roWatched=[].concat(...ROBE.map(x=>x.targets))}}
var railPx=16,calmMotion=false;
function matchMedia(q){return {matches:calmMotion&&q.indexOf('reduced-motion')>=0}}
function railSide(){return {left:railPx,right:railPx}}
function rail(px){railPx=px;ROBE.forEach(function(ro){if(ro.targets.length)ro.cb()})}
function getComputedStyle(el){return {getPropertyValue:function(k){return (el.style&&el.style[k])||""}}}
var rafQ=[],rafId=0;
function scrollBy(px){c.scrollTop+=px;[...document.querySelectorAll(".b.me")].forEach(b=>b.top-=px)}
function requestAnimationFrame(fn){rafQ.push(fn);return ++rafId}
function frames(){var q=rafQ;rafQ=[];q.forEach(fn=>fn())}
function setTimeout(fn,ms){timers.set(++serial,{fn,ms});return serial}
function clearTimeout(id){timers.delete(id)}
function tick(ms){for(var [id,t] of [...timers])if(t.ms<=ms){timers.delete(id);t.fn()}}
function simpleMatch(n,s){
 s=s.trim();var attr=s.match(/\[([^=\]]+)(?:=["']?([^\]"']+)["']?)?\]/);
 if(attr){if(n.getAttribute(attr[1])===null)return false;
 if(attr[2]!==undefined&&n.getAttribute(attr[1])!==attr[2])return false;s=s.replace(attr[0],"")}
 var id=s.match(/#([\w-]+)/);if(id&&n.id!==id[1])return false;
 var tag=s.match(/^[\w-]+/);if(tag&&n.tagName!==tag[0].toUpperCase())return false;
 return [...s.matchAll(/\.([\w-]+)/g)].every(x=>n.classList.contains(x[1]))}
function matches(n,s){return s.split(",").some(k=>{
 var parts=k.trim().split(/\s+/),last=parts.pop();if(!simpleMatch(n,last))return false;
 var a=n.parentNode;while(parts.length){var part=parts.pop();while(a&&!simpleMatch(a,part))a=a.parentNode;
 if(!a)return false;a=a.parentNode}return true})}
function node(tag="DIV",attrs={}){
 var n={tagName:tag.toUpperCase(),attrs:{},children:[],listeners:{},dataset:{},
 parentNode:null,textContent:"",scrollTop:100,offsetWidth:20,offsetHeight:40,hidden:false,top:0,
 style:{setProperty:function(k,v){this[k]=v},getPropertyValue:function(k){return this[k]||""},
 removeProperty:function(k){delete this[k];this[k.replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=undefined}}};
 n.classList={contains:k=>(n.className||"").split(/\s+/).includes(k),
 add:function(...ks){n.className=[...new Set((n.className||"").split(/\s+/).filter(Boolean).concat(ks))].join(" ")},
 remove:function(...ks){n.className=(n.className||"").split(/\s+/).filter(x=>!ks.includes(x)).join(" ")},
 toggle:function(k,force){var on=force===undefined?!this.contains(k):force;if(on)this.add(k);else this.remove(k);return on}};
 n.setAttribute=function(k,v){v=String(v);this.attrs[k]=v;if(k==="class")this.className=v;
 if(k==="id")this.id=v;if(k.startsWith("data-"))this.dataset[k.slice(5).replace(/-([a-z])/g,(_,x)=>x.toUpperCase())]=v};
 n.getAttribute=function(k){if(k==="class")return this.className||null;return this.attrs[k]??null};
 n.appendChild=function(x){if(x.parentNode)x.remove();x.parentNode=this;this.children.push(x);return x};
 n.remove=function(){if(this.parentNode)this.parentNode.children=this.parentNode.children.filter(x=>x!==this);this.parentNode=null};
 n.contains=function(x){return x===this||this.children.some(y=>y.contains(x))};
 n.closest=function(s){for(var p=this;p;p=p.parentNode)if(matches(p,s))return p;return null};
 n.querySelectorAll=function(s){var out=[];function walk(p){for(var x of p.children){
 if(matches(x,s))out.push(x);walk(x)}}walk(this);return out};
 n.querySelector=function(s){return this.querySelectorAll(s)[0]||null};
 n.addEventListener=function(k,fn){(this.listeners[k]||(this.listeners[k]=[])).push(fn)};
 n.removeEventListener=function(k,fn){this.listeners[k]=(this.listeners[k]||[]).filter(x=>x!==fn)};
 n.getBoundingClientRect=function(){return {top:this.top,bottom:this.top+100,left:0,right:300,width:300,height:100}};
 n.scrollTo=function(opts){scrolls.push(opts.top);this.scrollTop=opts.top};
 n.insertAdjacentHTML=function(pos,html){var stack=[this];for(var tok of html.match(/<[^>]+>|[^<]+/g)||[]){
 if(tok.startsWith("</")){stack.pop();continue}if(!tok.startsWith("<")){stack[stack.length-1].textContent+=tok;continue}
 var a={},name=tok.match(/^<([\w-]+)/)[1];for(var m of tok.matchAll(/([\w-]+)="([^"]*)"/g))a[m[1]]=m[2];
 var child=node(name,a);stack[stack.length-1].appendChild(child);stack.push(child)}};
 for(var k in attrs)n.setAttribute(k,attrs[k]);return n}
var document=node("BODY"),window={addEventListener:function(k,fn){(events[k]||(events[k]=[])).push(fn)},matchMedia:function(q){return matchMedia(q)}},c;
document.addEventListener=window.addEventListener;
function turns(){turnCount++}
function chat(){var main=document.appendChild(node("DIV",{class:"main"})),wrap=main.appendChild(node("DIV",{class:"cw"}));
 c=wrap.appendChild(node("DIV",{class:"chat",id:"chat"}));c.clientHeight=600;c.scrollHeight=9000;
 [-60,0,160].forEach((top,i)=>{var b=c.appendChild(node("DIV",{class:"b me","data-t":"12:0"+i}));b.top=top;b.appendChild(node("DIV",{class:"in"})).textContent="提问"+i});return c}
function fire(type,target,extra={}){var e=Object.assign({type,target,key:"",preventDefault(){},stopPropagation(){},stopImmediatePropagation(){}},extra);
 if(type==="scroll")(target.listeners.scroll||[]).forEach(fn=>fn(e));else (events[type]||[]).forEach(fn=>fn(e))}
function click(s){var n=typeof s==="string"?document.querySelector(s):s;if(!n)throw Error("missing click target "+s);fire("click",n)}
function open(){var n=document.querySelector(".qj");return !!n&&n.classList.contains("qnav-open")}
function state(){var n=document.querySelector(".qj"),d=document.querySelector(".qnav-dot");return {open:open(),expanded:d&&d.getAttribute("aria-expanded"),directory:!!document.querySelector(".qd"),scrolling:!!n&&n.classList.contains("qnav-scrolling")}}
chat();
'''


@unittest.skipUnless(NODE, "没有 node")
class TestJumpBehavior(unittest.TestCase):
    def run_js(self, script):
        result = subprocess.run([NODE, "-e", SETUP + JUMP_JS +
                                 "\nmounts.forEach(fn=>fn());\n" + script],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_dot_toggles_menu_and_expanded_state(self):
        got = self.run_js('''var a=state();click('.qnav-dot');var b=state();
click('.qnav-dot');console.log(JSON.stringify([a,b,state()]));''')
        self.assertEqual([s["open"] for s in got], [False, True, False])
        self.assertEqual([s["expanded"] for s in got], ["false", "true", "false"])

    def test_blank_click_closes_menu(self):
        got = self.run_js('''click('.qnav-dot');click(c);console.log(JSON.stringify(state()));''')
        self.assertFalse(got["open"])
        self.assertEqual(got["expanded"], "false")

    def test_previous_and_next_close_menu_and_keep_question_jumps(self):
        got = self.run_js('''click('.qnav-dot');click('[data-q="-1"]');var a=state();
click('.qnav-dot');click('[data-q="1"]');console.log(JSON.stringify([a,state(),scrolls]));''')
        self.assertFalse(got[0]["open"])
        self.assertFalse(got[1]["open"])
        self.assertEqual(got[2], [30, 20])  # 紧接着点「下一问」：从刚去的第 1 问往下数，是第 2 问

    def phone(self, body):
        """窄屏、有状态行：导航住进状态行右端。"""
        return self.run_js("""matchMedia=q=>({matches:q.includes('max-width:700px')});document.body=document;
var top=document.querySelector('.main').appendChild(node('DIV',{class:'cp-top',id:'cp-top'}));top.hidden=true;top.appendChild(node('SPAN',{class:'cp-top-r'}));
var nav=()=>document.querySelector('.qj'),where=()=>nav().parentNode.className,label=()=>document.querySelector('.qnav-dot').textContent;qplace();""" + body)

    def test_phone_nav_lives_in_the_status_line_and_shows_where_you_are(self):
        got = self.phone("""var a=[where(),label(),top.hidden];matchMedia=()=>({matches:false});qfit();
console.log(JSON.stringify([a,[where(),label()],document.querySelectorAll('.qj').length]))""")
        self.assertEqual(got, [["cp-top-r", "3/3", False], ["cw qj-in", "•"], 1])

    def test_phone_nav_stays_in_the_chat_when_there_is_no_usable_status_line(self):
        got = self.phone("""document.querySelector('.main').appendChild(node('FORM',{id:'say',class:'say st-say-main'}));qplace();console.log(JSON.stringify(where()))""")
        self.assertEqual(got, "cw qj-in")

    def test_phone_page_classes_follow_the_nav(self):
        got = self.phone("""var m=document.querySelector('.main'),cw=document.querySelector('.cw'),out=[],see=()=>out.push([m.classList.contains('qtop-on'),cw.classList.contains('qj-in')]);m.id='main';
see();click('.qnav-dot');see();click('.qnav-dot');see();click('.qnav-dot');matchMedia=()=>({matches:false});qfit();see();click('.qnav-dot');see();console.log(JSON.stringify(out))""")
        self.assertEqual(got, [[False, False], [True, False], [False, False], [False, True], [False, True]])  # 只有住在状态行里展开才算

    def test_phone_steps_keep_the_row_open_and_fast_taps_count(self):
        got = self.phone("""c.scrollTop=5000;[-900,-600,-300].forEach((t,i)=>document.querySelectorAll('.b.me')[i].top=t);scrolls=[];
click('.qnav-dot');click('[data-q="-1"]');click('[data-q="-1"]');click('[data-q="-1"]');
var open=nav().classList.contains('qnav-open'),n=new Set(scrolls).size;c.listeners.touchmove.forEach(f=>f({}));
console.log(JSON.stringify([open,n,nav().classList.contains('qnav-open')]))""")
        self.assertEqual(got, [True, 3, False])  # 三下走了三问；滑动对话才收

    def test_phone_directory_is_a_sheet_and_closes(self):
        got = self.phone("""var out=[];for(const hit of ['.qds-bg','.qds-x','.qd button']){click('.qnav-dot');click('[data-q="d"]');
var s=document.querySelector('.qds');click('.qds-h');out.push([!!s,s.querySelectorAll('.qd button').length,!!document.querySelector('.qds')]);click(hit);out.push(!!document.querySelector('.qds'))}
click('[data-q="d"]');fire('keydown',c,{key:'Escape'});out.push(!!document.querySelector('.qds'));console.log(JSON.stringify(out))""")
        self.assertEqual(got, [[True, 3, True], False] * 3 + [False])

    def test_phone_count_includes_questions_older_than_the_directory(self):
        got = self.phone("""['a','b','c'].forEach((id,i)=>document.querySelectorAll('.b.me')[i].dataset.id=id);
QINDEX=[{id:'a',text:'一'},{id:'b',text:'二'},{id:'c',text:'三'}];QTOTAL=57;qcount(1,3);var a=label();click('.qnav-dot');click('[data-q="d"]');
console.log(JSON.stringify([a,document.querySelector('.qds-h small').textContent,document.querySelector('.qds .qd').style['--qo']]))""")
        self.assertEqual(got, ["56/57", "共 57 问，列出最近 3 问", 54])

    def test_phone_nav_does_not_move_into_a_status_line_the_page_hides(self):
        got = self.phone("""var a=where();getComputedStyle=e=>({display:e===top?'none':'block',getPropertyValue:()=>''});qplace();
console.log(JSON.stringify([a,where(),label()]))""")
        self.assertEqual(got, ["cp-top-r", "cw qj-in", "•"])

    def test_phone_step_after_another_jump_counts_from_there(self):
        got = self.phone("""c.scrollTop=5000;var b=document.querySelectorAll('.b.me');[-900,-600,-300].forEach((t,i)=>b[i].top=t);
click('[data-q="-1"]');click('[data-q="recent"]');[-1500,-700,10].forEach((t,i)=>b[i].top=t);scrolls=[];c.scrollTop=5000;click('[data-q="-1"]');console.log(JSON.stringify(scrolls))""")
        self.assertEqual(got, [5000 - 700 - 10])

    def test_phone_directory_closes_by_swipe_and_back(self):
        got = self.phone("""var swipes=[],pushed=[],pops=0;window.tnSwipe=(b,can,shut)=>swipes.push([b.className,can,shut]);window.tnLayer={push:f=>pushed.push(f),pop:()=>pops++};
var on=()=>!!document.querySelector('.qds'),out=[];click('[data-q="d"]');document.querySelector('.qds .qd').scrollTop=300;
out.push(swipes.map(s=>[s[0],s[1]()]));swipes[0][2]();out.push(on(),pops);click('[data-q="d"]');pushed[1]();out.push(on());console.log(JSON.stringify(out))""")
        self.assertEqual(got, [[["qds-h", True], ["qd", False]], False, 1, False])

    def test_phone_directory_marks_the_same_question_as_the_status_line(self):
        got = self.phone("""c.scrollTop=5000;click('[data-q="d"]');var b=[...document.querySelectorAll('.qds .qd button')];
console.log(JSON.stringify([label(),b.map(x=>x.classList.contains('cur'))]))""")
        self.assertEqual(got, ["3/3", [False, False, True]])

    def test_phone_nav_stays_put_while_the_keyboard_hides_the_status_line(self):
        got = self.phone("""document.body={classList:{contains:x=>x==='kb'}};getComputedStyle=e=>({display:e===top?'none':'block',getPropertyValue:()=>''});qplace();
console.log(JSON.stringify(where()))""")
        self.assertEqual(got, "cp-top-r")

    def test_remount_leaves_one_nav(self):
        got = self.phone("""mounts.forEach(f=>f());qplace();mounts.forEach(f=>f());qplace();console.log(JSON.stringify([document.querySelectorAll('.qj').length,where()]))""")
        self.assertEqual(got, [1, "cp-top-r"])

    def test_nav_icons_are_lines_not_emoji(self):
        self.assertNotRegex(JUMP_JS, "[↩☰]")
        for q in ('"-1"', '"1"', "recent", "d"):
            self.assertIn(f'.qj [data-q={q}]::before{{content:""', JUMP_CSS)

    def test_directory_closes_actions_and_item_still_jumps(self):
        got = self.run_js('''click('.qnav-dot');click('[data-q="d"]');var a=state();
click('.qd button');console.log(JSON.stringify([a,state(),scrolls]));''')
        self.assertFalse(got[0]["open"])
        self.assertTrue(got[0]["directory"])
        self.assertFalse(got[1]["directory"])
        self.assertEqual(got[2], [30])

    def test_qgo_settles_after_reflow_and_cancels_on_wheel(self):
        """历史气泡 content-visibility:auto 回流导致高度变化时，qgo 自动补校准落位；用户一旦滚轮立刻停止校准。"""
        got = self.run_js('''var rafs=[],ts=[];
globalThis.requestAnimationFrame=function(fn){rafs.push(fn);return rafs.length};
globalThis.cancelAnimationFrame=function(id){if(rafs[id-1])rafs[id-1]=null};
var origSetTimeout=globalThis.setTimeout;
globalThis.setTimeout=function(fn,ms){if(ms===40||ms===320){ts.push(fn);return ts.length}return origSetTimeout(fn,ms)};
c.clientHeight=400;c.scrollHeight=4000;
var target=qms()[0],shift=0;
target.getBoundingClientRect=function(){return {top:50+shift-c.scrollTop,bottom:90+shift-c.scrollTop}};
qgo(target);
var firstTop=c.scrollTop;
shift=320; // 模拟上方历史气泡回流增高 320px
while(ts.length)ts.shift()();
while(rafs.length){var fn=rafs.shift();if(fn)fn();}
var settledTop=c.scrollTop;
// 第二次跳转并在校准前触发 wheel，必须不再改 scrollTop
shift=0;c.scrollTop=100;
qgo(target);
var beforeWheel=c.scrollTop;
shift=200;
(c.listeners.wheel||[]).forEach(function(fn){fn()});
while(ts.length)ts.shift()();
while(rafs.length){var fn=rafs.shift();if(fn)fn();}
var afterWheel=c.scrollTop;
console.log(JSON.stringify({firstTop,settledTop,beforeWheel,afterWheel}));''')
        self.assertEqual(got["firstTop"], 40)
        self.assertEqual(got["settledTop"], 360)  # 50 + 320 - 10 精准收敛
        self.assertEqual(got["afterWheel"], got["beforeWheel"])  # 滚轮打断后不再抢滚动条

    def test_escape_keeps_existing_directory_close_behavior(self):
        got = self.run_js('''click('[data-q="d"]');fire('keydown',c,{key:'Escape'});
console.log(JSON.stringify(state()));''')
        self.assertFalse(got["directory"])

    def test_escape_closes_expanded_menu(self):
        got = self.run_js('''click('.qnav-dot');fire('keydown',c,{key:'Escape'});
console.log(JSON.stringify(state()));''')
        self.assertFalse(got["open"])
        self.assertEqual(got["expanded"], "false")

    def test_dot_closes_directory_and_opens_actions(self):
        got = self.run_js('''click('.qnav-dot');click('[data-q="d"]');var a=state();
click('.qnav-dot');console.log(JSON.stringify([a,state()]));''')
        self.assertTrue(got[0]["directory"])
        self.assertFalse(got[1]["directory"])
        self.assertTrue(got[1]["open"])
        self.assertEqual(got[1]["expanded"], "true")

    def test_open_directory_highlights_current_question(self):
        """≡ 展开的问题列表里，当前所在那一问高亮（顶到或越过视口顶部的最后一条）。"""
        got = self.run_js('''click('[data-q="d"]');
var on=[...document.querySelectorAll('.qd button')].map(b=>b.classList.contains('cur'));
console.log(JSON.stringify(on));''')
        self.assertEqual(got, [False, True, False])

    def test_current_question_follows_scroll(self):
        """列表开着时跟着滚：滚到下一问，高亮跟着走（不轮询，并进 180ms 滚动防抖里算）。"""
        got = self.run_js('''click('[data-q="d"]');
[...document.querySelectorAll('.b.me')][2].top=0;fire('scroll',c);tick(180);
console.log(JSON.stringify([...document.querySelectorAll('.qd button')].map(b=>b.classList.contains('cur'))));''')
        self.assertEqual(got, [False, False, True])

    def test_top_of_chat_still_marks_first_question(self):
        """滚到最顶上时第一条还没顶到边，也算当前问（否则打开目录一片空白没高亮）。"""
        got = self.run_js("""click('[data-q="d"]');
[...document.querySelectorAll('.b.me')].forEach((b,i)=>b.top=50+i*200);fire('scroll',c);tick(180);
console.log(JSON.stringify([...document.querySelectorAll('.qd button')].map(b=>b.classList.contains('cur'))));""")
        self.assertEqual(got, [True, False, False])

    def test_scroll_resets_180ms_restore_timer(self):
        got = self.run_js('''fire('scroll',c);var a=state();fire('scroll',c);
var active=[...timers.values()].map(x=>x.ms);tick(179);var b=state();tick(180);
console.log(JSON.stringify([a,b,state(),active]));''')
        self.assertTrue(got[0]["scrolling"])
        self.assertTrue(got[1]["scrolling"])
        self.assertFalse(got[2]["scrolling"])
        self.assertEqual(got[3], [180])

    def test_hover_data_round_text_and_attachments(self):
        """悬停一条刻度：第 N / 总数 轮 + 该轮用户消息（换行压成空格、超长截断）+ 附件数。"""
        got = self.run_js(r"""
var a=qms();
a[1].insertAdjacentHTML("beforeend",'<div class="shots"><a class="shot"></a><a class="shot"></a></div>');
a[1].querySelector(".in").textContent="第一行\n第二行 <b>不该当标签</b>";
var long=qms()[2];long.querySelector(".in").textContent="长".repeat(200);
console.log(JSON.stringify([qtips(1,a),qtips(2,a),qtips(0,a),qpaint(1,a)]));
""")
        self.assertEqual(got[0]["rown"], "第 2 / 3 轮")
        self.assertEqual(got[0]["text"], "第一行 第二行 <b>不该当标签</b>")  # 换行压成空格，标签原样
        self.assertEqual(got[0]["shots"], 2)  # 回形针数量 = 图片数
        self.assertEqual(len(got[1]["text"]), 121)  # 截断成 120 字 + 省略号
        self.assertTrue(got[1]["text"].endswith("…"))
        self.assertEqual(got[2]["shots"], 0)  # 没附件时浮层不显示回形针
        self.assertEqual(got[3]["rown"], "第 2 / 3 轮")  # 真写进浮层：用 textContent，不拼 HTML
        self.assertEqual(got[3]["text"], got[0]["text"])
        self.assertEqual(got[3]["shots"], 2)

    def test_rail_labels_are_escaped(self):
        got = self.run_js("""console.log(JSON.stringify([qesc('"><x'),qrown(0,1)]));""")
        self.assertEqual(got[0], "&quot;&gt;&lt;x")
        self.assertEqual(got[1], "第 1 / 1 轮")

    def test_rail_tracks_current_round_every_frame_not_after_debounce(self):
        """滚动中实时跟当前轮：scroll 里就排一帧，不用等 180ms 防抖；同一帧内多次滚动只算一次。"""
        got = self.run_js(r"""
rail(60);frames();
c.scrollTop=0;
var els=qms();els[0].top=0;els[1].top=700;els[2].top=1400;qbust();  // 三轮各差 700
qrailCur();  // 先同步一次，好对比滚动后的变化
var rs=[...document.querySelectorAll('.qrb button')];
c.scrollTop=500;  // 1/3 线落在 700：第 2 轮
fire('scroll',c);fire('scroll',c);fire('scroll',c);
var before=rs.findIndex(b=>b.classList.contains('cur'));
frames();
var after=rs.findIndex(b=>b.classList.contains('cur'));
console.log(JSON.stringify([before,after,rafQ.length]));
""")
        self.assertEqual(got[0], 0)  # 滚动前是第 1 轮
        self.assertEqual(got[1], 1)  # 一帧之后就跟到第 2 轮，没等防抖
        self.assertEqual(got[2], 0)  # 三次滚动只排了一帧

    def test_rail_gap_and_lengths_come_from_css_variables(self):
        """横线长短、间距都读 CSS 变量：预览页的调参滑杆改了变量，这里下一帧就跟着变，不用改代码。"""
        got = self.run_js("""
var r=document.querySelector('.qrb');
r.style.setProperty('--qr-gap','14px');qrail();
var a={fit:r.style.getPropertyValue('--qr-gap-fit'),gap:r.style.getPropertyValue('--qr-gap')};
r.style.setProperty('--qr-gap','6px');r.style.setProperty('--qr-len','30px');qrail();
console.log(JSON.stringify({a:a,b:{fit:r.style.getPropertyValue('--qr-gap-fit'),len:r.style.getPropertyValue('--qr-len')}}));
""")
        self.assertEqual(got["a"]["gap"], "14px")  # 用户设的间距原样留着
        self.assertEqual(got["a"]["fit"], "14px")  # 放得下就照用（没压缩）
        self.assertEqual(got["b"]["len"], "30px")
        self.assertTrue(got["b"]["fit"].endswith("px"))

    def test_rail_position_cache_is_reused_and_busted(self):
        """滚动里不逐条量位置：缓存命中就不再调 getBoundingClientRect；内容变了才重算。"""
        got = self.run_js(r"""
rail(60);frames();qbust();
var n=0;
var els=qms();els.forEach(e=>{var f=e.getBoundingClientRect;e.getBoundingClientRect=function(){n++;return f.apply(e)}});
qtops();var a=n;
scrollBy(120);fire('scroll',c);frames();var b=n;
qbust();qtops();var c=n;
console.log(JSON.stringify([a,b,c]));
""")
        self.assertGreater(got[0], 0)  # 首次要量一遍
        self.assertEqual(got[1], got[0])  # 滚动时缓存命中，没有再量
        self.assertGreater(got[2], got[1])  # 作废后才重新量

    def test_current_round_uses_one_third_line_and_snaps_at_bottom(self):
        """当前轮 = 顶部越过「视口顶 + 视口高 1/3」的最后一轮；滚到底强制最后一轮，滚到顶算第一轮。"""
        got = self.run_js(r"""
var t=[0,300,600,1500];
var a=qcurIdxIn(t,0,600,900);        // 顶部：第一条还没顶到线
var b=qcurIdxIn(t,400,600,600);      // 线在 600：top 600 那条刚压线算当前
var c2=qcurIdxIn(t,600,600,900);     // 同一位置但没到底
var d=qcurIdxIn(t,600,600,0);        // 到底：最后一轮
console.log(JSON.stringify([a,b,c2,d]));
""")
        self.assertEqual(got, [0, 2, 2, 3])

    def test_current_round_jumps_to_last_when_scrolled_to_bottom(self):
        """屏幕上正显示最后两轮时不能还亮着倒数第三条：到底就认最后一轮（距底 <8px）。"""
        got = self.run_js(r"""
rail(60);frames();
c.scrollTop=0;
var els=qms();els[0].top=0;els[1].top=700;els[2].top=1600;
c.scrollHeight=1800;c.clientHeight=600;  // 先定好内容高度再量：高度一变缓存就作废，量早了白量
qbust();qtops();  // 未滚动时量一遍，缓存的是内容坐标
var bs=[...document.querySelectorAll('.qrb button')];
c.scrollTop=500;fire('scroll',c);frames();var mid=bs.findIndex(b=>b.classList.contains('cur'));
c.scrollTop=800;fire('scroll',c);frames();var near2=bs.findIndex(b=>b.classList.contains('cur'));
c.scrollTop=1200;fire('scroll',c);frames();var end=bs.findIndex(b=>b.classList.contains('cur'));
console.log(JSON.stringify([mid,near2,end]));
""")
        self.assertEqual(got[0], 1)  # 1/3 线在 700：第 2 轮
        self.assertEqual(got[1], 1)  # 线还在最后一轮上面：仍是第 2 轮
        self.assertEqual(got[2], 2)  # 到底（距底 <8px）：强制最后一轮，不留在倒数第二

    def test_content_growth_busts_the_position_cache(self):
        """流式输出、图片加载、展开折叠都会让对话容器长高，缓存要跟着作废重算。"""
        got = self.run_js(r"""
rail(60);frames();qbust();
var n=0,els=qms();
els.forEach(e=>{var f=e.getBoundingClientRect;e.getBoundingClientRect=function(){n++;return f.apply(e)}});
qtops();var a=n;c._qnResize();qtops();var b=n;
console.log(JSON.stringify([a,b,typeof c._qnResize]));
""")
        self.assertGreater(got[0], 0)
        self.assertGreater(got[1], got[0])  # 容器尺寸变化后重新量
        self.assertEqual(got[2], "function")

    def test_hover_marks_tick_and_clears_on_leave(self):
        """悬停那条加 hov（CSS 里变亮变长），移开收掉，同时只留一条。"""
        got = self.run_js(r"""
rail(60);frames();
var bs=[...document.querySelectorAll('.qrb button')];
// 当前所在那条不受悬停影响（另有专门测试），这里挑两条「非当前」的来验悬停标记
var i0=bs.findIndex(x=>!x.classList.contains('cur')),i1=bs.findIndex((x,i)=>i!==i0&&!x.classList.contains('cur'));
qtipAt(bs[i0]);var a=bs.filter(b=>b.classList.contains('hov')).length;
qtipAt(bs[i1]);var b=bs.map(x=>x.classList.contains('hov'));
qtipOff();
console.log(JSON.stringify([a,b.filter(Boolean),b.map((v,i)=>i===i1?v:null).filter(v=>v!==null),bs.filter(x=>x.classList.contains('hov')).length]));
""")
        self.assertEqual(got[0], 1)
        self.assertEqual(got[1], [True])  # 点名的目标那条加上了
        self.assertEqual(got[2], [True])
        self.assertEqual(got[3], 0)  # 移开全收掉，同时只留一条

    def test_rail_marks_current_round_and_jumps_on_click(self):
        got = self.run_js("""
rail(60);
var r=document.querySelector(".qrb"),n=r.querySelectorAll("button").length;
var cur=r.querySelector(".qrb button.cur");
click(r.querySelectorAll("button")[2]);
console.log(JSON.stringify([n,!!cur,r.dataset.n,scrolls,document.querySelector(".qrt").hidden]));
""")
        self.assertEqual(got[0], 3)  # 一轮一条
        self.assertTrue(got[1])  # 有当前轮的标记
        self.assertEqual(got[2], "3")
        self.assertEqual(len(got[3]), 1)  # 点一下跳到那一轮
        self.assertTrue(got[4])  # 点完浮层收起

    def test_repeated_mount_is_closed_and_binds_each_chat_once(self):
        got = self.run_js('''click('.qnav-dot');fire('scroll',c);mounts.forEach(fn=>fn());
var a=state(),count=(c.listeners.scroll||[]).length;var old=c;old.parentNode.parentNode.remove();
chat();mounts.forEach(fn=>fn());console.log(JSON.stringify([a,state(),count,(c.listeners.scroll||[]).length,document.querySelectorAll('.qj').length]));''')
        self.assertFalse(got[0]["open"])
        self.assertFalse(got[0]["scrolling"])
        self.assertFalse(got[1]["open"])
        self.assertEqual(got[2:], [1, 1, 1])

    def test_list_page_without_a_session_does_not_ask_for_an_index(self):
        """列表页没选会话时取数地址是空号，别每次打开都发一个必然 404 的请求。"""
        got = self.run_js('''var asked=[];fetch=function(u){asked.push(u);return new Promise(function(){})};
FEED="/s//m";qloadIndex();FEED="/s/w1/m";qloadIndex();console.log(JSON.stringify(asked));''')
        self.assertEqual(got, ["/s/w1/m?qindex=1"])


    def test_rail_keeps_exactly_one_current_tick_across_polls(self):
        """长轮询每次都会跑一遍 qrail()：内容长高后连跑几次，当前轮只能有一条，且落在正确的那一轮。"""
        got = self.run_js(r"""
rail(60);frames();
c.scrollHeight=9000;c.clientHeight=600;c.scrollTop=0;
var els=qms();els.forEach(function(e,i){e.top=i*700});qbust();
hooks.forEach(f=>f());  // 长轮询一轮
var a=[...document.querySelectorAll('.qrb button')].map(b=>b.classList.contains('cur'));
c.scrollTop=1200;els.forEach(function(e){e.top-=1200});  // 滚到第 3 轮
c.scrollHeight=12000;  // 图片加载完，内容长高
hooks.forEach(f=>f());hooks.forEach(f=>f());hooks.forEach(f=>f());
var on=[...document.querySelectorAll('.qrb button')].map(b=>b.classList.contains('cur'));
console.log(JSON.stringify([a,on]));
""")
        self.assertEqual(got[0], [True, False, False])  # 在最顶上：第一条，旧的高亮已摘掉
        self.assertEqual(got[1], [False, False, True])  # 长高后重算，落回第 3 轮，旧的摘掉了
        self.assertEqual(sum(got[1]), 1)  # 连跑三次 poll 也只有一条

    def test_resize_observer_follows_the_new_chat_after_remount(self):
        """切会话（重新 mount）后 ResizeObserver 要盯新 .cw：窄屏起步再变宽，新容器照样出刻度条。"""
        got = self.run_js(r"""
rail(16);
var first=document.querySelector('.cw');
var a={lw:first.classList.contains('lw'),watched:roWatched.length,isFirst:roWatched.every(t=>t===first)};
first.parentNode.remove();  // 丢掉旧会话的 .main
chat();  // 换一个会话：新的 .cw
var second=document.querySelector('.cw');
mounts.forEach(fn=>fn());
rail(60);  // 窗口变宽
var b={lw:second.classList.contains('lw'),watched:roWatched.length,isSecond:roWatched.every(t=>t===second),
 rail:second.querySelectorAll('.qrb button').length};
console.log(JSON.stringify([a,b]));
""")
        self.assertTrue(got[0]["isFirst"])  # 首次挂载盯着第一个 .cw
        self.assertEqual(got[0]["watched"], 1)
        self.assertFalse(got[0]["lw"])  # 窄屏没刻度条
        self.assertTrue(got[1]["isSecond"])  # 切会话后改成盯新 .cw，旧的不再盯
        self.assertEqual(got[1]["watched"], 1)
        self.assertTrue(got[1]["lw"])  # 变宽后新容器出刻度条
        self.assertEqual(got[1]["rail"], 3)

    def test_hover_hit_zone_maps_y_to_nearest_tick(self):
        """整条竖带都是感应区：鼠标离那根 1.5px 的线还差半格也照样反应，按 y 取最近那条。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),bs=[...r.querySelectorAll('button')];
r.getBoundingClientRect=()=>({top:100,bottom:500,left:20,right:40,width:20,height:400});
bs.forEach((b,i)=>{b.getBoundingClientRect=()=>({top:100+i*20,bottom:102+i*20,left:20,right:40,width:20,height:2})});
QG=null;
fire('mousemove',document,{clientX:30,clientY:109});frames();  // 离第 1 条还差半格
var a={hov:QHOV,near:QNEAR,tip:!document.querySelector('.qrt').hidden};
fire('mousemove',document,{clientX:30,clientY:148});frames();  // 第 3 条附近
var b={hov:QHOV};
fire('mousemove',document,{clientX:30,clientY:145});frames();  // 最后一条上方几像素
var c={hov:QHOV};
console.log(JSON.stringify([a,b,c]));
""")
        self.assertEqual(got[0]["hov"], 0)  # 半格以内就算命中第一条
        self.assertEqual(got[0]["near"], 1)  # 在感应区里：完全放大
        self.assertTrue(got[0]["tip"])  # 浮层也出来了
        self.assertEqual(got[1]["hov"], 2)
        self.assertEqual(got[2]["hov"], 2)  # 夹在两端，不会越界

    def test_dock_neighbours_scale_by_distance(self):
        """像 Dock 那样：悬停那条最长，上下邻按 75%/50%/25% 递减，其余不动长；走 scaleX 不改布局。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),bs=[...r.querySelectorAll('button')];
r.getBoundingClientRect=()=>({top:100,bottom:500,left:20,right:40,width:20,height:400});
bs.forEach((b,i)=>{b.getBoundingClientRect=()=>({top:100+i*20,bottom:102+i*20,left:20,right:40,width:20,height:2})});
bs.forEach(b=>b.classList.remove('cur'));  // 先去掉当前轮的高亮，好比较基准长度
QG=null;
fire('mousemove',document,{clientX:30,clientY:121});frames();  // 正对第 2 条（i=1）
var qs=bs.map(b=>+(b.style.getPropertyValue('--qs')||1));
console.log(JSON.stringify(qs));
""")
        self.assertEqual(len(got), 3)
        self.assertAlmostEqual(got[1], 33 / 13, places=2)  # 悬停那条缩放到 --qr-len-hov（最长那档）
        for nb in (0, 2):  # 上下两个邻居：按 75% 的增量递减，像放大镜那样对称
            self.assertAlmostEqual(got[nb], 1 + (33 / 13 - 1) * 0.75, places=2)

    def test_current_tick_ignores_dock_and_near_prewarm(self):
        """当前所在那条不受悬停的任何影响：邻居放大、靠近预放大、正对它悬停，长度和颜色/亮度一律不变，浮层照弹。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),bs=[...r.querySelectorAll('button')];
r.getBoundingClientRect=()=>({top:100,bottom:500,left:20,right:40,width:20,height:400});
bs.forEach((x,i)=>{x.getBoundingClientRect=()=>({top:100+i*20,bottom:102+i*20,left:20,right:40,width:20,height:2})});
var cur=bs.find(x=>x.classList.contains('cur')),ci=+cur.dataset.i;
var nb=ci<bs.length-1?ci+1:ci-1;  // 取它旁边那一条（当前所在可能正好是第一/最后一条）
var qs=()=>+(cur.style.getPropertyValue('--qs')||1);
QG=null;  // 位置是自己塞的，丢掉挂载时量的那份几何
var OUT=[];  // 别用 c/d/a/b 当变量名：c 是页面里的对话列，写掉它整个脚本就静止了
fire('mousemove',document,{clientX:30,clientY:100+nb*20+1});frames();  // 悬停它旁边那格
OUT.push({qs:qs(),hov:cur.classList.contains('hov')});
fire('mousemove',document,{clientX:53.5,clientY:100+ci*20+1});frames();  // 在靠近区（感应区右缘外 0.5px），纵向正对它
OUT.push({qs:qs(),hov:cur.classList.contains('hov'),near:+QNEAR.toFixed(2),hovIdx:QHOV,pick:ci});
fire('mousemove',document,{clientX:30,clientY:100+ci*20+1});frames();  // 正对着它
OUT.push({qs:+qs().toFixed(2),hov:cur.classList.contains('hov'),tip:!document.querySelector('.qrt').hidden});
fire('mousemove',document,{clientX:200,clientY:0});frames();  // 离开
OUT.push({qs:qs(),hov:cur.classList.contains('hov')});
console.log(JSON.stringify(OUT));
""")
        self.assertEqual(got[0]["qs"], 1)  # 旁边那条被悬停时，当前所在不被邻居放大带起来
        self.assertFalse(got[0]["hov"])  # 也不点亮
        self.assertEqual(got[1]["qs"], 1)  # 在靠近区同样不作用在它身上
        self.assertFalse(got[1]["hov"])  # 也不点亮
        self.assertGreater(got[1]["near"], 0)  # 确认这时真的在靠近区里
        self.assertEqual(got[1]["hovIdx"], got[1]["pick"])  # 靠近区里它是最靠近的那条，只是不被点亮
        self.assertEqual(got[2]["qs"], 1)  # 正对它也不长长：当前所在一律保持自己的长度
        self.assertFalse(got[2]["hov"])  # 也不加悬停色：当前所在不受悬停的任何影响
        self.assertTrue(got[2]["tip"])  # 浮层照弹
        self.assertEqual(got[3]["qs"], 1)  # 离开后还是当前所在长
        self.assertFalse(got[3]["hov"])

    def test_near_zone_prewarms_and_leave_restores(self):
        """横向正好在感应区右缘外 1px 时刚刚开始预热（QNEARX=1）；再远就立刻复原、浮层收起。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),bs=[...r.querySelectorAll('button')];
r.getBoundingClientRect=()=>({top:100,bottom:500,left:20,right:40,width:20,height:400});
bs.forEach((b,i)=>{b.getBoundingClientRect=()=>({top:100+i*20,bottom:102+i*20,left:20,right:40,width:20,height:2})});
QG=null;
qtipOff();
fire('mousemove',document,{clientX:53.5,clientY:121});frames();  // 感应区右缘（53）外 0.5px：刚处 1px 阈值内
var a={near:+QNEAR.toFixed(2),hov:QHOV,tip:!document.querySelector('.qrt').hidden,
  qs:+bs[1].style.getPropertyValue('--qs')};
fire('mousemove',document,{clientX:56,clientY:121});frames();  // 外 3px，超出 1px 余量
var b={near:QNEAR,hov:QHOV,tip:!document.querySelector('.qrt').hidden,
  hovCls:bs.some(x=>x.classList.contains('hov')),qs:bs.map(x=>+(x.style.getPropertyValue('--qs')||1))};
fire('mousemove',document,{clientX:200,clientY:121});frames();  // 横向远远超出
var d={near:QNEAR,hov:QHOV,tip:!document.querySelector('.qrt').hidden};
console.log(JSON.stringify([a,b,d]));
""")
        self.assertGreater(got[0]["near"], 0)  # 1px 阈值内还有点预热
        self.assertAlmostEqual(got[0]["near"], 0.5, places=2)  # 1 - 0.5/1，正好是阈值边缘
        self.assertEqual(got[0]["hov"], 1)  # 取最近那条
        self.assertFalse(got[0]["tip"])  # 还没进感应区就不弹浮层
        self.assertLess(got[0]["qs"], 33 / 13)  # 远没到完全放大
        self.assertEqual(got[1]["near"], 0)  # 3px 外就复原
        self.assertEqual(got[1]["hov"], -1)
        self.assertFalse(got[1]["tip"])
        self.assertFalse(got[1]["hovCls"])  # 高亮也收掉
        self.assertTrue(all(abs(q - 1) < 1e-6 for q in got[1]["qs"]))  # 全部缩回原样
        self.assertEqual(got[2]["near"], 0)
        self.assertEqual(got[2]["hov"], -1)

    def test_reduced_motion_keeps_highlight_without_scaling(self):
        """关了动效就只高亮、不放大邻居，也不给任何 --qs（静止的跳变更碍眼）。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),bs=[...r.querySelectorAll('button')];
r.getBoundingClientRect=()=>({top:100,bottom:500,left:20,right:40,width:20,height:400});
bs.forEach((b,i)=>{b.getBoundingClientRect=()=>({top:100+i*20,bottom:102+i*20,left:20,right:40,width:20,height:2})});
calmMotion=true;QG=null;
fire('mousemove',document,{clientX:30,clientY:121});frames();
var a={hov:HOV(),tip:!document.querySelector('.qrt').hidden,
  qs:bs.map(b=>b.style.getPropertyValue('--qs')).filter(Boolean).length};
calmMotion=false;
console.log(JSON.stringify(a));
function HOV(){return bs.findIndex(b=>b.classList.contains('hov'))}
""")
        self.assertEqual(got["hov"], 1)  # 高亮照旧
        self.assertTrue(got["tip"])  # 浮层照旧
        self.assertEqual(got["qs"], 0)  # 但不缩放

    def test_rail_gap_follows_slider_and_non_decreasing(self):
        """滑杆调大间距，实际步长跟着变大（放得下时 1:1），绝不因为「拖大反而变挤」而反向缩。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb');r.clientHeight=400;  // 三条约 400px 高，怎么拖都放得下
function fit(g){r.style['--qr-gap']=g+'px';qrail();return parseFloat(r.style['--qr-gap-fit'])}
console.log(JSON.stringify([fit(6),fit(10),fit(14),fit(20),fit(6)]));
""")
        self.assertEqual(got, [6, 10, 14, 20, 6])  # 放得下就照滑杆，来回来去都不粘

    def test_rail_gap_compresses_evenly_when_it_does_not_fit(self):
        """放不下才压缩：按可用高度均分，压完相邻间距相等、不超过滑杆值，也不会压成一小团。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),n=r.querySelectorAll('button').length;
r.clientHeight=60;  // 可用 36px 分给三条：每格 12px，间隙 10px
r.style['--qr-gap']='20px';qrail();
var a=r.style['--qr-gap-fit'];
r.style['--qr-gap']='6px';qrail();
var b=r.style['--qr-gap-fit'];
console.log(JSON.stringify([n,a,b]));
""")
        self.assertEqual(got[0], 3)
        self.assertAlmostEqual(float(got[1][:-2]), 10, places=1)  # 36/3 - 线高 2
        self.assertLessEqual(float(got[1][:-2]), 20)  # 压缩值不超过滑杆值
        self.assertEqual(got[2], "6px")  # 本来就放得下的间距原样保留

    def test_rail_gap_does_not_collapse_when_rail_is_hidden_or_unmeasured(self):
        """刻度条还没显示（量到 0 高）时不能把间距算成 0——那会把几十条压成一小团。"""
        got = self.run_js(r"""
rail(16);frames();  // 左侧空白不够，刻度条没显示，clientHeight 是 0
var r=document.querySelector('.qrb');r.clientHeight=0;
r.style['--qr-gap']='20px';qrail();
console.log(JSON.stringify([r.style['--qr-gap-fit'],document.querySelectorAll('.qrb button').length]));
""")
        self.assertGreater(float(got[0][:-2]), 0)  # 退回父层高度算，仍是有间隙的值

    def test_mousemove_is_throttled_to_one_frame(self):
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),bs=[...r.querySelectorAll('button')];
r.getBoundingClientRect=()=>({top:100,bottom:500,left:20,right:40,width:20,height:400});
bs.forEach((b,i)=>{b.getBoundingClientRect=()=>({top:100+i*20,bottom:102+i*20,left:20,right:40,width:20,height:2})});
QG=null;
fire('mousemove',document,{clientX:30,clientY:121});
fire('mousemove',document,{clientX:31,clientY:122});
fire('mousemove',document,{clientX:32,clientY:123});
var queued=rafQ.length;frames();
console.log(JSON.stringify([queued,QHOV]));
""")
        self.assertEqual(got[0], 1)  # 三次移动只排一帧
        self.assertEqual(got[1], 1)

    def test_hit_zone_hugs_rail_and_does_not_cover_gutter(self):
        """感应区就是刻度条那一条（宽度＝悬停最长那条，左右不外扩），不盖住左侧空白；点它跳到最近那条。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),bs=[...r.querySelectorAll('button')];
r.getBoundingClientRect=()=>({top:100,bottom:500,left:20,right:40,width:20,height:400});
bs.forEach((b,i)=>{b.getBoundingClientRect=()=>({top:100+i*20,bottom:102+i*20,left:20,right:40,width:20,height:2})});
qhitZone();
var h=document.querySelector('.qhit');
var geo={left:h.style.left,width:h.style.width,top:h.style.top,height:h.style.height,hidden:h.hidden};
fire('mousemove',document,{clientX:30,clientY:141});frames();
click('.qhit');
console.log(JSON.stringify([geo,scrolls.length>0]));
""")
        self.assertEqual(got[0]["left"], "20px")  # 左缘就从刻度条自己开始，不再往左扩
        self.assertEqual(got[0]["width"], "33px")  # 宽度正好＝悬停最长那条
        self.assertEqual(got[0]["top"], "91px")  # 第一条上方半格
        self.assertEqual(got[0]["height"], "60px")  # 到下一条下方半格：3 条 × 20px 的格高
        self.assertFalse(got[0]["hidden"])
        self.assertTrue(got[1])  # 点感应区就跳过去

    def test_wide_gutter_far_right_of_rail_does_not_trigger(self):
        """左侧空白很宽时，扫过空白右侧不再弹浮层、也不放大；纵向仍在的预热不受影响。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),bs=[...r.querySelectorAll('button')];
r.getBoundingClientRect=()=>({top:100,bottom:500,left:20,right:40,width:20,height:400});
bs.forEach((b,i)=>{b.getBoundingClientRect=()=>({top:100+i*20,bottom:102+i*20,left:20,right:40,width:20,height:2})});
qtipOff();  // 假 DOM 里 HTML 上的 hidden 不会同步成节点属性，先收一次浮层再判「没弹」
QG=null;
// 感应区右缘 = 刻度条左缘 20 + 悬停长 33 = 53
fire('mousemove',document,{clientX:100,clientY:121});frames();  // 刻度条右缘外 47px
var OUT=[{hov:QHOV,near:QNEAR,tip:!document.querySelector('.qrt').hidden,
  qs:bs.map(b=>+(b.style.getPropertyValue('--qs')||1))}];
fire('mousemove',document,{clientX:56,clientY:121});frames();  // 外 3px，已在 1px 余量之外
OUT.push({hov:QHOV,near:QNEAR,tip:!document.querySelector('.qrt').hidden});
fire('mousemove',document,{clientX:53.5,clientY:121});frames();  // 外 0.5px：预热仍然有
OUT.push({hov:QHOV,near:+QNEAR.toFixed(3),tip:!document.querySelector('.qrt').hidden});
console.log(JSON.stringify(OUT));
""")
        self.assertEqual(got[0]["hov"], -1)  # 47px 外：不算感应区
        self.assertEqual(got[0]["near"], 0)
        self.assertFalse(got[0]["tip"])
        self.assertTrue(all(abs(q - 1) < 1e-6 for q in got[0]["qs"]))  # 一条都不放大
        self.assertEqual(got[1]["hov"], -1)  # 3px 也在 1px 余量外
        self.assertEqual(got[1]["near"], 0)
        self.assertEqual(got[2]["hov"], 1)  # 1px 阈值内：靠近预放大仍然有
        self.assertGreater(got[2]["near"], 0)
        self.assertFalse(got[2]["tip"])  # 但还没进感应区

    def test_near_zone_vertical_reach_stays_16px(self):
        """纵向余量 16px：鼠标在刻度条正上方/正下方 16px 内还提前预热，再多就不再吃了。"""
        got = self.run_js(r"""
rail(60);frames();
var r=document.querySelector('.qrb'),bs=[...r.querySelectorAll('button')];
r.getBoundingClientRect=()=>({top:100,bottom:500,left:20,right:40,width:20,height:400});
bs.forEach((b,i)=>{b.getBoundingClientRect=()=>({top:100+i*20,bottom:102+i*20,left:20,right:40,width:20,height:2})});
QG=null;
fire('mousemove',document,{clientX:30,clientY:76});frames();  // 第一条上缘（90）上方 14px：在 16px 内
var a={near:+QNEAR.toFixed(2),hov:QHOV,tip:!document.querySelector('.qrt').hidden};
fire('mousemove',document,{clientX:30,clientY:31});frames();  // 上方 59px：早在 16px 之外
var b={hov:QHOV,near:QNEAR,tip:!document.querySelector('.qrt').hidden};
fire('mousemove',document,{clientX:30,clientY:161});frames();  // 最后一条（148）下方 13px：仍在 16px 内
var d={hov:QHOV,near:+QNEAR.toFixed(2),tip:!document.querySelector('.qrt').hidden};
console.log(JSON.stringify([a,b,d]));
""")
        self.assertGreater(got[0]["near"], 0)  # 上方 14px 仍预热
        self.assertEqual(got[0]["hov"], 0)  # 取最近那条
        self.assertFalse(got[0]["tip"])
        self.assertEqual(got[1]["near"], 0)  # 上方 59px 不再预热
        self.assertEqual(got[1]["hov"], -1)
        self.assertGreater(got[2]["near"], 0)  # 下缘外 13px 同样预热
        self.assertEqual(got[2]["hov"], 2)

class TestJump(unittest.TestCase):
    def test_script_has_jump_dir_keys_and_turns(self):
        js = ui.JS
        for s in ('data-q="-1"', 'data-q="1"', 'data-q="d"', "提问目录", '"ArrowUp"', "e.altKey", "qhi"):
            self.assertIn(s, js)
        self.assertIn(".qd", ui.CSS)

    def test_directory_current_item_shares_the_scroll_debounce(self):
        """目录展开时的高亮跟着滚动走，但并进同一个 180ms 防抖：别每来一个 scroll 事件就对所有按钮切 class。"""
        js = JUMP_JS
        body = js[js.index("c._qnavScroll=function()"):js.index('c.addEventListener("scroll"')]
        self.assertEqual(body.count("clearTimeout(qnavTimer)"), 1)  # 一个计时器，不是两套
        self.assertIn("},180)", body)  # 高亮更新在防抖回调里
        self.assertIn("qcur()", body)

    def test_directory_lists_user_messages_only(self):
        self.assertIn('querySelectorAll(".b.me")', ui.JS)  # 目录和跳转只认用户气泡

    def test_keys_listed(self):
        self.assertTrue(any(k[0] == "jq" and "⌥" in k[1] for k in keys.KEYS))

    def test_wide_left_gutter_shows_tick_rail(self):
        """宽屏左侧空白够（脚本加 lw）就用竖排刻度条，原来那组胶囊按钮只在窄屏/空白不够时出场。"""
        css = re.sub(r"\s+", "", JUMP_CSS)
        self.assertIn(".cw.lw>.qrb{display:flex}", css)
        self.assertIn(".cw.lw>.qj{display:none}", css)
        self.assertRegex(css, r"\.qrb\{[^}]*position:absolute")  # 只定位，不占中栏宽度
        self.assertNotIn("grid-column", css)
        self.assertNotIn("@container", css)
        self.assertIn(".qrbbutton.cur::before", css)  # 当前那轮更长更亮
        cur = css.split(".qrbbutton.cur::before")[1].split("}")[0]
        self.assertIn("width:var(--qr-len-cur)", cur)  # 当前所在单独一档长度，滑杆才拖得动
        self.assertIn("background:var(--acc)", cur)  # 强调色，跟着当前配色走，不写死白色
        hov = css.split(".qrbbutton.hov::before")[1].split("}")[0]
        self.assertIn("oklch(fromvar(--acc)min(1,calc(l+.14))ch)", hov)  # 悬停把同一强调色提亮
        self.assertIn("background:var(--acc)", hov)  # 相对色不支持时退回强调色
        self.assertIn("--qr-len-hov:33px}", css)  # 悬停最长那档也是变量
        self.assertIn("transition:transform.18scubic-bezier(.2,.8,.2,1),background.18s", css)  # Dock 式流动
        self.assertIn("prefers-reduced-motion:reduce){.qrbbutton::before{transition:none}", css)
        self.assertIn("pointer-events:none", css.split(".qrbbutton{")[1].split("}")[0])  # 线自己不接指针
        self.assertIn(".qhit{display:none", css)  # 透明感应区
        self.assertIn(".cw.lw>.qhit{display:block}", css)  # 只在刻度条出现时才有
        self.assertIn(".chat>.b.qhi:not(#_q){content-visibility:visible}", css)  # 历史气泡高亮不被 content-visibility:auto 裁成尖角
        self.assertIn(".b.ai.qhi{border-radius:var(--r)}", css)
        self.assertIn("qgoCancel", JUMP_JS)  # 跳转后分帧校准且用户滚轮/触屏可打断
        base = css.split(".qrbbutton::before")[1].split("}")[0]
        self.assertIn("width:var(--qr-len)", base)  # 普通横线长度也是变量
        # 变长不走 width（会引起布局），走 --qs 的 scaleX，脚本按「离最近那条多远」写值
        self.assertIn("transform:scaleX(var(--qs,1))", base)
        self.assertIn("transform-origin:left", base)
        self.assertIn("transition:transform.18scubic-bezier(.2,.8,.2,1)", base)  # 像 Dock 那样由短变长
        rail = css.split(".qrb{display:none")[1].split("}")[0]
        self.assertIn("width:max(var(--qr-len),var(--qr-len-cur),var(--qr-len-hov))", rail)  # 跟着最长那条自适应
        self.assertIn(".cw{--qr-gap:20px;--qr-len:13px;--qr-len-cur:19px;--qr-len-hov:33px}", css)  # 默认值放父层
        self.assertIn("gap:var(--qr-gap-fit,var(--qr-gap))", rail)  # 放不下时才用压缩值
        self.assertIn("color-mix(insrgb,var(--mute)55%,transparent)", base)  # 默认只是弱化色
        self.assertNotIn("#fff", css.split(".qrt")[0])  # 刻度条不写死颜色
        self.assertRegex(css, r"\.qrt\{[^}]*position:fixed")  # 悬停浮层浮着，不挤内容
        self.assertIn("pointer-events:none", css.split(".qrt")[1].split("}")[0])
        for var in ("--faint", "--mute", "--fg", "--line", "--card", "--acc", "--fz-s", "--fz-xs"):
            self.assertIn(f"var({var})", css)  # 只用现有变量，深浅色都跟着走
        for line in ("上一问", "下一问", "目录"):
            self.assertIn(line, JUMP_JS)  # 窄屏胶囊按钮一字未动

    def test_rail_takes_over_only_when_gutter_is_48px(self):
        self.assertIn("railSide().left>=qneed()", JUMP_JS)  # 空白不够退回右下角原样
        self.assertIn("return Math.max(a,b,c)+16", JUMP_JS)  # 阈值按最长那档横线现算，不写死 48px
        js = JUMP_JS
        self.assertIn('w.classList.toggle("lw"', js)
        # 轮次/语义/首尾 id 都没变就不重铺：满 20 轮窗口滑动时长度和 mark 都不变，只能靠 id 认出来
        self.assertIn('sig=a.length+"|"+a.map(function(e){return (e.id||"")+":"+qmark(e)})', js)
        self.assertIn('--qr-gap', js)  # 默认 6px 间距，轮数多了等比压缩，整列不超过视口
        self.assertIn("qavail()/n", js)  # 放不下按可用高度均分，不是拿间距硬减（会算出负数压成一团）
        self.assertNotIn("(n-1)*want", js)
        self.assertIn('setProperty("--qr-gap-fit"', js)  # 压缩值单独一个变量，不覆盖用户设的 --qr-gap
        self.assertIn("requestAnimationFrame(qrailTick)", js)  # 滚动里 rAF 节流，每帧最多算一次
        self.assertIn("if(k===qcurAt)return", js)  # 只动变化的那两条 class
        self.assertIn("if(QTOPS&&QSH===sh&&QCW===cw&&QTOPS.length===ls.length)return QTOPS", js)  # 位置缓存，滚动时不逐条量
        self.assertIn("qbust()", js)  # 内容/尺寸变化才重算
        self.assertIn("var m=(lo+hi)>>1", js)  # 二分查找
        self.assertIn("qtipOff()},180)", js)  # 收浮层仍走 180ms 防抖
        self.assertIn('c.addEventListener("load",c._qnResize,true)', js)  # 图片加载完补算一次
        self.assertIn("c._qnResize=function(){qbust();qrailSoon()}", js)

    def test_mobile_dot_layout_is_scoped_and_floats_clear_of_text(self):
        css = re.sub(r"\s+", "", JUMP_CSS)
        self.assertIn("@media(max-width:700px)", css)
        self.assertRegex(css, r"\.qnav-dot[^{}]*\{[^{}]*width:32px")
        self.assertRegex(css, r"\.qnav-dot[^{}]*\{[^{}]*height:32px")
        self.assertNotRegex(css, r"\.chat\{padding-right")  # 正文两侧一样宽，不为按钮单让一边
        self.assertIn(".cw.qj-in{padding-bottom:48px}", css)  # 按钮落在正文底下的空带里
        self.assertIn(".qnav-actions", css)
        self.assertIn(".qnav-scrolling", css)

    def test_qindex_renders_all_turns_and_loads_unloaded_turn_on_click(self):
        """首屏只有末尾 3 条提问时，QINDEX 仍让左侧刻度条铺出全部 6 轮；点击未加载的第 1 轮自动调 loadUntil 并滚动到位。"""
        if not NODE:
            self.skipTest("没有 node")
        script = r'''
var loadedId="", FEED="/s/w1/m";
function loadUntil(tid, done){
  loadedId=tid;
  var b=node("DIV",{class:"b me","data-id":tid,"data-t":"11:00"});
  b.top=-400;b.appendChild(node("DIV",{class:"in"})).textContent="更早提问0";
  c.children.unshift(b);b.parentNode=c;
  done(b);
}
c.querySelectorAll(".b.me").forEach(function(b,i){b.setAttribute("data-id","dom"+i)});
QINDEX=[
  {id:"old0",text:"更早提问0",t:"11:00",shots:1},
  {id:"old1",text:"更早提问1",t:"11:05",shots:0},
  {id:"dom0",text:"提问0",t:"12:00",shots:0},
  {id:"dom1",text:"提问1",t:"12:01",shots:0},
  {id:"dom2",text:"提问2",t:"12:02",shots:0},
];
rail(60);qrail();
var ticks=document.querySelectorAll(".qrb button");
var tip0=qtips(0, qlist());
fire("click", ticks[0]);
console.log(JSON.stringify({count:ticks.length, tip0:tip0, loadedId:loadedId, scrolled:scrolls.length>0}));
'''
        res = subprocess.run([NODE, "-e", SETUP + JUMP_JS + "\nmounts.forEach(fn=>fn());\n" + script],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        self.assertEqual(got["count"], 5)
        self.assertEqual(got["tip0"], {"rown": "第 1 / 5 轮", "text": "更早提问0", "shots": 1, "mark": ""})
        self.assertEqual(got["loadedId"], "old0")
        self.assertTrue(got["scrolled"])

@unittest.skipUnless(NODE, "没有 node")
class TestJumpOrder(unittest.TestCase):
    """QINDEX 只含后端最近 20 轮，DOM 里可能还有更老/更新的提问：合并后必须严格按真实时间排。"""

    def run_js(self, script):
        result = subprocess.run([NODE, "-e", SETUP + JUMP_JS +
                                 "\nmounts.forEach(fn=>fn());\n" + script],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    ADD = r'''
function add(id,t,text,top){var at={"class":"b me","data-t":t};if(id)at["data-id"]=id;
 var b=c.appendChild(node("DIV",at));b.top=top;b.appendChild(node("DIV",{"class":"in"})).textContent=text;return b}
function ids(){return qlist().map(function(x){return x.id})}
function mono(t){for(var i=1;i<t.length;i++)if(t[i]<t[i-1])return false;return true}
function ticks(){return [].slice.call(document.querySelectorAll('.qrb button'))}
'''

    def test_old_questions_before_the_index_stay_on_top(self):
        """DOM 里有早于 QINDEX[0] 的老提问时，它排最上面（第 1 轮），不能掉到最下面。"""
        got = self.run_js(self.ADD + r'''
c.children=[];c.scrollHeight=3000;c.clientHeight=600;
add("old0","11:00","更早的老提问",0);
add("dom0","12:00","提问0",400);
add("dom1","12:01","提问1",800);
QINDEX=[{id:"dom0",text:"提问0",t:"12:00",shots:0,mark:""},
 {id:"dom1",text:"提问1",t:"12:01",shots:0,mark:""},
 {id:"dom2",text:"提问2",t:"12:02",shots:0,mark:""}];
rail(60);qbust();qrail();
var ls=ids(),t=qtops();
c.scrollTop=2400;  // 滚到底
fire('scroll',c);frames();
var bs=ticks(),cur=bs.findIndex(function(b){return b.classList.contains('cur')});
var aim=qaim();
console.log(JSON.stringify({ls:ls,t:t,mono:mono(t),n:bs.length,cur:cur,aim:aim.id,aimi:aim.i,
 rown0:qtips(0,qlist()).rown,rownLast:qtips(ls.length-1,qlist()).rown}));
''')
        self.assertEqual(got["ls"], ["old0", "dom0", "dom1", "dom2"])  # 严格旧到新
        self.assertTrue(got["mono"], got["t"])  # qtops 单调非降，二分查找才站得住
        self.assertEqual(got["n"], 4)
        self.assertEqual(got["rown0"], "第 1 / 4 轮")  # 老提问就是第 1 轮
        self.assertEqual(got["cur"], 3)  # 滚到底高亮最新一条
        self.assertEqual(got["rownLast"], "第 4 / 4 轮")
        self.assertEqual(got["aim"], "dom2")  # 一键「最近一问」指向最新
        self.assertEqual(got["aimi"], 3)

    def test_old_and_new_bubbles_wrap_the_index_in_time_order(self):
        """DOM 同时有更老的提问和更新的提问（含无 id 的乐观气泡）：老的排前、新的排后。"""
        got = self.run_js(self.ADD + r'''
c.children=[];c.scrollHeight=3000;c.clientHeight=600;
add("old0","11:00","更早的老提问",0);
add("dom0","12:00","提问0",300);
add("dom1","12:01","提问1",600);
add("","12:10","刚发还没回 id",900);
add("new2","12:11","用户又说一句",1200);
QINDEX=[{id:"dom0",text:"提问0",t:"12:00",shots:0,mark:""},
 {id:"dom1",text:"提问1",t:"12:01",shots:0,mark:""}];
rail(60);qbust();qrail();
var ls=ids(),ls2=qlist(),t=qtops();
console.log(JSON.stringify({ls:ls,t:t,mono:mono(t),els:ls2.map(function(x){return (x.el&&x.el.dataset.t)||""}),
 rown0:qtips(0,ls2).rown,rownLast:qtips(ls2.length-1,ls2).rown,aim:qaim().id}));
''')
        self.assertEqual(got["ls"], ["old0", "dom0", "dom1", "", "new2"])
        self.assertEqual(got["els"], ["11:00", "12:00", "12:01", "12:10", "12:11"])  # 每轮绑的还是自己那条
        self.assertTrue(got["mono"], got["t"])
        self.assertEqual(got["rown0"], "第 1 / 5 轮")
        self.assertEqual(got["rownLast"], "第 5 / 5 轮")
        self.assertEqual(got["aim"], "new2")  # 最新一问排最后

    def test_rail_refreshes_when_the_twenty_turn_window_slides(self):
        """满 20 轮窗口滑动：长度和 mark 都不变、只有首尾 id 变了，刻度条也必须重铺且末尾是最新一问。"""
        got = self.run_js(self.ADD + r'''
c.children=[];
function win(from){var a=[];for(var i=from;i<from+20;i++)a.push({id:"q"+i,text:"提问"+i,t:"12:00",shots:0,mark:""});
 return a}
QINDEX=win(0);rail(60);qrail();
var bs0=ticks();bs0[0]._staleMark=1;
var a={n:bs0.length,last:bs0[bs0.length-1].getAttribute('aria-label'),sig:document.querySelector('.qrb').dataset.m};
QINDEX=win(1);  // 末尾往后滑一轮：长度还是 20，mark 全是空
qrail();
var bs1=ticks(),ls=qlist();
console.log(JSON.stringify({a:a,n:bs1.length,rerendered:bs1[0]!==bs0[0]&&!bs1[0]._staleMark,
 last:bs1[bs1.length-1].getAttribute('aria-label'),sig:document.querySelector('.qrb').dataset.m,
 newest:ls[ls.length-1].id,aim:qaim().id}));
''')
        self.assertEqual(got["a"]["n"], 20)
        self.assertEqual(got["a"]["last"], "第 20 / 20 轮")
        self.assertEqual(got["n"], 20)
        self.assertTrue(got["rerendered"], "窗口滑动后刻度条没重铺")  # id 进了签名，才认得出换了人
        self.assertNotEqual(got["sig"], got["a"]["sig"])
        self.assertEqual(got["last"], "第 20 / 20 轮")
        self.assertEqual(got["newest"], "q20")
        self.assertEqual(got["aim"], "q20")  # 末尾是最新一问

    def test_no_overlap_falls_back_to_index_first(self):
        """DOM 与索引一条都对不上时无法判断先后：退回「索引在前、DOM 接后」，并保证不丢项、不重排内部顺序。

        这是刻意的兜底（不是时间排序）：索引覆盖最近 20 轮，DOM 只增不减，正常情况下总会有交集；
        真对不上说明索引和 DOM 不是同一批内容，硬按 data-t 排会被跨天/跨会话的时间骗，所以宁可按已知的一侧优先。
        """
        got = self.run_js(self.ADD + r'''
c.children=[];c.scrollHeight=3000;c.clientHeight=600;
add("x0","09:00","翻出来的老提问",0);
add("x1","09:05","另一条老提问",300);
QINDEX=[{id:"i0",text:"索引0",t:"12:00",shots:0,mark:""},
 {id:"i1",text:"索引1",t:"12:01",shots:0,mark:""}];
rail(60);qbust();qrail();
var ls=ids(),t=qtops(),ls2=qlist();
console.log(JSON.stringify({ls:ls,mono:mono(t),n:ticks().length,
 rown0:qtips(0,ls2).rown,rownLast:qtips(ls2.length-1,ls2).rown,aim:qaim().id}));
''')
        self.assertEqual(got["ls"], ["i0", "i1", "x0", "x1"])  # 兜底顺序，且两侧内部顺序都不打乱
        self.assertTrue(got["mono"], "qtops 不单调")
        self.assertEqual(got["rown0"], "第 1 / 4 轮")
        self.assertEqual(got["rownLast"], "第 4 / 4 轮")
        self.assertEqual(got["aim"], "x1")  # 兜底时末尾仍是 DOM 最后一条


if __name__ == "__main__":
    unittest.main()
