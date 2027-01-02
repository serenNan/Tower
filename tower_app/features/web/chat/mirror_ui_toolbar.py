"""会话页顶栏图标可定制：拖动换顺序、右键（触屏长按）隐藏；隐藏的统一收进「···」菜单顶部分组，点一下照常用，右键它放回。
折叠钮（#fdr）和「···」固定在最右，不可拖不可藏；「停止」可拖不可藏。
顶栏里的按钮都自动接管，插件往 .head .acts 里放一个按钮就行：标识取 data-tbk > id > 自己的类名 > 名字，显示名取 aria-label > title > 文字。顺序/隐藏存 localStorage（读写都 try/catch，坏数据回默认），
在 Mac 浏览器分栏或 >600px 时生效，窄屏沿用 mirror_ui_morebtn 的收纳。视觉用 order 排版，不搬 DOM，所以不和切会话时的重建打架。
同时在这里统一图标尺寸，并隐藏顶栏「在跑 · 时间 更新」文字（#st 节点保留：停止钮显示靠它）。"""

import html

# 置顶图标（图钉，自绘内联 SVG）；服务端渲染成顶栏独立图标，样式/点击沿用 PIN_JS 的 [data-pin] 委托
PIN_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4h6l-1 5.5 3 3V14H7v-1.5l3-3zM12 14v6"/></svg>'


def pin_button(pane, tok, on):
    t = "取消置顶" if on else "置顶"
    return (f'<button type="button" class="pill ico pinic{" on" if on else ""}" data-pin="{html.escape(pane)}" '
            f'data-on="{0 if on else 1}" data-tok="{html.escape(tok)}" title="{t}" aria-label="{t}">{PIN_ICON}</button>')


# 「更多」按钮的图标：展开/折叠 chevron（自绘内联 SVG），菜单展开时转 180°
MORE_CHEV = '<svg class="mchev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>'

CSS = """.head .hl .meta.upd{display:none!important}
.mchev{width:19px;height:19px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;transition:transform .22s ease}
.menu[open]>summary .mchev{transform:rotate(180deg)}
:is(.head,body:has(#sw) .head):has(>.acts>.menu[open]){z-index:60}  /* 菜单展开时整条标题栏抬到掉登录提醒条（41）和铃铛（9）上面 */
.menu[open]>.pop{transform-origin:top right;animation:tbpop .16s ease-out}
@keyframes tbpop{from{opacity:0;transform:translateY(-4px) scale(.97)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){.mchev{transition:none}.menu[open]>.pop{animation:none}}
.head .acts{position:relative}
.head .acts .pill svg,.head #fdl svg,.head #fdr svg{width:19px;height:19px;stroke-width:1.8}
.head .acts>[data-tbk]{position:relative;-webkit-touch-callout:none}
:where(html.desktop-toolbar){.head .acts>:not([data-tbk]){order:800}.head .acts>.menu{order:900}.head .acts>#fdr{order:999}
.head .acts>.tbh{position:absolute;top:0;right:40px;width:1px;height:1px;margin:0;padding:0;border:0;opacity:0;overflow:hidden;pointer-events:none}}
.tbl{z-index:5;background:var(--card)!important;box-shadow:0 4px 14px rgba(0,0,0,.25);border-radius:8px}
body.tbdrag{-webkit-user-select:none;user-select:none;cursor:grabbing}
.head .acts>.tb-b::after,.head .acts>.tb-a::after{content:"";position:absolute;top:4px;bottom:4px;width:2px;border-radius:1px;background:var(--acc);z-index:6}
.tb-b::after{left:-4px}.tb-a::after{right:-4px}
.tbctx{position:fixed;z-index:90;min-width:120px;padding:4px;background:var(--card);border:1px solid var(--line);border-radius:10px;box-shadow:0 8px 24px #0005}
.tbctx button{display:block;width:100%;padding:7px 12px;border:0;border-radius:7px;background:none;color:var(--fg);font:inherit;font-size:13px;text-align:left;cursor:pointer}
.tbctx button:hover{background:var(--sunk)}
.tbg .th{padding:4px 12px;font-size:12px;color:var(--faint)}.tbg .tbp{display:flex;gap:10px;align-items:center}
.tbg svg{width:18px;height:18px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.tbg .tbreset{color:var(--faint)}.tbg hr{margin:4px 6px;border:0;border-top:1px solid var(--line)}.tbg[hidden]{display:none}
.tbdot{background:var(--remind,#d98016)}
.tbg.tbsep{margin-bottom:4px;padding-bottom:4px;border-bottom:1px solid var(--line)}
.pinic.on svg,.tbg .pinon svg{fill:currentColor}
:where(html.desktop-toolbar){.menu .pop .pinbtn,.menu .pop .pkproxy,.menu .pop .tw-set{display:none!important}.head .acts>.pkw{display:inline-flex}}
/* 一键接管的菜单项与顶栏图标：与停放/置顶同一套显隐规则（宽屏看图标、窄屏看菜单），单独一条不改旧串 */
:where(html.desktop-toolbar){.menu .pop .hoproxy{display:none!important}.head .acts>.how{display:inline-flex}}
:where(html:not(.desktop-toolbar)){.tbg,.tbdot,.head .acts>.pinic{display:none!important}}"""

