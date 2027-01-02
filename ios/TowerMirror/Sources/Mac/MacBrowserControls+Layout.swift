import AppKit

/// 工具栏的布局规格与主题着色：尺寸常量、两行 Stack、地址框外观、token 落到 AppKit。
/// 与 MacBrowserControls 同职责拆分，控件本体只留行为与回调。
extension MacBrowserControls {
    // 尺寸由参考图 2x 折半实测（见 OpenSpec design 尺寸表）。
    static let headerHeight: CGFloat = 46
    static let navigationHeight: CGFloat = 45
    static let sideInset: CGFloat = 15
    static let headerSpacing: CGFloat = 8
    static let navigationSpacing: CGFloat = 2
    static let buttonSize: CGFloat = 24
    static let iconPointSize: CGFloat = 12
    static let addressHeight: CGFloat = 28
    static let addressFont = NSFont.systemFont(ofSize: 15, weight: .regular)
    static let addressCornerRadius: CGFloat = 8

    /// 标签行右端「全屏 + 关闭」；导航行「后退/前进/刷新/地址/提交」。
    /// 图标按钮固定 24pt 点按区，放不下时先压地址框。
    func buildRows() -> (header: NSStackView, navigation: NSStackView) {
        let navigation = row([back, forward, reload, companies, address, submitButton], spacing: Self.navigationSpacing)
        #if TOWER_CHROMIUM
        agentButton.controlSize = .small
        agentButton.bezelStyle = .rounded
        agentButton.setContentCompressionResistancePriority(.required, for: .horizontal)
        let header = row([tabBar, agentButton, fullscreen, close], spacing: Self.headerSpacing)
        #else
        let header = row([tabBar, fullscreen, close], spacing: Self.headerSpacing)
        #endif
        header.edgeInsets.left = trafficLightInset
        headerRow = header
        tabBar.setContentHuggingPriority(.init(1), for: .horizontal)
        tabBar.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        for button in [back, forward, reload, submitButton, fullscreen, close] {
            button.setContentHuggingPriority(.init(2), for: .horizontal)
            button.setContentCompressionResistancePriority(.init(2), for: .horizontal)
        }
        return (header, navigation)
    }

    func row(_ views: [NSView], spacing: CGFloat = 8) -> NSStackView {
        let row = NSStackView(views: views)
        row.orientation = .horizontal
        row.spacing = spacing
        row.alignment = .centerY
        row.distribution = .fill
        return row
    }

    /// 地址框走自绘圆角条：去掉 NSComboBox 默认边框，只用 layer 圆角 + 1pt 描边。
    func styleAddress() {
        // 自绘圆角条：文本居中、去掉系统下拉按钮的凸起框（见 MacBrowserAddressCell）。
        address.cell = MacBrowserAddressCell()
        address.isBordered = false
        address.drawsBackground = false
        // 换 cell 会把 font/alignment/usesDataSource 统统重置回 cell 默认，这里重新落一遍；
        // 漏了 usesDataSource 会静默丢掉补全数据源（列表永远 0 条）。
        address.usesDataSource = true
        address.completes = true
        // 新 NSComboBoxCell 默认 isEditable=false：不显式打开，地址栏点进去也打不了字。
        address.isEditable = true
        address.isSelectable = true
        address.font = Self.addressFont
        address.alignment = .center
        address.wantsLayer = true
        address.layer?.cornerRadius = Self.addressCornerRadius
        address.layer?.borderWidth = 1
        address.layer?.masksToBounds = true
        address.heightAnchor.constraint(equalToConstant: Self.addressHeight).isActive = true
        // 地址条是导航行唯一可伸缩的视图：挤时先压、宽时先涨。
        address.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        address.setContentHuggingPriority(.init(1), for: .horizontal)
    }

    var addressBorderColor: NSColor? {
        get { (address.layer?.borderColor).flatMap { NSColor(cgColor: $0) } }
        set { address.layer?.borderColor = newValue?.cgColor }
    }

    /// 主题入口：token 有值就用 token；面板未拿到可信主题时调 `applySystemFallback()`。
    func applyTheme(_ theme: ThemeTokens) { apply(theme) }

    /// 未拿到可信主题：去掉自绘颜色，回到系统语义色。
    func applySystemFallback() { apply(nil) }

    /// 涂在底上的颜色是当时算好的一份，不会自己变：系统换了深浅要重涂。
    func restyle() { effectiveAppearance.performAsCurrentDrawingAppearance { apply(currentTheme) } }

    private func apply(_ theme: ThemeTokens?) {
        currentTheme = theme
        details.appearance = theme?.appearance
        let alert = MacBrowserControls.historyAlert(historyStatus.stringValue) != nil
        backdropLayerColor = theme?.bg
        address.layer?.backgroundColor = (theme?.sunk ?? NSColor.textBackgroundColor).cgColor
        // 历史异常时描边保持红色提示，不被主题覆盖。
        addressBorderColor = alert ? Self.alertColor : theme?.line ?? .separatorColor
        address.textColor = theme?.fg
        historyStatus.textColor = alert ? Self.alertColor : (theme?.mute ?? .secondaryLabelColor)
        separator.layer?.backgroundColor = (theme?.line ?? NSColor.separatorColor).cgColor
        tabBar.applyTheme(theme)
        loginStatus.ink = theme?.fg ?? .labelColor
        for button in [back, forward, reload, submitButton, fullscreen, close, external, add,
                       accountFile, historyFile] {
            button.contentTintColor = theme?.fg
            button.image?.isTemplate = true
        }
        #if TOWER_CHROMIUM
        siteLogin.contentTintColor = theme?.fg
        for row in [consent, notice] { row.ink = theme?.fg ?? .labelColor }
        #endif
        for popup in [companies, accounts] { popup.contentTintColor = theme?.fg }
        historyStatus.toolTip = historyStatus.toolTip
        needsDisplay = true
    }

    /// 面板底色：随 token 的 bg 走，未着色时为 nil（父视图用系统色）。
    var backdropLayerColor: NSColor? {
        get { (layer?.backgroundColor).flatMap { NSColor(cgColor: $0) } }
        set {
            wantsLayer = true
            layer?.backgroundColor = newValue?.cgColor
        }
    }

    func labelColor() -> NSColor? { tabBar.labelColor }
    func selectionTint() -> NSColor? { tabBar.selectionTint }

    // MARK: 视觉规格读数（断言与截图共用，避免测试复制常量）

    var visualHeaderHeight: CGFloat { Self.headerHeight }
    var visualNavigationHeight: CGFloat { Self.navigationHeight }
    var visualChipHeight: CGFloat { tabBar.chipHeight }
    var visualChipCornerRadius: CGFloat { tabBar.chipCornerRadius }
    var visualAddressHeight: CGFloat { Self.addressHeight }
    var visualAddressCornerRadius: CGFloat { Self.addressCornerRadius }
    var visualIconPointSize: CGFloat { Self.iconPointSize }
    var visualSideInset: CGFloat { Self.sideInset }
    var visualHeaderButtonSpacing: CGFloat { Self.buttonSize + Self.headerSpacing }
    var visualTrailingInset: CGFloat { Self.sideInset }
}
