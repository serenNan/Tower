"""mirror_ui_navprefs.py — 设置弹层里的「导航」分类：左边竖条入口的显示/隐藏和顺序（电脑五格、手机底栏另有自己的「常用放哪几个」，见 mirror_ui_dock）。
偏好存本机 localStorage「tn-nav」= {o:[顺序], h:[隐藏], v:1}（读写都 try/catch，坏数据按默认）。
真正生效靠 <html> 上的 data-tnh（隐藏项）和 --o-<key>（顺序）两处，导航 CSS 按它们排版：不改导航 DOM，
所以会话页整页重建 body 后仍然生效，<head> 里先套用，页面不闪。「会话」不可隐藏。"""

from tower_app.features.web.core import mirror_plugins as plugins

KEY = "tn-nav"
PATHS = ("/s",)  # 与 mirror_nav.TABS 一致（测试守着）
PATHS = plugins.place(PATHS, lambda one: one.nav["path"], key=lambda path: path)
KEYS = tuple(p.strip("/") for p in PATHS)
FIXED = "s"
_KJ = "[" + ",".join(f'"{k}"' for k in KEYS) + "]"

HEAD = ('<script>(function(){var K=%s;window.__tnNav={keys:K,'
        'ld:function(){var s=null,o=[],h=[];try{s=JSON.parse(localStorage.getItem("%s"))}catch(e){}'
        'if(!s||!Array.isArray(s.o)||!Array.isArray(s.h))return{o:K.slice(),h:[]};'
        's.o.forEach(function(k){if(K.indexOf(k)>-1&&o.indexOf(k)<0)o.push(k)});'
        'K.forEach(function(k){if(o.includes(k))return;if(k==="voice")o.splice(o.indexOf(K[K.indexOf(k)-1])+1,0,k);else o.push(k)});'
        's.h.forEach(function(k){if(K.indexOf(k)>-1&&k!=="%s"&&h.indexOf(k)<0)h.push(k)});return{o:o,h:h}},'
        'put:function(){var v=this.ld(),r=document.documentElement;v.o.forEach(function(k,i){r.style.setProperty("--o-"+k,i+1)});r.dataset.tnh=v.h.join(" ")}};'
        'window.__tnNav.put()})()</script>') % (_KJ, KEY, FIXED)

_RULES = "".join(
    f'.tn a[href="{p}"]{{order:var(--o-{k},{i})}}' + ("" if k == FIXED else f'html[data-tnh~="{k}"] .tn a[href="{p}"]{{display:none!important}}')
    for i, (p, k) in enumerate(zip(PATHS, KEYS), 1))

CSS = _RULES + """.tn .tn-set{order:99}
.nvh{margin:0 0 12px;font-size:13px;color:var(--mute);line-height:1.6}
.nvl{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
.nvr{display:flex;align-items:center;gap:10px;padding:8px 10px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg)}
.nvr.drag{border-color:var(--fg);box-shadow:0 4px 14px rgba(0,0,0,.2)}
.nvr svg{flex:none;width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.nvr .nvn{flex:1;min-width:0;font-size:14px;font-weight:600}.nvr.off .nvn,.nvr.off svg{opacity:.45}
.nvg{flex:none;width:28px;height:32px;border:0;border-radius:6px;background:none;color:var(--faint);font:700 15px/1 var(--sans);letter-spacing:-2px;cursor:grab;touch-action:none}
.nvg:hover,.nvg:focus-visible{background:var(--line);color:var(--fg)}.nvr.drag .nvg{cursor:grabbing}
.nvs{flex:none;width:18px;height:18px;margin:0;accent-color:var(--acc);cursor:pointer}.nvs:disabled{cursor:not-allowed}
.nvz{margin-top:12px;padding:8px 14px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);font:600 13px var(--sans);cursor:pointer}"""

PANEL = ('<p class="nvh">取消勾选就从导航隐藏，拖动左边的把手调整顺序，改动马上生效。「会话」始终显示。</p>'
         '<ul class="nvl" id="tnNavList"></ul><button type="button" class="nvz" id="tnNavReset">恢复默认</button>')

