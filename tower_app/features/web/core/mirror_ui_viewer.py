"""mirror_ui_viewer.py — 全站共用的看大图（对标 Alma 1:1 极简风格）：
纯黑全屏留白 + 极简顶栏（全会话序号 i / N、标注、复制、下载、关闭）+ 裸左右箭头 + 键盘/手势切图与缩放 + 就地图片批注。

mirror_settings.inject 已把 HEAD 装进每个 Tower 页面，新页面不用再写：
- 会话页（#chat）点任意图片自动串起整个当前会话的所有图片，跨消息直接切换上一张 / 下一张；
- 独立分组容器支持 `data-view-group`；讲解页用 DOC_HEAD；
- 脚本里直接开：`tnViewer.open([地址, …], 从第几张)`。
"""
from tower_app.features.web.core import mirror_ui_annotate as annotate
from tower_app.features.web.core import mirror_ui_imgmenu as imgmenu

CSS = """.lb{position:fixed;inset:0;z-index:9998;display:flex;align-items:center;justify-content:center;padding:24px;background:transparent;pointer-events:none;overflow:hidden}
.lb.full{padding:0;background:rgba(0,0,0,.95);pointer-events:auto;touch-action:none;overscroll-behavior:contain;cursor:zoom-out}
.lb[hidden],.lb [hidden]{display:none}
.lb-win{box-sizing:border-box;position:fixed;display:flex;align-items:center;justify-content:center;width:min(1240px,86vw);height:min(920px,90vh);min-width:360px;min-height:280px;max-width:calc(100vw - 16px);max-height:calc(100vh - 16px);padding:44px 30px 10px;border:1px solid rgba(255,255,255,.16);border-radius:14px;background:#0b0b0e;box-shadow:0 20px 56px rgba(0,0,0,.52),0 0 0 1px rgba(0,0,0,.35);overflow:hidden;pointer-events:auto;touch-action:none;overscroll-behavior:contain;resize:both;cursor:default}
.lb.full .lb-win{position:relative;left:auto!important;top:auto!important;width:100%!important;height:100%!important;max-width:none;max-height:none;border:0;border-radius:0;box-shadow:none;resize:none;padding:calc(50px + env(safe-area-inset-top)) 48px calc(20px + env(safe-area-inset-bottom))}
.lb img{display:block;width:auto!important;height:auto!important;max-width:100%!important;max-height:100%!important;object-fit:contain;border:0;border-radius:6px;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none}
.lb.can img{cursor:zoom-in}.lb.big img{cursor:grab}
.lb-head{position:absolute;top:0;left:0;right:0;z-index:2;display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:42px;padding:5px 44px 5px 14px;background:rgba(0,0,0,.62);border-bottom:1px solid rgba(255,255,255,.08);color:rgba(255,255,255,.78);font:500 13px/1 var(--sans,system-ui,sans-serif);cursor:grab;user-select:none;-webkit-user-select:none}
.lb-head:active{cursor:grabbing}
.lb.full .lb-head{cursor:default;padding-top:calc(6px + env(safe-area-inset-top))}
.lb-hl{display:inline-flex;align-items:center;gap:10px;min-width:0}
.lb-cnt{flex:none;color:rgba(255,255,255,.72);font-variant-numeric:tabular-nums}
.lb-cap{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:rgba(255,255,255,.78);max-width:36vw}
.lb-hr{display:inline-flex;align-items:center;gap:4px;flex:none}
.lb-hr button{display:inline-flex;align-items:center;justify-content:center;gap:5px;min-width:30px;height:30px;padding:0 8px;border:0;border-radius:7px;background:none;color:rgba(255,255,255,.84);font:inherit;cursor:pointer;white-space:nowrap;transition:background .12s,color .12s}
.lb-hr button:hover:not(:disabled){background:rgba(255,255,255,.12);color:#fff}
.lb-hr button:disabled{opacity:.38;cursor:default}
.lb-hr button svg{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round;flex:none}
.lb-win>button{position:absolute;z-index:3;width:38px;height:38px;padding:0;border:0;border-radius:8px;background:none;color:rgba(255,255,255,.72);font:26px/38px system-ui,sans-serif;cursor:pointer;transition:color .12s,background .12s}
.lb-win>button:hover{color:#fff;background:rgba(255,255,255,.1)}
.lb-win .lbx{top:4px;right:7px;width:32px;height:32px;font:17px/32px system-ui,sans-serif}
.lb.full .lb-win .lbx{top:calc(5px + env(safe-area-inset-top))}
.lb-win .lbp{left:4px;top:calc(50% - 19px)}.lb-win .lbn{right:4px;top:calc(50% - 19px)}
@media(max-width:600px),(pointer:coarse){.lb{padding:0;background:rgba(0,0,0,.95);pointer-events:auto;touch-action:none}.lb-win{position:relative;left:auto!important;top:auto!important;width:100%!important;height:100%!important;max-width:none;max-height:none;min-width:0;min-height:0;border:0;border-radius:0;box-shadow:none;resize:none;padding:calc(52px + env(safe-area-inset-top)) 10px calc(20px + env(safe-area-inset-bottom))}.lb-head{cursor:default;padding:calc(6px + env(safe-area-inset-top)) 50px 6px 14px}.lb-hr button{min-width:40px;height:40px}.lb-win .lbx{top:calc(5px + env(safe-area-inset-top));width:40px;height:40px;line-height:40px}.lb-max{display:none!important}}
/* 会话内多图自适应画廊 + 桌面悬停快捷浮标 + 图片简短说明 */
.shots{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.shots[data-n="2"]{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;max-width:560px}
.shots[data-n]:not([data-n="1"]):not([data-n="2"]){display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;max-width:580px}
.shots[data-n]:not([data-n="1"]) a.shot{display:flex;flex-direction:column;width:100%;overflow:hidden;border-radius:10px;border:1px solid var(--line)}
.shots[data-n]:not([data-n="1"]) a.shot img{width:100%!important;height:auto!important;aspect-ratio:4/3;max-height:none!important;object-fit:cover;display:block}
@media(max-width:600px){.shots[data-n]:not([data-n="1"]){grid-template-columns:repeat(2,minmax(0,1fr))}}
a.shot{position:relative}
.si-cap{display:block;padding:4px 8px;font-size:11.5px;line-height:1.35;color:var(--mute);background:color-mix(in srgb,var(--sunk) 72%,transparent);border-top:1px solid var(--line);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.shot-bar{position:absolute;top:6px;right:6px;z-index:2;display:inline-flex;align-items:center;gap:3px;padding:3px;border-radius:8px;background:rgba(20,20,22,.72);backdrop-filter:blur(6px);opacity:0;pointer-events:none;transition:opacity .12s}
.shot-bar button{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;padding:0;border:0;border-radius:6px;background:none;color:#f4f4f5;cursor:pointer}
.shot-bar button:hover{background:rgba(255,255,255,.18)}
.shot-bar button svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
@media(hover:hover) and (pointer:fine){a.shot:hover .shot-bar,a.shot:focus-within .shot-bar{opacity:1;pointer-events:auto}}"""

