import AppKit
import WebKit

final class MacWebController: NSViewController {
    let model: AppModel
    let webView: WKWebView
    let attachments = MacSessionAttachments()
    let bridge: BridgeHandler
    let fileDropRecovery: MacFileDropAccessRecovery
    var dropImport: MacDropImportBridge { fileDropRecovery.dropImport }
    var pasteboard = NSPasteboard.general
    let splitController = NSSplitViewController()
    let sessionFloat = MacSessionFloat()
    #if TOWER_CHROMIUM
    let activityBridge = BrowserActivityBridge()
    #endif
    let mainContent = NSViewController()
    lazy var mainItem = NSSplitViewItem(viewController: mainContent)
    let browserStore: BrowserStore
    lazy var browser = MacBrowserPanel(store: browserStore)
    lazy var browserItem = NSSplitViewItem(viewController: browser)
    lazy var browserMinimumWidth = view.widthAnchor.constraint(greaterThanOrEqualToConstant: BrowserLayout.macFullWidthThreshold)
    var browserVisible = false
    var browserFullWindow = false
    /// 显式全屏切换：nil = 跟宽度阈值，true = 用户点了全屏。关闭/Esc 清回 nil。
    var browserFullWindowOverride: Bool?
    var browserPanes = Set<String>()
    /// 用户自己收起右侧的会话。
    var browserDismissed = Set<String>()
    var restoringBrowserWidth = false
    var resizeObserver: NSObjectProtocol?
    var browserKeyMonitor: Any?
    var prepareBrowserForOpen: ((URL?) -> Void)?
    var browserPreparationGeneration = 0
    var browserPreparationPane: String?
    let browserFindBar = MacBrowserFindBar()
    let progressBar = NSProgressIndicator()
    let spinner = NSProgressIndicator()
    var base: URL?
    var lastTick = 0
    private var reopenReloadPending = false
    private var closeObserver: NSObjectProtocol?
    private var fullScreenObservers: [NSObjectProtocol] = []
    private weak var observedWindow: NSWindow?
    var lastWindowTheme: ThemeTokens?
    var showBar: DispatchWorkItem?
    private var observers: [NSKeyValueObservation] = []

