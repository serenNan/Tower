#if os(macOS)
import XCTest
@testable import TowerMac

final class ScopedBookmarkFileTests: XCTestCase {
    private var defaults: UserDefaults!
    private var suite: String!

    override func setUp() {
        super.setUp()
        suite = "ScopedBookmarkFileTests.\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suite)
    }

    override func tearDown() {
        defaults.removePersistentDomain(forName: suite)
        super.tearDown()
    }

    func test_save_then_open_access_returns_the_directory() throws {
        let dir = try makeDirectory()
        defer { try? FileManager.default.removeItem(at: dir) }
        let file = ScopedBookmarkFile(key: "k", defaults: defaults)

        try file.save(dir)
        let lease = try file.openAccess()
        defer { lease.release() }

        XCTAssertEqual(lease.url.resolvingSymlinksInPath().path, dir.resolvingSymlinksInPath().path)
    }

    /// 沙盒时期写入的书签可能不带 scope，用 scope 选项解析会报格式错，必须能退回普通解析。
    func test_open_access_accepts_bookmark_saved_without_scope() throws {
        let dir = try makeDirectory()
        defer { try? FileManager.default.removeItem(at: dir) }
        let plain = try dir.bookmarkData(options: [.securityScopeAllowOnlyReadAccess],
                                        includingResourceValuesForKeys: nil, relativeTo: nil)
        defaults.set(plain, forKey: "k")

        let lease = try ScopedBookmarkFile(key: "k", defaults: defaults).openAccess()
        defer { lease.release() }

        XCTAssertEqual(lease.url.resolvingSymlinksInPath().path, dir.resolvingSymlinksInPath().path)
    }

    func test_open_access_without_bookmark_reports_missing() {
        XCTAssertThrowsError(try ScopedBookmarkFile(key: "absent", defaults: defaults).openAccess()) { error in
            XCTAssertEqual(error as? ScopedBookmarkFile.AccessError, .missingBookmark)
        }
    }

    func test_lease_release_is_idempotent() throws {
        let dir = try makeDirectory()
        defer { try? FileManager.default.removeItem(at: dir) }
        let file = ScopedBookmarkFile(key: "k", defaults: defaults)
        try file.save(dir)
        let lease = try file.openAccess()
        lease.release()
        lease.release()
        XCTAssertTrue(FileManager.default.fileExists(atPath: lease.url.path))
    }

    private func makeDirectory() throws -> URL {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }
}
#endif
