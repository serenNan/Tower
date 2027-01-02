import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class TenantStoreTests: XCTestCase {
    func testCompanySelectionIsIndependentAcrossOpenWindows() {
        let suite = "TenantWindows.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let first = TenantStore(defaults: defaults)
        let second = TenantStore(defaults: defaults)
        first.currentCompany = "First"
        second.currentCompany = "Second"
        XCTAssertEqual(first.currentCompany, "First")
        XCTAssertEqual(TenantStore(defaults: defaults).currentCompany, "Second")
    }

    func testParsingFiltersUnsafeSitesAndKeepsCompanyOrder() throws {
        let data = Data(#"{"tenants":[{"company":"Example A","tenant":"a","sites":[{"title":"Main","url":"https://example.test/"},{"title":"Unsafe","url":"file:///tmp/test"}]},{"company":"Example B","tenant":"b","sites":[]}]}"#.utf8)
        let store = TenantStore(defaults: temporaryDefaults())
        try store.apply(data: data)
        XCTAssertEqual(store.tenants.map(\.company), ["Example A", "Example B"])
        XCTAssertEqual(store.tenants[0].sites.count, 1)
        XCTAssertEqual(store.tenants[0].sites[0].url.host, "example.test")
    }

    func testCompanyUUIDSelectionAndURLsPersistSeparately() {
        let defaults = temporaryDefaults()
        let store = TenantStore(defaults: defaults)
        let identifier = store.identifier(for: "Example A")
        XCTAssertNotEqual(identifier, store.identifier(for: "Example B"))
        store.currentCompany = "Example A"
        store.remember(URL(string: "https://example.test/a")!, for: "Example A")
        store.remember(URL(string: "https://example.test/b")!, for: "Example B")
        store.remember(URL(string: "file:///tmp/unsafe")!, for: "Example A")
        let restored = TenantStore(defaults: defaults)
        XCTAssertEqual(restored.identifier(for: "Example A"), identifier)
        XCTAssertEqual(restored.currentCompany, "Example A")
        XCTAssertEqual(restored.url(for: "Example A")?.path, "/a")
        XCTAssertEqual(restored.url(for: "Example B")?.path, "/b")
        restored.currentCompany = nil
        XCTAssertNil(restored.currentCompany)
    }

    func testFallbackDeduplicatesCompaniesAndUsesOnly8090() throws {
        let data = Data(#"[{"account":"fake-a","company":"Example A","company_field":"a","login_url":"https://example.test:8090/","password":"fake-secret"},{"account":"fake-b","company":"Example A","company_field":"a","login_url":"https://example.test:8090/","password":"fake-secret"}]"#.utf8)
        let store = TenantStore(defaults: temporaryDefaults())
        store.useFallback(accounts: try TenantAccountMetadata.parse(data))
        XCTAssertEqual(store.tenants.count, 1)
        XCTAssertEqual(store.tenants[0].sites.map(\.title), ["8090"])
        XCTAssertEqual(store.tenants[0].sites[0].url.port, 8090)
    }

    func testResponseCanBeParsedOffMainThreadBeforeApplying() throws {
        let data = Data(#"{"tenants":[{"company":"Background","tenant":"bg","sites":[]}]}"#.utf8)
        let done = expectation(description: "Background JSON parsing")
        let parsed = [Tenant(company: "Background", tenant: "bg", sites: [])]
        DispatchQueue.global(qos: .utility).async {
            XCTAssertFalse(Thread.isMainThread)
            XCTAssertEqual(try? TenantStore.parse(data: data), parsed)
            done.fulfill()
        }
        wait(for: [done], timeout: 2)
        let store = TenantStore(defaults: temporaryDefaults())
        XCTAssertTrue(store.tenants.isEmpty)
        store.apply(tenants: parsed)
        XCTAssertEqual(store.tenants.map(\.company), ["Background"])
    }

    func testRememberingTheSameURLDoesNotWritePreferencesAgain() {
        let suite = "TenantStoreWrites.\(UUID())"
        let defaults = TenantCountingDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = TenantStore(defaults: defaults)
        let url = URL(string: "https://example.test/unchanged")!
        store.remember(url, for: "Example")
        let writes = defaults.writes
        store.remember(url, for: "Example")
        XCTAssertEqual(defaults.writes, writes)
    }

    private func temporaryDefaults() -> UserDefaults {
        let suite = "TenantStoreTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        return defaults
    }
}

private final class TenantCountingDefaults: UserDefaults {
    var writes = 0
    override func set(_ value: Any?, forKey defaultName: String) {
        writes += 1
        super.set(value, forKey: defaultName)
    }
}
