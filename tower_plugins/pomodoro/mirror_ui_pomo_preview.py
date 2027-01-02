"""mirror_ui_pomo_preview.py — 预览副本专用页 `/pomo-preview`：顶部六个状态按钮 + 一个真页面的 iframe。

为什么这么搭：番茄钟的六种观感（未开始 / 跑着 / 暂停 / 休息遮罩 / 遮罩淡出 / 休息结束二选一）只有在真页面里才看得出来，
另画一张假图必然跟真实观感脱节。所以 iframe 里跑的是**同一个** mirror_ui_pomodoro 状态机与 DOM（同一份 HEAD、同一份胶囊/遮罩），
只是把 localStorage 键前缀换成 tn-pomo-preview-（见 window.__tnPomoNs），点按钮只改这份隔离状态，用户自己的 tn-pomo* 一点不碰。

iframe 而不是同页：手机宽度预览得让媒体查询真的按 390px 走，缩容器做不到；同源 iframe 的视口就是那个宽度，
胶囊让开设置齿轮、遮罩铺满 390px 这些都能照实看到。父页因此不带任何番茄钟 DOM（胶囊/遮罩只在 iframe 里）。

挂载条件：只有 `TOWER_PREVIEW=1` 的预览副本注册这条路由（见 mirror_route_table），正式 8792 上 /pomo-preview 照旧 404；
也没有写接口。深浅色只按 URL 参数改 html[data-theme] 与媒体条件，不写 tn-appearance。
"""
import tower_app.features.web.core.mirror_nav as mirror_nav
from tower_plugins.pomodoro import mirror_ui_pomodoro as pomo
from tower_app.features.web.core.ui_theme import TOKENS

NS = "tn-pomo-preview-"  # 预览专用键前缀：真实 tn-pomo-* 一个字节都不读不写

# 六种状态：id 进 URL 与按钮，note 是按钮下面那一句人话，seed 决定 iframe 载入时把状态机摆到哪儿。
STATES = (
    ("idle", "① 未开始", "空闲：胶囊 25:00、环是整圈，点左边图标一键开始，点数字展开重置/跳过休息。"),
    ("work", "② 跑着·工作", "工作第 1 轮在跑：环按剩余时间画，左图标变暂停键，点一下暂停。"),
    ("paused", "③ 暂停", "暂停后环和数字停在原处，再点一次接着走，不重新计时。"),
    ("rest", "④ 休息·遮罩", "工作到点自动进休息：整页遮罩 + 大倒计时 + 咖啡杯 + 跳过休息。"),
    ("rest-faded", "⑤ 休息·淡出", "休息时动鼠标/按键，遮罩淡出可穿透，胶囊改显示休息剩余，静止 60 秒重新压暗。"),
    ("rest-done", "⑥ 休息结束", "休息倒计时归零：遮罩不退（动鼠标也不淡出），中央只有「下一轮」（开工计时）和「暂停」（停在工作、不计时）。"),
)

# 种子（秒）：工作 25 分钟里的 18:20，休息 5 分钟里的 4:32；deadline / awakeUntil 在 iframe 里按本机时钟算。
SEEDS = {
    "idle": {"phase": "work", "left": 25 * 60, "running": False, "rounds": 0, "awake": False},
    "work": {"phase": "work", "left": 18 * 60 + 20, "running": True, "rounds": 0, "awake": False},
    "paused": {"phase": "work", "left": 18 * 60 + 20, "running": False, "rounds": 0, "awake": False},
    "rest": {"phase": "rest", "left": 4 * 60 + 32, "running": True, "rounds": 1, "awake": False},
    "rest-faded": {"phase": "rest", "left": 4 * 60 + 32, "running": True, "rounds": 1, "awake": True},
    "rest-done": {"phase": "rest", "left": 0, "running": False, "rounds": 1, "awake": False, "done": True},
}
IDLE_SEC = 60  # 预览里把「静止秒数」放到上限 60，⑤ 淡出后能停一会儿给人看

# 摆状态：必须先于 DOMContentLoaded（番茄钟在那时才 boot）。iframe 文档里这段在 <body> 里，一定先跑完。
SEED_JS = """<script>(function(){var q={};
(location.search.slice(1)||'').split('&').forEach(function(pair){
 var p=pair.split('=');if(p[0])q[decodeURIComponent(p[0])]=decodeURIComponent(p[1]||'')});
var S=%(seeds)s,ns='%(ns)s',fd=%(idle)d,seed=S[q.state]||S.idle,now=Date.now();
function put(k,v){try{localStorage.setItem(k,v)}catch(e){}}
put(ns+'work','25');put(ns+'rest','5');put(ns+'idle',String(fd));
put(ns+'state',JSON.stringify({phase:seed.phase,cfg:{work:25,rest:5,idle:fd},remain:seed.left,running:seed.running,
 deadline:seed.running?now+seed.left*1000:null,rounds:seed.rounds,awake:!!seed.awake,done:!!seed.done,
 awakeUntil:seed.awake?now+fd*1000:null,pending:null,stamp:1}))})()</script>""" % {
    "seeds": __import__("json").dumps(SEEDS, separators=(",", ":")), "ns": NS, "idle": IDLE_SEC}

