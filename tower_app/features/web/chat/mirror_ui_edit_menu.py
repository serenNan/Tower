"""自己已发送消息的操作入口：右键/铅笔/长按统一菜单（引用、编辑重发、编辑回退）。"""
from tower_app.features.web.core import mirror_ui_lineicon as lineicon

EDIT_MENU_CSS = """.chat .me .wm:has(.tn-edp){position:relative;padding-right:29px;min-height:18px}
.tn-edp{position:absolute;right:-5px;top:-6px;width:32px;height:30px;display:grid;place-items:center;border:0;background:transparent;color:var(--acc);cursor:pointer;opacity:0}
.tn-edp:before{__PEN__}.tn-edp::after{content:"";position:absolute;inset:-5px -4px}.me:hover .tn-edp,.me:focus-within .tn-edp{opacity:1}
@media(hover:none),(pointer:coarse),(max-width:600px){.tn-edp{opacity:1}}
/* 手机：正文下面只占一行，左边时间，右边是书签（插件的 .bm-foot）和铅笔 */
@media(max-width:600px){html:not(.mac-browser-open):not(#_s):not(#_t):not(#_u):not(#_v) body .chat>.b.me:not(.rwcut):not(.pend){display:grid!important;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:0 8px;&:has(>.bm-foot){padding-bottom:0!important}
&>*{grid-column:1/-1;order:1!important}&>.in{order:0!important}&>.more{justify-self:start}
&>.wm{position:static;grid-column:1;order:3!important;display:flex;align-items:center;min-height:40px;padding:0!important}
&>.bm-foot{grid-column:2;order:4!important}&:has(.tn-edp)>.bm-foot,&:not(:has(>.bm-foot))>.wm:has(.tn-edp){margin-right:34px!important}
& .tn-edp{left:auto;right:4px;top:auto;bottom:5px;color:var(--faint)}}
html[data-chat-style="bubble"]:not(.mac-browser-open):not(#_s):not(#_t):not(#_u):not(#_v) body .chat>.b.me:not(.rwcut):not(.pend)>:is(.in,.more){justify-self:end}}
.tn-edmenu{position:fixed;z-index:68;box-sizing:border-box;min-width:156px;display:grid;gap:2px;padding:4px;border:1px solid var(--line);border-radius:var(--r);background:var(--card);color:var(--fg);box-shadow:var(--sh);overflow:auto;max-height:90dvh;outline:0}
.tn-edmenu button{display:flex;align-items:center;gap:10px;width:100%;height:34px;padding:0 12px;font:500 13px/1 var(--sans);text-align:left;border:0;background:none;color:inherit;cursor:pointer;border-radius:var(--r-sm)}
.tn-edmenu button:hover,.tn-edmenu button:focus-visible{background:var(--sel);outline:0}
.tn-edmenu svg{flex:none;width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;opacity:.75}
@media(pointer:coarse),(max-width:600px){.tn-edmenu button{min-height:42px;height:auto;padding:9px 14px;font-size:14px}}""".replace("__PEN__", lineicon.css(lineicon.PEN, "16px"))

