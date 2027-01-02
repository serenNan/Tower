"""mirror_ui_quotacard.py — 手机上在对话里看额度：盖一张卡片，不离开对话。

从「···→全部功能→额度」、掉登录提示条的「去续登」进；关闭钮、点上面露出的对话、往下划、右滑返回、Esc 都是收起。
内容就是额度页的 ?embed=1（只留正文，见 core/side_embed.py），里面点到别的页时先收卡片再走。
电脑上是右侧格子（mirror_ui_sidepane），这里只在手机宽度接管。CSS / JS 并进 mirror_sessions_ui（共用 $ / P / mounts）。"""
from tower_app.features.web.chat.mirror_ui_sidepane import AGAIN, SHUT

CSS = """.qc-bg{position:fixed;z-index:59;inset:0;background:rgba(0,0,0,.45)}
.qc{position:fixed;z-index:60;inset:calc(54px + env(safe-area-inset-top)) 0 0;display:flex;flex-direction:column;overflow:hidden;border-top:1px solid var(--line);border-radius:var(--r-lg) var(--r-lg) 0 0;background:var(--bg);color:var(--fg);box-shadow:0 -12px 40px rgba(0,0,0,.28)}
.qc-h{flex:none;position:relative;display:flex;align-items:center;gap:4px;min-height:52px;padding:4px max(8px,env(safe-area-inset-right)) 0 max(16px,env(safe-area-inset-left));border-bottom:1px solid var(--line)}
.qc-h::before{content:"";position:absolute;left:50%;top:6px;width:36px;height:4px;margin-left:-18px;border-radius:2px;background:var(--line)}
.qc-h b{flex:1;min-width:0;font:650 calc(var(--fz) * 1.1) var(--sans)}
.qc-h button{flex:none;display:grid;place-items:center;width:44px;height:44px;padding:0;border:0;border-radius:var(--r);background:none;color:var(--mute);cursor:pointer}.qc-h button[hidden]{display:none}
.qc-h button:hover{background:var(--sunk);color:var(--fg)}.qc-h button:focus-visible{outline:2px solid var(--acc);outline-offset:-2px}.qc-h svg{width:20px;height:20px}
.qc iframe{flex:1;min-height:0;width:100%;border:0;background:none}
.qc::after{content:"正在打开…";position:absolute;z-index:-1;inset:140px 0 auto;text-align:center;font-size:var(--fz-s);color:var(--faint)}  /* 垫在网页底下，网页一出来就盖住 */
@media (prefers-reduced-motion:no-preference){.qc{animation:qc .18s ease-out}@keyframes qc{from{opacity:0;transform:translateY(16px)}}}"""

JS = r"""
(function(){var inited=false,bg=null,box=null,owner="",vv=window.visualViewport,link0=null,side0=null,seen=P;
function frame(){return box.querySelector("iframe")}
function again(){try{return frame().contentDocument.getElementById("qrf")}catch(e){return null}}  // 额度页自己的刷新钮，藏在里面由顶栏代按
function fit(){if(box)box.style.bottom=Math.max(0,Math.round(innerHeight-vv.height-vv.offsetTop))+"px"}  // 续登要填验证码：键盘弹起来时卡片缩到键盘上面
function off(){if(!box)return;try{frame().contentWindow.tnSideBye()}catch(e){}bg.remove();box.remove();bg=box=null;document.querySelector(".wrap").inert=false;if(vv)["resize","scroll"].forEach(function(n){vv.removeEventListener(n,fit)})}
function close(then){if(!box)return;off();tnLayer.pop(typeof then==="function"?then:null)}
function open(a){var u=new URL(a.href);if(u.pathname!=="/quota"||!P||!__tnBar.phone.matches)return false;off();u.searchParams.set("embed","1");owner=P;
bg=document.createElement("div");bg.className="qc-bg";box=document.createElement("section");box.className="qc";box.setAttribute("role","dialog");box.setAttribute("aria-label","额度总览");
box.innerHTML='<div class="qc-h"><b>额度总览</b><button type="button" class="qc-r" aria-label="刷新" hidden>__AGAIN__</button><button type="button" class="qc-x" aria-label="关闭">__SHUT__</button></div><iframe title="额度总览"></iframe>';
var f=frame();f.src=u.pathname+u.search+u.hash;f.addEventListener("load",function(){if(box)box.querySelector(".qc-r").hidden=!again()});
bg.addEventListener("click",close);box.querySelector(".qc-x").addEventListener("click",close);box.querySelector(".qc-r").addEventListener("click",function(){var r=again();if(r)r.click()});
window.tnSwipe(box.querySelector(".qc-h"),function(){return true},close);
document.body.append(bg,box);document.querySelector(".wrap").inert=true;tnLayer.push(off);if(vv){["resize","scroll"].forEach(function(n){vv.addEventListener(n,fit)});fit()}
box.querySelector(".qc-x").focus({preventScroll:true});return true}
function esc(e){if(!box||e.key!=="Escape"||e.isComposing||e.keyCode===229)return false;e.preventDefault();e.stopImmediatePropagation();if(!e.repeat)close();return true}
function init(){if(inited||!window.tnSide||!window.tnLayer||!window.__tnBar)return;inited=true;link0=tnSide.link;side0=tnSide.esc;
window.tnCard={open:open,close:close};
tnSide.link=function(url){if(box)close(function(){link0(url)});else link0(url)};tnSide.esc=function(){if(box)close();else side0()};
var esc0=window.tnEsc;window.tnEsc=function(e){return esc(e)||(esc0?esc0(e):false)};window.addEventListener("keydown",esc,true);
document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest(".tn-wl a[href]");if(a&&!e.defaultPrevented&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey&&open(a))e.preventDefault()})}
init();mounts.push(function(){init();if(box&&owner!==P)close();if(seen!==P){seen=P;if(__tnBar.phone.matches&&window.tnBar&&tnBar.open())tnBar.hide()}})})();
""".replace("__AGAIN__", AGAIN).replace("__SHUT__", SHUT)
