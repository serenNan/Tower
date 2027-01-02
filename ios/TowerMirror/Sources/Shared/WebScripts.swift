import Foundation

/// 注入网页的脚本：去网页味 CSS + 震动监听。只监听、不改页面行为。
enum WebScripts {
    static let css = """
    *{-webkit-tap-highlight-color:transparent}
    html{touch-action:manipulation}
    button,a,summary,.ab,[role=button]{-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
    input,textarea,[contenteditable]{-webkit-user-select:text;user-select:text}
    """ + BrowserSymbol.css

    static let all = """
    (function(){
      if(window.__towerApp)return;window.__towerApp=1;
      var st=document.createElement('style');st.textContent=\(jsString(css));document.head.appendChild(st);
      function post(s){try{webkit.messageHandlers.tower.postMessage({type:'haptic',style:s})}catch(e){}}
      function filled(a){return a.childElementCount>0||a.textContent.trim()!==''}
      function watch(){
        var a=document.getElementById('appr');if(!a)return false;
        var had=filled(a);
        new MutationObserver(function(){var h=filled(a);if(h&&!had)post('warning');had=h})
          .observe(a,{childList:true,subtree:true,characterData:true});
        return true;
      }
      if(!watch()){var mo=new MutationObserver(function(){if(watch())mo.disconnect()});
        mo.observe(document.documentElement,{childList:true,subtree:true})}
      /* App 设置并进网页的设置弹层（.stg-more）；对话页 ⋯ 菜单里的「设置」打开同一个弹层。找不到挂点就静默跳过 */
      function openSet(e){e.preventDefault();e.stopPropagation();
        try{webkit.messageHandlers.tower.postMessage({type:'settings'})}catch(x){}}
      function addSettings(){try{
        var m=document.querySelector('.stg-more');
        if(m&&!m.querySelector('.tw-set')){var c=document.createElement('button');c.type='button';c.className='tw-set';
          c.textContent='App 设置（服务器地址等）';c.style.cssText='width:100%;margin-top:14px;padding:11px 0;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);font:600 14px var(--sans);cursor:pointer';
          c.onclick=function(e){var g=c.closest('.stg');if(g)g.hidden=true;openSet(e)};m.appendChild(c)}
        var p=document.querySelector('.menu .pop');
        if(p&&!p.querySelector('.tw-set')){var b=document.createElement('button');b.type='button';b.className='mi tw-set';
          b.textContent='设置';b.onclick=function(e){e.preventDefault();e.stopPropagation();var d=p.closest('details');if(d)d.open=false;
            var t=document.getElementById('tnSet');if(t)t.click();else openSet(e)};p.appendChild(b)}
      }catch(e){}}
      addSettings();
      new MutationObserver(addSettings).observe(document.documentElement,{childList:true,subtree:true});
      document.addEventListener('click',function(e){
        var t=e.target.closest&&e.target.closest('.ab,#stop');if(t)post('light')},true);
      document.addEventListener('submit',function(e){
        if(e.target&&e.target.id==='say')post('success')},true);
    })();
    """

    static func jsString(_ s: String) -> String {
        let data = try? JSONSerialization.data(withJSONObject: [s], options: [])
        let arr = data.flatMap { String(data: $0, encoding: .utf8) } ?? "[\"\"]"
        return String(arr.dropFirst().dropLast())
    }
}
