"""chat_ui.py — 分享会话左侧「管理员 ↔ 访客」私聊抽屉（全主题自适应，0 硬编码色，不碰 Agent / 不耗额度）。
同一份代码同时服务访客页（window.__shareInit 存在）与管理员会话页（仅在当前会话有活跃分享时露出入口）。"""

CHAT_CSS = """
.shchat{flex:none;width:296px;display:flex;flex-direction:column;background:var(--side);border-right:1px solid var(--line);min-height:0;overflow:hidden}
.shchat[hidden]{display:none!important}
.shc-h{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid var(--line);min-height:46px}
.shc-t{font-size:13.5px;font-weight:600;color:var(--fg);flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.shc-x{border:0;background:transparent;color:var(--mute);cursor:pointer;font-size:15px;line-height:1;padding:4px 6px;border-radius:6px}
.shc-x:hover{background:var(--sunk);color:var(--fg)}
.shc-sel{padding:6px 10px;border-bottom:1px solid var(--line);background:var(--bg)}
.shc-sel[hidden]{display:none}
.shc-sel select{width:100%;font:12.5px var(--sans);background:var(--sunk);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:5px 8px;outline:none}
.shc-list{flex:1;min-height:0;overflow-y:auto;padding:12px 10px;display:flex;flex-direction:column;gap:8px}
.shc-empty{margin:auto;text-align:center;font-size:12.5px;color:var(--mute);padding:20px 12px;line-height:1.6}
.shc-m{max-width:86%;display:flex;flex-direction:column;gap:2px}
.shc-m.mine{align-self:flex-end}
.shc-m.other{align-self:flex-start}
.shc-meta{font-size:11px;color:var(--mute);padding:0 4px}
.shc-m.mine .shc-meta{text-align:right}
.shc-b{padding:7px 10px;border-radius:12px;font-size:13.5px;line-height:1.5;white-space:pre-wrap;word-break:break-word;border:1px solid var(--line)}
.shc-m.mine .shc-b{background:color-mix(in srgb,var(--acc) 10%,var(--sunk));border-color:color-mix(in srgb,var(--acc) 26%,var(--line));border-bottom-right-radius:4px}
.shc-m.other .shc-b{background:color-mix(in srgb,var(--done) 10%,var(--sunk));border-color:color-mix(in srgb,var(--done) 26%,var(--line));border-bottom-left-radius:4px}
.shc-img{display:block;max-width:100%;max-height:220px;border-radius:8px;cursor:pointer;object-fit:contain}
.shc-b .shc-img+span{display:block;margin-top:4px}
.shc-f{margin:8px 10px calc(10px + env(safe-area-inset-bottom));padding:8px 10px 6px;border:1px solid var(--line);border-radius:14px;background:var(--sunk);display:flex;flex-direction:column;gap:6px}
.shc-f:focus-within{border-color:color-mix(in srgb,var(--acc) 55%,var(--line))}
.shc-pre{display:flex;align-items:center;gap:8px;margin:0 10px;padding:6px 10px;border:1px solid var(--line);border-radius:10px;background:var(--sunk);font-size:12px;color:var(--mute)}
.shc-pre[hidden]{display:none}
.shc-pth{width:38px;height:38px;border-radius:6px;object-fit:cover;border:1px solid var(--line);flex:none}
.shc-pn{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.shc-px{border:0;background:transparent;color:var(--mute);cursor:pointer;font-size:14px;padding:2px 6px;border-radius:6px}
.shc-px:hover{background:var(--bg);color:var(--fg)}
.shc-f textarea{width:100%;min-width:0;resize:none;max-height:110px;padding:2px 2px 0;border:0;background:transparent;color:var(--fg);font:13.5px/1.5 var(--sans);outline:none;box-shadow:none}
.shc-bar{display:flex;align-items:center;justify-content:space-between;gap:6px}
.shc-up{flex:none;border:0;background:transparent;color:var(--mute);border-radius:8px;width:28px;height:28px;padding:0;display:inline-flex;align-items:center;justify-content:center;cursor:pointer}
.shc-up:hover{color:var(--fg);background:color-mix(in srgb,var(--fg) 8%,transparent)}
.shc-up svg,.shc-go svg{width:16px;height:16px;display:block}
.shc-go{flex:none;border:0;background:var(--acc);color:var(--acc-fg,#fff);border-radius:50%;width:28px;height:28px;padding:0;display:inline-flex;align-items:center;justify-content:center;cursor:pointer}
.shc-go:disabled{opacity:.38;cursor:default}
.shc-err{font-size:12px;color:var(--old);padding:4px 10px 0}
.shc-err:empty{display:none}
.shc-btn{position:relative;display:inline-flex;align-items:center;gap:5px}
.shc-btn[hidden]{display:none!important}
.shc-btn.pill:not(.ico) svg{width:15px;height:15px;flex:none}
.shc-dot{position:absolute;top:2px;right:2px;width:7px;height:7px;border-radius:50%;background:var(--acc)}
.shc-dot[hidden]{display:none}
.shc-mask,.shc-fold{display:none}
@media(max-width:899px){
.shchat{position:fixed;left:0;top:0;bottom:0;padding-top:env(safe-area-inset-top,0px);z-index:210;width:min(86vw,320px);box-shadow:6px 0 28px rgba(0,0,0,.28)}
.shchat:not([hidden]) + .shc-mask{display:block;position:fixed;inset:0;z-index:209;background:rgba(0,0,0,.3);touch-action:none}
.shc-h{padding:2px 6px 2px 12px}
.shc-x{width:44px;height:44px;font-size:18px}
.shc-fold{display:block;min-width:60px;min-height:44px;border:0;border-radius:10px;background:var(--bg);color:var(--fg);font:14px var(--sans)}
.shc-f textarea{font-size:16px}
}
"""

