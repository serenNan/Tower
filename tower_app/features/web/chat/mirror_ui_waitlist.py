"""mirror_ui_waitlist.py — 「待你指示」：会话页中间栏（.cw）右上角一个圆形按钮（z 高于左侧轮次条 .qrb）（数字=件数），点开弹出列表；
不占左栏。数据见 line_status.waitlist，随会话页长轮询的 d.waitlist / d.wlcount / d.wlhot 更新；点一项复用 go() 切会话。
.cw 在切会话时整块重画，按钮节点在 mounts 里挂回去（同一个节点，开合与筛选状态不丢）。
每行前面是紧急标签图标（总管在台账 quadrant 分配：q1 急 / q4 稍后 / 其余普通），图标取 Lucide（ISC 许可）原样路径；
按紧急程度分三层（急/普通/稍后，空层不显示）；弹层顶部「全部/工作/个人」筛选；只有弹框（选择题/权限框阻断）按钮才标红；弹层半透明。
聊天栏顶部那行入口带全部候选（见 recommend，底序不含人工标签），前端按激活分类 + 人工档位现算露哪一个（wlPicks），点名称直达那个会话。点台账线的图标弹出「急/普通/稍后」，人工改写回台账（POST /ledger/tag），改完行当场挪到新层并重挑入口（不等 feed）。
⌘U 直达当前推荐，⌘⇧U 打开/收起弹层并选中第一项，↑↓ 选、Enter 进、Tab / ⇧Tab 切全部/工作/个人、Esc 关（光标在输入框里不抢方向键）。
图标走一份隐藏 sprite + <use>，每行只带引用，长轮询包不随行数重复整段 SVG。
其他页面的圆钮见 core/mirror_ui_waitlist_global.py：复用这里的 render/data、LIST_CSS 与 CORE 脚本（跳转 wlGo、令牌 wlTok 由各页自己给）。"""
import html
import json
from urllib.parse import quote

ON = False  # 停用中：右上角只留通知铃铛。清单、会话名直达、⌘U / ⌘⇧U 和设置里的「会话跳转」都不出，代码留着；改成 True 全部恢复。Mac 菜单栏的 items/counts 不受影响
E = html.escape
_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{}</svg>'
_PATH = {  # lucide-static@0.460.0：flame / circle-dot / clock
    "urgent": ('<path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"/>'),
    "normal": ('<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="1"/>'),
    "later": ('<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>'),
}
ICON = {k: _SVG.format(f'<use href="#wli-{k}"/>') for k in _PATH}
SPRITE = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true">'
          + "".join(f'<symbol id="wli-{k}" viewBox="0 0 24 24">{v}</symbol>' for k, v in _PATH.items()) + "</svg>")
TAG_LABEL = {"urgent": "急", "normal": "普通", "later": "稍后"}
HUBS = (("all", "全部"), ("work", "工作"), ("personal", "个人"))


def age_text(m):
    """停了多少分钟 -> 「刚停 / 7 分钟 / 5 小时」；算不出给空串（原生端直接用，口径跟网页一致）。"""
    return "" if m is None else "刚停" if m < 1 else f"{m} 分钟" if m < 60 else f"{m // 60} 小时"


def _age(r):
    if r["line"] == "old":
        return "弹框待点"
    m = r["min"]
    return age_text(m)


def _note(r):
    if r["line"] == "old":
        return "权限框 / 选择题"
    return r["sum"] or "已完成当前步骤"


