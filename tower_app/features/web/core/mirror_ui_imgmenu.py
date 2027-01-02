"""mirror_ui_imgmenu.py — 图片右键的中文小菜单：放大看 / 复制图片 / 在 Finder 中显示（Mac App）或 下载图片（浏览器）。

跟着看大图那份 HEAD 走（mirror_ui_viewer），主人页、访客页、讲解页都有；只管点得开大图的图和大图本身，图标、头像照旧。
只在有鼠标的设备上接管，手机长按还是系统那份（按住时先把小图换成原图）。原来的 Mac App 接不了下载，只给「在 Finder 中显示」；新壳两样都给：
只有磁盘上真有文件的图（/i/…）才有这一项，贴在对话里的截图没有原文件。菜单自己带样式：单独打开的网页没有 Tower 的变量，用系统色兜底。"""

CSS = """.im-m{position:fixed;z-index:9999;box-sizing:border-box;min-width:168px;padding:4px;border:1px solid var(--line,#8886);border-radius:var(--r,10px);background:var(--card,Canvas);color:var(--fg,CanvasText);box-shadow:0 8px 24px rgba(0,0,0,.33);outline:0}
.im-m button{display:flex;align-items:center;gap:10px;width:100%;height:34px;margin:0;padding:0 12px;border:0;border-radius:7px;background:none;color:inherit;font:500 13px/1 var(--sans,system-ui,sans-serif);text-align:left;cursor:pointer}
.im-m button:is(:hover,:focus-visible){background:var(--sunk,#8883);outline:0}.im-m button:disabled{background:none;cursor:default}
.im-m svg{flex:none;width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;opacity:.75}"""

