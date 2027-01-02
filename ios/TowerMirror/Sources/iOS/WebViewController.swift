import SwiftUI
import UIKit
import WebKit

final class WebViewController: UIViewController {
    let model: AppModel
    let webView: WKWebView
    let bridge: BridgeHandler
    let browserStore = BrowserStore()
    lazy var browser = BrowserPanel(store: browserStore)
    lazy var sessionFiles = SessionFilePresenter(host: self)
    let divider = UIView()
    var phoneBrowserExpanded = false
    var phoneChatFloating = false
    var expandedPhonePanes: [String: Bool] = [:]  // 全屏会话及其浮窗开关
    let browserDockButton = UIButton(type: .system)
    var browserDocked = false
    weak var tapPaneWebView: WKWebView?
    lazy var conversationTap = UITapGestureRecognizer(target: self, action: #selector(dockBrowser))
    var browserVisible = false
    var browserPanes = Set<String>()  // 打开过浏览器的会话；切走就藏，切回来再显示
    let progressBar = UIProgressView(progressViewStyle: .bar)
    let spinner = UIActivityIndicatorView(style: .large)
    let refresh = UIRefreshControl()
    var base: URL?
    var lastTick = 0
    var observers: [NSKeyValueObservation] = []
    lazy var voice = VoiceBridge(host: self)
    var showBar: DispatchWorkItem?  // 加载超过 0.3 秒才露进度条，快的切换不闪

    @MainActor init(model: AppModel) {
        self.model = model
        let cfg = WKWebViewConfiguration()
        cfg.applicationNameForUserAgent = "TowerApp/1.0"
        cfg.allowsInlineMediaPlayback = true
        cfg.mediaTypesRequiringUserActionForPlayback = []  // 语音回答是过几秒才念的，等不到点击
        let ucc = cfg.userContentController
        ucc.addUserScript(WKUserScript(source: WebScripts.all, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        // 正文链接放开长按（全局 a 仍关），菜单由 WKUIDelegate 的 contextMenuConfiguration 接。
        ucc.addUserScript(WKUserScript(source: LinkMenu.calloutScript, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        bridge = BridgeHandler(onSettings: { [weak model] in model?.showSettings = true })
        bridge.onHaptic = { Haptics.fire($0) }
        ucc.add(bridge, name: "tower")
        webView = WKWebView(frame: .zero, configuration: cfg)
        super.init(nibName: nil, bundle: nil)
        ucc.addScriptMessageHandler(voice, contentWorld: .page, name: VoiceBridge.name)
        bridge.onBrowser = { [weak self] body, frame in self?.handleBrowser(body, frame: frame) }
        bridge.onOther = { [weak self] type, frame in if let self { Extras.current.page(.message(type, frame), on: self) } }
        bridge.onCopy = { [weak self] body, frame in self?.handleCopy(body, frame: frame) }
        bridge.onAppInfo = { [weak self] body, frame in self?.handleAppInfo(body, frame: frame) }
        model.pageLoaded = false
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidLoad() {
        super.viewDidLoad()
        let bg = UIColor.systemBackground
        view.backgroundColor = bg
        webView.frame = view.bounds
        webView.isOpaque = false
        webView.backgroundColor = bg
        webView.underPageBackgroundColor = bg
        webView.allowsLinkPreview = true  // 长按正文链接出原生上下文菜单（见 contextMenuConfigurationFor）
        webView.allowsBackForwardNavigationGestures = true
        webView.navigationDelegate = self
        webView.uiDelegate = self
        let sv = webView.scrollView
        sv.backgroundColor = bg
        sv.contentInsetAdjustmentBehavior = .never
        sv.keyboardDismissMode = .interactive
        refresh.addTarget(self, action: #selector(reloadPage), for: .valueChanged)
        sv.refreshControl = refresh
        view.addSubview(webView)
        setupBrowser()
        registerForTraitChanges([UITraitHorizontalSizeClass.self]) { (controller: WebViewController, _: UITraitCollection) in
            controller.view.setNeedsLayout()
        }
        NotificationCenter.default.addObserver(self, selector: #selector(cameForward),
                                               name: UIApplication.didBecomeActiveNotification, object: nil)
        setupOverlays()
        voice.attach(to: view)
        observe()
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        layoutBrowser()
    }

    private func setupOverlays() {
        progressBar.translatesAutoresizingMaskIntoConstraints = false
        progressBar.isHidden = true
        progressBar.progressTintColor = UIColor.secondaryLabel.withAlphaComponent(0.5)  // 细灰线，不用系统蓝
        progressBar.trackTintColor = .clear
        spinner.translatesAutoresizingMaskIntoConstraints = false
        spinner.startAnimating()
        view.addSubview(progressBar)
        view.addSubview(spinner)
        NSLayoutConstraint.activate([
            progressBar.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            progressBar.leadingAnchor.constraint(equalTo: webView.leadingAnchor),
            progressBar.trailingAnchor.constraint(equalTo: webView.trailingAnchor),
            spinner.centerXAnchor.constraint(equalTo: webView.centerXAnchor),
            spinner.centerYAnchor.constraint(equalTo: view.centerYAnchor),
        ])
    }

    private func progress(_ p: Double) {
        progressBar.progress = Float(p)
        if p >= 1 {
            showBar?.cancel()
            showBar = nil
            progressBar.isHidden = true
        } else if showBar == nil && progressBar.isHidden {
            let item = DispatchWorkItem { [weak self] in self?.progressBar.isHidden = false }
            showBar = item
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3, execute: item)
        }
    }

    private func observe() {
        NotificationCenter.default.addObserver(forName: UIResponder.keyboardDidHideNotification, object: nil, queue: .main) { [weak self] _ in
            guard let sv = self?.webView.scrollView else { return }
            sv.contentInset = .zero  // 键盘收起后复位，避免残留偏移让点击与视觉错位
            sv.verticalScrollIndicatorInsets = .zero
            sv.setContentOffset(.zero, animated: false)
        }
        observers = [
            webView.observe(\.estimatedProgress) { [weak self] w, _ in
                DispatchQueue.main.async {
                    self?.progress(w.estimatedProgress)
                }
            },
            webView.observe(\.url) { [weak self] w, _ in
                DispatchQueue.main.async {
                    self?.followBrowserPane()
                }
            },
        ]
    }

    private var servers: [URL] { model.settings.candidateURLs + [base].compactMap { $0 } }

    // MARK: 地址同步（SwiftUI 调用）

    func sync(base newBase: URL, tick: Int) {
        if base != newBase {
            let path = webView.url.flatMap { LinkPolicy.classify($0, servers: servers) == .inApp ? LinkPolicy.pathAndQuery($0) : nil }
            base = newBase
            lastTick = tick
            load(path: model.takePendingPath() ?? path ?? model.settings.lastPath, on: newBase)
        } else if tick != lastTick {
            lastTick = tick
            if let p = model.takePendingPath() { load(path: p, on: newBase) }
            else if webView.url == nil { load(path: model.settings.lastPath, on: newBase) } else { reloadWithToken(on: newBase) }
        }
    }

    private func reloadWithToken(on base: URL) {
        let target = webView.url ?? base
        PublicTunnel.inject(token: model.settings.tunnelToken, for: target, into: webView.configuration.websiteDataStore.httpCookieStore) { [weak self] in
            self?.webView.reload()
        }
    }

    private func load(path: String, on base: URL) {
        let url = URL(string: path.hasPrefix("/") ? path : "/" + path, relativeTo: base)?.absoluteURL ?? base
        // 公网隧道地址：先把令牌 cookie 注入再加载，首个请求就带上；其余地址原样加载。
        PublicTunnel.inject(token: model.settings.tunnelToken, for: url, into: webView.configuration.websiteDataStore.httpCookieStore) { [weak self] in
            self?.webView.load(URLRequest(url: url))
        }
    }

    // MARK: 动作与快捷键

    @objc func cameForward() { Extras.current.page(.foreground, on: self) }
    @objc func reloadPage() {
        if let base { reloadWithToken(on: base) } else { webView.reload() }
    }
    @objc func goBack() { webView.goBack() }
    @objc func goForward() { webView.goForward() }
    @objc func openSettings() { model.showSettings = true }
    /// ⌘P 在 Catalyst 会被系统「打印」截走，原生接住后交给网页的会话搜索框
    @objc func openPalette() { webView.evaluateJavaScript("window.tnPalette&&window.tnPalette()", completionHandler: nil) }

    override var keyCommands: [UIKeyCommand]? {
        func cmd(_ title: String, _ sel: Selector, _ key: String) -> UIKeyCommand {
            let c = UIKeyCommand(title: title, action: sel, input: key, modifierFlags: .command)
            c.wantsPriorityOverSystemBehavior = true
            return c
        }
        let browserKey = UIKeyCommand(title: "开关浏览器", action: #selector(toggleBrowser),
                                      input: "b", modifierFlags: [.command, .shift])
        browserKey.wantsPriorityOverSystemBehavior = true
        return [browserKey, cmd("刷新", #selector(reloadPage), "r"), cmd("返回", #selector(goBack), "["),
                cmd("前进", #selector(goForward), "]"), cmd("设置", #selector(openSettings), ","),
                cmd("搜索会话", #selector(openPalette), "p")]
    }
}
