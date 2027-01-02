"""mirror_ui_pin.py — 会话列表「置顶」的前端：右键或长按出统一菜单，左滑一行直接露「置顶 / 取消置顶」；
对话页「⋯」菜单里的 .pinbtn 同走 POST /pins（带 X-Board-Token），成功后换列表 HTML 并同步菜单文字。PIN_JS 并进 mirror_sessions_ui.JS 的闭包（共用 sl / filt / mark）。"""

PIN_CSS = """.pr{position:relative;display:flex;align-items:center;-webkit-touch-callout:none}.pr>a:first-child{flex:1;min-width:0}
.pin{position:absolute;right:6px;top:50%;transform:translateY(-50%);display:none;align-items:center;gap:4px;height:32px;padding:0 10px;border:1px solid var(--line);border-radius:16px;background:var(--card);color:var(--fg);font-size:13px;z-index:1}
.pin svg{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}.pin span{display:none}.pinned .pin svg{fill:currentColor}
.pr.pact .pin{display:inline-flex}.pr.pact .pin span{display:inline}.pr.pact a small{visibility:hidden}"""

PIN_JS = """
var lp=null,sx=0,sy=0,held=false,actEl=null,lpOpen=false;
function clr(){if(actEl){actEl.classList.remove("pact");actEl=null}}
function show(r){clr();actEl=r;r.classList.add("pact");held=true}
if(sl){sl.addEventListener("touchstart",function(e){var r=e.target.closest(".pr");if(!e.target.closest(".pin"))clr();if(!r||e.touches.length>1){clearTimeout(lp);lp=null;if(typeof pCancel==="function")pCancel();return}held=false;lpOpen=false;if(e.target.closest(".pin-grip")){clearTimeout(lp);lp=null;return}var t=e.touches[0];sx=t.clientX;sy=t.clientY;clearTimeout(lp);
var a=r.querySelector("a[data-pid]");lp=setTimeout(function(){lp=null;
if(a&&typeof ltOpen==="function"){lpOpen=true;ltOpen(a,sx,sy,true)}else show(r)},550)},{passive:true});
sl.addEventListener("touchmove",function(e){var r=e.target.closest(".pr");
if(e.touches.length>1){clearTimeout(lp);lp=null;if(typeof pCancel==="function")pCancel();return}  // 双指：撤长按、撤拖排，直接 return，不判左滑
if(!r||e.target.closest(".pin-grip")||(typeof dg!=="undefined"&&dg&&dg.on))return;var t=e.touches[0],dx=t.clientX-sx,dy=t.clientY-sy;if(lp&&(Math.abs(dy)>10||Math.abs(dx)>10)){clearTimeout(lp);lp=null}
if(dx<-40&&Math.abs(dy)<20){clearTimeout(lp);lp=null;show(r)}},{passive:true});
sl.addEventListener("touchend",function(e){clearTimeout(lp);lp=null;if(lpOpen){held=true;if(e.cancelable)e.preventDefault()}  // non-passive：掐掉松手后合成的 mousedown，别让它砸在行上把刚弹的菜单关掉；普通点击不动
},{passive:false});sl.addEventListener("touchcancel",function(){clearTimeout(lp);lp=null},{passive:true});
sl.addEventListener("contextmenu",function(e){if(e.target.closest(".pr"))e.preventDefault()});
sl.addEventListener("click",function(e){if(lpOpen&&Math.abs(e.clientX-sx)<12&&Math.abs(e.clientY-sy)<12){lpOpen=false;if(e.cancelable)e.preventDefault();e.stopPropagation();return}
lpOpen=false;
if(held&&e.target.closest("a")){e.preventDefault();e.stopPropagation();held=false}},true)}
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("[data-pin]");if(!b)return;e.preventDefault();
var side=document.querySelector(".side"),tok=b.dataset.tok||(side&&side.dataset.tok)||"";b.disabled=true;
fetch("/pins",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify({pane:b.dataset.pin,on:b.dataset.on==="1"})})
.then(function(r){if(!r.ok)throw 0;return r.json()}).then(function(d){if(typeof ltClose==="function")ltClose();clr();if(sl){sideSet(d.side);mark()}
document.querySelectorAll(".pinbtn,.pinic").forEach(function(m){var on=d.pins.indexOf(m.dataset.pin)>=0,t=on?"取消置顶":"置顶";m.dataset.on=on?"0":"1";
if(m.classList.contains("pinic")){m.classList.toggle("on",on);m.title=t;m.setAttribute("aria-label",t)}else m.textContent=t});
var m=b.closest("details");if(m)m.open=false}).catch(function(){if(b.classList.contains("pinic"))b.title="失败，重试";else b.textContent="失败，重试"}).then(function(){b.disabled=false})});"""
