#if os(macOS)
import Foundation
import SQLite3
import XCTest
@testable import TowerMac

final class ChromeHistoryTests: XCTestCase {
    func testNoSupportedHistoryFilesIsAReadFailureRatherThanEmptySuccess() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        XCTAssertThrowsError(try ChromeHistoryReader.load(directory: root))
    }

    func testMatchesURLAndTitleAndRanksByPopularityThenRecency() {
        let old = entry("https://example.test/old", count: 9, time: 1)
        let recent = entry("https://example.test/new", count: 9, time: 2)
        let popular = entry("https://other.test/", title: "Example 帮助", count: 10, time: 0)
        let unrelated = entry("https://other.test/no", count: 100, time: 10)
        XCTAssertEqual(ChromeHistoryReader.suggestions(in: [old, unrelated, popular, recent], for: "EXAMPLE"),
                       [popular, recent, old])
        XCTAssertEqual(ChromeHistoryReader.suggestions(in: [old, recent], for: "example.test/n", limit: 1), [recent])
        XCTAssertTrue(ChromeHistoryReader.suggestions(in: [old], for: "  ").isEmpty)
        XCTAssertTrue(ChromeHistoryReader.suggestions(in: [old], for: "example", limit: 0).isEmpty)
    }

    func testLoadsOnlyExpectedHistoryCopiesAndLeavesSourceUnchanged() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        try createHistory(root.appendingPathComponent("Default/History"), rows: [
            "('https://example.test/a', '甲', 2, 100)",
            "('https://example.test/b', '乙', 7, 200)",
            "('file:///private/secret', 'ignore', 100, 999)",
        ])
        try createHistory(root.appendingPathComponent("Profile 7/History"), rows: [
            "('https://example.test/a', '甲新版', 5, 300)",
        ])
        try createHistory(root.appendingPathComponent("Profile 8/History"), rows: [
            "('https://ignored.test/', 'ignored', 99, 999)",
        ])
        let source = root.appendingPathComponent("Default/History")
        let before = try Data(contentsOf: source)
        let entries = try ChromeHistoryReader.load(directory: root, limit: 100)
        XCTAssertEqual(ChromeHistoryReader.suggestions(in: entries, for: "example").map(\.visitCount), [7, 5])
        XCTAssertEqual(try Data(contentsOf: source), before)
        XCTAssertEqual(entries.count, 2)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: root.path).sorted(),
                       ["Default", "Profile 7", "Profile 8"])
    }

    func testLimitAndInvalidDatabaseAndEscapingSymlink() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let outside = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer {
            try? FileManager.default.removeItem(at: root)
            try? FileManager.default.removeItem(at: outside)
        }
        try createHistory(root.appendingPathComponent("Default/History"), rows: [
            "('https://example.test/a', 'a', 2, 100)", "('https://example.test/b', 'b', 7, 200)",
        ])
        XCTAssertEqual(try ChromeHistoryReader.load(directory: root, limit: 1).map(\.visitCount), [7])
        try createHistory(outside.appendingPathComponent("History"), rows: [
            "('https://outside.test/', 'outside', 99, 999)",
        ])
        try FileManager.default.createSymbolicLink(at: root.appendingPathComponent("Profile 1"), withDestinationURL: outside)
        XCTAssertEqual(try ChromeHistoryReader.load(directory: root).count, 2)

        // 目录内的链接也必须拒绝，避免复制链接后实际打开原 History 或其他数据库。
        let isolated = root.appendingPathComponent("isolated")
        let archived = isolated.appendingPathComponent("Archive/History")
        let other = isolated.appendingPathComponent("Other.sqlite")
        try createHistory(archived, rows: ["('https://archive.test/', 'archive', 99, 999)"])
        try createHistory(other, rows: ["('https://other.test/', 'other', 99, 999)"])
        let archivedBefore = try Data(contentsOf: archived), otherBefore = try Data(contentsOf: other)
        try FileManager.default.createSymbolicLink(at: isolated.appendingPathComponent("Profile 1"),
                                                   withDestinationURL: archived.deletingLastPathComponent())
        for (profile, target) in [("Profile 2", archived), ("Profile 3", other)] {
            let folder = isolated.appendingPathComponent(profile)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try FileManager.default.createSymbolicLink(at: folder.appendingPathComponent("History"), withDestinationURL: target)
        }
        XCTAssertThrowsError(try ChromeHistoryReader.load(directory: isolated))
        XCTAssertEqual(try Data(contentsOf: archived), archivedBefore)
        XCTAssertEqual(try Data(contentsOf: other), otherBefore)
        try Data("not sqlite".utf8).write(to: root.appendingPathComponent("Default/History"))
        XCTAssertThrowsError(try ChromeHistoryReader.load(directory: root))
    }

    func testActiveWALIncludesUncheckpointedURLsWithoutChangingSourceFiles() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let file = root.appendingPathComponent("Default/History")
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        var database: OpaquePointer?
        XCTAssertEqual(sqlite3_open(file.path, &database), SQLITE_OK)
        defer { sqlite3_close(database) }
        let sql = "PRAGMA journal_mode=WAL; PRAGMA wal_autocheckpoint=0;"
            + "CREATE TABLE urls (url TEXT, title TEXT, visit_count INTEGER, last_visit_time INTEGER);"
            + "INSERT INTO urls VALUES ('https://recent.test/wal', 'Not checkpointed', 9, 123);"
        XCTAssertEqual(sqlite3_exec(database, sql, nil, nil, nil), SQLITE_OK)
        let files = [file, URL(fileURLWithPath: file.path + "-wal"), URL(fileURLWithPath: file.path + "-shm")]
        let before = try files.map { try Data(contentsOf: $0) }
        let entries = try ChromeHistoryReader.load(directory: root)
        XCTAssertEqual(entries.map(\.url.absoluteString), ["https://recent.test/wal"])
        XCTAssertEqual(try files.map { try Data(contentsOf: $0) }, before)
    }

    func testSnapshotCopiesJournalWithMatchingNameAndRejectsSidecarSymlinks() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let file = root.appendingPathComponent("Default/History")
        try createHistory(file, rows: ["('https://example.test/', 'example', 1, 1)"])
        let journal = URL(fileURLWithPath: file.path + "-journal")
        let content = Data("fake journal bytes, never opened by SQLite".utf8)
        try content.write(to: journal)
        let copy = root.appendingPathComponent("History-0")
        try ChromeHistoryReader.copySnapshot(from: file, to: copy)
        XCTAssertEqual(try Data(contentsOf: URL(fileURLWithPath: copy.path + "-journal")), content)
        XCTAssertEqual(try Data(contentsOf: copy), try Data(contentsOf: file))
        XCTAssertEqual(try Data(contentsOf: journal), content)
        try FileManager.default.removeItem(at: journal)
        for suffix in ["-wal", "-journal"] {
            let linked = URL(fileURLWithPath: file.path + suffix)
            try FileManager.default.createSymbolicLink(at: linked, withDestinationURL: copy)
            let destination = root.appendingPathComponent(UUID().uuidString)
            XCTAssertThrowsError(try ChromeHistoryReader.copySnapshot(from: file, to: destination))
            XCTAssertFalse(FileManager.default.fileExists(atPath: destination.path + suffix))
            try FileManager.default.removeItem(at: linked)
        }
    }

    private func entry(_ url: String, title: String = "", count: Int, time: Int64) -> ChromeHistoryEntry {
        ChromeHistoryEntry(url: URL(string: url)!, title: title, visitCount: count, lastVisitTime: time)
    }

    private func createHistory(_ file: URL, rows: [String]) throws {
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        var database: OpaquePointer?
        XCTAssertEqual(sqlite3_open(file.path, &database), SQLITE_OK)
        defer { sqlite3_close(database) }
        let sql = "CREATE TABLE urls (url TEXT, title TEXT, visit_count INTEGER, last_visit_time INTEGER);"
            + "INSERT INTO urls VALUES " + rows.joined(separator: ",") + ";"
        XCTAssertEqual(sqlite3_exec(database, sql, nil, nil, nil), SQLITE_OK)
    }
}
#endif
