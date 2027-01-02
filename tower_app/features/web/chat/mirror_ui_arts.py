"""mirror_ui_arts.py — 会话页「产物」：右栏「产物」分区（宽屏，分区壳见 mirror_ui_railsec）+ 资料面板里的同一份列表（手机/窄屏）。
数据是 feed 的 arts（mirror_artifacts.collect 归集，首屏在 #artsrc 的 data-arts 里）：讲解页、对话里交付的文件和图片，最新在前。
每行：类型图标 + 标题 + 相对时间 + 未读点，右边「引用」。超过 8 条出过滤框；没有产物显示空态，且不单独撑开原本隐藏的右栏。
右栏里超过 5 条且没输过滤词时只露前 5 条，底下「展开其余 N 份 / 收起」原地切换（AX），免得产物太多把任务和改动顶出屏幕；手机面板里照旧全列。
手机顶栏有「产物」钮（有产物才显示，有未读带红点），点开资料面板并滚到这份列表。
左键：讲解页宽屏走左侧就地阅读区（tnDocPane.open，保留选字批注）、窄屏进阅读页；图片开大图 #lb；其余文件桌面按打开方式配置打开（POST /open {"open_art": id}），窄屏开签名链接。
右键（桌面）：在产物行上右键可选择「在 Finder 中显示」或用指定已装 App / 系统默认方式打开。
引用：往输入框光标处插一行「产物《标题》：路径」并聚焦（tnComposer.insert），不发送。
ARTS_JS 并进 mirror_sessions_ui.JS 的闭包（共用 $ / P / esc / RAIL / rail / swapHtml / TG / mounts / hooks / RT / matClose）。"""

ARTS_CSS = """.art-cats{display:flex;flex-wrap:wrap;gap:4px;margin:0 0 6px}
.art-cat{padding:2px 8px;border:1px solid var(--line);border-radius:999px;background:var(--sunk);color:var(--mute);font-size:11.5px;line-height:1.5;cursor:pointer}
.art-cat:hover{color:var(--fg)}.art-cat.on{background:var(--you);border-color:var(--you);color:#fff;font-weight:600}
.art-more{display:block;width:100%;min-height:30px;margin:4px 0 2px;border:0;border-radius:8px;background:none;color:var(--mute);font-size:12px}.art-more:hover{background:var(--sunk);color:var(--fg)}
.art-q{display:block;box-sizing:border-box;width:100%;height:30px;margin:2px 0 8px;padding:0 9px;border:1px solid var(--line);border-radius:8px;background:var(--sunk);color:var(--fg);font-size:13px;outline:0;-webkit-appearance:none;appearance:none}
.art-q:focus{border-color:var(--faint)}
.art-em{padding:14px 8px;color:var(--mute);font-size:12.5px;line-height:1.6}
.art-row{position:relative;display:flex;align-items:center;gap:4px;height:34px;border-radius:8px}.art-row:hover{background:var(--sunk)}.art-row.cur{background:var(--sel)}.art-row.cur .art-t b{font-weight:600}
.art-main{flex:1;min-width:0;display:flex;align-items:center;gap:8px;height:100%;padding:0 8px 0 5px;border:0;background:none;color:inherit;text-align:left}
.art-ic{flex:none;display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:6px;background:color-mix(in srgb,var(--mute) 12%,transparent);color:var(--mute)}
.art-ic svg{width:13.5px;height:13.5px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.art-ic[data-ak=preview]{background:color-mix(in srgb,var(--done) 16%,transparent);color:var(--done)}
.art-ic[data-ak=link]{background:color-mix(in srgb,#3b82f6 15%,transparent);color:#3b82f6}
.art-ic[data-ak=doc]{background:color-mix(in srgb,#8b5cf6 15%,transparent);color:#8b5cf6}
.art-ic[data-ak=word]{background:color-mix(in srgb,#2563eb 15%,transparent);color:#2563eb}
.art-ic[data-ak=excel]{background:color-mix(in srgb,#16a34a 15%,transparent);color:#16a34a}
.art-ic[data-ak=ppt]{background:color-mix(in srgb,#ea580c 15%,transparent);color:#ea580c}
.art-ic[data-ak=pdf]{background:color-mix(in srgb,#dc2626 15%,transparent);color:#dc2626}
.art-ic[data-ak=image]{background:color-mix(in srgb,#0ea5e9 15%,transparent);color:#0ea5e9}
.art-t{flex:1;min-width:0;display:flex;align-items:center;gap:6px}
.art-t b{flex:1;min-width:0;font-size:13px;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.art-row.un .art-t b{font-weight:700}
.art-row.art-link .art-t b{color:var(--you);font-family:var(--mono);font-size:12.5px}
.art-row.art-link:hover .art-t b{text-decoration:underline;text-underline-offset:2px}
.art-pill{display:inline-block;vertical-align:1px;margin-right:5px;padding:0 5px;border-radius:5px;background:color-mix(in srgb,var(--you) 16%,transparent);color:var(--you);font-family:var(--sans);font-size:10.5px;font-weight:600;line-height:16px}
.art-t small{flex:none;font-size:11.5px;color:var(--faint);white-space:nowrap}
.art-dot{flex:none;width:7px;height:7px;border-radius:50%;background:var(--old)}
.art-ref{flex:none;margin-right:4px;padding:0 9px;height:24px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--mute);font-size:11.5px;white-space:nowrap}
.art-ref:hover{color:var(--fg)}.art-ref.no{color:var(--faint)}
@media (hover:hover) and (pointer:fine){.art-ref{position:absolute;right:5px;top:50%;transform:translateY(-50%);margin-right:0;opacity:0;pointer-events:none;transition:opacity .12s}
.art-row:hover .art-ref,.art-row:focus-within .art-ref{opacity:1;pointer-events:auto}
.art-row:hover .art-t small,.art-row:focus-within .art-t small,.art-row:hover .art-dot,.art-row:focus-within .art-dot{opacity:0}}
#matbody[hidden]+#artm{display:none}
@media (min-width:1100px) and (orientation:landscape){#artbtn{display:none}}
@media (pointer:coarse){.art-row{height:44px}.art-ref{height:30px}}"""

