"""mirror_ui_mat.py — 对话页「资料」面板的前端：顶栏资料按钮（有没读的讲解页带红点）、手机底部弹出面板；宽屏（>=1100px 横屏）右栏不再有「资料」页签（挪到左侧前先撤）。
MAT_JS 并进 mirror_sessions_ui.JS 的闭包（共用 $ / hooks / mounts / RAIL / rail；rail() 在 mirror_ui_diff 里画右栏）。"""

MAT_CSS = """.rdot{position:absolute;top:2px;right:3px;width:9px;height:9px;border-radius:50%;background:var(--old);border:2px solid var(--bg)}.rdot[hidden],.pill[hidden]{display:none}.pill svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}.pill .tx{margin-left:5px}
@media (orientation:portrait),(max-width:820px){.pill .tx{display:none}#docbtn{width:34px;padding:0;justify-content:center}}
.pill.ico svg{width:19px;height:19px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.mat{position:fixed;left:0;right:0;bottom:0;z-index:41;display:flex;flex-direction:column;max-height:78dvh;background:var(--bg);border-radius:16px 16px 0 0;box-shadow:0 -8px 32px rgba(0,0,0,.14);
transform:translateY(105%);visibility:hidden;transition:transform .28s cubic-bezier(.2,.8,.2,1),visibility 0s .28s}
body.matopen .mat{transform:none;visibility:visible;transition:transform .28s cubic-bezier(.2,.8,.2,1)}body.matopen .scrim{opacity:1;pointer-events:auto}
.mh{display:flex;align-items:center;justify-content:space-between;padding:14px 16px 6px 18px;font-size:16px}
.mx{width:36px;height:36px;border:0;border-radius:50%;background:var(--sunk);color:var(--mute);font-size:15px}
.mbody{overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;padding:0 14px calc(18px + env(safe-area-inset-bottom))}
@media (min-width:1100px) and (orientation:landscape){.mat,#matbtn{display:none}}
.mp h4{margin:16px 4px 6px;font-size:12px;font-weight:600;letter-spacing:.06em;color:var(--faint)}.mp h4:first-child{margin-top:6px}
.mp .tg{flex:none;display:inline-flex;align-items:center;height:19px;padding:0 6px;border-radius:5px;border:1px solid var(--youline);background:var(--yousoft);color:var(--you);font-size:11px;font-weight:700;white-space:nowrap}
.mp .nd{flex:none;width:8px;height:8px;border-radius:50%;background:var(--old)}.mp small{color:var(--faint);font-size:12px;white-space:nowrap}
.mp .mcur{padding:12px 14px;border:1px solid var(--line);border-radius:14px;background:var(--card)}.mp .mcur>b{display:block;margin:6px 0 10px;font-size:16.5px;line-height:1.35;overflow-wrap:anywhere}
.mp .mm{position:static;z-index:auto;display:flex;align-items:center;gap:7px}.mp .ma{display:flex;flex-wrap:wrap;gap:8px}
.mp .mb{display:inline-flex;align-items:center;gap:5px;min-height:36px;padding:0 14px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg);font-size:13.5px;font-weight:600;text-decoration:none}
.mp .mb.ic{min-height:36px;width:36px;padding:0;justify-content:center;border:0;background:none;color:var(--mute)}
.mp .ml{list-style:none;margin:8px 0 0;padding:0}.mp .mr{display:flex;align-items:center;border-top:1px solid var(--line)}
.mp .mt{flex:1;min-width:0;display:flex;align-items:center;gap:7px;min-height:48px;padding:6px 2px;color:var(--fg);text-decoration:none}
.mp .mt b{flex:1;min-width:0;font-size:14px;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.mp .mr.un .mt b{font-weight:700}
.mp b>small{display:block;font-weight:400;white-space:normal;overflow-wrap:anywhere}
.mp .mold>summary{display:flex;align-items:center;min-height:44px;padding:0 4px;color:var(--mute);font-size:13px;font-weight:600;cursor:pointer}
.mp .mrow{display:flex;align-items:center;flex-wrap:wrap;gap:8px;min-height:44px;padding:4px 2px;border-top:1px solid var(--line);font-size:14px}
.mp .mrow>span{flex:1;min-width:0;display:flex;align-items:center;gap:6px;color:var(--mute)}.mp .mrow svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.8}
.mp .mrow code{font:12.5px var(--mono);background:var(--sunk);padding:2px 6px;border-radius:5px;overflow-wrap:anywhere}.mp .mn{color:var(--mute);font-size:13.5px;margin:6px 4px}
.rtab{display:flex;gap:2px;padding:2px;margin-bottom:12px;border-radius:9px;background:var(--sunk)}
.rtab button{flex:1;border:0;background:none;padding:7px 4px;border-radius:7px;font-size:13px;color:var(--mute)}.rtab button.on{background:var(--sel);color:var(--fg);font-weight:600}"""

MAT_JS = r"""
var RT="work",MATH="";
function matIn(){var b=$("matbody");MATH=b?b.innerHTML:""}
mounts.push(function(){RT="work";matIn()});
hooks.push(function(d){if(d.mat===undefined)return;var b=$("matbody"),dot=$("matdot");if(dot)dot.hidden=!d.matdot;var db=$("docbtn");if(db){db.hidden=!d.hasdoc;$("docdot").hidden=!d.matdot}var dd=$("docdir");if(dd){dd.hidden=!d.hasdoc;if(d.docbody)dd.dataset.body=d.docbody}
if(b&&MATH!==d.mat){b.innerHTML=d.mat;MATH=d.mat}rail()});
function matClose(){document.body.classList.remove("matopen")}
var matRoot=document.documentElement;
new MutationObserver(function(){if(matRoot.classList.contains("mac-browser-open"))matClose()})
.observe(matRoot,{attributes:true,attributeFilter:["class"]});
document.addEventListener("click",function(e){var t=e.target;if(!t.closest)return;
if(t.closest("#matbtn")&&!matRoot.classList.contains("mac-browser-open"))document.body.classList.toggle("matopen")
else if(t.closest("#matx")||t.id==="scrim")matClose();
else{var b=t.closest("[data-rt]");if(b){RT=b.dataset.rt;rail()}}});
document.addEventListener("keydown",function(e){if(e.key==="Escape")matClose()});"""
