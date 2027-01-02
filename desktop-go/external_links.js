// Windows 用：WebView2 默认把新窗口开成自己的小窗，主窗口关了还留着；这里改交给系统浏览器。
(function(){
  var post=window.chrome&&chrome.webview;
  if(!post||window.__towerLinks||location.host==="wails.localhost")return;
  window.__towerLinks=true;
  function outside(href){
    var u;try{u=new URL(href,location.href)}catch(e){return false}
    if(!/^(https?|mailto):$/.test(u.protocol))return false;
    // Wails 见到这些符号会直接拒开，先转码；地址含义不变
    post.postMessage("BO:"+u.href.replace(/[;|`$\\<>*{}\[\]()~!]/g,function(c){return "%"+c.charCodeAt(0).toString(16).toUpperCase()}));
    return true;
  }
  var open=window.open;
  window.open=function(url){return url&&outside(url)?null:open.apply(window,arguments)};
  document.addEventListener("click",function(e){
    var a=e.target.closest&&e.target.closest("a[href]");
    if(!a||e.defaultPrevented||a.hasAttribute("download"))return;
    var away=a.origin!==location.origin&&/^(https?|mailto):$/.test(a.protocol);
    if((away||a.target==="_blank")&&outside(a.href))e.preventDefault();
  });
})();
