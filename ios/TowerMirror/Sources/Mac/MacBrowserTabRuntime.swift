import AppKit
import WebKit

@MainActor
final class MacBrowserTabRuntime {
    let id: UUID
    /// 内核无关的统一入口；业务代码走这里，WebKit/Chromium 差异收在适配器里。
    let page: BrowserPage
    #if TOWER_CHROMIUM
    lazy var agentHost: NSView = {
        let host = NSView(frame: page.pageView.frame)
        let web = page.pageView
        web.frame = host.bounds
        web.autoresizingMask = [.width, .height]
        host.addSubview(web)
        return host
    }()
    #endif
    let webView: WKWebView
    let login: TenantLogin
    var observations: [NSKeyValueObservation] = []
    var needsReload = false
    /// 由哪个标签弹出来的；网页自己关掉窗口时回到那一页。
    var opener: UUID?
    var loginIntent = BrowserLoginIntent()
    var navigationGeneration: UInt64 = 0
    var currentNavigation: WKNavigation?
    var loginNavigation: WKNavigation?
    var navigationFinished = false
    /// Chromium 没有导航对象可绑定：刚武装的登录意图要跨越本次加载的 loading 起始，不能被撤销。
    var armedLoadPending = false
    var observedLoginURL: URL?
    var detectedLoginURL: URL?
    var loginInspection: Task<Void, Never>?
    var loginInspectionID: UUID?

    init(id: UUID, webView: WKWebView, page: BrowserPage? = nil, accounts: TenantAccounts,
         login: TenantLogin? = nil) {
        self.id = id
        self.webView = webView
        self.page = page ?? WebKitPage(view: webView)
        // 内核自带求值入口时（Chromium）登录脚本走它，否则沿用 WKWebView 原生能力。
        if let login {
            self.login = login
        } else if let pageEvaluate = self.page.pageEvaluator {
            self.login = TenantLogin(accounts: accounts, pageEvaluate: pageEvaluate)
        } else {
            self.login = TenantLogin(accounts: accounts)
        }
    }

    /// 登录流程的页面上下文：有内核求值器时导航也走适配器，token 只留给求值闭包。
    var loginSurface: LoginSurface {
        page.pageEvaluator == nil ? .webKit(webView) : .chromium(page, token: webView)
    }

    func revokeLoginIntent(cancelAll: Bool = false) {
        loginIntent.revoke()
        loginNavigation = nil
        loginInspection?.cancel()
        loginInspection = nil
        loginInspectionID = nil
        if cancelAll { login.cancel() } else { login.cancelPendingAttempt() }
    }

    func close() {
        #if TOWER_CHROMIUM
        if let chromium = page as? ChromiumPage { chromium.view.closePage() }
        #endif
        page.pageView.removeFromSuperview()
        observations.removeAll()
        webView.navigationDelegate = nil
        webView.uiDelegate = nil
        revokeLoginIntent(cancelAll: true)
        page.stopLoading()
        webView.removeFromSuperview()
    }
}

@MainActor
final class MacBrowserRuntimeGroup {
    let company: String?
    /// 所属会话；nil 只出现在尚未选定会话的初始分组。
    let pane: String?
    let dataStore: WKWebsiteDataStore
    var state: BrowserTabGroup
    var tabs: [UUID: MacBrowserTabRuntime] = [:]
    #if TOWER_CHROMIUM
    /// 本组网页下载过的文件，按先后排。
    var downloads: [BrowserDownload] = []
    /// 会话 AI 的动作弹出网页弹窗、停下来等用户点的时间。
    var prompted: ContinuousClock.Instant?
    /// 会话 AI 想登录、但没存过账号的那一页；还停在这一页就请用户存。
    var asked: (tab: UUID, url: URL?)?
    #endif
    var pendingPaneMigration: Bool
    var lastUsedAt: TimeInterval

    init(company: String?, pane: String? = nil, dataStore: WKWebsiteDataStore, state: BrowserTabGroup,
         pendingPaneMigration: Bool = false, lastUsedAt: TimeInterval = 0) {
        self.company = company
        self.pane = pane
        self.dataStore = dataStore
        self.state = state
        self.pendingPaneMigration = pendingPaneMigration
        self.lastUsedAt = lastUsedAt
    }
}

extension MacBrowserPanel {
    var currentGroup: MacBrowserRuntimeGroup { group(for: tenants.currentCompany) }

