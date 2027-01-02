import AppKit

/// 标题不参与横向 Auto Layout；宽度由可见标题和标签栏可用空间决定。
final class MacBrowserTabBar: NSView {
    var selectTab: ((UUID) -> Void)?
    var closeTab: ((UUID) -> Void)?
    var newTab: (() -> Void)?
    private(set) var tabs: [MacBrowserTabButton] = []
    private var states: [BrowserTabState] = []
    private var selectedID: UUID?
    let add = NSButton()
    private(set) var theme: ThemeTokens?

    // 参考图 chip 高 56px@2x→28pt，圆角 ~16px→8pt；短标题保留原有最小宽度。
    let chipHeight: CGFloat = 28
    let chipCornerRadius: CGFloat = 8
    static let defaultChipWidth: CGFloat = 106
    static let maximumChipWidth: CGFloat = 184

    override init(frame: NSRect) {
        super.init(frame: frame)
        setAccessibilityLabel("浏览器标签栏")
        add.image = NSImage(systemSymbolName: "plus", accessibilityDescription: "新建标签")?
            .withSymbolConfiguration(.init(pointSize: 12, weight: .regular))
        add.isBordered = false
        add.toolTip = "新建标签（⌘T）"
        add.setAccessibilityLabel("新建标签")
        add.target = self
        add.action = #selector(createTab)
        addSubview(add)
    }

    required init?(coder: NSCoder) { fatalError() }
    override var intrinsicContentSize: NSSize { NSSize(width: NSView.noIntrinsicMetric, height: chipHeight) }

    /// token 只落选中态底色/描边与文字色；无主题时回落系统强调色。
    func applyTheme(_ theme: ThemeTokens?) {
        self.theme = theme
        add.contentTintColor = theme?.fg
        for tab in tabs { tab.applyTheme(theme, selected: tab.id == selectedID) }
        needsLayout = true
    }

    var labelColor: NSColor? { theme?.fg }
    var selectionTint: NSColor? { theme?.selection }

    func show(_ states: [BrowserTabState], selectedID: UUID) {
        guard self.states != states || self.selectedID != selectedID else { return }
        self.states = states
        self.selectedID = selectedID
        let previous = Dictionary(uniqueKeysWithValues: tabs.map { ($0.id, $0) })
        let retained = Set(states.map(\.id))
        tabs.filter { !retained.contains($0.id) }.forEach { $0.removeFromSuperview() }
        tabs = states.map { state in
            let tab = previous[state.id] ?? MacBrowserTabButton(id: state.id)
            tab.select = { [weak self] in self?.selectTab?(state.id) }
            tab.close = { [weak self] in self?.closeTab?(state.id) }
            // 先落当前 bar 主题再 show：新标签否则会拿不到 theme，回落系统色/系统蓝。
            tab.applyTheme(theme, selected: state.id == selectedID)
            tab.show(state, selected: state.id == selectedID)
            if tab.superview == nil { addSubview(tab) }
            return tab
        }
        needsLayout = true
    }

    override func layout() {
        super.layout()
        // 标签多到挤不开时取消间距，保证每个标签仍有等宽可点区域。
        let gap: CGFloat = tabs.count > 12 ? 0 : 4
        let addWidth = min(28, bounds.width)
        let gaps = gap * CGFloat(max(0, tabs.count - 1))
        let available = max(0, bounds.width - addWidth - 4 - gaps)
        // 先满足较短标题，其余标签均分剩余空间，避免单个超长标题挤没其他页。
        let preferred = tabs.map(\.preferredWidth)
        var remaining = available
        var limit = available
        for (index, width) in preferred.sorted().enumerated() {
            limit = remaining / CGFloat(preferred.count - index)
            if width >= limit { break }
            remaining -= width
        }
        var x: CGFloat = 0
        for (index, tab) in tabs.enumerated() {
            let width = min(preferred[index], limit)
            tab.frame = NSRect(x: x, y: 0, width: width, height: chipHeight)
            x += width + gap
        }
        add.frame = NSRect(x: min(bounds.width - addWidth, x + 2), y: 0, width: addWidth, height: chipHeight)
    }

    @objc private func createTab() { newTab?() }
}

final class MacBrowserTabButton: NSView {
    let id: UUID
    let title = NSButton(), closeButton = NSButton()
    let globe = NSImageView()
    var select: (() -> Void)?
    var close: (() -> Void)?

    // 参考图：左侧 16pt globe、文字 system 13 regular、左右内距 8pt、图标与文字间距 6pt。
    static let globeSize: CGFloat = 16
    // 参考图：chip 左沿到 globe 14pt、globe 16pt、globe 到文字 9pt、右侧到 × 9pt。
    static let globeInset: CGFloat = 14
    static let iconGap: CGFloat = 9
    static let closeInset: CGFloat = 9
    static let closeWidth: CGFloat = 14

