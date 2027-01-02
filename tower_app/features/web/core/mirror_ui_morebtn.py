"""会话页顶栏手机窄屏（<=600px）收纳：顶栏只留返回、标题、搜索、停止和「···」，其余原按钮藏起，「···」拉起一张底部面板：
上面 TILES 是带图标的大格子，下面 ITEMS 和各插件的菜单项排两列。面板里都是同名代理项，点击转发给原按钮（行为不重写）；对话页手机上没有底栏，设置、机器状态和别的页都从「全部功能」进（不到 900px 都有这一项）；铃铛开着显示亮点、讲解页有未读显示红点。分栏按钮本来就只在宽屏出现，不进菜单。"""
import html

from tower_app.features.sessions.launch.mirror_macbtn import TERM
from tower_app.features.web.core import fail_log
from tower_app.features.web.core import mirror_icons as icons
from tower_app.features.web.core import mirror_plugins
from tower_app.features.web.core import mirror_ui_lineicon as lineicon

SCREEN = ('<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2.5" y="4" width="19" height="13" rx="2"/>'
          '<path d="M8 21h8M12 17v4"/></svg>')

ALARM = '<svg class="rm-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 1.5M5 3 2 6M22 6l-3-3M6.38 18.7 4 21M17.64 18.67 20 21"/></svg>'
BELL = '<svg class="rm-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 21h4"/></svg>'

_TASK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 11 3 3 8-8M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9"/></svg>'

_ALL = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"/></svg>'

_LITE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 5h5v5M19 5l-8 8M18 14v5H5V6h5"/></svg>'  # 菜单里一律线条图标，不放应用自己的彩色标志

_DOC = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h9l4 4v14H6zM14 3v5h5M9 13h7M9 17h7"/></svg>'
# (代理项文字, 原按钮选择器, 图标, data-m)
# 面板上面的大格子，插件的由各自的 chat.more_tiles 登记（字段见 docs/plugins.md）
TILES = [{"rank": 40, "key": "arts", "label": "产物", "for": "#artbtn", "icon": "box", "dot": "#artdot"},
         {"rank": 70, "key": "term", "label": "终端", "for": ".head .acts>.macbtn", "svg": TERM},
         {"rank": 80, "key": "screen", "label": "看屏", "for": ".head .acts>.sc-btn", "svg": SCREEN}]
ITEMS = [("提醒", ".head .remind-btn", ALARM, "rm"),
         ("通知", ".head .bark-btn", BELL, "bark"), ("讲解页", "#docbtn", _DOC, "doc"),
         ("在 Lite 打开", ".head .acts>.wt-btn", _LITE, "lite"), ("任务", "#gbtn", _TASK, "task"),
         ("全部功能", "#tnAll", _ALL, "all")]
DOCDOT = '<i class="rdot mrd" hidden></i>'
BACKDROP = '<div class="mbg"></div>'
SUMMARY_DOT = icons.svg("ellipsis", "mdots") + '<i class="rdot mdot" hidden></i><i class="tcnt mscn" hidden></i>'



def _tile(x):
    more = "".join(f' data-{k}="{html.escape(x[k], quote=True)}"' for k in ("count", "dot", "live") if x.get(k))
    mark = ('<i class="tcnt" hidden></i>' if x.get("count") else "") + (DOCDOT if x.get("dot") else "")
    return (f'<button type="button" class="mi mproxy mtile" data-m="{x["key"]}" data-for="{html.escape(x["for"], quote=True)}" data-name="{x["label"]}"{more}>'
            f'{x.get("svg") or icons.svg(x["icon"])}<span class="mt">{x["label"]}</span>{mark}</button>')


def _tiles(skip):
    """核心和各插件登记的格子（去掉 skip 里的），按位次排好的 HTML；哪一格写坏了只丢那一格，记一笔。"""
    out = [(x["rank"], _tile(x)) for x in TILES if x["key"] not in skip]
    for pid, x in mirror_plugins.ask_all("chat.more_tiles"):
        if x:
            try:
                out.append((float(x["rank"]), _tile(x)))
            except (KeyError, TypeError, ValueError, AttributeError):
                fail_log.note(f"插件 {pid} 登记的「更多」格子写得不对，没放上")
    return "".join(h for _, h in sorted(out, key=lambda r: r[0]))


def items(skip=()):
    """菜单里的代理项 HTML（置于现有「···」菜单最前）。skip：服务端已知这条会话没有的项，不出；其余没有原按钮的，前端把对应项藏掉。"""
    return (f'<div class="mhd"><b class="mttl"></b><button type="button" class="mx" aria-label="关闭">{icons.svg("x")}</button></div>'
            f'<div class="mtiles">{_tiles(skip)}</div>'
            + "".join(f'<button type="button" class="mi mproxy" data-m="{m}" data-for="{sel}">{ico}<span class="mt">{t}</span>'
                      + (DOCDOT if m in ("doc", "all") else '<i class="tcnt" id="mtcn" hidden></i>' if m == "task" else "")
                      + '</button>' for t, sel, ico, m in ITEMS if m not in skip) + '<hr class="msep">')


