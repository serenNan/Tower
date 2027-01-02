"""mirror_ui_annotate.py — 全站看大图内置的 Alma 1:1 图片就地批注模块：
纯黑全屏无侧栏大画布：顶栏 5 工具 + 6 色点 + 撤销/重做/清空；画完在图形正下方原地浮出毛玻璃编号胶囊输入框；
底栏总说明 + 纯白主按钮把高清合成批注图与编号说明一键发回当前会话（只读/非会话页降级为复制或下载）。
"""

CSS = """.lb-an{position:absolute;inset:0;z-index:5;display:flex;flex-direction:column;background:rgba(0,0,0,.96);color:#fff;font-family:var(--sans,-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif);user-select:none;cursor:default}
.lb-an[hidden]{display:none}
.lba-top{display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-height:42px;padding:5px 12px;background:rgba(0,0,0,.64);border-bottom:1px solid rgba(255,255,255,.08);flex:none;cursor:grab}
.lba-top:active{cursor:grabbing}
.lb.full .lba-top{cursor:default;padding-top:calc(6px + env(safe-area-inset-top))}
.lba-grp{display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap}
.lba-btn{display:inline-flex;align-items:center;justify-content:center;gap:5px;min-width:30px;height:30px;padding:0 7px;border:0;border-radius:7px;background:transparent;color:rgba(255,255,255,.82);font:500 12.5px/1 inherit;cursor:pointer;transition:background .12s,color .12s}
.lba-btn:hover:not(:disabled){background:rgba(255,255,255,.12);color:#fff}
.lba-btn.on{background:rgba(255,255,255,.92);color:#111}
.lba-btn:disabled{opacity:.3;cursor:default}
.lba-btn svg,.lba-go svg{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round;display:block;flex:none}
.lba-sep{width:1px;height:16px;background:rgba(255,255,255,.2);margin:0 3px;flex:none}
.lba-clr{width:20px;height:20px;border-radius:999px;border:2px solid rgba(255,255,255,.3);padding:0;cursor:pointer;transition:transform .12s,border-color .12s;flex:none}
.lba-clr.on{border-color:#fff;transform:scale(1.12)}
.lba-sp{flex:1}
.lba-area{position:relative;flex:1;min-height:0;display:flex;align-items:center;justify-content:center;padding:8px;overflow:hidden}
.lba-box{position:relative;flex:none;line-height:0}
.lba-box canvas{display:block;width:100%;height:100%;border-radius:6px;touch-action:none;cursor:crosshair}
.lba-box.selmode canvas{cursor:default}
.lba-chip{position:absolute;z-index:6;display:inline-flex;align-items:center;gap:6px;height:28px;padding:0 5px 0 4px;border-radius:999px;background:rgba(10,10,12,.76);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border:1px solid #ef4444;box-shadow:0 6px 20px rgba(0,0,0,.45)}
.lba-cnum{width:20px;height:20px;border-radius:999px;font-size:11px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex:none}
.lba-chip input{width:172px;max-width:40vw;height:20px;border:0;background:transparent;color:#fff;font-size:13px;outline:none}
.lba-chip input::placeholder{color:rgba(255,255,255,.45)}
.lba-crm{width:18px;height:18px;border:0;border-radius:999px;background:transparent;color:rgba(255,255,255,.8);display:inline-flex;align-items:center;justify-content:center;opacity:0;cursor:pointer;transition:opacity .12s,background .12s;padding:0}
.lba-chip:hover .lba-crm,.lba-chip:focus-within .lba-crm{opacity:1}
.lba-crm:hover{background:rgba(255,255,255,.16);color:#fff}
.lba-crm svg{width:11px;height:11px;fill:none;stroke:currentColor;stroke-width:2.2}
.lba-hint{position:absolute;left:50%;bottom:14px;transform:translateX(-50%);padding:5px 12px;border-radius:999px;background:rgba(0,0,0,.6);backdrop-filter:blur(8px);color:rgba(255,255,255,.72);font-size:12px;white-space:nowrap;pointer-events:none}
.lba-foot{display:flex;align-items:center;gap:8px;padding:10px 14px calc(10px + env(safe-area-inset-bottom));background:rgba(0,0,0,.72);border-top:1px solid rgba(255,255,255,.07);flex:none}
.lba-note{flex:1;min-width:0;height:34px;padding:0 11px;border-radius:8px;border:1px solid rgba(255,255,255,.12);background:rgba(255,255,255,.08);color:#fff;font-size:13px;outline:none}
.lba-note:focus{border-color:rgba(255,255,255,.28)}
.lba-note::placeholder{color:rgba(255,255,255,.42)}
.lba-go{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:34px;padding:0 14px;border:0;border-radius:8px;background:#fff;color:#0a0a0b;font:600 13px/1 inherit;cursor:pointer;white-space:nowrap;transition:opacity .12s,background .12s}
.lba-go:hover:not(:disabled){background:rgba(255,255,255,.9)}
.lba-go:disabled{opacity:.42;cursor:default}
@media(max-width:600px),(pointer:coarse){.lba-top{padding-top:calc(6px + env(safe-area-inset-top));cursor:default}.lba-btn{min-width:40px;height:40px}.lba-go,.lba-note{height:40px}.lba-crm{opacity:1}.lba-max{display:none!important}}"""

