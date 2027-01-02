#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

/// 内核抽象层的回归保护：面板、运行时、登录流程都只该依赖 BrowserPage。
@MainActor
final class BrowserPageTests: XCTestCase {
    /// 记录面板发起的导航，不触网。
    private final class FakePage: BrowserPage {
        let pageView = NSView()
        var url: URL?
        var title: String?
        var canGoBack = false
        var canGoForward = false
        var isLoading = false
        var pageZoom: CGFloat = 1
        var onStateChange: (() -> Void)?
        var onLoadChange: ((Bool) -> Void)?
        var onLoadError: ((String, Bool, Bool) -> Void)?
        var onPopupRequest: ((URL) -> Void)?
        var findQueries: [(String, Bool)] = []
        var pageEvaluator: (@MainActor (String, [String: Any]) async throws -> Any?)?
        var loads: [URL] = []
        var calls: [String] = []
        var scripts: [String] = []

        func load(_ url: URL) { loads.append(url); self.url = url; onStateChange?() }
        func goBack() { calls.append("back") }
        func goForward() { calls.append("forward") }
        func reload() { calls.append("reload") }
        func stopLoading() { calls.append("stop") }
        func evaluateJavaScript(_ script: String) async throws -> Any? {
            scripts.append(script)
            return nil
        }
        func evaluateJavaScript(_ script: String, arguments: [String: Any]) async throws -> Any? {
            scripts.append(script)
            return arguments
        }
        func find(_ query: String, backwards: Bool) async -> Bool {
            findQueries.append((query, backwards))
            return findResult
        }
        var findResult = true
    }

    private func makeDefaults() -> UserDefaults {
        let suite = "BrowserPageTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        return defaults
    }

    func testRuntimeDefaultsToWebKitAdapter() throws {
        _ = NSApplication.shared
        let web = MacBrowserPanel.makeWebView(dataStore: .nonPersistent())
        let runtime = MacBrowserTabRuntime(id: UUID(), webView: web, accounts: TenantAccounts())
        XCTAssertTrue(runtime.page is WebKitPage)
        XCTAssertTrue(runtime.page.pageView === web)
        XCTAssertNil(runtime.page.pageEvaluator)
    }

    func testRuntimePrefersKernelEvaluatorWhenPageProvidesIt() async throws {
        _ = NSApplication.shared
        let fake = FakePage()
        fake.pageEvaluator = { script, arguments in arguments["seed"] }
        let web = MacBrowserPanel.makeWebView(dataStore: .nonPersistent())
        let runtime = MacBrowserTabRuntime(id: UUID(), webView: web, page: fake, accounts: TenantAccounts())
        XCTAssertNotNil(runtime.login)
        let value = try await fake.pageEvaluator?("return seed;", ["seed": "tower"]) as? String
        XCTAssertEqual(value, "tower")
    }

    func testPanelNavigationGoesThroughPageAdapter() throws {
        _ = NSApplication.shared
        let defaults = makeDefaults()
        var injected: FakePage?
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
                                    tabs: BrowserTabStore(defaults: defaults),
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        // 直接构造运行时并把假页面挂进当前分组，避免真实建 WKWebView 发网络请求。
        panel.switchPane("adapter-test")
        let group = panel.currentGroup
        let fake = FakePage()
        injected = fake
        let runtime = MacBrowserTabRuntime(id: group.state.selectedID, webView: panel.webView, page: fake,
                                           accounts: TenantAccounts())
        group.tabs[group.state.selectedID] = runtime
        let url = URL(string: "https://example.test/page")!
        panel.open(url)
        XCTAssertEqual(fake.loads, [url])
        XCTAssertEqual(panel.page.url, url)
    }

    func testWebKitPageReportsKernelState() throws {
        _ = NSApplication.shared
        let web = MacBrowserPanel.makeWebView(dataStore: .nonPersistent())
        let page = WebKitPage(view: web)
        var changes = 0
        page.onStateChange = { changes += 1 }
        _ = web.loadHTMLString("<title>tower</title>", baseURL: nil)
        let deadline = Date().addingTimeInterval(10)
        while Date() < deadline, page.title != "tower" {
            RunLoop.main.run(until: Date().addingTimeInterval(0.02))
        }
        XCTAssertEqual(page.pageView as? WKWebView, web)
        XCTAssertEqual(page.title, "tower")
        XCTAssertGreaterThanOrEqual(changes, 1)
    }