JS = r"""(function(){if(window.tnViewer)return;
var layer,win,image,prev,next,headEl,cntEl,capEl,annoBtn,copyBtn,saveBtn,maxBtn,extra=[],list=[],at=0,scale=1,left=0,top=0,start=null,lastTap=null,timer=null,dragged=false,multi=false,mouse=false,full=false,winDrag=null,downOnLayer=false,winDown=null,outDown=null;
var I={
  wand:'<svg viewBox="0 0 24 24"><path d="m15 4-1 1 5 5 1-1a2.83 2.83 0 0 0-4-4Z"/><path d="m13 6-8.5 8.5a2.12 2.12 0 1 0 3 3L16 9"/><path d="M5 3v4M3 5h4"/></svg>',
  cp:'<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
  ok:'<svg viewBox="0 0 24 24"><path d="M20 6 9 17l-5-5"/></svg>',
  dn:'<svg viewBox="0 0 24 24"><path d="M12 3v12m0 0-4-4m4 4 4-4M4 20h16"/></svg>',
  fd:'<svg viewBox="0 0 24 24"><path d="M3 7h6l2 2h10v10H3z"/></svg>',
  ex:'<svg viewBox="0 0 24 24"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>',
  sm:'<svg viewBox="0 0 24 24"><path d="M4 14h6v6M20 10h-6V4M14 10l7-7M10 14l-7 7"/></svg>'
};
function button(name,label,text,run){var b=document.createElement('button');b.type='button';b.className=name;b.textContent=text;b.setAttribute('aria-label',label);
b.addEventListener('click',function(event){event.stopPropagation();run()});win.appendChild(b);return b}
function headBtn(parent,ico,label,text,run){var b=document.createElement('button');b.type='button';b.innerHTML=ico+(text?'<span>'+text+'</span>':'');b.title=label;b.setAttribute('aria-label',label);
b.addEventListener('click',function(e){e.stopPropagation();run(b)});parent.appendChild(b);return b}
function clearTap(){clearTimeout(timer);lastTap=null}
function state(){layer.classList.toggle('big',scale>1);layer.classList.toggle('can',scale===1&&ratio()>1);if(annoBtn)annoBtn.disabled=!image.naturalWidth}
function reset(){clearTap();start=null;mouse=false;scale=1;left=top=0;image.style.transform='';state()}
function ratio(){var r=image.offsetWidth?image.naturalWidth/image.offsetWidth:1;return r>1.05?Math.max(1.5,r):1}  // 原图比眼前大多少；差不多大就不用放大
function zoomTo(z){if(!image||!layer)return;var nz=Math.max(1,Math.min(8,z));if(nz<=1.01){reset();return}
scale=nz;left=top=0;image.style.transform='scale('+scale+')';state()}
function isMobile(){return typeof matchMedia==='function'&&matchMedia('(max-width:600px),(pointer:coarse)').matches}
function clampWin(){
  if(!win||full||isMobile()||!win.style.left)return;
  var r=win.getBoundingClientRect?win.getBoundingClientRect():{width:1240,height:920};
  var vw=window.innerWidth||1440,vh=window.innerHeight||900;
  var l=parseFloat(win.style.left)||0,tp=parseFloat(win.style.top)||0;
  win.style.left=Math.round(Math.max(8,Math.min(vw-Math.min(180,r.width||1240),l)))+'px';
  win.style.top=Math.round(Math.max(8,Math.min(vh-48,tp)))+'px';
}
function placeWin(){
  if(!win||full||isMobile()||!win.getBoundingClientRect)return;
  if(win.style.left){clampWin();return}
  var r=win.getBoundingClientRect(),vw=window.innerWidth||1440,vh=window.innerHeight||900;
  var w=r.width||Math.min(1240,vw*0.86),h=r.height||Math.min(920,vh*0.90);
  win.style.left=Math.max(8,Math.round((vw-w)/2))+'px';
  win.style.top=Math.max(8,Math.round((vh-h)/2))+'px';
}
function startWinDrag(e){
  if(full||isMobile()||e.button||e.target.closest&&e.target.closest('button,input,textarea'))return;
  e.preventDefault();
  var r=win.getBoundingClientRect();
  winDrag={dx:e.clientX-r.left,dy:e.clientY-r.top,w:r.width,h:r.height};
}
function setFull(on){full=!!on;if(layer)layer.classList.toggle('full',full);
if(maxBtn){maxBtn.innerHTML=full?I.sm:I.ex;maxBtn.title=full?'还原浮动小窗':'全屏查看';maxBtn.setAttribute('aria-label',maxBtn.title)}
reset();if(window.tnAnnotate&&window.tnAnnotate.fit)window.tnAnnotate.fit()}
function close(){if(window.tnAnnotate&&window.tnAnnotate.isOpen())window.tnAnnotate.close(false);
if(!layer||layer.hidden)return;setFull(false);winDrag=null;winDown=null;outDown=null;layer.hidden=true;image.removeAttribute('src')}
function updateHead(){
  var cur=list[at]||{};
  if(cntEl){cntEl.textContent=list.length>1?(at+1)+' / '+list.length:'';cntEl.hidden=list.length<=1}
  var cap=(cur.cap||'').trim()||(cur.alt&&cur.alt!=='截图'?cur.alt:'');
  if(capEl){capEl.textContent=cap;capEl.hidden=!cap}
  extra.forEach(function(x){x.btn.hidden=!x.act.show(cur)});
  if(annoBtn)annoBtn.hidden=!window.tnAnnotate;
  var act=window.tnImgAct;
  if(copyBtn)copyBtn.hidden=!(act&&act.canCopy());
  if(saveBtn&&act){
    var app=act.isApp(),disk=false;
    try{disk=new URL(cur.src||'',location.href).pathname.indexOf('/i/')===0}catch(e){}
    saveBtn.hidden=app&&!disk;
    saveBtn.innerHTML=app?I.fd:I.dn;
    saveBtn.title=app?'在 Finder 中显示':'下载图片';
    saveBtn.setAttribute('aria-label',saveBtn.title);
  }
}
function show(n){if(window.tnAnnotate&&window.tnAnnotate.isOpen())window.tnAnnotate.close(false);
at=n;reset();image.src=list[n].src;image.alt=list[n].alt||'';prev.hidden=n<1;next.hidden=n>list.length-2;updateHead()}
function step(d){if(d&&list[at+d])show(at+d)}
function open(items,n){if(!items.length)return;if(!layer)build();
list=items.map(function(x){return typeof x==='string'?{src:x}:x});layer.hidden=false;placeWin();show(n||0)}
function point(touches){
  var first=touches[0],second=touches[1]||first,off=win&&win.getBoundingClientRect?win.getBoundingClientRect():{left:0,top:0};
  return {x:(first.clientX+second.clientX)/2-off.left,y:(first.clientY+second.clientY)/2-off.top,
    span:Math.max(1,Math.hypot(first.clientX-second.clientX,first.clientY-second.clientY))}
}
function begin(touches){
  start=point(touches);start.left=left;start.top=top;start.scale=scale;
  start.width=image.offsetWidth;start.height=image.offsetHeight;
  start.cx=image.offsetLeft+start.width/2;start.cy=image.offsetTop+start.height/2
}
function bound(value,limit){return limit>0?Math.max(-limit,Math.min(limit,value)):0}
function paint(at,zoom){
  scale=Math.max(1,Math.min(8,zoom));var grow=scale/start.scale,box=win||layer;
  left=bound(at.x-start.cx-(start.x-start.cx-start.left)*grow,start.width*scale/2-Math.min(start.cx,box.clientWidth-start.cx));
  top=bound(at.y-start.cy-(start.y-start.cy-start.top)*grow,start.height*scale/2-Math.min(start.cy,box.clientHeight-start.cy));
  if(scale===1)left=top=0;
  image.style.transform=scale===1?'':'translate('+left+'px,'+top+'px) scale('+scale+')';state()
}
function tap(at){
  if(lastTap&&Date.now()-lastTap.time<320&&Math.hypot(lastTap.x-at.x,lastTap.y-at.y)<36){
    clearTap();paint(at,scale>1?1:3);return
  }
  lastTap={x:at.x,y:at.y,time:Date.now()};
  timer=setTimeout(function(){lastTap=null;if(scale===1)close()},320)
}
function build(){
  layer=document.createElement('div');layer.className='lb';layer.hidden=true;
  layer.setAttribute('role','dialog');layer.setAttribute('aria-modal','true');layer.setAttribute('aria-label','看大图');
  image=document.createElement('img');image.draggable=false;
  win=document.createElement('div');win.className='lb-win';win.appendChild(image);layer.appendChild(win);
  prev=button('lbp','上一张','‹',function(){step(-1)});next=button('lbn','下一张','›',function(){step(1)});button('lbx','关闭','✕',close);
  headEl=document.createElement('div');headEl.className='lb-head';headEl.addEventListener('click',function(e){e.stopPropagation()});
  headEl.addEventListener('mousedown',startWinDrag);
  var hl=document.createElement('span');hl.className='lb-hl';
  cntEl=document.createElement('span');cntEl.className='lb-cnt';
  capEl=document.createElement('span');capEl.className='lb-cap';
  hl.appendChild(cntEl);hl.appendChild(capEl);
  var hr=document.createElement('span');hr.className='lb-hr';
  // 别的模块登记的按钮：{icon, label, show(当前图), run(当前图)}，放进 window.tnViewerActs
  extra=(window.tnViewerActs||[]).map(function(a){return {act:a,btn:headBtn(hr,a.icon,a.label,'',function(){a.run(list[at]||{})})}});
  annoBtn=headBtn(hr,I.wand,'标注图片','标注',function(){
    if(window.tnAnnotate)window.tnAnnotate.open(win,image,function(sent){if(sent)close()});
  });
  copyBtn=headBtn(hr,I.cp,'复制图片','',function(b){
    var act=window.tnImgAct,cur=list[at];if(!act||!cur)return;
    b.disabled=true;act.copy(cur.src).then(function(){b.innerHTML=I.ok;setTimeout(function(){b.innerHTML=I.cp;b.disabled=false},900)},function(){b.disabled=false});
  });
  saveBtn=headBtn(hr,I.dn,'下载图片','',function(b){
    var act=window.tnImgAct,cur=list[at];if(!act||!cur)return;
    if(act.isApp()){b.disabled=true;act.finder(cur.src).then(function(){b.innerHTML=I.ok;setTimeout(function(){b.innerHTML=I.fd;b.disabled=false},900)},function(){b.disabled=false})}
    else act.save(cur.src);
  });
  maxBtn=headBtn(hr,I.ex,'全屏查看','',function(){setFull(!full)});maxBtn.className='lb-max';
  headEl.appendChild(hl);headEl.appendChild(hr);win.appendChild(headEl);
  if(typeof ResizeObserver==='function'){new ResizeObserver(function(){if(window.tnAnnotate&&window.tnAnnotate.fit)window.tnAnnotate.fit()}).observe(win)}
  window.addEventListener('mousemove',function(e){
    if(!winDrag)return;
    var vw=window.innerWidth||1440,vh=window.innerHeight||900;
    var nx=Math.max(8,Math.min(vw-Math.min(180,winDrag.w),e.clientX-winDrag.dx));
    var ny=Math.max(8,Math.min(vh-48,e.clientY-winDrag.dy));
    win.style.left=Math.round(nx)+'px';win.style.top=Math.round(ny)+'px';
  });
  window.addEventListener('mouseup',function(){winDrag=null});
  win.addEventListener('mousedown',function(e){if(e.target.closest&&e.target.closest('.lba-top'))startWinDrag(e)});
  image.addEventListener('load',state);
  layer.addEventListener('touchstart',function(event){
    if(window.tnAnnotate&&window.tnAnnotate.isOpen())return;
    if(event.target.closest('button,.lb-head')&&!start)return;
    clearTimeout(timer);
    if(!start){dragged=false;multi=false}
    if(event.touches.length>1){multi=true;clearTap()}
    begin(event.touches)
  },{passive:true});
  layer.addEventListener('touchmove',function(event){
    if(!start)return;
    event.preventDefault();var at=point(event.touches);
    if(Math.hypot(at.x-start.x,at.y-start.y)>8)dragged=true;
    if(event.touches.length>1)paint(at,start.scale*at.span/start.span);
    else if(start.scale>1&&dragged)paint(at,start.scale)
  },{passive:false});
  layer.addEventListener('touchend',function(event){
    if(!start)return;
    event.preventDefault();
    if(event.touches.length){begin(event.touches);return}
    var pt=point(event.changedTouches),dx=pt.x-start.x,dy=pt.y-start.y;
    if(!multi&&scale===1&&dy>80&&dy>Math.abs(dx))close();
    else if(!multi&&scale===1&&Math.abs(dx)>56&&Math.abs(dx)>Math.abs(dy)*1.3)step(dx<0?1:-1);
    else if(!multi&&!dragged&&Math.hypot(dx,dy)<=8)tap(pt);
    else clearTap();
    start=null
  },{passive:false});
  layer.addEventListener('touchcancel',function(){start=null;clearTap()});
  // 鼠标：点图放大到原尺寸，再点还原；放大后拖动或滚动挪位置，触控板双指开合缩放
  layer.addEventListener('mousedown',function(event){
    downOnLayer=event.target===layer;dragged=false;
    if(!event.button&&event.target===win&&win.getBoundingClientRect){
      var wr=win.getBoundingClientRect();
      winDown={x:event.clientX,y:event.clientY,w:wr.width,h:wr.height,r:wr.right,b:wr.bottom};
    }else{winDown=null}
    if(window.tnAnnotate&&window.tnAnnotate.isOpen())return;
    if(event.button||scale===1||event.target.closest('button,.lb-head'))return;
    if(!full&&!isMobile()&&event.target!==image)return;
    event.preventDefault();begin([event]);mouse=true;
  });
  layer.addEventListener('mousemove',function(event){if(!mouse)return;var at=point([event]);
    if(Math.hypot(at.x-start.x,at.y-start.y)>4)dragged=true;if(dragged)paint(at,start.scale)});
  window.addEventListener('mouseup',function(){if(mouse){mouse=false;start=null}});
  layer.addEventListener('wheel',function(event){if(window.tnAnnotate&&window.tnAnnotate.isOpen())return;event.preventDefault();if(mouse||!event.ctrlKey&&scale===1)return;
    begin([event]);var at=point([event]);if(event.ctrlKey)paint(at,scale*Math.exp(-event.deltaY/100));else paint({x:at.x-event.deltaX,y:at.y-event.deltaY},scale);start=null},{passive:false});
  layer.addEventListener('click',function(event){
    var wasLayer=downOnLayer,wd=winDown;downOnLayer=false;winDown=null;
    if(window.tnAnnotate&&window.tnAnnotate.isOpen()){
      if(wasLayer&&event.target===layer&&!(window.tnAnnotate.hasMarks&&window.tnAnnotate.hasMarks()))close();
      return;
    }
    if(dragged){dragged=false;return}
    if(!full&&!isMobile()&&event.target===win){
      if(!wd)return;
      var wr=win.getBoundingClientRect?win.getBoundingClientRect():null;
      if(Math.hypot(event.clientX-wd.x,event.clientY-wd.y)>4)return;
      if(wr&&(Math.abs(wr.width-wd.w)>2||Math.abs(wr.height-wd.h)>2))return;
      if(wd.r&&wd.b&&((wd.x>=wd.r-18&&wd.y>=wd.b-18)||(event.clientX>=wd.r-18&&event.clientY>=wd.b-18)))return;
      return close();
    }
    var zoom=scale>1?1:ratio();
    if(event.target!==image||scale===1&&zoom===1)return close();
    begin([event]);paint(point([event]),zoom);start=null
  });
  window.addEventListener('resize',function(){if(!layer.hidden){clampWin();reset()}});
  window.addEventListener('popstate',close);window.addEventListener('pagehide',close);  // 手机按返回：底下页面换了，图不能还盖着
  document.body.appendChild(layer)
}
// 开着时：若用户在小窗外的底层会话打字，绝不抢走按键；否则归看图/批注小窗
window.addEventListener('keydown',function(event){if(!layer||layer.hidden)return;
var ae=document.activeElement,outsideEdit=!!(ae&&(!win||!win.contains||!win.contains(ae))&&(/^(INPUT|TEXTAREA|SELECT)$/.test(ae.tagName||'')||ae.isContentEditable));
if(outsideEdit)return;
if(window.tnAnnotate&&window.tnAnnotate.isOpen()){if(window.tnAnnotate.handleKey(event))event.stopImmediatePropagation();return}
event.stopImmediatePropagation();
if(event.isComposing||event.keyCode===229||event.metaKey||event.ctrlKey||event.altKey)return;
event.preventDefault();
if(event.key==='Escape')close();
else if(event.key==='+'||event.key==='=')zoomTo(scale*1.4);
else if(event.key==='-')zoomTo(scale/1.4);
else if(event.key==='0')reset();
else step({ArrowLeft:-1,ArrowRight:1}[event.key]||0)},true);
document.addEventListener('mouseover',function(event){
  if(!event.target||!event.target.closest||!matchMedia('(hover:hover) and (pointer:fine)').matches)return;
  var a=event.target.closest('a.shot');if(!a||a.querySelector('.shot-bar'))return;
  var b=document.createElement('span');b.className='shot-bar';
  b.addEventListener('click',function(e){e.preventDefault();e.stopPropagation()});
  var act=window.tnImgAct;
  if(act&&act.canCopy()){
    var cbtn=document.createElement('button');cbtn.type='button';cbtn.innerHTML=I.cp;cbtn.title='复制图片';cbtn.setAttribute('aria-label','复制图片');
    cbtn.addEventListener('click',function(e){e.preventDefault();e.stopPropagation();cbtn.disabled=true;act.copy(a.href).then(function(){cbtn.innerHTML=I.ok;setTimeout(function(){cbtn.innerHTML=I.cp;cbtn.disabled=false},900)},function(){cbtn.disabled=false})});
    b.appendChild(cbtn);
  }
  var ebtn=document.createElement('button');ebtn.type='button';ebtn.innerHTML=I.ex;ebtn.title='放大查看';ebtn.setAttribute('aria-label','放大查看');
  ebtn.addEventListener('click',function(e){e.preventDefault();e.stopPropagation();a.click()});
  b.appendChild(ebtn);a.appendChild(b);
},true);
document.addEventListener('mousedown',function(event){
  if(!layer||layer.hidden||full||isMobile()||event.button||(window.tnAnnotate&&window.tnAnnotate.isOpen())){outDown=null;return}
  if(event.target&&event.target.closest&&event.target.closest('.lb')){outDown=null;return}
  outDown={x:event.clientX,y:event.clientY};
},true);
document.addEventListener('click',function(event){
var od=outDown;outDown=null;
if(event.defaultPrevented||event.button||event.metaKey||event.ctrlKey||!event.target.closest||event.target.closest('.lb')||event.target.closest('.shot-bar'))return;
var pick='a.shot,a[data-view],img[data-view]'+(document.documentElement.hasAttribute('data-view-all')?',img':''),hit=event.target.closest(pick);
if(!hit){
  if(od&&layer&&!layer.hidden&&!full&&!isMobile()&&!(window.tnAnnotate&&window.tnAnnotate.isOpen())&&Math.hypot(event.clientX-od.x,event.clientY-od.y)<=6)close();
  return;
}
event.preventDefault();
// 会话页（#chat）跨消息聚合整个当前会话所有未撤回图片，必须先查 #chat 避免被内层 .shots/.in 截断
var scope=hit.closest('#chat')||hit.closest('[data-view-group]')||hit.closest('.shots,.in')||hit;
var all=Array.from(scope.querySelectorAll(pick)).filter(function(x){
  if(x.tagName==='IMG'&&x.closest('a.shot,a[data-view]'))return false;
  if(x.closest&&x.closest('.rwcut'))return false;
  return true;
});
if(all.indexOf(hit)<0)all=[hit];
open(all.map(function(x){var i=x.tagName==='IMG'?x:x.querySelector('img');return {src:x.href||x.currentSrc||x.src,alt:i&&i.alt,cap:x.getAttribute&&x.getAttribute('data-cap')||''}}),all.indexOf(hit))},true);
window.tnViewer={open:open,close:close,toggleFull:function(){setFull(!full)}}})();"""

HEAD = f"<style>{CSS}{imgmenu.CSS}{annotate.CSS}</style><script>{imgmenu.JS}</script><script>{annotate.JS}</script><script>{JS}</script>"
DOC_HEAD = f"<script>document.documentElement.setAttribute('data-view-all','')</script>{HEAD}"