    init(id: UUID) {
        self.id = id
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 8
        layer?.borderWidth = 1
        layer?.borderColor = NSColor.separatorColor.withAlphaComponent(0.6).cgColor
        globe.image = NSImage(systemSymbolName: "globe", accessibilityDescription: "标签页")?
            .withSymbolConfiguration(.init(pointSize: 16, weight: .regular))
        globe.imageScaling = .scaleProportionallyDown
        globe.setContentHuggingPriority(.required, for: .horizontal)
        title.isBordered = false
        title.alignment = .left
        title.font = .systemFont(ofSize: 13, weight: .regular)
        title.cell?.lineBreakMode = .byTruncatingTail
        title.target = self
        title.action = #selector(selectCurrent)
        closeButton.isBordered = false
        closeButton.image = NSImage(systemSymbolName: "xmark", accessibilityDescription: "关闭标签")
        closeButton.target = self
        closeButton.action = #selector(closeCurrent)
        addSubview(globe)
        addSubview(title)
        addSubview(closeButton)
        let menu = NSMenu()
        let item = NSMenuItem(title: "关闭标签", action: #selector(closeCurrent), keyEquivalent: "")
        item.target = self
        menu.addItem(item)
        title.menu = menu
    }

    required init?(coder: NSCoder) { fatalError() }

    private var theme: ThemeTokens?

    func show(_ state: BrowserTabState, selected: Bool) {
        let text = state.title.isEmpty ? state.url?.host ?? "新标签" : state.title
        title.title = text
        renderTitle()
        title.toolTip = state.url.map { text + "\n" + $0.absoluteString } ?? text
        title.setAccessibilityLabel(text)
        title.setAccessibilityValue(selected ? "当前标签" : "")
        closeButton.toolTip = "关闭标签：\(text)"
        closeButton.setAccessibilityLabel("关闭标签：\(text)")
        applyTheme(theme, selected: selected)
    }

    /// 标题固定 regular 13：NSButton 默认粗体，且 contentTintColor 会让 cell 回退自己的字体，
    /// 所以每次切主题都按当前主题色重建 attributedTitle。
    /// 取 `title.title`（标题）而不是 `stringValue`（控件值），后者不是标题来源。
    private func renderTitle() {
        title.font = .systemFont(ofSize: 13, weight: .regular)
        title.attributedTitle = NSAttributedString(string: title.title, attributes: [
            .font: NSFont.systemFont(ofSize: 13, weight: .regular),
            .foregroundColor: theme?.fg ?? NSColor.labelColor,
        ])
    }

    var preferredWidth: CGFloat {
        let chrome = Self.globeInset + Self.globeSize + Self.iconGap + Self.closeWidth + Self.closeInset
        let naturalWidth = chrome + ceil(title.intrinsicContentSize.width)
        return min(MacBrowserTabBar.maximumChipWidth, max(MacBrowserTabBar.defaultChipWidth, naturalWidth))
    }

    /// 选中态：token 的 selection/line；无主题时回落系统强调色。
    func applyTheme(_ theme: ThemeTokens?, selected: Bool) {
        self.theme = theme
        renderTitle()
        globe.contentTintColor = selected ? theme?.fg : theme?.mute
        closeButton.contentTintColor = theme?.mute
        let accent = theme?.selection ?? NSColor.controlAccentColor.withAlphaComponent(0.18)
        let line = theme?.line ?? NSColor.separatorColor.withAlphaComponent(0.5)
        layer?.backgroundColor = (selected ? accent : .clear).cgColor
        layer?.borderColor = (selected ? (theme?.selection ?? NSColor.controlAccentColor.withAlphaComponent(0.45)) : line).cgColor
    }

    override func layout() {
        super.layout()
        // 极多标签时通过右键或 ⌘W 关闭，避免 × 覆盖相邻标签的点击区。
        closeButton.isHidden = bounds.width < 40
        let closeWidth: CGFloat = closeButton.isHidden ? 0 : Self.closeWidth
        let globeWidth = min(Self.globeSize, max(0, bounds.width - Self.globeInset - closeWidth))
        globe.frame = NSRect(x: Self.globeInset, y: (bounds.height - globeWidth) / 2,
                             width: globeWidth, height: globeWidth)
        let textX = min(bounds.width, Self.globeInset + globeWidth + Self.iconGap)
        let textRight = bounds.width - closeWidth - (closeWidth > 0 ? Self.closeInset : 0)
        title.frame = NSRect(x: textX, y: 0, width: max(0, textRight - textX), height: bounds.height)
        closeButton.frame = NSRect(x: max(0, bounds.width - closeWidth - Self.closeInset),
                                   y: (bounds.height - 14) / 2, width: closeWidth, height: 14)
    }

    @objc private func selectCurrent() { select?() }
    @objc private func closeCurrent() { close?() }
}
