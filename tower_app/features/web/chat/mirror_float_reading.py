"""Mac 会话浮窗沿用同一阅读锚点，主窗滚动不改写浮窗的位置。"""

CSS = """
html.mac-session-float body .wrap{background-image:none!important}
html.mac-session-float .head .hl .nm{display:inline}
html.mac-session-float body{margin-left:0!important;padding-bottom:0!important}
html.mac-session-float body>.bar,html.mac-session-float .tn,
html.mac-session-float .left-resize,html.mac-session-float body .wrap>.side{display:none!important}
"""

JS = r"""
(function(){
  if(typeof MutationObserver==='undefined'||!/Tower(App|Lite)\//.test(navigator.userAgent))return;
  // 新壳的浮窗关了就整页放掉，位置要存得比页面久
  const lite=/TowerLite\//.test(navigator.userAgent), store=lite?localStorage:sessionStorage;
  const root=document.documentElement;
  const floating=()=>root.classList.contains('mac-session-float');
  let active=null;
  function close(){
    if(!active)return;
    clearTimeout(active.retry);
    active.flush();
    active.events.abort();
    active=null;
  }
  function open(){
    close();
    if(!floating()||!c||!P)return;
    const key='tower-float-reading:'+P, chat=c, events=new AbortController();
    let latest=null, saving=0;
    function flush(){
      if(!latest)return;
      try{store.setItem(key,JSON.stringify(latest))}catch(e){}
    }
    const state={events,flush};
    active=state;
    let saved=null, restoring=true;
    try{saved=JSON.parse(store.getItem(key))}catch(e){}
    function record(){
      if(restoring||active!==state||chat!==c||!floating()||!chat.clientHeight)return;
      const atBottom=gap()<=1, anchor=atBottom?null:viewAnchor();
      stick=atBottom;
      latest={bottom:atBottom,top:chat.scrollTop,id:anchor?.node.dataset.id,
              offset:anchor?anchor.top-chat.getBoundingClientRect().top:0};
      if(lite&&!saving)saving=setTimeout(()=>{saving=0;flush()},300);
    }
    chat.addEventListener('scroll',record,{passive:true,signal:events.signal});
    window.addEventListener('pagehide',flush,{signal:events.signal});
    function cancelRestore(){restoring=false;record()}
    for(const name of ['wheel','pointerdown','keydown','touchstart']){
      chat.addEventListener(name,cancelRestore,{passive:true,signal:events.signal});
    }
    function apply(node){
      if(active!==state||chat!==c||!floating()||!restoring)return;
      if(saved?.bottom){stick=true;down(false)}
      else if(node)chat.scrollTop+=node.getBoundingClientRect().top-chat.getBoundingClientRect().top-saved.offset;
      else if(saved)chat.scrollTop=saved.top;
      restoring=false;
      stick=gap()<=1;
      sync();record();
    }
    // 挂载会贴底；等本次挂载及浮窗布局完成，再还原消息在视口中的偏移。
    const deadline=performance.now()+15000;
    function restorePosition(){
      if(active!==state||chat!==c||!floating()||!restoring)return;
      if(!chat.clientHeight || (saved?.id && (loading || !chat.querySelector('.b[data-id]')))){
        if(performance.now()<deadline)state.retry=setTimeout(restorePosition,150);
        else restoring=false;
        return;
      }
      if(saved?.id)loadUntil(saved.id,apply);
      else apply(null);
    }
    requestAnimationFrame(restorePosition);
  }
  let visible=floating();
  new MutationObserver(function(){
    const next=floating();if(next===visible)return;
    visible=next;if(next)open();else close();
  }).observe(root,{attributes:true,attributeFilter:['class']});
  mounts.push(open);
})();
"""