def _row(r):
    tag = r.get("tag") or "normal"
    g = (f'<button type="button" class="wl-g {tag}" title="{TAG_LABEL[tag]}（点击改）" aria-label="紧急程度：{TAG_LABEL[tag]}，点击改"'
         f' data-id="{E(r["tid"])}" data-pane="{E(r["id"])}" data-created="{E(r.get("created") or "")}">{ICON[tag]}</button>'
         if r.get("tid") else f'<span class="wl-g {tag}" role="img" title="{TAG_LABEL[tag]}" aria-label="{TAG_LABEL[tag]}">{ICON[tag]}</span>')
    return (f'<div class="wl-r" data-hub="{E(r.get("hub") or "work")}">{g}'
            f'<a class="wl-i {r["line"]}" href="/s/{quote(r["target"], safe="")}" data-pid="{E(r["target"])}">'
            f'<span class="wl-t"><span class="wl-n">{E(r["name"])}</span><small class="wl-s">{E(_note(r))}</small></span>'
            f'<small class="wl-a">{E(_age(r))}</small></a></div>')


def _layer(r):
    """弹框卡住的不论标签都放「急」层（跟按钮标红同一口径）。"""
    return "urgent" if r["line"] == "old" else (r.get("tag") or "normal")


def render(rows):
    """[{line,target,name,min,shell_min,sum,tag,hub}] -> 弹层 HTML；没有返回空串（按钮隐藏）。"""
    if not rows:
        return ""
    tabs = "".join(f'<button type="button" data-wl-hub="{k}">{name} <b>{len(rows) if k == "all" else sum((r.get("hub") or "work") == k for r in rows)}</b></button>'
                   for k, name in HUBS)
    secs = "".join(f'<section class="wl-sec {k}"><div class="wl-sh">{TAG_LABEL[k]} <b>{len(rs)}</b></div>{"".join(map(_row, rs))}</section>'
                   for k in TAG_LABEL for rs in [[r for r in rows if _layer(r) == k]] if rs)  # 空层不出
    return f'<div class="wl-h"><span>待你指示</span><span class="wl-tabs">{tabs}</span></div>{secs}'


def items(rows):
    """结构化列表（Mac 原生弹窗用）：按紧急程度分组，组内沿用 waitlist 的排序；字段口径跟 HTML 行一致，
    age 只给 UI 文字（原生端要自己画，不做格式换算）。"""
    out = []
    for r in rows:
        tag = _layer(r)
        out.append({"id": str(r.get("tid") or ""), "pane": r["id"], "target": r.get("target") or r["id"],
                    "title": r.get("name") or "", "summary": _note(r), "age": _age(r),
                    "min": r.get("min"), "urgency": tag, "hub": r.get("hub") or "work"})
    return out


def counts(rows):
    """顶栏三个胶囊的条数：全部 / 工作 / 个人（口径同 HTML 里的 <b>）。"""
    return {"all": len(rows), "work": sum((r.get("hub") or "work") == "work" for r in rows),
            "personal": sum((r.get("hub") or "work") == "personal" for r in rows)}


TAG_RANK = {"urgent": 0, "normal": 1, "later": 2}
SHORT_MAX = 14  # 短名只留「·」前第一段，再长就截断（单行放得下）


def short_name(name):
    """会话名 -> 单行短名：台账标题常把说明接在「·」后面，这里只留第一段，过长截断加省略号。"""
    s = (name or "").split("·")[0].strip() or (name or "")
    return s if len(s) <= SHORT_MAX else s[:SHORT_MAX - 1] + "…"


def rec_key(r):
    """底序（静态次序，不含人工标签）：工作先于个人 -> 弹框卡住（真实阻塞）-> 等得久 -> 名字与 pane（稳定键）。
    wrec 按它排 DOM，前端同档内直接沿用这个次序。没有可信的「明确等你动手」信号：tid 只说明这条线挂在台账上。"""
    m = r.get("min")
    return ((r.get("hub") or "work") != "work", r.get("line") != "old", m is None, -(m or 0),
            r.get("name") or "", r.get("id") or "")


def tag_key(r):
    """人工档位：急 0 / 普通 1 / 稍后 2。只认台账上手动标的，弹框卡住不自行升成手动标急。"""
    return TAG_RANK.get(r.get("tag") or "normal", 1)


