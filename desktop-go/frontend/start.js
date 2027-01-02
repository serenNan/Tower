// 启动页：每秒探一次服务，通了就进会话页；也是设置页。
(function(){
  var $=function(id){return document.getElementById(id)},box=document.querySelector(".box");
  var timer=0,run=0,misses=0,api=null;
  function show(state,title,detail){
    box.dataset.state=state;$("title").textContent=title;$("detail").textContent=detail;
    $("form").hidden=state!=="edit";
    $("change").textContent=state==="edit"?"取消":"设置";
    $("main").textContent=state==="edit"?"保存":"立即重试";
  }
  function later(ms){clearTimeout(timer);timer=setTimeout(probe,ms)}
  function probe(){
    clearTimeout(timer);
    var mine=++run;
    api.CheckHealth().then(function(r){
      if(mine!==run)return;
      if(r.ready){show("connecting","已连上","正在打开会话");location.replace(r.url);return}
      missed(r.error,mine,r.stuck);
    },function(e){if(mine===run)missed(String(e),mine)});
  }
  // 头一次没连上先不报，服务重启一两秒是常事
  function missed(why,mine,stuck){
    if(++misses<2&&!stuck)return later(600);
    api.ServerURL().then(function(url){
      if(mine!==run)return;
      show("down","连不上 Tower",stuck?why+" 可以重试或换地址："+url:why+"（"+url+"）。每秒自动重试，恢复后会自己打开。");
    });
    if(!stuck)later(1000);
  }
  function row(url,now){
    var li=document.createElement("li"),input=document.createElement("input"),drop=document.createElement("button");
    li.className="line";input.type="text";input.value=url;input.placeholder="http://127.0.0.1:8792";input.spellcheck=false;input.autocomplete="off";
    input.setAttribute("aria-label","服务地址");
    if(now){var tag=document.createElement("em");tag.textContent="在用"}
    drop.type="button";drop.className="sub small";drop.textContent="删除";
    drop.onclick=function(){li.remove();if(!$("servers").children.length)row("")};
    li.append(input);if(tag)li.append(tag);li.append(drop);$("servers").append(li);
    return input;
  }
  function notice(state){
    $("notice").textContent={on:"已允许",off:"没允许",ask:"还没问过"}[state]||"读不到";
    $("noticego").textContent=state==="ask"?"允许通知":"打开系统设置";
  }
  function token(has){$("token").value="";$("token").placeholder=has?"已存好，要换再填":"没有就空着";$("untoken").hidden=!has}
  function edit(){
    run++;clearTimeout(timer);
    api.Prefs().then(function(p){
      show("edit","设置","改完点保存才生效");
      $("bad").textContent="";$("servers").textContent="";
      p.servers.forEach(function(url){row(url,url===p.current)});
      document.querySelectorAll(".mac").forEach(function(x){x.hidden=!p.mac});
      token(p.token);notice(p.notice);$("cache").textContent=p.cache;
      $("lock").checked=p.lock;$("lock").disabled=!p.canLock&&!p.lock;$("nolock").textContent=p.canLock?"":"这台电脑没设登录密码，用不了";
    });
  }
  function restart(){misses=0;show("connecting","正在连接 Tower","马上就好");probe()}
  function save(){
    var all=Array.from($("servers").querySelectorAll("input"),function(x){return x.value});
    api.SavePrefs(all,$("token").value.trim(),$("lock").checked).then(restart,function(e){$("bad").textContent=String(e)});
  }
  $("change").onclick=function(){box.dataset.state==="edit"?restart():edit()};
  $("main").onclick=function(){box.dataset.state==="edit"?save():api.Retry().then(restart)};
  $("form").onsubmit=function(e){e.preventDefault();save()};
  document.onkeydown=function(e){if(e.key==="Escape"&&!e.isComposing&&box.dataset.state==="edit")restart()};
  $("add").onclick=function(){row("").focus()};
  $("untoken").onclick=function(){api.ClearToken().then(function(){token(false)},function(e){$("bad").textContent=String(e)})};
  $("uncache").onclick=function(){var b=this;b.disabled=true;api.ClearCache().then(function(left){$("cache").textContent="已清除，还剩 "+left;b.disabled=false})};
  $("noticego").onclick=function(){api.NoticeSettings().then(notice)};
  addEventListener("focus",function(){if(box.dataset.state==="edit")api.Prefs().then(function(p){notice(p.notice)})});
  // 外壳带着原因进来：#edit 是菜单里点了设置，#failed 是 Windows 上从出错页退回来
  function start(){
    api=window.go&&window.go.main&&window.go.main.App;
    if(!api)return setTimeout(start,50);
    var why=location.hash;if(why)history.replaceState(null,"",location.pathname);
    if(why==="#edit")edit();
    else if(why==="#failed")api.PageFailed().then(probe);
    else probe();
  }
  start();
})();
