"""mirror_ledger_page.py — 台账页 `/ledger`（整页）与 `/ledger/m`（片段 JSON）。

数据来自 `mirror_ledger_data`（只读台账）；布局沿用既有页面惯例：`TOKENS` 主题变量 +
`mirror_nav.CSS` 导航 + 顶部 `.bar`，最后 `mirror_settings.inject()` 注入外观/设置。
标题用 `mirror_ledger_title_ui` 的布局样式，编号列只读。
"""
import html
import json
from urllib.parse import quote, urlsplit

import tower_app.features.web.core.mirror_nav as mirror_nav
import tower_app.features.web.core.mirror_settings as mirror_settings
import tower_plugins.hub.web_ledger.mirror_ledger_data as data
import tower_app.features.web.core.mirror_title_css as title_ui
from tower_app.features.web.core import mirror_plugins as plugins
from tower_app.features.web.core.ui_theme import TOKENS
from tower_app.features.web.core import mirror_ledger_views as views
from tower_plugins.hub.web_ledger import mirror_ledger_parked as parked

E = html.escape

STATE_LABEL = {"running": "在跑", "awaiting": "等你定", "parked": "停放", "closed": "已关"}

CSS = TOKENS + mirror_nav.CSS + title_ui.CSS + views.CSS + """
.bar{position:sticky;top:0;z-index:5;background:var(--bg);display:flex;align-items:center;gap:4px;min-height:calc(52px + env(safe-area-inset-top));padding:env(safe-area-inset-top) 12px 0 16px;border-bottom:1px solid var(--line)}
.ttl{flex:1;font:600 var(--fz-t)/1 var(--sans)}
.lg-q{display:flex;gap:8px;margin-bottom:12px}
.lg-q input{flex:1;min-width:0;font:inherit;color:var(--fg);background:var(--sunk);border:1px solid var(--line);border-radius:var(--r);padding:8px 12px}
.lg-note{color:var(--faint);font-size:var(--fz-s);margin:0 0 10px}
.lg ul{list-style:none;margin:0;padding:0}
.lg li{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;padding:10px 0;border-bottom:1px solid var(--line)}
.lg-id{grid-row:1/3;align-self:start;color:var(--mute);font:600 var(--fz-s)/1.6 var(--mono,monospace);white-space:nowrap}
.lg-hd{display:flex;align-items:center;gap:2px;min-width:0}
.lg-tx{font-weight:600;overflow-wrap:anywhere}
.lg-note-tx{color:var(--mute);font-size:var(--fz-s);overflow-wrap:anywhere;white-space:pre-wrap}
.lg-en{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:4px;font-size:var(--fz-s);color:var(--faint)}
.lg-st{border:1px solid var(--line);border-radius:999px;padding:1px 8px}
.lg-src{border:1px solid var(--line);border-radius:999px;padding:1px 8px;color:var(--mute)}
.lg-lc{color:var(--faint)}.lg-lc.w1{color:var(--wait)}.lg-lc.w2{color:var(--old)}
.lg-st[data-s=awaiting]{color:var(--wait);border-color:currentColor}
.lg-st[data-s=closed]{color:var(--faint)}
.lg-st[data-s=running]{color:var(--run);border-color:currentColor}
.lg-en a{color:var(--acc,var(--fg));text-decoration:none;border-bottom:1px solid var(--line)}
.lg-fin{margin-top:16px}.lg-fin summary{color:var(--mute);font-size:var(--fz-s);cursor:pointer}
.lg-err{color:var(--old);white-space:pre-wrap;overflow-wrap:anywhere}
[hidden]{display:none!important}
"""


def _title_cell(row):
    """标题列：纯展示。标题改名入口已下线，这里不再带可点身份属性。"""
    return f'<div class="lg-hd"><span class="lg-tx">{E(row["title"]) or "（无标题）"}</span></div>'