def _rec(r):
    return {"short": short_name(r.get("name") or r["id"]), "name": r.get("name") or r["id"],
            "target": r.get("target") or r["id"], "hub": r.get("hub") or "work",
            "tag": r.get("tag") or "normal", "pane": r["id"]}


def recommend(rows, cur=""):
    """单行入口的候选（按底序排）：只按每行自己的 target 判断当前会话（父会话被选中时，
    它下面弹框卡住的子会话仍算可直达），跳过当前会话；没有别的会话就返回空表（只留数字，不出无效名称）。"""
    return [_rec(r) for r in sorted((r for r in rows if (r.get("target") or r["id"]) != cur), key=rec_key)]


def wrec_pick(recs, hub="all"):
    """顶部直达的当前最佳（服务端只用来定首帧，之后由前端 wlPicks 按同一口径现算）：
    同类里只比人工档位，同档保留第一个——recs 已按底序排好（里面只剩展示字段，不能再按 rec_key 重排）。"""
    best = None
    for r in recs or []:
        if not r.get("target") or (hub != "all" and (r.get("hub") or "work") != hub):
            continue
        if best is None or tag_key(r) < tag_key(best):
            best = r
    return best


def render_recommend(recs, count="", hot=False):
    """单行入口 HTML（无底色）：件数按钮（点开原列表）+ 全部候选短名（底序，各带 hub/tag/pane）。
    先按「全部」挑出那一项露出来，其余带 hidden；激活分类与人工档位只有前端知道，由 wlPicks 每次重算。
    hot 跟按钮的 wlhot 同口径画小红点；没有别的候选时不出名称，只留数字；没有待你指示整条不出。"""
    if not count:
        return ""
    dot = '<span class="wdot" aria-hidden="true"></span>' if hot else ""
    best, name = wrec_pick(recs) or {}, ""
    for r in recs or []:
        if not r.get("target"):  # 没有目标：不出名称，只留按钮
            continue
        hide = "" if best and r["pane"] == best.get("pane") else " hidden"
        name += (f'<a class="wrn" data-hub="{E(r.get("hub") or "work")}" data-tag="{E(r.get("tag") or "normal")}"'
                 f' data-pane="{E(r.get("pane") or "")}"{hide} href="/s/{quote(r["target"], safe="")}"'
                 f' data-pid="{E(r["target"])}" title="{E(r["name"])}">{E(r["short"])}</a>')
    return (f'<div class="wrec{" hot" if hot else ""}" data-wrec="1">{name}'
            f'<button type="button" class="wrc" aria-label="待你指示：{E(count)} 件，打开列表" '
            f'aria-expanded="false">{dot}{E(count)}</button></div>')  # 开合状态由 CORE 的 wlOpen 同步


def data(rows, cur=""):
    """会话页 feed 里待你指示的字段：弹层 HTML + items/counts（Mac 原生弹窗直接用）+ 按钮按最高一级显示：
    有急的（弹框卡住的不论标签都算急）→ 红色、只显示急的件数；否则有普通 → 黄色、只显示普通件数；
    都没有 → 灰色、显示稍后件数。cur=当前会话 pane（聊天页单行入口跳过它）。"""
    urgent = sum(r.get("tag") == "urgent" or r["line"] == "old" for r in rows)
    normal = sum((r.get("tag") or "normal") == "normal" and r["line"] != "old" for r in rows)
    n = urgent or normal or len(rows)
    if not ON:  # 前端按「没有待你指示」处理：整块收起，铃铛还挂在原位
        return {"waitlist": "", "wlcount": "", "wlidle": False, "wlhot": False, "items": items(rows), "counts": counts(rows), "wrec": ""}
    return {"waitlist": render(rows), "wlcount": str(n) if rows else "",
            "wlidle": bool(rows) and not urgent and not normal, "wlhot": bool(urgent),
            "items": items(rows), "counts": counts(rows),
            "wrec": render_recommend(recommend(rows, cur), str(n) if rows else "", bool(urgent))}  # 聊天页单行入口（其他页不看这个字段）


