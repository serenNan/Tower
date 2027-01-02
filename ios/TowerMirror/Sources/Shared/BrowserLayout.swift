/// 浏览器全幅呈现策略：Mac 看内容宽度，iOS 跟随横向 size class。
enum BrowserLayout {
    static let macFullWidthThreshold: Double = 641

    static func usesFullWindow(contentWidth: Double) -> Bool {
        contentWidth < macFullWidthThreshold
    }

    static func usesFullWindow(isCompact: Bool) -> Bool { isCompact }

    /// 显式全屏优先于宽度阈值：用户点了全屏就铺满，点了恢复就回分栏。
    static func usesFullWindow(override: Bool?, contentWidth: Double) -> Bool {
        override ?? usesFullWindow(contentWidth: contentWidth)
    }

    /// 窄窗时已经强制铺满，全屏按钮无意义（禁用并说明原因）。
    static func allowsFullWindowToggle(contentWidth: Double) -> Bool {
        !usesFullWindow(contentWidth: contentWidth)
    }
}
