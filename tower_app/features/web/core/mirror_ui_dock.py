"""mirror_ui_dock.py — 电脑横屏全站统一最左 64px 极窄竖栏：顶部放「会话」＋用户自选固定功能，底部放「机器状态」＋「全部」，其余隐藏功能页全收进「全部」浮层。

「全部」浮层贴左下角向上展开，远离左上交通灯；悬停任意功能块右上角点图钉可随时固定到左栏或取消隐藏（不限数量），左栏图标支持直接上下拖拽排序与右键一键隐藏。
有没有生效只看 <html data-dock="docs orders issues quota">：<head> 里先套用（宽屏横屏、且没在设置里选「全展开竖条」），页面不闪；
没有这个标记时（竖屏、访客页、选了全展开竖条）样式一条都不匹配，和原来一模一样。手机另有标记 data-tabs 和样子，见 mirror_ui_phone，「全部」浮层共用这里的。
导航还是 mirror_nav 出的那一份 .tn，不删不搬：没放在外面的只是藏起来，点击、预取、右格都照旧认 .tn a；
「全部」浮层里点一个方块＝替用户点 .tn 里那个入口。机器状态（外面那格和浮层里那行）、设置也只是代开原来的面板。
偏好存本机：tn-rail="1" 竖栏展开全部入口；tn-pins=["docs",…] 左栏固定项与顺序；tn-tabs 手机底栏放哪三个。"""
import json

from tower_app.features.web.core import mirror_icons, mirror_plugins as plugins
from tower_app.features.web.core.mirror_features import MISSING
from tower_app.features.web.core.side_embed import PATHS

GROUPS = (("看一眼", ()),
          ("阅读", ()),
          ("干活", ()))


def _build_groups(base, items):
    """把有导航入口的插件合并进「全部」分组：未写 group_after 排在核心项前面，写了则紧跟对应项之后。"""
    front, pinned = {}, {}
    for one in items:
        if not one.nav:
            continue
        group, key, after = one.nav["group"] or "其他", one.nav["path"][1:], one.nav.get("group_after", "")
        (pinned if after else front).setdefault(group, []).append((key, after) if after else key)
    out = []
    for name, ks in base:
        row = [*front.pop(name, ()), *ks]
        for key, after in pinned.pop(name, ()):
            at = row.index(after) + 1 if after in row else len(row) - len(ks)
            row.insert(at, key)
        out.append((name, tuple(row)))
    for name in list(front) + [g for g in pinned if g not in front]:
        row = list(front.pop(name, ()))
        for key, after in pinned.pop(name, ()):
            at = row.index(after) + 1 if after in row else len(row)
            row.insert(at, key)
        out.append((name, tuple(row)))
    return tuple(out)


GROUPS = _build_groups(GROUPS, plugins.ALL)
KEYS = tuple(k for _, ks in GROUPS for k in ks)
_SPARE_PLUGINS = sorted((one for one in plugins.ALL if one.nav and one.nav["spare"]), key=lambda one: one.nav["rank"])
SPARE = tuple(one.nav["path"][1:] for one in _SPARE_PLUGINS)  # 常用里有没装的，按这个顺序补上


def _usual(where, size, *keys):
    """默认放哪几个：先放插件要的（按 rank 从小到大），再放核心默认项，没装的由 SPARE 补上。"""
    ours = [one.nav["path"][1:] for one in sorted((one for one in plugins.ALL if one.nav), key=lambda one: one.nav["rank"]) if where in one.nav["usual"]]
    return tuple(k for k in (*ours, *keys, *SPARE) if k not in MISSING)[:size]


DEFAULT = _usual("wide", 4)
TABS = _usual("phone", 3)  # 手机底栏：会话和「全部」之间的三格
WORDS = {"ledger": "记录 归档 停放", "plugins": "插件 扩展 功能 开关 市场 安装",
         "set": "设置 主题 字号 配色 快捷键 外观", "perf": "机器状态 内存 性能 卡 cpu",
         "reset": "恢复 默认 重置 左栏", "find": "查找 会话 搜索"}
WORDS.update({one.nav["path"][1:]: one.nav["words"] for one in plugins.ALL if one.nav})
WIDE = "(min-width:900px) and (orientation:landscape) and (min-height:500px)"  # 大屏手机横过来也有 900 宽，但很矮：不算电脑
PHONE = "(max-width:899px)"

