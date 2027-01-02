"""机器人对话输入框上方的「提议新规矩」确认条。

规矩和笔记的查看与编辑已并入机器人资料卡（profile_ui.py）；确认条在没有会话列表的页面（右侧展开的）也要有，单独一段。"""
import html

from . import memo

CSS = """
.bma{box-sizing:border-box;margin:4px var(--col) 6px;padding:10px 14px 12px;border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card);color:var(--fg);font:400 var(--fz-s)/1.5 var(--sans)}.bma[hidden]{display:none}
.bma small{display:block;color:var(--mute);font-size:var(--fz-xs)}.bma p{margin:2px 0 0;overflow-wrap:anywhere}.bma textarea{display:block;width:100%;box-sizing:border-box;margin:6px 0 0;padding:7px 10px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg);color:var(--fg);font:400 var(--fz-s)/1.5 var(--sans);resize:vertical}
.bma-b{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}.bma-b button{min-height:32px;padding:5px 13px;border:0;border-radius:var(--r-sm);background:color-mix(in srgb,var(--fg) 8%,var(--card));color:var(--fg);font:500 var(--fz-s)/1.35 var(--sans);cursor:pointer}.bma-b button:hover{background:color-mix(in srgb,var(--fg) 14%,var(--card))}
.bma-b .pri{background:var(--fg);color:var(--bg);font-weight:600}.bma-b .pri:hover{background:color-mix(in srgb,var(--fg) 86%,var(--bg))}.bma-b button:disabled{opacity:.45;cursor:default}.bma :is(button,textarea):focus-visible{outline:2px solid var(--fg);outline-offset:1px}.bma .bad{color:var(--old)}
@media (max-width:899px),(pointer:coarse){.bma-b button{min-height:40px}.bma textarea{font-size:16px}}
"""

ASK_JS = r"""
// 机器人提了一条规矩：输入框上方问一句，点了才算。data 是 /bots/mentions 顺带回来的
var btMemoAsk=(function(){var who="",bot="",name="",rows=[],busy=false,err="",edit=null,done={},drawn="";
function box(){var b=$("bmAsk");return b&&b.dataset.pane===P?b:null}
function left(){return who===P?rows.filter(function(r){return !done[bot+r.n]}):[]}
function draw(force){var b=box(),l=left(),r=l[0],key=JSON.stringify([l,busy,err,edit!==null]);if(!b||!force&&key===drawn&&b.childNodes.length)return;drawn=key;
var stick=typeof gap==="function"&&gap()<=80;b.hidden=!r;if(!r){b.innerHTML="";return}
b.innerHTML="<small>它想记成规矩"+(l.length>1?"（还有 "+(l.length-1)+" 条）":"")+"，你点了才算</small>"+(edit!==null?'<textarea rows="2" maxlength="__LONG__" aria-label="改这条规矩">'+esc(edit)+"</textarea>":"<p>"+esc(r.text)+"</p>")+(err?'<p class="bad" role="alert">'+esc(err)+"</p>":"")
+'<div class="bma-b"><button type="button" class="pri" data-bma="yes">记下</button>'+(edit!==null?'<button type="button" data-bma="back">取消</button>':'<button type="button" data-bma="edit">改一改</button><button type="button" data-bma="no">不用</button>')+"</div>";
b.querySelectorAll("button").forEach(function(x){x.disabled=busy});if(stick)down(false)}
function send(op,r,text){var b=bot;busy=true;err="";draw(true);fetch("/bots/memo",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify({id:b,name:name,op:op,n:r.n,text:text||""})})
.then(function(x){return x.json().catch(function(){return{}}).then(function(d){if(x.ok){done[b+r.n]=1;edit=null}else err=d.error||"没记成，请重试"})},function(){err="网络断了，不确定记上没有，请刷新看看"}).then(function(){busy=false;draw(true)})}
document.addEventListener("click",function(e){var k=e.target.closest&&e.target.closest("[data-bma]"),b=box(),r=left()[0],t;if(!k||!b||!r||busy)return;k=k.dataset.bma;t=b.querySelector("textarea");
if(k==="edit"){edit=r.text;draw(true);t=b.querySelector("textarea");t.focus();t.setSelectionRange(t.value.length,t.value.length)}else if(k==="back"){edit=null;err="";draw(true)}else if(t&&!t.value.trim()){edit="";err="写点内容再记，或者点取消";draw(true)}else{if(t)edit=t.value;send(k==="yes"?"ask_yes":"ask_no",r,t?t.value:"")}});
document.addEventListener("input",function(e){if(e.target.closest&&e.target.closest("#bmAsk textarea"))edit=e.target.value});
mounts.push(function(){draw(true)});
return function(p,d){if(p!==who||(d.id||"")!==bot){edit=null;err=""}var top=left()[0];who=p;bot=d.id||"";name=d.bot||"";rows=d.asks||[];var now=left()[0];if(edit!==null&&(!now||!top||now.n!==top.n))edit=null;draw()}})();
"""


def chat_notice(pane, data, tok, guest):
    """先占个位置，是不是机器人、有没有要问的由脚本填。"""
    return f'<section class="bma" id="bmAsk" data-pane="{html.escape(pane["id"], quote=True)}" aria-label="它想记的规矩" hidden></section>' if tok and not guest else ""


def ask_js():
    return ASK_JS.replace("__LONG__", str(memo.LONG))
