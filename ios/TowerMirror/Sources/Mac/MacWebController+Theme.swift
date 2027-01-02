import AppKit
import WebKit

extension MacWebController {
    /// 镜像页推来的主题：只认主 frame + 同源 + 镜像路径，租户浏览页结构上发不出这条消息。
    /// 解析失败的 payload 整体丢弃，上一主题保留（方案决定：单字段失败用同 scheme 基线补齐）。
    func handleTheme(_ body: [String: Any], frame: WKFrameInfo) {
        guard MirrorThemeTrust.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                                      current: webView.url, servers: servers),
              let tokens = ThemeTokens.decode(body, systemScheme: systemScheme) else { return }
        browser.applyTheme(tokens)
        applyWindowTheme(tokens)
    }

    func applyWindowTheme(_ tokens: ThemeTokens?) {
        lastWindowTheme = tokens
        let bg = tokens?.bg ?? .windowBackgroundColor
        webView.underPageBackgroundColor = bg
        viewIfLoaded?.window?.backgroundColor = bg
        viewIfLoaded?.window?.appearance = tokens?.appearance
    }

    /// 与注入脚本同口径：data-theme 缺失时按系统外观推。
    var systemScheme: ThemeTokens.Scheme {
        let match = view.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua])
        return match == .darkAqua ? .dark : .light
    }

    /// 离开镜像页（锁屏、离线页、登录页）时立刻回系统色，避免带着上个页面主题往下显示。
    func resetThemeIfLeftMirror(_ url: URL?) {
        guard let url else { return }
        if MirrorThemeTrust.allows(isMainFrame: true, source: url, current: url, servers: servers) { return }
        browser.applySystemFallback()
        applyWindowTheme(nil)
    }
}