# 会话页：入口是聊天栏顶部正常流里的一行文字（无底色），圆钮不再出；弹层仍用下面 LIST_CSS 的样式，从这行下方展开。
# .wl-w 的绝对定位保留给「讲解页」圆钮（同款 .wl-w.dl）；这里只给单行入口这一份加 wlw-rec 改成正常流。
WRAP_CSS = """.wl-w{position:absolute;top:12px;right:14px;z-index:9}
.wl-w.wlw-rec{position:relative;top:auto;right:auto;inset:auto;flex:none;display:flex;justify-content:flex-end;align-items:center;margin:2px 14px 0}
.wlw-rec>.wl-btn{display:none}
.wl-w.wlw-rec.none{display:none}  /* 没有待你指示时整条不出（两类的选择器压过 .wl-w.none） */
.wrec{display:flex;align-items:center;gap:10px;min-width:0;white-space:nowrap;font-size:13px}
.wrn{display:inline-block;max-width:min(46vw,18em);overflow:hidden;text-overflow:ellipsis;color:var(--mute);text-decoration:none}
.wrec .wrn[hidden]{display:none!important}  /* 非激活分类的名称收起来：压过会话跳转三款的 display 与字号规则 */
a.wrn:hover,a.wrn:focus-visible{color:var(--fg)}
.wrc{display:inline-flex;align-items:center;gap:5px;border:0;padding:0 2px;background:none;color:var(--fg);font:600 13px/1 var(--sans);cursor:pointer}
.wrc:hover{color:var(--acc)}
.wdot{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--old)}
@media (pointer:coarse){.wrec{gap:16px;min-height:44px}  /* 触屏：这行在正常流里实打实占 44px，不使用负外边距去盖正文 */
.wrn,.wrc{display:inline-flex;align-items:center;min-height:44px}  /* 两个目标热区都 >=44px */
.wrn{padding:0 4px}.wrc{min-width:44px;justify-content:center;padding:0 10px}}
@media (max-width:600px){.wrn{max-width:min(40vw,10em)}}
@media (min-width:900px) and (orientation:landscape){.wlw-rec{padding-left:58px}}"""  # 宽屏左边有讲解页圆钮（14px + 38px），这行让开它
LIST_CSS = """.wl-btn{width:38px;height:38px;border-radius:50%;border:0;padding:0;background:var(--you);color:var(--you-fg,#fff);font-size:14px;font-weight:600;box-shadow:0 2px 8px rgba(0,0,0,.25);cursor:pointer;opacity:.85}
.wl-btn:hover,.wl-btn[aria-expanded="true"]{opacity:1}
.wl-btn.hot{background:var(--old);color:var(--old-fg,#fff)}
.wl-btn.idle{background:var(--idle);color:var(--fg)}
.wl-btn:empty,.wl-w.none{display:none}
.wl-btn:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
#waitlist{position:absolute;top:46px;right:0;width:min(360px,calc(100vw - 32px));max-height:60vh;overflow-y:auto;overscroll-behavior:contain;border:1px solid var(--line);border-radius:12px;padding:6px;background:color-mix(in srgb,var(--bg) 72%,transparent);-webkit-backdrop-filter:blur(6px);backdrop-filter:blur(6px);box-shadow:0 8px 24px rgba(0,0,0,.3)}
#waitlist[hidden]{display:none}
#waitlist .wl-h{display:flex;gap:8px;align-items:center;font-size:12px;color:var(--mute);padding:4px 6px 6px}
#waitlist .wl-tabs{margin-left:auto;display:flex;gap:4px}
#waitlist .wl-tabs button{border:1px solid var(--line);border-radius:999px;background:none;color:var(--faint);font-size:11px;padding:2px 8px}
#waitlist .wl-tabs button[aria-pressed="true"]{background:var(--sel);color:var(--fg)}
#waitlist .wl-r{display:flex;align-items:center;gap:2px;border-radius:8px}
#waitlist .wl-r:hover{background:var(--side)}
#waitlist .wl-r.sel{background:var(--sel);box-shadow:inset 2px 0 0 var(--acc)}
#waitlist .wl-i{flex:1;min-width:0;display:flex;align-items:center;gap:8px;padding:6px 6px 6px 2px;color:inherit;text-decoration:none}
#waitlist .wl-g{width:30px;height:30px;flex:none;display:inline-flex;align-items:center;justify-content:center;border:0;border-radius:6px;background:none;padding:0}
#waitlist button.wl-g{cursor:pointer}
#waitlist button.wl-g:hover{background:var(--sel)}
#waitlist .wl-g svg{width:16px;height:16px}
#waitlist .wl-g.urgent{color:var(--old)}
#waitlist .wl-g.normal{color:var(--you)}
#waitlist .wl-g.later{color:var(--mute)}
#waitlist .wl-t{flex:1;min-width:0;display:flex;flex-direction:column}
#waitlist .wl-n{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:14px}
#waitlist .wl-s,#waitlist .wl-a{font-size:11px;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#waitlist .wl-a{flex:none}
#waitlist .wl-i.old .wl-a{color:var(--old)}
#waitlist .wl-tip{font-size:11px;color:var(--faint);padding:0 6px 2px}
#waitlist .wl-sh{font-size:12px;color:var(--mute);padding:8px 6px 2px}
#waitlist .wl-i.old .wl-n{color:var(--old)}
#waitlist .wl-sec.later .wl-n{color:var(--mute)}
#waitlist .wl-pick{display:flex;flex-wrap:wrap;gap:6px;padding:4px 6px 8px 32px}
#waitlist .wl-pick button{display:inline-flex;align-items:center;gap:4px;border:1px solid var(--line);border-radius:999px;background:none;color:var(--fg);font-size:12px;padding:3px 10px;cursor:pointer}
#waitlist .wl-pick button[aria-pressed="true"]{background:var(--sel)}
#waitlist .wl-pick svg{width:14px;height:14px}
#waitlist .wl-pick .urgent svg{color:var(--old)}
#waitlist .wl-pick .normal svg{color:var(--you)}
#waitlist .wl-pick .later svg{color:var(--mute)}
#waitlist .wl-pick small{color:var(--old);align-self:center}
@media (pointer:coarse){.wl-btn{width:44px;height:44px}#waitlist .wl-tabs button{padding:4px 10px}#waitlist :is(.wl-tabs button,button.wl-g){position:relative}#waitlist :is(.wl-tabs button,button.wl-g):after{content:"";position:absolute;inset:-7px -2px}}
"""
# 会话页左上角「讲解页」圆钮的浮层（讲解页插件的入口，#docslist）直接复用这份列表样式：后代规则加上 #docslist，浮层盒子规则同步一份
_BOX = next(l for l in LIST_CSS.split("\n") if l.startswith("#waitlist{position:absolute"))
LIST_CSS = LIST_CSS.replace("#waitlist ", ":is(#waitlist,#docslist) ").replace("#waitlist[hidden]", "#waitlist[hidden],#docslist[hidden]")
LIST_CSS = LIST_CSS.replace(_BOX, _BOX + "\n" + _BOX.replace("#waitlist", "#docslist", 1))
CSS = WRAP_CSS + "\n" + LIST_CSS  # 会话页整份；全页版（mirror_ui_waitlist_global）只带 LIST_CSS