# 深浅色：这里的页面不走 mirror_settings.inject（那会装外观模块，用户的 tn-appearance 会把 dataset.theme 抢回去），
# 所以按选中的底色把 prefers-color-scheme 条件改写成 all / not all——和 mirror_ui_appearance 同一套手法，
# 原文存 WeakMap，来回切都从原文重算，不会越改越乱。这样皮肤与 token 的深色都跟着走。
THEME_JS = r"""<script id="mirror-pv-theme">(function(){
if(window.__tnPvTheme)return;
var origin=new WeakMap(),scheme=/\(\s*prefers-color-scheme\s*:\s*(dark|light)\s*\)/gi,mode='light';
function rewrite(text){
 var single=/^\s*\(\s*prefers-color-scheme\s*:\s*(dark|light)\s*\)\s*$/i.exec(text);
 if(single)return single[1].toLowerCase()===mode?'all':'not all';
 return text.replace(scheme,function(_,value){return value.toLowerCase()===mode?'(min-width:0px)':'(width<0px)'})}
function media(owner){
 var text=origin.get(owner);
 if(text===undefined){text=owner.media.mediaText;if(/prefers-color-scheme\s*:/i.test(text))origin.set(owner,text)}
 if(origin.has(owner)){var next=rewrite(text);if(owner.media.mediaText!==next)owner.media.mediaText=next}}
function rules(list){Array.prototype.forEach.call(list,function(rule){
 if(rule.styleSheet)sheet(rule.styleSheet);
 if(rule.type===4)media(rule);
 if(rule.cssRules)rules(rule.cssRules)})}
function sheet(value){try{media(value);rules(value.cssRules)}catch(e){/* 跨域样式表读不到规则。 */}}
function apply(sheets,value){
 mode=value==='dark'?'dark':'light';
 document.documentElement.dataset.theme=mode;
 Array.prototype.forEach.call(sheets,sheet);
 document.querySelectorAll('[data-pv-theme]').forEach(function(b){
  b.setAttribute('aria-pressed',b.dataset.pvTheme===mode?'true':'false')})}
window.__tnPvTheme=apply;
apply(document.styleSheets,/[?&]theme=dark(&|$)/.test('?'+location.search.slice(1))?'dark':'light');
})()</script>"""

# iframe 里的顶栏：各页的 .bar 样式是各模块自己抄的一份（会话页 mirror_sessions_ui.py:54…），
# 这里含手机右侧给设置齿轮让的 56px，胶囊与遮罩的行为才和正式页一致。
BAR_CSS = """.bar{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:4px;
min-height:calc(52px + env(safe-area-inset-top));padding:env(safe-area-inset-top) 12px 0 16px;
background:var(--bg);border-bottom:1px solid var(--line)}
.bar .ttl{flex:1;min-width:0;margin-left:8px;font-size:var(--fz-s);font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pv-copy{padding:14px 16px;color:var(--mute);font-size:var(--fz-s);line-height:1.7}
.pv-copy b{color:var(--fg)}
.pv-copy code{padding:1px 5px;border-radius:5px;background:var(--sunk);font-family:var(--mono);font-size:var(--fz-xs)}
"""

FRAME_CSS = TOKENS + BAR_CSS + mirror_nav.CSS + pomo.CSS