    /// 分组字典 key：无会话时就是公司名（旧行为）；有会话时再叠加会话，每个会话自己一组标签。
    func groupKey(_ company: String?, pane: String?) -> String? {
        pane.map { "pane/\($0)/\(company ?? "")" } ?? company
    }
    var currentGroupKey: String? { groupKey(tenants.currentCompany, pane: pane) }
    func isCurrent(_ group: MacBrowserRuntimeGroup) -> Bool {
        group.company == tenants.currentCompany && group.pane == pane
    }
    var currentRuntime: MacBrowserTabRuntime { ensureRuntime(currentGroup.state.current, in: currentGroup)! }

    func group(for company: String?) -> MacBrowserRuntimeGroup { group(for: company, pane: pane) }

    /// 会话上次选的公司；没选过就落到共用的默认空间。
    func savedCompany(forPane pane: String) -> String? {
        tenants.restoreCompany(forPane: pane) ?? history.imported?.index.defaultProfile
    }

    func group(for company: String?, pane: String?) -> MacBrowserRuntimeGroup {
        let key = groupKey(company, pane: pane)
        if let group = groups[key] { return group }
        let hasSavedGroup = tabStore.hasGroup(for: company, pane: pane)
        var state = tabStore.group(for: company, pane: pane)
        if !hasSavedGroup {
            // 新会话保持空白；只有该会话自己记过的旧地址（BrowserStore 按会话存）才拿来接续。
            let legacy: URL?
            if let pane { legacy = company == nil ? store.url(for: pane) : nil }
            else {
                legacy = company.flatMap { tenants.url(for: $0) }
                    ?? tenants.tenants.first(where: { $0.company == company })?.sites.first?.url
            }
            if let legacy { state.update(state.selectedID, url: legacy) }
        }
        let dataStore: WKWebsiteDataStore
        if let company {
            dataStore = WKWebsiteDataStore(forIdentifier: tenants.identifier(for: company))
        } else if let pane, tenants.usesIsolatedGuest(forPane: pane) {
            dataStore = .nonPersistent()
        } else {
            dataStore = .default()
        }
        let group = MacBrowserRuntimeGroup(company: company, pane: pane, dataStore: dataStore, state: state,
                                           pendingPaneMigration: company == nil && pane == nil && !hasSavedGroup,
                                           lastUsedAt: now())
        groups[key] = group
        rememberGroup(group)
        return group
    }

    func ensureRuntime(_ tab: BrowserTabState, in group: MacBrowserRuntimeGroup, explicitlyOpened: Bool = false,
                       configuration: WKWebViewConfiguration? = nil) -> MacBrowserTabRuntime? {
        let existing = group.tabs[tab.id]
        guard BrowserTabLifecycle.shouldMaterialize(isSelected: tab.id == group.state.selectedID,
            isLoaded: existing != nil, explicitlyOpened: explicitlyOpened) else { return existing }
        return createRuntime(tab, in: group, configuration: configuration)
    }

