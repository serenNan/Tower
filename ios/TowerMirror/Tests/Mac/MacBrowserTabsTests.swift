#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserTabsTests: XCTestCase {
    func testCompanySwitchRetainsEveryWebViewAndSharesOnlyCompanyStore() {
        let panel = makePanel()
        panel.switchCompany("Fake A")
        let first = panel.webView, firstID = panel.currentTabID
        let second = panel.newTab()
        let secondID = panel.currentTabID
        XCTAssertFalse(first === second)
        XCTAssertTrue(first.configuration.websiteDataStore === second.configuration.websiteDataStore)
        panel.switchCompany("Fake B")
        let other = panel.webView
        XCTAssertNotEqual(other.configuration.websiteDataStore.identifier, first.configuration.websiteDataStore.identifier)
        panel.switchCompany("Fake A")
        XCTAssertEqual(panel.currentTabID, secondID)
        XCTAssertTrue(panel.webView === second)
        panel.selectTab(firstID)
        XCTAssertTrue(panel.webView === first)
        XCTAssertTrue(panel.webView.backForwardList === first.backForwardList)
    }

    func testSameOriginCustomerLoginAndLogoutThroughTheCustomerPicker() throws {
        // 沙盒测试宿主可以连接由测试运行器启动的同一回环夹具。
        let suppliedPort = ProcessInfo.processInfo.environment["TOWER_TEST_CUSTOMER_PORT"].flatMap(UInt16.init)
        let server = try suppliedPort == nil ? BrowserBookmarkHTTPServer(mode: "customer-isolation") : nil
        defer { server?.close() }
        let port = try XCTUnwrap(suppliedPort.map(Int.init) ?? server?.port)
        let base = URL(string: "http://127.0.0.1:\(port)/")!
        let panel = makePanel()
        let names = ["Fixture A", "Fixture B"]
        panel.tenants.apply(tenants: names.map { Tenant(company: $0, tenant: $0, sites: []) })
        func choose(_ customer: String) {
            let picker = panel.controls.companies
            picker.selectItem(withTitle: customer)
            _ = picker.sendAction(picker.action, to: picker.target)
            XCTAssertEqual(panel.tenants.currentCompany, customer)
        }
        func visit(_ path: String) -> String? {
            let url = base.appendingPathComponent(path)
            let web = panel.webView
            panel.open(url)
            XCTAssertTrue(waitUntil { web.url == url && !web.isLoading })
            return web.title
        }
        panel.switchPane("1")
        choose(names[0])
        _ = visit("login/A")
        XCTAssertEqual(visit("identity"), "account=A")
        panel.switchPane("2")
        choose(names[1])
        XCTAssertEqual(visit("identity"), "guest")
        _ = visit("login/B")
        XCTAssertEqual(visit("identity"), "account=B")
        panel.switchPane("1")
        XCTAssertEqual(visit("check"), "account=A")
        _ = visit("logout")
        XCTAssertEqual(visit("identity"), "guest")
        panel.switchPane("2")
        let web = panel.webView
        web.reload()
        XCTAssertTrue(waitUntil { !web.isLoading && web.title == "account=B" })
        XCTAssertEqual(visit("check"), "account=B")
    }

    func testBackgroundTabKeepsSelectionAndClosingLastLeavesNewBlank() {
        let panel = makePanel()
        let originalID = panel.currentTabID, original = panel.webView
        let background = panel.newTab(select: false)
        XCTAssertEqual(panel.currentTabID, originalID)
        XCTAssertTrue(panel.webView === original)
        XCTAssertEqual(panel.tabStates.count, 2)
        panel.selectTab(index: 1)
        XCTAssertTrue(panel.webView === background)
        panel.closeCurrentTab()
        XCTAssertTrue(panel.webView === original)
        panel.closeCurrentTab()
        XCTAssertEqual(panel.tabStates.count, 1)
        XCTAssertNotEqual(panel.currentTabID, originalID)
        XCTAssertNil(panel.tabStates[0].url)
        XCTAssertFalse(panel.webView === original)
    }

    func testProvidedNewWindowConfigurationKeepsItsIdentityAndDoesNotLoadTwice() {
        let panel = makePanel()
        panel.switchCompany("Fake")
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = panel.webView.configuration.websiteDataStore
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = true
        let marker = WKUserScript(source: "window.fakePopupMarker=true", injectionTime: .atDocumentStart, forMainFrameOnly: true)
        configuration.userContentController.addUserScript(marker)
        let pool = configuration.processPool
        let selected = panel.currentTabID
        let popup = panel.newTab(select: false, configuration: configuration)
        XCTAssertEqual(panel.currentTabID, selected)
        XCTAssertTrue(popup.configuration.processPool === pool)
        XCTAssertTrue(popup.configuration.preferences.javaScriptCanOpenWindowsAutomatically)
        XCTAssertTrue(popup.configuration.websiteDataStore === configuration.websiteDataStore)
        XCTAssertEqual(popup.configuration.userContentController.userScripts.map(\.source), [marker.source])
        XCTAssertEqual(popup.configuration.applicationNameForUserAgent, panel.webView.configuration.applicationNameForUserAgent)
        XCTAssertNil(popup.url)
    }

    func testTabURLsAndSelectedTabRestoreAfterRestartAndMigrateOnlyOnce() {
        let name = "MacBrowserTabRestoreTests.\(UUID())"
        let defaults = UserDefaults(suiteName: name)!
        defer { defaults.removePersistentDomain(forName: name) }
        let tenants = TenantStore(defaults: defaults)
        tenants.currentCompany = "Fake"
        tenants.remember(URL(string: "https://example.test/legacy")!, for: "Fake")
        let tabs = BrowserTabStore(defaults: defaults)
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: tenants, tabs: tabs,
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        XCTAssertEqual(panel.tabStates.first?.url?.path, "/legacy")
        let next = URL(string: "https://example.test/second")!
        _ = panel.newTab(url: next)
        let selected = panel.currentTabID
        let restored = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults), tabs: tabs,
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        XCTAssertEqual(restored.currentTabID, selected)
        XCTAssertEqual(restored.tabStates.map(\.url), panel.tabStates.map(\.url))
        while restored.tabStates.count > 1 { restored.closeCurrentTab() }
        restored.closeCurrentTab()
        let blank = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults), tabs: tabs,
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        XCTAssertNil(blank.tabStates[0].url)
    }

    func testEachPaneSeedsOnlyFromItsOwnLegacyURL() {
        let panel = makePanel()
        panel.store.remember(URL(string: "https://example.test/legacy-pane")!, for: "A")
        panel.switchPane("A")
        XCTAssertEqual(panel.tabs.first?.url?.path, "/legacy-pane")
        let original = panel.webView
        panel.switchPane("B")
        XCTAssertFalse(panel.webView === original)
        XCTAssertNil(panel.tabs.first?.url)
        panel.switchPane("A")
        XCTAssertTrue(panel.webView === original)
        XCTAssertEqual(panel.tabs.first?.url?.path, "/legacy-pane")
    }

    func testRealTargetBlankFromHiddenCompanyReturnsBackgroundViewInItsOwnGroup() {
        let panel = makePanel()
        panel.switchCompany("Fake A")
        let source = panel.webView, firstID = panel.currentTabID
        source.configuration.preferences.javaScriptCanOpenWindowsAutomatically = true
        source.loadHTMLString("<html><title>Fake source</title><body>Local popup fixture</body></html>", baseURL: nil)
        XCTAssertTrue(waitUntil { source.title == "Fake source" })
        panel.switchCompany("Fake B")
        let selectedB = panel.currentTabID
        var evaluated = false
        source.evaluateJavaScript("window.open('about:blank','_blank');true") { _, _ in evaluated = true }
        XCTAssertTrue(waitUntil { evaluated && panel.group(for: "Fake A").state.tabs.count == 2 })
        XCTAssertEqual(panel.tenants.currentCompany, "Fake B")
        XCTAssertEqual(panel.currentTabID, selectedB)
        let groupA = panel.group(for: "Fake A")
        guard groupA.state.tabs.count == 2 else { return }
        XCTAssertEqual(groupA.state.selectedID, firstID)
        let popup = groupA.tabs[groupA.state.tabs[1].id]!.webView
        XCTAssertTrue(popup.configuration.websiteDataStore === source.configuration.websiteDataStore)
        XCTAssertTrue(popup.configuration.userContentController.userScripts.isEmpty)
    }

    func testExplicitTabControlsFocusBrowserButBackgroundCloseKeepsMirrorFocus() {
        let panel = makePanel()
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 700),
                              styleMask: .titled, backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        defer { window.close() }
        let root = NSView(frame: window.contentView!.bounds), mirror = NSTextView(frame: .zero)
        root.addSubview(mirror)
        root.addSubview(panel.view)
        panel.view.frame = NSRect(x: 300, y: 0, width: 800, height: 700)
        window.contentView = root
        let first = panel.currentTabID
        XCTAssertTrue(window.makeFirstResponder(mirror))
        panel.controls.newTab?()
        let second = panel.currentTabID
        XCTAssertTrue(window.firstResponder === panel.controls.address.currentEditor())
        panel.controls.selectTab?(first)
        XCTAssertTrue(window.firstResponder === panel.controls.address.currentEditor())
        XCTAssertTrue(window.makeFirstResponder(mirror))
        panel.controls.closeTab?(second)
        XCTAssertTrue(window.firstResponder === mirror)
    }

    func testLoadedAboutBlankDocumentNeverKeepsTheEmptyTabHint() throws {
        let panel = makePanel()
        _ = panel.view
        let hint = try XCTUnwrap(panel.view.subviews.compactMap { $0 as? NSTextField }.first)
        XCTAssertFalse(hint.isHidden)
        XCTAssertTrue(panel.webView.isHidden, "无会话的新标签应露出原生底色")
        let first = panel.currentTabID, web = panel.webView
        web.loadHTMLString("<title>Fake generated document</title><p>Local content</p>", baseURL: nil)
        XCTAssertTrue(waitUntil { web.title == "Fake generated document" && hint.isHidden })
        XCTAssertFalse(web.isHidden)
        XCTAssertEqual(web.url?.absoluteString, "about:blank")
        panel.newTab()
        XCTAssertFalse(hint.isHidden)
        panel.selectTab(first)
        XCTAssertTrue(hint.isHidden)
    }

    func testPreloadedPlaceholderIsNeverPersistedAndPaneGetsItsOwnGroup() {
        let panel = makePanel()
        _ = panel.view
        XCTAssertFalse(panel.tabStore.hasGroup(for: nil))
        panel.switchPane("A")
        XCTAssertFalse(panel.tabStore.hasGroup(for: nil), "占位分组不落盘")
        XCTAssertTrue(panel.tabStore.hasGroup(for: nil, pane: "A"))
        XCTAssertNil(panel.tabs.first?.url)
    }

    func testSavedFavoritesAppearImmediatelyInTheInitialBookmarkOverflow() {
        let panel = makePanel()
        let first = URL(string: "https://example.test/first-saved-favorite")!
        let last = URL(string: "https://example.test/last-saved-favorite")!
        panel.store.addFavorite(first, title: String(repeating: "First saved fake favorite ", count: 8))
        panel.store.addFavorite(last, title: String(repeating: "Last saved fake favorite ", count: 8))
        let container = NSView(frame: NSRect(x: 0, y: 0, width: 300, height: 700))
        panel.view.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(panel.view)
        NSLayoutConstraint.activate([
            container.widthAnchor.constraint(equalToConstant: 300),
            panel.view.leadingAnchor.constraint(equalTo: container.leadingAnchor),
            panel.view.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            panel.view.topAnchor.constraint(equalTo: container.topAnchor),
            panel.view.bottomAnchor.constraint(equalTo: container.bottomAnchor),
        ])
        container.layoutSubtreeIfNeeded()
        let bar = panel.controls.bookmarks
        XCTAssertEqual(panel.view.bounds.width, 300, accuracy: 0.5)
        XCTAssertTrue(bar.subviews.compactMap { $0 as? NSButton }.contains {
            $0.toolTip?.contains(first.absoluteString) == true && !$0.isHidden
        })
        XCTAssertTrue(bar.overflow.menu?.items.contains { $0.representedObject as? URL == last } == true)
        XCTAssertFalse(bar.overflow.isHidden)
    }

    private func waitUntil(_ condition: () -> Bool) -> Bool {
        let deadline = Date().addingTimeInterval(4)
        while !condition(), Date() < deadline { RunLoop.current.run(until: Date().addingTimeInterval(0.02)) }
        return condition()
    }

    private func makePanel() -> MacBrowserPanel {
        let name = "MacBrowserTabsTests.\(UUID())"
        let defaults = UserDefaults(suiteName: name)!
        addTeardownBlock { defaults.removePersistentDomain(forName: name) }
        return MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
                               tabs: BrowserTabStore(defaults: defaults),
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
    }
}
#endif