HEAD = ('<script>(function(){var K=%s,m=matchMedia("%s"),h=matchMedia("%s"),r=document.documentElement,D=window.__tnBar={keys:K,wide:m,phone:h,'
        'rail:function(){try{return localStorage.getItem("tn-rail")==="1"}catch(e){return false}},'
        'saved:function(key,max,std){var a=null;try{a=JSON.parse(localStorage.getItem(key))}catch(e){}'
        'return Array.isArray(a)?a.filter(function(k,i){return K.indexOf(k)>-1&&a.indexOf(k)===i}).slice(0,max):std},'
        'pins:function(){return h.matches?this.saved("tn-tabs",3,%s):this.saved("tn-pins",K.length,%s)},'
        'put:function(){var d=r.dataset,p=this.pins(),n=h.matches?"tabs":m.matches&&!this.rail()?"dock":"";["tabs","dock"].forEach(function(x){if(x!==n)delete d[x]});if(!n)return;d[n]=p.join(" ");'
        'p.forEach(function(k,i){r.style.setProperty("--d-"+k,i+1)})}};D.put();[m,h].forEach(function(q){q.addEventListener("change",function(){D.put()})})})()</script>'
        % (json.dumps(KEYS), WIDE, PHONE, json.dumps(TABS), json.dumps(DEFAULT)))

# 直接打开（语音说「打开额度」、收藏、敲网址）功能页时，不停在没有列表的整页：回到刚才那条会话，把它开在右边。没有刚才的会话就回列表页、铺满。
# 右格那边认 d（chat/mirror_ui_sidepane.py），开不了会带 ?whole=1 回来：之后一直用整页，直到回会话页（tn-whole）。
# 待办提醒的通知带着 reminder：交给会话页去确认。转走以后这一页剩下的浏览器自己就不解析了，待办草稿不会被它取走。
# 不管讲解页的单篇（/docs/r）：命令行用独立窗口打开它就是为了专心读。
HOME = r"""<script>(function(){var r=document.documentElement,n=["reminder","reminder_at"];
function over(u){var p=u.pathname,q=new URLSearchParams(u.search);if(self!==top||r.dataset.dock===undefined||self.tnSide)return "";
try{var s=sessionStorage,l=s.getItem("tn-last")||"",t;if(PAGES_.indexOf(p.slice(1))<0||q.has("embed"))return "";
if(q.has("whole"))s.setItem("tn-whole","1");if(s.getItem("tn-whole"))return "";
t=new URLSearchParams();n.forEach(function(k){if(q.has(k))t.set(k,q.get(k));q.delete(k)});t=String(t);q=String(q);
s.setItem("tower-sidepane",JSON.stringify({d:1,u:p+(q&&"?"+q)+u.hash}));return (/^\/s\/[^\/]+$/.test(l)?l:"/s")+(t&&"?"+t)}catch(e){return ""}}
if(/^\/s(\/|$)/.test(location.pathname)&&self===top&&r.dataset.dock!==undefined)try{sessionStorage.removeItem("tn-whole")}catch(e){}
var to=over(location);if(to){location.replace(to);r.style.visibility="hidden"}
// 从没有列表的整页点过去、语音翻过去：先算好去哪，一步到，中间不白一下。会记下右边要开什么，真要走了才叫
if(self.__tnBar)self.__tnBar.over=function(u){return over(new URL(u,location.href))}})()</script>""".replace("PAGES_", json.dumps(sorted(p[1:] for p in PATHS - {"/docs/r"})))

_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="%s"/></svg>'
SCREEN = mirror_icons.path("monitor")
PIN = mirror_icons.path("pin")
RESET = mirror_icons.path("rotate-ccw")
FIND = "M11 4a7 7 0 100 14 7 7 0 000-14zM16 16l4 4"
_ALL_BTN = (
    '<button type="button" class="tn-more" id="tnAll" aria-haspopup="dialog" aria-expanded="false" aria-label="全部功能" title="全部功能">'
    + _SVG % "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z" + '<span>全部</span><i class="tn-new" hidden></i></button>'
)
_btn_cache = {}


def btn():
    """导航底部的扩展按钮（「全部」及插件提供的快捷入口），按开着的插件组合缓存。"""
    key = plugins.active_key()
    if key not in _btn_cache:
        extra = "".join(html for _, html in plugins.ask_all("nav.dock_btn") if html)
        _btn_cache[key] = extra + _ALL_BTN
    return _btn_cache[key]


def __getattr__(name):
    if name == "BTN":
        return btn()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

