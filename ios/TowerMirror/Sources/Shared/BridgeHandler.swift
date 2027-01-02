import WebKit

/// 把 WKScriptMessageHandler 单独放，避免 userContentController 强引用控制器。
@MainActor
final class BridgeHandler: NSObject, WKScriptMessageHandler {
    let onSettings: () -> Void
    var allowsMessage: ((WKFrameInfo) -> Bool)?
    var onHaptic: ((String) -> Void)?
    var onBrowser: (([String: Any], WKFrameInfo) -> Void)?
    var onCopy: (([String: Any], WKFrameInfo) -> Void)?
    var onTheme: (([String: Any], WKFrameInfo) -> Void)?
    var onMenuBar: (([String: Any], WKFrameInfo) -> Void)?
    var onAppInfo: (([String: Any], WKFrameInfo) -> Void)?
    var onShortcuts: (([String: Any], WKFrameInfo) -> Void)?
    var onWindowDrag: ((WKFrameInfo) -> Void)?
    var onWindowZoom: ((WKFrameInfo) -> Void)?
    var onOther: ((String, WKFrameInfo) -> Void)?
    init(onSettings: @escaping () -> Void) { self.onSettings = onSettings }

    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
        guard allowsMessage?(m.frameInfo) ?? true, let body = m.body as? [String: Any] else { return }
        switch body["type"] as? String {
        case "haptic": onHaptic?(body["style"] as? String ?? "light")
        case "settings": onSettings()
        case "browser": onBrowser?(body, m.frameInfo)
        case "copy": onCopy?(body, m.frameInfo)
        case "theme": onTheme?(body, m.frameInfo)
        case "menuBar": onMenuBar?(body, m.frameInfo)
        case "appInfo": onAppInfo?(body, m.frameInfo)
        case "shortcuts": onShortcuts?(body, m.frameInfo)
        case "windowDrag": onWindowDrag?(m.frameInfo)
        case "windowZoom": onWindowZoom?(m.frameInfo)
        case let type?: onOther?(type, m.frameInfo)
        case nil: break
        }
    }
}