JS = """<script>(function(){if(window.__tnNavUi)return;window.__tnNavUi=1;var N=window.__tnNav,drag=null;if(!N)return;
function list(){return document.getElementById("tnNavList")}
function items(){var seen={},r=[];document.querySelectorAll(".tn a[href]").forEach(function(a){var k=(a.getAttribute("href")||"").replace(/^\\//,"");
if(N.keys.indexOf(k)<0||seen[k])return;seen[k]=1;var s=a.querySelector("svg");r.push({k:k,n:a.getAttribute("aria-label")||a.textContent.trim(),s:s?s.innerHTML:""})});return r}
function esc(t){return String(t).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function render(){var ul=list();if(!ul)return;var v=N.ld(),it=items().sort(function(a,b){return v.o.indexOf(a.k)-v.o.indexOf(b.k)});
ul.innerHTML=it.map(function(x){var on=v.h.indexOf(x.k)<0,fx=x.k==="%s";
return'<li class="nvr'+(on?"":" off")+'" data-k="'+x.k+'"><button type="button" class="nvg" aria-label="拖动调整「'+esc(x.n)+'」的位置，也可用上下方向键">\\u22ee\\u22ee</button>'
+'<svg viewBox="0 0 24 24" aria-hidden="true">'+x.s+'</svg><span class="nvn">'+esc(x.n)+'</span>'
+'<input type="checkbox" class="nvs" aria-label="显示「'+esc(x.n)+'」"'+(on?" checked":"")+(fx?" disabled":"")+"></li>"}).join("")}
function save(){var ul=list();if(!ul)return;var o=[],h=[];ul.querySelectorAll(".nvr").forEach(function(r){var k=r.dataset.k;o.push(k);if(!r.querySelector(".nvs").checked)h.push(k);r.classList.toggle("off",h.indexOf(k)>-1)});
try{localStorage.setItem("%s",JSON.stringify({o:o,h:h,v:1}))}catch(e){}N.put()}
function end(){if(!drag)return;drag.classList.remove("drag");drag=null;save()}
document.addEventListener("pointerdown",function(e){var h=e.target.closest&&e.target.closest(".nvg");if(!h)return;e.preventDefault();drag=h.closest(".nvr");drag.classList.add("drag");try{h.setPointerCapture(e.pointerId)}catch(e){}});
document.addEventListener("pointermove",function(e){if(!drag)return;var el=document.elementFromPoint(e.clientX,e.clientY),r=el&&el.closest&&el.closest(".nvr");
if(!r||r===drag||r.parentNode!==drag.parentNode)return;var b=r.getBoundingClientRect();r.parentNode.insertBefore(drag,e.clientY<b.top+b.height/2?r:r.nextSibling)});
document.addEventListener("pointerup",end);document.addEventListener("pointercancel",end);
document.addEventListener("keydown",function(e){var h=e.target.closest&&e.target.closest(".nvg");if(!h||(e.key!=="ArrowUp"&&e.key!=="ArrowDown"))return;e.preventDefault();
var r=h.closest(".nvr"),t=e.key==="ArrowUp"?r.previousElementSibling:r.nextElementSibling;if(!t)return;r.parentNode.insertBefore(r,e.key==="ArrowUp"?t:t.nextSibling);h.focus();save()});
document.addEventListener("change",function(e){if(e.target.classList&&e.target.classList.contains("nvs"))save()});
window.addEventListener("storage",function(e){if(e.key==="%s"||e.key===null){N.put();if(!drag)render()}});
document.addEventListener("click",function(e){var t=e.target;if(!t.closest)return;
if(t.closest("#tnNavReset")){try{localStorage.removeItem("%s")}catch(e){}N.put();render();return}
if(t.closest("#tnSet")||t.closest('#stg button[data-cat="nav"]'))render()})})()</script>""" % (FIXED, KEY, KEY, KEY)
