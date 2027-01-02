import AppKit
import WebKit

/// 当前构建实际编进去的内核标识。桥接层（ChromiumPilot）无论内核与否都会链接进包，
/// 只看桥接符号无法区分「真的走 Chromium」和「挂着 WebKit 壳」，构建自检以它为准。
enum BrowserKernel {
    static let active: String = {
        #if TOWER_CHROMIUM
        return "tower-browser-kernel:chromium"
        #else
        return "tower-browser-kernel:webkit"
        #endif
    }()
}

/// 浏览器内核抽象。面板与标签运行时只依赖这层做通用操作（导航、标题、前进后退、
/// 缩放、显隐），具体是 WebKit 还是 Chromium 由适配器决定。
/// 目标是把「换内核」收敛成换一个适配器，而不是在业务代码里散落条件编译。
@MainActor
protocol BrowserPage: AnyObject {
    /// 真正放进 webHost 的视图。
    var pageView: NSView { get }
    var url: URL? { get }
    var title: String? { get }
    var canGoBack: Bool { get }
    var canGoForward: Bool { get }
    var isLoading: Bool { get }
    var pageZoom: CGFloat { get set }

    func load(_ url: URL)
    func goBack()
    func goForward()
    func reload()
    func stopLoading()

    /// 页内查找；返回本次是否命中。连续调用同一条查询按「下一个/上一个」推进。
    func find(_ query: String, backwards: Bool) async -> Bool

    /// 在页面主世界执行脚本并返回解码后的值；需要页面侧的等价能力由适配器实现。
    func evaluateJavaScript(_ script: String) async throws -> Any?
    /// 带具名参数求值：脚本里的变量名由 arguments 的键提供，与 WebKit 的
    /// callAsyncJavaScript 语义一致，Chromium 侧用 IIFE 包装实现。
    func evaluateJavaScript(_ script: String, arguments: [String: Any]) async throws -> Any?

    /// 内核提供的带参数求值入口；WebKit 走 WKWebView 原生能力，返回 nil 表示复用默认实现。
    var pageEvaluator: (@MainActor (String, [String: Any]) async throws -> Any?)? { get }

    /// 网页要求开新窗口时的回调；WebKit 由 uiDelegate 处理，这里给 Chromium 用。
    var onPopupRequest: ((URL) -> Void)? { get set }

    /// 页面状态变化（地址、标题、前进后退可用性）时回调；实现方负责回到主线程。
    var onStateChange: (() -> Void)? { get set }

    /// 加载开始/结束时回调。登录意图要靠它判断「那次导航真的完成了」。
    var onLoadChange: ((Bool) -> Void)? { get set }

    /// 加载失败回调（文案、是否预检失败、是否取消）。WebKit 的委托在面板里，Chromium 走这里。
    var onLoadError: ((String, Bool, Bool) -> Void)? { get set }
}

/// WebKit 适配器：把 WKWebView 的 KVO 与委托桥成协议回调。
@MainActor
final class WebKitPage: BrowserPage {
    let view: WKWebView
    var onStateChange: (() -> Void)?
    private var observations: [NSKeyValueObservation] = []

    init(view: WKWebView) {
        self.view = view
        let notify: () -> Void = { [weak self] in
            MainActor.assumeIsolated { self?.onStateChange?() }
        }
        observations = [view.observe(\.url) { _, _ in notify() },
                        view.observe(\.title) { _, _ in notify() },
                        view.observe(\.canGoBack) { _, _ in notify() },
                        view.observe(\.canGoForward) { _, _ in notify() },
                        view.observe(\.isLoading) { [weak self] web, _ in
                            let loading = web.isLoading
                            let report: () -> Void = { self?.onLoadChange?(loading) }
                            if Thread.isMainThread { MainActor.assumeIsolated { report() } }
                            else { DispatchQueue.main.async { report() } }
                        }]
    }

    var onLoadChange: ((Bool) -> Void)?

