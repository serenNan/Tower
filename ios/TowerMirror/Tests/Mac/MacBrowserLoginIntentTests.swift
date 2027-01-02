#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserLoginIntentTests: XCTestCase {
    func testRestoredLoginOnlyOffersTheButtonWithoutReadingAccounts() async throws {
        let (panel, _, state, session) = makePanel()
        panel.refreshLoginDetection()
        try await waitUntil { !panel.controls.loginStatus.loginButton.isHidden }
        XCTAssertEqual(panel.controls.loginStatus.messageLabel.stringValue, "检测到登录页，点“登录”自动填写")
        XCTAssertEqual(state.reads, 0)
        XCTAssertEqual(state.submits, 0)
        XCTAssertFalse(session.hasAttempted(state.company))
    }

    func testExplicitOpenRedirectsWithinItsNavigationAndAttemptsOnce() async throws {
        let (panel, web, state, session) = makePanel()
        panel.open(state.base.appendingPathComponent("tasks"), userInitiated: true)
        let navigation = try XCTUnwrap(web.lastNavigation)
        panel.webView(web, didStartProvisionalNavigation: navigation)
        web.currentURL = state.base.appendingPathComponent("login")
        panel.webView(web, didFinish: navigation)
        try await waitUntil { state.submits == 1 }
        XCTAssertEqual(state.reads, 2)
        XCTAssertTrue(session.hasAttempted(state.company))
        panel.refreshLoginDetection()
        try await Task.sleep(nanoseconds: 30_000_000)
        XCTAssertEqual(state.submits, 1)
    }

    func testManualLoginConsumesTheLimitWithoutResettingIt() async throws {
        let (panel, _, state, session) = makePanel()
        panel.refreshLoginDetection()
        try await waitUntil { !panel.controls.loginStatus.loginButton.isHidden }
        panel.controls.loginStatus.loginButton.performClick(nil)
        try await waitUntil { state.submits == 1 }
        let version = session.version(for: state.company)
        panel.requestExplicitLogin()
        XCTAssertEqual(session.version(for: state.company), version)
        XCTAssertTrue(session.hasAttempted(state.company))
        XCTAssertEqual(state.submits, 1)
    }

    func testFinishedTasksPageCannotReuseItsIntentForLaterSessionExpiry() async throws {
        let (panel, web, state, _) = makePanel()
        panel.open(state.base.appendingPathComponent("tasks"), userInitiated: true)
        panel.webView(web, didFinish: try XCTUnwrap(web.lastNavigation))
        try await waitUntil { panel.currentRuntime.loginInspection == nil }
        web.currentURL = state.base.appendingPathComponent("login")
        panel.loginURLDidChange(in: panel.currentRuntime, group: panel.currentGroup)
        try await waitUntil { !panel.controls.loginStatus.loginButton.isHidden }
        XCTAssertEqual(state.submits, 0)
        XCTAssertEqual(state.reads, 0)
    }

    func testSwitchingTabsRevokesTheOldOpenAndDoesNotReplayOnReturn() async throws {
        let (panel, web, state, _) = makePanel()
        panel.open(state.base.appendingPathComponent("tasks"), userInitiated: true)
        let old = panel.currentTabID, navigation = try XCTUnwrap(web.lastNavigation)
        panel.newTab()
        web.currentURL = state.base.appendingPathComponent("login")
        panel.webView(web, didFinish: navigation)
        panel.selectTab(old)
        try await waitUntil { !panel.controls.loginStatus.loginButton.isHidden }
        XCTAssertEqual(state.submits, 0)
        XCTAssertEqual(state.reads, 0)
    }

    func testUnfinishedExplicitNavigationCannotSubmitTheOldLoginDocument() async throws {
        let (panel, web, state, _) = makePanel()
        panel.open(state.base.appendingPathComponent("tasks"), userInitiated: true)
        let navigation = try XCTUnwrap(web.lastNavigation)
        web.currentURL = state.base.appendingPathComponent("login")
        panel.refreshLoginDetection()
        panel.requestExplicitLogin()
        XCTAssertEqual(state.reads, 0)
        XCTAssertEqual(state.submits, 0)
        panel.webView(web, didFinish: navigation)
        try await waitUntil { state.submits == 1 }
    }

    func testRetryWithoutACompanyStillOffersAccountFileSelection() {
        let (panel, _, state, _) = makePanel()
        panel.activateCompany(nil)
        var selections = 0
        panel.controls.chooseAccounts = { selections += 1 }
        panel.requestRetryLogin()
        XCTAssertEqual(selections, 1)
        XCTAssertEqual(state.submits, 0)
    }

    func testToolbarReloadRevokesBeforeTheNextNavigationCallback() async throws {
        let (panel, _, state, _) = makePanel()
        state.holdProbe = true
        defer { state.releaseProbe() }
        panel.refreshLoginDetection()
        try await waitUntil { !panel.controls.loginStatus.loginButton.isHidden }
        panel.controls.loginStatus.loginButton.performClick(nil)
        try await waitUntil { state.pendingProbe != nil }
        panel.controls.reload.performClick(nil) // 假 WK 不发送 didStart，检验入口的同步撤销。
        state.releaseProbe()
        try await Task.sleep(nanoseconds: 30_000_000)
        XCTAssertEqual(state.reads, 1, "只允许已完成的元数据读取，不应继续读取凭据")
        XCTAssertEqual(state.submits, 0)
    }

    private func makePanel() -> (MacBrowserPanel, IntentWebView, IntentCounters, TenantLoginSession) {
        _ = NSApplication.shared
        let suite = "MacBrowserLoginIntentTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        let state = IntentCounters()
        let data = try! JSONSerialization.data(withJSONObject: [["company": state.company, "company_field": "fake",
            "login_url": state.base.absoluteString, "account": "fake", "password": "fixture-only"]])
        let accounts = TenantAccounts(defaults: defaults, readData: { state.reads += 1; return data })
        let session = TenantLoginSession()
        let login = TenantLogin(accounts: accounts, session: session, evaluate: { web, script, _ in
            if script == TenantLoginScripts.probe {
                if state.holdProbe {
                    return try await withCheckedThrowingContinuation { state.pendingProbe = $0 }
                }
                return ["href": web.url!.absoluteString, "hasForm": web.url?.path == "/login", "error": ""]
            }
            state.submits += 1
            return false // 只计调用；不触及真实网页或提交凭据。
        })
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
                                    tabs: BrowserTabStore(defaults: defaults),
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        panel.loginForegroundOverride = { true }
        panel.accountMetadata = [TenantAccountMetadata(company: state.company, companyField: "fake", loginURL: state.base, role: nil)]
        panel.tenants.currentCompany = state.company
        let web = IntentWebView()
        web.currentURL = state.base.appendingPathComponent("login")
        var saved = BrowserTabGroup()
        saved.update(saved.selectedID, url: web.currentURL)
        let group = MacBrowserRuntimeGroup(company: state.company, dataStore: .nonPersistent(), state: saved)
        panel.groups[state.company] = group
        group.tabs[group.state.selectedID] = MacBrowserTabRuntime(id: group.state.selectedID, webView: web,
                                                                 accounts: accounts, login: login)
        group.tabs[group.state.selectedID]?.navigationFinished = true
        group.tabs[group.state.selectedID]?.observedLoginURL = web.url
        _ = panel.view
        addTeardownBlock { panel.revokePendingLoginIntents(); panel.cancelCompanyLogins() }
        return (panel, web, state, session)
    }

    private func waitUntil(_ condition: () -> Bool) async throws {
        for _ in 0..<100 {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTFail("Login intent state did not settle")
    }
}

private final class IntentCounters {
    let company = "Fake-\(UUID())"
    let base = URL(string: "https://intent.example.test:8090/")!
    var reads = 0, submits = 0
    var holdProbe = false
    var pendingProbe: CheckedContinuation<Any?, Error>?
    func releaseProbe() {
        holdProbe = false
        let pending = pendingProbe
        pendingProbe = nil
        pending?.resume(returning: ["href": base.appendingPathComponent("login").absoluteString, "hasForm": true, "error": ""])
    }
}

private final class IntentWebView: WKWebView {
    var currentURL: URL?
    var lastNavigation: WKNavigation?
    override var url: URL? { currentURL }
    override func load(_ request: URLRequest) -> WKNavigation? {
        currentURL = request.url
        lastNavigation = super.loadHTMLString("<html><body>fixture</body></html>", baseURL: nil)
        return lastNavigation
    }
    override func reload() -> WKNavigation? { currentURL.flatMap { load(URLRequest(url: $0)) } }
}
#endif
