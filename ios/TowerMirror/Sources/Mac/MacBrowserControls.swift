import AppKit

/// 常态两行：标签行（标签 + 全屏/收起）与导航行（后退/前进/刷新/地址 + 提交）。
/// 「更多」非常驻按钮：地址框右键菜单与 ⌘⇧D 打开同一个 popover，锚在地址框；
/// 公司账号、账号文件、历史目录、常用站、在系统浏览器打开都收在里面。
final class MacBrowserControls: NSView {
    let address = NSComboBox()
    let back = NSButton(), forward = NSButton(), reload = NSButton(), submitButton = NSButton()
    let external = NSButton(), add = NSButton()
    let close = NSButton(), fullscreen = NSButton()
    #if TOWER_CHROMIUM
    let agentButton = NSButton(title: "AI 自动接管", target: nil, action: nil)
    #endif
    let tabBar = MacBrowserTabBar()
    let syncedBookmarks = MacSyncedBookmarks()
    let bookmarks = MacBrowserBookmarks()
    let loginStatus = MacBrowserLoginStatus()
    let details = NSPopover()
    let detailsContent = NSView()
    let historyStatus = NSTextField(labelWithString: "")
    let companies = NSPopUpButton(), accounts = NSPopUpButton()
    let accountFile = NSButton(), historyFile = NSButton()
    #if TOWER_CHROMIUM
    let siteLogin = NSButton()
    var onSiteLogin: (() -> Void)?
    /// 停用期间会话 AI 想接着操作时的提示、从 Chrome 带登录的提示和进度；和登录提示各占一行，互不顶掉。
    let consent = MacBrowserLoginStatus(), notice = MacBrowserLoginStatus()
    let chromeLogins = NSButton(title: "从 Chrome 带登录过来…", target: nil, action: nil)
    var onChromeLogins: (() -> Void)?
    #endif
    let detailsStack = NSStackView()
    let detailsMenuItem = NSMenuItem(title: "公司、账号与常用站…", action: nil, keyEquivalent: "")
    let addressMenu = NSMenu()
    /// 编辑态菜单：field editor 用自己的 `menu`，这里补「更多」入口 + 标准编辑项。
    let addressEditingMenu = NSMenu()
    let separator = NSView()
    var headerRow: NSStackView?
    var trafficLightInset: CGFloat = 0 {
        didSet {
            guard oldValue != trafficLightInset else { return }
            headerRow?.edgeInsets.left = trafficLightInset
        }
    }
    private(set) var rows = NSStackView()
    var currentTheme: ThemeTokens?
    /// 历史读取异常：地址框描边标红 + tooltip/菜单项带原文，是真实可见的提示入口。
    private(set) var historyAlerting = false
    private var companyNames: [String] = []
    var visibleSuggestions: [ChromeHistoryEntry] = []
    let suggestionPanel = MacBrowserSuggestions()
    var suggestionFocusOverride: (() -> Bool)?
    var suggestionPresentation: (([ChromeHistoryEntry]) -> Void)?
    var suggesting = false
    var nativeMenuOpen = false
    static let detailsWidth: CGFloat = 340
    static let detailsItemTitle = "公司、账号与常用站…"
    var onCompany: ((String?) -> Void)?
    var onAccount: ((Int) -> Void)?
    var chooseAccounts: (() -> Void)?
    var chooseHistory: (() -> Void)?
    var retryLogin: (() -> Void)?
    var loginRequested: (() -> Void)? { get { loginStatus.onLogin } set { loginStatus.onLogin = newValue } }
    var suggestions: ((String) -> [ChromeHistoryEntry])?
    var submit: ((String) -> Void)?
    var visit: ((URL) -> Void)?
    var remove: ((URL) -> Void)?
    var onClose: (() -> Void)?
    var onToggleFullWindow: (() -> Void)?
    var selectTab: ((UUID) -> Void)? { get { tabBar.selectTab } set { tabBar.selectTab = newValue } }
    var closeTab: ((UUID) -> Void)? { get { tabBar.closeTab } set { tabBar.closeTab = newValue } }
    var newTab: (() -> Void)? { get { tabBar.newTab } set { tabBar.newTab = newValue } }

