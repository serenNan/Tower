"""mirror_ui_pomo_toggle.py — 设置「专注」分类里的「启用番茄钟」开关。
存本机 localStorage「tn-pomo-on」：只有 "0" 算关，默认开。关掉时 <html data-pomo-off>，CSS 把标题旁的胶囊和休息遮罩都藏掉，
并点一下胶囊里的「重置」把在跑的计时停下（不改番茄钟本身的逻辑）；<head> 里先套用，页面不闪；多标签用 storage 事件同步。"""

KEY = "tn-pomo-on"

HEAD = ('<script>try{if(localStorage.getItem("%s")==="0")document.documentElement.dataset.pomoOff="1"}catch(e){}</script>' % KEY)

CSS = """html[data-pomo-off] .tn-pomo,html[data-pomo-off] .tn-pomo-mask{display:none!important}
html[data-pomo-off] .mproxy[data-m="pomo"]{display:none!important}
html[data-pomo-off] .bar>:is(.ttl,.swwrap),html[data-pomo-off] .qh>h1{margin-right:auto}
.stg-pon{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0 0 16px;padding:12px 14px;border:1px solid var(--line);border-radius:10px;background:var(--card);font-size:14px;font-weight:600;cursor:pointer}
.stg-pon input{width:18px;height:18px;margin:0;accent-color:var(--acc);cursor:pointer}
html[data-pomo-off] .stg-pomo,html[data-pomo-off] .stg-pomo-tip{opacity:.45;pointer-events:none}"""

PANEL = '<label class="stg-pon">启用番茄钟<input type="checkbox" id="tnPomoOn" checked></label>'

JS = """<script>(function(){if(window.__tnPomoOn)return;window.__tnPomoOn=1;var r=document.documentElement;
function on(){try{return localStorage.getItem("%s")!=="0"}catch(e){return true}}
function mark(){var v=on();if(v)delete r.dataset.pomoOff;else r.dataset.pomoOff="1";var c=document.getElementById("tnPomoOn");if(c)c.checked=v}
document.addEventListener("change",function(e){if(!e.target||e.target.id!=="tnPomoOn")return;var v=e.target.checked;
try{localStorage.setItem("%s",v?"1":"0")}catch(e){}
if(!v){var b=document.querySelector('#tnPomo [data-pomo-act="reset"]');if(b)b.click()}mark()});
document.addEventListener("click",function(e){if(e.target.closest&&e.target.closest("#tnSet"))mark()});
window.addEventListener("storage",function(e){if(e.key==="%s")mark()})})()</script>""" % (KEY, KEY, KEY)
