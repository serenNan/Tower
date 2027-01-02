#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserLifecycleTests: XCTestCase {
    func testRestoringThirtyTabsCreatesOnlySelectedAndSelectionCreatesOneMore() {
        let (panel, _, _) = makePanel()
        let states = (0..<30).map { BrowserTabState(title: "Fake page \($0)") }
        panel.tabStore.save(BrowserTabGroup(tabs: states, selectedID: states[20].id), for: "Fake")
        panel.tabStore.flush()
        panel.activateCompany("Fake")
        XCTAssertEqual(panel.tabs.count, 30)
        XCTAssertEqual(panel.currentGroup.tabs.count, 1)
        XCTAssertNotNil(panel.currentGroup.tabs[states[20].id])
        let first = panel.webView
        panel.selectTab(states[2].id)
        XCTAssertEqual(panel.currentGroup.tabs.count, 2)
        panel.selectTab(states[20].id)
        XCTAssertTrue(panel.webView === first)
        XCTAssertEqual(panel.currentGroup.tabs.count, 2)
    }

    func testClosingUnloadedTabDoesNotCreateOrRecreateAnyViews() {
        let (panel, _, _) = makePanel()
        let states = (0..<30).map { BrowserTabState(title: "Fake page \($0)") }
        panel.tabStore.save(BrowserTabGroup(tabs: states, selectedID: states[20].id), for: "Fake")
        panel.tabStore.flush()
        panel.activateCompany("Fake")
        let selected = panel.webView
        panel.closeTab(states[0].id)
        XCTAssertEqual(panel.tabs.count, 29)
        XCTAssertEqual(panel.currentGroup.tabs.count, 1)
        XCTAssertTrue(panel.webView === selected)
        panel.closeTab(states[20].id)
        XCTAssertEqual(panel.tabs.count, 28)
        XCTAssertEqual(panel.currentGroup.tabs.count, 1)
        XCTAssertNotEqual(panel.currentTabID, states[20].id)
    }

    func testExpiredTargetEvictsBeforeActivationAndRestoresOnlySelection() {
        let (panel, _, _) = makePanel()
        var clock: TimeInterval = 0
        panel.now = { clock }
        panel.activateCompany("Fake A")
        let oldFirst = panel.webView
        let oldSelected = panel.newTab()
        let selectedID = panel.currentTabID
        panel.activateCompany("Fake B")
        clock = 900
        panel.activateCompany("Fake C")
        XCTAssertEqual(panel.groups["Fake A"]?.tabs.count, 2)
        oldSelected.pageZoom = 1.75
        clock = 900.01
        panel.activateCompany("Fake A")
        XCTAssertEqual(panel.currentTabID, selectedID)
        XCTAssertEqual(panel.tabs.count, 2)
        XCTAssertEqual(panel.currentGroup.tabs.count, 1)
        XCTAssertFalse(panel.webView === oldSelected)
        XCTAssertEqual(panel.webView.pageZoom, 1.75, accuracy: 0.001)
        XCTAssertNil(oldFirst.navigationDelegate)
        XCTAssertNil(oldSelected.uiDelegate)
        XCTAssertNil(oldFirst.superview)
        XCTAssertEqual(panel.currentGroup.lastUsedAt, clock)
    }

    func testDepartingCompanyTimestampIsUpdatedBeforeTheEvictionSweep() {
        let (panel, _, _) = makePanel()
        var clock: TimeInterval = 0
        panel.now = { clock }
        panel.activateCompany("Fake A")
        let active = panel.webView
        clock = 10_000
        panel.activateCompany("Fake B")
        XCTAssertEqual(panel.groups["Fake A"]?.lastUsedAt, clock)
        XCTAssertTrue(panel.groups["Fake A"]?.tabs.values.first?.webView === active)
    }

    func testHiddenTerminationDoesNotReloadUntilExplicitSelectedResume() {
        let (panel, _, _) = makePanel()
        panel.activateCompany("Fake")
        let group = panel.currentGroup
        let spy = ReloadSpyWebView(frame: .zero)
        let runtime = MacBrowserTabRuntime(id: group.state.selectedID, webView: spy, accounts: panel.accounts)
        group.tabs[runtime.id]?.close()
        group.tabs[runtime.id] = runtime
        panel.webViewWebContentProcessDidTerminate(spy)
        XCTAssertEqual(spy.reloadCount, 0)
        XCTAssertTrue(runtime.needsReload)
        panel.selectTab(runtime.id)
        XCTAssertEqual(spy.reloadCount, 0)
        XCTAssertTrue(runtime.needsReload)
        XCTAssertTrue(panel.resumeSelectedTab())
        XCTAssertEqual(spy.reloadCount, 1)
        XCTAssertFalse(runtime.needsReload)
        XCTAssertFalse(panel.resumeSelectedTab())
        XCTAssertEqual(spy.reloadCount, 1)
        panel.activateCompany("Other")
        panel.webViewWebContentProcessDidTerminate(spy)
        XCTAssertEqual(spy.reloadCount, 1)
        XCTAssertFalse(panel.resumeSelectedTab())
        XCTAssertEqual(spy.reloadCount, 1)
    }

    func testUnchangedRecordDoesNotWritePreferencesAgain() {
        let (panel, defaults, _) = makePanel()
        panel.activateCompany("Fake")
        panel.tabStore.flush()
        defaults.resetWrites()
        for _ in 0..<10 { XCTAssertFalse(panel.record(panel.currentRuntime, in: panel.currentGroup)) }
        panel.tabStore.flush()
        XCTAssertEqual(defaults.writeCount, 0)
        panel.webView.pageZoom = 1.25
        XCTAssertTrue(panel.record(panel.currentRuntime, in: panel.currentGroup))
        panel.tabStore.flush()
        XCTAssertEqual(defaults.writeCount, 1)
    }

    private func makePanel() -> (MacBrowserPanel, LifecycleDefaults, String) {
        let suite = "MacBrowserLifecycleTests.\(UUID())"
        let defaults = LifecycleDefaults(suiteName: suite)!
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
                                    tabs: BrowserTabStore(defaults: defaults),
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        return (panel, defaults, suite)
    }
}

private final class ReloadSpyWebView: WKWebView {
    var reloadCount = 0
    override func reload() -> WKNavigation? { reloadCount += 1; return nil }
}

private final class LifecycleDefaults: UserDefaults {
    private let lock = NSLock()
    private var writes = 0
    var writeCount: Int { lock.lock(); defer { lock.unlock() }; return writes }
    func resetWrites() { lock.lock(); writes = 0; lock.unlock() }
    override func set(_ value: Any?, forKey defaultName: String) {
        lock.lock(); writes += 1; lock.unlock()
        super.set(value, forKey: defaultName)
    }
}
#endif