JS = r"""(function(){if(window.tnAnnotate)return;
var COLORS=['#ef4444','#f59e0b','#84cc16','#06b6d4','#d946ef','#ffffff'],CAP=2200;
var IC={
  sel:'<svg viewBox="0 0 24 24"><path d="m4 4 7.07 17 2.51-7.39L21 11.07z"/></svg>',
  rect:'<svg viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="2"/></svg>',
  ell:'<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/></svg>',
  brush:'<svg viewBox="0 0 24 24"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>',
  arr:'<svg viewBox="0 0 24 24"><path d="M7 17 17 7M8 7h9v9"/></svg>',
  undo:'<svg viewBox="0 0 24 24"><path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/></svg>',
  redo:'<svg viewBox="0 0 24 24"><path d="m15 14 5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/></svg>',
  clr:'<svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg>',
  x:'<svg viewBox="0 0 24 24"><path d="M18 6 6 18M6 6l12 12"/></svg>',
  wand:'<svg viewBox="0 0 24 24"><path d="m15 4-1 1 5 5 1-1a2.83 2.83 0 0 0-4-4Z"/><path d="m13 6-8.5 8.5a2.12 2.12 0 1 0 3 3L16 9"/><path d="M5 3v4M3 5h4"/></svg>',
  cp:'<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
  dn:'<svg viewBox="0 0 24 24"><path d="M12 3v12m0 0-4-4m4 4 4-4M4 20h16"/></svg>',
  ex:'<svg viewBox="0 0 24 24"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>',
  ok:'<svg viewBox="0 0 24 24"><path d="M20 6 9 17l-5-5"/></svg>'
};
var root,area,box,cv,ctx,chips,hint,noteEl,goBtn,goTx,cpBtn,dnBtn,undoB,redoB,clrB,toolBs=[],clrBs=[];
var st=null,onExit=null;

function luma(hex){var h=hex.replace('#','');return .299*parseInt(h.slice(0,2),16)+.587*parseInt(h.slice(2,4),16)+.114*parseInt(h.slice(4,6),16)}
function bbox(pts){var x0=1,y0=1,x1=0,y1=0;for(var i=0;i<pts.length;i++){var p=pts[i];if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1]}return[x0,y0,x1,y1]}
function strokeW(w,h){return Math.max(2,Math.round(Math.min(w,h)*0.006))}
function badgeR(w,h){return Math.max(10,Math.round(Math.min(w,h)*0.022))}
function hitTest(nx,ny){
  if(!st)return 0;var pad=0.018;
  for(var i=st.regs.length-1;i>=0;i--){var bb=bbox(st.regs[i].pts);if(nx>=bb[0]-pad&&nx<=bb[2]+pad&&ny>=bb[1]-pad&&ny<=bb[3]+pad)return st.regs[i].id}
  return 0;
}
function paintRegion(g,w,h,rg,num,selected){
  var pts=rg.pts;if(!pts||!pts.length)return;
  var sw=strokeW(w,h),br=badgeR(w,h),bb=bbox(pts),a=pts[0],b=pts[pts.length-1];
  if(selected){
    g.save();g.strokeStyle='rgba(255,255,255,.95)';g.lineWidth=Math.max(2,br*0.18);g.setLineDash([6,4]);
    var pd=Math.max(6,br*0.5);
    g.strokeRect(bb[0]*w-pd,bb[1]*h-pd,(bb[2]-bb[0])*w+pd*2,(bb[3]-bb[1])*h+pd*2);g.restore();
  }
  g.save();g.strokeStyle=rg.color;g.fillStyle=rg.color;g.lineWidth=sw;g.lineCap='round';g.lineJoin='round';
  g.beginPath();
  if(rg.tool==='rect'){g.strokeRect(bb[0]*w,bb[1]*h,(bb[2]-bb[0])*w,(bb[3]-bb[1])*h)}
  else if(rg.tool==='ellipse'){g.ellipse((bb[0]+bb[2])*w/2,(bb[1]+bb[3])*h/2,Math.max(2,(bb[2]-bb[0])*w/2),Math.max(2,(bb[3]-bb[1])*h/2),0,0,Math.PI*2);g.stroke()}
  else if(rg.tool==='arrow'){
    var ax=a[0]*w,ay=a[1]*h,bx=b[0]*w,by=b[1]*h,ang=Math.atan2(by-ay,bx-ax),hl=Math.max(sw*3.5,10);
    g.moveTo(ax,ay);g.lineTo(bx,by);g.stroke();
    g.beginPath();g.moveTo(bx,by);
    g.lineTo(bx-hl*Math.cos(ang-Math.PI/6),by-hl*Math.sin(ang-Math.PI/6));
    g.lineTo(bx-hl*Math.cos(ang+Math.PI/6),by-hl*Math.sin(ang+Math.PI/6));g.closePath();g.fill();
  }else{
    g.moveTo(pts[0][0]*w,pts[0][1]*h);for(var i=1;i<pts.length;i++)g.lineTo(pts[i][0]*w,pts[i][1]*h);g.stroke();
  }
  if(num>0){
    var cx=(rg.tool==='brush'||rg.tool==='arrow'?a[0]:bb[0])*w,cy=(rg.tool==='brush'||rg.tool==='arrow'?a[1]:bb[1])*h;
    cx=Math.max(br,Math.min(w-br,cx));cy=Math.max(br,Math.min(h-br,cy));
    g.beginPath();g.arc(cx,cy,br,0,Math.PI*2);g.fillStyle=rg.color;g.fill();
    g.lineWidth=Math.max(1.5,br*0.14);g.strokeStyle='rgba(0,0,0,.35)';g.stroke();
    g.fillStyle=luma(rg.color)>160?'#111':'#fff';g.font='700 '+Math.round(br*1.25)+'px -apple-system,sans-serif';
    g.textAlign='center';g.textBaseline='middle';g.fillText(String(num),cx,cy+0.5);
  }
  g.restore();
}
function fitBox(){
  if(!st||!area||!box)return;
  var aw=Math.max(120,area.clientWidth-16),ah=Math.max(120,area.clientHeight-16);
  var s=Math.min(aw/st.cw,ah/st.ch),dw=Math.max(80,Math.round(st.cw*s)),dh=Math.max(80,Math.round(st.ch*s));
  box.style.width=dw+'px';box.style.height=dh+'px';
}
function redraw(){
  if(!st||!ctx)return;
  ctx.clearRect(0,0,st.cw,st.ch);
  ctx.drawImage(st.img,0,0,st.cw,st.ch);
  for(var i=0;i<st.regs.length;i++)paintRegion(ctx,st.cw,st.ch,st.regs[i],i+1,st.regs[i].id===st.sel);
  if(st.drawing)paintRegion(ctx,st.cw,st.ch,st.drawing,0,false);
}
function canSendChat(){return typeof window.tnSendAnnotated==='function'&&(!window.tnSendAnnotated.can||window.tnSendAnnotated.can())}
function canCopyBlob(){return !!(typeof navigator!=='undefined'&&navigator.clipboard&&navigator.clipboard.write&&typeof ClipboardItem!=='undefined')}
function flashHint(msg){if(!hint)return;hint.textContent=msg;hint.hidden=false;clearTimeout(hint._tm);hint._tm=setTimeout(function(){if(st){hint.textContent='在图上画框或箭头标出位置，写一句要怎么改';hint.hidden=!!(st.regs.length||st.drawing)}},2200)}
function updateControls(){
  if(!st)return;
  toolBs.forEach(function(b){b.classList.toggle('on',b.dataset.t===st.tool)});
  clrBs.forEach(function(b){b.classList.toggle('on',b.dataset.c===st.color)});
  box.classList.toggle('selmode',st.tool==='select');
  undoB.disabled=!st.regs.length;redoB.disabled=!st.redo.length;clrB.disabled=!st.regs.length;
  hint.hidden=!!(st.regs.length||st.drawing);
  var labeled=st.regs.filter(function(r){return (r.label||'').trim()}).length;
  var hasAny=st.regs.length>0||!!(noteEl.value||'').trim();
  goBtn.disabled=st.busy||!hasAny;
  goTx.textContent=canSendChat()?(labeled>0?'发送标注 ('+labeled+')':'发送标注'):(canCopyBlob()?'复制批注图':'下载批注图');
}
function renderChips(){
  chips.textContent='';if(!st)return;
  st.regs.forEach(function(rg,idx){
    var bb=bbox(rg.pts),x=Math.max(0,Math.min(72,bb[0]*100)),y=bb[3]*100+1.8;
    if(bb[3]>=0.84)y=Math.max(1,bb[1]*100-10);
    var el=document.createElement('div');el.className='lba-chip';el.style.left=x+'%';el.style.top=y+'%';el.style.borderColor=rg.color;
    el.addEventListener('mousedown',function(e){e.stopPropagation()});
    el.addEventListener('touchstart',function(e){e.stopPropagation()},{passive:true});
    var num=document.createElement('span');num.className='lba-cnum';num.textContent=String(idx+1);
    num.style.background=rg.color;num.style.color=luma(rg.color)>160?'#111':'#fff';
    var inp=document.createElement('input');inp.value=rg.label||'';inp.placeholder='这里要怎么改？';
    inp.addEventListener('input',function(){rg.label=inp.value;updateControls()});
    inp.addEventListener('keydown',function(e){if((e.key==='Enter'||e.key==='Escape')&&!e.metaKey&&!e.ctrlKey&&!e.isComposing){e.preventDefault();inp.blur()}});
    var rm=document.createElement('button');rm.type='button';rm.className='lba-crm';rm.innerHTML=IC.x;rm.title='删除';
    rm.addEventListener('click',function(e){e.stopPropagation();st.regs=st.regs.filter(function(r){return r.id!==rg.id});if(st.sel===rg.id)st.sel=0;sync()});
    el.appendChild(num);el.appendChild(inp);el.appendChild(rm);chips.appendChild(el);
    if(rg._focus){rg._focus=false;setTimeout(function(){inp.focus()},10)}
  });
}
function sync(){renderChips();updateControls();redraw()}
function composeText(){
  var lines=[];
  st.regs.forEach(function(r,i){var lb=(r.label||'').trim();if(lb)lines.push((i+1)+'. '+lb)});
  var head=lines.length?'图片批注：\n'+lines.join('\n'):'';
  var extra=(noteEl.value||'').trim();
  return [head,extra].filter(Boolean).join('\n\n')||'请看这张批注后的图片';
}
function exportBlob(cb){
  if(!st)return;
  var out=document.createElement('canvas');out.width=st.cw;out.height=st.ch;
  var g=out.getContext('2d');g.drawImage(st.img,0,0,st.cw,st.ch);
  for(var i=0;i<st.regs.length;i++)paintRegion(g,st.cw,st.ch,st.regs[i],i+1,false);
  try{out.toBlob(function(blob){cb(blob)},'image/png')}catch(e){cb(null)}
}
function exportBlobPromise(){
  return new Promise(function(resolve,reject){
    exportBlob(function(blob){if(blob)resolve(blob);else reject(new Error('export_failed'))});
  });
}
function tsName(){var d=new Date();return '批注-'+d.toTimeString().slice(0,8).replace(/:/g,'')+'.png'}
function doCopy(btn){
  if(!canCopyBlob()){doDownload();return}
  var isMain=btn===goBtn;
  if(btn&&!isMain){if(btn.disabled)return;btn.disabled=true}
  try{
    navigator.clipboard.write([new ClipboardItem({'image/png':exportBlobPromise()})]).then(function(){
      if(isMain){goTx.textContent='已复制';setTimeout(updateControls,900)}
      else if(btn){btn.innerHTML=IC.ok;setTimeout(function(){btn.innerHTML=IC.cp;btn.disabled=false},900)}
    },function(){
      if(btn&&!isMain)btn.disabled=false;
      flashHint('复制失败，已尝试下载或图片不支持导出');
    });
  }catch(e){
    if(btn&&!isMain)btn.disabled=false;
    doDownload();
  }
}
function doDownload(){
  exportBlob(function(blob){
    if(!blob){flashHint('此图暂不支持导出批注');return}
    var u=URL.createObjectURL(blob),a=document.createElement('a');
    a.href=u;a.download=tsName();document.body.appendChild(a);a.click();a.remove();setTimeout(function(){URL.revokeObjectURL(u)},1000);
  });
}
function doApply(){
  if(!st||st.busy||goBtn.disabled)return;
  if(!canSendChat()){if(canCopyBlob())doCopy(goBtn);else doDownload();return}
  st.busy=true;updateControls();
  exportBlob(function(blob){
    st.busy=false;
    if(!blob){updateControls();flashHint('此图暂不支持导出批注');return}
    var file=new File([blob],tsName(),{type:'image/png'});
    window.tnSendAnnotated(file,composeText());
    close(true);
  });
}
function ptOf(e){
  var r=cv.getBoundingClientRect(),p=e.touches?e.touches[0]:e;
  return[Math.max(0,Math.min(1,(p.clientX-r.left)/Math.max(1,r.width))),Math.max(0,Math.min(1,(p.clientY-r.top)/Math.max(1,r.height)))];
}
function onDown(e){
  if(!st||e.target!==cv)return;e.preventDefault();
  var p=ptOf(e);
  if(st.tool==='select'){
    st.sel=hitTest(p[0],p[1]);st.moving=!!st.sel;st.last=p;redraw();return;
  }
  st.sel=0;st.drawing={id:++st.seq,tool:st.tool,color:st.color,pts:[p,p],label:'',_focus:true};
  hint.hidden=true;redraw();
}
function onMove(e){
  if(!st)return;
  if(st.moving&&st.sel){
    e.preventDefault();var p=ptOf(e),dx=p[0]-st.last[0],dy=p[1]-st.last[1];st.last=p;
    st.regs.forEach(function(r){if(r.id===st.sel)r.pts=r.pts.map(function(q){return[Math.max(0,Math.min(1,q[0]+dx)),Math.max(0,Math.min(1,q[1]+dy))]})});
    renderChips();redraw();return;
  }
  if(!st.drawing)return;e.preventDefault();var q=ptOf(e);
  if(st.drawing.tool==='brush')st.drawing.pts.push(q);else st.drawing.pts[1]=q;
  redraw();
}
function onUp(){
  if(!st)return;
  if(st.moving){st.moving=false;return}
  if(!st.drawing)return;
  var bb=bbox(st.drawing.pts);
  if(Math.hypot((bb[2]-bb[0])*st.cw,(bb[3]-bb[1])*st.ch)>10){st.regs.push(st.drawing);st.redo=[]}
  st.drawing=null;sync();
}
function build(parent){
  root=document.createElement('div');root.className='lb-an';root.hidden=true;
  root.addEventListener('click',function(e){e.stopPropagation()});
  var top=document.createElement('div');top.className='lba-top';
  var g1=document.createElement('span');g1.className='lba-grp';
  [['select','选择',IC.sel],['rect','方框',IC.rect],['ellipse','圆圈',IC.ell],['brush','画笔',IC.brush],['arrow','箭头',IC.arr]].forEach(function(x){
    var b=document.createElement('button');b.type='button';b.className='lba-btn';b.dataset.t=x[0];b.title=x[1];b.setAttribute('aria-label',x[1]);b.innerHTML=x[2];
    b.onclick=function(){if(!st)return;st.tool=x[0];if(x[0]!=='select')st.sel=0;updateControls();redraw()};
    toolBs.push(b);g1.appendChild(b);
  });
  var s1=document.createElement('span');s1.className='lba-sep';
  var g2=document.createElement('span');g2.className='lba-grp';
  COLORS.forEach(function(col){
    var b=document.createElement('button');b.type='button';b.className='lba-clr';b.dataset.c=col;b.style.background=col;b.setAttribute('aria-label','颜色');
    b.onclick=function(){if(!st)return;st.color=col;if(st.sel)st.regs.forEach(function(r){if(r.id===st.sel)r.color=col});sync()};
    clrBs.push(b);g2.appendChild(b);
  });
  var s2=document.createElement('span');s2.className='lba-sep';
  var g3=document.createElement('span');g3.className='lba-grp';
  function mk(ico,lb,fn){var b=document.createElement('button');b.type='button';b.className='lba-btn';b.innerHTML=ico;b.title=lb;b.setAttribute('aria-label',lb);b.onclick=fn;g3.appendChild(b);return b}
  undoB=mk(IC.undo,'撤销',function(){if(st&&st.regs.length){st.redo.push(st.regs.pop());st.sel=0;sync()}});
  redoB=mk(IC.redo,'重做',function(){if(st&&st.redo.length){st.regs.push(st.redo.pop());sync()}});
  clrB=mk(IC.clr,'清空',function(){if(st&&st.regs.length){st.regs=[];st.redo=[];st.sel=0;sync()}});
  var sp=document.createElement('span');sp.className='lba-sp';
  var mx=document.createElement('button');mx.type='button';mx.className='lba-btn lba-max';mx.innerHTML=IC.ex;mx.title='全屏 / 还原小窗';mx.setAttribute('aria-label','全屏或还原小窗');
  mx.onclick=function(){if(window.tnViewer&&window.tnViewer.toggleFull)window.tnViewer.toggleFull()};
  var ex=document.createElement('button');ex.type='button';ex.className='lba-btn';ex.innerHTML=IC.x+'<span>退出</span>';ex.onclick=function(){close(false)};
  [g1,s1,g2,s2,g3,sp,mx,ex].forEach(function(n){top.appendChild(n)});

  area=document.createElement('div');area.className='lba-area';
  box=document.createElement('div');box.className='lba-box';
  cv=document.createElement('canvas');ctx=cv.getContext('2d');
  chips=document.createElement('div');
  hint=document.createElement('div');hint.className='lba-hint';hint.textContent='在图上画框或箭头标出位置，写一句要怎么改';
  box.appendChild(cv);box.appendChild(chips);area.appendChild(box);area.appendChild(hint);

  var foot=document.createElement('div');foot.className='lba-foot';
  noteEl=document.createElement('input');noteEl.className='lba-note';noteEl.placeholder='补充整体说明（可选）…';
  noteEl.addEventListener('input',updateControls);
  noteEl.addEventListener('keydown',function(e){if(e.key==='Enter'&&(e.metaKey||e.ctrlKey)&&!e.isComposing){e.preventDefault();doApply()}});
  cpBtn=document.createElement('button');cpBtn.type='button';cpBtn.className='lba-btn';cpBtn.innerHTML=IC.cp;cpBtn.title='复制批注图';cpBtn.onclick=function(){doCopy(cpBtn)};
  dnBtn=document.createElement('button');dnBtn.type='button';dnBtn.className='lba-btn';dnBtn.innerHTML=IC.dn;dnBtn.title='下载批注图';dnBtn.onclick=doDownload;
  goBtn=document.createElement('button');goBtn.type='button';goBtn.className='lba-go';
  goBtn.innerHTML=IC.wand;goTx=document.createElement('span');goBtn.appendChild(goTx);goBtn.onclick=doApply;
  [noteEl,cpBtn,dnBtn,goBtn].forEach(function(n){foot.appendChild(n)});

  root.appendChild(top);root.appendChild(area);root.appendChild(foot);parent.appendChild(root);
  cv.addEventListener('mousedown',onDown);window.addEventListener('mousemove',onMove);window.addEventListener('mouseup',onUp);
  cv.addEventListener('touchstart',onDown,{passive:false});window.addEventListener('touchmove',onMove,{passive:false});window.addEventListener('touchend',onUp);
  window.addEventListener('resize',fitBox);
}
function open(parent,imgEl,exitCb){
  if(!imgEl||!imgEl.naturalWidth)return false;
  if(!root)build(parent);
  onExit=exitCb||null;
  var nw=imgEl.naturalWidth,nh=imgEl.naturalHeight,sc=Math.min(1,CAP/Math.max(nw,nh,1));
  var cw=Math.max(1,Math.round(nw*sc)),ch=Math.max(1,Math.round(nh*sc));
  cv.width=cw;cv.height=ch;noteEl.value='';
  st={img:imgEl,cw:cw,ch:ch,tool:'rect',color:COLORS[0],regs:[],redo:[],drawing:null,sel:0,moving:false,last:[0,0],seq:0,busy:false};
  root.hidden=false;fitBox();sync();return true;
}
function close(sent){
  if(!root||root.hidden)return;
  root.hidden=true;st=null;chips.textContent='';
  if(onExit){var cb=onExit;onExit=null;cb(!!sent)}
}
function handleKey(e){
  if(!root||root.hidden||!st)return false;
  if(e.isComposing||e.keyCode===229)return false;
  var ae=document.activeElement,typing=!!(ae&&/^(INPUT|TEXTAREA)$/.test(ae.tagName||''));
  if(e.key==='Escape'){e.preventDefault();if(typing){ae.blur();return true}if(st.sel){st.sel=0;redraw();return true}close(false);return true}
  if(typing){
    if(e.key==='Enter'){
      if(ae===noteEl&&(e.metaKey||e.ctrlKey)){e.preventDefault();doApply();return true}
      if(ae!==noteEl&&!e.metaKey&&!e.ctrlKey&&!e.altKey&&!e.shiftKey){e.preventDefault();ae.blur();return true}
    }
    return false;
  }
  if((e.key==='Backspace'||e.key==='Delete')&&st.sel){e.preventDefault();st.regs=st.regs.filter(function(r){return r.id!==st.sel});st.sel=0;sync();return true}
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='z'){e.preventDefault();if(e.shiftKey){if(st.redo.length){st.regs.push(st.redo.pop());sync()}}else{if(st.regs.length){st.redo.push(st.regs.pop());st.sel=0;sync()}}return true}
  return true;
}
window.tnAnnotate={open:open,close:close,isOpen:function(){return !!(root&&!root.hidden)},handleKey:handleKey,fit:fitBox,hasMarks:function(){return !!(st&&(st.regs.length||(noteEl&&(noteEl.value||'').trim())))}};
})();"""
