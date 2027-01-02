"""mirror_ui_soft.py — 内容晚到时的柔和出现：全站共用一份，时长是 ui_theme 里的 --soft、--soft-wait，位移用的曲线是 --soft-ease。

.soft-in    新内容淡进来。只动透明度，不挪位置、不推迟内容出现；脚本用 window.tnSoft(el[, 起始透明度[, 从哪一刻开始演]])，
            演到一半整块重画了，拿新节点带上原来的开始时刻再叫一次，就从那儿接着演；演完自己摘掉，返回真表示在演。
            只在「换了一份内容」时用；轮询重画同一份内容不要用，否则每几秒闪一下。
.soft-wait  「读取中」这类占位字：等够 --soft-wait 还没好才淡出来，快的时候根本不露。
给了起始透明度的（整块换上、马上就要看得见的），先停在那儿，第一帧画出来了才开始演：换会话后头一帧要算几十到上百毫秒，WebKit 照样走钟，不等的话画面出来时已经演完了。
系统开了「减弱动态效果」时都不演，占位字到点直接出现。HEAD 由 mirror_settings.inject 放进每页 <head>，访客页没有它，调用处写 window.tnSoft&&。"""

CSS = """.soft-wait{animation:soft-wait 0s var(--soft-wait) backwards}@keyframes soft-wait{from{visibility:hidden}}
@media (prefers-reduced-motion:no-preference){.soft-in{animation:soft-in var(--soft) ease-out}@keyframes soft-in{from{opacity:var(--soft-from,0)}}
.soft-wait{animation:soft-wait 0s var(--soft-wait) backwards,soft-in var(--soft) var(--soft-wait) backwards}}
@media (prefers-reduced-motion:reduce){::view-transition-group(*),::view-transition-old(*),::view-transition-new(*){animation:none!important}}"""

JS = """window.tnSoft=function(el,from,at){if(!el||!el.classList||matchMedia("(prefers-reduced-motion:reduce)").matches)return false;
var gone=at?Date.now()-at:0;if(gone>=160)return false;
var go=function(){el.style.animationPlayState=""};if(gone)el.style.animationDelay=-gone+"ms";else if(from){el.style.animationPlayState="paused";requestAnimationFrame(function(){requestAnimationFrame(go)});setTimeout(go,120)}
if(from)el.style.setProperty("--soft-from",from);el.classList.add("soft-in");
el.addEventListener("animationend",function end(e){if(e.target!==el||e.animationName!=="soft-in")return;el.classList.remove("soft-in");el.style.animationDelay="";el.style.removeProperty("--soft-from");el.removeEventListener("animationend",end)});return true};"""

HEAD = f'<style id="tn-soft">{CSS}</style><script>{JS}</script>'
