"""mirror_backlog_ui.py — 待办事项页 /todo：顶上输入框随手记，下面未完成在前、已完成折在后；勾选、删除都 POST /todo。
GET /todo/m 返回列表片段（回到页面时刷新，别处改了文件也能看到）。数据读写在 mirror_backlog。"""
import datetime, html, json
from urllib.parse import quote

import tower_app.features.web.core.mirror_nav as mirror_nav
import tower_app.features.web.core.mirror_plugins as mirror_plugins
import tower_app.features.web.core.mirror_settings as mirror_settings
import tower_app.features.web.core.mirror_ui_ask as ask_ui
from tower_plugins.todo import mirror_backlog as todo
from tower_plugins.todo import mirror_ui_todo_edit as editor_ui
from tower_app.features.web.core.ui_theme import TOKENS

E = html.escape
_ALARM = '<svg class="rm-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 1.5M5 3 2 6M22 6l-3-3M6.38 18.7 4 21M17.64 18.67 20 21"/></svg>'


def _li(i, done, text):
    detail = mirror_plugins.ask("remind.details", text, default=None, safe=True)
    content = detail["text"] if detail else text
    at, pane = (detail.get("at", ""), detail.get("pane", "")) if detail else ("", "")
    badge = link = ""
    if at:
        when = datetime.datetime.fromtimestamp(at)
        day = when.date()
        today = datetime.date.today()
        label = "今天" if day == today else "明天" if day == today + datetime.timedelta(days=1) else when.strftime("%m-%d")
        badge = f'<span class="td-remind">{_ALARM} {label} {when:%H:%M}</span>'
    if pane:
        title = f'#{detail["task"]}' if detail.get("task") else "会话"
        link = f'<a class="td-session" href="/s/{quote(pane, safe="")}">{E(title)}</a>'
    return (f'<li class="{"dn" if done else ""}" data-i="{i}" data-t="{E(text)}" data-edit-text="{E(content)}" data-at="{at}" data-pane="{E(pane)}">'
            f'<button type="button" class="ck" data-op="{"undo" if done else "done"}" aria-label="{"改回未完成" if done else "标完成"}"></button>'
            f'<span class="tx">{E(content)}</span>{badge}{link}'
            '<button type="button" class="td-edit" data-op="edit" aria-label="修改待办">改</button>'
            '<button type="button" class="rm" data-op="del" aria-label="删除">×</button></li>')


def body():
    its = todo.items()
    open_, done = [x for x in its if not x[1]], [x for x in its if x[1]]
    ul = "".join(_li(*x) for x in open_) or '<li class="empty">还没有待办，上面写一条</li>'
    fin = f'<details class="fin"><summary>已完成 {len(done)}</summary><ul>{"".join(_li(*x) for x in done)}</ul></details>' if done else ""
    return f'<ul>{ul}</ul>{fin}'


def post(d):
    """POST /todo 的 body -> (code, json 文本)。"""
    if not isinstance(d, dict) or not isinstance(d.get("t", ""), str):
        return 400, "bad request"
    if d.get("op") == "edit":
        if set(d) - {"op", "i", "t", "text", "at", "pane"} or not all(isinstance(d.get(k, ""), str) for k in ("text", "at", "pane")):
            return 400, "bad request"
        got = mirror_plugins.ask("remind.edit_todo", d.get("i"), d.get("t", ""), d.get("text", ""), d.get("at", ""), d.get("pane", ""), default=None, safe=True)
        ok = todo.edit_plain(d.get("i"), d.get("t", ""), d.get("text", "")) if got is None else bool(got)
    else:
        if set(d) - {"op", "i", "t"}:
            return 400, "bad request"
        ok = todo.change(d.get("op"), d.get("i"), d.get("t", ""))
    return (200 if ok else 409), json.dumps({"html": body()}, ensure_ascii=False)


