"""设置里的「AI 工具」：自动认出这台电脑装了哪几家、登没登、herdr 里开着几条会话。只看不改；打开这一栏时现取 GET /ai-tools。"""
import json

from tower_app.features.sessions import ai_state
from tower_app.features.web.home.mirror_agent_icons import icon

PANEL = ('<div id="aiSet"><h4>AI 工具</h4><p class="ait-note">Tower 自带这几家的接入，自动认出装没装、登没登，不用自己开关。</p><div id="aiHerdr"></div><ul id="aiList"></ul>'
         '<p class="ait-foot"><span id="aiMsg" role="status"></span><button type="button" class="ait-b" id="aiAgain">重新检查</button></p></div>')

CSS = """#aiSet .ait-note{margin:0 0 14px;font-size:13px;line-height:1.6;color:var(--mute)}#aiSet ul{margin:0;padding:0;list-style:none;border:1px solid var(--line);border-radius:var(--r);background:var(--card)}#aiSet ul:empty,#aiHerdr:empty{display:none}
.ait{display:flex;align-items:center;gap:14px;min-height:62px;padding:10px 14px}.ait+.ait{border-top:1px solid var(--line)}.ait-ic{flex:none;width:22px;height:22px;background:var(--fg);-webkit-mask:var(--m) center/contain no-repeat;mask:var(--m) center/contain no-repeat}
.ait-tx{flex:1;min-width:0}.ait-tx b{display:block;font-size:14px;font-weight:600}.ait-tx small{display:block;font-size:13px;line-height:1.5;color:var(--mute);overflow-wrap:anywhere}.ait-tx code{padding:1px 6px;border-radius:var(--r-sm);background:var(--sunk);font:12px var(--mono);user-select:all}
.ait-st{flex:none;display:flex;align-items:center;gap:7px;font-size:13px;color:var(--mute)}.ait-st::before{content:"";width:8px;height:8px;border-radius:50%;background:var(--idle)}.ait-st[data-s=ok]::before{background:var(--run)}.ait-st[data-s=bad]{color:var(--old)}.ait-st[data-s=bad]::before{background:var(--old)}
.ait.no .ait-ic,.ait.no b{opacity:.5}#aiHerdr{margin-bottom:14px;border:1px solid var(--line);border-radius:var(--r);background:var(--card)}
.ait-b{display:inline-flex;align-items:center;height:32px;padding:0 13px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--card);color:var(--fg);font:500 13px var(--sans);text-decoration:none;cursor:pointer}.ait-b:hover{background:var(--sel)}.ait-b:disabled{opacity:.5;cursor:default}
.ait-foot{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:14px 0 0;font-size:13px;color:var(--mute)}@media(max-width:899px){.ait-b{height:40px}}"""

JS = r"""<script>(function(){if(window.__tnAiTools)return;window.__tnAiTools=1;
var busy=false;
function $(id){return document.getElementById(id)}
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e}
function row(tag,name,note,mark,word,extra){var r=el(tag,'ait'),t=el('div','ait-tx'),s=el('small');t.appendChild(el('b','',name));note.forEach(function(x){s.appendChild(typeof x==='string'?document.createTextNode(x):x)});if(note.length)t.appendChild(s);r.appendChild(t);
if(extra)r.appendChild(extra);else{var st=el('span','ait-st',word);st.dataset.s=mark;r.appendChild(st)}return r}
function guide(url){if(!/^https:\/\//.test(url))return null;var a=el('a','ait-b','怎么装');a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a}
function paint(data){var h=$('aiHerdr'),list=$('aiList');if(!list)return;h.replaceChildren();list.replaceChildren();
var words={on:['ok','在运行',['会话都从它这里自动认出来']],off:['bad','没在运行',['在终端里运行 ',el('code','','herdr'),' 就能看到会话']],missing:['','没装',['Tower 要靠它才能看到会话']]}[data.herdr];
h.appendChild(row('div','herdr',words[2],words[0],words[1],data.herdr==='missing'?guide('https://herdr.dev'):null));
data.tools.forEach(function(one){var note=[],mark='',word='没装',extra=null;
if(!one.installed){extra=guide(one.guide);if(extra)note.push('这台电脑没装')}
else{note.push(one.count?'正开着 '+one.count+' 条会话':'现在没有开着的会话');
if(one.login===true){mark='ok';word='已登录'}else if(one.login===false){mark='bad';word='没登录';if(one.how)note=['在终端里运行 ',el('code','',one.how),' 登录']}else word='登录状态查不到'}
if(one.trouble)note.push(' · 最近一次出错：'+one.trouble);
var r=row('li',one.name,note,mark,word,extra);if(!one.installed)r.classList.add('no');
if(one.icon){var i=el('i','ait-ic');i.style.setProperty('--m','url("'+one.icon+'")');r.insertBefore(i,r.firstChild)}list.appendChild(r)})}
function load(again){if(busy||!$('aiList'))return;busy=true;$('aiAgain').disabled=true;$('aiMsg').textContent='正在检查…';
fetch('/ai-tools'+(again?'?fresh=1':''),{credentials:'same-origin',cache:'no-store'}).then(function(r){if(!r.ok)throw Error();return r.json()}).then(function(d){paint(d);$('aiMsg').textContent=''}).catch(function(){$('aiMsg').textContent='没查到，请再点一次'}).then(function(){busy=false;var b=$('aiAgain');if(b)b.disabled=false})}
document.addEventListener('click',function(e){var t=e.target;if(!t.closest)return;if(t.closest('#aiAgain'))load(true);else if(t.closest('#stg .stg-tab[data-cat="ai"]')||t.closest('#tnSet')&&document.querySelector('#stg .stg-tab[data-cat="ai"][aria-selected="true"]'))load()})
})()</script>"""


def listing(fresh=False):
    data = ai_state.state(fresh)
    return json.dumps({**data, "tools": [{**one, "icon": icon(one["key"]) or ""} for one in data["tools"]]}, ensure_ascii=False)
