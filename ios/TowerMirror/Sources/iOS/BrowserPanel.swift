import UIKit
import WebKit

/// 外站独立容器：绝不复用主 WebView 的 configuration、脚本或 tower handler。
final class BrowserPanel: UIViewController, WKNavigationDelegate, WKUIDelegate {
    let store: BrowserStore
    private(set) var pane: String?
    private(set) var webView = BrowserPanel.makeWebView()
    private(set) lazy var controls = BrowserControls(close: { [weak self] in self?.onClose?() })
    private let hint = UILabel()
    private var observations: [NSKeyValueObservation] = []
    var bookmarkFile = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("TowerDipityBookmarkBar.json")
    private var importedBookmarks: [ChromeBookmarkNode] = []
    var onClose: (() -> Void)?

    init(store: BrowserStore) {
        self.store = store
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { fatalError() }

    static func makeWebView() -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.userContentController = WKUserContentController()
        configuration.websiteDataStore = .default()  // 持久登录态；主镜像配置保持原样。
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.allowsBackForwardNavigationGestures = true
        #if targetEnvironment(macCatalyst)
        view.pageZoom = 1 / 0.77  // Catalyst 整体缩到 77%，网页按 100% 显示才不嫌字小
        #endif
        return view
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        controls.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(controls)
        NSLayoutConstraint.activate([
            controls.topAnchor.constraint(equalTo: view.topAnchor),
            controls.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            controls.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ])
        hint.textAlignment = .center
        hint.numberOfLines = 0
        hint.font = .preferredFont(forTextStyle: .body)
        hint.textColor = .secondaryLabel
        hint.isUserInteractionEnabled = false
        configureActions()
        installWebView()
    }

    private func configureActions() {
        controls.submit = { [weak self] text in
            guard let url = BrowserURL.resolve(text) else {
                self?.showHint("只支持 http / https 网址")
                return
            }
            self?.open(url)
        }
        controls.visit = { [weak self] in self?.open($0) }
        controls.remove = { [weak self] url in
            self?.store.removeFavorite(url)
            self?.refreshFavorites()
        }
        controls.back.addAction(UIAction { [weak self] _ in self?.webView.goBack() }, for: .touchUpInside)
        controls.forward.addAction(UIAction { [weak self] _ in self?.webView.goForward() }, for: .touchUpInside)
        controls.reload.addAction(UIAction { [weak self] _ in self?.webView.reload() }, for: .touchUpInside)
        controls.external.addAction(UIAction { [weak self] _ in
            guard let url = self?.webView.url, BrowserURL.webURL(url.absoluteString) != nil else { return }
            UIApplication.shared.open(url)
        }, for: .touchUpInside)
        controls.add.addAction(UIAction { [weak self] _ in
            guard let self, let url = webView.url else { return }
            store.addFavorite(url, title: webView.title)
            refreshFavorites()
        }, for: .touchUpInside)
    }

    private func installWebView() {
        webView.translatesAutoresizingMaskIntoConstraints = false
        webView.navigationDelegate = self
        webView.uiDelegate = self
        view.insertSubview(webView, belowSubview: controls)
        NSLayoutConstraint.activate([
            webView.topAnchor.constraint(equalTo: controls.bottomAnchor),
            webView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            webView.bottomAnchor.constraint(equalTo: view.bottomAnchor),
        ])
        hint.translatesAutoresizingMaskIntoConstraints = false
        view.insertSubview(hint, aboveSubview: webView)
        NSLayoutConstraint.activate([
            hint.centerXAnchor.constraint(equalTo: webView.centerXAnchor),
            hint.centerYAnchor.constraint(equalTo: webView.centerYAnchor),
            hint.widthAnchor.constraint(lessThanOrEqualTo: webView.widthAnchor, constant: -24),
        ])
        observations = [webView.observe(\.url) { [weak self] web, _ in
            DispatchQueue.main.async { [weak self, weak web] in
                guard let self, let web, self.webView === web else { return }
                self.updateNavigation()
                if let url = web.url, let pane = self.pane { self.store.remember(url, for: pane) }
            }
        }, webView.observe(\.canGoBack) { [weak self] _, _ in
            DispatchQueue.main.async { self?.updateNavigation() }
        }, webView.observe(\.canGoForward) { [weak self] _, _ in
            DispatchQueue.main.async { self?.updateNavigation() }
        }]
        refreshFavorites()
        updateNavigation()
        showBlankPage()
    }

    func switchPane(_ newPane: String?) {
        loadViewIfNeeded()
        guard pane != newPane else { return }
        pane = newPane
        observations.removeAll()
        webView.stopLoading()
        webView.navigationDelegate = nil
        webView.uiDelegate = nil
        hint.removeFromSuperview()
        webView.removeFromSuperview()
        webView = Self.makeWebView()  // 清掉前一会话的历史和未完成导航，不清登录 cookie。
        installWebView()
        if let newPane, let url = store.url(for: newPane) { open(url) }
    }

    func open(_ url: URL) {
        guard BrowserURL.webURL(url.absoluteString) != nil else { return }
        loadViewIfNeeded()
        controls.address.text = url.absoluteString
        webView.load(URLRequest(url: url))
    }

    private func showBlankPage() {
        webView.isHidden = true
        showHint("输入网址或搜索关键词\n也可以从常用站打开")
    }

    func reloadBookmarkBar() {
        if let data = try? Data(contentsOf: bookmarkFile),
           let root = try? JSONDecoder().decode(ChromeBookmarkNode.self, from: data) {
            importedBookmarks = root.children ?? []
        } else {
            importedBookmarks = []
        }
        refreshFavorites()
    }

    private func refreshFavorites() { controls.showFavorites(store.favorites, imported: importedBookmarks) }

    private func updateNavigation() {
        if !controls.address.isFirstResponder {
            controls.address.text = webView.url.flatMap { $0.absoluteString == "about:blank" ? nil : $0.absoluteString }
        }
        controls.back.isEnabled = webView.canGoBack
        controls.forward.isEnabled = webView.canGoForward
        let hasURL = webView.url.flatMap { BrowserURL.webURL($0.absoluteString) } != nil
        controls.external.isEnabled = hasURL
        controls.add.isEnabled = hasURL
    }

    private func showHint(_ text: String) { hint.text = text; hint.isHidden = false }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, BrowserURL.allows(url) else { return decisionHandler(.cancel) }
        if action.targetFrame == nil {
            decisionHandler(.cancel)
            webView.load(action.request)  // target=_blank 留在面板，不创建带桥接的新窗口。
        } else { decisionHandler(.allow) }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let allowed = response.response.url.map(BrowserURL.allows) ?? false
        decisionHandler(allowed ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url, BrowserURL.allows(url) { webView.load(action.request) }
        return nil
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        guard webView === self.webView else { return }
        if webView.url?.absoluteString == "about:blank" { showBlankPage(); return }
        webView.isHidden = false
        hint.isHidden = true
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard webView === self.webView else { return }
        if webView.url?.absoluteString == "about:blank" { showBlankPage() }
        updateNavigation()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { showHint("网页加载失败：\(error.localizedDescription)") }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { webView.reload() }
}
