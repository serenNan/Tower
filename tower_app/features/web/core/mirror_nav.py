"""mirror_nav.py — 一级页面共用的导航：HTML 和 CSS 只在这里出一份，各页调用。
窄屏（<900px）：底部五格，见 mirror_ui_phone；二级页面（单个对话、subagent、讲解页阅读视图）隐藏标签栏，左上角固定放「‹」返回上一层。
宽屏（>=900px）：最左固定 64px 竖条图标栏（全高、图标在上文字在下），body 让出 margin-left:64px；二级页面也照样显示，不要返回按钮。页面要给 body 加 class tn-pad（窄屏给底栏留位置）。"""
import html

import tower_app.features.web.core.mirror_features as features
import tower_app.features.web.core.mirror_icons as icons
import tower_app.features.web.core.mirror_plugins as plugins
import tower_app.features.web.chat.mirror_keys as keys
import tower_app.features.web.core.mirror_offline as offline
import tower_app.features.web.core.mirror_settings as stg
import tower_app.features.web.core.mirror_ui_dock as dock
import tower_app.features.web.core.mirror_ui_phone as phone
import tower_app.features.web.core.mirror_ui_waitlist_global as wlg
import tower_app.features.web.core.side_embed as side_embed
from tower_app.features.web.core.ui_theme import TOKENS
from tower_app.features.web.home.mirror_ui_palette import PALETTE_CSS, PALETTE_JS

H = 'width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"'
TABS = (("/s", "会话", icons.path("message-square")),)
TABS = plugins.place(TABS, lambda one: (one.nav["path"], one.name, icons.path(one.icon)))

TAB_FEATURE = {one.nav["path"]: one.id for one in plugins.ALL if one.nav}  # 受业务开关（mirror_features）管的页面路径 -> 开关名


def _hidden(off):
    return tuple(h for h, f in TAB_FEATURE.items() if f in off)


_shown = {}


def visible_tabs(off=None):
    """TABS 去掉被隐藏的入口（被关闭的模块）；off 默认取当前开关。按隐藏集合缓存，热路径不重复过滤。"""
    hide = _hidden(features.disabled() if off is None else off)
    if hide not in _shown:
        _shown[hide] = tuple(t for t in TABS if t[0] not in hide)
    return _shown[hide]


_WARM = "".join(f',"{path}"' for path in plugins.WARM)
SPEC = ('<script type="speculationrules">{"prefetch":[{"source":"list","urls":["/s"__WARM__],'
        '"eagerness":"moderate"}]}</script>').replace("__WARM__", _WARM)
PREFETCH = """<script>(function(){var warm={};
function pre(e){var a=e.target.closest&&e.target.closest(".tn a");if(!a)return;var u=a.getAttribute("href"),n=Date.now();
if(typeof tnSide!=="undefined"&&tnSide.takes(u))return;if(["/s"__WARM__].indexOf(u)<0||u===location.pathname||u in warm&&n-warm[u]<5000)return;warm[u]=n;fetch(u,{credentials:"same-origin"}).catch(function(){})}
document.addEventListener("touchstart",pre,{passive:true});document.addEventListener("mouseover",pre)})()</script>""".replace("__WARM__", _WARM)
_variants = {}


def _speculation(hide):
    """(SPEC, PREFETCH) 去掉被关页面路径后的变体，按 hide 缓存；默认态 hide 为空，直接用常量原文。"""
    if not hide:
        return SPEC, PREFETCH
    if hide not in _variants:
        def cut(text):
            for p in hide:
                text = text.replace(f'"{p}",', "").replace(f',"{p}"]', "]")
            return text
        _variants[hide] = cut(SPEC), cut(PREFETCH)
    return _variants[hide]


ROWS = sum(TAB_FEATURE.get(h) not in features.MISSING for h, _, _ in TABS)
FOLDS = tuple(ROWS * row + rest for row, rest in ((58, 102), (47, 95), (43, 91)))  # 电脑侧栏：窗口矮到放不下这么多入口时，依次收间距、收行高、改滚动