_D = "html[data-dock]:not(#_s):not(#_t)"  # 各主题给 .tn 的底色、边框带 !important，这里要压得过
CSS = (".tn-more,.tn-all{display:none}.tn-more{border-radius:12px;color:var(--faint)}.tn-more:hover{background:var(--line)}"  # 字色圆角悬停不加码：各主题给入口换色时能一起换
       + f"{_D} .tn>a,{_D} .tn .tn-set,{_D} .tn-perf>summary{{display:none!important}}"
       + "".join(f'{_D}[data-dock~="{k}"] .tn a[href="/{k}"]{{display:flex!important;order:var(--d-{k},9)}}' for k in KEYS)
       + f'{_D} .tn a[href="/s"]{{display:flex!important;order:0}}'
       + """
D_ .tn .tn-more{position:relative;order:50;display:flex;flex:none;flex-direction:column;align-items:center;justify-content:center;gap:3px;width:52px;height:52px;margin:0 auto;padding:0;border:0;font:600 11px var(--sans);cursor:pointer}
D_ .tn #tnMon{order:49;margin-top:auto}D_ #tnMon[data-level=warning] svg{color:var(--wait)}D_ #tnMon[data-level=critical] svg{color:var(--old)}
D_ .tn:not(:has(#tnMon)) #tnAll{margin-top:auto}
D_ .tn .tn-more:not(:hover){background:none}D_ .tn :is(a,.tn-more):focus-visible{outline:2px solid var(--acc);outline-offset:-2px}
D_ .tn :is(a[data-side],.tn-more[aria-expanded=true]){background:var(--sel)!important;color:var(--fg)!important}
D_ .tn{bottom:0;gap:6px;padding-bottom:12px;box-shadow:none}D_ .tn>a{height:52px}D_ .tn-perf{display:block;width:0;height:0}
.tn-new{position:absolute;left:calc(50% + 8px);top:7px;width:7px;height:7px;border-radius:50%;background:var(--old)}.tn-new[hidden]{display:none}
D_ .tn>a.tn-drag-over{outline:2px dashed var(--acc);outline-offset:-2px}
.tn-all.on{position:fixed;z-index:60;left:72px;bottom:12px;top:auto;box-sizing:border-box;display:flex;flex-direction:column;width:360px;max-height:calc(100dvh - 54px);border:1px solid var(--line);border-radius:var(--r-lg);background:var(--bg);color:var(--fg);box-shadow:0 12px 40px rgba(0,0,0,.28);overflow:hidden}
.ta-q{flex:none;display:flex;align-items:center;gap:10px;height:46px;padding:0 16px;border-bottom:1px solid var(--line);color:var(--faint)}
.tn-all svg{flex:none;width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.tn-all .ta-q input{flex:1;min-width:0;height:100%;padding:0;border:0;outline:0;background:none;color:var(--fg);font:var(--fz)/1.5 var(--sans)}.ta-q input::placeholder{color:var(--faint)}
.ta-l{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;padding:4px 10px 10px}
.ta-l h4{margin:10px 8px 4px;color:var(--faint);font:600 var(--fz-s)/1.5 var(--sans)}
.ta-g{display:grid;grid-template-columns:repeat(3,1fr);gap:4px}
.tn-all :is(.ta-c,.ta-r){border:0;border-radius:var(--r);background:none;color:var(--mute);font:500 var(--fz-s)/1.4 var(--sans);text-decoration:none;cursor:pointer}
.ta-c{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;height:64px}
.tn-all :is(.ta-c,.ta-r):hover{background:var(--sunk);color:var(--fg)}.tn-all :is(.ta-c,.ta-r):focus-visible{outline:2px solid var(--acc);outline-offset:-2px}
.tn-all .ta-c.on{background:var(--sel);color:var(--fg)}
.ta-c.pinned{color:var(--fg)}
.ta-pin{position:absolute;top:4px;right:4px;width:22px;height:22px;padding:0;border:0;border-radius:6px;background:none;color:var(--faint);display:flex;align-items:center;justify-content:center;opacity:0;cursor:pointer;transition:opacity .12s,background-color .12s,color .12s}
.ta-pin svg{width:13px;height:13px}
.ta-c.pinned .ta-pin{opacity:.85;color:var(--acc)}
.ta-c:hover .ta-pin,.ta-pin:focus-visible{opacity:1}
.ta-pin:hover{background:var(--sel);color:var(--fg)}
@media PHONE_{.ta-pin{display:none!important}}
.tn-ctx{position:fixed;z-index:75;min-width:144px;padding:4px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);box-shadow:0 10px 28px rgba(0,0,0,.32);display:none;flex-direction:column;gap:2px}
.tn-ctx.on{display:flex}
.tn-ctx button{height:32px;padding:0 10px;border:0;border-radius:7px;background:none;color:var(--fg);font:500 13px var(--sans);text-align:left;cursor:pointer}
.tn-ctx button:hover{background:var(--sunk)}
.ta-c i:not(.tn-num){position:absolute;left:calc(50% + 8px);top:9px;width:7px;height:7px;border-radius:50%;background:var(--old)}
.ta-c .tn-num{top:5px;left:calc(50% + 6px)}
.ta-f{flex:none;padding:6px 10px;border-top:1px solid var(--line)}
.ta-r{display:flex;align-items:center;gap:12px;width:100%;height:40px;padding:0 10px;text-align:left}.ta-r span{flex:none;white-space:nowrap}.ta-r small{min-width:0;margin-left:auto;overflow:hidden;color:var(--faint);font-size:var(--fz-s);text-overflow:ellipsis;white-space:nowrap}
.ta-r[data-bad] small{color:var(--old)}.ta-0{margin:0;padding:22px 8px;color:var(--faint);font-size:var(--fz-s);text-align:center}.tn-all [hidden]{display:none!important}
@media (prefers-reduced-motion:no-preference){.tn-all.on{animation:tn-all .14s ease-out}@keyframes tn-all{from{opacity:0;transform:translateY(6px)}}}
.dk-set{display:none}@media WIDE_{.dk-set{display:block}}@media PHONE_{.dk-set{display:block}.dk-set>.stg-pon{display:none}}
html:is([data-dock],[data-tabs]) :is(.nvl,.nvh,.nvz){display:none}html:not([data-dock]):not([data-tabs]) .dk-pins{display:none}
.dk-pins p{margin:0 0 10px;color:var(--mute);font-size:13px}.dk-g{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}@media (max-width:390px){.dk-g{grid-template-columns:1fr 1fr}}
.dk-g button{display:flex;align-items:center;gap:8px;min-height:40px;padding:0 12px;border:1px solid var(--line);border-radius:var(--r);background:var(--card);color:var(--mute);font:600 13px var(--sans);cursor:pointer}
.dk-g button:hover{color:var(--fg)}.dk-g button[aria-pressed=true]{background:var(--sel);border-color:var(--faint);color:var(--fg)}.dk-g button:disabled{opacity:.45;cursor:default}
.dk-g svg{flex:none;width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
""").replace("D_", _D).replace("WIDE_", WIDE).replace("PHONE_", PHONE)