JS = r"""
// 顶栏图标定制：见模块说明。IT 只登记老按钮（老存档里的标识、菜单名、默认顺序和默认隐藏 DH 都认它），新按钮不用加，scan() 自动接管。
(function(){if(window.__tnTb)return;window.__tnTb=1;
var K="tower-tb",IT=[["stop","#stop","停止"],["term",".head .acts>.macbtn","终端"],["globe",".head .browserbtn","浏览器"],["screen",".head .acts>.sc-btn","看屏"],["lite",".head .wt-btn","在 Lite 打开"],
["rm",".head .remind-btn","提醒"],["sleep",".head #sleepbtn","休眠"],["park",".head #parkbtn","停放"],["handover",".head #handoverbtn","一键接管"],["pin",".head .acts>.pinic","置顶"],["bark",".head .bark-btn","通知"],["shchat","#shchat-btn","访客私聊"],["share",".head .acts>.sharebtn","分享"],["docdir","#docdir","打开方式"]],DH=["lite","rm","park","handover","pin","bark"],M=Object.create(null),old="",dg=null,sup=false,ob=null,tm=null;
IT.forEach(function(x){M[x[0]]=x});
var root=document.documentElement,desktopWidth=matchMedia("(min-width:601px)");
function wide(){return desktopWidth.matches||root.classList.contains("mac-browser-open")}
function syncLayout(){var desktop=wide();if(root.classList.contains("desktop-toolbar")===desktop)return;
root.classList.toggle("desktop-toolbar",desktop);apply()}
function acts(){return document.querySelector(".head .acts")}
function el(k){var a=acts(),e;if(!a)return null;if(!M[k])return autos(a).filter(function(x){return x.dataset.tbk===k})[0]||null;
e=document.querySelector(M[k][1]);while(e&&e.parentNode!==a)e=e.parentNode;return e||null}
var BT="button,a,[role=button]",FIX=".menu,#fdr,dialog,[popover],[role=dialog],[role=alertdialog],[role=menu],[role=listbox],[role=tooltip],[role=status]",
GEN=/^(pill|ico|btn|button|icon|on|off|open|active|sel|selected|disabled|hidden|loading|busy|tbh|tbl|tb-a|tb-b)$/;
// 访客页没有「···」：藏了没处找回来，所以那里不出「隐藏」，存过的隐藏也不套用
function canHide(){return!!document.querySelector(".head .menu>.pop")}
function btn(e){return e.matches(BT)?e:e.querySelector(BT)}
function autos(a){return Array.prototype.filter.call(a.children,function(e){return e.dataset.tbk&&!M[e.dataset.tbk]})}
function name(e){var b=btn(e)||e,t="";[e.getAttribute("aria-label"),b.getAttribute("aria-label"),e.title,b.title,b.textContent,e.id].some(function(x){return t=(x||"").replace(/\s+/g," ").trim()});
return t.length>24?t.slice(0,23)+"…":t||"按钮"}
// 给老名单之外的按钮发标识；发过的留在 data-tbk 上，之后按钮换状态类、换文字都不变。弹窗、浮层也挂在这一排里，不是按钮，跳过
function scan(a){var own=IT.map(function(x){return el(x[0])}),used={};
Array.prototype.forEach.call(a.children,function(e){if(own.indexOf(e)>=0||e.matches(FIX)||!btn(e))return;
var k=e.dataset.tbk;if(!k&&getComputedStyle(e).position==="fixed")return;
if(!k||M[k]||used["$"+k]){var c=Array.prototype.filter.call(e.classList,function(x){return!GEN.test(x)})[0],n=0,
ks=[e.id&&"#"+e.id,c&&"."+c,"="+name(e)].filter(Boolean),f=ks.filter(function(x){return!used["$"+x]})[0];
while(!f){n++;if(!used["$"+ks[0]+"~"+n])f=ks[0]+"~"+n}k=e.dataset.tbk=f}
used["$"+k]=1})}
function ld(){var o=[],h=null,c=false;try{var s=JSON.parse(localStorage.getItem(K)||"null");if(s&&Array.isArray(s.o)&&Array.isArray(s.h)){o=s.o;h=s.h;c=true;var v=(typeof s.v==="number"?s.v:1);if(v<3&&h.indexOf("handover")<0)h=h.concat("handover");if(v<2&&h.indexOf("pin")<0)h=h.concat("pin")}}catch(e){}  // 老存档没有新图标 key：补进已隐藏，不让升级后凭空多出图标
// 不认识的标识照样留着：那个按钮可能只是这条会话没有，或插件暂时关了，丢掉就等于忘了用户的摆法
o=o.filter(function(k,i,a){return typeof k==="string"&&a.indexOf(k)===i});var a=acts();
IT.map(function(x){return x[0]}).concat(a?autos(a).map(function(e){return e.dataset.tbk}):[]).forEach(function(k){if(o.indexOf(k)<0)o.push(k)});
return{o:o,h:c?h.filter(function(k){return typeof k==="string"&&k!=="stop"}):DH.slice(),c:c}}
function sv(s){try{localStorage.setItem(K,JSON.stringify({o:s.o,h:s.h,v:3}))}catch(e){}}
function apply(){var a=acts();if(!a)return;scan(a);var s=ld(),w=wide(),ch=canHide(),n=10;
s.o.forEach(function(k){var e=el(k);if(!e)return;e.dataset.tbk=k;e.style.order=w?n++:"";e.classList.toggle("tbh",w&&ch&&s.h.indexOf(k)>=0)});render(s,w)}
function label(k,e){if(!M[k]){var c=e.querySelector("[class*=badge]:not([hidden])");c=c&&c.textContent.trim();return name(e)+(c?"（"+c+"）":"")}
var t=M[k][2];
if(k==="rm"){var l=e.querySelector(".rm-label");l=l&&l.textContent;return l?t+"（"+l+"）":t}
if(k==="bark")return t+"（"+(e.classList.contains("on")?"开":"关")+"）";
if(k==="pin")return e.classList.contains("on")?"取消置顶":t;return t}
function render(s,w){var m=document.querySelector(".head .menu"),pop=m&&m.querySelector(".pop"),sm=m&&m.querySelector("summary");if(!pop)return;
// 宽屏下菜单里旧的纯文字项（置顶/停放/App 壳注入的设置）由 CSS 藏掉，入口统一成工具栏图标或这里的分组
var g=pop.querySelector(".tbg"),amb=false,
// 自动接管的按钮有的只在窄一点的窗口才显示（任务、资料），此刻被样式藏着就不列
hid=w?s.h.filter(function(k){var e=el(k);return e&&!e.hidden&&(M[k]||getComputedStyle(e).display!=="none")}):[],ls=hid.map(function(k){var e=el(k),b=btn(e);
if(!M[k]&&e.querySelector(".rdot:not([hidden])"))amb=true;
if(k==="bark"&&e.classList.contains("on")||k==="rm"&&e.querySelector(".rm-label")&&e.querySelector(".rm-label").textContent)amb=true;return k+":"+label(k,e)+(b&&b.disabled?"!":"")}),
sg=[w,s.c,ls.join()].join("|");
var d=sm&&sm.querySelector(".tbdot");if(sm&&!d){d=document.createElement("i");d.className="rdot tbdot";sm.appendChild(d)}if(d&&d.hidden!==!amb)d.hidden=!amb;  // 同值再赋也会产生 mutation，下面的观察器会因此空转，必须先比较
if(g)g.classList.toggle("tbsep",!!pop.querySelector(".mi:not(.mproxy):not(.pinbtn):not(.pkproxy):not(.tw-set):not(.tbg .mi)"));  // 分组下面还有别的项（如 Codex 的）才画分隔线
if(sg===old&&g)return;old=sg;
if(!g){g=document.createElement("div");g.className="tbg";pop.insertBefore(g,pop.firstChild)}
var gh=!hid.length&&!s.c;if(g.hidden!==gh)g.hidden=gh;g.textContent="";
if(hid.length){var th=document.createElement("div");th.className="th";th.textContent="已隐藏（右键可放回工具栏）";g.appendChild(th);
hid.forEach(function(k){var e=el(k),b=btn(e),x=document.createElement("button"),v=e.querySelector("svg,img");
x.type="button";x.className="mi tbp"+(k==="pin"&&e.classList.contains("on")?" pinon":"");x.dataset.tbp=k;
// 停放项资格不够时不能加 disabled：那样点下去毫无反应、也不显示原因。
// 改用 aria-disabled + 把状态和原因带过来，点击仍然会走到原按钮，由它弹出原因。
if(k==="park"&&b&&b.disabled){x.setAttribute("aria-disabled","true");x.setAttribute("data-pk-state","blocked");
x.title=b.title||"现在不能停放";x.setAttribute("title",x.title)}
else x.disabled=!!(b&&b.disabled);
if(v){var ic=v.cloneNode(true),cs=getComputedStyle(v);ic.removeAttribute("id");
if(!M[k]&&v.matches("svg")){if(cs.fill!=="none")ic.style.fill="currentColor";if(cs.stroke==="none")ic.style.stroke="none"}  // 实心图标照样实心，不被菜单的线条样式改掉
x.appendChild(ic)}
var t=document.createElement("span");t.className="mt";t.textContent=label(k,e);x.appendChild(t);g.appendChild(x)})}
if(s.c){var r=document.createElement("button");r.type="button";r.className="mi tbreset";r.textContent="恢复默认布局";g.appendChild(r)}
g.classList.toggle("tbsep",!!pop.querySelector(".mi:not(.mproxy):not(.pinbtn):not(.pkproxy):not(.tw-set):not(.tbg .mi)"))}
// 节流而非去抖：旧「更多」代理（mirror_ui_morebtn）自己每 30ms 空转一轮，去抖会被它一直往后推、真实变化迟迟不更新；
// 观察器先滤掉它和我自己写出来的记录
function later(ms){if(ms&&!ms.some(function(m){var t=m.target.nodeType===1?m.target:m.target.parentNode;return!(t&&t.closest&&t.closest(".mproxy,.tbg,.tbdot,.mdot,.mrd"))}))return;
if(!tm)tm=setTimeout(function(){tm=null;apply()},30)}
// 右键 / 长按菜单：工具栏上的图标 →「隐藏」；菜单分组里的项 →「放回工具栏」
function ctx(k,back,x,y){closeCtx();var c=document.createElement("div"),b=document.createElement("button");c.className="tbctx";b.type="button";b.textContent=back?"放回工具栏":"隐藏";
b.onclick=function(){var s=ld(),i=s.h.indexOf(k);if(back){if(i>=0)s.h.splice(i,1)}else if(i<0)s.h.push(k);sv(s);closeCtx();apply()};
c.appendChild(b);document.body.appendChild(c);c.style.left=Math.max(4,Math.min(x,innerWidth-c.offsetWidth-4))+"px";c.style.top=Math.max(4,Math.min(y,innerHeight-c.offsetHeight-4))+"px"}
function closeCtx(){var c=document.querySelector(".tbctx");if(c)c.remove()}
function hold(){sup=true;setTimeout(function(){sup=false},80)}  // 松手后浏览器补的那个 click 要吞掉
function mark(){document.querySelectorAll(".tb-b,.tb-a").forEach(function(x){x.classList.remove("tb-b","tb-a")})}
function end(){if(!dg)return;clearTimeout(dg.t);var e=dg.el;e.style.transform="";e.classList.remove("tbl");mark();document.body.classList.remove("tbdrag");
try{e.releasePointerCapture(dg.id)}catch(x){}dg=null}
document.addEventListener("pointerdown",function(e){if(!(e.target.closest&&e.target.closest(".tbctx")))closeCtx();if(dg)end();if(!wide()||e.button>0)return;var b=e.target.closest&&e.target.closest(".head .acts>[data-tbk]");if(!b)return;
dg={k:b.dataset.tbk,el:b,x:e.clientX,y:e.clientY,id:e.pointerId,on:false,touch:e.pointerType!=="mouse",armed:false,ref:null,after:false};
if(dg.touch)dg.t=setTimeout(function(){if(dg){dg.armed=true;if(navigator.vibrate)navigator.vibrate(10)}},300)});
document.addEventListener("pointermove",function(e){if(!dg||e.pointerId!==dg.id)return;var m=Math.hypot(e.clientX-dg.x,e.clientY-dg.y);
if(!dg.on){if(dg.touch){if(!dg.armed){if(m>8)end();return}if(m<=4)return}else if(m<=5)return;
dg.on=true;dg.el.classList.add("tbl");document.body.classList.add("tbdrag");try{dg.el.setPointerCapture(dg.id)}catch(x){}}
dg.el.style.transform="translateX("+(e.clientX-dg.x)+"px)";
var vis=ld().o.filter(function(k){return k!==dg.k}).map(function(k){return[k,el(k)]}).filter(function(p){return p[1]&&!p[1].classList.contains("tbh")&&p[1].offsetWidth}),ref=null;
for(var i=0;i<vis.length;i++){var r=vis[i][1].getBoundingClientRect();if(e.clientX<r.left+r.width/2){ref=vis[i];break}}
mark();dg.after=!ref;ref=ref||vis[vis.length-1];dg.ref=ref?ref[0]:null;if(ref)ref[1].classList.add(dg.after?"tb-a":"tb-b")});
document.addEventListener("pointerup",function(e){if(!dg||e.pointerId!==dg.id)return;var d=dg;
if(d.on){hold();if(d.ref){var s=ld(),o=s.o.filter(function(k){return k!==d.k}),i=o.indexOf(d.ref);o.splice(d.after?i+1:i,0,d.k);s.o=o;sv(s)}}
else if(d.touch&&d.armed&&d.k!=="stop"&&canHide()){ctx(d.k,false,e.clientX,e.clientY);hold()}
end();apply()});
document.addEventListener("pointercancel",function(e){if(dg&&e.pointerId===dg.id){end();apply()}});
document.addEventListener("touchmove",function(e){if(dg&&dg.on)e.preventDefault()},{capture:true,passive:false});
// 拖完松手浏览器会补一个 click：挂在 window 捕获阶段，抢在各按钮自己的 document 捕获处理（如终端钮的 /open）之前吞掉
window.addEventListener("click",function(e){if(sup){e.preventDefault();e.stopImmediatePropagation();sup=false}},true);
document.addEventListener("click",function(e){var t=e.target.closest&&e.target.closest(".tbp,.tbreset");if(!t)return;var m=t.closest("details");if(m)m.open=false;
if(t.classList.contains("tbreset")){try{localStorage.removeItem(K)}catch(x){}apply();return}
var q=el(t.dataset.tbp),b=q&&btn(q);
// 停放资格不够：原按钮是 disabled，click() 什么都没发生。改点外层，让停放脚本弹出原因
var pk=t.dataset.tbp==="park"&&q&&q.closest&&q.closest(".pkw[data-pk-state=blocked]");
if(pk){var e2=document.createEvent&&document.createEvent("MouseEvents");
if(e2){e2.initEvent("click",true,true);q.dispatchEvent(e2)}}
else if(b)setTimeout(function(){b.click()},0)},true);
document.addEventListener("contextmenu",function(e){if(!wide())return;var b=e.target.closest&&e.target.closest(".head .acts>[data-tbk]"),p=e.target.closest&&e.target.closest(".tbp");
if(dg&&dg.on){e.preventDefault();return}
if(b&&b.dataset.tbk!=="stop"&&canHide()){e.preventDefault();ctx(b.dataset.tbk,false,e.clientX,e.clientY)}else if(p){e.preventDefault();ctx(p.dataset.tbp,true,e.clientX,e.clientY)}});
window.addEventListener("blur",function(){if(dg){end();apply()}});window.addEventListener("resize",function(){closeCtx();later()});
// 链接和图片自带的拖拽会打断换位置
document.addEventListener("dragstart",function(e){if(wide()&&e.target.closest&&e.target.closest(".head .acts>[data-tbk]"))e.preventDefault()});
window.addEventListener("scroll",closeCtx,true);
// 展开的「···」菜单：点到别处、按 Esc、切走窗口（含点进 iframe）都自动收起；点菜单自己和右键菜单不算「别处」。
// 不能监听 focusin：点开菜单后页面脚本会把焦点移回输入框，那会让菜单刚开就被收起
function closeMenu(){var m=document.querySelector(".head .menu[open]");if(m)m.open=false}
function inMenu(t){return!!(t&&t.closest&&t.closest(".menu,.tbctx"))}
document.addEventListener("pointerdown",function(e){if(!inMenu(e.target))closeMenu()},true);
window.addEventListener("blur",closeMenu);
document.addEventListener("keydown",function(e){if(e.key==="Escape"){closeCtx();closeMenu()}});
window.addEventListener("storage",function(e){if(e.key===K||e.key===null)apply()});  // 别的窗口、别的设备改了摆法
desktopWidth.addEventListener("change",syncLayout);
new MutationObserver(syncLayout).observe(root,{attributes:true,attributeFilter:["class"]});syncLayout();
mounts.push(function(){closeCtx();if(dg)end();apply();if(ob)ob.disconnect();var h=document.querySelector(".head");
if(h&&window.MutationObserver){ob=new MutationObserver(later);ob.observe(h,{childList:true,subtree:true,attributes:true,attributeFilter:["class","hidden","disabled","title","aria-label"],characterData:true})}})})();"""