CSS = """@view-transition{navigation:auto}::view-transition-old(root),::view-transition-new(root){animation-duration:.15s}
.tn{position:fixed;left:0;right:0;bottom:0;z-index:30;display:flex;height:calc(54px + env(safe-area-inset-bottom));padding-bottom:env(safe-area-inset-bottom);background:var(--bg);border-top:1px solid var(--line)}
.tn a,.tn .tn-set{flex:1 1 0;min-width:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;color:var(--faint);text-decoration:none;font-size:11px;font-weight:600;overflow:hidden}
.tn a[aria-current]{color:var(--fg)}.tn svg{width:22px;height:22px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.tn a{position:relative}.tn-dot{position:absolute;left:calc(50% + 6px);top:7px;width:7px;height:7px;border-radius:50%;background:var(--old)}.tn-dot[hidden]{display:none}.tn-num{position:absolute;left:calc(50% + 4px);top:3px;box-sizing:border-box;min-width:16px;height:16px;padding:0 4px;border-radius:8px;background:#d93636;color:#fff;font:700 10px/16px var(--sans);font-style:normal;text-align:center}.tn-num[hidden]{display:none}.tn a.tn-hot,.tn a.tn-hot span{color:var(--old)!important}.tn a.tn-hot svg{stroke:var(--old)!important}
.bk{flex:none;display:inline-flex;align-items:center;justify-content:center;min-width:44px;height:44px;color:var(--fg);text-decoration:none;border:0;background:none;cursor:pointer}
.bk i{font:300 32px/1 var(--sans);font-style:normal;margin-top:-3px}
@media (max-width:899px){.tn.sec{display:none}body.tn-pad{padding-bottom:calc(54px + env(safe-area-inset-bottom))}}
@media (min-width:900px){body{margin-left:64px}
.tn{position:fixed;left:0;top:0;bottom:0;right:auto;width:64px;height:auto;overflow-y:auto;scrollbar-width:none;flex-direction:column;justify-content:flex-start;gap:6px;padding:12px 0 36px;border:0;border-right:1px solid var(--line);background:var(--sunk)}
.tn a,.tn .tn-set{flex:none;flex-direction:column;gap:3px;width:52px;height:52px;margin:0 auto;border-radius:12px;font-size:11px}.tn .tn-set{margin-top:auto;color:var(--faint)}.tn svg{width:22px;height:22px}
.tn a:hover,.tn .tn-set:hover{background:var(--line)}.tn a[aria-current]{background:var(--fg);color:var(--bg)}.bk{display:none}}
.tn a.off{opacity:.35;pointer-events:none}@media (max-width:899px){.tn a.sb{display:none}}""" + stg.CSS + stg.plugset.CSS + stg.aiset.CSS + keys.CSS + PALETTE_CSS + offline.CSS + wlg.CSS

CSS += """@media (min-width:900px) and (max-height:""" + str(FOLDS[0]) + """px){.tn{gap:2px}.tn a,.tn .tn-set{height:45px}}
@media (min-width:900px) and (max-height:""" + str(FOLDS[1]) + """px){.tn a,.tn .tn-set{height:41px;gap:2px}}
/* 手机横屏这类矮窗：入口放不下要滚动，滚动区止于底格上方，底格用投影补底色 */
@media (min-width:900px) and (max-height:""" + str(FOLDS[2]) + """px){.tn{bottom:36px;padding-bottom:0;box-shadow:0 36px 0 var(--sunk)}}""" + dock.CSS + phone.CSS

# Mac 外壳里换页不淡入：系统内核播完后不放掉那几张整窗截图，白占约 60 MB。小球由外壳自己画，只有进出语音页还要过渡
MAC_TURN_JS = """<script>addEventListener('pageswap',function(e){var to='';try{to=new URL(e.activation.entry.url).pathname}catch(x){}
if(e.viewTransition&&document.documentElement.classList.contains('mac-titlebar')&&location.pathname!=='/voice'&&to!=='/voice')e.viewTransition.skipTransition()})</script>"""

NAV_POLL_JS = """<script>(function(){if(window.__tnNavPoll)return;window.__tnNavPoll=1;
// 插件页刚报过「看过了」（own）：之前发出去的轮询带回的是旧数，8 秒内不理
var ownAt={},timer=null,busy=false,controller=null,resume=false;
window.tnBadge=function(k,n,own){if(!own&&Date.now()-(ownAt[k]||0)<8000)return;if(own)ownAt[k]=Date.now();
if(typeof n==='number'){var e=document.getElementById('tn-num-'+k);if(!e)return;e.hidden=!n;e.textContent=Math.min(n,99)||'';var a=e.parentNode;if(n)a.setAttribute('aria-description',n+' '+e.dataset.unit);else a.removeAttribute('aria-description')}
else if(n&&typeof n==='object'){var d=document.getElementById('tn-dot-'+k);if(!d)return;d.hidden=!n.dot;var a=d.parentNode;if(a&&a.classList)a.classList.toggle('tn-hot',!!n.hot)}
if(own&&window.tnBar)tnBar.sync()};
window.tnNavApply=function(d){if(!d||typeof d!=='object')return;for(var k in d.badges)window.tnBadge(k,d.badges[k]);
if(window.tnBanners)for(var bk in window.tnBanners){var bs=d.banners||{};window.tnBanners[bk](bk in bs?bs[bk]:[])}if(window.tnBar)tnBar.sync()};
function poll(){if(document.hidden||busy||window.__tnPollExt)return;resume=false;clearTimeout(timer);busy=true;controller=new AbortController();var limit=setTimeout(function(){controller.abort()},8000);
fetch('/nav.json',{credentials:'same-origin',cache:'no-store',signal:controller.signal}).then(function(r){if(!r.ok)throw Error(r.status);return r.json()}).then(function(d){window.tnNavApply(d)}).catch(function(){}).finally(function(){clearTimeout(limit);busy=false;controller=null;if(!document.hidden&&!window.__tnPollExt){if(resume)poll();else timer=setTimeout(poll,15000)}})}
window.tnNavPollResume=function(){if(!window.__tnPollExt&&!document.hidden)poll()};
document.addEventListener('visibilitychange',function(){if(window.__tnPollExt)return;clearTimeout(timer);if(document.hidden){resume=false;if(controller)controller.abort()}else if(busy)resume=true;else poll()});
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){if(!window.__tnPollExt)poll()},{once:true});else setTimeout(function(){if(!window.__tnPollExt)poll()},0)})()</script>"""