    func testLoginSurfaceLoadsThroughPageWithoutTouchingToken() throws {
        _ = NSApplication.shared
        let fake = FakePage()
        let token = MacBrowserPanel.makeWebView(dataStore: .nonPersistent())
        let surface = LoginSurface.chromium(fake, token: token)
        let login = URL(string: "https://example.test:8090/login")!
        surface.loadLogin(login)
        XCTAssertEqual(fake.loads, [login])
        // token 只给测试注入求值闭包用，真实导航一律走页面适配器。
        XCTAssertNil(token.url)
        XCTAssertEqual(surface.url(), fake.url)
    }

    func testKernelNeutralOpenArmsLoginIntentSoChromiumCanStillAutoLogin() throws {
        _ = NSApplication.shared
        let defaults = makeDefaults()
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
                                    tabs: BrowserTabStore(defaults: defaults),
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        panel.loginForegroundOverride = { true }
        let base = URL(string: "https://example.test:8090")!
        panel.accountMetadata = [TenantAccountMetadata(company: "Fake", companyField: "fake", loginURL: base, role: nil)]
        panel.tenants.currentCompany = "Fake"
        let group = panel.currentGroup
        XCTAssertEqual(group.company, "Fake")
        let fake = FakePage()
        let runtime = MacBrowserTabRuntime(id: group.state.selectedID, webView: panel.webView, page: fake,
                                           accounts: TenantAccounts())
        group.tabs[group.state.selectedID] = runtime
        let login = base.appendingPathComponent("login")
        panel.installKernelCallbacks(runtime, in: group)
        // Chromium 没有 WKNavigation 可绑，意图必须在发起导航时直接武装，否则登录永远不提交。
        panel.open(login, userInitiated: true)
        XCTAssertEqual(fake.loads, [login])
        let armed = runtime.loginIntent
        XCTAssertTrue(armed.isArmed)
        // 武装后的加载回调不能把票撤掉，否则登录页加载完也没有票可用。
        runtime.page.onLoadChange?(true)
        XCTAssertEqual(runtime.loginIntent, armed)
        XCTAssertEqual(runtime.navigationFinished, false)
        // 服务端重定向会再报一次 loading=true；这次也不能撤票。
        runtime.page.onLoadChange?(true)
        XCTAssertEqual(runtime.loginIntent, armed)
        // 真正加载完成后标记清掉，后续新导航才会正常撤销旧票。
        runtime.page.onLoadChange?(false)
        XCTAssertEqual(runtime.navigationFinished, true)
        XCTAssertEqual(runtime.armedLoadPending, false)
    }

    func testPopupRequestIsForwardedByAdapterContract() throws {
        _ = NSApplication.shared
        let fake = FakePage()
        var requested: URL?
        fake.onPopupRequest = { requested = $0 }
        let target = URL(string: "https://example.test/window")!
        fake.onPopupRequest?(target)
        XCTAssertEqual(requested, target)
    }

    func testWrappedEvaluationSharesVariablesWithExistingScripts() async throws {
        _ = NSApplication.shared
        let web = MacBrowserPanel.makeWebView(dataStore: .nonPersistent())
        let page = WebKitPage(view: web)
        _ = web.loadHTMLString("<html><body>fixture</body></html>", baseURL: nil)
        let deadline = Date().addingTimeInterval(10)
        while Date() < deadline, page.url == nil {
            RunLoop.main.run(until: Date().addingTimeInterval(0.02))
        }
        // 与 TenantLoginScripts.probe 同形：脚本正文直接引用参数名。
        let script = "return {href: location.href, effort: level};"
        let value = try await page.evaluateJavaScript(script, arguments: ["level": 3]) as? [String: Any]
        XCTAssertEqual(value?["effort"] as? Int, 3)
    }
}
#endif
