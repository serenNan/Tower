"""mirror_ui_openrt.py — 会话页「打开方式」前端运行时：文件卡片点击、网址/讲解页链接按配置打开、右键菜单、给顶栏打开钮用的 window.tnOpen。

规则、App 清单都来自 GET /open-config（同一份 .local/open-with.json，见 OPEN_WITH.md），前端不自己存一套。
打开动作：reader / app / finder / system / browser_out 一律 POST /open（服务端校验后交白名单 App）；
browser_in 在 Tower.app 里走原生浏览器桥（window.tnBrowserOpen），普通浏览器没有内部浏览器，按新标签页打开。
左键：文件卡片按配置；网址：Tower.app 里配置为 browser_out 才拦截（browser_in 仍由 mirror_ui_browser 的原有拦截处理）；讲解页卡片（a.doclink）只在 Tower.app 里按配置分流。
右键：外部网址「用内部浏览器打开 / 用外部浏览器打开 / 复制链接」，文件卡片「用其他方式打开」列出已装 App；都只管这一次，不改配置。菜单沿用顶栏右键菜单的 .tbctx 样式。"""

JS = r"""
(function(){if(window.tnOpen)return;
var cfg=null,loading=null,TA=/Tower(App|Lite)\//.test(navigator.userAgent);
var BOOK='<svg class="ow-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 7c-1.5-1.5-3.5-2-6-2H3v13h3c2.5 0 4.5.5 6 2 1.5-1.5 3.5-2 6-2h3V5h-3c-2.5 0-4.5.5-6 2zM12 7v13"/></svg>',
GLOBE='<svg class="ow-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/></svg>',
DOC='<svg class="ow-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6v20h12V6zM14 2v5h5"/></svg>';
function load(cb){if(cfg){cb&&cb(cfg);return Promise.resolve(cfg)}
if(!loading)loading=fetch("/open-config",{credentials:"same-origin"}).then(function(r){return r.ok?r.json():Promise.reject()}).then(function(d){cfg=d;return d}).catch(function(){loading=null;return null});
return loading.then(function(d){cb&&d&&cb(d);return d})}
function ext(n){var b=String(n).split("/").pop(),i=b.lastIndexOf(".");return i>0?b.slice(i+1).toLowerCase():""}
function rule(e){e=(e||"").toLowerCase();if(!cfg)return{how:"system"};var rs=cfg.config.rules,ks=[e,"*"],i,j;
for(i=0;i<2;i++)for(j=0;j<rs.length;j++)if(ks[i]&&rs[j].ext.indexOf(ks[i])>=0)return{how:rs[j].how,app:rs[j].app};return{how:"system"}}
function app(id){return cfg&&cfg.apps.filter(function(a){return a.id===id})[0]||null}
function label(r){var a=r.how==="app"&&app(r.app);
return r.how==="app"?"用 "+(a?a.name:"指定 App")+" 打开":r.how==="reader"?"在看板阅读器中打开":r.how==="browser_in"?"在内部浏览器中打开":r.how==="browser_out"?"在外部浏览器中打开":r.how==="finder"?"在 Finder 里显示":"用系统默认方式打开"}
function icon(r){var id=r.how==="app"?r.app:r.how==="finder"?"finder":"";
if(id)return'<img class="ow-ico" src="/open-app-icon/'+id+'.png?s=64" alt="" draggable="false">';
return r.how==="reader"?BOOK:r.how==="browser_in"||r.how==="browser_out"?GLOBE:DOC}
function fileUrl(k){return"/f/"+k.split("/").map(encodeURIComponent).join("/")}
function browserIn(u){var a=new URL(u,location.href).href;if(window.tnBrowserOpen&&window.tnBrowserOpen(a))return;window.open(a,"_blank","noopener")}
var busy=false;
function post(body,el){if(busy)return;busy=true;var t=el&&el.querySelector&&el.querySelector(".ow-main")||el,T=t&&t.title,
fl=function(c,ms){el&&el.classList.add(c);setTimeout(function(){el&&el.classList.remove(c)},ms)},
bad=function(m){if(t){t.title=m;setTimeout(function(){t.title=T},1500)}fl("mb-err",1500)};
fetch("/open",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify(body)})
.then(function(r){r.ok?fl("mb-ok",300):bad("没打开（"+r.status+"）")}).catch(function(){bad("没打开")}).then(function(){setTimeout(function(){busy=false},600)})}
/* t = {file:路径} | {open:栏目/相对路径} | {url:网址}；how 缺省 = 按配置 */
function open(t,how,appId,el){var kind=t.file?"file":t.open?"open":"url",v=t[kind],r=how?{how:how,app:appId}:rule(kind==="url"?"url":ext(v));
if(r.how==="browser_in"){if(kind==="url"){browserIn(v);return}if(kind==="open"){browserIn(fileUrl(v));return}}
var b={};b[kind]=v;if(how){b.how=how;if(how==="app")b.app=appId}post(b,el)}
window.tnOpen={load:load,rule:rule,label:label,icon:icon,ext:ext,open:open,app:app,apps:function(){return cfg?cfg.apps:[]}};
/* 右键菜单（.tbctx 样式）：items=[{icon?,text,fn}] */
function closeMenu(){var c=document.querySelector(".tbctx.owctx");if(c)c.remove()}
function menu(x,y,items){closeMenu();var c=document.createElement("div");c.className="tbctx owctx";
items.forEach(function(it){var b=document.createElement("button");b.type="button";if(it.icon){b.className="owit";b.insertAdjacentHTML("afterbegin",it.icon)}b.appendChild(document.createTextNode(it.text));b.onclick=function(){closeMenu();it.fn()};c.appendChild(b)});
document.body.appendChild(c);c.style.left=Math.max(4,Math.min(x,innerWidth-c.offsetWidth-4))+"px";c.style.top=Math.max(4,Math.min(y,innerHeight-c.offsetHeight-4))+"px"}
function extLink(a){try{var u=new URL(a.href,location.href);return/^https?:$/.test(u.protocol)&&u.origin!==location.origin?u.href:null}catch(e){return null}}
function docKey(a){var m=/[?&]doc=([^&]+)/.exec(a.getAttribute("href")||"");try{return m?decodeURIComponent(m[1]):""}catch(e){return""}}
document.addEventListener("click",function(e){var t=e.target;if(!t.closest)return;
var c=t.closest(".fcard")||(matchMedia("(hover:hover) and (pointer:fine)").matches&&t.closest(".sf-file[data-path]"));if(c){var p=c.dataset.path;if(!p)return;e.preventDefault();if(t.closest(".fc-rev"))open({file:p},"finder",null,c);else load(function(){open({file:p},null,null,c)});return}
var a=t.closest(".chat .in a[href]");if(!a||!TA)return;
if(a.classList.contains("doclink")){var k=docKey(a);if(!k||!cfg)return;var r=rule(ext(k));if(r.how==="reader")return;e.preventDefault();e.stopImmediatePropagation();open({open:k},null,null,a);return}
var u=extLink(a);if(u&&cfg&&rule("url").how==="browser_out"){e.preventDefault();e.stopImmediatePropagation();open({url:u},"browser_out",null,a)}},true);
document.addEventListener("contextmenu",function(e){var t=e.target;if(!t.closest)return;
var a=t.closest(".chat .in a[href]"),u=a&&extLink(a);
if(u){e.preventDefault();menu(e.clientX,e.clientY,[
{text:"用内部浏览器打开",fn:function(){browserIn(u)}},
{text:"用外部浏览器打开",fn:function(){open({url:u},"browser_out")}},
{text:"复制链接",fn:function(){window.tnCopy(u).catch(function(){ltToast("复制链接失败，请重试")})}}
]);return}
var c=t.closest(".fcard")||(matchMedia("(hover:hover) and (pointer:fine)").matches&&t.closest(".sf-file[data-path]"));if(!c||!c.dataset.path)return;e.preventDefault();var p=c.dataset.path;
load(function(){var items=cfg.apps.filter(function(x){return x.kind!=="term"}).map(function(x){return{icon:icon({how:"app",app:x.id}),text:x.id==="finder"?"在 Finder 中显示":"用 "+x.name+" 打开",fn:function(){open({file:p},x.id==="finder"?"finder":"app",x.id,c)}}});
items.push({text:"用系统默认方式打开",fn:function(){open({file:p},"system",null,c)}});menu(e.clientX,e.clientY,items)})});
document.addEventListener("pointerdown",function(e){if(!(e.target.closest&&e.target.closest(".owctx")))closeMenu()},true);
document.addEventListener("keydown",function(e){if(e.key==="Escape")closeMenu()});window.addEventListener("blur",closeMenu);
document.addEventListener("error",function(e){var i=e.target;if(!i||i.tagName!=="IMG"||!i.closest)return;var w=i.closest(".fc-ic");if(w)w.classList.add("noimg");else if(i.classList.contains("ow-ico"))i.outerHTML=DOC},true);  // 图标取不到：文件卡片显示后缀小标，App 图标换通用文档线图
mounts.push(function(){load()});
})();
"""

CSS = """.tbctx.owctx{min-width:180px}.owctx .owit{display:flex;align-items:center;gap:9px}
.owctx .ow-ico{width:18px;height:18px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.owctx img.ow-ico{border-radius:4px}"""