CSS = TOKENS + mirror_nav.CSS + editor_ui.CSS + ask_ui.CSS + """
.bar{position:sticky;top:0;z-index:5;background:var(--bg);display:flex;align-items:center;gap:4px;min-height:calc(52px + env(safe-area-inset-top));padding:env(safe-area-inset-top) 12px 0 16px;border-bottom:1px solid var(--line)}
.ttl{flex:1;font:600 var(--fz-t)/1 var(--sans)}
.td{max-width:760px;padding:14px 16px calc(32px + env(safe-area-inset-bottom))}
.add{display:flex;gap:8px;margin-bottom:14px}.add textarea{flex:1;min-width:0;font:inherit;color:var(--fg);background:var(--sunk);border:1px solid var(--line);border-radius:var(--r);padding:8px 12px;resize:none;height:44px}
.add button{font:inherit;font-weight:600;border:0;border-radius:var(--r);padding:0 18px;background:var(--btn);color:var(--acc-fg);cursor:pointer}
.td ul{list-style:none;margin:0;padding:0}.td li{display:flex;align-items:flex-start;gap:10px;padding:9px 0;border-bottom:1px solid var(--line)}
.tx{flex:1;min-width:0;overflow-wrap:anywhere;white-space:pre-wrap}.empty{color:var(--faint)}
.ck{flex:none;width:20px;height:20px;margin-top:3px;border:1.5px solid var(--faint);border-radius:50%;background:none;cursor:pointer;padding:0}
.dn .ck{background:var(--faint);border-color:var(--faint)}.dn .tx{color:var(--faint);text-decoration:line-through}
.rm{flex:none;border:0;background:none;color:var(--faint);font-size:20px;line-height:1;cursor:pointer;padding:2px 4px}.rm:hover{color:var(--old)}
.fin{margin-top:18px}.fin summary{color:var(--mute);font-size:var(--fz-s);cursor:pointer}"""

JS = "<script>(function(){" + ask_ui.JS + """
var L=document.getElementById("tl"),f=document.getElementById("ta"),tok=document.body.dataset.csrf;
function go(d){return fetch("/todo",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify(d)})
.then(function(r){return r.json().catch(function(){return{}}).then(function(j){if(j.html!=null)L.innerHTML=j.html;return r.status})})}
function add(){var t=f.value.trim();if(!t)return;go({op:"add",t:t}).then(function(code){if(code===200)f.value=""})}
document.getElementById("tb").addEventListener("click",add);
f.addEventListener("keydown",function(e){if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();add()}});
L.addEventListener("click",function(e){var b=e.target.closest("[data-op]");if(!b||b.dataset.op==="edit")return;var li=b.closest("li");
var d={op:b.dataset.op,i:+li.dataset.i,t:li.dataset.t};if(d.op!=="del"){go(d);return}
if(li.classList.contains("dn")){drop(d,b);return}
towerAsk({title:"删掉这条待办？",detail:li.dataset.editText,note:li.dataset.at*1000>Date.now()?"它的定时提醒也会一起取消。":""},
[{label:"取消"},{label:"删掉",value:"del",tone:"danger"}]).then(function(yes){if(yes)drop(d,b)})});
/* 没等到明确答复就不说「没有删掉」；等结果时按钮先停用，免得连点成两次。 */
function drop(d,b){b.disabled=true;go(d).catch(function(){return 0}).then(function(code){b.disabled=false;if(code===200)return;
if(!code||code>=500)reload();
towerAsk(code===409?{title:"没有删掉",note:"这条刚在别处改过，列表已更新，请重新点删除。"}:code>=400&&code<500?{title:"没有删掉",note:"页面可能放太久了，刷新后再试。"}
:{title:"不确定删掉没有",note:"没等到结果。先看看列表里还在不在，再决定要不要删。"},[{label:"知道了"}])})}
function reload(){fetch("/todo/m",{credentials:"same-origin"}).then(function(r){return r.json()}).then(function(j){L.innerHTML=j.html}).catch(function(){})}
document.addEventListener("visibilitychange",function(){if(!document.hidden)reload()})
})()</script>"""


def get(path, csrf=""):
    if path == "/todo/m":
        return json.dumps({"html": body()}, ensure_ascii=False), "application/json"
    page = ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">'
            f'<title>待办事项</title><style>{CSS}</style></head><body class="tn-pad" data-csrf="{E(csrf)}">'
            f'<header class="bar">{mirror_nav.head("/todo")}<b class="ttl">待办事项</b></header><main class="td">'
            '<div class="add"><textarea id="ta" placeholder="记一条想法，回车添加" maxlength="500"></textarea><button type="button" id="tb">添加</button></div>'
            f'<div id="tl">{body()}</div></main>{JS}{editor_ui.JS}</body></html>')
    return mirror_settings.inject(page), "text/html; charset=utf-8"
