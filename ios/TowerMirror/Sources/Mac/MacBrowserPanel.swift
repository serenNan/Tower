import AppKit
import WebKit

/// 外站独立容器；每个会话（pane）一组独立标签，登录存储按公司共用。
final class MacBrowserPanel: NSViewController, WKNavigationDelegate, WKUIDelegate {
    let store: BrowserStore
    let tenants: TenantStore
    let tabStore: BrowserTabStore
    let accounts: TenantAccounts
    var siteLogins = SiteLogins()
    let history: ChromeHistory
    var groups: [String?: MacBrowserRuntimeGroup] = [:]
    /// 会话最近使用顺序（新→旧），决定谁保留网页现场。
    var paneOrder: [String] = []
    /// 驱逐前判断网页是否仍在加载；测试环境里 WebContent 常卡在加载中，故可替换。
    var isLoadingProbe: (BrowserPage) -> Bool = { $0.isLoading }
    var accountMetadata: [TenantAccountMetadata] = []
    var selectedAccounts: [String: Int] = [:]
    var sitesTask: Task<Void, Never>?
    var mirrorBase: URL?
    var didRequestAccounts = false
    var now: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
    var sitesRefreshGate = BrowserRefreshGate()
    var loginForegroundOverride: (() -> Bool)?
    weak var loginVisibilityWindow: NSWindow?
    var loginVisibilityObservers: [NSObjectProtocol] = []
    private(set) var pane: String?
    var webView: WKWebView { currentRuntime.webView }
    /// 内核无关入口：导航、前进后退、缩放都走这里。
    var page: BrowserPage { currentRuntime.page }
    var login: TenantLogin { currentRuntime.login }
    var currentTabID: UUID { currentGroup.state.selectedID }
    var tabStates: [BrowserTabState] { currentGroup.state.tabs }
    var tabs: [BrowserTabState] { tabStates }
    var isPanelVisible: Bool {
        isViewLoaded && view.window?.isVisible == true && !view.isHiddenOrHasHiddenAncestor
    }
    let controls = MacBrowserControls()
    #if TOWER_CHROMIUM
    let agentControl = BrowserAgentControl()
    let downloadTip = MacBrowserDownloadTip()
    let chromeLogins = ChromeLogins()
    #endif
    /// 主题扩展要把网页面也铺上 token 背景，故不用 private。
    let webHost = NSView()
    let hint = NSTextField(wrappingLabelWithString: "")
    var onClose: (() -> Void)?

