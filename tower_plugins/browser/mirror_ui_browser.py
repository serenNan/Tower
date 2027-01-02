"""Tower.app 与 Tower Lite 会话页浏览器入口；网页只发桥接消息，不创建 iframe 或请求 /open。"""

CSS = ".browserbtn svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}"

# 原生 Mac 仅在右侧浏览器打开时设置根类。覆盖窄视口抽屉，不改变会话保存的折叠状态。
CSS += """
.mac-browser-open body :is(.wrap,.tn){--left-size:clamp(100px,var(--browser-side-width,220px),min(320px,35vw))}
.mac-browser-open.browser-side-folded body .wrap{background-image:none!important}
.mac-browser-open body .wrap>.side{display:block!important;position:static;inset:auto;flex:none;
width:var(--left-size);box-sizing:border-box;
container:browser-side / inline-size;visibility:visible;transform:none;transition:none;max-height:none;border-radius:0;box-shadow:none;
padding:8px 7px 20px;z-index:auto}
.browser-side-grip{display:none}
.mac-browser-open .wrap>.browser-side-grip{display:block;width:7px;flex:none;cursor:col-resize;
touch-action:none;background:var(--line);border-inline:2px solid var(--side);box-sizing:border-box}
.mac-browser-open .wrap>.browser-side-grip:hover{background:var(--faint)}
.mac-browser-open body .side::before,.mac-browser-open .scrim,.mac-browser-open .sw,
.mac-browser-open #matbtn,.mac-browser-open #artbtn,.mac-browser-open .mat,
.mac-browser-open #fdl,.mac-browser-open #fdr,.mac-browser-open #rail,.mac-browser-open .main>.rrz{display:none!important}
.mac-browser-open body .main.railon{padding-right:0}
.mac-browser-open body .main.railon .sht{right:0}
.mac-browser-open body .main.railon .latest{left:50%}
.browser-session-button{display:none}
.mac-browser-open.browser-side-folded body .wrap>.side,
.mac-browser-open.browser-side-folded .wrap>.browser-side-grip{display:none!important}
@media(max-width:600px){
.mac-browser-open body .wrap>.side,.mac-browser-open .wrap>.browser-side-grip{display:none!important}
.mac-browser-open .head>.browser-session-button{display:inline-flex}
}
.mac-browser-open.browser-side-folded .head>.browser-session-button{display:inline-flex}
.mac-browser-open .head .hl .nm{display:inline}
.mac-browser-open:not(.mac-session-float) .head{flex-wrap:wrap}
.mac-browser-open:not(.mac-session-float) .head .hl{flex-basis:8em}
.mac-browser-open:not(.mac-session-float) .head .acts{max-width:100%;flex-wrap:wrap;margin-left:auto}
.mac-session-float body .wrap>.browser-side-grip,
.mac-session-float body .head>.browser-session-button,.mac-session-float .browser-session-menu{display:none!important}
.browser-session-menu{max-height:min(65vh,440px);max-width:90vw;overflow:auto}
.browser-session-menu:not(:popover-open){display:none}
.browser-session-menu:popover-open{margin:0;bottom:auto;right:auto}
.browser-session-button{align-self:center;justify-content:center;align-items:center;flex:none;
width:26px;height:26px;box-sizing:border-box;
margin:5px 2px;padding:0;border:1px solid currentColor;border-radius:50%;background:var(--card);color:var(--fg)}
.browser-session-button::before{content:"";width:12px;height:1px;background:currentColor;box-shadow:0 -4px currentColor,0 4px currentColor}
@container browser-side (max-width:230px){
  .side .hub-tabs{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,64px),1fr));gap:3px}
  .side .hub-tabs button{white-space:nowrap;padding:2px;gap:2px}
  .side .pr>a:first-child{display:grid;grid-template-columns:14px minmax(0,1fr);gap:1px 3px;padding:4px 2px}
  .side .pr>a>.dot{width:14px;height:14px;margin:0}
  .side .pr>a>.tx{grid-column:2}
  .side .pr>a>small,.side .pr>a>.kc,.side .pr>a>.stk{grid-column:2;overflow:hidden;text-overflow:ellipsis}
  .side .pr>a>.hb-pill{grid-column:2;justify-self:start}
  .side .pr.sub>a:first-child{padding-left:4px}
}
@container browser-side (max-width:135px){
  .side .hub-tabs{grid-template-columns:repeat(2,minmax(0,1fr))}
  .side .hub-count{display:none}
  .side .hb-pill{display:none!important}
  .side .hub-wait{width:4px;height:4px}
  .side h3{margin-inline:2px}
}
"""