CSS = TOKENS + """.pv{max-width:980px;margin:0 auto;padding:14px 16px calc(28px + env(safe-area-inset-bottom))}
.pv h1{font:600 var(--fz-t)/1.35 var(--sans);margin:0 0 2px}
.pv .lede{margin:0 0 12px;font-size:var(--fz-xs);color:var(--mute);line-height:1.55}
.pv-states{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:8px;margin:0 0 10px;padding:0;list-style:none}
.pv-states a{display:block;height:100%;padding:9px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);
color:var(--fg);text-decoration:none;font-size:var(--fz-s)}
.pv-states a:hover{border-color:var(--acc)}
.pv-states a b{display:block;margin-bottom:2px;font-size:var(--fz)}
.pv-states a em{display:block;font-style:normal;font-size:var(--fz-xs);color:var(--mute);line-height:1.45}
.pv-states a[aria-current="true"]{border-color:var(--acc);box-shadow:inset 0 0 0 1px var(--acc)}
.pv-bar{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:0 0 12px;font-size:var(--fz-xs);color:var(--mute)}
.pv-bar a{padding:5px 11px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg);text-decoration:none}
.pv-bar a[aria-current="true"]{border-color:var(--acc);color:var(--acc);font-weight:600}
.pv-bar a:focus-visible,.pv-states a:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.pv-bar span{margin:0 4px 0 10px}
.pv-bar span:first-child{margin-left:0}
.pv-frame{display:block;margin:0 auto;border:1px solid var(--line);border-radius:14px;background:var(--bg);
width:100%;height:640px;box-shadow:var(--sh)}
.pv-frame[data-width="mobile"]{width:390px;max-width:100%}
@media (max-width:899px){.pv-frame{height:560px}.pv-frame[data-width="mobile"]{height:660px}}
"""


def _href(state, theme, width, base="/pomo-preview"):
    return f"{base}?state={state}&theme={theme}&width={width}"


def _head(title, css):
    """三个预览页共用的 head：先定命名空间（番茄钟键前缀），再上样式与底色重写脚本。"""
    return ('<meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">'
            f'<script>window.__tnPomoNs="{NS}"</script><title>{title}</title>'
            f'<style>{css}</style>{THEME_JS}')


def frame(state="idle", theme="light"):
    """iframe 里的真页面：和正式页同一套导航、顶栏、胶囊、休息遮罩，状态由 SEED_JS 摆。"""
    state = state if state in SEEDS else "idle"
    note = {sid: n for sid, _, n in STATES}[state]
    return (
        f'<!doctype html><html><head>{_head("番茄钟预览 · 真页面", FRAME_CSS)}{pomo.HEAD}</head>'
        f'<body class="tn-pad" data-pv-state="{state}">{SEED_JS}'
        f'<header class="bar">{mirror_nav.head("/pomo-preview")}<b class="ttl">番茄钟预览</b></header>'
        '<main class="pv-copy"><p><b>'+note+'</b></p>'
        '<p>这一页就是正式页的组件：顶栏标题右端的胶囊、休息遮罩、设置弹层都是同一份代码（'
        '状态机 mirror_ui_pomodoro_core，DOM 与样式 mirror_ui_pomodoro），只是 localStorage 键换成 '
        f'<code>{NS}*</code>。</p></main></body></html>')


def page(state="idle", theme="light", width="desktop", csrf=""):
    """控制页：六种状态各一个直达链接 + 底色/宽度切换 + 承载真页面的 iframe。"""
    names = {sid: label for sid, label, _ in STATES}
    state = state if state in names else "idle"
    theme = theme if theme in ("light", "dark") else "light"
    width = width if width in ("desktop", "mobile") else "desktop"
    items = "".join(
        f'<li><a href="{_href(sid, theme, width)}"{" aria-current=true" if sid == state else ""}>'
        f'<b>{label}</b><em>{note}</em></a></li>' for sid, label, note in STATES)
    themes = "".join(
        f'<a href="{_href(state, v, width)}"{" aria-current=true" if v == theme else ""}>'
        f'{"浅色" if v == "light" else "深色"}</a>' for v in ("light", "dark"))
    widths = "".join(
        f'<a href="{_href(state, theme, v)}"{" aria-current=true" if v == width else ""}>'
        f'{"桌面" if v == "desktop" else "手机"} {v}</a>' for v in ("desktop", "mobile"))
    return (
        f'<!doctype html><html data-theme="{theme}"><head>{_head("番茄钟预览", CSS)}</head>'
        f'<body data-csrf="{csrf}" data-pv-state="{state}"><main class="pv">'
        '<h1>番茄钟预览</h1>'
        '<p class="lede">六个状态都能用链接直达（<code>/pomo-preview?state=rest&amp;theme=dark</code>）；'
        '下面框里是正式页那一份代码，状态存在 <code>'+NS+'*</code> 里，不动你自己的番茄钟。</p>'
        f'<ul class="pv-states">{items}</ul>'
        f'<div class="pv-bar"><span>底色</span>{themes}<span>宽度</span>{widths}'
        f'<span>当前：{names[state]}</span></div>'
        f'<iframe class="pv-frame" data-width="{width}" title="番茄钟真页面预览" '
        f'src="{_href(state, theme, width, "/pomo-preview/frame")}"></iframe>'
        '</main></body></html>')