    @discardableResult
    private func createRuntime(_ tab: BrowserTabState, in group: MacBrowserRuntimeGroup,
                       configuration: WKWebViewConfiguration? = nil) -> MacBrowserTabRuntime {
        let web = Self.makeWebView(dataStore: group.dataStore, configuration: configuration)
        web.pageZoom = tab.zoom
        web.navigationDelegate = self
        web.uiDelegate = self
        #if TOWER_CHROMIUM
        // 每个客户一个独立数据目录；切换客户换实例，不能复用同一 profile。
        let profile = group.company.map { tenants.identifier(for: $0).uuidString }
        let chromiumView = TowerChromiumView(frame: .zero)
        chromiumView.mayTakeFocus = { [weak self, weak group] in
            guard let self, let group, !self.agentControl.isActive(group), let responder = self.viewIfLoaded?.window?.firstResponder else { return false }
            return (responder as? NSView)?.isDescendant(of: self.view) == true || responder === self.controls.address.currentEditor()
        }
        chromiumView.dialogOpened = { [weak self, weak group] text in
            guard let self, let group else { return false }
            return self.agentControl.dialog(text, in: group, tab: tab.id)
        }
        chromiumView.filesWanted = { [weak self, weak group, weak chromiumView] mode, accepts in
            guard let self, let group, let chromiumView else { return nil }
            return self.agentControl.filesWanted(mode, accepts, from: chromiumView, tab: tab.id, in: group)
        }
        chromiumView.popupHost = { [weak self, weak group] background in
            guard let self, let group else { return nil }
            return self.hostPopup(from: tab.id, in: group, background: background)
        }
        chromiumView.downloadChanged = { [weak self, weak group] id, file, state, bare in
            guard let self, let group else { return }
            self.download(id, file, state, from: tab.id, bare: bare, in: group)
        }
        // 会话 AI 点出来的全屏只铺满网页这一栏，不占用户的屏幕；用户点的占满屏幕，会话 AI 手里的控制就此放下。
        chromiumView.fullscreenChanged = { [weak self, weak group, weak chromiumView] full in
            guard let self, let group, let chromiumView else { return }
            BrowserTheater.follow(chromiumView, full: full && !self.agentControl.isTouching(group))
            self.agentControl.validateTarget(group)
        }
        chromiumView.closedByPage = { [weak self, weak group] in
            guard let self, let group else { return }
            self.closeFromPage(tab.id, in: group)
        }
        let runtime = MacBrowserTabRuntime(id: tab.id, webView: web,
                                           page: ChromiumPage(view: chromiumView, profile: profile),
                                           accounts: accounts)
        #else
        let runtime = MacBrowserTabRuntime(id: tab.id, webView: web, accounts: accounts)
        #endif
        group.tabs[tab.id] = runtime
        // 缩放是用户设置，建页时就该恢复；WebKit 上面已赋过，Chromium 要单独设。
        if runtime.page.pageZoom != tab.zoom { runtime.page.pageZoom = tab.zoom }
        runtime.login.onChange = { [weak self, weak group] in
            guard let self, let group, self.isCurrent(group) else { return }
            self.updateTenantControls()
        }
        #if TOWER_CHROMIUM
        installKernelCallbacks(runtime, in: group)
        if let url = tab.url { runtime.page.load(url) }
        #else
        observe(runtime, in: group)
        // WebKit 会为 createWebViewWith 返回的窗口装入请求，不能在此重复 load。
        if configuration == nil, let url = tab.url {
            runtime.currentNavigation = web.load(URLRequest(url: url))
        }
        #endif
        return runtime
    }

    /// Chromium 没有 WKWebView 委托，状态、加载态、新窗口全靠适配层回调。
    /// 只由 `#if TOWER_CHROMIUM` 分支调用；测试直接调用它来单独验证这套时序。
    func installKernelCallbacks(_ runtime: MacBrowserTabRuntime, in group: MacBrowserRuntimeGroup) {
        runtime.page.onStateChange = { [weak self, weak group, weak runtime] in
            guard let self, let group, let runtime, group.tabs[runtime.id] === runtime else { return }
            // 统一走 record：标题为空表示「内核还没报」，不能当成清空。
            _ = self.record(runtime, in: group)
            #if TOWER_CHROMIUM
            self.agentControl.validateTarget(group)
            if group.asked?.tab == runtime.id, group.asked?.url != runtime.page.url { group.asked = nil }
            #endif
            if self.isCurrent(group), group.state.selectedID == runtime.id {
                self.updateNavigation()
                self.loginURLDidChange(in: runtime, group: group)
            }
        }
        runtime.page.onLoadChange = { [weak self, weak group, weak runtime] loading in
            guard let self, let group, let runtime, group.tabs[runtime.id] === runtime else { return }
            if loading {
                #if TOWER_CHROMIUM
                if group.state.selectedID == runtime.id { self.agentControl.loading(group) }
                #endif
                // 与 WebKit 的 didStartProvisionalNavigation 对齐：初始空白页把页面视图藏了，
                // 开始导航就该放出来。Chromium 没有委托回调，不在这里放就一直是隐藏的。
                // 这是独立的小修，不是「加载成功却整片黑」的成因（关掉 GPU 合成后藏不藏都出像素）。
                runtime.page.pageView.isHidden = false
                self.beginLoginNavigation(in: runtime, reusingArmedIntent: true)
            }
            else { self.finishNavigation(of: runtime, in: group) }
        }
        // 失败与取消要分开：取消不打扰用户，失败要撤销登录票并给提示，与 WebKit 委托同语义。
        runtime.page.onLoadError = { [weak self, weak group, weak runtime] text, provisional, cancelled in
            guard let self, let group, let runtime, group.tabs[runtime.id] === runtime else { return }
            // 撤票条件只有一个：这次导航没成。取消也算没成——否则票会留到下一次普通导航。
            runtime.revokeLoginIntent()
            guard provisional, !cancelled,
                  self.isCurrent(group), runtime.id == self.currentTabID else {
                self.renderLoginStatus(); return
            }
            self.showHint("网页加载失败：\(text)")
            self.renderLoginStatus()
        }
        // 只给网址、另开标签的情形（Command 点链接）放后台；网页自己开的新窗口走 hostPopup。
        runtime.page.onPopupRequest = { [weak self, weak group] url in
            guard let self, let group, BrowserURL.allows(url) else { return }
            self.newTab(in: group, url: BrowserURL.webURL(url.absoluteString), select: false)
        }
    }