ARTS_JS = r"""
var ARTS=[],AQ="",AX=false,AK="all",ART_MAX=5,
ART_CATS=[["all","全部"],["link","地址"],["doc","讲解页"],["file","文档"],["image","图片"]],
ART_SV='<svg viewBox="0 0 24 24" aria-hidden="true">',
ART_IC={doc:ART_SV+'<path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/></svg>',
image:ART_SV+'<rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/></svg>',
link:ART_SV+'<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18"/><path d="M12 3a14 14 0 0 0 0 18"/></svg>',
file:ART_SV+'<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M16 13H8"/><path d="M16 17H8"/><path d="M10 9H8"/></svg>'};
function artCount(){return ARTS.length}
function artUnread(){return ARTS.filter(function(x){return x.unread}).length}
function artAgo(t){if(!t)return"";var m=Math.floor((Date.now()/1000-t)/60);return m<1?"刚刚":m<60?m+" 分钟前":m<1440?Math.floor(m/60)+" 小时前":Math.floor(m/1440)+" 天前"}
function artSize(n){return n==null?"":n<1024?n+" B":n<1048576?(n/1024).toFixed(n<10240?1:0)+" KB":(n/1048576).toFixed(1)+" MB"}
function artVis(){var q=AQ.trim().toLowerCase();return ARTS.filter(function(x){return (AK==="all"||x.kind===AK)&&(!q||((x.title||"")+" "+(x.path||"")).toLowerCase().indexOf(q)>=0)})}
function artCats(){var cnt={};ARTS.forEach(function(x){cnt[x.kind]=(cnt[x.kind]||0)+1});var ks=Object.keys(cnt);if(ks.length<2){AK="all";return""}
if(AK!=="all"&&!cnt[AK])AK="all";
return '<div class="art-cats" role="tablist" aria-label="产物分类">'+ART_CATS.filter(function(c){return c[0]==="all"||cnt[c[0]]}).map(function(c){
var k=c[0],n=k==="all"?ARTS.length:cnt[k];return '<button type="button" class="art-cat'+(AK===k?" on":"")+'" data-akat="'+k+'" role="tab" aria-selected="'+(AK===k?"true":"false")+'">'+c[1]+" "+n+"</button>"}).join("")+"</div>"}
function artKindKey(x){if(x.kind==="link")return x.ext==="预览"?"preview":"link";
if(x.kind==="doc"||x.kind==="image")return x.kind;
var e=(x.ext||"").toLowerCase();
if(e==="doc"||e==="docx")return"word";if(e==="xls"||e==="xlsx"||e==="csv")return"excel";
if(e==="ppt"||e==="pptx")return"ppt";if(e==="pdf")return"pdf";return"file"}
function artActiveKey(){return window.tnDocPane&&window.tnDocPane.active?window.tnDocPane.active()||"":""}
function artRow(x){var isL=x.kind==="link",loc=isL&&x.ext==="预览",cur=x.kind==="doc"&&artActiveKey()===x.id.slice(2),
meta=isL?"":artAgo(x.mt),
cls="art-row"+(x.unread?" un":"")+(cur?" cur":"")+(isL?" art-link":"")+(loc?" art-local":""),
pill=loc?'<span class="art-pill">预览</span>':isL?'<span class="art-pill">网址</span>':"";
return '<div class="'+cls+'" role="listitem"'+(cur?' aria-current="true"':"")+'><button type="button" class="art-main" data-aopen="'+esc(x.id)+'"><span class="art-ic" data-ak="'+artKindKey(x)+'">'+(ART_IC[x.kind]||ART_IC.file)+'</span>'
+'<span class="art-t"><b>'+pill+esc(x.title)+'</b>'+(meta?'<small>'+esc(meta)+'</small>':"")+'</span>'+(x.unread?'<i class="art-dot"></i>':"")+'</button>'
+'<button type="button" class="art-ref" data-aref="'+esc(x.id)+'">引用</button></div>'}
function artList(lim){if(!ARTS.length)return '<div class="art-em">这条会话还没有产物。讲解页、对话里交付的文件和截图会出现在这里。</div>';
var cats=artCats(),h=ARTS.length>8?'<input type="search" class="art-q" placeholder="过滤产物…" aria-label="过滤产物" autocomplete="off" spellcheck="false" value="'+esc(AQ)+'">':"",v=artVis(),cap=lim&&!AQ.trim()&&AK==="all"&&v.length>ART_MAX,
shown=cap&&!AX?v.slice(0,ART_MAX):v,more=cap?'<button type="button" class="art-more" data-axtog="1" aria-expanded="'+AX+'">'+(AX?"收起":"展开其余 "+(v.length-ART_MAX)+" 份")+"</button>":"";
return cats+h+(v.length?'<div class="art-l" role="list">'+shown.map(artRow).join("")+"</div>"+more:'<div class="art-em">没有匹配的产物</div>')}
function artsHtml(){return '<div class="art-p">'+artList(true)+"</div>"}
function artSheet(){var s=$("artm");if(s)swapHtml(s,"<h4>产物"+(ARTS.length?" · "+ARTS.length:"")+"</h4>"+artList())}
function artBtn(){var b=$("artbtn"),d=$("artdot");if(b)b.hidden=!ARTS.length;if(d)d.hidden=!artUnread()}
function artPaint(){if(RAIL_EXT.ime)return;rail();artSheet();artBtn()}
window.tnArtsSync=artPaint;
window.tnArts={list:function(){return ARTS.slice()},open:function(id){var x=artById(id);if(x)artOpen(x)}};
function artSet(a){ARTS=Array.isArray(a)?a:[];artPaint()}
function artById(id){for(var i=0;i<ARTS.length;i++)if(ARTS[i].id===id)return ARTS[i];return null}
function artPost(body,el){var fl=function(c,ms){if(el&&el.classList){el.classList.add(c);setTimeout(function(){el.classList.remove(c)},ms)}};
fetch("/open",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset&&document.body.dataset.csrf||""},body:JSON.stringify(body)})
.then(function(r){fl(r.ok?"mb-ok":"mb-err",r.ok?300:1500)}).catch(function(){fl("mb-err",1500)})}
function artOpen(x,el){x.unread=false;
if(x.kind==="doc"){if(RAIL()&&window.tnDocPane)window.tnDocPane.open(x.id.slice(2),x.url,x.title);else location.href=x.reader_url||x.url}
else if(x.kind==="image"){tnViewer.open([x.url]);matClose()}
else if(x.kind==="link"){if(window.tnOpen&&window.tnOpen.open&&/Tower(App|Lite)\//.test(navigator.userAgent))window.tnOpen.open({url:x.url},null,null,el);else window.open(x.url,"_blank","noopener")}
else if(RAIL()||!x.url)artPost({open_art:x.id},el);
else window.open(x.url,"_blank","noopener");artPaint()}
function artMenu(x,el,px,py){var cur=document.querySelector&&document.querySelector(".tbctx.owctx");if(cur)cur.remove();
var show=function(items){var c=document.createElement("div");c.className="tbctx owctx";
items.forEach(function(it){var b=document.createElement("button");b.type="button";if(it.icon){b.className="owit";b.insertAdjacentHTML("afterbegin",it.icon)}b.appendChild(document.createTextNode(it.text));b.onclick=function(){c.remove();it.fn()};c.appendChild(b)});
document.body.appendChild(c);c.style.left=Math.max(4,Math.min(px,innerWidth-c.offsetWidth-4))+"px";c.style.top=Math.max(4,Math.min(py,innerHeight-c.offsetHeight-4))+"px"};
if(x.kind==="link"){show([
{text:"用内部浏览器打开",fn:function(){if(window.tnBrowserOpen)window.tnBrowserOpen(x.url);else window.open(x.url,"_blank","noopener")}},
{text:"用外部浏览器打开",fn:function(){artPost({url:x.url,how:"browser_out"},el)}},
{text:"复制链接",fn:function(){if(window.tnCopy)window.tnCopy(x.url);else if(navigator.clipboard)navigator.clipboard.writeText(x.url)}}]);return}
var build=function(apps){var items=(apps||[]).filter(function(a){return a.kind!=="term"}).map(function(a){var f=a.id==="finder";return{icon:window.tnOpen&&window.tnOpen.icon?window.tnOpen.icon({how:"app",app:a.id}):"",text:f?"在 Finder 中显示":"用 "+a.name+" 打开",fn:function(){artPost(f?{open_art:x.id,how:"finder"}:{open_art:x.id,how:"app",app:a.id},el)}}});
if(!items.length)items.push({text:"在 Finder 中显示",fn:function(){artPost({open_art:x.id,how:"finder"},el)}});
items.push({text:"用系统默认方式打开",fn:function(){artPost({open_art:x.id,how:"system"},el)}});show(items)};
if(window.tnOpen&&window.tnOpen.load)window.tnOpen.load(function(d){build(d&&d.apps)});else build([])}
function artQuote(x){return "产物《"+x.title+"》："+(x.path||x.title)}
function artRef(x,b){var ok=!!(window.tnComposer&&window.tnComposer.insert&&window.tnComposer.insert(artQuote(x)));
if(ok){matClose();return}var o=b.textContent;b.textContent="不能输入";b.classList.add("no");setTimeout(function(){b.textContent=o;b.classList.remove("no")},1500)}
function artDrawer(){if(document.documentElement.classList.contains("mac-browser-open"))return;document.body.classList.add("matopen");var s=$("artm");if(s&&s.scrollIntoView)s.scrollIntoView({block:"start"})}
document.addEventListener("click",function(e){var t=e.target;if(!t||!t.closest)return;if(t.closest("#artbtn")){artDrawer();return}if(t.closest("[data-axtog]")){e.preventDefault();AX=!AX;artPaint();return}
var cat=t.closest("[data-akat]");if(cat){e.preventDefault();AK=cat.dataset.akat||"all";artPaint();return}
var o=t.closest("[data-aopen]"),r=o?null:t.closest("[data-aref]");if(!o&&!r)return;
var x=artById(o?o.dataset.aopen:r.dataset.aref);if(!x)return;e.preventDefault();if(o)artOpen(x,o);else artRef(x,r)});
document.addEventListener("contextmenu",function(e){var t=e.target,o=t&&t.closest&&t.closest("[data-aopen]");if(!o||!RAIL())return;var x=artById(o.dataset.aopen);if(!x)return;e.preventDefault();artMenu(x,o,e.clientX,e.clientY)});
document.addEventListener("input",function(e){var t=e.target;if(!t.classList||!t.classList.contains("art-q")||e.isComposing)return;AQ=t.value;artPaint()});
document.addEventListener("compositionstart",function(e){if(e.target.classList&&e.target.classList.contains("art-q"))RAIL_EXT.ime=true});
document.addEventListener("compositionend",function(e){if(!e.target.classList||!e.target.classList.contains("art-q"))return;RAIL_EXT.ime=false;AQ=e.target.value;artPaint()});
mounts.push(function(){var s=$("artsrc"),a=[];try{a=JSON.parse(s&&s.dataset.arts||"[]")}catch(er){}AQ="";AX=false;AK="all";ARTS=Array.isArray(a)?a:[];artPaint()});
hooks.push(function(d){if(d.arts!==undefined)artSet(d.arts)});
"""
