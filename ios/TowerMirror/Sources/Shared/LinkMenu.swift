import Foundation

/// iOS 正文链接的长按外开（纯函数）：哪些链接给菜单、菜单文案与注入的 callout 脚本。
/// 信任边界与复制桥一致——只认镜像主页面当前所在的会话页（`/s/<pane>`）；链接本身只限 http(s)。
enum LinkMenu {
    static let externalTitle = "在外部浏览器打开"

    /// 全局 `a` 仍关掉长按（去网页味）；只把会话正文 `.chat .in` 里的链接放开。
    static let calloutCSS = ".chat .in a[href]{-webkit-touch-callout:default}"

    static var calloutScript: String {
        """
        (function(){
          if(document.getElementById('tw-callout'))return;
          var st=document.createElement('style');st.id='tw-callout';st.textContent=\(WebScripts.jsString(calloutCSS));
          document.head.appendChild(st);
        })();
        """
    }

    /// 长按命中要外开的链接：当前页是受信会话页，链接是 http(s)。同源、跨源都给菜
    /// 单（同源链接轻点仍走原导航）；其他页面或 scheme 一律返回 nil，交回 WebKit 默认。
    static func externalURL(link: URL?, current: URL?, servers: [URL]) -> URL? {
        guard let link, let current, let pane = BrowserURL.pane(current), !pane.isEmpty,
              servers.contains(where: { $0.scheme?.lowercased() == current.scheme?.lowercased()
                                        && LinkPolicy.sameOrigin($0, current) }),
              let scheme = link.scheme?.lowercased(), ["http", "https"].contains(scheme),
              BrowserURL.webURL(link.absoluteString) != nil else { return nil }
        return link
    }
}
