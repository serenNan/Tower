"""mirror_ui_jumpset.py — 设置「外观」里的「会话跳转」：推荐入口（.wrec）的三款样式与小中大。

存本机 localStorage「tn-jump」= {"s":样式,"z":大小,"n":是否显示名称}，读写都 try/catch，坏数据回默认。
真正生效只靠 <html> 上的 data-jsty / data-jsz / data-jump-name 三个属性，入口 CSS（mirror_ui_waitlist.WRAP_CSS）
按属性分款 ⇒ 设置里三款预览与真实入口共用同一份类（.wrec/.wrn/.wrc）：预览的 .wrec 自己带同名 data 属性，
所以同一个选择器 :is(html[…="x"] .wrec,.wrec[…="x"]) 既管真实入口也管预览，不用第二套样式。

三款：plain 纯文字（改造前原样，默认）/ split 名称与数字共框分段 / group 名称与列表各自独立按钮。
三档：sm / md（默认，等于改造前字号）/ lg。
"""
import json

STYLES = (("plain", "纯文字"), ("split", "名称和数字共框分段"), ("group", "名称与列表独立按钮"))
SIZES = (("sm", "小"), ("md", "中"), ("lg", "大"))
KEYS = tuple(s for s, _ in STYLES)
SIZE_KEYS = tuple(z for z, _ in SIZES)
KEY = "tn-jump"
DEFAULT_STYLE, DEFAULT_SIZE, DEFAULT_NAME = "plain", "md", True
SAMPLE_NAME, SAMPLE_COUNT = "#4 乙方", "4"  # 三款用同一组内容，直接横向比较

_J = json.dumps


def _sample(style):
    """一份真实入口结构（同类同名），但内部是 span：预览不跳转、不发请求，点击归整张卡片。"""
    return (f'<span class="wrec" data-preview data-jsty="{style}">'
            f'<span class="wrn">{SAMPLE_NAME}</span>'
            f'<span class="wrc" aria-hidden="true">{SAMPLE_COUNT}</span></span>')


PANEL = ('<h4>会话跳转</h4>'
         '<p class="stg-js-h">点选下方样式即可应用。</p>'
         '<div class="stg-js" role="radiogroup" aria-label="会话跳转样式">'
         + "".join(f'<button type="button" class="stg-jsc" data-jsty="{value}" role="radio" aria-checked="false" aria-pressed="false">'
                   f'<span class="stg-jsl">{label}</span>{_sample(value)}</button>'
                   for value, label in STYLES)
         + '</div>'
         '<h4>大小</h4><div class="stg-jsz" role="group" aria-label="会话跳转大小">'
         + "".join(f'<button type="button" data-jsz="{value}" aria-pressed="false">{label}</button>'
                   for value, label in SIZES)
         + '</div>'
         '<label class="stg-jn">显示推荐名称<input type="checkbox" id="tnJumpName" data-jump-name checked></label>')

