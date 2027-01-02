import AppKit
import WebKit

extension MacWebController {
    /// 网页设置「App」分类推来的顶部菜单栏显隐：同源主帧校验，只放行固定 op，改完立刻回填。
    func handleMenuBar(_ body: [String: Any], frame: WKFrameInfo) {
        guard MenuBarMessage.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                                    current: webView.url, servers: servers),
              let op = MenuBarMessage.parse(body) else { return }
        switch op {
        case .show: Settings.setMenuBarEnabled(true)
        case .hide: Settings.setMenuBarEnabled(false)
        case .toggle: Settings.setMenuBarEnabled(!Settings.menuBarEnabled())
        case .query: break
        }
        pushMenuBarState()
    }

    /// 把当前顶部菜单栏显隐回填给网页（隔离预览下 supported=false 保持置灰）。
    func pushMenuBarState() {
        guard webView.url != nil, !webView.isLoading else { return }
        let visible = Settings.menuBarEnabled() ? "true" : "false"
        let supported = Settings.runtimeBase == nil ? "true" : "false"
        webView.evaluateJavaScript("window.tnMenuBar&&window.tnMenuBar({visible:\(visible),supported:\(supported)})",
                                   completionHandler: nil)
    }
}