def _cost_chips(row):
    """在线的线显示「启动 27h」「消费 ≈$71」（读 line-cost.json 缓存；没采到就省略，已关/停放不显示）。"""
    d = plugins.ask("quota.line_cost_of", row["id"], row["created"], default=None, safe=True) if row["state"] not in ("closed", "parked") else None
    if not d:
        return ""
    got = plugins.ask("quota.line_cost_pieces", d, default=None, safe=True)
    if not got:
        return ""
    age, cost, lvl, tip = got
    cls = f"lg-lc w{lvl}" if lvl else "lg-lc"
    t = E(tip, quote=True)
    return (f'<span class="{cls}" title="{t}">启动 {E(age)}</span>'
            f'<span class="{cls}" title="{t}">消费 {E(cost)}</span>')


def _li(row):
    state = row["state"] or "running"
    label = STATE_LABEL.get(state, state)
    awaiting = f' · 在等：{E(row["awaiting"][:40])}' if row["awaiting"] else ""
    note = (f'<div class="lg-note-tx">{E(row["note"])}</div>' if row["note"]
            else '<div class="lg-note-tx lg-empty">—（未填）</div>')
    source = data.open_source(row)
    src = f'<span class="lg-src">开线来源：{E(source)}</span>' if source else \
        '<span class="lg-src lg-empty">开线来源：未登记</span>'
    pane = row["pane"]
    link = (f'<a href="/s/{quote(pane, safe="")}">打开会话 {E(pane)}</a>' if pane
            else '<span class="lg-empty">无会话</span>')
    return (f'<li data-row-id="{E(str(row["id"]))}"><span class="lg-id">#{E(str(row["id"]))}</span>'
            f'<div>{_title_cell(row)}{note}</div>'
            f'<div class="lg-en"><span class="lg-st" data-s="{E(state)}">{E(label)}</span>{awaiting}{_cost_chips(row)}{src}{link}</div></li>')


def body(rows=None, view="active"):
    got = data.load() if rows is None else {"ok": True, "error": "", "tasks": []}
    rows = data.rows(got.get("tasks")) if rows is None else rows
    if not got["ok"]:
        return f'<p class="lg-err">台账读不到：{E(got["error"])}</p>'
    rows = [r for r in rows if (r["state"] == "closed" if view == "closed"
                                else r["state"] not in ("closed", "parked"))]
    content = "".join(_li(r) for r in rows) or '<li class="lg-empty">这个视图还没有任务线</li>'
    return f'<ul>{content}</ul>'



def get(path, csrf=""):
    view = views.selected(path)
    if view == "parked":
        return parked.get(path, csrf), "text/html; charset=utf-8"
    if urlsplit(path).path == "/ledger/m":
        return json.dumps({"html": body(view=view)}, ensure_ascii=False), "application/json"
    page = ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">'
            f'<title>台账</title><style>{CSS}</style></head>'
            f'<body class="tn-pad" data-csrf="{E(csrf)}">'
            f'<header class="bar">{mirror_nav.head("/ledger")}<b class="ttl">台账</b></header>'
            f'<main class="lg-wrap lg">{views.tabs(path)}<div class="lg-q"><input id="lg-q" type="search" placeholder="过滤标题 / 编号 / 说明" autocomplete="off"></div>'
            f'<p class="lg-note" id="lg-note"></p><div id="lg-list">{body(view=view)}</div></main>'
            f'{FILTER_JS.replace("/ledger/m", views.url(path, view, "/ledger/m"))}</body></html>')
    return mirror_settings.inject(page), "text/html; charset=utf-8"


FILTER_JS = """<script>(function(){
var q=document.getElementById("lg-q"),list=document.getElementById("lg-list"),note=document.getElementById("lg-note");
function run(){
var v=(q.value||"").trim().toLowerCase(),shown=0;
list.querySelectorAll("li[data-row-id]").forEach(function(li){
var hit=!v||li.textContent.toLowerCase().indexOf(v)>=0;li.hidden=!hit;if(hit)shown++});
var fins=list.querySelectorAll(".lg-fin");if(v)fins.forEach(function(f){f.open=true});
note.textContent=v?(shown?("匹配 "+shown+" 条"):"没有匹配的线"):"";
}
if(q){q.addEventListener("input",run);run()}
document.addEventListener("visibilitychange",function(){
if(document.hidden)return;
fetch("/ledger/m",{credentials:"same-origin",cache:"no-store"}).then(function(r){return r.json()})
.then(function(j){if(j&&j.html!=null){list.innerHTML=j.html;run()}}).catch(function(){})});
})()</script>"""
