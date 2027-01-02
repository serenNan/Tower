"""mirror_ui_docpane.py — 会话页「讲解页」入口按钮 + 左侧就地阅读区（宽屏 >=900px 横屏）。
入口 = 中间会话栏（.cw）左上角一个圆形按钮（图标 Lucide book-open 原样路径，右上角角标=份数，有未读时变橙色），和右上角「待你指示」圆钮左右对称、同款 .wl-btn；
点开弹出和「待你指示」同款的半透明浮层（直接复用 mirror_ui_waitlist 的 LIST_CSS：.wl-h/.wl-tip/.wl-r/.wl-i/.wl-t/.wl-n/.wl-s/.wl-a，只是浮层 id 换成 #docslist）：
标题「讲解页」+「N 份」，一行一份（短标题 + 灰色副标题修改时间，右侧相对时间，未读带圆点），最新在前，浮层内滚动；↑↓ 选、Enter 开、Esc 关、点外面关、再点按钮收起。没讲解页按钮不显示。
按钮和浮层是 .cw 里的 absolute 层，不占布局，会话内容的位置/宽度不受影响；切会话时同一个节点挪进新 .cw，不重建。
选一份：会话列表向左滑出渐隐，腾出的左侧变成阅读区（同源 iframe /f/…?embed=1），右侧仍是会话；点当前那份 / ✕ / Esc 收回；右边缘可拖宽。
批注：阅读区里选字 → 「✎ 批注」→ tnComposer.addQuote（会话页待发列表），不直接 /send、不动 /docs 页的 Annot。
动画只用 transform/opacity（合成层），布局一步到位，不做逐帧改宽度。手机和窄屏不变：右上角 #docbtn 整页跳转。
嵌在管家页 /steward 的 iframe 里（self !== top）时点 .doclink 不就地展开、也不在 iframe 内跳 /docs/r（那边 frame-ancestors 'none'，只会白屏）：
改成同源 postMessage({type:"tn-open-doc"}) 交给父页开宽敞阅读器；父页不会开（没写 tnOpensDoc）就整页去阅读页，够不着父页时兜底新窗打开。
DP_CSS / DP_JS 并进 mirror_sessions_ui 的 CSS / JS 闭包（共用 $ / hooks / mounts / WL）。"""

DP_CSS = """.docpane{display:none}
.dptip{position:fixed;left:50%;bottom:72px;transform:translateX(-50%);z-index:60;padding:7px 14px;border-radius:999px;background:var(--fg);color:var(--bg);font-size:13px;opacity:0;pointer-events:none;transition:opacity .2s}.dptip.on{opacity:.92}
@media (min-width:900px) and (orientation:landscape){
.wrap{position:relative;overflow-x:clip}
#main #docbtn{display:none}  /* 宽屏入口是左上角的讲解页圆钮；窄屏/手机仍是右上角 #docbtn */
.wl-w.dl{left:14px;right:auto}#docslist{left:0;right:auto}
.dl-btn{position:relative;display:inline-flex;align-items:center;justify-content:center}.dl-btn svg{width:20px;height:20px}
.dl-btn.un{background:var(--wait);color:#fff}
.dl-n{position:absolute;top:-4px;right:-4px;min-width:16px;height:16px;padding:0 4px;border-radius:8px;box-sizing:border-box;background:var(--bg);color:var(--fg);border:1px solid var(--line);font-size:10px;line-height:14px;font-weight:600;text-align:center}.dl-btn.un .dl-n{color:var(--wait);border-color:var(--wait)}
#docslist:focus{outline:none}#docslist .wl-g{font-size:10px;color:var(--faint)}#docslist .wl-g.un{color:var(--wait)}#docslist .wl-r.cur .wl-n{font-weight:600}
body.dpo .docpane{display:flex;flex-direction:column;position:relative;flex:none;width:var(--dpw,480px);min-width:0;background:var(--bg);border-right:1px solid var(--line)}
body.dpo .side{position:absolute;left:0;top:0;bottom:0;visibility:hidden;pointer-events:none}
body.dpo .left-resize{display:none}
body.dpan.dpo .side{visibility:visible;animation:dpout .26s ease forwards}
body.dpan:not(.dpo) .side{animation:dpin .26s ease}
body.dpan.dpo .docpane{animation:dpdoc .26s ease}
.dph{flex:none;display:flex;align-items:center;gap:8px;min-height:46px;padding:6px 8px 6px 16px;border-bottom:1px solid var(--line)}
.dpt{flex:1;min-width:0;font-size:14px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dpx{flex:none;width:30px;height:30px;border:0;border-radius:8px;background:none;color:var(--mute);font-size:14px}.dpx:hover{background:var(--sunk);color:var(--fg)}
.dpf{flex:1;min-height:0;width:100%;border:0;background:var(--bg)}
.dprz{position:absolute;top:0;right:-4px;bottom:0;width:8px;cursor:col-resize;z-index:3}.dprz:hover,body.dpdrag .dprz{background:var(--line)}
body.dpdrag .dpf{pointer-events:none}body.dpdrag{user-select:none}
@keyframes dpout{from{opacity:1;transform:none}to{opacity:0;transform:translateX(-36px);visibility:hidden}}
@keyframes dpin{from{opacity:0;transform:translateX(-36px)}to{opacity:1;transform:none}}
@keyframes dpdoc{from{opacity:0;transform:translateX(-16px)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){body.dpan.dpo .side,body.dpan:not(.dpo) .side,body.dpan.dpo .docpane{animation:none}}}"""

