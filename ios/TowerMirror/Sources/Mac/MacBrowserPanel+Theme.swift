import AppKit

extension MacBrowserPanel {
    /// 主题入口：工具栏与父视图/网页容器一起着色，否则工具栏换了色、面板底还是系统色，截图会断层。
    func applyTheme(_ theme: ThemeTokens) {
        view.appearance = theme.appearance
        paint(theme.bg)
        hint.textColor = theme.mute
        controls.applyTheme(theme)
    }

    /// 未拿到可信主题（首载前、解析失败、退出登录）：全部回系统语义色。
    func applySystemFallback() {
        view.appearance = nil
        paint(nil)
        hint.textColor = .secondaryLabelColor
        controls.applySystemFallback()
    }

    private func paint(_ color: NSColor?) {
        for host in [view, webHost] {
            host.wantsLayer = true
            // 没有主题就不涂，透出窗口自己的底色，系统换深浅时它会跟着变。
            host.layer?.backgroundColor = color?.cgColor
        }
    }
}
