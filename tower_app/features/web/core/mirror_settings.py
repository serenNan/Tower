"""mirror_settings.py — 镜像各页共用的「设置」弹层（外观、主题、配色与字体大小）和字号倍率。
倍率 --ui 挂在 <html> 上（<head> 里的小脚本从 localStorage 读，读不到按标准 100%，页面不闪）；页面样式里写死 px 的 font-size / font 简写
在出页时由 scale() 改成 calc(Npx * var(--ui))，不用 CSS zoom（会弄坏 100vh 铺满）。设置存在每台设备自己的 localStorage。
入口按钮在 mirror_nav（宽屏左栏最底、手机固定在右上角），弹层 HTML/CSS/JS 都在这里；App 里由 WebScripts 往 .stg-more 加「App 设置」。"""
import re
from tower_app.features.web.core import settings_search

import tower_app.features.web.core.mirror_pwa as mirror_pwa
import tower_app.features.web.core.mirror_ui_appearance as appearance
import tower_app.features.web.core.mirror_ui_appinfo as appinfo
import tower_app.features.web.core.mirror_ui_menubar as menubar
import tower_app.features.web.core.mirror_ui_layout as layout
import tower_app.features.web.core.mirror_ui_plugins as plugset
import tower_app.features.web.core.mirror_ui_soft as soft
import tower_app.features.web.core.mirror_ui_themes as ui_themes
import tower_app.features.web.core.mirror_ui_bgalpha as bgalpha
import tower_app.features.web.core.mirror_ui_chatstyle as chatstyle
import tower_app.features.web.core.mirror_ui_dock as dock
import tower_app.features.web.core.mirror_ui_navprefs as navprefs
import tower_app.features.web.core.mirror_plugins as plugins
import tower_app.features.web.core.mirror_ui_jumpset as jumpset
import tower_app.features.web.chat.mirror_ui_waitlist as waitlist
import tower_app.features.web.core.mirror_ui_viewer as viewer
import tower_app.features.web.core.side_embed as side_embed
import tower_app.features.sessions.launch.mirror_ui_openset as openset
import tower_app.features.web.core.mirror_ui_small_model as smallset
import tower_app.features.web.core.mirror_ui_ai_tools as aiset
import tower_app.features.web.home.mirror_autosort as autosort

KEY = "tn-ui"
LEVELS = ((90, "小"), (100, "标准"), (115, "大"), (130, "特大"), (145, "超大"))
_PCTS = ",".join(str(p) for p, _ in LEVELS)

# Tower Lite 的「标准」整体小一档，正文不随窗口宽度变；别处照旧。tnScale：设置里的百分数 -> 实际倍率
HEAD = ('<script>try{var r=document.documentElement,lite=/TowerLite\\//.test(navigator.userAgent),v=0;'
        'window.tnScale=function(p){return p/100*(lite?.9:1)};'
        'try{v=+localStorage.getItem("%s")}catch(e){}if([%s].indexOf(v)>-1)r.dataset.ui=v;else v=0;'
        'if(v||lite)r.style.setProperty("--ui",window.tnScale(v||100));'
        'if(lite)r.style.setProperty("--fz","calc(17px*var(--ui))")}catch(e){}</script>' % (KEY, _PCTS))

_FS = re.compile(r"(?<![-\w])font-size:(\d+(?:\.\d+)?)px")
_FONT = re.compile(r"(?<![-\w])(font:(?:[^;}{]*?\s)?)(\d+(?:\.\d+)?)px")  # 字号紧跟 font: 的（font:15px/1.6）也要认


_STYLE = re.compile(r"(<style\b[^>]*>)(.*?)(</style>)", re.S | re.I)


def scale(css):
    css = _FS.sub(r"font-size:calc(\1px*var(--ui,1))", css)
    return _FONT.sub(r"\1calc(\2px*var(--ui,1))", css)


GEAR = ("M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z")

BTN = ('<button type="button" class="tn-set" id="tnSet" aria-label="设置" title="设置"><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true">'
       f'<path d="{GEAR}"/></svg></button>')

CATS = (("look", "外观"), ("notify", "通知"), ("app", "App"), ("voice", "语音"), ("nav", "导航"), ("focus", "专注"), ("open", "打开方式"), ("ai", "AI 工具"), ("small_model", "小模型"))  # 左侧分类；App 里 WebScripts 往分类栏底部的 .stg-more 加「App 设置」
_FONT_LV = ('<h4>字体大小</h4><div class="stg-lv">'
            + "".join(f'<button type="button" data-ui="{p}" aria-pressed="false">{n}<small>{p}%</small></button>' for p, n in LEVELS)
            + '</div><div class="stg-pv"><b>预览</b>会话列表里的标题和正文，大概就是这个大小。<small>小字、提示、表头。</small></div>')