    @MainActor init(model: AppModel, browserPanel: MacBrowserPanel? = nil) {
        self.model = model
        browserStore = browserPanel?.store ?? BrowserStore()
        let configuration = WKWebViewConfiguration()
        configuration.applicationNameForUserAgent = "TowerApp/1.0"
        configuration.userContentController.addUserScript(WKUserScript(
            source: WebScripts.all, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        configuration.userContentController.addUserScript(MacMirrorTypography.script)
        configuration.userContentController.addUserScript(MacWindowTitleBar.script)
        // 附件点击需要在 /steward 嵌的同源会话子帧里也生效，所以按帧注入到受保护的 content world。
        configuration.userContentController.addUserScript(MacSessionAttachments.userScript)
        // 主题上报只注入镜网页（租户页在 MacBrowserPanel.makeWebView 另建 configuration，结构上无此 handler）。
        configuration.userContentController.addUserScript(WKUserScript(
            source: WebScripts.theme, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        bridge = BridgeHandler(onSettings: { [weak model] in model?.showSettings = true })
        configuration.userContentController.add(bridge, name: "tower")
        fileDropRecovery = MacFileDropAccessRecovery()
        // 导入与授权恢复共用一个 handler（`towerFileAccess`），按 op 分流，不新增消息名。
        configuration.userContentController.add(fileDropRecovery, name: "towerFileAccess")
        configuration.userContentController.add(attachments, contentWorld: MacSessionAttachments.world,
                                                name: MacSessionAttachments.handler)
        #if TOWER_CHROMIUM
        activityBridge.install(in: configuration.userContentController)
        #endif
        webView = MacDropProbeWebView(frame: .zero, configuration: configuration)
        super.init(nibName: nil, bundle: nil)
        if let browserPanel { browser = browserPanel }
        attachments.controller = self
        fileDropRecovery.webView = webView
        fileDropRecovery.servers = { [weak self] in self?.servers ?? [] }
        fileDropRecovery.dropImport.webView = webView
        fileDropRecovery.dropImport.servers = { [weak self] in self?.servers ?? [] }
        (webView as? MacDropProbeWebView)?.onFileDrop = { [weak recovery = fileDropRecovery, weak view = webView] pasteboard in
            recovery?.capture(pasteboard, document: view?.url)
#if TOWER_DROP_DIR_PROBE
            MacDropDirectoryProbe.shared.capture(pasteboard)
#endif
        }
        bridge.allowsMessage = { [weak self] frame in
            guard let self else { return false }
            return CopyMessage.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                                      current: webView.url, servers: servers)
        }
        bridge.onBrowser = { [weak self] body, frame in self?.handleBrowser(body, frame: frame) }
        bridge.onCopy = { [weak self] body, frame in self?.handleCopy(body, frame: frame) }
        bridge.onTheme = { [weak self] body, frame in self?.handleTheme(body, frame: frame) }
        bridge.onMenuBar = { [weak self] body, frame in self?.handleMenuBar(body, frame: frame) }
        bridge.onAppInfo = { [weak self] body, frame in self?.handleAppInfo(body, frame: frame) }
        bridge.onShortcuts = { [weak model] body, frame in
            guard frame.isMainFrame, let model, let keys = body["keys"] as? [String: [String]],
                  let recording = body["recording"] as? Bool, keys.count <= 32,
                  keys.values.allSatisfy({ $0.count <= 2 && $0.allSatisfy { $0.count <= 20 } }) else { return }
            if model.shortcutKeys != keys { model.shortcutKeys = keys }
            if model.recordingShortcut != recording { model.recordingShortcut = recording }
        }
        bridge.onWindowDrag = { [weak self] frame in
            guard frame.isMainFrame, let window = self?.viewIfLoaded?.window,
                  let event = NSApp.currentEvent, event.type == .leftMouseDown else { return }
            window.performDrag(with: event)
        }
        bridge.onWindowZoom = { [weak self] frame in
            guard frame.isMainFrame, let window = self?.viewIfLoaded?.window else { return }
            MacWindow.performDoubleClickAction(on: window)
        }
        model.pageLoaded = false
    }

    required init?(coder: NSCoder) { fatalError() }

    deinit {
        if let closeObserver { NotificationCenter.default.removeObserver(closeObserver) }
        fullScreenObservers.forEach { NotificationCenter.default.removeObserver($0) }
        Task { @MainActor [fileDropRecovery] in fileDropRecovery.invalidate() }
        if let resizeObserver { NotificationCenter.default.removeObserver(resizeObserver) }
        if let browserKeyMonitor { NSEvent.removeMonitor(browserKeyMonitor) }
    }

    override func loadView() { view = NSView() }

    override func viewDidLayout() {
        super.viewDidLayout()
        updateBrowserPresentation()
        restoreBrowserFocusAfterLayout()
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        setupBrowser()
        webView.navigationDelegate = self
        webView.uiDelegate = self
        DesktopVoiceBall.shared.page = webView
        webView.allowsBackForwardNavigationGestures = true
        webView.allowsLinkPreview = false
        webView.underPageBackgroundColor = .windowBackgroundColor
        webView.translatesAutoresizingMaskIntoConstraints = false
        sessionFloat.install(in: self)
        sessionFloat.surface.addSubview(webView)
        #if TOWER_CHROMIUM
        activityBridge.attach(self)
        #endif
        NSLayoutConstraint.activate([
            webView.topAnchor.constraint(equalTo: sessionFloat.surface.topAnchor),
            webView.bottomAnchor.constraint(equalTo: sessionFloat.surface.bottomAnchor),
            webView.leadingAnchor.constraint(equalTo: sessionFloat.surface.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: sessionFloat.surface.trailingAnchor),
        ])
        setupOverlays()
        observe()
    }

    override func viewWillAppear() {
        super.viewWillAppear()
        observeWindowClose()
        // 关窗口时收回了会话对网页的控制。重新打开不一定整页重载，网址也可能没变，在这里接回来。
        followBrowserPane(webView.url)
        guard reopenReloadPending else { return }
        reopenReloadPending = false
        reloadAfterReopen()
    }

    /// SwiftUI 首次 viewWillAppear 时 window 可能还没绑定，所以 viewDidAppear 再兜一次；只认本窗口。
    private func observeWindowClose() {
        guard let window = viewIfLoaded?.window, observedWindow !== window else { return }
        if let closeObserver { NotificationCenter.default.removeObserver(closeObserver) }
        fullScreenObservers.forEach { NotificationCenter.default.removeObserver($0) }
        observedWindow = window
        closeObserver = NotificationCenter.default.addObserver(
            forName: NSWindow.willCloseNotification, object: window, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                #if TOWER_CHROMIUM
                self?.browser.agentControl.revoke()
                #endif
                self?.reopenReloadPending = true
            }
        }
        fullScreenObservers = [
            NotificationCenter.default.addObserver(
                forName: NSWindow.willEnterFullScreenNotification, object: window, queue: .main
            ) { [weak self] _ in
                MainActor.assumeIsolated { self?.syncWindowFullScreenState(true) }
            },
            NotificationCenter.default.addObserver(
                forName: NSWindow.didExitFullScreenNotification, object: window, queue: .main
            ) { [weak self] _ in
                MainActor.assumeIsolated { self?.syncWindowFullScreenState(false) }
            },
        ]
        syncWindowFullScreenState(window.styleMask.contains(.fullScreen))
        if let lastWindowTheme { applyWindowTheme(lastWindowTheme) }
    }

    func syncWindowFullScreenState(_ isFullScreen: Bool) {
        if let url = webView.url, trustedMirror(url) {
            webView.evaluateJavaScript("document.documentElement.classList.toggle('mac-fullscreen', \(isFullScreen));")
        }
        browser.controls.trafficLightInset = (browserFullWindow && !isFullScreen) ? MacWindow.trafficLightLeadingInset : 0
    }

    private func reloadAfterReopen() {
        guard let target = base ?? model.serverURL else { return }
        lastTick = model.reloadTick
        if let path = takePendingPath() { load(path: path, on: target) }
        else { hardLoad(path: model.settings.lastPath, on: target) }
    }

    private func takePendingPath() -> String? {
        guard let path = model.takePendingPath() else { return nil }
        reopenReloadPending = false
        return path
    }

    override func viewWillDisappear() {
        super.viewWillDisappear()
        sessionFloat.hostHidden = true
        sessionFloat.dismiss()
    }

    override func viewDidAppear() {
        super.viewDidAppear()
        observeWindowClose()
        sessionFloat.hostHidden = false
        sessionFloat.refresh()
    }

    private func setupOverlays() {
        progressBar.style = .bar
        progressBar.isIndeterminate = false
        progressBar.maxValue = 1
        progressBar.isHidden = true
        spinner.style = .spinning
        spinner.controlSize = .large
        spinner.isDisplayedWhenStopped = false
        spinner.startAnimation(nil)
        for overlay in [progressBar, spinner] {
            overlay.translatesAutoresizingMaskIntoConstraints = false
            sessionFloat.surface.addSubview(overlay)
        }
        NSLayoutConstraint.activate([
            progressBar.topAnchor.constraint(equalTo: webView.topAnchor),
            progressBar.leadingAnchor.constraint(equalTo: webView.leadingAnchor),
            progressBar.trailingAnchor.constraint(equalTo: webView.trailingAnchor),
            progressBar.heightAnchor.constraint(equalToConstant: 2),
            spinner.centerXAnchor.constraint(equalTo: webView.centerXAnchor),
            spinner.centerYAnchor.constraint(equalTo: webView.centerYAnchor),
        ])
    }

    private func observe() {
        observers = [
            webView.observe(\.estimatedProgress) { [weak self] webView, _ in
                DispatchQueue.main.async { self?.progress(webView.estimatedProgress) }
            },
            webView.observe(\.url) { [weak self] webView, _ in
                DispatchQueue.main.async {
                    self?.followBrowserPane(webView.url)
                    self?.fileDropRecovery.documentChanged(to: webView.url)
                    self?.resetThemeIfLeftMirror(webView.url)
                    DesktopVoiceBall.shared.refresh()
                }
            },
        ]
    }

    private func progress(_ value: Double) {
        progressBar.doubleValue = value
        if value >= 1 { hideProgress() }
        else if showBar == nil && progressBar.isHidden {
            let item = DispatchWorkItem { [weak self] in self?.progressBar.isHidden = false }
            showBar = item
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3, execute: item)
        }
    }

    func hideProgress() {
        showBar?.cancel()
        showBar = nil
        progressBar.isHidden = true
    }

    var servers: [URL] { model.settings.candidateURLs + [base].compactMap { $0 } }

    // MARK: 地址同步（SwiftUI 调用）

    func sync(base newBase: URL, tick: Int) {
        _ = view  // 先装好 delegate 和加载反馈，再发起请求
        if base != newBase {
            let path = webView.url.flatMap {
                LinkPolicy.classify($0, servers: servers) == .inApp ? LinkPolicy.pathAndQuery($0) : nil
            }
            base = newBase
            lastTick = tick
            load(path: takePendingPath() ?? path ?? model.settings.lastPath, on: newBase)
        } else if tick != lastTick {
            lastTick = tick
            if let path = takePendingPath() { load(path: path, on: newBase) }
            else if webView.url == nil { load(path: model.settings.lastPath, on: newBase) }
            else { webView.reload() }
        }
    }

    func load(path: String, on base: URL) {
        let normalized = path.hasPrefix("/") ? path : "/" + path
        guard !webView.isLoading else { return hardLoad(path: normalized, on: base) }
        if Self.canUseSPANavigation(currentURL: webView.url, targetPath: normalized, base: base),
           let script = Self.spaNavigateScript(for: normalized) {
            webView.evaluateJavaScript(script) { [weak self] result, error in
                guard let self else { return }
                if error == nil, (result as? Bool) == true { return }
                self.hardLoad(path: normalized, on: base)
            }
            return
        }
        hardLoad(path: normalized, on: base)
    }

    private func hardLoad(path: String, on base: URL) {
        let url = URL(string: path, relativeTo: base)?.absoluteURL ?? base
        webView.load(URLRequest(url: url))
    }

    /// 仅当当前页已在同源 `/s` 会话视图且目标也是 `/s` 或 `/s/...` 时走前端 SPA 秒切，避免整页重载。
    static func canUseSPANavigation(currentURL: URL?, targetPath: String, base: URL) -> Bool {
        guard let currentURL,
              currentURL.scheme == base.scheme,
              currentURL.host == base.host,
              currentURL.port == base.port else { return false }
        let cur = currentURL.path
        let curIsSession = cur == "/s" || cur.hasPrefix("/s/")
        let targetBase = targetPath.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false).first.map(String.init) ?? targetPath
        let targetIsSession = targetBase == "/s" || targetBase.hasPrefix("/s/")
        return curIsSession && targetIsSession
    }

    /// 借助 `mirror_ui_ctl.py` 既有的 `popstate -> go()` 监听做局部切换，不改后端。
    static func spaNavigateScript(for path: String) -> String? {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .withoutEscapingSlashes
        guard let data = try? encoder.encode(path),
              let literal = String(data: data, encoding: .utf8) else { return nil }
        return """
        (function(p){
          if (!document.getElementById("main")) return false;
          if ((location.pathname + location.search) === p) return true;
          history.pushState(null, "", p);
          window.dispatchEvent(new PopStateEvent("popstate"));
          return true;
        })(\(literal));
        """
    }
}