DP_JS = r"""
// 讲解页小卡片 + 左侧就地阅读区：body.dpo 驱动样式；开关/宽度/所选文档按会话 P 存 localStorage（未动过默认隐藏、宽 480px）；手机/窄屏仍是右上角 #docbtn（整页跳转，这里不拦）
(function(){var DOCS=[],DI=0,PANE="",dp=null,KS="tower-docpane-sessions",MAX=200,MEM={},MEMONLY=false;
function sMap(){if(MEMONLY)return MEM;var m=null;try{m=JSON.parse(localStorage.getItem(KS)||"null")}catch(e){MEMONLY=true;return MEM}
if(!m||typeof m!=="object"||Array.isArray(m))return{};return m}
function sSave(m){var ks=Object.keys(m);if(ks.length>MAX){ks.sort(function(a,b){return ((m[a]&&m[a].t)||0)-((m[b]&&m[b].t)||0)});for(var i=0;i<ks.length-MAX;i++)delete m[ks[i]]}
MEM=m;if(MEMONLY)return;try{localStorage.setItem(KS,JSON.stringify(m))}catch(e){MEMONLY=true}}
function sGet(p){if(!p)return null;var m=sMap(),v=m[p];return v&&typeof v==="object"?v:null}
function sSet(p,patch){if(!p)return;var m=sMap(),cur=m[p]&&typeof m[p]==="object"?m[p]:{};
for(var k in patch)if(patch[k]!==undefined)cur[k]=patch[k];cur.t=Date.now();m[p]=cur;sSave(m)}
function curW(){var s=sGet(P);return s&&s.w>0?s.w:480}
function isWantOpen(){var s=sGet(P);return !!(s&&s.o===1)}
function wide(){return !!(window.matchMedia&&matchMedia("(min-width:900px) and (orientation:landscape)").matches)}
function isOpen(){return document.body.classList.contains("dpo")}
function clampW(w){var wr=document.querySelector(".wrap"),r=$("rail"),rail=r&&!r.hidden?320:0,max=wr?wr.clientWidth-rail-460:760;return Math.max(320,Math.min(w,760,max))}
function setW(w){if(dp)dp.style.setProperty("--dpw",clampW(w)+"px")}
function build(){if(dp&&dp.isConnected)return dp;var s=document.querySelector(".wrap>.side");if(!s)return null;
dp=document.createElement("aside");dp.id="docpane";dp.className="docpane";dp.setAttribute("aria-label","讲解页");
dp.innerHTML='<div class="dph"><b class="dpt"></b><button type="button" class="dpx" aria-label="收起讲解页" title="收起讲解页（Esc）">✕</button></div><iframe class="dpf" title="讲解页"></iframe><div class="dprz" role="separator" aria-orientation="vertical" aria-label="拖动调整宽度"></div>';
s.after(dp);setW(curW());
dp.querySelector(".dpx").addEventListener("click",function(){sSet(P,{o:0});sync()});
var rz=dp.querySelector(".dprz");rz.addEventListener("pointerdown",function(e){e.preventDefault();rz.setPointerCapture(e.pointerId);document.body.classList.add("dpdrag");
var x0=e.clientX,w0=dp.getBoundingClientRect().width;
function mv(ev){setW(w0+ev.clientX-x0)}
function up(){rz.removeEventListener("pointermove",mv);rz.removeEventListener("pointerup",up);rz.removeEventListener("pointercancel",up);document.body.classList.remove("dpdrag");sSet(P,{w:Math.round(dp.getBoundingClientRect().width)})}
rz.addEventListener("pointermove",mv);rz.addEventListener("pointerup",up);rz.addEventListener("pointercancel",up)});
return dp}
function hh(){var m=$("main"),h=m&&m.querySelector(".head"),b=dp&&dp.querySelector(".dph");if(h&&b)b.style.minHeight=h.offsetHeight+"px"}  // 阅读区顶栏跟会话标题栏同高，两条分隔线对齐
// 阅读区里选字 → 「✎ 批注」钮 → 小输入框写意见 → 进待发列表（tnComposer，发送时和输入框文字一起发给这个会话）。第一版不存服务端、不在正文标 mark
var abtn=null,aTimer=0;
function aGet(){var f=dp&&dp.querySelector(".dpf"),d=null;try{d=f&&f.contentDocument}catch(e){}var s=d&&d.getSelection&&d.getSelection();if(!s||s.isCollapsed||!s.rangeCount)return null;
var tx=s.toString().replace(/\s+/g," ").trim();if(!tx)return null;var r=s.getRangeAt(0),rs=r.getClientRects(),bx=rs.length?rs[rs.length-1]:r.getBoundingClientRect(),fr=f.getBoundingClientRect();
return{text:tx.slice(0,600),sel:s,rect:{left:fr.left+bx.left,top:fr.top+bx.top,right:fr.left+bx.right,bottom:fr.top+bx.bottom}}}
function aHide(){clearTimeout(aTimer);if(abtn)abtn.hidden=true}
function aShow(){aHide();if(!isOpen()||!window.tnComposer||!tnComposer.can())return;var a=aGet();if(!a)return;
if(!abtn){abtn=document.createElement("button");abtn.type="button";abtn.className="tnquote tnannot";abtn.textContent="✎ 批注";
abtn.addEventListener("mousedown",function(e){e.preventDefault()});abtn.addEventListener("click",aUse);document.body.appendChild(abtn)}
abtn.hidden=false;var w=abtn.offsetWidth,x=Math.max(8,Math.min(a.rect.left,innerWidth-w-8)),y=a.rect.bottom+10;if(y+54>innerHeight)y=Math.max(8,a.rect.top-54);abtn.style.left=x+"px";abtn.style.top=y+"px"}
var tp=null,tpT=0;function tip(m){if(!tp){tp=document.createElement("div");tp.className="dptip";tp.setAttribute("role","status");document.body.appendChild(tp)}tp.textContent=m;tp.classList.add("on");clearTimeout(tpT);tpT=setTimeout(function(){tp.classList.remove("on")},2600)}
function aUse(){var a=aGet();aHide();if(!a)return;var title=(DOCS[DI]||{}).title||"";try{a.sel.removeAllRanges()}catch(e){}
pdOpen({quote:a.text,value:"",must:true,ph:"这里要怎么改…",anchor:a.rect,onOk:function(v){if(!(window.tnComposer&&tnComposer.addQuote(a.text,v,title)))tip("批注没加上：这个会话现在不能输入")}})}
function aHook(f){var d;try{d=f.contentDocument}catch(e){return}if(!d||d.getElementById("dv-old"))return;["mouseup","keyup","selectionchange"].forEach(function(n){d.addEventListener(n,function(){clearTimeout(aTimer);aTimer=setTimeout(aShow,120)})});
d.addEventListener("scroll",aHide,true);d.addEventListener("mousedown",aHide);try{f.contentWindow.addEventListener("blur",aHide)}catch(e){}}  // iframe 失焦（点去会话栏/输入框）：选区还亮着，钮得跟着收
document.addEventListener("pointerdown",function(e){if(e.target!==abtn)aHide()},true);window.addEventListener("blur",aHide);  // 点主页面别处 / 窗口失焦（切 pane、切 App）。只收「✎ 批注」钮，不碰已打开的小输入框（pdpop 自己管）
function busy(d){var a=d&&d.activeElement;return !!(a&&(/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)||a.isContentEditable))||!!(d&&d.querySelector&&d.querySelector(".zm"))}  // 输入框/查找框里、放大图开着：Esc 留给它们自己（iframe 内用捕获阶段先判，放大图的 Esc 会先把 .zm 移掉）
function esc(e){if(e.key==="Escape"&&isOpen()){if(e.preventDefault)e.preventDefault();sSet(P,{o:0});document.body.classList.add("dpan");sync();return true}return false}
function paint(){if(!dp||!DOCS.length)return;hh();if(DI>=DOCS.length)DI=0;var d=DOCS[DI],f=dp.querySelector(".dpf"),u=d.url+"?embed=1";
if(f.getAttribute("src")!==u){f.setAttribute("src",u);if(!f.dataset.esc){f.dataset.esc="1";f.addEventListener("load",function(){try{f.contentWindow.addEventListener("keydown",function(e){if(!busy(f.contentDocument))esc(e)},true)}catch(e){}aHook(f)})}}dp.querySelector(".dpt").textContent=d.title;
}
// 讲解页入口：.cw 左上角圆钮 + 「待你指示」同款浮层（#docslist，样式复用 waitlist 的 LIST_CSS）。节点只建一次，切会话时挪进新 .cw，不重建
var BOOK='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5v16"/><path d="M20.001 19A2 2 0 0022 17V5a2 2 0 00-1.999-2L16 3.002A5 5 0 0012 5a5 5 0 00-4-2H4a2 2 0 00-2 2v12a2 2 0 001.999 2H8a5 5 0 014 2 5 5 0 014-2z"/></svg>';  // lucide book-open 原样
var DW=null,DWB=null,DWP=null,dsel=0,dsig="";
function fmt(t){var d=new Date(t*1000),z=function(n){return("0"+n).slice(-2)};return z(d.getMonth()+1)+"-"+z(d.getDate())+" "+z(d.getHours())+":"+z(d.getMinutes())}
function ago(t){if(!t)return"";var m=Math.floor((Date.now()/1000-t)/60);return m<1?"刚改":m<60?m+" 分钟":m<1440?Math.floor(m/60)+" 小时":Math.floor(m/1440)+" 天"}
function mk(tag,cls,txt){var e=document.createElement(tag);if(cls)e.className=cls;if(txt!==undefined)e.textContent=txt;return e}
// 记住开着哪份。不在清单里的（没标记的文档、别的会话的讲解页）多记一个标题 n：清单一刷新、整页一刷新都靠它把这份补回来，不会被换成清单里最新那份
function note(d){sSet(P,{o:1,k:d?d.key:"",n:d&&d.tmp?d.title:""})}
function fileUrl(key){return(/^\/share\/[^\/]+/.exec(location.pathname)||[""])[0]+"/f/"+key.split("/").map(encodeURIComponent).join("/")}
function pick(i){var open=isOpen();if(open&&i===DI){sSet(P,{o:0});document.body.classList.add("dpan");sync();return}
DI=i;if(DOCS[i])DOCS[i].unread=false;note(DOCS[i]);if(!open)document.body.classList.add("dpan");sync()}  // 服务端 /f/ 一打开就记已读，这里先把圆点收成空心
function dwMark(){var rs=DWP.querySelectorAll(".wl-r");rs.forEach(function(r,i){r.classList.toggle("sel",i===dsel);if(i===dsel)r.scrollIntoView({block:"nearest"})})}
function dwOpen(on){if(!DW)return;DWP.hidden=!on;DWB.setAttribute("aria-expanded",String(on));
if(on){dsel=isOpen()?DI:0;dsig="";dwSync();dwMark();setTimeout(function(){if(!DWP.hidden)DWP.focus({preventScroll:true})},50)}}  // 焦点放进浮层（延后一拍：页面别处点击会把焦点抢回输入框），↑↓/Esc 才不被输入框吃掉
function dwList(){var sig=DOCS.map(function(x){return x.key+"|"+x.title+"|"+(x.old?1:0)+"|"+x.mt+"|"+(x.unread?1:0)}).join("\n")+"|"+(isOpen()?DI:-1);if(sig===dsig)return;dsig=sig;
DWP.textContent="";var h=mk("div","wl-h"),tb=mk("span","wl-tabs",DOCS.length+" 份");h.append(mk("span","","讲解页"),tb);DWP.append(h,mk("div","wl-tip","↑↓ 选 · Enter 开 · Esc 关"));
DOCS.forEach(function(x,i){var r=mk("div","wl-r"+(isOpen()&&i===DI?" cur":"")),g=mk("span","wl-g"+(x.unread?" un":""),x.unread?"●":"○"),a=mk("a","wl-i"),t=mk("span","wl-t"),n=mk("span","wl-n",(x.old?"（旧版）":"")+(x.title||x.key));
r.dataset.i=i;g.setAttribute("aria-hidden","true");a.href="#";a.title=n.textContent+(x.mt?"\n修改于 "+fmt(x.mt):"");t.append(n,mk("small","wl-s",x.mt?"修改于 "+fmt(x.mt):""));a.append(t,mk("small","wl-a",ago(x.mt)));r.append(g,a);DWP.appendChild(r)})}
function dwEl(){if(DW)return DW;DW=mk("div","wl-w dl none");
DW.innerHTML='<button type="button" class="wl-btn dl-btn" aria-label="讲解页" aria-expanded="false" title="讲解页">'+BOOK+'<b class="dl-n"></b></button><div id="docslist" role="dialog" aria-label="讲解页" tabindex="-1" hidden></div>';
DWB=DW.firstChild;DWP=DW.children[1];DWB.addEventListener("click",function(){dwOpen(DWP.hidden)});
DWP.addEventListener("click",function(e){var r=e.target.closest&&e.target.closest(".wl-r");if(!r)return;e.preventDefault();var i=+r.dataset.i;dwOpen(false);pick(i)});return DW}
function dwSync(){var m=$("main"),cw=m&&m.querySelector(".cw");if(self!==top||!wide()||!DOCS.length||!cw){if(DW){DW.classList.add("none");dwOpen(false)}return}
var e=dwEl();if(e.parentNode!==cw)cw.appendChild(e);e.classList.remove("none");
var un=DOCS.filter(function(x){return x.unread}).length;DWB.classList.toggle("un",un>0);DWB.querySelector(".dl-n").textContent=DOCS.length;DWB.setAttribute("aria-label","讲解页 "+DOCS.length+" 份"+(un?"，"+un+" 份未读":""));
if(!DWP.hidden)dwList()}
function sync(){var on=isWantOpen()&&wide()&&DOCS.length>0,b=document.body;
if(on&&build()){if(window.tnSide)tnSide.close();setW(curW());paint();b.classList.add("dpo")}else{b.classList.remove("dpo");aHide()}
dwSync();if(window.tnArtsSync)window.tnArtsSync()}
document.addEventListener("keydown",function(e){if(!busy(document))esc(e)});  // 焦点在输入框时 Esc 不抢：留给原逻辑（打断 agent / 关面板）
document.addEventListener("keydown",function(e){if(!DWP||DWP.hidden)return;var n=DOCS.length,ae=document.activeElement;
if(e.key==="Escape"){dwOpen(false);e.stopPropagation();return}if(ae&&/^(TEXTAREA|INPUT)$/.test(ae.tagName)||e.metaKey||e.ctrlKey||e.altKey||e.isComposing)return;
if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();dsel=(dsel+(e.key==="ArrowDown"?1:-1)+n)%n;dwMark()}else if(e.key==="Enter"){e.preventDefault();var i=dsel;dwOpen(false);pick(i)}},true);  // 浮层开着：Esc 先关浮层（捕获阶段，不再传给阅读区）；↑↓ 选、Enter 开
document.addEventListener("click",function(e){if(DWP&&!DWP.hidden&&!DW.contains(e.target))dwOpen(false)},true);  // 点外面关（捕获阶段：「待你指示」圆钮会 stopPropagation）
var rt=null;window.addEventListener("resize",function(){clearTimeout(rt);rt=setTimeout(function(){if(dp)setW(curW());sync();hh()},120)});
function openInline(key,url,title){if(!key||!url)return;var i=-1;for(var j=0;j<DOCS.length;j++)if(DOCS[j].key===key){i=j;break}
if(i<0){DOCS.unshift({key:key,url:url,title:title||key,mt:0,unread:false,old:false,tmp:1});i=0}
var open=isOpen();DI=i;DOCS[i].unread=false;note(DOCS[i]);if(!open)document.body.classList.add("dpan");dwOpen(false);sync()}
window.tnDocPane={open:openInline,active:function(){return isOpen()&&DOCS[DI]?DOCS[DI].key:""},close:function(){if(isOpen()){sSet(P,{o:0});sync()}}};  // 右栏「产物」页签点讲解页走同一个就地阅读区，并同步当前选中态
function docTarget(a){if(!a)return null;
var key=a.dataset&&a.dataset.docKey||"",url=a.dataset&&a.dataset.docUrl||"",title=a.dataset&&a.dataset.docTitle||"";
if(!key){var m=/[?&]doc=([^&]+)/.exec(a.getAttribute("href")||"");try{key=m?decodeURIComponent(m[1]):""}catch(er){}}
if(!key)return null;if(!url)url=fileUrl(key);
if(!title){var sp=a.querySelector&&(a.querySelector("b")||a.querySelector("span"));title=(sp?sp.textContent:a.textContent||"").replace(/^讲解页\s*·\s*/,"").trim()||key}
return{key:key,url:url,title:title,href:a.getAttribute("href")||url}}
function openInParent(t,e){if(e&&e.preventDefault)e.preventDefault();
try{if(!window.parent.tnOpensDoc){top.location.href=t.href||t.url;return}  // 父页不会开文档（接单页右栏、看板停靠面板）：整页去阅读页
window.parent.postMessage({type:"tn-open-doc",url:t.url,title:t.title,href:t.href},location.origin)}
catch(err){window.open(t.href||t.url,"_blank","noopener")}}
// 落在 /steward 的 iframe 里：只能自己读 /f/ 只读文件，/docs/r 的 frame-ancestors 'none' 会把整页拦白屏。
// 父页写了 window.tnOpensDoc（管家页）就用同源 postMessage 交给它开宽敞阅读器；没写就整页去阅读页；够不着父页再兜底新窗打开。
document.addEventListener("click",function(e){if(e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
var a=e.target&&e.target.closest&&(e.target.closest(".chat .in a.doclink")||e.target.closest(".chat .in a.sf-file"));
if(!a||(a.classList&&a.classList.contains("sf-file")&&!/^\/docs\/r\?doc=/.test(a.getAttribute("href")||"")))return;var t=docTarget(a);if(!t)return;
if(self!==top){openInParent(t,e);return}
if(!wide())return;e.preventDefault();openInline(t.key,t.url,t.title)});
function fresh(){if(PANE!==P){PANE=P;DOCS=[];DI=0;document.body.classList.remove("dpan");if(dp)setW(curW())}}
function setDocs(x){var cur=DOCS[DI],prev=cur&&cur.key,saved=sGet(P),want=prev||(saved&&saved.k)||"";
if(saved&&saved.o===1&&saved.n&&saved.k===want&&!(x||[]).some(function(d){return d.key===want}))x=[cur||{key:want,url:fileUrl(want),title:saved.n,mt:0,unread:false,old:false,tmp:1}].concat(x||[]);  // 正开着的沿用原来那条，地址不变就不会重新加载
DOCS=(x||[]).slice().sort(function(a,b){return (b.mt||0)-(a.mt||0)});DI=0;if(want)for(var i=0;i<DOCS.length;i++)if(DOCS[i].key===want){DI=i;break}}
hooks.push(function(d){if(d.docs===undefined)return;fresh();setDocs(d.docs);sync()});
mounts.push(function(){fresh();var db=$("docbtn");var x=[];try{x=JSON.parse(db&&db.dataset.docs||"[]")}catch(e){}setDocs(x);sync()})})();  // 首屏清单在 #docbtn 的 data-docs 里，不用等 feed；切会话 #main 重换后 mount 再读一次"""