_BODY = {"look": appearance.PANEL + chatstyle.PANEL + layout.PANEL + ui_themes.PANEL + bgalpha.PANEL + autosort.PANEL + (jumpset.PANEL if waitlist.ON else "") + _FONT_LV, "notify": "", "app": menubar.PANEL + appinfo.PANEL, "voice": "", "nav": dock.PANEL + navprefs.PANEL, "focus": "", "open": openset.PANEL, "ai": aiset.PANEL, "small_model": smallset.PANEL}

CATS += (("keys", "快捷键"), ("plugins", "插件"))
_BODY["plugins"] = plugset.PANEL
_BODY["keys"] = settings_search.EDITOR
_panel_cache = {}
_head_cache = {}


def _own_cat(cat, name):
    """两样都直接拼进页面，只收简单的字。"""
    return (isinstance(cat, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", cat)
            and isinstance(name, str) and re.fullmatch(r"[\w ]{1,12}", name))


def panel():
    """设置弹层 HTML：合并插件提供的 settings.panel，内容为空的分类自动隐藏，按开着的插件组合缓存。"""
    key = plugins.active_key()
    if key not in _panel_cache:
        body, cats = dict(_BODY), list(CATS)
        for _, item in plugins.ask_all("settings.panel"):
            if not isinstance(item, dict) or not isinstance(item.get("html"), str):
                continue
            cat, name = item.get("cat"), item.get("name")
            if cat not in body and _own_cat(cat, name):  # 插件自带的分类：排在它说的那一类后面，没说就排最后
                at = next((i for i, (c, _) in enumerate(cats, 1) if c == item.get("after")), len(cats))
                cats.insert(at, (cat, name))
                body[cat] = ""
            if cat in body:
                body[cat] += item["html"]
        shown = [(c, n) for c, n in cats if body.get(c)]
        _panel_cache[key] = (
            '<div class="stg" id="stg" hidden><div class="stg-bg" data-x></div><div class="stg-p" role="dialog" aria-label="设置">'
            '<div class="stg-h"><b>设置</b><button type="button" class="stg-c" data-x aria-label="关闭">×</button></div>' + settings_search.RESULTS +
            '<div class="stg-body"><div class="stg-nav">' + settings_search.SEARCH + '<div class="stg-side" role="tablist" aria-label="设置分类">'
            + "".join(f'<button type="button" role="tab" class="stg-tab" data-cat="{c}" aria-selected="{"true" if i == 0 else "false"}">{n}</button>' for i, (c, n) in enumerate(shown))
            + '<div class="stg-more"></div></div></div><div class="stg-main">'
            + "".join(f'<section data-cat="{c}" role="tabpanel"{"" if i == 0 else " hidden"}>{body[c]}</section>' for i, (c, _) in enumerate(shown))
            + '</div></div></div></div>'
        )
    return _panel_cache[key]


def _page_head(hook="page.head"):
    key = hook, plugins.active_key()
    if key not in _head_cache:
        _head_cache[key] = "".join(text for _, text in plugins.ask_all(hook) if text)
    return _head_cache[key]


def __getattr__(name):
    if name == "PANEL":
        return panel()
    if name == "JS":
        return js()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

CSS = appearance.PANEL_CSS + menubar.CSS + appinfo.CSS + layout.CSS + chatstyle.PANEL_CSS + ui_themes.PANEL_CSS + bgalpha.PANEL_CSS + navprefs.CSS + openset.CSS + jumpset.PANEL_CSS + """.tn .tn-set{border:0;background:none;font-family:inherit;cursor:pointer}
.stg[hidden]{display:none}.stg{position:fixed;inset:0;z-index:2147483000;display:flex;align-items:center;justify-content:center}
.stg-bg{position:absolute;inset:0;background:rgba(0,0,0,.45)}
/* 语音圆钮挂在 body 外面，手机会话页里会压住弹层右侧的开关：开着设置就收起来 */html:has(>body>#stg:not([hidden]))>tower-voice{visibility:hidden}
.stg-p{position:relative;display:flex;flex-direction:column;width:min(880px,94vw);height:min(620px,86vh);overflow:hidden;padding:0;border-radius:16px;background:var(--bg);color:var(--fg);border:1px solid var(--line);box-shadow:0 12px 40px rgba(0,0,0,.35)}
.stg-h{flex:none;display:flex;justify-content:space-between;align-items:center;height:57px;padding:0 18px 0 22px;border-bottom:1px solid var(--line);font-size:17px}
.stg-body{flex:1;display:flex;min-height:0}
.stg-nav{flex:none;width:190px;min-width:0;display:flex;flex-direction:column;border-right:1px solid var(--line);background:var(--sunk)}
.stg-side{flex:1;min-width:0;min-height:0;display:flex;flex-direction:column;gap:4px;padding:10px 12px 14px;overflow:auto}
.stg-tab{flex:none;text-align:left;padding:10px 12px;border:0;border-radius:10px;background:none;color:var(--fg);font:600 14px var(--sans);cursor:pointer}
.stg-tab:hover{background:var(--line)}.stg-tab[aria-selected=true]{background:var(--fg);color:var(--bg)}
.stg-side .stg-more{margin-top:auto}.stg-more .tw-set{margin-top:0!important;padding:9px 8px!important;font-size:12px!important}
.stg-main{flex:1;min-width:0;overflow:auto;padding:20px 26px 26px}.stg-main>section{max-width:540px}.stg-c{border:0;background:none;color:var(--mute);font-size:26px;line-height:1;cursor:pointer;padding:0 4px;position:relative}@media(pointer:coarse){.stg-c:after{content:"";position:absolute;inset:-9px -12px}}
.stg h4{margin:0 0 8px;font-size:13px;color:var(--mute)}
.stg-pv{margin-top:14px;padding:12px 14px;border-radius:10px;background:var(--sunk);font-size:15px;line-height:1.6}.stg-pv b{display:block;margin-bottom:2px}.stg-pv small{display:block;margin-top:4px;font-size:12px;color:var(--mute)}
@media (max-width:899px){.stg{align-items:flex-end}.stg-p{width:100%;height:min(80vh,640px);border-radius:16px 16px 0 0;border-width:1px 0 0}
.stg-body{flex-direction:column}.stg-nav{position:relative;width:100%;border-right:0}
.stg-side{flex-direction:row;align-items:center;padding:8px 12px;border-bottom:1px solid var(--line);overflow-x:auto;overflow-y:hidden;overscroll-behavior:contain;scrollbar-width:none}
.stg-side::-webkit-scrollbar{display:none}
.stg-nav::before,.stg-nav::after{content:"‹";position:absolute;z-index:1;top:0;bottom:0;width:26px;display:flex;align-items:center;justify-content:center;color:var(--mute);background:linear-gradient(to right,var(--sunk) 35%,transparent);pointer-events:none;opacity:0}
.stg-nav::after{content:"›";right:0;justify-content:flex-end;padding-right:4px;background:linear-gradient(to left,var(--sunk) 35%,transparent)}
.stg-nav::before{left:0;justify-content:flex-start;padding-left:4px}
.stg-nav[data-l="1"]::before,.stg-nav[data-r="1"]::after{opacity:1}
.stg-tab{white-space:nowrap}.stg-side .stg-more{margin:0 0 0 auto;flex:none}.stg-main{padding:16px 18px calc(24px + env(safe-area-inset-bottom))}}"""

CSS += settings_search.CSS + smallset.CSS + autosort.PANEL_CSS
_JS_REST = plugset.JS + ui_themes.PANEL_JS + menubar.JS + appinfo.JS + autosort.PANEL_JS + """<script>(function(){if(window.__tnSet)return;window.__tnSet=1;  // 全部挂 document 委托：会话页换页只换顶栏 DOM（脚本不会重跑），元素上的监听器会跟着旧节点丢掉
function G(){var a=document.querySelectorAll("#stg");if(!a.length)return null;var g=a[a.length-1],i;  /* 全页只留一个，且挂 body 末尾：放在 sticky 顶栏里会被它的层叠上下文压在阅读区下面；会话页换顶栏会带进新的一份，在这里去重 */
for(i=0;i<a.length;i++)if(a[i].parentNode===document.body)g=a[i];
for(i=0;i<a.length;i++)if(a[i]!==g)a[i].remove();
if(g.parentNode!==document.body)document.body.appendChild(g);return g}
function cur(){try{return +localStorage.getItem("%s")||100}catch(e){return 100}}
function phone(){return !!window.matchMedia&&window.matchMedia("(max-width:899px)").matches}
function nav(g){return g?g.querySelector(".stg-nav"):null}
function side(g){return g?g.querySelector(".stg-side"):null}
function selTab(g){return g?g.querySelector('.stg-tab[aria-selected="true"]'):null}
function hints(g){var n=nav(g),s=side(g);if(!n||!s)return;if(!phone()||g.hidden){n.dataset.l="";n.dataset.r="";return}
n.dataset.l=s.scrollLeft>1?"1":"";n.dataset.r=s.scrollLeft+s.clientWidth<s.scrollWidth-1?"1":""}
function reveal(g,el){var s=side(g),t=el||selTab(g);if(!s||!t||g.hidden||!phone()||s.scrollWidth<=s.clientWidth)return;
var sr=s.getBoundingClientRect(),tr=t.getBoundingClientRect(),pad=28;
if(tr.left<sr.left+pad)s.scrollLeft=Math.max(0,s.scrollLeft-(sr.left+pad-tr.left));
else if(tr.right>sr.right-pad)s.scrollLeft=Math.min(s.scrollWidth-s.clientWidth,s.scrollLeft+(tr.right-(sr.right-pad)));
hints(g)}
function mark(){var g=G();if(!g)return;var c=cur();g.querySelectorAll("[data-ui]").forEach(function(x){x.setAttribute("aria-pressed",+x.dataset.ui===c?"true":"false")})}
function size(v){var r=document.documentElement;r.style.setProperty("--ui",window.tnScale?window.tnScale(v):v/100);r.dataset.ui=v;mark();var g=G();reveal(g);hints(g)}
function put(v){try{localStorage.setItem("%s",v)}catch(e){}size(v)}
window.addEventListener("storage",function(e){if(e.key==="%s"||e.key===null)size(cur())});
function closeStg(g){if(!g)return;g.hidden=true;if(typeof location!=="undefined"&&location.hash==="#settings"&&typeof history!=="undefined"&&history.replaceState)try{history.replaceState(history.state,"",location.pathname+location.search)}catch(e){}}
function syncHash(){var g=G();if(!g||typeof location==="undefined")return;if(location.hash==="#settings"){mark();g.hidden=false;reveal(g);hints(g)}else if(!g.hidden)g.hidden=true}
document.addEventListener("click",function(e){var g=G(),t=e.target;if(!g||!t.closest)return;
if(t.closest("#tnSet")){mark();g.hidden=false;reveal(g);hints(g);return}
if(!t.closest("#stg"))return;var c=t.closest("#stg button[data-cat]");if(c){g.querySelectorAll("[data-cat]").forEach(function(x){if(x.tagName==="BUTTON")x.setAttribute("aria-selected",x===c?"true":"false");else x.hidden=x.dataset.cat!==c.dataset.cat});reveal(g,c);return}var u=t.closest("#stg [data-ui]");if(u)  /* 不能裸 [data-ui]：选过字号后 <html data-ui> 也匹配，× 和遮罩就关不掉 */put(+u.dataset.ui);else if(t.closest("[data-x]"))closeStg(g)});
document.addEventListener("keydown",function(e){var g=G();if(e.key==="Escape"&&g)closeStg(g)});
syncHash();document.addEventListener("DOMContentLoaded",syncHash);window.addEventListener("hashchange",syncHash);
document.addEventListener("scroll",function(e){var t=e.target;if(!t||!t.classList||!t.classList.contains("stg-side"))return;var g=G();if(g&&t===side(g))hints(g)},true);
if(window.ResizeObserver)try{var ro=new ResizeObserver(function(){var g=G();if(!g||g.hidden)return;reveal(g);hints(g)});var ob=function(){var g=G(),s=side(g);if(s)ro.observe(s)};ob();document.addEventListener("DOMContentLoaded",ob);window.addEventListener("load",ob)}catch(e){}
window.addEventListener("resize",function(){var g=G();if(!g||g.hidden)return;reveal(g);hints(g)})})()</script>""" % (KEY, KEY, KEY) + navprefs.JS + openset.JS + smallset.JS + aiset.JS + jumpset.JS


def js():
    return settings_search.js() + _JS_REST


def inject(page):
    """整页 HTML -> 所有 <style> 里的 px 字号跟 --ui 走 + head 里先读倍率 + PWA 标签（讲解页正文是用户自己的 html，不走这里）。"""
    page = re.sub(r'(<head\b[^>]*>)', lambda m: m[0] + soft.HEAD + appearance.HEAD + ("" if side_embed.on() else layout.HEAD) + ui_themes.HEAD + bgalpha.HEAD + chatstyle.HEAD + _page_head() + jumpset.HEAD, page, count=1, flags=re.I)
    page = _STYLE.sub(lambda m: m[1] + scale(m[2]) + m[3], page)  # 每个 <style> 块都改，不只第一个
    # 导航默认值依赖视口宽度，等页面自己的 viewport 标签解析后再套用。
    return mirror_pwa.inject(page.replace("</head>", navprefs.HEAD + dock.HEAD + dock.HOME + HEAD + viewer.HEAD + _page_head("page.head_end") + "</head>", 1))