# 并进会话闭包，P 与 mounts 随 SPA 切会话更新，普通 Safari 不注册任何入口/拦截。
JS = r'''
(function(){var lite=/TowerLite\//.test(navigator.userAgent)&&window.webkit&&webkit.messageHandlers&&webkit.messageHandlers.towerBrowser;
if(!lite&&!/TowerApp\//.test(navigator.userAgent))return;
function post(m){(lite||webkit.messageHandlers.tower).postMessage(m)}
function send(op,url){
if(typeof self!=='undefined'&&typeof top!=='undefined'&&self!==top){
if(op==='open'&&url){try{return !!(top.tnBrowserOpen&&top.tnBrowserOpen(url))}catch(e){}}
return false}
if(!P)return false;try{
var m={type:'browser',op:op,pane:P};if(url)m.url=url;
post(m);return true}catch(e){return false}}
window.tnBrowser=function(){send('toggle')};
window.tnBrowserOpen=function(url){return send('open',url)};  // 「打开方式」里 browser_in 用（mirror_ui_openrt）
mounts.push(function(){if(!P)return;var h=document.querySelector('.main .head');if(!h)return;
var a=document.querySelector('.head .acts');if(!a){a=document.createElement('div');a.className='acts';h.appendChild(a)}
if(a.querySelector('.browserbtn'))return;var b=document.createElement('button');b.type='button';b.className='pill ico browserbtn';b.title='浏览器（⌘⇧B）';
b.setAttribute('aria-label','浏览器');b.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/></svg>';
b.onclick=window.tnBrowser;a.appendChild(b);browserHint()});
function browserHint(){const button=document.querySelector('.browserbtn');if(button&&window.towerKeys)button.title='浏览器（'+window.towerKeys.label('browser')+'）'}
globalThis.addEventListener?.('tower-keys',browserHint);
// 侧栏和会话正文共用一个网页；浏览器与正文之间由 AppKit 的原生分隔线调宽。
mounts.push(function(){
  var side=document.querySelector('.wrap>.side');
  var header=document.querySelector('.main .head');
  if(!side||!header)return;
  var existing=side.parentElement.querySelector('.browser-side-grip');
  if(existing){header.prepend(existing.sessionButton);return}
  var grip=document.createElement('div'),root=document.documentElement,key='tower-browser-side-width';
  grip.className='browser-side-grip';
  grip.setAttribute('role','separator');
  grip.setAttribute('aria-orientation','vertical');
  grip.setAttribute('aria-label','调整会话列表宽度');
  grip.title='拖动调宽，拖到最左收起，双击恢复';
  var button=document.createElement('button');
  button.type='button';button.className='browser-session-button';button.title='切换会话';
  button.setAttribute('aria-label','切换会话');
  var menu=document.createElement('div');
  menu.className='browser-session-menu';menu.popover='auto';menu.id='browser-session-menu';
  button.setAttribute('popovertarget',menu.id);
  button.setAttribute('aria-haspopup','dialog');
  menu.setAttribute('aria-label','切换会话');
  menu.addEventListener('beforetoggle',function(e){
    var opening=e.newState==='open';
    menu.classList.toggle('lt-menu',opening);
    if(!opening){menu.removeAttribute('role');return}
    menu.setAttribute('role','dialog');
    menu.replaceChildren();
    var rows=[];
    side.querySelectorAll('#sidelist a[data-pid]').forEach(function(link){
      var id=link.dataset.pid;if(!id)return;
      var nm=String(link.querySelector('.nm')?.textContent||id).trim();
      rows.push({id:id,sub:0,name:nm});
    });
    side.querySelectorAll('#sidelist .subw[data-sub]').forEach(function(w){
      var id=w.dataset.sub;if(!id||side.querySelector('#sidelist a[data-pid="'+id+'"]'))return;
      rows.push({id:id,sub:1,name:String(w.getAttribute('data-sub-name')||id).trim()});
    });
    var cnt={};rows.forEach(function(r){cnt[r.name]=(cnt[r.name]||0)+1});
    rows.forEach(function(r){
      var label=cnt[r.name]>1?r.name+' · '+String(r.id).split(':').pop():r.name;
      var item=document.createElement('button');item.type='button';item.textContent=label;
      item.setAttribute('aria-pressed',String(r.id===P));
      if(r.sub){
        item.dataset.sub=r.id;
        item.onclick=function(){
          menu.hidePopover();
          var current=Array.from(side.querySelectorAll('#sidelist .subw[data-sub]')).find(x=>x.dataset.sub===r.id);
          if(current&&r.id!==P)current.click();
        };
      }else{
        item.onclick=function(){
          menu.hidePopover();
          var current=Array.from(side.querySelectorAll('a[data-pid]')).find(a=>a.dataset.pid===r.id);
          if(current&&r.id!==P)current.click();
        };
      }
      menu.appendChild(item);
    });
    if(!matchMedia('(max-width:600px)').matches){
      var restore=document.createElement('button');restore.type='button';restore.textContent='展开侧栏';
      restore.onclick=function(){menu.hidePopover();root.classList.remove('browser-side-folded')};
      menu.appendChild(restore);
    }
    var anchor=button.getBoundingClientRect();
    menu.style.left=Math.max(4,Math.min(anchor.left,innerWidth*.1))+'px';
    menu.style.top=Math.min(anchor.bottom+3,innerHeight*.32)+'px';
  });
  header.prepend(button);grip.sessionButton=button;
  side.after(grip);document.body.appendChild(menu);
  function width(value){root.style.setProperty('--browser-side-width',Math.max(100,Math.min(320,value))+'px')}
  try{var saved=Number(localStorage.getItem(key));if(saved>0)width(saved)}catch(e){}
  var offset=0,initialWidth=0;
  grip.onpointerdown=function(e){
    if(e.button!==0||!e.isPrimary)return;
    e.preventDefault();initialWidth=side.getBoundingClientRect().width;offset=e.clientX-initialWidth;grip.setPointerCapture(e.pointerId);
  };
  grip.onpointermove=function(e){
    if(grip.hasPointerCapture(e.pointerId))width(Math.min(innerWidth*.35,e.clientX-offset));
  };
  grip.onpointerup=function(e){
    if(!grip.hasPointerCapture(e.pointerId))return;
    grip.releasePointerCapture(e.pointerId);
    if(e.clientX-offset<75){
      width(initialWidth);root.classList.add('browser-side-folded');button.focus();return;
    }
    try{localStorage.setItem(key,String(side.getBoundingClientRect().width))}catch(err){}
  };
  grip.ondblclick=function(){
    root.style.removeProperty('--browser-side-width');
    try{localStorage.removeItem(key)}catch(e){}
  };
});
// 活会话列表交给原生清理已消失会话的标签分组。列表由服务端给（含折叠的嵌套子会话，侧栏 DOM 不全）：
// 首屏在 #sidelist[data-panes]，轮询成功时在 d.panes；缺失/非数组（旧服务端、拉取失败）不发，
// 空列表视为可疑不发，内容不变不重发。
var lastPanes="";
function reportPanes(ids){if(!Array.isArray(ids))return;var seen={},out=[];
ids.forEach(function(p){if(typeof p==="string"&&p&&!seen[p]){seen[p]=1;out.push(p)}});
if(!out.length)return;out.sort();var k=JSON.stringify(out);if(k===lastPanes)return;
try{post({type:'browser',op:'panes',panes:out});lastPanes=k}catch(e){}}
function sidePanes(set){var l=document.getElementById&&document.getElementById("sidelist");if(!l)return null;
if(set){try{l.setAttribute("data-panes",JSON.stringify(set))}catch(e){}return set}
try{return JSON.parse(l.getAttribute("data-panes")||"null")}catch(e){return null}}
mounts.push(function(){reportPanes(sidePanes())});
hooks.push(function(d){if(d&&Array.isArray(d.panes)){sidePanes(d.panes);reportPanes(d.panes)}});
document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('.chat .in a[href]');if(!a)return;
try{var u=new URL(a.href,location.href);if(!/^https?:$/.test(u.protocol)||u.origin===location.origin)return;
if(window.tnOpen&&window.tnOpen.rule('url').how==='browser_out')return;  // 配置成外部浏览器：交给 mirror_ui_openrt 的拦截
if(send('open',u.href)){e.preventDefault();e.stopImmediatePropagation()}}catch(x){}},true)
})();
'''