    /// 加载失败回调（文案、预检失败/中途失败、是否取消）。与 WebKit 的 didFail 系同语义。
    var onLoadError: ((String, Bool, Bool) -> Void)?

    var pageView: NSView { view }
    var url: URL? { view.url }
    var title: String? { view.title }
    var canGoBack: Bool { view.canGoBack }
    var canGoForward: Bool { view.canGoForward }
    var isLoading: Bool { view.isLoading }
    var pageZoom: CGFloat {
        get { view.pageZoom }
        set { view.pageZoom = newValue }
    }

    func load(_ url: URL) { _ = view.load(URLRequest(url: url)) }
    func goBack() { _ = view.goBack() }
    func goForward() { _ = view.goForward() }
    func reload() { _ = view.reload() }
    func stopLoading() { view.stopLoading() }

    private var lastFind: String?

    /// WebKit 自带「同查询接着找」，不需要自己记偏移；保留 lastFind 只为与 Chromium 侧接口一致。
    func find(_ query: String, backwards: Bool) async -> Bool {
        lastFind = query
        let configuration = WKFindConfiguration()
        configuration.backwards = backwards
        configuration.wraps = true
        return await withCheckedContinuation { continuation in
            view.find(query, configuration: configuration) { result in
                continuation.resume(returning: result.matchFound)
            }
        }
    }

    func evaluateJavaScript(_ script: String) async throws -> Any? {
        try await view.evaluateJavaScript(script)
    }

    func evaluateJavaScript(_ script: String, arguments: [String: Any]) async throws -> Any? {
        try await view.callAsyncJavaScript(script, arguments: arguments, in: nil, contentWorld: .page)
    }

    var pageEvaluator: (@MainActor (String, [String: Any]) async throws -> Any?)? { nil }

    /// WebKit 的新窗口由 WKUIDelegate 接管，这里保持空实现。
    var onPopupRequest: ((URL) -> Void)?
}

#if TOWER_CHROMIUM
/// Chromium 适配器：把 TowerChromiumView 的回调桥成协议。
@MainActor
final class ChromiumPage: BrowserPage {
    let view: TowerChromiumView
    private(set) var loadSerial = 0
    /// 真正打不开的次数与原因；被新导航顶掉的取消不算。
    private(set) var errorSerial = 0
    /// 主框架出发去新网址的次数。
    private(set) var departures = 0
    private(set) var errorText = ""
    var onStateChange: (() -> Void)?
    private(set) var url: URL?
    private(set) var title: String?
    private(set) var canGoBack = false
    private(set) var canGoForward = false
    /// 哪个客户的数据目录；切换客户必须换实例，不能复用。
    let profile: String?
    var storedPopupRequest: ((URL) -> Void)?
    /// 只有自检会换成临时目录。
    static var downloadDirectory = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
    private var openerSite: URL?
    private var appearance: NSKeyValueObservation?

    /// 内容算哪个网站的：空白的新窗口算打开它的那一页，块网页（常见于提单 PDF 预览）看它自带的来源。
    var site: URL? {
        guard let url else { return nil }
        if url.scheme?.lowercased() == "blob" { return BrowserURL.webURL(String(url.absoluteString.dropFirst(5))) }
        return url.absoluteString == "about:blank" ? openerSite : BrowserURL.webURL(url.absoluteString)
    }

    /// 本页是网页弹出来的新窗口：内容由内核和打开它的那一页往里填，自己不发起加载。
    func beginPopup(from opener: ChromiumPage) { (url, openerSite) = (URL(string: "about:blank"), opener.site) }

