#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserRefreshTests: XCTestCase {
    func testSiteFallbackAlsoUsesTheAttemptBudgetAndForceBypassesIt() {
        let panel = makePanel()
        var clock = 0.0
        panel.now = { clock }
        panel.accountMetadata = [account("First")]
        panel.refreshSites()
        XCTAssertEqual(panel.tenants.tenants.map(\.company), ["First"])
        panel.accountMetadata = [account("Second")]
        clock = 599.999
        panel.refreshSites()
        XCTAssertEqual(panel.tenants.tenants.map(\.company), ["First"])
        clock = 600
        panel.refreshSites()
        XCTAssertEqual(panel.tenants.tenants.map(\.company), ["Second"])
        panel.accountMetadata = [account("Third")]
        panel.refreshSites(force: true)
        XCTAssertEqual(panel.tenants.tenants.map(\.company), ["Third"])
    }

    func testRepeatedShowDoesNotCancelAnExistingSiteRequest() {
        let panel = makePanel()
        let task = Task<Void, Never> { try? await Task.sleep(nanoseconds: 1_000_000_000) }
        defer { task.cancel(); panel.sitesTask = nil }
        panel.sitesTask = task
        panel.refreshSites()
        XCTAssertFalse(task.isCancelled)
        XCTAssertTrue(panel.sitesRefreshGate.begin(at: 0))
    }

    private func makePanel() -> MacBrowserPanel {
        _ = NSApplication.shared
        let suite = "MacBrowserRefreshTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        return MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
                               tabs: BrowserTabStore(defaults: defaults),
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
    }

    private func account(_ company: String) -> TenantAccountMetadata {
        TenantAccountMetadata(company: company, companyField: "fake", loginURL: URL(string: "https://example.test:8090/")!, role: nil)
    }
}
#endif