PANEL = ('<div class="dk-set"><label class="stg-pon">竖栏展开全部入口<input type="checkbox" id="tnRail"></label>'
         '<div class="dk-pins"><h4 id="dkHead">常用放哪四个</h4><p id="dkTip"></p><div class="dk-g" id="dkPins"></div></div></div>')

JS = r"""<script>(function(){if(window.__tnBarUi)return;window.__tnBarUi=1;var D=window.__tnBar,G=__GROUPS__,W=__WORDS__,box=null,bg=null,q=null;if(!D)return;
var r=document.documentElement;
function src(k){return document.querySelector('.tn>a[href="/'+k+'"]')}
function name(a){return a.getAttribute("aria-label")||a.textContent.trim()}
function num(k){var e=document.getElementById("tn-num-"+k);return e&&!e.hidden?e.textContent:""}
function dot(k){var e=document.getElementById("tn-dot-"+k);return !!e&&!e.hidden}
function perf(){return document.getElementById("tn-perf")}
function phone(){return D.phone.matches}
// 机器那格跟着原来的圆点变色；没摆在外面的入口有新东西：点在「全部」上（窄到只剩「全部」时，样式里再补上告急；手机上机器也收在里面，告急一样点上）
function sync(){var i=document.querySelector("#tnAll .tn-new"),m=document.getElementById("tnMon"),g=perf();if(!i)return;var out=D.pins();
if(m&&g){var s=g.querySelector("summary").title;m.dataset.level=g.dataset.level;m.title=s;m.setAttribute("aria-label",s);m.setAttribute("aria-expanded",g.open?"true":"false")}
var on=D.keys.some(function(k){return (num(k)||dot(k))&&out.indexOf(k)<0})||phone()&&!!g&&g.dataset.level==="critical";if(i.hidden===on)i.hidden=!on}
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e}
function svg(d){return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+d+'"/></svg>'}
function canPin(){return !phone()&&r.dataset.dock!==undefined}
function savePins(a){try{localStorage.setItem(phone()?"tn-tabs":"tn-pins",JSON.stringify(a))}catch(x){}D.put();pins();sync();dragSync()}
function togglePin(k){if(!canPin()||D.keys.indexOf(k)<0)return;var a=mine(),i=a.indexOf(k);if(i>-1)a.splice(i,1);else a.push(k);savePins(a);if(isOpen()){build();filter()}}
function movePin(from,to){if(!canPin()||!from||!to||from===to)return;var a=mine(),i=a.indexOf(from),j=a.indexOf(to);if(i<0||j<0)return;a.splice(i,1);a.splice(j,0,from);savePins(a);if(isOpen()){build();filter()}}
function resetPins(){try{localStorage.removeItem("tn-pins")}catch(x){}D.put();pins();sync();dragSync();if(isOpen()){build();filter()}}
function hasCustomPins(){try{return localStorage.getItem("tn-pins")!==null}catch(x){return false}}
function cell(k){var a=src(k);if(!a)return null;var c=el("a","ta-c"),s=a.querySelector("svg"),n=num(k),pinned=canPin()&&mine().indexOf(k)>-1;c.setAttribute("href","/"+k);c.dataset.k=k;c.dataset.w=name(a)+" "+(W[k]||"");
if(s)c.innerHTML=svg(s.querySelector("path").getAttribute("d"));c.appendChild(el("span","",name(a)));
if(n){c.appendChild(el("i","tn-num",n));c.setAttribute("aria-label",name(a)+"，"+a.getAttribute("aria-description"))}else if(dot(k)){c.appendChild(el("i"));c.setAttribute("aria-label",name(a)+"，有新的")}
if(a.ariaCurrent||window.tnSide&&tnSide.active()==="/"+k){c.ariaCurrent="page";c.className+=" on"}
if(pinned)c.classList.add("pinned");
if(canPin()){var p=el("button","ta-pin");p.type="button";p.dataset.pin=k;p.setAttribute("aria-pressed",pinned?"true":"false");var lb=pinned?"从左栏隐藏":"固定到左栏";p.title=lb;p.setAttribute("aria-label",lb);p.innerHTML=svg("__PIN__");c.appendChild(p)}
return c}
function row(k,label,d,note,bad){var b=el("button","ta-r");b.type="button";b.dataset.do=k;b.dataset.w=W[k];b.innerHTML=svg(d);b.appendChild(el("span","",label));if(note)b.appendChild(el("small","",note));if(bad)b.dataset.bad="1";return b}
function build(){var l=box.querySelector(".ta-l"),f=box.querySelector(".ta-f"),known={};l.textContent="";f.textContent="";
var extra=[];document.querySelectorAll(".tn>a[href]").forEach(function(a){var k=a.getAttribute("href").slice(1);if(k&&k!=="s"&&D.keys.indexOf(k)<0)extra.push(k)});
G.concat(extra.length?[["其他",extra]]:[]).forEach(function(g){var h=el("h4","",g[0]),d=el("div","ta-g");g[1].forEach(function(k){if(known[k])return;known[k]=1;var c=cell(k);if(c)d.appendChild(c)});if(d.children.length){l.appendChild(h);l.appendChild(d)}});
var none=el("p","ta-0","没有找到这个功能");none.hidden=true;l.appendChild(none);
var g=perf(),t=g?(g.querySelector("summary").title||"").replace(/^[^：]*：/,"").split(" · ")[0]:"",set=document.querySelector("#tnSet path");
if(canPin()&&hasCustomPins())f.appendChild(row("reset","恢复默认左栏","__RESET__"));
if(phone()&&window.tnPalette)f.appendChild(row("find","搜索会话","__FINDP__"));  // 电脑用 ⌘P；手机没有键盘，入口放这里
f.appendChild(row("set","设置",set?set.getAttribute("d"):""));
f.appendChild(row("plugins","插件","__PUZZLE__"));  // 直达设置里的那一栏
if(g){var m=document.getElementById("tnMon"),v=row("perf","机器状态","__SCREEN__",t,g.dataset.level==="critical");if(m&&m.getClientRects().length)v.dataset.dup="1";f.appendChild(v)}}  // 外面已经摆着「机器」就不重复列，搜的时候才出
function hits(){return Array.prototype.filter.call(box.querySelectorAll(".ta-c,.ta-r"),function(x){return !x.hidden})}
function filter(){var t=q.value.trim().toLowerCase();box.querySelectorAll(".ta-c,.ta-r").forEach(function(x){x.hidden=t?x.dataset.w.toLowerCase().indexOf(t)<0:!!x.dataset.dup});
box.querySelectorAll(".ta-g").forEach(function(g){g.hidden=g.previousSibling.hidden=!g.querySelector(".ta-c:not([hidden])")});
box.querySelector(".ta-f").hidden=!box.querySelector(".ta-r:not([hidden])");box.querySelector(".ta-0").hidden=hits().length>0}
function isOpen(){return !!box&&box.classList.contains("on")}
function flag(on){document.querySelectorAll("#tnAll").forEach(function(b){b.setAttribute("aria-expanded",on?"true":"false")})}
function show(){if(!box){bg=el("div","ta-bg");box=el("div","tn-all");box.tabIndex=-1;box.setAttribute("role","dialog");box.setAttribute("aria-label","全部功能");
box.innerHTML='<label class="ta-q">__FIND__<input type="search" placeholder="找功能，比如「花费」「掉登录」" aria-label="找功能" autocomplete="off" spellcheck="false"></label><div class="ta-l"></div><div class="ta-f"></div>';q=box.querySelector("input");
q.addEventListener("input",filter);box.addEventListener("click",pick);window.tnSwipe(box,function(){return phone()&&!box.querySelector(".ta-l").scrollTop},function(){hide(true)});
box.addEventListener("mouseover",function(e){var c=e.target.closest(".ta-c"),a=c&&src(c.dataset.k);if(c)e.stopPropagation();if(a&&!c.contains(e.relatedTarget))a.dispatchEvent(new Event("mouseover",{bubbles:true}))})}  // 先取好页面那套只认 .tn 里的入口，又是「来一个就取消上一个」：方块自己的这下不往上传
if(box.parentNode!==document.body)document.body.append(bg,box);q.value="";build();filter();var n=document.querySelector(".tn"),low=!n||!n.getClientRects().length;  // 对话页没有底栏：贴着屏幕底
[bg,box].forEach(function(x){x.classList.add("on");x.classList.toggle("low",low)});flag(true);if(phone())tnLayer.push(off);(phone()?box:q).focus({preventScroll:true})}  // 手机上不弹键盘
function off(){[bg,box].forEach(function(x){x.classList.remove("on")});flag(false)}
function hide(back,then){if(!isOpen())return;off();tnLayer.pop(then);var b=document.getElementById("tnAll");if(back&&b)b.focus({preventScroll:true})}
function pick(e){var p=e.target.closest&&e.target.closest(".ta-pin");if(p){e.preventDefault();e.stopPropagation();togglePin(p.dataset.pin);return}
var t=e.target.closest(".ta-c,.ta-r");if(!t||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;e.preventDefault();e.stopPropagation();
if(t.dataset.k)return phone()?leave(src(t.dataset.k)):(hide(),src(t.dataset.k).click());
if(t.dataset.do==="reset"){resetPins();return}
hide(false,t.dataset.do==="set"?function(){document.getElementById("tnSet").click()}:t.dataset.do==="plugins"?tnPlugins:t.dataset.do==="find"?tnPalette:look)}
// 手机：换页顶掉浮层占的那条后退记录，返回时直接回到这一页；额度在对话里盖一张卡片（chat/mirror_ui_quotacard.py）
function leave(a){if(a.ariaCurrent)return hide();off();if(!window.tnCard||!tnCard.open(a))location.replace(a.href)}
function look(){var g=perf(),x=g&&g.querySelector(".tn-perf-close");if(g)g.open=true;if(x)x.focus()}
document.addEventListener("click",function(e){var t=e.target.closest?e.target:null;if(!t)return;
if(t.closest("#tnMon"))setTimeout(look,0);  // 等「点外面就收起」那些先走完，不然刚打开又被收掉
if(t.closest("#tnAll")){if(isOpen())hide(true);else show();return}
if(!isOpen()||box.contains(t))return;var a=phone()&&t.closest(".tn>a[href]");if(a&&!e.defaultPrevented&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey){e.preventDefault();leave(a)}else hide()});
window.addEventListener("blur",function(){setTimeout(function(){var a=document.activeElement;if(a&&a.tagName==="IFRAME")hide()},0)});  // 点进右格、讲解页这些小窗，外面收不到点击
window.addEventListener("pagehide",function(){if(isOpen())off()});window.addEventListener("popstate",function(){hide()});
document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest("a[href]");if(!a||a.target||a.hasAttribute("download")||a.origin!==location.origin||a.pathname===location.pathname||e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
var to=window.__tnBar&&__tnBar.over&&__tnBar.over(a.href);if(to){e.preventDefault();location.href=to}});
// 回会话：回到刚才那条，不落在空列表上
window.addEventListener("pagehide",function(){if(/^\/s\/[^\/]+$/.test(location.pathname))try{sessionStorage.setItem("tn-last",location.pathname)}catch(e){}});
document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest('.tn>a[href="/s"]');if(!a||r.dataset.dock===undefined||e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
var last="";try{last=sessionStorage.getItem("tn-last")||""}catch(x){}if(/^\/s\/[^\/]+$/.test(last)&&last!==location.pathname){e.preventDefault();location.href=last}});
window.addEventListener("keydown",function(e){if(!isOpen()||e.isComposing||e.keyCode===229)return;var k=e.key,l=hits(),i=l.indexOf(document.activeElement);
if(k==="Escape"){e.preventDefault();e.stopImmediatePropagation();hide(true)}
else if(k==="Enter"&&document.activeElement===q){e.preventDefault();e.stopImmediatePropagation();if(q.value.trim()&&l[0])l[0].click()}
else if(/^Arrow/.test(k)&&!e.metaKey&&!e.ctrlKey&&!e.altKey&&!(document.activeElement===q&&(k==="ArrowLeft"||k==="ArrowRight"))){e.preventDefault();e.stopImmediatePropagation();
var n=i<0?(k==="ArrowDown"?0:-1):k==="ArrowRight"?i+1:k==="ArrowLeft"?i-1:near(l,i,k==="ArrowDown"?1:-1);if(n<0||n===undefined)q.focus();else if(l[n])l[n].focus()}},true);
function near(l,i,dir){var a=l[i].getBoundingClientRect(),best=-1,gap=1e9;l.forEach(function(x,j){var b=x.getBoundingClientRect(),y=(b.top-a.top)*dir,d=y*4+Math.abs(b.left+b.width/2-a.left-a.width/2);if(y>4&&d<gap){gap=d;best=j}});return best<0&&dir>0?i:best}
// 左侧竖栏直接上下拖拽排序 + 右键一键隐藏
var dragK="",ctx=null,ctxK="";
function dragSync(){var on=canPin();document.querySelectorAll(".tn>a[href]").forEach(function(a){var k=a.getAttribute("href").slice(1);if(k&&k!=="s"&&D.keys.indexOf(k)>-1)a.draggable=on})}
function ctxHide(){if(ctx)ctx.classList.remove("on");ctxK=""}
document.addEventListener("dragstart",function(e){if(!canPin())return;var a=e.target.closest&&e.target.closest(".tn>a[href]");if(!a)return;var k=a.getAttribute("href").slice(1);if(!k||k==="s"||D.keys.indexOf(k)<0)return;dragK=k;if(e.dataTransfer){e.dataTransfer.effectAllowed="move";try{e.dataTransfer.setData("text/plain",k)}catch(x){}}});
document.addEventListener("dragover",function(e){if(!dragK||!canPin())return;var a=e.target.closest&&e.target.closest(".tn>a[href]");if(!a)return;var k=a.getAttribute("href").slice(1);if(!k||k==="s"||k===dragK||D.keys.indexOf(k)<0)return;e.preventDefault();if(e.dataTransfer)e.dataTransfer.dropEffect="move";a.classList.add("tn-drag-over")});
document.addEventListener("dragleave",function(e){var a=e.target.closest&&e.target.closest(".tn>a[href]");if(a&&!a.contains(e.relatedTarget))a.classList.remove("tn-drag-over")});
document.addEventListener("drop",function(e){if(!dragK||!canPin())return;var a=e.target.closest&&e.target.closest(".tn>a[href]");if(!a)return;a.classList.remove("tn-drag-over");var k=a.getAttribute("href").slice(1);if(!k||k==="s"||k===dragK||D.keys.indexOf(k)<0)return;e.preventDefault();movePin(dragK,k);dragK=""});
document.addEventListener("dragend",function(){dragK="";document.querySelectorAll(".tn>a.tn-drag-over").forEach(function(a){a.classList.remove("tn-drag-over")})});
document.addEventListener("contextmenu",function(e){if(!canPin())return;var a=e.target.closest&&e.target.closest(".tn>a[href]");if(!a){ctxHide();return}
var k=a.getAttribute("href").slice(1);if(!k||k==="s"||D.keys.indexOf(k)<0){ctxHide();return}
e.preventDefault();ctxK=k;if(!ctx){ctx=el("div","tn-ctx");ctx.setAttribute("role","menu");document.body.appendChild(ctx);
ctx.addEventListener("click",function(ev){var b=ev.target.closest("button");if(!b)return;ev.preventDefault();ev.stopPropagation();var op=b.dataset.op,tk=ctxK;ctxHide();if(op==="hide"&&tk)togglePin(tk);else if(op==="reset")resetPins()})}
ctx.innerHTML='<button type="button" data-op="hide">从左栏隐藏</button>'+(hasCustomPins()?'<button type="button" data-op="reset">恢复默认左栏</button>':"");
ctx.style.left=Math.min(e.clientX+6,innerWidth-160)+"px";ctx.style.top=Math.min(e.clientY+6,innerHeight-80)+"px";ctx.classList.add("on")});
document.addEventListener("click",function(e){if(ctx&&ctx.classList.contains("on")&&!ctx.contains(e.target))ctxHide()});
window.addEventListener("keydown",function(e){if(e.key==="Escape"&&ctx&&ctx.classList.contains("on")){e.preventDefault();e.stopImmediatePropagation();ctxHide()}},true);
// 设置「导航」：用回竖条、左栏自选（手机底栏最多三个）
function mine(){return D.pins().filter(src)}  // 业务开关关掉的入口不占名额
function max(){return phone()?3:D.keys.length}
function tidy(){var on=r.dataset.dock!==undefined||r.dataset.tabs!==undefined;[[".dk-set",!D.wide.matches&&!phone()],[".dk-set>.stg-pon",phone()],[".dk-pins",!on],[".nvl",on],[".nvh",on],[".nvz",on]].forEach(function(x){document.querySelectorAll("#stg "+x[0]).forEach(function(e){e.hidden=x[1]})})}  // 设置搜索只认 hidden
function pins(){var g=document.getElementById("dkPins"),c=document.getElementById("tnRail");tidy();if(c)c.checked=D.rail();if(!g)return;var on=mine();g.textContent="";
D.keys.forEach(function(k){var a=src(k);if(!a)return;var b=el("button","");b.type="button";b.dataset.k=k;b.innerHTML=svg(a.querySelector("path").getAttribute("d"));b.appendChild(el("span","",name(a)));
var yes=on.indexOf(k)>-1;b.setAttribute("aria-pressed",yes?"true":"false");b.disabled=!yes&&on.length>=max();g.appendChild(b)});
if(phone()){document.getElementById("dkHead").textContent="底栏放哪三个";document.getElementById("dkTip").textContent=on.length>=3?"已经选满三个，想换就先点掉一个。其余的都在「全部」里。":"还能再选 "+(3-on.length)+" 个，按点的先后排。"}
else{document.getElementById("dkHead").textContent="左栏显示哪些功能";document.getElementById("dkTip").textContent="已固定 "+on.length+" 个，可在「全部」里悬停点图钉增删，或在左栏直接拖拽排序。"}}
document.addEventListener("click",function(e){var t=e.target;if(!t.closest)return;if(t.closest("#tnSet")||t.closest('#stg button[data-cat="nav"]'))pins();
var b=t.closest("#dkPins button");if(!b)return;var a=mine(),i=a.indexOf(b.dataset.k);if(i>-1)a.splice(i,1);else a.push(b.dataset.k);savePins(a)});
function relay(){D.put();dragSync();window.dispatchEvent(new Event("resize"))}  // 左边让不让位变了：小球、右格、机器圆点重新量
document.addEventListener("change",function(e){if(!e.target||e.target.id!=="tnRail")return;try{if(e.target.checked)localStorage.setItem("tn-rail","1");else localStorage.removeItem("tn-rail")}catch(x){}relay();pins()});
[D.wide,D.phone].forEach(function(m){m.addEventListener("change",function(){pins();sync();dragSync()})});  // 开着设置拉宽拉窄：该出现的换过来
window.addEventListener("storage",function(e){if(/^tn-(rail|pins|tabs)$/.test(e.key)){ctxHide();relay();pins();sync();if(isOpen()){build();filter()}}});
function chain(){var esc0=window.tnEsc;window.tnEsc=function(e){if(isOpen()&&e.key==="Escape"){if(e.isComposing||e.keyCode===229)return true;if(e.preventDefault)e.preventDefault();if(e.stopImmediatePropagation)e.stopImmediatePropagation();hide(true);return true}return esc0?esc0(e):false}}  // 光标在回复框里时 Esc 走这条链：先收浮层，不停会话；正在选字时归输入法，浮层留着
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",chain,{once:true});else chain();
window.tnBar={sync:sync,open:isOpen,hide:hide};sync();dragSync()})()</script>""".replace("__GROUPS__", json.dumps(GROUPS, ensure_ascii=False)).replace("__WORDS__", json.dumps(WORDS, ensure_ascii=False)).replace("__SCREEN__", SCREEN).replace("__PIN__", PIN).replace("__RESET__", RESET).replace("__PUZZLE__", mirror_icons.path("puzzle")).replace("__FINDP__", FIND).replace("__FIND__", _SVG % FIND)