CHAT_JS = r"""
(function(){
var isGuest=!!window.__shareInit;
var BASE=isGuest?location.pathname.replace(/\/+$/,'').replace(/\/(?:s|i)\/.*$/,''):'';
var ICON='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>';
var panel=null,listEl=null,selWrap=null,selEl=null,errEl=null,boxEl=null,sendBtn=null,btn=null,dot=null,preEl=null,preImg=null,preName=null;
var open=isGuest&&!!(window.matchMedia&&matchMedia('(min-width:900px)').matches),WK='tower-shchat-open',want=isGuest?open:(function(){try{return localStorage.getItem(WK)==='1'}catch(e){return false}})(),curPane='',curShare='',lastId=0,seenId=0,ids={},busy=false,timer=0,shares=[],pendingImg=null,pendingUrl='';
function curP(){if(typeof P==='string'&&P)return P;var b=document.querySelector('[data-share-pane]');return b?b.getAttribute('data-share-pane')||'':''}
function tok(){var f=document.getElementById('say');return f?(f.getAttribute('data-tok')||''):''}
function fmt(ts){if(!ts)return '';var d=new Date(ts*1000),z=function(n){return n<10?'0'+n:''+n};return z(d.getHours())+':'+z(d.getMinutes())}
function ensureBtn(){
  var host=document.querySelector('.head .acts');if(!host)return null;
  btn=document.getElementById('shchat-btn');
  if(!btn){
    btn=document.createElement('button');btn.type='button';btn.id='shchat-btn';
    btn.className=isGuest?'pill shc-btn':'pill ico shc-btn';
    btn.title=isGuest?'与管理员私聊（不发给 AI）':'访客私聊（不发给 AI）';
    btn.setAttribute('aria-label',btn.title);
    btn.innerHTML=ICON+(isGuest?'<span>私聊</span>':'')+'<i class="shc-dot" id="shchat-dot" hidden></i>';
    btn.addEventListener('click',function(){toggle(!open)});
    if(!isGuest)btn.hidden=true;
    var anchor=host.querySelector('.sharebtn');
    if(anchor)host.insertBefore(btn,anchor);else host.insertBefore(btn,host.firstChild);
  }
  dot=document.getElementById('shchat-dot');
  return btn;
}
function ensurePanel(){
  if(panel&&panel.isConnected)return panel;
  var side=document.querySelector('.wrap > .side')||document.querySelector('.wrap');if(!side)return null;
  panel=document.createElement('aside');panel.id='shchat';panel.className='shchat';panel.hidden=!open;
  panel.setAttribute('aria-label',isGuest?'与管理员私聊':'与访客私聊');
  panel.innerHTML='<div class="shc-h"><span class="shc-t">'+(isGuest?'与管理员私聊':'访客私聊')+'</span><button type="button" class="shc-x" title="收起">✕</button></div>'
    +'<div class="shc-sel" hidden><select aria-label="选择分享会话"></select></div>'
    +'<div class="shc-list"></div><div class="shc-err" role="alert"></div>'
    +'<div class="shc-pre" hidden><img class="shc-pth" alt="待发图片"><span class="shc-pn"></span><button type="button" class="shc-px" title="移除图片">✕</button></div>'
    +'<form class="shc-f"><textarea rows="1" maxlength="2000" placeholder="发私聊（可粘贴图片）…"></textarea><div class="shc-bar"><button type="button" class="shc-up" title="选择图片（也可粘贴截图）"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg></button><input type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden>'
    +'<button type="button" class="shc-fold">收起</button><button type="submit" class="shc-go" title="发送（Enter）" aria-label="发送"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M6 11l6-6 6 6"/></svg></button></div></form>';
  if(side.classList&&side.classList.contains('side'))side.after(panel);else side.insertBefore(panel,side.firstChild);
  var mask=document.createElement('div');mask.className='shc-mask';panel.after(mask);
  function collapse(){toggle(false)}
  mask.addEventListener('click',collapse);
  panel.querySelector('.shc-x').addEventListener('click',collapse);
  panel.querySelector('.shc-fold').addEventListener('click',collapse);
  selWrap=panel.querySelector('.shc-sel');selEl=selWrap.querySelector('select');
  listEl=panel.querySelector('.shc-list');errEl=panel.querySelector('.shc-err');
  preEl=panel.querySelector('.shc-pre');preImg=panel.querySelector('.shc-pth');preName=panel.querySelector('.shc-pn');
  panel.querySelector('.shc-px').addEventListener('click',clearPending);
  boxEl=panel.querySelector('textarea');sendBtn=panel.querySelector('.shc-f button[type=submit]');
  var upBtn=panel.querySelector('.shc-up'),fileIn=panel.querySelector('input[type=file]');
  upBtn.addEventListener('click',function(){if(!busy)fileIn.click()});
  fileIn.addEventListener('change',function(){if(fileIn.files&&fileIn.files[0])stageImg(fileIn.files[0]);fileIn.value=''});
  selEl.addEventListener('change',function(){if(selEl.value&&selEl.value!==curShare){resetMsgs();curShare=selEl.value;pull()}});
  panel.querySelector('form').addEventListener('submit',onSend);
  boxEl.addEventListener('input',function(){boxEl.style.height='auto';boxEl.style.height=Math.min(boxEl.scrollHeight,96)+'px'});
  boxEl.addEventListener('keydown',function(e){if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();panel.querySelector('form').requestSubmit()}});
  boxEl.addEventListener('paste',function(e){var its=e.clipboardData&&e.clipboardData.items;if(!its)return;
    for(var i=0;i<its.length;i++){if(its[i].type&&its[i].type.indexOf('image/')===0){var f=its[i].getAsFile();if(f){e.preventDefault();stageImg(f);return}}}});
  renderEmpty();
  return panel;
}
function resetMsgs(){lastId=0;ids={};if(listEl){listEl.textContent='';renderEmpty()}}
function renderEmpty(){if(!listEl||Object.keys(ids).length)return;listEl.textContent='';var d=document.createElement('div');d.className='shc-empty';d.textContent=isGuest?'这里可直接和管理员文字沟通，不会发给 AI':'访客发来的私聊会显示在这里，不会发给 AI';listEl.appendChild(d)}
function appendMsg(m){
  if(!m||ids[m.id]||!listEl)return;
  var em=listEl.querySelector('.shc-empty');if(em)em.remove();
  ids[m.id]=true;if(m.id>lastId)lastId=m.id;
  var mine=isGuest?(m.sender==='guest'):(m.sender==='owner');
  var row=document.createElement('div');row.className='shc-m '+(mine?'mine':'other');
  var meta=document.createElement('div');meta.className='shc-meta';meta.textContent=(m.sender==='owner'?'管理员':'访客')+(m.created_at?' · '+fmt(m.created_at):'');
  var b=document.createElement('div');b.className='shc-b';
  if(m.img){
    var src=isGuest?(BASE+'/chat/img/'+encodeURIComponent(m.img)):('/api/shares/chat/img?share_id='+encodeURIComponent(m.share_id||curShare)+'&name='+encodeURIComponent(m.img));
    var im=document.createElement('img');im.className='shc-img';im.loading='lazy';im.alt='图片';im.src=src;
    im.addEventListener('click',function(){tnViewer.open([src])});
    b.appendChild(im);
  }
  if(m.text){var sp=document.createElement('span');sp.textContent=m.text;b.appendChild(sp)}
  row.append(meta,b);listEl.appendChild(row);
  listEl.scrollTop=listEl.scrollHeight;
}
function updateDot(maxId){
  if(open){seenId=Math.max(seenId,maxId||0);if(dot)dot.hidden=true}
  else if(dot){dot.hidden=!(maxId&&maxId>seenId)}
}
// auto：没有分享时临时收起 / 有分享时按主人上次的选择自动展开，不改主人的意图，也不抢焦点
function toggle(on,auto){
  open=!!on;ensurePanel();if(panel)panel.hidden=!open;
  if(!auto){want=open;if(!isGuest)try{localStorage.setItem(WK,open?'1':'0')}catch(e){}}
  if(open){seenId=Math.max(seenId,lastId);if(dot)dot.hidden=true;if(!auto){pull();if(boxEl)setTimeout(function(){boxEl.focus()},40)}}
}
function syncShares(arr,chosen){
  shares=arr||[];
  ensureBtn();
  if(!isGuest&&btn){btn.hidden=!shares.length;if(!shares.length&&open)toggle(false,true);else if(shares.length&&want&&!open)toggle(true,true)}
  if(!selWrap||!selEl)return;
  if(isGuest||shares.length<=1){selWrap.hidden=true;curShare=chosen||'';return}
  selWrap.hidden=false;
  var sig=shares.map(function(s){return s.id+':'+s.title}).join('|');
  if(selEl.dataset.sig!==sig){
    selEl.dataset.sig=sig;selEl.textContent='';
    shares.forEach(function(s){var o=document.createElement('option');o.value=s.id;o.textContent=(s.title||s.id)+' ('+(s.mode==='readonly'?'只读':s.exec_policy==='direct'?'直连':'审批')+')';selEl.appendChild(o)});
  }
  curShare=chosen||shares[0].id;selEl.value=curShare;
}
function pull(){
  ensureBtn();
  if(!isGuest){
    var p=curP();if(!p)return;
    if(p!==curPane){curPane=p;curShare='';seenId=0;resetMsgs()}
    var u='/api/shares/chat?pane='+encodeURIComponent(p)+(curShare?'&share_id='+encodeURIComponent(curShare):'')+(lastId?'&after='+lastId:'');
    fetch(u,{cache:'no-store'}).then(function(r){return r.ok?r.json():null}).then(function(d){
      if(!d||!d.ok||p!==curPane)return;
      if(d.share_id&&d.share_id!==curShare&&curShare){resetMsgs()}
      syncShares(d.shares,d.share_id);
      if(d.shares&&d.shares.length)ensurePanel();
      var had=lastId>0;(d.messages||[]).forEach(appendMsg);
      var maxAll=d.last_id||0;(d.shares||[]).forEach(function(s){if(s.last_id>maxAll)maxAll=s.last_id});
      if(!seenId&&!open&&maxAll&&!had)seenId=maxAll;
      updateDot(maxAll);
    }).catch(function(){});
    return;
  }
  ensurePanel();
  fetch(BASE+'/chat'+(lastId?'?after='+lastId:''),{cache:'no-store'}).then(function(r){return r.ok?r.json():null}).then(function(d){
    if(!d||!d.ok)return;
    var had=lastId>0;(d.messages||[]).forEach(appendMsg);
    if(!seenId&&!open&&d.last_id&&!had)seenId=d.last_id;
    updateDot(d.last_id||lastId);
  }).catch(function(){});
}
function clearPending(){
  pendingImg=null;
  if(pendingUrl){try{URL.revokeObjectURL(pendingUrl)}catch(e){}pendingUrl=''}
  if(preEl)preEl.hidden=true;
  if(preImg)preImg.removeAttribute('src');
}
function stageImg(file){
  clearPending();
  pendingImg=file;
  if(preEl&&preImg&&preName){
    try{pendingUrl=URL.createObjectURL(file);preImg.src=pendingUrl}catch(e){}
    preName.textContent=(file.name||'待发送截图')+'（按回车或点发送）';
    preEl.hidden=false;
  }
  if(errEl)errEl.textContent='';
  if(boxEl)boxEl.focus();
}
function onSend(ev){
  ev.preventDefault();if(busy||!boxEl)return;
  var text=boxEl.value.trim();
  if(pendingImg){sendImg(pendingImg,text);return}
  if(!text)return;
  if(!isGuest&&!curShare){if(errEl)errEl.textContent='当前会话没有活跃分享';return}
  busy=true;if(sendBtn)sendBtn.disabled=true;if(errEl)errEl.textContent='';
  var url=isGuest?(BASE+'/chat'):'/api/shares/chat';
  var headers={'Content-Type':'application/json'};
  if(!isGuest)headers['X-Board-Token']=tok();
  var payload=isGuest?{text:text}:{share_id:curShare,text:text};
  fetch(url,{method:'POST',headers:headers,body:JSON.stringify(payload)})
    .then(function(r){return r.json().catch(function(){return{}}).then(function(j){
      if(r.ok&&j.message){boxEl.value='';boxEl.style.height='';appendMsg(j.message);seenId=Math.max(seenId,j.message.id||0)}
      else if(errEl){errEl.textContent=j.error||'发送失败'}
    })})
    .catch(function(){if(errEl)errEl.textContent='网络错误，请重试'})
    .then(function(){busy=false;if(sendBtn)sendBtn.disabled=false});
}
function sendImg(file,text){
  if(busy||!file)return;
  if(!isGuest&&!curShare){if(errEl)errEl.textContent='当前会话没有活跃分享';return}
  busy=true;if(sendBtn)sendBtn.disabled=true;if(errEl)errEl.textContent='';
  var q=text?((isGuest?'?':'&')+'text='+encodeURIComponent(text)):'';
  var url=(isGuest?(BASE+'/chat/img'):('/api/shares/chat/img?share_id='+encodeURIComponent(curShare)))+q;
  var headers={'Content-Type':file.type||'image/png'};
  if(!isGuest)headers['X-Board-Token']=tok();
  fetch(url,{method:'POST',headers:headers,body:file})
    .then(function(r){return r.json().catch(function(){return{}}).then(function(j){
      if(r.ok&&j.message){clearPending();if(boxEl){boxEl.value='';boxEl.style.height=''}appendMsg(j.message);seenId=Math.max(seenId,j.message.id||0)}
      else if(errEl){errEl.textContent=j.error||'图片发送失败'}
    })})
    .catch(function(){if(errEl)errEl.textContent='图片上传失败，请重试'})
    .then(function(){busy=false;if(sendBtn)sendBtn.disabled=false});
}
function boot(){ensureBtn();if(isGuest)ensurePanel();pull();if(!timer)timer=setInterval(pull,3000)}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot);else boot();
if(typeof mounts!=='undefined'&&Array.isArray(mounts))mounts.push(function(){ensureBtn();pull()});
})();
"""
