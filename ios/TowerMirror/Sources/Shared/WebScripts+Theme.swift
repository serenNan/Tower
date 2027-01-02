import Foundation

/// 主题上报脚本：把镜像页当前生效的 CSS token 推给原生层。
/// 只读 documentElement 上已由 mirror_ui_* 落下的 data 属性与 computed 变量，不改页面。
/// 与 `WebScripts` 同层职责，独立文件避免主脚本继续变长。
extension WebScripts {
    static let theme = """
    (function(){
      if(window.__towerTheme&&window.__towerTheme.version===1){window.__towerTheme.sync();return}
      var KEYS=['bg','card','sunk','fg','mute','faint','line','acc','acc-soft','sel'];
      var NAMES=['--bg','--card','--sunk','--fg','--mute','--faint','--line','--acc','--acc-soft','--sel'];
      var last='',observer=null,media=null,started=false;
      function read(){
        var root=document.documentElement;if(!root)return null;
        var cs=window.getComputedStyle(root),tokens={},any=false,i,v;
        for(i=0;i<KEYS.length;i++){v=cs.getPropertyValue(NAMES[i]);v=typeof v==='string'?v.trim():'';
          tokens[KEYS[i]]=v;if(v)any=true}
        if(!any)return null;
        var theme=root.dataset?root.dataset.theme:'';
        var scheme=theme==='light'?'light':theme==='dark'?'dark':(media&&media.matches?'dark':'light');
        return {type:'theme',scheme:scheme,skin:(root.dataset&&root.dataset.skin)||'',
          palette:(root.dataset&&root.dataset.palette)||'',tokens:tokens};
      }
      function fingerprint(p){
        var out=[p.scheme,p.skin,p.palette];for(var i=0;i<KEYS.length;i++)out.push(p.tokens[KEYS[i]]);
        return out.join('|');
      }
      function sync(){
        var payload=read();if(!payload)return;
        var mark=fingerprint(payload);if(mark===last)return;last=mark;
        try{webkit.messageHandlers.tower.postMessage(payload)}catch(e){}
      }
      function onMedia(){sync()}
      function start(){
        if(started)return;started=true;
        observer=new MutationObserver(sync);
        observer.observe(document.documentElement,
          {attributes:true,attributeFilter:['data-theme','data-palette','data-skin']});
        media=window.matchMedia('(prefers-color-scheme: dark)');
        if(media&&media.addEventListener)media.addEventListener('change',onMedia);
        sync();
      }
      function destroy(){
        if(observer){observer.disconnect();observer=null}
        if(media&&media.removeEventListener)media.removeEventListener('change',onMedia);
        media=null;
        document.removeEventListener('DOMContentLoaded',start);
        window.removeEventListener('load',sync);
        if(window.__towerTheme&&window.__towerTheme.version===1)delete window.__towerTheme;
      }
      window.__towerTheme={version:1,sync:sync,destroy:destroy};
      window.addEventListener('load',sync);
      if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',start)}
      else{start()}
    })()
    """
}