EDIT_MENU_JS = r"""
(function(){
var selector='.b.me[data-send-text][data-id]:not(.guest,.pend,.rwcut)',quoteSelector='.b.me[data-id]:not(.guest,.pend,.rwcut)',menu=null,observer=null,press=null,rightSel=null;
var ICONS={
  quote:'M9 14L4 9l5-5M20 20v-7a4 4 0 00-4-4H4',
  copy:'M4 20l1-4.2L16.2 4.6a1.7 1.7 0 012.4 0l.8.8a1.7 1.7 0 010 2.4L8.2 19zM14.5 6.3l3.2 3.2',
  rewind:'M3 12a9 9 0 109-9 9.75 9.75 0 00-6.74 2.74L3 8M3 3v5h5'
};
function stopPress(){if(press)clearTimeout(press.timer);press=null}
function closeMenu(){stopPress();if(menu)menu.remove();menu=null}
function canQuoteEditor(){return !!(t&&t.isConnected&&!t.disabled&&!t.readOnly&&typeof pdOpen==='function'&&typeof pdAddQuote==='function')}
function nodeIn(node,root){var el=node&&(node.nodeType===1?node:node.parentElement);return !!(el&&root&&root.contains(el))}
function selectedInRow(row){
  var body=row.querySelector('.in'),s=window.getSelection&&window.getSelection();
  if(!body||!s||s.rangeCount!==1||s.isCollapsed)return '';
  var r=s.getRangeAt(0),txt=s.toString().replace(/\r\n?/g,'\n').trim();
  if(!txt||!nodeIn(r.startContainer,body)||!nodeIn(r.endContainer,body)||!nodeIn(r.commonAncestorContainer,body))return '';
  return txt
}
function cleanText(raw){
  var txt=typeof historyEditPlain==='function'?historyEditPlain(raw):raw;
  return txt.replace(/(?:^|\n+)[ \t]*\[(?:手机发来|附) \d+ 个文件\][\s\S]*$/,'').replace(/^(?:\[Image #\d+\]\s*|\[Image: source:[^\]]*\]\s*)+/,'').replace(/^〔语音〕/,'').replace(/\r\n?/g,'\n').trim()
}
function quotePayload(row,preferSel,snapSel){
  if(!row||!c||!c.contains(row)||!row.matches(quoteSelector))return null;
  if(preferSel){
    var sel=typeof snapSel==='string'?snapSel:selectedInRow(row);
    if(sel)return {text:sel,fromSel:true}
  }
  var raw=typeof row.dataset.sendText==='string'?row.dataset.sendText:null,body=row.querySelector('.in');
  var plain=raw!==null?cleanText(raw):((body&&(body.innerText||body.textContent))||'').replace(/\r\n?/g,'\n').trim();
  var shots=row.querySelectorAll('a.shot').length,imgs=shots||row.querySelectorAll('.in img').length;
  if(!imgs&&raw){var m=raw.match(/\[Image #\d+\]|\[Image: source:[^\]]*\]/g);if(m)imgs=m.length}
  var files=row.querySelectorAll('.sf-file').length;
  var notes=[];
  if(imgs>0)notes.push(imgs+' 张图片');
  if(files>0)notes.push(files+' 个附件');
  if(plain)return {text:notes.length?plain+'\n（含 '+notes.join('、')+'）':plain,fromSel:false};
  if(imgs>0&&files>0)return {text:'（含 '+notes.join('、')+'）',fromSel:false};
  if(imgs>0)return {text:imgs>1?'（图片消息，共 '+imgs+' 张）':'（图片消息）',fromSel:false};
  if(files>0)return {text:files>1?'（附件消息，共 '+files+' 个）':'（附件消息）',fromSel:false};
  return null
}
function startQuote(row,anchor,payload){
  var p=payload||quotePayload(row,false);
  if(!p||!p.text||!canQuoteEditor())return;
  if((p.fromSel||selectedInRow(row))&&window.getSelection)try{window.getSelection().removeAllRanges()}catch(e){}
  if(typeof qtHide==='function')qtHide();
  var rect=anchor&&typeof anchor.getBoundingClientRect==='function'?anchor.getBoundingClientRect():anchor;
  if(!rect||typeof rect.left!=='number')rect=row.getBoundingClientRect();
  pdOpen({quote:p.text,value:'',anchor:{left:rect.left,top:rect.top,right:rect.right,bottom:rect.bottom},onOk:function(v){pdAddQuote(p.text,v)}})
}
function decorate(row){
  if(!row.matches(selector)||!row.dataset.sendText.trim())return;
  var label=row.querySelector('.wm');if(!label||label.querySelector('.tn-edp'))return;
  var pencil=rwEl('button','tn-edp');pencil.type='button';pencil.setAttribute('aria-label','编辑这条消息');
  pencil.title='操作这条消息';label.appendChild(pencil)
}
window.tnEditDeco=function(root){if(root&&f&&f.isConnected&&historyEditAllowed())root.querySelectorAll(selector).forEach(decorate)};  // 接旧消息时先装好铅笔再对位置，晚一步装会把眼前内容顶下去
function menuRow(icon,label,onClick){
  var b=rwEl('button','','');b.type='button';b.setAttribute('role','menuitem');
  b.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+ICONS[icon]+'"/></svg><span></span>';
  b.lastChild.textContent=label;
  b.onclick=function(){closeMenu();onClick()};
  return b
}
function showMenu(row,anchor,point,snapSel){
  closeMenu();if(!c||!c.contains(row)||!row.matches(quoteSelector))return false;
  var items=[],q=canQuoteEditor()?quotePayload(row,true,snapSel):null;
  var canEdit=historyEditAllowed()&&row.matches(selector)&&!!(row.dataset.sendText||'').trim();
  if(q)items.push(['quote','引用',function(){startQuote(row,point||anchor,q)}]);
  if(canEdit){
    items.push(['copy','编辑重发',function(){historyEditStart(row,'copy')}]);
    items.push(['rewind','编辑回退',function(){historyEditStart(row,'rewind')}])
  }
  if(!items.length)return false;
  if(typeof qtHide==='function')qtHide();
  menu=rwEl('div','tn-edmenu');menu.tabIndex=-1;menu.setAttribute('role','menu');menu.setAttribute('aria-label','消息操作');
  items.forEach(function(item){menu.appendChild(menuRow(item[0],item[1],item[2]))});
  document.body.appendChild(menu);
  if(point){
    menu.style.left=Math.max(6,Math.min(point.left,innerWidth-menu.offsetWidth-6))+'px';
    menu.style.top=Math.max(6,Math.min(point.top,innerHeight-menu.offsetHeight-6))+'px'
  }else{
    var rect=anchor.getBoundingClientRect();
    menu.style.left=Math.max(6,Math.min(innerWidth-menu.offsetWidth-6,rect.right-menu.offsetWidth))+'px';
    menu.style.top=Math.max(6,rect.bottom+menu.offsetHeight+8>innerHeight?rect.top-menu.offsetHeight-3:rect.bottom+3)+'px'
  }
  menu.firstChild.focus({preventScroll:true});
  return true
}
window.tnSelfMsgQuote=function(target,point){
  if(!c||!target||!target.closest||!canQuoteEditor())return null;
  var row=target.closest(quoteSelector);
  if(!row||!c.contains(row))return null;
  var q=quotePayload(row,false);
  if(!q)return null;
  return {label:'引用这条消息',run:function(){startQuote(row,point,q)}}
};
mounts.push(function(){
  closeMenu();if(observer)observer.disconnect();observer=null;
  if(!c)return;
  if(historyEditAllowed()){
    window.tnEditDeco(c);
    observer=new MutationObserver(function(changes){changes.forEach(function(change){change.addedNodes.forEach(function(node){
      if(node.nodeType===1){decorate(node);node.querySelectorAll(selector).forEach(decorate)}
    })})});observer.observe(c,{childList:true})
  }
  if(c._tnEditMenuBound)return;c._tnEditMenuBound=1;
  c.addEventListener('click',function(event){var pencil=event.target.closest('.tn-edp');if(!pencil)return;
    event.stopPropagation();var row=pencil.closest(selector);if(row)showMenu(row,pencil,null,'')});
  c.addEventListener('contextmenu',function(event){
    var target=event.target;
    if(!target||!target.closest||(window.matchMedia&&!matchMedia('(hover:hover) and (pointer:fine)').matches))return;
    if(target.closest('.tn-edmenu')){event.preventDefault();return}
    if(target.closest('a,button,input,textarea,select'))return;
    var row=target.closest(quoteSelector);if(!row)return;
    var snap=rightSel&&rightSel.row===row&&Date.now()-rightSel.ts<1500?rightSel.text:undefined;
    rightSel=null;
    var pt={left:event.clientX,top:event.clientY,right:event.clientX,bottom:event.clientY};
    if(showMenu(row,row,pt,snap)){event.preventDefault();event.stopPropagation()}
  });
  c.addEventListener('pointerdown',function(event){
    stopPress();if(event.pointerType!=='touch'||!event.isPrimary||event.target.closest('a,button,input,summary,pre,code'))return;
    var row=event.target.closest(quoteSelector);if(!row)return;
    press={left:event.clientX,top:event.clientY,timer:setTimeout(function(){
      if(window.getSelection().isCollapsed)showMenu(row,row.querySelector('.tn-edp')||row,null,'')
    },500)}
  });
  c.addEventListener('pointermove',function(event){if(press&&Math.hypot(event.clientX-press.left,event.clientY-press.top)>8)stopPress()})
});
document.addEventListener('pointerdown',function(event){
  if(menu&&!event.target.closest('.tn-edmenu'))closeMenu();
  if(event.button===2||(event.button===0&&event.ctrlKey)){
    var hit=c&&event.target&&event.target.closest?event.target.closest(quoteSelector):null;
    rightSel=hit?{row:hit,text:selectedInRow(hit),ts:Date.now()}:null
  }else{rightSel=null}
},true);
document.addEventListener('pointerup',stopPress,true);document.addEventListener('pointercancel',stopPress,true);
document.addEventListener('keydown',function(event){
  if(!menu||event.metaKey||event.ctrlKey||event.altKey)return;
  var list=[].slice.call(menu.children),idx=list.indexOf(document.activeElement),dir={ArrowDown:1,ArrowUp:-1}[event.key];
  if(event.key==='Escape')closeMenu();
  else if(dir&&list.length)list[idx<0?(dir>0?0:list.length-1):(idx+dir+list.length)%list.length].focus();
  else if((event.key==='Enter'||event.key===' ')&&idx>=0)list[idx].click();
  else return;
  event.preventDefault();event.stopImmediatePropagation()
},true);
document.addEventListener('wheel',function(){if(menu)closeMenu()},{capture:true,passive:true});
document.addEventListener('touchmove',function(){if(menu)closeMenu()},{capture:true,passive:true});
window.addEventListener('blur',closeMenu);
window.addEventListener('resize',closeMenu)
})();
"""