def tuck(sel, key):
    """插件用：手机上把顶栏里的原按钮收起来，只有「···」里真有它的格子时才收。"""
    return f"""
@media (max-width:600px){{:where(html:not(.mac-browser-open)) .head.hm:has(.mproxy[data-m="{key}"]) {sel}{{display:none!important}}}}
"""


# 菜单里别的项（置顶、休眠……）本来只有文字，排成两列后要有图标才齐；文字会被各自的脚本整段换掉，所以图标画在伪元素上
_ICONS = "".join(f'.head.hm .menu>.pop>{sel}::before{{{lineicon.css(f"""<path d="{icons.path(name)}"/>""", "18px")}}}' for sel, name in (
    (".pinbtn", "pin"), ("[data-sl-more]", "moon"), (".hoproxy", "arrow-left-right"), (".pkproxy", "archive"), (".clmenu", "x"), (".tw-set", "settings")))

CSS = """.mproxy{display:none;gap:10px}.mbg,.mhd,.mtiles,.mdots{display:none}.mproxy[hidden]{display:none!important}.msep{display:none;margin:4px 6px;border:0;border-top:1px solid var(--line)}
.mproxy svg{width:18px;height:18px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.mproxy .mrd{position:static;margin-left:auto;flex:none}
.mproxy .tcnt{position:static;margin-left:auto;flex:none;min-width:15px;height:15px;padding:0 4px;border-radius:8px;background:var(--acc);color:var(--acc-fg);font-family:var(--sans);font-size:10px;line-height:15px;font-weight:700;font-style:normal;text-align:center}.mproxy .tcnt[hidden]{display:none!important}
summary .mscn{position:absolute;top:-3px;right:-4px;min-width:15px;height:15px;padding:0 4px;border-radius:8px;background:var(--acc);color:var(--acc-fg);font-family:var(--sans);font-size:10px;line-height:15px;font-weight:700;font-style:normal;text-align:center;display:none}.mscn[hidden]{display:none!important}
.head.hm .menu>summary:has(.mscn:not([hidden])) .mdot{right:auto;left:4px}
.mdot{display:none;background:var(--remind,#d98016)}.mdot.red{background:var(--old)}
@media (max-width:600px){:where(html:not(.mac-browser-open)){.head.hm .remind-btn,.head.hm .bark-btn,.head.hm #docbtn,.head.hm .acts>.macbtn,.head.hm .acts>.sc-btn,.head.hm:has(.mproxy[data-m="lite"]) .acts>.wt-btn,.head.hm:has(.mproxy[data-m="task"]) #gbtn{display:none!important}
.head.hm .mdot:not([hidden]){display:block}.head.hm .mproxy{display:flex}.head.hm .msep{display:block}.head.hm .mscn:not([hidden]){display:block}
.head.hm:has(.mtiles) #artbtn{display:none!important}
.head.hm:has(.mtiles) .acts :is(button,summary).pill.ico{width:40px;height:40px;margin-block:-5px}
.head.hm:has(.mtiles) summary .mscn{top:2px;right:0}.head.hm:has(.mtiles) summary .mdot{top:7px}
.head.hm summary .mdots{display:block}.head.hm summary .mchev{display:none}.head.hm .acts .mdots{stroke-width:3}
.head.hm .menu[open]>.mbg{display:block;position:fixed;inset:0;z-index:19;background:rgba(0,0,0,.45);animation:mfade .18s ease-out}
.head.hm .menu>.pop{position:fixed;inset:auto 0 0;box-sizing:border-box;min-width:0;grid-template-columns:1fr 1fr;gap:0 8px;padding:8px max(12px,env(safe-area-inset-right)) calc(12px + env(safe-area-inset-bottom)) max(12px,env(safe-area-inset-left));border-width:1px 0 0;border-radius:var(--r-lg) var(--r-lg) 0 0;max-height:min(82vh,82dvh);background:linear-gradient(var(--card),var(--card)),var(--bg);overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;touch-action:pan-y}
.head.hm .menu[open]>.pop{display:grid;transform-origin:bottom;animation:msheet .22s cubic-bezier(.22,1,.36,1)}
.head.hm .menu>.pop::before{content:"";grid-column:1/-1;width:36px;height:4px;margin:0 auto 2px;border-radius:2px;background:var(--line)}
.mhd{grid-column:1/-1;align-items:center;gap:8px;min-width:0;padding-left:6px}.head.hm .mhd{display:flex}
.mttl{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:var(--fz);font-weight:600}
.mx{flex:none;display:grid;place-items:center;width:44px;height:44px;padding:0;border:0;border-radius:var(--r);background:none;color:var(--mute)}
.mx svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.mtiles{grid-column:1/-1;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px;margin:2px 0 8px;padding-bottom:10px;border-bottom:1px solid var(--line)}.head.hm .mtiles{display:grid}
.mtile{position:relative;flex-direction:column;justify-content:center;gap:6px;height:68px;padding:0 2px;border-radius:var(--r);background:color-mix(in srgb,var(--fg) 7%,var(--card));font-size:var(--fz-s);line-height:1.2;white-space:nowrap}
.mtile svg{width:21px;height:21px}.mtile:active{background:color-mix(in srgb,var(--fg) 14%,var(--card))}
.mtile :is(.tcnt,.mrd){position:absolute;top:8px;left:calc(50% + 8px);right:auto;margin:0}
.head.hm .menu>.pop>.mi{min-height:46px;gap:10px;padding:0 8px;white-space:nowrap}.head.hm .menu>.pop>.msep{display:none!important}
&:has(.head.hm .menu[open])>tower-voice{visibility:hidden}  /* 语音圆钮挂在 body 外面，会压住面板 */
__ICONS__}}
@keyframes msheet{from{transform:translateY(100%)}to{transform:none}}@keyframes mfade{from{opacity:0}to{opacity:1}}
@media (prefers-reduced-motion:reduce){.head.hm .menu[open]>:is(.mbg,.pop){animation:none!important}}
@media (max-width:899px){.head.hm .mproxy[data-m="all"]{display:flex}.head.hm .mproxy[data-m="all"]~.msep{display:block}.head.hm .mdot.red:not([hidden]){display:block}}""".replace("__ICONS__", _ICONS)