    init(store: BrowserStore, tenants: TenantStore = TenantStore(), tabs: BrowserTabStore = BrowserTabStore(),
         history: ChromeHistory? = nil, accounts: TenantAccounts = TenantAccounts()) {
        self.store = store
        self.tenants = tenants
        self.accounts = accounts
        tabStore = tabs
        self.history = history ?? ChromeHistory()
        if let initial = self.history.imported?.index.defaultProfile { tenants.currentCompany = initial }
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { fatalError() }

    deinit { loginVisibilityObservers.forEach { NotificationCenter.default.removeObserver($0) } }

    private static let safariCompatibilityToken: String? = {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.Safari"),
              let version = Bundle(url: url)?.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
              !version.isEmpty else { return nil }
        // Safari retains this compatibility suffix independently of its product version.
        return "Version/\(version) Safari/605.1.15"
    }()

    static func makeWebView(identifier: UUID? = nil, dataStore: WKWebsiteDataStore? = nil,
                            configuration supplied: WKWebViewConfiguration? = nil) -> WKWebView {
        let configuration = supplied ?? WKWebViewConfiguration()
        if supplied == nil {
            configuration.userContentController = WKUserContentController()
            configuration.websiteDataStore = dataStore ?? identifier.map { WKWebsiteDataStore(forIdentifier: $0) } ?? .default()
        }
        if supplied == nil || configuration.applicationNameForUserAgent == nil {
            configuration.applicationNameForUserAgent = safariCompatibilityToken
        }
        let web = WKWebView(frame: .zero, configuration: configuration)
        web.appearance = NSAppearance(named: .darkAqua)
        web.underPageBackgroundColor = NSColor(white: 0.09, alpha: 1)
        web.allowsBackForwardNavigationGestures = true
        web.pageZoom = 1
        return web
    }

    override func loadView() { view = NSView() }

    override func viewDidDisappear() {
        super.viewDidDisappear()
        revokePendingLoginIntents()
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        for child in [controls, webHost, hint] { child.translatesAutoresizingMaskIntoConstraints = false; view.addSubview(child) }
        NSLayoutConstraint.activate([
            controls.topAnchor.constraint(equalTo: view.topAnchor),
            controls.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            controls.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            webHost.topAnchor.constraint(equalTo: controls.bottomAnchor),
            webHost.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            webHost.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            webHost.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            hint.centerXAnchor.constraint(equalTo: webHost.centerXAnchor),
            hint.centerYAnchor.constraint(equalTo: webHost.centerYAnchor),
            hint.widthAnchor.constraint(lessThanOrEqualTo: webHost.widthAnchor, constant: -24),
        ])
        hint.alignment = .center
        hint.textColor = .secondaryLabelColor
        configureActions()
        #if TOWER_CHROMIUM
        agentControl.attach(self)
        downloadTip.attach(to: view, area: webHost)
        chromeLogins.attach(self)
        #endif
        controls.syncedBookmarks.visit = controls.visit
        controls.showFavorites(store.favorites)
        configureTenants()
        installCurrentTab()
    }

    private func configureActions() {
        controls.submit = { [weak self] text in
            guard let url = BrowserURL.resolve(text) else { self?.showHint("只支持 http / https 网址"); return }
            self?.open(url, userInitiated: true)
        }
        controls.visit = { [weak self] in self?.open($0, userInitiated: true) }
        controls.remove = { [weak self] url in
            guard let self else { return }
            let company = self.tenants.currentCompany
            if self.store.favorites(for: company).contains(where: { $0.url == url }) {
                self.store.removeFavorite(url, company: company)
            } else {
                self.store.removeFavorite(url)
            }
            self.refreshLocalFavorites()
        }
        controls.selectTab = { [weak self] in self?.selectTab($0); self?.focusCurrentTab() }
        controls.closeTab = { [weak self] id in
            guard let self else { return }
            let selected = self.currentTabID == id
            self.closeTab(id)
            if selected { self.focusCurrentTab() }
        }
        controls.newTab = { [weak self] in _ = self?.newTab(); self?.focusCurrentTab() }
        controls.onClose = { [weak self] in self?.onClose?() }
        for (button, action) in [(controls.back, #selector(goBack)), (controls.forward, #selector(goForward)),
                                 (controls.reload, #selector(reload)), (controls.external, #selector(openExternal)),
                                 (controls.add, #selector(addFavorite))] {
            button.target = self
            button.action = action
        }
    }

    func installCurrentTab() {
        guard isViewLoaded else { return }
        #if TOWER_CHROMIUM
        agentControl.select(currentGroup)
        #endif
        controls.dismissSuggestions()
        let responder = view.window?.firstResponder
        let hadFocus = (responder as? NSView)?.isDescendant(of: view) == true
            || (responder != nil && responder === controls.address.currentEditor())
        let web: NSView = page.pageView
        #if TOWER_CHROMIUM
        let surface = currentRuntime.agentHost
        #else
        let surface = web
        #endif
        if surface.superview !== webHost {
            webHost.subviews.forEach { $0.removeFromSuperview() }
            surface.translatesAutoresizingMaskIntoConstraints = false
            webHost.addSubview(surface)
            NSLayoutConstraint.activate([
                surface.topAnchor.constraint(equalTo: webHost.topAnchor), surface.bottomAnchor.constraint(equalTo: webHost.bottomAnchor),
                surface.leadingAnchor.constraint(equalTo: webHost.leadingAnchor), surface.trailingAnchor.constraint(equalTo: webHost.trailingAnchor),
            ])
            if hadFocus { view.window?.makeFirstResponder(web) }
        }
        controls.address.stringValue = currentGroup.state.current.url?.absoluteString ?? ""
        controls.address.currentEditor()?.string = controls.address.stringValue
        updateNavigation()
        updateTenantControls()
        web.isHidden = currentGroup.state.current.url == nil && page.url == nil
        if web.isHidden { showHint("输入网址或搜索关键词\n也可以从书签打开") }
        else { hint.isHidden = true }
        if isPanelVisible { _ = resumeSelectedTab() }
        refreshLoginDetection()
    }

    func switchPane(_ newPane: String?) {
        controls.dismissSuggestions()
        guard pane != newPane else { _ = view; return }
        revokePendingLoginIntents()
        let time = now()
        currentGroup.lastUsedAt = time
        pane = newPane
        if let newPane {
            paneOrder.removeAll { $0 == newPane }; paneOrder.insert(newPane, at: 0)
            tenants.currentCompany = savedCompany(forPane: newPane)
        } else {
            tenants.currentCompany = history.imported?.index.defaultProfile
        }
        _ = view
        currentGroup.lastUsedAt = time
        _ = currentRuntime
        evictInactivePanes()
        installCurrentTab()
    }

    func focusCurrentTab() {
        guard let window = view.window else { return }
        if currentGroup.state.current.url == nil {
            window.makeFirstResponder(controls.address)
            controls.address.selectText(nil)
        } else { window.makeFirstResponder(page.pageView) }
    }

    func open(_ url: URL, userInitiated: Bool = false) {
        guard BrowserURL.webURL(url.absoluteString) != nil else { return }
        controls.dismissSuggestions()
        _ = view
        hint.isHidden = true
        if userInitiated, confirmCurrentLoginOpening(url) { return }
        controls.address.stringValue = url.absoluteString
        currentGroup.pendingPaneMigration = false
        currentGroup.state.update(currentTabID, url: url, title: "")
        rememberGroup(currentGroup)
        controls.showTabs(tabStates, selectedID: currentTabID)
        let runtime = currentRuntime, group = currentGroup
        beginLoginNavigation(in: runtime)
        // WebKit 要拿 WKNavigation 才能绑登录意图；其他内核走适配器。
        if runtime.page is WebKitPage {
            let navigation = runtime.webView.load(URLRequest(url: url))
            bindLoginNavigation(navigation, in: runtime, group: group, target: url,
                                cause: userInitiated ? .explicitOpen : .automaticNavigation)
        } else {
            armLoginIntent(in: runtime, group: group, target: url,
                           cause: userInitiated ? .explicitOpen : .automaticNavigation)
            runtime.page.load(url)
        }
    }

    func updateNavigation(refreshTabs: Bool = true) {
        guard isViewLoaded else { return }
        let current = page
        if refreshTabs, controls.address.currentEditor() == nil {
            // 网页在本机生成的内容（提单预览常见）网址以 blob: 开头，照实显示，和 Chrome 一样。
            controls.address.stringValue = current.url.flatMap { $0.scheme == "blob" ? $0.absoluteString : BrowserURL.webURL($0.absoluteString)?.absoluteString }
                ?? currentGroup.state.current.url?.absoluteString ?? ""
        }
        controls.back.isEnabled = current.canGoBack
        controls.forward.isEnabled = current.canGoForward
        let hasURL = (current.url ?? currentGroup.state.current.url).flatMap { BrowserURL.webURL($0.absoluteString) } != nil
        controls.external.isEnabled = hasURL
        controls.add.isEnabled = hasURL
        if refreshTabs { controls.showTabs(tabStates, selectedID: currentTabID) }
    }

    func showHint(_ text: String) { hint.stringValue = text; hint.isHidden = false }
    func hideHint() { hint.isHidden = true }
    @objc private func goBack() {
        #if TOWER_CHROMIUM
        page.goBack()
        #else
        navigateWithoutLoginIntent { $0.goBack() }
        #endif
    }
    @objc private func goForward() {
        #if TOWER_CHROMIUM
        page.goForward()
        #else
        navigateWithoutLoginIntent { $0.goForward() }
        #endif
    }
    @objc private func reload() {
        #if TOWER_CHROMIUM
        page.reload()
        #else
        navigateWithoutLoginIntent { $0.reload() }
        #endif
    }
    @objc private func openExternal() {
        if let url = page.url, BrowserURL.webURL(url.absoluteString) != nil { NSWorkspace.shared.open(url) }
    }
    @objc private func addFavorite() {
        guard let url = page.url else { return }
        store.addFavorite(url, title: page.title, company: tenants.currentCompany)
        refreshLocalFavorites()
    }
}
