#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserPermissionTests: XCTestCase {
    func testInvalidOpenDoesNotRequestAccountsOrReadHistory() {
        let panel = makePanel()
        panel.didOpenBrowser(base: nil, isCurrent: { false })
        XCTAssertFalse(panel.didRequestAccounts)
        XCTAssertNil(panel.history.status)
    }

    func testOpenInvalidatedBetweenPermissionStagesStopsBeforeHistoryOrResume() {
        let panel = makePanel()
        panel.didRequestAccounts = true
        var checks = 0
        panel.didOpenBrowser(base: nil, isCurrent: { checks += 1; return checks == 1 })
        XCTAssertGreaterThanOrEqual(checks, 2)
        XCTAssertNil(panel.history.status)
        XCTAssertTrue(panel.sitesRefreshGate.begin(at: 0), "过期准备不应消耗网址刷新预算")
    }

    private func makePanel() -> MacBrowserPanel {
        let name = "MacBrowserPermissionTests.\(UUID())"
        let defaults = UserDefaults(suiteName: name)!
        addTeardownBlock { defaults.removePersistentDomain(forName: name) }
        let history = ChromeHistory(defaults: defaults, readHistory: { [] })
        return MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
                               tabs: BrowserTabStore(defaults: defaults), history: history)
    }
}
#endif