CORE = """
var WLI=__WLI__,WLT=__WLT__,WLTAG={"urgent":0,"normal":1,"later":2},wlOver={},wlOnOpen=null;  // wlOnOpen：弹层打开后的定位钩子（全页版用）；wlOver：刚人工改的标签，服务端数据跟上前以它为准，不被旧包弹回
var WLW=document.createElement("div"),WLH="",wlHub="all",wlSelPid="",WLHUBS=["all","work","personal"];WLW.className="wl-w none";
WLW.innerHTML='<button type="button" class="wl-btn" aria-label="待你指示" aria-expanded="false"></button><div id="waitlist" role="dialog" aria-label="待你指示" hidden></div>__SPRITE__';
var WLB=WLW.firstChild,WL=WLW.children[1];
try{var wlSaved=localStorage.getItem("tower.waitHub");if(["all","work","personal"].indexOf(wlSaved)>=0)wlHub=wlSaved}catch(e){}
function wlOpen(on){WL.hidden=!on;WLB.setAttribute("aria-expanded",String(on));
var rc=WLW.querySelector(".wrc");if(rc)rc.setAttribute("aria-expanded",String(on));  // 单行入口的数字按钮也报同一个开合状态
if(!on)wlSel(null);else if(wlOnOpen)wlOnOpen()}
function wlRows(){return [].slice.call(WL.querySelectorAll(".wl-r")).filter(function(r){return r.style.display!=="none"})}
function wlSel(r){WL.querySelectorAll(".wl-r.sel").forEach(function(x){x.classList.remove("sel")});wlSelPid=r?r.querySelector("a.wl-i").dataset.pid:"";
if(r){r.classList.add("sel");r.scrollIntoView({block:"nearest"})}}
function wlSetHub(h){wlHub=h;try{localStorage.setItem("tower.waitHub",wlHub)}catch(x){}wlFilter()}
function wlFilter(){WL.querySelectorAll("[data-wl-hub]").forEach(function(b){b.setAttribute("aria-pressed",String(b.dataset.wlHub===wlHub))});
WL.querySelectorAll(".wl-r").forEach(function(a){a.style.display=wlHub==="all"||a.dataset.hub===wlHub?"":"none"});
WL.querySelectorAll(".wl-sec").forEach(function(f){var n=0;f.querySelectorAll(".wl-r").forEach(function(a){if(a.style.display!=="none")n++});
var b=f.querySelector(".wl-sh b");if(b)b.textContent=n;f.style.display=n?"":"none"});wlPicks();
if(wlSelPid&&!WL.hidden){var rs=wlRows(),hit=rs.filter(function(r){return r.querySelector("a.wl-i").dataset.pid===wlSelPid})[0];wlSel(hit||rs[0]||null)}}  // 刷新/切筛选后保住键盘选中
WLB.addEventListener("click",function(e){e.stopPropagation();wlOpen(WL.hidden)});
WL.addEventListener("click",function(e){e.stopPropagation();var t=e.target.closest&&e.target.closest("[data-wl-hub]");
if(t){wlSetHub(t.dataset.wlHub);return}
var k=e.target.closest&&e.target.closest(".wl-pick button");if(k){wlSetTag(k);return}
var g=e.target.closest&&e.target.closest("button.wl-g");if(g){wlPick(g);return}
var a=e.target.closest&&e.target.closest("a.wl-i");if(!a||e.metaKey||e.ctrlKey||e.shiftKey||e.button)return;
e.preventDefault();wlOpen(false);wlGo(a)});
document.addEventListener("click",function(e){if(!WL.hidden&&!WLW.contains(e.target))wlOpen(false)});
document.addEventListener("keydown",function(e){if(e.key==="Escape"){var pk=WL.querySelector(".wl-pick");if(pk)pk.remove();else wlOpen(false);return}
var ae=document.activeElement,typing=ae&&/^(TEXTAREA|INPUT)$/.test(ae.tagName);
var action=globalThis.towerKeys?globalThis.towerKeys.action(e):e.metaKey&&!e.altKey&&!e.ctrlKey&&!e.isComposing&&e.code==="KeyU"?(e.shiftKey?'wlu':'wlj'):null;
if(action==='wlj'||action==='wlu'){
if(!WLW.parentNode||WLW.classList.contains("none"))return;e.preventDefault();
if(action==='wlu'&&!WL.hidden){wlOpen(false);return}
if(typing)ae.blur();
if(action==='wlu'){wlOpen(true);wlSel(wlRows()[0]||null);return}
var pick=WLW.querySelector(".wrec a.wrn:not([hidden])");
if(pick){wlRecGo(pick);return}
var first=wlRows()[0],link=first&&first.querySelector("a.wl-i");
if(link){wlOpen(false);wlGo(link)}return}
if(WL.hidden||typing||e.metaKey||e.ctrlKey||e.altKey||e.isComposing||WL.querySelector(".wl-pick"))return;
var rs=wlRows(),cur=WL.querySelector(".wl-r.sel"),i=rs.indexOf(cur);
if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();if(!rs.length)return;var d=e.key==="ArrowDown"?1:-1;wlSel(rs[i<0?(d>0?0:rs.length-1):(i+d+rs.length)%rs.length])}
else if(e.key==="Tab"){e.preventDefault();wlSelPid="x";wlSetHub(WLHUBS[(WLHUBS.indexOf(wlHub)+(e.shiftKey?2:1))%3]);wlSel(wlRows()[0]||null)}
else if(e.key==="Enter"&&cur){e.preventDefault();cur.querySelector("a.wl-i").click()}});
function wlMove(g,tag){var row=g.parentNode,sec=WL.querySelector(".wl-sec."+tag),ord=["urgent","normal","later"];
g.className="wl-g "+tag;g.innerHTML=WLI[tag];g.title=WLT[tag]+"（点击改）";g.setAttribute("aria-label","紧急程度："+WLT[tag]+"，点击改");
if(!sec){sec=document.createElement("section");sec.className="wl-sec "+tag;sec.innerHTML='<div class="wl-sh">'+WLT[tag]+" <b>0</b></div>";
var after=null;ord.slice(ord.indexOf(tag)+1).forEach(function(k){after=after||WL.querySelector(".wl-sec."+k)});WL.insertBefore(sec,after)}
if(row.parentNode!==sec)sec.appendChild(row)}
function wlApply(){Object.keys(wlOver).forEach(function(k){var g=WL.querySelector('button.wl-g[data-pane="'+k+'"]'),o=wlOver[k];
if(!g||Date.now()>o.until||g.classList.contains(o.tag)){delete wlOver[k];return}wlMove(g,o.tag)});wlFilter()}
function wlPick(g){var row=g.parentNode,old=WL.querySelector(".wl-pick"),same=old&&old.previousSibling===row;if(old)old.remove();if(same)return;
var m=document.createElement("div");m.className="wl-pick";m.wlFor=g;
m.innerHTML=["urgent","normal","later"].map(function(k){return '<button type="button" class="'+k+'" data-tag="'+k+'" aria-pressed="'+g.classList.contains(k)+'">'+WLI[k]+WLT[k]+"</button>"}).join("");
row.parentNode.insertBefore(m,row.nextSibling)}
function wlSetTag(k){var m=k.parentNode,g=m.wlFor,tag=k.dataset.tag,tk=wlTok();if(g.classList.contains(tag)){m.remove();return}  // 没改就不写（q3 不会被静默改成 q2）
if(!tk){(m.querySelector("small")||m.appendChild(document.createElement("small"))).textContent="取不到页面令牌，刷新后再试";return}
m.querySelectorAll("button").forEach(function(b){b.disabled=true});
fetch("/sessions/tag",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tk},
body:JSON.stringify({id:g.dataset.id||"",pane:g.dataset.pane||"",created:g.dataset.created||"",tag:tag})})
.then(function(r){return r.json().catch(function(){return{}}).then(function(j){return{r:r,j:j}})})
.then(function(x){if(!x.r.ok||!x.j.ok)throw new Error(x.j.error||("保存失败（"+x.r.status+"）"));
m.remove();wlOver[g.dataset.pane]={tag:tag,until:Date.now()+30000};wlMove(g,tag);wlFilter()})  // wlMove 只挪层，override 留给 wlPicks；不调 wlApply，否则刚存的标签会被当成后端已确认而清掉
.catch(function(err){m.querySelectorAll("button").forEach(function(b){b.disabled=false});var n=m.querySelector("small")||m.appendChild(document.createElement("small"));n.textContent=err.message||"保存失败"})}
function wlOverTag(tag,pane){var o=wlOver[pane];if(!o)return tag;if(Date.now()>o.until){delete wlOver[pane];return tag}
return o.tag}  // 刚人工改的档位优先于 data-tag：旧包弹回也不改，过期自行作废
function wlPicks(){var bestRank=Infinity,pick=null;  // 当前最佳：先比人工档位，同档保留第一个（DOM 序 = 后端底序）
WLW.querySelectorAll(".wrec a.wrn").forEach(function(a){if(wlHub!=="all"&&a.dataset.hub!==wlHub)return;
var k=WLTAG[wlOverTag(a.dataset.tag||"normal",a.dataset.pane)];if(k===undefined)k=1;
if(k<bestRank){bestRank=k;pick=a}});
WLW.querySelectorAll(".wrec a.wrn").forEach(function(a){a.hidden=a===pick?false:true})}  // 只露最佳一个；别的页面没有 .wrec，空转
function wlRecGo(a){if(!a||!a.getAttribute("href"))return;wlOpen(false);if(typeof wlGo==="function")wlGo(a)}  // 有目标才直达
function wlRec(d){var box=document.getElementById("wrec");if(!box||typeof d.wrec!=="string")return;
if(box.dataset.h!==d.wrec){box.dataset.h=d.wrec;box.innerHTML=d.wrec;box.hidden=!d.wrec;
var c=box.querySelector(".wrc");  // 事件只绑这一行自己的节点：数字开列表、每个名称直达都走各页的 wlGo（SPA）
if(c){c.setAttribute("aria-expanded",String(!WL.hidden));
c.addEventListener("click",function(e){e.stopPropagation();wlOpen(WL.hidden)})}
box.querySelectorAll("a.wrn").forEach(function(a){a.addEventListener("click",function(e){if(e.metaKey||e.ctrlKey||e.shiftKey||e.button)return;e.preventDefault();e.stopPropagation();wlRecGo(a)})})}
wlPicks()}
function wlData(d){if(typeof d.waitlist!=="string")return;
if(WLH!==d.waitlist&&!WL.querySelector(".wl-pick")){WL.innerHTML=WLH=d.waitlist;wlApply()}
WLB.textContent=d.wlcount||"";WLB.classList.toggle("hot",!!d.wlhot);WLB.classList.toggle("idle",!!d.wlidle);WLB.setAttribute("aria-label","待你指示："+(d.wlhot?"急 ":d.wlidle?"稍后 ":"普通 ")+(d.wlcount||0));WLW.classList.toggle("none",!d.wlcount);if(!d.wlcount)wlOpen(false);wlRec(d)}
"""

CORE = CORE.replace("__SPRITE__", SPRITE).replace("__WLI__", json.dumps(ICON)).replace("__WLT__", json.dumps(TAG_LABEL, ensure_ascii=False))
# 会话页：跳转走 go()，令牌取输入框上的 data-tok，圆钮挂进中间栏，数据随长轮询 feed 更新
JS = ("""function wlGo(a){if(a.dataset.pid!==P)go(a.getAttribute("href"),true,null)}
function wlTok(){var s=$("say");return s&&s.dataset.tok}
""" + CORE + """function wlRecBox(){if(self!==top)return;var cw=document.querySelector("#main .cw");if(!cw)return;
WLW.classList.add("wlw-rec");
if(WLW.parentNode!==cw)cw.insertBefore(WLW,cw.firstChild);
var box=document.getElementById("wrec");if(!box){box=document.createElement("div");box.id="wrec";box.hidden=true}
if(box.parentNode!==WLW)WLW.insertBefore(box,WLW.firstChild)}
mounts.push(wlRecBox);
hooks.push(function(d){wlData(d);wlRecBox()});
""")
