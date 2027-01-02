import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserTabStoreTests: XCTestCase {
    func testSaveIsImmediatelyReadableWithoutSynchronousDiskWrite() {
        let suite = "BrowserTabDebounceTests.\(UUID())"
        let defaults = CountingTabDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = BrowserTabStore(defaults: defaults)
        var group = BrowserTabGroup()
        _ = group.add(title: "Latest selection")
        store.save(group, for: "Example")
        XCTAssertEqual(store.group(for: "Example"), group)
        XCTAssertTrue(store.hasGroup(for: "Example"))
        XCTAssertEqual(defaults.writes.count, 0)
        XCTAssertFalse(defaults.writes.contains { $0.wasMainThread })
        store.flush()
        XCTAssertEqual(BrowserTabStore(defaults: defaults).group(for: "Example"), group)
        XCTAssertEqual(defaults.writes.count, 1)
        XCTAssertFalse(defaults.writes.contains { $0.wasMainThread })
    }

    func testContextsPersistURLsSelectionAndMetadataWithoutKeyCollisions() throws {
        let suite = "BrowserTabStoreTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = BrowserTabStore(defaults: defaults)
        for company in [nil, "", "default", "company.default", "测试公司"] as [String?] {
            XCTAssertFalse(store.hasGroup(for: company))
            var group = store.group(for: company)
            let id = group.add(url: URL(string: "https://example.test/\(company?.count ?? 999)"), title: company ?? "默认")
            group.update(id, zoom: 1.25)
            store.save(group, for: company)
            store.flush()
            let restored = BrowserTabStore(defaults: defaults).group(for: company)
            XCTAssertEqual(restored.selectedID, id)
            XCTAssertEqual(restored.current, group.current)
            XCTAssertTrue(store.hasGroup(for: company))
        }
        XCTAssertEqual(store.group(for: nil).current.title, "默认")
        XCTAssertEqual(store.group(for: "default").current.title, "default")
    }

    func testBlankTabsAreNotLeftoverPages() {
        let suite = "BrowserTabStoreTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = BrowserTabStore(defaults: defaults)
        store.save(BrowserTabGroup(), for: nil, pane: "w1:p1")
        store.save(BrowserTabGroup(tabs: [BrowserTabState(url: URL(string: "https://example.com/")!)]), for: "公司 A", pane: "w1:p10")
        XCTAssertFalse(store.keepsPages("w1:p1"))
        XCTAssertTrue(store.keepsPages("w1:p10"))
        XCTAssertFalse(store.keepsPages("w1:p2"))
        store.flush()
    }

    func testClosedFinalBlankDoesNotLookLikeMissingMigrationState() {
        let suite = "BrowserTabStoreTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = BrowserTabStore(defaults: defaults)
        var group = BrowserTabGroup()
        group.close(group.selectedID)
        store.save(group, for: "测试公司")
        XCTAssertTrue(store.hasGroup(for: "测试公司"))
        XCTAssertEqual(store.group(for: "测试公司").tabs.count, 1)
        XCTAssertNil(store.group(for: "测试公司").current.url)
        store.flush()
    }

    func testRapidSavesCoalescePerContextAndSkipUnchangedOrAlreadyPersistedGroups() {
        let suite = "BrowserTabDebounceTests.\(UUID())"
        let defaults = CountingTabDefaults(suiteName: suite)!
        let store = BrowserTabStore(defaults: defaults)
        defer { store.flush(); defaults.removePersistentDomain(forName: suite) }
        var first = BrowserTabGroup(), second = BrowserTabGroup()
        for index in 0..<20 {
            first.update(first.selectedID, title: "Latest A \(index)")
            second.update(second.selectedID, title: "Latest B \(index)")
            store.save(first, for: nil)
            store.save(second, for: "Example")
        }
        store.flush()
        XCTAssertEqual(defaults.writes.count, 2)
        XCTAssertEqual(store.group(for: nil), first)
        XCTAssertEqual(store.group(for: "Example"), second)
        for _ in 0..<20 { store.save(first, for: nil); store.save(second, for: "Example") }
        store.flush()
        XCTAssertEqual(defaults.writes.count, 2)
        let cold = BrowserTabStore(defaults: defaults)
        cold.save(second, for: "Example")
        cold.flush()
        XCTAssertEqual(defaults.writes.count, 2)
        XCTAssertFalse(defaults.writes.contains { $0.wasMainThread })
    }

    func testTimerPersistsTheLatestSelectionOnceAfterTheDebounceInterval() {
        let suite = "BrowserTabDebounceTests.\(UUID())"
        let defaults = CountingTabDefaults(suiteName: suite)!
        let store = BrowserTabStore(defaults: defaults)
        defer { defaults.onWrite = nil; store.flush(); defaults.removePersistentDomain(forName: suite) }
        let written = expectation(description: "one delayed background write")
        defaults.onWrite = { _ in written.fulfill() }
        var group = BrowserTabGroup()
        let started = ProcessInfo.processInfo.systemUptime
        for index in 0..<20 { group.add(title: "Tab \(index)"); store.save(group, for: "Example") }
        XCTAssertEqual(defaults.writes.count, 0)
        wait(for: [written], timeout: 0.8)
        XCTAssertGreaterThanOrEqual(ProcessInfo.processInfo.systemUptime - started, 0.29)
        XCTAssertEqual(defaults.writes.count, 1)
        XCTAssertFalse(defaults.writes.contains { $0.wasMainThread })
        XCTAssertEqual(BrowserTabStore(defaults: defaults).group(for: "Example").selectedID, group.selectedID)
    }

    func testReleasingStoreFlushesFinalSelectionWithoutKeepingItAlive() {
        let suite = "BrowserTabDebounceTests.\(UUID())"
        let defaults = CountingTabDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        var store: BrowserTabStore? = BrowserTabStore(defaults: defaults)
        weak let weakStore = store
        var group = BrowserTabGroup()
        group.add(title: "Last selection")
        store?.save(group, for: "Example")
        store = nil
        XCTAssertNil(weakStore)
        XCTAssertEqual(BrowserTabStore(defaults: defaults).group(for: "Example"), group)
        XCTAssertEqual(defaults.writes.count, 1)
        XCTAssertFalse(defaults.writes.contains { $0.wasMainThread })
    }

    func testConcurrentCompanySavesDoNotLoseTheirOwnLatestGroup() {
        let suite = "BrowserTabDebounceTests.\(UUID())"
        let defaults = CountingTabDefaults(suiteName: suite)!
        let store = BrowserTabStore(defaults: defaults)
        defer { store.flush(); defaults.removePersistentDomain(forName: suite) }
        DispatchQueue.concurrentPerform(iterations: 4) { company in
            var group = BrowserTabGroup()
            for version in 0..<20 {
                group.update(group.selectedID, title: "\(company):\(version)")
                store.save(group, for: "Company \(company)")
                XCTAssertEqual(store.group(for: "Company \(company)"), group)
            }
        }
        store.flush()
        let restored = BrowserTabStore(defaults: defaults)
        for company in 0..<4 { XCTAssertEqual(restored.group(for: "Company \(company)").current.title, "\(company):19") }
        XCTAssertEqual(defaults.writes.count, 4)
    }

    func testDefaultsNotificationCanReenterSaveAndFlushWithoutStaleDiskCache() {
        let suite = "BrowserTabDebounceTests.\(UUID())"
        let defaults = CountingTabDefaults(suiteName: suite)!
        let store = BrowserTabStore(defaults: defaults)
        defer { defaults.onWrite = nil; store.flush(); defaults.removePersistentDomain(forName: suite) }
        var first = BrowserTabGroup(), second = BrowserTabGroup()
        first.update(first.selectedID, title: "A")
        second.update(second.selectedID, title: "B")
        defaults.onWrite = { _ in
            defaults.onWrite = nil
            store.save(second, for: "Example")
            store.flush()
        }
        store.save(first, for: "Example")
        store.flush()
        XCTAssertEqual(BrowserTabStore(defaults: defaults).group(for: "Example"), second)
        store.save(first, for: "Example")
        store.flush()
        XCTAssertEqual(BrowserTabStore(defaults: defaults).group(for: "Example"), first)
        XCTAssertEqual(defaults.writes.count, 3)
    }

    func testColdReadCompletesBeforeAnUnrelatedBlockedWriterIsReleased() {
        let suite = "BrowserTabDebounceTests.\(UUID())"
        let defaults = BlockingTabDefaults(suiteName: suite)!
        let store = BrowserTabStore(defaults: defaults)
        defer { store.flush(); defaults.removePersistentDomain(forName: suite) }
        let saved = BrowserTabGroup()
        defaults.set(try! JSONEncoder().encode(saved), forKey: "tower.browser.tabs.company.Existing")
        let entered = expectation(description: "writer is blocked")
        let read = expectation(description: "cold read precedes writer release")
        let flushed = expectation(description: "writer released")
        let readerReturned = DispatchSemaphore(value: 0)
        defaults.beforeBlockedWrite = { entered.fulfill() }
        store.save(BrowserTabGroup(), for: "Blocked")
        DispatchQueue.global().async { store.flush(); flushed.fulfill() }
        wait(for: [entered], timeout: 0.8)
        let selected = saved.selectedID
        DispatchQueue.global().async {
            XCTAssertEqual(store.group(for: "Existing").selectedID, selected)
            read.fulfill()
            readerReturned.signal()
        }
        let result = XCTWaiter.wait(for: [read], timeout: 0.5)
        defaults.releaseWriter.signal()
        XCTAssertEqual(result, .completed)
        wait(for: [flushed], timeout: 0.8)
        XCTAssertEqual(readerReturned.wait(timeout: .now() + 0.8), .success)
    }

    func testAnotherStoreCanSaveAPreviouslyUnseenCompany() {
        let suite = "BrowserTabDebounceTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        let first = BrowserTabStore(defaults: defaults), second = BrowserTabStore(defaults: defaults)
        defer { first.flush(); second.flush(); defaults.removePersistentDomain(forName: suite) }
        _ = first.group(for: "Previously read")
        var latest = BrowserTabGroup()
        latest.add(title: "Created in another window")
        second.save(latest, for: "New company")
        second.flush()
        XCTAssertTrue(first.hasGroup(for: "New company"))
        XCTAssertEqual(first.group(for: "New company"), latest)
    }

    func testDecodingFiltersUnsafeTabsAndFixesMissingSelection() throws {
        let safe = UUID()
        let data = try JSONSerialization.data(withJSONObject: ["tabs": [
            ["id": safe.uuidString, "url": "https://safe.test", "title": "Safe", "zoom": 1],
            ["id": UUID().uuidString, "url": "file:///private/a", "title": "Unsafe", "zoom": 1]
        ], "selectedID": UUID().uuidString])
        let group = try JSONDecoder().decode(BrowserTabGroup.self, from: data)
        XCTAssertEqual(group.tabs.count, 1)
        XCTAssertEqual(group.selectedID, safe)
    }
}