def nav_data():
    """导航角标与顶栏横幅数据（与机器状态解耦，供 /nav.json 与轮询复用）。"""
    return {
        "badges": plugins.badges(),
        "banners": {pid: rows for pid, rows in plugins.ask_all("nav.banner_data")},
    }


def _badges():
    """-> {路径: (<a> 上的说明或样式, 徽标节点)}，有数字或红点的插件各一份。"""
    specs, found = {one.nav["path"][1:]: one.badge for one in plugins.ALL if one.badge}, {}
    for key, value in plugins.badges().items():
        spec = specs[key]
        if spec.get("style") == "dot":
            hot = bool(value.get("hot")) if isinstance(value, dict) else False
            dot = bool(value.get("dot")) if isinstance(value, dict) else bool(value)
            mark = f'<i id="tn-dot-{key}" class="tn-dot" aria-hidden="true"{"" if dot else " hidden"}></i>'
            found["/" + key] = (' class="tn-hot"' if hot else "", mark)
        else:
            count = value if isinstance(value, int) else 0
            unit = spec["unit"]
            mark = f'<i id="tn-num-{key}" class="tn-num" data-unit="{unit}" aria-hidden="true"{"" if count else " hidden"}>{min(count, 99) or ""}</i>'
            found["/" + key] = (f' aria-description="{count} {unit}"' if count else "", mark)
    return found


_page_frags_cache = {}


def _page_fragments():
    """插件给每个带导航页面提供的样式、HTML 与脚本，按当前开着的插件组合缓存。"""
    key = plugins.active_key()
    if key not in _page_frags_cache:
        css = "".join(text for _, text in plugins.ask_all("page.css") if text)
        body = "".join(text for _, text in plugins.ask_all("page.html") if text)
        js = "".join(text for _, text in plugins.ask_all("page.js") if text)
        _page_frags_cache[key] = (f"<style>{css}</style>" if css else "", body, js)
    return _page_frags_cache[key]


def tabs(cur, sec=False):
    """cur: 当前一级页面路径；sec=True 表示这是二级页面，窄屏隐藏标签栏。"""
    if side_embed.on():
        return PALETTE_JS + keys.js()
    off = features.disabled()
    hide = _hidden(off)
    marks = _badges()
    spec, prefetch = _speculation(hide) if hide else (SPEC, PREFETCH)
    a = "".join(f'<a href="{h}"{" aria-current=page" if h == cur else ""} aria-label="{n}"{marks[h][0] if h in marks else ""}><svg {H}><path d="{d}"/></svg><span>{n}</span>{marks[h][1] if h in marks else ""}</a>' for h, n, d in visible_tabs(off))
    banners = "".join(f"<style>{css}</style>" for _, css in plugins.ask_all("nav.banner_css") if css) + "".join(js for _, js in plugins.ask_all("nav.banner_js") if js)
    pcss, phtml, pjs = _page_fragments()
    return f'<nav class="tn{" sec" if sec else ""}" aria-label="主导航">{a}{dock.btn()}{stg.BTN}</nav>{pcss}{stg.panel()}{stg.js()}{PALETTE_JS}{keys.js()}{offline.HTML}{offline.JS}{offline.CONTRAST}{spec}{prefetch}{banners}{MAC_TURN_JS}{NAV_POLL_JS}{phtml}{pjs}{wlg.JS}{phone.JS}{dock.JS}'


def back(href, label="返回"):
    return f'<a class="bk" href="{html.escape(href)}" aria-label="{label}"><i>‹</i></a>'


def head(cur, back_to=None):
    """顶栏最左边的导航部分：二级页面 = 返回按钮（窄屏）+ 标签（宽屏）；一级页面只有标签。"""
    return (back(back_to) if back_to else "") + tabs(cur, bool(back_to))


SHELL_CSS = TOKENS + CSS + """.bar{position:fixed;left:0;right:0;top:0;z-index:5;display:flex;align-items:center;gap:4px;
min-height:calc(52px + env(safe-area-inset-top));padding:env(safe-area-inset-top) 12px 0 16px;
background:var(--bg);border-bottom:1px solid var(--line)}
.bar .ttl{flex:1;min-width:0;font:600 18px/1 var(--sans);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ts{position:fixed;left:0;right:0;top:calc(52px + env(safe-area-inset-top));bottom:calc(54px + env(safe-area-inset-bottom))}
.ts iframe{display:block;width:100%;height:100%;border:0;background:var(--bg)}
@media (min-width:900px){.bar{left:64px}.ts{left:64px;bottom:0}}"""