    /// 一次导航收尾：记状态、刷新导航条、探测登录。WebKit 走 didFinish，Chromium 走加载态归零。
    /// binding 非空时要求它就是当前绑定的那次导航，旧导航的迟到回调不能提前收尾。
    func finishNavigation(of runtime: MacBrowserTabRuntime, in group: MacBrowserRuntimeGroup,
                          ifBoundTo binding: WKNavigation? = nil) {
        if let binding, runtime.currentNavigation !== binding { return }
        let changed = record(runtime, in: group)
        if isCurrent(group) {
            updateNavigation(refreshTabs: changed)
            if runtime.id == currentTabID, runtime.page.url != nil { hideHint() }
        }
        guard !runtime.navigationFinished else { return }
        runtime.navigationFinished = true
        runtime.armedLoadPending = false
        runtime.observedLoginURL = runtime.page.url
        inspectLoginState(in: runtime, group: group)
    }

    private func observe(_ runtime: MacBrowserTabRuntime, in group: MacBrowserRuntimeGroup) {
        let changed: () -> Void = { [weak self, weak group, weak runtime] in
            DispatchQueue.main.async {
                guard let self, let group, let runtime, group.tabs[runtime.id] === runtime else { return }
                self.loginURLDidChange(in: runtime, group: group)
                if self.record(runtime, in: group), self.isCurrent(group) { self.updateNavigation() }
            }
        }
        let navigated: () -> Void = { [weak self, weak group, weak runtime] in
            DispatchQueue.main.async {
                guard let self, let group, let runtime, group.tabs[runtime.id] === runtime,
                      self.isCurrent(group), group.state.selectedID == runtime.id else { return }
                self.updateNavigation(refreshTabs: false)
            }
        }
        let web = runtime.webView
        runtime.observations = [web.observe(\.url) { _, _ in changed() },
                                web.observe(\.title) { _, _ in changed() },
                                web.observe(\.canGoBack) { _, _ in navigated() },
                                web.observe(\.canGoForward) { _, _ in navigated() }]
    }

    func context(for web: WKWebView) -> (MacBrowserRuntimeGroup, MacBrowserTabRuntime)? {
        for group in groups.values {
            if let runtime = group.tabs.values.first(where: { $0.webView === web }) { return (group, runtime) }
        }
        return nil
    }

    @discardableResult
    func record(_ runtime: MacBrowserTabRuntime, in group: MacBrowserRuntimeGroup, persist: Bool = true) -> Bool {
        let previous = group.state
        let wasPending = group.pendingPaneMigration
        // 走适配层：Chromium 下 WKWebView 只是个空壳，读它的 url/title 会把标签清空。
        let page = runtime.page
        if page.url != nil { group.pendingPaneMigration = false }
        let url = page.url.flatMap { BrowserURL.webURL($0.absoluteString) }
        // 标题取内核真值：空串在 WebKit 语义里是「文档确实没标题」，要照实清掉。
        group.state.update(runtime.id, url: url, title: page.title ?? "", zoom: page.pageZoom)
        if page.url?.absoluteString == "about:blank" { group.state.clearURL(runtime.id) }
        guard previous != group.state || wasPending != group.pendingPaneMigration else { return false }
        if persist { rememberGroup(group) }
        return true
    }

    func rememberGroup(_ group: MacBrowserRuntimeGroup) {
        guard !group.pendingPaneMigration else { return }
        #if TOWER_CHROMIUM
        let state = agentControl.scrubbed(group.state, group.company)
        #else
        let state = group.state
        #endif
        tabStore.save(state, for: group.company, pane: group.pane)
        guard let url = state.current.url else { return }
        if let company = group.company {
            if tenants.url(for: company) != url { tenants.remember(url, for: company) }
        } else if let pane = group.pane, store.url(for: pane) != url { store.remember(url, for: pane) }
    }
}