private final class CountingTabDefaults: UserDefaults, @unchecked Sendable {
    struct Write { let key: String; let wasMainThread: Bool }
    private let lock = NSLock()
    private var recorded: [Write] = []
    private var listener: ((Write) -> Void)?
    var writes: [Write] { lock.lock(); defer { lock.unlock() }; return recorded }
    var onWrite: ((Write) -> Void)? {
        get { lock.lock(); defer { lock.unlock() }; return listener }
        set { lock.lock(); listener = newValue; lock.unlock() }
    }

    override func set(_ value: Any?, forKey defaultName: String) {
        super.set(value, forKey: defaultName)
        guard defaultName.hasPrefix("tower.browser.tabs.") else { return }
        lock.lock()
        let write = Write(key: defaultName, wasMainThread: Thread.isMainThread)
        recorded.append(write)
        let listener = listener
        lock.unlock()
        listener?(write)
    }
}

private final class BlockingTabDefaults: UserDefaults, @unchecked Sendable {
    let releaseWriter = DispatchSemaphore(value: 0)
    var beforeBlockedWrite: (() -> Void)?

    override func set(_ value: Any?, forKey defaultName: String) {
        if defaultName == "tower.browser.tabs.company.Blocked" {
            beforeBlockedWrite?()
            releaseWriter.wait()
        }
        super.set(value, forKey: defaultName)
    }
}
