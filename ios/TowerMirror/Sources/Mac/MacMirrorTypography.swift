import WebKit

/// Mac 分栏只改变排版宽度，正文基准不随视口改变；用户设置倍率仍使用 --ui。
enum MacMirrorTypography {
    static var script: WKUserScript {
        WKUserScript(source: """
        (function(){
          if(document.getElementById('tower-mac-mirror-typography'))return;
          var style=document.createElement('style');style.id='tower-mac-mirror-typography';
          style.textContent=':root{--fz:calc(16px * var(--ui,1))!important}.b{font-size:var(--fz)!important;line-height:1.65}';
          (document.head||document.documentElement).appendChild(style);
        })();
        """, injectionTime: .atDocumentEnd, forMainFrameOnly: true)
    }
}