JS = r"""(function(){if(window.tnImgMenu)return;window.tnImgMenu=1;var box=null;
var D={zoom:'M11 4a7 7 0 100 14 7 7 0 000-14zM16 16l4 4M11 8v6M8 11h6',copy:'M9 9h11v11H9zM5 15H4V4h11v1',down:'M12 4v11M7 11l5 5 5-5M5 20h14',find:'M3 7h6l2 2h10v10H3z',quote:'M9 14L4 9l5-5M20 20v-7a4 4 0 00-4-4H4'};
function shut(){if(box){box.remove();box=null}}
function png(src){return fetch(src).then(function(r){if(!r.ok)throw 0;return r.blob()}).then(function(b){if(b.type==='image/png')return b;
return createImageBitmap(b).then(function(i){var c=document.createElement('canvas');c.width=i.width;c.height=i.height;c.getContext('2d').drawImage(i,0,0);
return new Promise(function(ok,no){c.toBlob(function(x){x?ok(x):no(0)},'image/png')})})})}
function copy(src){return navigator.clipboard.write([new ClipboardItem({'image/png':png(src)})])}  // 剪贴板只收 PNG；要在点击当下就写，图边取边给
function save(src){var a=document.createElement('a');a.href=src;a.download='';a.hidden=true;document.body.appendChild(a);a.click();a.remove()}
function finder(src){return fetch('/open',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Board-Token':document.body.dataset.csrf||''},
body:JSON.stringify({reveal_img:new URL(src,location.href).pathname})}).then(function(r){if(!r.ok)throw 0})}
function canCopy(){return !!(window.isSecureContext&&window.ClipboardItem&&navigator.clipboard&&navigator.clipboard.write)}
function isApp(){return /TowerApp\//.test(navigator.userAgent)}
function hasFinder(){return isApp()||/TowerLite\//.test(navigator.userAgent)&&/Macintosh/.test(navigator.userAgent)}
window.tnImgAct={copy:copy,save:save,finder:finder,canCopy:canCopy,isApp:isApp};
function row(icon,text,run,done,fail){var b=document.createElement('button');b.type='button';b.setAttribute('role','menuitem');b.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+D[icon]+'"/></svg><span></span>';
var t=b.lastChild;t.textContent=text;b.addEventListener('click',function(e){e.preventDefault();e.stopPropagation();var p=null,mine=box;try{p=run()}catch(x){p=Promise.reject(x)}
if(!p||!p.then)return shut();b.disabled=true;p.then(function(){t.textContent=done},function(){t.textContent=fail}).then(function(){setTimeout(function(){if(box===mine)shut()},900)})});box.appendChild(b)}
function open(src,alt,big,x,y,extra){shut();box=document.createElement('div');box.className='im-m';box.tabIndex=-1;box.setAttribute('role','menu');box.setAttribute('aria-label','图片');
if(!big)row('zoom','放大看',function(){tnViewer.open([{src:src,alt:alt}])});
if(window.isSecureContext&&window.ClipboardItem&&navigator.clipboard&&navigator.clipboard.write)row('copy','复制图片',function(){return copy(src)},'已复制','没复制成');
if(!isApp())row('down','下载图片',function(){save(src)});
if(hasFinder()&&new URL(src,location.href).pathname.indexOf('/i/')===0)row('find','在 Finder 中显示',function(){return finder(src)},'已打开 Finder','没打开');
if(extra)row('quote',extra.label,extra.run);
if(!box.children.length){box=null;return false}
document.body.appendChild(box);box.style.left=Math.max(4,Math.min(x,innerWidth-box.offsetWidth-4))+'px';box.style.top=Math.max(4,Math.min(y,innerHeight-box.offsetHeight-4))+'px';box.focus({preventScroll:true});return true}
document.addEventListener('contextmenu',function(e){var t=e.target;if(!t.closest||!matchMedia('(hover:hover) and (pointer:fine)').matches)return;if(t.closest('.im-m')){e.preventDefault();return}shut();
var lb=t.closest('.lb'),a=t.closest('a.shot,a[data-view]'),i=t.tagName==='IMG'?t:a&&a.querySelector('img');if(!i||!lb&&!a&&!i.matches('img[data-view],[data-view-all] img'))return;
var ex=!lb&&typeof window.tnSelfMsgQuote==='function'?window.tnSelfMsgQuote(t,{left:e.clientX,top:e.clientY,right:e.clientX,bottom:e.clientY}):null;
if(open(a&&!lb?a.href:i.currentSrc||i.src,i.alt||'',!!lb,e.clientX,e.clientY,ex)){e.preventDefault();e.stopImmediatePropagation()}},true);
document.addEventListener('pointerdown',function(e){if(box&&!box.contains(e.target))shut();if(e.pointerType==='touch')press(e.target)},true);
// 手机长按出来的是系统菜单，存的、拷的就是 <img> 正载着的那张：按住不放就赶在它弹出前把小图换成原图；一滑一松就不换
var held=0;function press(i){clearTimeout(held);if(i.tagName!=='IMG'||!/\?s=1$/.test(i.src))return;
held=setTimeout(function(){var full=new Image();full.onload=function(){i.src=full.src};full.src=i.src.replace(/\?s=1$/,'')},180)}
['pointerup','pointercancel'].forEach(function(n){document.addEventListener(n,function(){clearTimeout(held)},true)});
['blur','resize','pagehide'].forEach(function(n){window.addEventListener(n,shut)});document.addEventListener('wheel',shut,{capture:true,passive:true});  // 只认自己滚轮：对话在跑时会自动往下滚，不能把刚弹出的菜单收掉
// 比看大图那层先听按键：菜单开着时 Esc 只收菜单；上下键选、回车点；别的键（比如左右翻图）先收菜单再照常走，免得还对着上一张
window.addEventListener('keydown',function(e){if(!box||e.metaKey||e.ctrlKey||e.altKey)return;var l=[].slice.call(box.children),i=l.indexOf(document.activeElement),d={ArrowDown:1,ArrowUp:-1}[e.key];
if(e.key==='Escape')shut();else if(d)l[i<0?(d>0?0:l.length-1):(i+d+l.length)%l.length].focus();else if((e.key==='Enter'||e.key===' ')&&i>=0)l[i].click();else{if(e.key!=='Tab')shut();return}
e.preventDefault();e.stopImmediatePropagation()},true)})();"""