    init(view: TowerChromiumView, profile: String?) {
        self.view = view
        self.profile = profile
        view.darkScript = BrowserDarkPage.script
        appearance = NSApplication.shared.observe(\.effectiveAppearance) { [weak view] _, _ in view?.darken() }
        view.changed = { [weak self] url, title, back, forward in
            guard let self else { return }
            self.url = url
            self.title = title.isEmpty ? nil : title
            self.canGoBack = back
            self.canGoForward = forward
            self.onStateChange?()
        }
        // 下载存进系统下载目录，不跟着 CEF 的临时目录走。
        view.downloadDirectory = Self.downloadDirectory
        view.departing = { [weak self] in self?.departures &+= 1 }
        view.loadState = { [weak self] loading, url, title in
            guard let self else { return }
            if !loading { self.loadSerial &+= 1 }
            self.isLoading = loading
            if let url = URL(string: url) { self.url = url }
            self.title = title.isEmpty ? nil : title
            // CSS zoom 挂在文档根上，换文档就丢；加载完重新贴一次，缩放才对得上 WebKit。
            if !loading { self.applyZoom() }
            self.onStateChange?()
            self.onLoadChange?(loading)
        }
        view.loadError = { [weak self] text, url, provisional, cancelled in
            guard let self else { return }
            if !cancelled { self.errorSerial &+= 1; self.errorText = text }
            if let url = URL(string: url) { self.url = url }
            self.onLoadError?(text, provisional, cancelled)
        }
    }

    var onLoadChange: ((Bool) -> Void)?
    var onLoadError: ((String, Bool, Bool) -> Void)?

    var pageView: NSView { view }
    private(set) var isLoading = false
    /// CEF 没有 pageZoom，改用 CSS zoom 作用于文档根，效果与 WebKit 的页缩放接近。
    var pageZoom: CGFloat = 1 {
        didSet { applyZoom() }
    }

    private func applyZoom() {
        let script = "document.documentElement.style.zoom = '\(pageZoom)';"
        view.evaluateJavaScript(script, completion: nil)
    }

    func load(_ url: URL) { view.navigate(url, profile: profile) }
    func goBack() { view.back() }
    func goForward() { view.forward() }
    func reload() { view.refresh() }
    func stopLoading() { view.stopLoading() }

    private var lastFind: String?

    func find(_ query: String, backwards: Bool) async -> Bool {
        let continuing = lastFind == query
        lastFind = query
        return await withCheckedContinuation { continuation in
            view.find(query, backwards: backwards, continuing: continuing) { found in
                continuation.resume(returning: found)
            }
        }
    }

    func evaluateJavaScript(_ script: String) async throws -> Any? {
        try await withCheckedThrowingContinuation { continuation in
            view.evaluateJavaScript(script) { value, error in
                if let error { continuation.resume(throwing: BrowserPageError.evaluation(error)) }
                else { continuation.resume(returning: value) }
            }
        }
    }

    func evaluateJavaScript(_ script: String, arguments: [String: Any]) async throws -> Any? {
        let json = (try? JSONSerialization.data(withJSONObject: arguments)).flatMap {
            String(data: $0, encoding: .utf8)
        } ?? "{}"
        // 用 IIFE 把键解构成同名局部变量，脚本正文原样复用。
        let wrapped = "(function(){ const scope = \(json);"
            + arguments.keys.map { "const \($0) = scope[\(quoted($0))];" }.joined()
            + script
            + "})()"
        return try await evaluateJavaScript(wrapped)
    }

    private func quoted(_ key: String) -> String {
        let escaped = key.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"")
        return "\"\(escaped)\""
    }

    var pageEvaluator: (@MainActor (String, [String: Any]) async throws -> Any?)? {
        { [weak self] script, arguments in
            guard let self else { throw BrowserPageError.evaluation("页面已释放") }
            return try await self.evaluateJavaScript(script, arguments: arguments)
        }
    }

    var onPopupRequest: ((URL) -> Void)? {
        get { storedPopupRequest }
        set {
            storedPopupRequest = newValue
            view.popupRequested = newValue == nil ? nil : { [weak self] url in self?.storedPopupRequest?(url) }
        }
    }
}

enum BrowserPageError: Error, CustomStringConvertible {
    case evaluation(String)
    var description: String {
        switch self {
        case .evaluation(let message): return message
        }
    }
}
#endif
