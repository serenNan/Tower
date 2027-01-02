#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserTabTitleTests: XCTestCase {
    func testRealDocumentTitleReplacesOldMetadataWithoutRenamingTheSite() {
        let web = TitleFixtureWebView()
        let (panel, group, runtime) = makeContext(web: web)
        web.currentURL = URL(string: "https://new.example.test/")
        web.documentTitle = "demo-docs-tools"
        XCTAssertTrue(panel.record(runtime, in: group))
        XCTAssertEqual(group.state.current.title, "demo-docs-tools")
    }

    func testActualNilAndEmptyDocumentTitlesClearThePreviousPageTitle() {
        for value in [nil, ""] as [String?] {
            let web = TitleFixtureWebView()
            let (panel, group, runtime) = makeContext(web: web)
            web.currentURL = URL(string: "https://new.example.test/")
            web.documentTitle = value
            XCTAssertTrue(panel.record(runtime, in: group))
            XCTAssertEqual(group.state.current.title, "")
            XCTAssertEqual(group.state.current.url?.host, "new.example.test")
        }
    }

    func testOrdinaryModelUpdateWithOmittedTitleStillPreservesMetadata() {
        var group = BrowserTabGroup()
        let id = group.selectedID
        group.update(id, url: URL(string: "https://example.test/"), title: "Preserved title")
        group.update(id, zoom: 1.5)
        XCTAssertEqual(group.current.title, "Preserved title")
        XCTAssertEqual(group.current.url?.host, "example.test")
        XCTAssertEqual(group.current.zoom, 1.5)
    }

    func testLocalWebKitDocumentWithoutATitleClearsOldMetadata() async {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let web = WKWebView(frame: .zero, configuration: config)
        let (panel, group, runtime) = makeContext(web: web)
        let loaded = expectation(description: "local untitled document finishes")
        let navigation = TitleNavigationProbe(loaded: loaded)
        web.navigationDelegate = navigation
        web.loadHTMLString("<html><body>Untitled local fixture</body></html>", baseURL: nil)
        await fulfillment(of: [loaded], timeout: 5)
        XCTAssertTrue(web.title?.isEmpty ?? true)
        panel.record(runtime, in: group)
        XCTAssertEqual(group.state.current.title, "")
    }

    private func makeContext(web: WKWebView) -> (MacBrowserPanel, MacBrowserRuntimeGroup, MacBrowserTabRuntime) {
        _ = NSApplication.shared
        let suite = "MacBrowserTabTitleTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
                                    tabs: BrowserTabStore(defaults: defaults),
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        var state = BrowserTabGroup()
        state.update(state.selectedID, url: URL(string: "https://old.example.test/"), title: "Old document title")
        let group = MacBrowserRuntimeGroup(company: "Fake", dataStore: .nonPersistent(), state: state)
        let runtime = MacBrowserTabRuntime(id: state.selectedID, webView: web, accounts: panel.accounts)
        group.tabs[runtime.id] = runtime
        panel.groups["Fake"] = group
        addTeardownBlock { panel.tabStore.flush(); defaults.removePersistentDomain(forName: suite) }
        return (panel, group, runtime)
    }
}

private final class TitleFixtureWebView: WKWebView {
    var currentURL: URL?
    var documentTitle: String?
    override var url: URL? { currentURL }
    override var title: String? { documentTitle }
}

private final class TitleNavigationProbe: NSObject, WKNavigationDelegate {
    let loaded: XCTestExpectation
    init(loaded: XCTestExpectation) { self.loaded = loaded }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { loaded.fulfill() }
}
#endif