    var isDetailsShown: Bool { details.isShown }

    override init(frame: NSRect) {
        super.init(frame: frame)
        // 顺序不能反：styleAddress 换 cell 会清掉旧 cell 上的 placeholder/target/action/
        // dataSource/usesDataSource，所以先建自定义 cell，再在它上面绑行为。
        styleAddress()
        installChrome()
        let (header, navigation) = buildRows()
        separator.translatesAutoresizingMaskIntoConstraints = false
        separator.wantsLayer = true
        rows = NSStackView(views: [header, navigation, syncedBookmarks, loginStatus])
        #if TOWER_CHROMIUM
        for row in [consent, notice] { rows.addArrangedSubview(row) }
        consent.messageLabel.setAccessibilityLabel("会话 AI 请求继续操作网页")
        #endif
        rows.orientation = .vertical
        rows.alignment = .leading
        rows.spacing = 0
        rows.setCustomSpacing(4, after: syncedBookmarks)
        rows.translatesAutoresizingMaskIntoConstraints = false
        addSubview(rows)
        addSubview(separator)
        NSLayoutConstraint.activate([
            rows.topAnchor.constraint(equalTo: topAnchor),
            rows.bottomAnchor.constraint(equalTo: bottomAnchor),
            rows.leadingAnchor.constraint(equalTo: leadingAnchor, constant: Self.sideInset),
            rows.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -Self.sideInset),
            header.heightAnchor.constraint(equalToConstant: Self.headerHeight),
            navigation.heightAnchor.constraint(equalToConstant: Self.navigationHeight),
            syncedBookmarks.widthAnchor.constraint(equalTo: rows.widthAnchor),
            address.widthAnchor.constraint(greaterThanOrEqualToConstant: 80),
            // 1pt 分隔线压在导航行顶端，两行合计 91pt。
            separator.leadingAnchor.constraint(equalTo: leadingAnchor),
            separator.trailingAnchor.constraint(equalTo: trailingAnchor),
            separator.topAnchor.constraint(equalTo: header.bottomAnchor),
            separator.heightAnchor.constraint(equalToConstant: 1),
        ])
        showTenants([], selected: nil)
        showAccounts([], selected: 0)
        showLoginFailure(nil)
        buildAddressMenu()
        applySystemFallback()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        restyle()
    }

    override func mouseDown(with event: NSEvent) {
        guard let window else { super.mouseDown(with: event); return }
        if event.clickCount == 2 {
            MacWindow.performDoubleClickAction(on: window)
        } else {
            window.performDrag(with: event)
        }
    }

    /// 图标按钮统一：12pt template 字形、24pt 点按区、tooltip 与 accessibility 同名。
    func configure(_ button: NSButton, symbol: String, title: String, action: Selector? = nil) {
        button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: title)?
            .withSymbolConfiguration(.init(pointSize: Self.iconPointSize, weight: .regular))
        button.isBordered = false
        button.bezelStyle = .regularSquare
        button.toolTip = title
        button.setAccessibilityLabel(title)
        if let action { button.target = self; button.action = action }
        button.widthAnchor.constraint(equalToConstant: Self.buttonSize).isActive = true
    }

    private func installChrome() {
        address.placeholderString = "网址或搜索关键词"
        address.setAccessibilityLabel("浏览器地址栏")
        address.usesDataSource = true
        address.dataSource = self
        address.delegate = self
        address.completes = true
        address.hasVerticalScroller = true
        address.numberOfVisibleItems = 10
        address.target = self
        address.action = #selector(submitAddress)
        // 读取正常时不占常态行；失败时地址框描边 + tooltip 亮出来，popover 里留完整原文。
        historyStatus.font = .systemFont(ofSize: 11)
        historyStatus.textColor = .secondaryLabelColor
        historyStatus.lineBreakMode = .byTruncatingTail
        historyStatus.maximumNumberOfLines = 1
        historyStatus.setAccessibilityLabel("Chrome 历史读取状态")
        historyStatus.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        historyStatus.setContentHuggingPriority(.init(1), for: .horizontal)
        historyStatus.isHidden = true
        suggestionPanel.onChoose = { [weak self] entry in
            guard let self else { return }
            self.address.stringValue = entry.url.absoluteString
            self.address.currentEditor()?.string = entry.url.absoluteString
            self.visit?(entry.url)
        }
        suggestionPanel.onHide = { [weak self] in self?.suggesting = false }
        configure(back, symbol: "arrow.left", title: "后退")
        configure(forward, symbol: "arrow.right", title: "前进")
        configure(reload, symbol: "arrow.clockwise", title: "刷新")
        configure(submitButton, symbol: "paperplane", title: "打开输入的网址", action: #selector(submitAddress))
        configure(external, symbol: "safari", title: "在系统浏览器打开")
        configure(close, symbol: "xmark", title: "收起浏览器", action: #selector(closePanel))
        fullscreen.isBordered = false
        fullscreen.bezelStyle = .regularSquare
        fullscreen.image = MacBrowserExpandIcon.image(outward: true)
        fullscreen.image?.accessibilityDescription = "全屏浏览"
        fullscreen.toolTip = "全屏浏览"
        fullscreen.setAccessibilityLabel("全屏浏览")
        fullscreen.target = self
        fullscreen.action = #selector(toggleFullscreen)
        fullscreen.widthAnchor.constraint(equalToConstant: Self.buttonSize).isActive = true
        configure(add, symbol: "plus", title: "把当前页加入常用站")
        detailsMenuItem.target = self
        detailsMenuItem.action = #selector(showDetailsFromMenu)
        bookmarks.visit = { [weak self] in self?.visit?($0) }
        bookmarks.remove = { [weak self] in self?.remove?($0) }
        loginStatus.onRetry = { [weak self] in self?.retryLogin?() }
        configureDetails()
    }

    // MARK: 状态

    func showTabs(_ tabs: [BrowserTabState], selectedID: UUID) { tabBar.show(tabs, selectedID: selectedID) }
    func showFavorites(_ favorites: [BrowserFavorite]) {
        bookmarks.showFavorites(favorites)
        syncDetailsSize()
    }

    /// 窄窗时浏览器已被强制铺满，按钮禁用并说明原因，避免「点了没反应」。
    func showFullscreen(enabled: Bool, full: Bool) {
        fullscreen.isEnabled = enabled
        let title = !enabled ? "窗口较窄，浏览器已铺满；加宽后可恢复分栏" : (full ? "恢复分栏" : "全屏浏览")
        fullscreen.image = MacBrowserExpandIcon.image(outward: !full)
        fullscreen.image?.accessibilityDescription = title
        fullscreen.toolTip = title
        fullscreen.setAccessibilityLabel(title)
        fullscreen.contentTintColor = currentTheme?.fg
    }

    func showTenants(_ tenants: [Tenant], selected: String?) {
        companyNames = tenants.map(\.company)
        if let selected, !companyNames.contains(selected) { companyNames.append(selected) }
        companies.removeAllItems()
        companies.addItems(withTitles: ["选择客户"] + companyNames)
        companies.selectItem(at: selected.flatMap { companyNames.firstIndex(of: $0).map { $0 + 1 } } ?? 0)
        companies.toolTip = selected.map { "当前客户：\($0)" } ?? "选择当前会话的客户"
        bookmarks.showSites(tenants.first(where: { $0.company == selected })?.sites ?? [])
        syncDetailsSize()
    }

    func showAccounts(_ labels: [String], selected: Int) {
        accounts.removeAllItems()
        accounts.addItems(withTitles: labels.isEmpty ? ["无账号"] : labels)
        accounts.isEnabled = !labels.isEmpty
        accounts.selectItem(at: min(max(selected, 0), max(labels.count - 1, 0)))
    }

    func showLoginPrompt(_ message: String?, enabled: Bool, button: String = "登录") { loginStatus.showPrompt(message, enabled: enabled, button: button) }
    func showLoginFailure(_ message: String?) { loginStatus.showFailure(message) }

    /// 读取正常只留 tooltip；失败时地址框描边标红、tooltip 与右键菜单项都带原文，
    /// popover 里另有一行完整状态。异常提示落在真实可见的地址框上，不靠隐藏控件。
    func showHistoryStatus(_ status: String?) {
        historyStatus.stringValue = status ?? ""
        historyStatus.toolTip = status
        let alert = Self.historyAlert(status)
        historyAlerting = alert != nil
        historyStatus.isHidden = alert == nil
        historyStatus.textColor = alert == nil ? (currentTheme?.mute ?? .secondaryLabelColor) : Self.alertColor
        addressBorderColor = alert == nil ? currentTheme?.line ?? .separatorColor : Self.alertColor
        address.toolTip = (alert ?? "网址或搜索关键词") + (status.map { "\n" + $0 } ?? "")
        buildAddressMenu()
        syncDetailsSize()
    }

    static let alertColor = NSColor.systemRed

    /// 阶段白名单只说明「最后一步没失败」；「读取完成」仍可能带部分配置失败，需看计数。
    /// 只认 `ChromeHistoryDiagnostics.status` 的固定格式，解析不到就不当失败也不隐藏。
    static func historyAlert(_ status: String?) -> String? {
        guard let status, !status.isEmpty else { return nil }
        let head = status.components(separatedBy: "：").dropFirst().first ?? status
        let stage = head.components(separatedBy: "（").first ?? head
        guard ["读取完成", "尚未读取", "正在读取"].contains(stage) else { return "Chrome 历史：" + stage }
        if stage == "读取完成", let failures = failureCount(head), failures > 0 {
            return "Chrome 历史：部分配置读取失败（\(failures) 个）"
        }
        return nil
    }

    /// 从 `配置 2，已读 1，失败 1，条目 12）` 里取唯一的 `失败 N`，要求整段计数块格式完全符合。
    private static func failureCount(_ head: String) -> Int? {
        guard let open = head.firstIndex(of: "（"), let close = head.lastIndex(of: "）"), open < close else { return nil }
        let fields = head[head.index(after: open)..<close].split(separator: "，").map { $0.trimmingCharacters(in: .whitespaces) }
        guard fields.count == 4,
              fields[0].hasPrefix("配置 "), fields[1].hasPrefix("已读 "),
              fields[2].hasPrefix("失败 "), fields[3].hasPrefix("条目 "),
              let failures = Int(fields[2].dropFirst("失败 ".count)) else { return nil }
        return failures
    }

    // MARK: 「更多」入口：地址框右键菜单 + ⌘⇧D，锚在地址框

    @objc func showDetailsFromMenu() { toggleDetails(anchor: address) }

    @objc func toggleDetails() { toggleDetails(anchor: address) }

    func toggleDetails(anchor: NSView) {
        if details.isShown { details.performClose(nil); return }
        detailsContent.layoutSubtreeIfNeeded()
        applyDetailsSize(max(60, detailsStack.fittingSize.height))
        details.show(relativeTo: anchor.bounds, of: anchor, preferredEdge: .maxY)
    }

    @objc func selectCompany() {
        let index = companies.indexOfSelectedItem - 1
        onCompany?(companyNames.indices.contains(index) ? companyNames[index] : nil)
    }
    @objc func selectAccount() { onAccount?(accounts.indexOfSelectedItem) }
    @objc func selectAccountsFile() { chooseAccounts?() }
    #if TOWER_CHROMIUM
    @objc func editSiteLogin() { details.performClose(nil); onSiteLogin?() }
    @objc func bringChromeLogins() { details.performClose(nil); onChromeLogins?() }
    #endif
    @objc func selectHistoryDirectory() { chooseHistory?() }
    @objc private func submitAddress() { submit?(address.stringValue) }
    @objc private func closePanel() { onClose?() }
    @objc private func toggleFullscreen() { onToggleFullWindow?() }
}