PANEL_CSS = """.stg-js-h{margin:0 0 10px;font-size:12px;color:var(--mute);line-height:1.6}
/* 三款同屏：卡片本身就是按钮，里面的样例只是画面（不接指针） */
.stg-js{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:0 0 10px}
.stg-jsc{display:flex;flex-direction:column;align-items:stretch;gap:8px;min-height:64px;padding:9px 10px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);font:600 13px var(--sans);text-align:left;cursor:pointer;overflow:hidden}
.stg-jsc:hover{border-color:var(--faint)}
.stg-jsc[aria-checked=true]{border-color:var(--fg);box-shadow:inset 0 0 0 1px var(--fg);background:var(--sel)}
.stg-jsc:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.stg-jsl{font-size:12px;color:var(--mute)}
.stg-jsc[aria-checked=true] .stg-jsl{color:var(--fg)}
.stg-jsc .wrec{align-self:flex-start;max-width:100%}
/* 预览基底：非会话页没有 .wrec 那套规则，这里补最小一份，三张卡到哪都一样 */
.stg-jsc .wrec{display:inline-flex;align-items:center;gap:10px;min-width:0;max-width:100%;white-space:nowrap;font-size:13px;font-weight:400;line-height:1}
.stg-jsc .wrec :is(.wrn,.wrc){display:inline-flex;align-items:center;min-height:0;color:var(--mute)}
.stg-jsc .wrec .wrc{color:var(--fg);font-weight:600}
[data-preview] :is(.wrn,.wrc){pointer-events:none}  /* 点名称或数字都算点这张卡片 */
.stg-jsz{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin:0 0 10px}
.stg-jsz button{padding:8px 0;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);font:600 13px var(--sans);cursor:pointer}
.stg-jsz button[aria-pressed=true]{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.stg-jn{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0 0 16px;padding:11px 14px;border:1px solid var(--line);border-radius:10px;background:var(--card);font-size:14px;font-weight:600;cursor:pointer}
.stg-jn input{width:18px;height:18px;margin:0;accent-color:var(--acc);cursor:pointer}
@media (pointer:coarse){.stg-jsc{min-height:44px}.stg-jsz button{min-height:44px}.stg-jn{min-height:44px}}
@media (max-width:600px){.stg-js{grid-template-columns:1fr}}  /* 窄屏纵排，不横向挤 */

/* 三款样式：真入口看 <html data-jsty>（排除预览），预览看它自己 .wrec 上的 data-jsty。
   所以三张卡始终各显各的款，选了别款也不会被盖掉。plain 就是改造前原样，不写规则。 */
:is(html[data-jsty="split"] .wrec:not([data-preview]),.wrec[data-jsty="split"]){gap:0;padding:0;border:1px solid var(--line);border-radius:10px;background:var(--card);overflow:hidden}
:is(html[data-jsty="split"] .wrec:not([data-preview]),.wrec[data-jsty="split"]) .wrn{display:inline-flex;align-items:center;min-height:30px;padding:0 9px;color:var(--fg)}
:is(html[data-jsty="split"] .wrec:not([data-preview]),.wrec[data-jsty="split"]) .wrc{min-height:30px;padding:0 9px;border-left:1px solid var(--line);color:var(--fg)}
:is(html[data-jsty="split"] .wrec:not([data-preview]),.wrec[data-jsty="split"]) .wrn:hover{color:var(--fg);background:var(--sel)}
:is(html[data-jsty="group"] .wrec:not([data-preview]),.wrec[data-jsty="group"]){gap:6px}
:is(html[data-jsty="group"] .wrec:not([data-preview]),.wrec[data-jsty="group"]) .wrn,:is(html[data-jsty="group"] .wrec:not([data-preview]),.wrec[data-jsty="group"]) .wrc{display:inline-flex;align-items:center;min-height:30px;padding:0 10px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg)}
:is(html[data-jsty="group"] .wrec:not([data-preview]),.wrec[data-jsty="group"]) :is(.wrn,.wrc):hover{border-color:var(--faint)}
/* 大小：真入口与三张预览一起变；md 等于改造前的 13px，默认不变 */
html[data-jsz="sm"] :is(.wrec:not([data-preview]),.stg-jsc .wrec){font-size:12px}
html[data-jsz="sm"] :is(.wrec:not([data-preview]),.stg-jsc .wrec) :is(.wrn,.wrc){font-size:12px;min-height:26px}
html[data-jsz="lg"] :is(.wrec:not([data-preview]),.stg-jsc .wrec){font-size:15px}
html[data-jsz="lg"] :is(.wrec:not([data-preview]),.stg-jsc .wrec) :is(.wrn,.wrc){font-size:15px;min-height:36px}
/* 开关只隐真入口的名称，三张预览照样显示完整款式 */
html[data-jump-name="0"] .wrec:not([data-preview]) .wrn{display:none}
/* 触屏：真入口与预览的可点目标都不小于 44px */
@media (pointer:coarse){
html[data-jsz] .wlw-rec .wrec :is(.wrn,.wrc){min-height:44px}
:is(html[data-jsty="split"] .wrec:not([data-preview]),.wrec[data-jsty="split"]) :is(.wrn,.wrc),
:is(html[data-jsty="group"] .wrec:not([data-preview]),.wrec[data-jsty="group"]) :is(.wrn,.wrc){min-height:44px}
}"""