JS = """
// 手机窄屏「···」代理项：状态从原按钮读（原按钮 display:none 也照常更新），点击延后转发给原按钮 click
(function(){function q(s){return document.querySelector(s)}
function sett(e,v){if(e&&e.textContent!==v)e.textContent=v}
function setv(e,show){if(e&&e.hidden!==!show)e.hidden=!show}
function setc(e,v){if(!e)return;sett(e,v);setv(e,!!v)}
function sync(){var m=q(".head.hm .menu");if(!m)return;var red=false,amber=false,tn="",pf=q("#tn-perf");
var nm=q(".head.hm .hl .nm"),tt=m.querySelector(".mttl");if(nm&&tt)sett(tt,nm.textContent);
m.querySelectorAll(".mproxy").forEach(function(p){var o=q(p.dataset.for),k=p.dataset.m;if(!o){setv(p,false);return}setv(p,!o.hidden);
if(k==="bark"){var on=o.classList.contains("on");sett(p.querySelector(".mt"),"通知（"+(on?"开":"关")+"）");amber=amber||on}
if(k==="rm"){var l=o.querySelector(".rm-label"),t=l&&l.textContent;sett(p.querySelector(".mt"),t?"提醒（"+t+"）":"提醒")}
if(k==="doc"){var dd=q("#docdot"),un=!!(dd&&!dd.hidden&&!o.hidden);red=red||un;setv(p.querySelector(".mrd"),un)}
var d=p.dataset,x;if(d.count){x=q(d.count);setc(p.querySelector(".tcnt"),x&&!x.hidden?x.textContent:"")}
if(d.dot){x=q(d.dot);x=!!(x&&!x.hidden&&!o.hidden);red=red||x;setv(p.querySelector(".mrd"),x)}
if(d.live){x=q(d.live);sett(p.querySelector(".mt"),x?x.textContent:d.name)}
if(k==="all"){var nw=o.querySelector(".tn-new");setv(p.querySelector(".mrd"),!!(nw&&!nw.hidden));red=red||!!pf&&pf.dataset.level==="critical"}
if(k==="task"){var g=q("#gsn");tn=g&&!g.hidden?(g.textContent||"").trim():"";setc(p.querySelector(".tcnt"),tn)}});
setc(m.querySelector("summary .mscn"),tn);
var dot=m.querySelector(".mdot");if(dot){setv(dot,red||amber);dot.classList.toggle("red",!!red)}}
document.addEventListener("click",function(e){var p=e.target.closest&&e.target.closest(".mproxy");if(!p)return;var o=q(p.dataset.for),m=p.closest("details");if(m)m.open=false;if(o)setTimeout(function(){o.click()},0)});
var t=null;function later(){clearTimeout(t);t=setTimeout(sync,30)}
new MutationObserver(later).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:["class","hidden","aria-pressed"],characterData:true});
function shut(){var m=q(".head.hm .menu");if(m)m.open=false}
mounts.push(function(){sync();[q(".head.hm .mbg"),q(".head.hm .mx")].forEach(function(e){if(e)e.addEventListener("click",shut)});  // iPhone 只给真挂了点击的元素发点击
var pop=q(".head.hm .menu>.pop");if(pop&&window.tnSwipe&&matchMedia("(max-width:600px)").matches)window.tnSwipe(pop,function(){return pop.scrollTop<=0},shut)})})();"""
