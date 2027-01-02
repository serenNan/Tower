#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserPanelTests: XCTestCase {
    func testExternalConfigurationHasNoTowerScriptsOrScaledText() {
        let main = MacWebController(model: AppModel())
        let web = MacBrowserPanel.makeWebView()
        XCTAssertFalse(web.configuration.userContentController === main.webView.configuration.userContentController)
        XCTAssertTrue(web.configuration.userContentController.userScripts.isEmpty)
        XCTAssertNotEqual(web.configuration.applicationNameForUserAgent, "TowerApp/1.0")
        XCTAssertTrue(web.configuration.websiteDataStore.isPersistent)
        XCTAssertEqual(web.pageZoom, 1)
    }

    func testExternalUserAgentReportsInstalledSafariVersion() async throws {
        let url = try XCTUnwrap(NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.Safari"))
        let version = try XCTUnwrap(Bundle(url: url)?.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String)
        let web = MacBrowserPanel.makeWebView(dataStore: .nonPersistent())
        let agent = try await web.evaluateJavaScript("navigator.userAgent") as? String
        XCTAssertTrue(agent?.contains("Version/\(version) Safari/") == true)
    }

    func testExternalPagesPreferDarkAndAdaptWhiteDocuments() async throws {
        let panel = makePanel(defaults: isolatedDefaults())
        let web = panel.webView
        XCTAssertEqual(web.appearance?.name, .darkAqua)
        for background in ["white", "#161616", "transparent"] {
            let html = "<title>test</title><body style='background:\(background);color:black'><main style='background:#161616;color:white'>深色区域</main><img alt='sample' style='filter:blur(3px)'><section style='background:rgba(255,255,255,.9);color:black'>卡片</section><article style='background:rgba(255,255,255,.5)'>继承字色</article><div style='background:rgba(255,255,255,.3)'><div id='nested' style='background:rgba(255,255,255,.3)'>嵌套</div></div><aside style='background-image:linear-gradient(red,blue)'>图</aside></body>"
            let navigation = web.loadHTMLString(html, baseURL: nil)
            for _ in 0..<120 {
                if panel.currentRuntime.currentNavigation === navigation && panel.currentRuntime.navigationFinished { break }
                try await Task.sleep(nanoseconds: 25_000_000)
            }
            let actual = try await web.evaluateJavaScript("getComputedStyle(document.body).backgroundColor")
            if background == "white" { XCTAssertEqual(actual as? String, "rgb(30, 31, 34)") }
            let card = try await web.evaluateJavaScript("const c=getComputedStyle(document.querySelector('section')); [c.backgroundColor,c.color]")
            XCTAssertEqual(card as? [String], ["rgb(30, 31, 34)", "rgb(225, 226, 229)"])
            let inherited = try await web.evaluateJavaScript("getComputedStyle(document.querySelector('article')).color")
            if background == "white" { XCTAssertEqual(inherited as? String, "rgb(0, 0, 0)") }
            let nested = try await web.evaluateJavaScript("getComputedStyle(document.getElementById('nested')).color")
            if background == "white" { XCTAssertEqual(nested as? String, "rgb(0, 0, 0)") }
            let native = try await web.evaluateJavaScript("getComputedStyle(document.querySelector('main')).backgroundColor")
            XCTAssertEqual(native as? String, "rgb(22, 22, 22)")
            let backdrop = try await web.evaluateJavaScript("getComputedStyle(document.querySelector('aside')).backgroundImage")
            XCTAssertTrue((backdrop as? String)?.contains("linear-gradient") == true)
            let imageFilter = try await web.evaluateJavaScript("getComputedStyle(document.images[0]).filter")
            XCTAssertEqual(imageFilter as? String, "blur(3px)")
        }
    }

    func testImportedProfileHistoryUsesDefaultAndRespectsPaneSelection() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        try Data(#"{"defaultProfile":"dipity","profiles":{"dipity":"Default","客户":"Profile 15"}}"#.utf8)
            .write(to: root.appendingPathComponent("profiles.json"))
        for (id, name) in [("Default", "personal"), ("Profile 15", "customer")] {
            let row = #"[{"url":"https://example.test/","title":"\#(name)","visitCount":2,"lastVisitTime":1}]"#
            try Data(row.utf8).write(to: root.appendingPathComponent(id + ".json"))
        }
        let defaults = isolatedDefaults()
        let history = ChromeHistory(defaults: defaults, importDirectory: root)
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
                                    tabs: BrowserTabStore(defaults: defaults), history: history)
        for (pane, choice, title) in [("A", nil, "personal"), ("B", "客户", "customer"), ("A", nil, "personal"),
                                     ("B", nil, "customer"), ("C", nil, "personal")] as [(String, String?, String)] {
            panel.switchPane(pane)
            if let choice { panel.switchCompany(choice) }
            for _ in 0..<100 where history.suggestions(for: "example").isEmpty {
                try await Task.sleep(nanoseconds: 10_000_000)
            }
            XCTAssertEqual(panel.controls.suggestions?("example").map(\.title), [title])
            XCTAssertEqual(panel.controls.companies.titleOfSelectedItem, title == "personal" ? "dipity" : "客户")
        }
        panel.switchCompany("没有历史的客户")
        XCTAssertEqual(panel.controls.suggestions?("example").count, 0)
    }

    private func makePanel(defaults: UserDefaults, tenants: TenantStore? = nil) -> MacBrowserPanel {
        MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: tenants ?? TenantStore(defaults: defaults),
                        tabs: BrowserTabStore(defaults: defaults), history: ChromeHistory(defaults: defaults, importDirectory: nil))
    }

    private func isolatedDefaults() -> UserDefaults {
        let name = "MacBrowserPanelTests.\(UUID())"
        let defaults = UserDefaults(suiteName: name)!
        addTeardownBlock { defaults.removePersistentDomain(forName: name) }
        return defaults
    }

    private func group(_ panel: MacBrowserPanel, pane: String) -> MacBrowserRuntimeGroup? {
        panel.groups[panel.groupKey(panel.tenants.currentCompany, pane: pane)]
    }

    func testPanelFollowsTowerThemeAndLetsGoWithoutOne() throws {
        let suite = "MacBrowserPanelTests-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let panel = makePanel(defaults: defaults)
        panel.applyTheme(try XCTUnwrap(ThemeTokens.decode(["type": "theme", "scheme": "light", "tokens": ["bg": "#ffffff"]], systemScheme: .dark)))
        XCTAssertEqual(panel.view.appearance?.name, .aqua, "系统自带的按钮跟 Tower 主题")
        XCTAssertNotNil(panel.view.layer?.backgroundColor)
        panel.applySystemFallback()
        XCTAssertNil(panel.view.appearance)
        XCTAssertNil(panel.view.layer?.backgroundColor, "没主题就透出窗口底色，别停在上一套颜色")
    }

    func testEachPaneKeepsItsOwnWebViewAndSwitchingBackRestoresIt() {
        let panel = makePanel(defaults: isolatedDefaults())
        panel.switchPane("A")
        let a = panel.webView
        panel.switchPane("A")
        XCTAssertTrue(panel.webView === a)
        panel.switchPane("B")
        XCTAssertFalse(panel.webView === a)
        XCTAssertEqual(panel.pane, "B")
        XCTAssertFalse(panel.webView.canGoBack)
        XCTAssertTrue(panel.webView.configuration.userContentController.userScripts.isEmpty)
        panel.switchPane("A")
        XCTAssertTrue(panel.webView === a)
    }

    func testTabsOfOnePaneAreInvisibleToAnotherAndRestoredOnReturn() {
        let panel = makePanel(defaults: isolatedDefaults())
        panel.switchPane("A")
        panel.open(URL(string: "https://example.test/a1")!)
        panel.newTab(url: URL(string: "https://example.test/a2")!)
        let aIDs = panel.tabs.map(\.id)
        XCTAssertEqual(aIDs.count, 2)
        panel.switchPane("B")
        XCTAssertEqual(panel.tabs.count, 1)
        XCTAssertNil(panel.tabs[0].url)
        panel.open(URL(string: "https://example.test/b1")!)
        XCTAssertEqual(panel.tabs.first?.url?.path, "/b1")
        panel.switchPane("A")
        XCTAssertEqual(panel.tabs.map(\.id), aIDs)
        XCTAssertEqual(panel.tabs.map { $0.url?.path }, ["/a1", "/a2"])
        panel.switchPane("B")
        XCTAssertEqual(panel.tabs.map { $0.url?.path }, ["/b1"])
    }

    func testNewPaneStartsBlankEvenWhenCompanyAlreadyHasTabs() {
        let defaults = isolatedDefaults()
        let tenants = TenantStore(defaults: defaults)
        tenants.currentCompany = "Example"
        tenants.remember(URL(string: "https://example.test/company-saved")!, for: "Example")
        let panel = makePanel(defaults: defaults, tenants: tenants)
        panel.switchPane("A")
        let neutralA = panel.webView.configuration.websiteDataStore
        panel.open(URL(string: "https://example.test/a-only")!)
        panel.switchPane("B")
        XCTAssertEqual(panel.tabs.count, 1)
        XCTAssertNil(panel.tabs[0].url)
        XCTAssertFalse(panel.webView.configuration.websiteDataStore === neutralA)
        XCTAssertFalse(panel.webView.configuration.websiteDataStore.isPersistent)
    }

    func testPaneTabsSurviveRelaunch() {
        let defaults = isolatedDefaults()
        let first = makePanel(defaults: defaults)
        first.switchPane("A")
        first.open(URL(string: "https://example.test/persisted-a")!)
        first.switchPane("B")
        first.open(URL(string: "https://example.test/persisted-b")!)
        first.tabStore.flush()
        let second = makePanel(defaults: defaults)
        second.switchPane("B")
        XCTAssertEqual(second.tabs.map { $0.url?.path }, ["/persisted-b"])
        second.switchPane("A")
        XCTAssertEqual(second.tabs.map { $0.url?.path }, ["/persisted-a"])
    }

    func testOnlyMostRecentPanesKeepLiveWebViewsOthersKeepURLOnly() {
        let panel = makePanel(defaults: isolatedDefaults())
        panel.isLoadingProbe = { _ in false }  // 沙箱里 WebContent 加载常悬而未决，这里只测 LRU 本身
        let limit = BrowserTabLifecycle.maxLivePanes
        let names = (0...limit + 1).map { "P\($0)" }
        for name in names {
            panel.switchPane(name)
            panel.open(URL(string: "https://example.test/\(name)")!)
        }
        let evicted = names.prefix(2), live = names.suffix(limit)
        for name in evicted {
            XCTAssertEqual(group(panel, pane: name)?.tabs.count, 0, name)
            XCTAssertEqual(group(panel, pane: name)?.state.current.url?.path, "/\(name)", "只留 URL")
        }
        for name in live { XCTAssertEqual(group(panel, pane: name)?.tabs.count, 1, name) }
        panel.switchPane("P0")
        XCTAssertEqual(panel.tabs.first?.url?.path, "/P0")
        XCTAssertEqual(panel.currentGroup.tabs.count, 1, "切回重新加载")
        XCTAssertEqual(group(panel, pane: "P2")?.tabs.count, 0, "挤出最久没用的")
    }

    func testLoadingPaneIsNotEvictedUntilALaterSwitch() {
        let panel = makePanel(defaults: isolatedDefaults())
        panel.switchPane("L")
        let state = panel.currentGroup.state
        let runtime = MacBrowserTabRuntime(id: state.selectedID, webView: LoadingWebView(), accounts: panel.accounts)
        panel.currentGroup.tabs[runtime.id] = runtime
        for name in (1...BrowserTabLifecycle.maxLivePanes).map({ "N\($0)" }) { panel.switchPane(name) }
        XCTAssertEqual(group(panel, pane: "L")?.tabs.count, 1, "加载中的会话先不驱逐")
        runtime.webView.stopLoading()
        (runtime.webView as? LoadingWebView)?.fakeLoading = false
        panel.switchPane("N1")
        XCTAssertEqual(group(panel, pane: "L")?.tabs.count, 0, "加载完下次切换再驱逐")
    }

    func testEachPaneRemembersItsOwnCompanyAcrossSwitchesAndRelaunch() {
        let defaults = isolatedDefaults()
        let panel = makePanel(defaults: defaults)
        panel.switchPane("A")
        panel.switchCompany("X")
        panel.open(URL(string: "https://x.example/a")!)
        panel.switchPane("B")
        XCTAssertNil(panel.tenants.currentCompany, "新会话必须先选客户")
        XCTAssertFalse(panel.webView.configuration.websiteDataStore.isPersistent)
        panel.switchCompany("Y")
        panel.open(URL(string: "https://y.example/b")!)
        for _ in 0..<2 {
            panel.switchPane("A")
            XCTAssertEqual(panel.tenants.currentCompany, "X")
            XCTAssertEqual(panel.tabs.map { $0.url?.host }, ["x.example"])
            panel.switchPane("B")
            XCTAssertEqual(panel.tenants.currentCompany, "Y")
            XCTAssertEqual(panel.tabs.map { $0.url?.host }, ["y.example"])
        }
        panel.tabStore.flush()
        let second = makePanel(defaults: defaults)
        second.switchPane("A")
        XCTAssertEqual(second.tenants.currentCompany, "X")
        XCTAssertEqual(second.tabs.map { $0.url?.host }, ["x.example"])
    }

    func testPrunePanesDropsGroupsOfGonePanesButNeverTheCurrentOne() {
        let panel = makePanel(defaults: isolatedDefaults())
        for name in ["A", "B", "C"] { panel.switchPane(name); panel.open(URL(string: "https://example.test/\(name)")!) }
        panel.tabStore.flush()
        XCTAssertEqual(Set(panel.tabStore.panes()), ["A", "B", "C"])
        panel.prunePanes(keeping: nil)
        panel.prunePanes(keeping: [])
        XCTAssertEqual(Set(panel.tabStore.panes()), ["A", "B", "C"], "拿不到/空列表不清")
        panel.prunePanes(keeping: ["A"])  // 当前是 C，不在活列表里也不能清
        panel.tabStore.flush()
        XCTAssertNil(group(panel, pane: "B"))
        XCTAssertNotNil(group(panel, pane: "C"))
        XCTAssertTrue(panel.paneOrder.contains("C"))
        XCTAssertEqual(Set(panel.tabStore.panes()), ["A", "C"])
        XCTAssertNil(panel.tenants.companyRecord(forPane: "B"))
        XCTAssertNotNil(panel.tenants.companyRecord(forPane: "C"))
        XCTAssertFalse(panel.tabStore.hasGroup(for: nil, pane: "B"))
    }

    func testPanesBridgeMessageOnlyPrunesWithAWellFormedStringArray() {
        let controller = MacWebController(model: AppModel())
        let panel = controller.browser
        for name in ["A", "B", "C"] { panel.switchPane(name); panel.open(URL(string: "https://example.test/\(name)")!) }
        for payload: Any in ["B", [1, 2], ["A", 2], [String]()] {
            controller.handlePanesMessage(["type": "browser", "op": "panes", "panes": payload])
            XCTAssertNotNil(group(panel, pane: "B"), "\(payload)")
        }
        controller.handlePanesMessage(["type": "browser", "op": "panes", "panes": ["A", "C"]])
        XCTAssertNil(group(panel, pane: "B"))
        XCTAssertNotNil(group(panel, pane: "A"))
    }

    func testSwitchingPanesWithinACompanyUsesPerPaneTabsButSharedLoginStore() {
        let defaults = isolatedDefaults()
        let tenants = TenantStore(defaults: defaults)
        tenants.currentCompany = "Example"
        let panel = makePanel(defaults: defaults, tenants: tenants)
        panel.switchPane("A")
        let web = panel.webView
        panel.switchPane("B")
        XCTAssertFalse(panel.webView === web)
        XCTAssertEqual(panel.pane, "B")
        panel.switchPane("A")
        XCTAssertTrue(panel.webView === web)
        panel.switchCompany("Other")
        XCTAssertFalse(panel.webView === web)
    }

    func testCompanySwitchRebuildsWebViewAndRestoresIndependentURLs() {
        let name = "MacTenantPanelTests.\(UUID())"
        let defaults = UserDefaults(suiteName: name)!
        defer { defaults.removePersistentDomain(forName: name) }
        let tenants = TenantStore(defaults: defaults)
        let first = URL(string: "https://first.example/path")!
        let second = URL(string: "https://second.example/path")!
        tenants.remember(first, for: "First")
        tenants.remember(second, for: "Second")
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: tenants, tabs: BrowserTabStore(defaults: defaults),
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        panel.switchPane("test")
        panel.switchCompany("First")
        let a = panel.webView
        XCTAssertEqual(a.configuration.websiteDataStore.identifier, tenants.identifier(for: "First"))
        XCTAssertEqual(panel.controls.address.stringValue, "", "新会话在公司下也是空白")
        panel.open(first)
        XCTAssertEqual(panel.controls.address.stringValue, first.absoluteString)
        panel.switchCompany("First")
        XCTAssertTrue(panel.webView === a)
        panel.switchCompany("Second")
        XCTAssertFalse(panel.webView === a)
        XCTAssertEqual(panel.webView.configuration.websiteDataStore.identifier, tenants.identifier(for: "Second"))
        XCTAssertEqual(panel.controls.address.stringValue, "")
        panel.open(second)
        XCTAssertEqual(panel.controls.address.stringValue, second.absoluteString)
        panel.switchCompany("First")
        XCTAssertEqual(panel.controls.address.stringValue, first.absoluteString)
        panel.switchCompany(nil)
        XCTAssertNil(panel.webView.configuration.websiteDataStore.identifier)
    }

    func testHistorySelectionUsesTheDisplayedSuggestions() {
        let controls = MacBrowserControls()
        let first = ChromeHistoryEntry(url: URL(string: "https://example.test/first")!, title: "First", visitCount: 2, lastVisitTime: 2)
        let second = ChromeHistoryEntry(url: URL(string: "https://example.test/second")!, title: "Second", visitCount: 1, lastVisitTime: 1)
        controls.suggestions = { query in query == "example" ? [first, second] : [second] }
        controls.address.stringValue = "example"
        controls.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification))
        controls.address.selectItem(at: 1)
        controls.address.stringValue = second.url.absoluteString
        var visited: URL?
        controls.visit = { visited = $0 }
        controls.comboBoxSelectionDidChange(Notification(name: NSComboBox.selectionDidChangeNotification))
        XCTAssertEqual(visited, second.url)
    }

    func testBrowserFollowsOnlyOpenedTrustedSessionAndRestoresAfterLeaving() {
        let controller = MacWebController(model: AppModel())
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 868),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.contentViewController = controller
        controller.view.layoutSubtreeIfNeeded()
        let oldWidth = controller.browserStore.width
        defer { controller.browserStore.width = oldWidth }
        let a = URL(string: "http://127.0.0.1:8792/s/A")!
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.setBrowserVisible(true, at: a)
        XCTAssertTrue(controller.browserVisible)
        XCTAssertFalse(controller.browserItem.isCollapsed)
        XCTAssertGreaterThanOrEqual(controller.browser.view.bounds.width, 300)
        let web = controller.browser.webView
        for path in ["http://127.0.0.1:8792/s/B", "http://127.0.0.1:8792/s",
                     "http://127.0.0.1:8792/docs", "https://untrusted.test/s/A"] {
            controller.followBrowserPane(URL(string: path))
            XCTAssertFalse(controller.browserVisible, path)
            XCTAssertTrue(controller.browserItem.isCollapsed, path)
            controller.view.layoutSubtreeIfNeeded()
            XCTAssertEqual(controller.mainContent.view.bounds.width, controller.view.bounds.width, accuracy: 2)
            controller.followBrowserPane(a)
            XCTAssertTrue(controller.browserVisible)
            XCTAssertTrue(controller.browser.webView === web)
        }
        controller.setBrowserVisible(false, at: a)
        controller.followBrowserPane(a)
        XCTAssertFalse(controller.browserVisible, "主动关闭后切回不应重新打开")
    }
}

private final class LoadingWebView: WKWebView {
    var fakeLoading = true
    override var isLoading: Bool { fakeLoading }
    init() { super.init(frame: .zero, configuration: WKWebViewConfiguration()) }
    required init?(coder: NSCoder) { fatalError() }
}
#endif