# 首屏前套用：只写 <html> 三个属性，页面不闪
_BOOT = ('(function(){if(window.__tnJumpSet)return;var key=%s,A=%s,Z=%s;'
        'function read(){var v=null;try{v=JSON.parse(localStorage.getItem(key))}catch(e){}'
        'return{s:v&&A.indexOf(v.s)>-1?v.s:"%s",z:v&&Z.indexOf(v.z)>-1?v.z:"%s",n:!(v&&v.n===false)}}'
        'function put(){var r=document.documentElement,v=read();'
        'r.dataset.jsty=v.s;r.dataset.jsz=v.z;r.dataset.jumpName=v.n?"1":"0";return v}'
        'window.__tnJumpSet={read:read,put:put};put()})();') % (
    _J(KEY), _J(list(KEYS)), _J(list(SIZE_KEYS)), DEFAULT_STYLE, DEFAULT_SIZE)

HEAD = '<script id="mirror-jump-set">' + _BOOT + '</script>'

# 部分独立页面只挂载导航设置，直接从弹层入口也能初始化偏好。
JS = ('<script>' + _BOOT + '(function(){if(window.__tnJumpUi)return;window.__tnJumpUi=1;var N=window.__tnJumpSet,key=%s;'
      'function mark(){var v=N.read();document.querySelectorAll("#stg .stg-jsc").forEach(function(b){'
      'var on=b.dataset.jsty===v.s;b.setAttribute("aria-checked",String(on));b.setAttribute("aria-pressed",String(on))});'
      'document.querySelectorAll("#stg [data-jsz]").forEach(function(b){b.setAttribute("aria-pressed",String(b.dataset.jsz===v.z))});'
      'var c=document.getElementById("tnJumpName");if(c)c.checked=v.n}'
      'function save(s,z,n){try{localStorage.setItem(key,JSON.stringify({s:s,z:z,n:n}))}catch(e){}N.put();mark()}'
      'document.addEventListener("click",function(e){var t=e.target;if(!t.closest)return;'
      'var s=t.closest("#stg .stg-jsc"),z=t.closest("#stg [data-jsz]");'
      'if(s||z){e.preventDefault();var v=N.read();save(s?s.dataset.jsty:v.s,z?z.dataset.jsz:v.z,v.n);return}'
      'if(t.closest("#tnSet")||t.closest(\'#stg button[data-cat="look"]\'))mark()});'
      'document.addEventListener("change",function(e){if(!e.target||e.target.id!=="tnJumpName")return;'
      'var v=N.read();save(v.s,v.z,!!e.target.checked)});'
      'document.addEventListener("keydown",function(e){var r=e.target.closest&&e.target.closest("#stg .stg-jsc");if(!r)return;'
      'if(e.key!=="ArrowLeft"&&e.key!=="ArrowRight"&&e.key!=="ArrowUp"&&e.key!=="ArrowDown")return;'
      'var all=[].slice.call(document.querySelectorAll("#stg .stg-jsc")),i=all.indexOf(r),'
      'd=e.key==="ArrowLeft"||e.key==="ArrowUp"?-1:1;e.preventDefault();'
      'var nx=all[(i+d+all.length)%%all.length];if(nx){nx.focus();nx.click()}});'
      'window.addEventListener("storage",function(e){if(e.key===key||e.key===null){N.put();mark()}});'
      'if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",mark,{once:true});else mark()})()</script>') % (_J(KEY))
