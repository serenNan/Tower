#if os(macOS)
import Foundation
import SQLite3
import XCTest
@testable import TowerMac

final class ChromeHistoryDiagnosticsTests: XCTestCase {
    func testMissingAndEmptyDirectoriesFailWithControlledProfilesDiagnostics() throws {
        let root = temporaryRoot()
        assertFailure(root, stage: .profiles, profiles: 0, failures: 0)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        assertFailure(root, stage: .profiles, profiles: 0, failures: 0)
    }

    func testAValidEmptyDatabaseIsSuccessfulAndDifferentFromNoReadableProfile() throws {
        let root = temporaryRoot()
        try createHistory(root.appendingPathComponent("Default/History"))
        let snapshot = try ChromeHistoryReader.read(directory: root)
        XCTAssertTrue(snapshot.entries.isEmpty)
        XCTAssertEqual(snapshot.diagnostics, ChromeHistoryDiagnostics(stage: .ready, profileCount: 1, readCount: 1))
        XCTAssertTrue(snapshot.diagnostics.status.contains("读取完成"))
    }

    func testInvalidDatabaseHasSafeStageInsteadOfRawErrorContent() throws {
        let root = temporaryRoot()
        let folder = root.appendingPathComponent("Default")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try Data("fake private URL https://private.example.test/ and fake title".utf8)
            .write(to: folder.appendingPathComponent("History"))
        assertFailure(root, stage: .database, profiles: 1, failures: 1)
    }

    func testSymlinkOnlyProfilesFailAndNeverReadTheirTargets() throws {
        let root = temporaryRoot(), outside = temporaryRoot()
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let history = outside.appendingPathComponent("History")
        try createHistory(history)
        let before = try Data(contentsOf: history)
        try FileManager.default.createSymbolicLink(at: root.appendingPathComponent("Default"), withDestinationURL: outside)
        let folder = root.appendingPathComponent("Profile 1")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try FileManager.default.createSymbolicLink(at: folder.appendingPathComponent("History"), withDestinationURL: history)
        assertFailure(root, stage: .profiles, profiles: 2, failures: 2)
        XCTAssertEqual(try Data(contentsOf: history), before)
    }

    func testSidecarSymlinkFailureIsCopyStageAndLeavesOriginalUntouched() throws {
        let root = temporaryRoot()
        let file = root.appendingPathComponent("Default/History")
        try createHistory(file)
        let before = try Data(contentsOf: file)
        try FileManager.default.createSymbolicLink(at: URL(fileURLWithPath: file.path + "-wal"), withDestinationURL: file)
        assertFailure(root, stage: .copy, profiles: 1, failures: 1)
        XCTAssertEqual(try Data(contentsOf: file), before)
    }

    func testPartialFailureStillReadsEveryRemainingProfileAndReportsSafeCounts() throws {
        let root = temporaryRoot()
        try createHistory(root.appendingPathComponent("Default/History"))
        let corrupt = root.appendingPathComponent("Profile 1")
        try FileManager.default.createDirectory(at: corrupt, withIntermediateDirectories: true)
        try Data("not a database".utf8).write(to: corrupt.appendingPathComponent("History"))
        try createHistory(root.appendingPathComponent("Profile 7/History"), withRow: true)
        let snapshot = try ChromeHistoryReader.read(directory: root)
        XCTAssertEqual(snapshot.entries.count, 1)
        XCTAssertEqual(snapshot.diagnostics,
                       ChromeHistoryDiagnostics(stage: .ready, profileCount: 3, readCount: 2, failureCount: 1, entryCount: 1))
        XCTAssertFalse(snapshot.diagnostics.status.contains("private.example.test"))
        XCTAssertFalse(snapshot.diagnostics.status.contains("Fake private title"))
        XCTAssertFalse(snapshot.diagnostics.status.contains(root.path))
    }

    private func assertFailure(_ root: URL, stage: ChromeHistoryDiagnostics.Stage, profiles: Int, failures: Int,
                               file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertThrowsError(try ChromeHistoryReader.read(directory: root), file: file, line: line) { error in
            guard let controlled = error as? ChromeHistoryReadError else {
                XCTFail("Expected controlled reader diagnostics", file: file, line: line); return
            }
            XCTAssertEqual(controlled.diagnostics,
                           ChromeHistoryDiagnostics(stage: stage, profileCount: profiles, failureCount: failures),
                           file: file, line: line)
            XCTAssertFalse(controlled.localizedDescription.contains(root.path), file: file, line: line)
            XCTAssertFalse(controlled.diagnostics.status.contains("private.example.test"), file: file, line: line)
        }
    }

    private func temporaryRoot() -> URL {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("FakeHistory-\(UUID())")
        addTeardownBlock { try? FileManager.default.removeItem(at: root) }
        return root
    }

    private func createHistory(_ file: URL, withRow: Bool = false) throws {
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        var database: OpaquePointer?
        XCTAssertEqual(sqlite3_open(file.path, &database), SQLITE_OK)
        defer { sqlite3_close(database) }
        let sql = "CREATE TABLE urls (url TEXT, title TEXT, visit_count INTEGER, last_visit_time INTEGER);"
            + (withRow ? "INSERT INTO urls VALUES ('https://private.example.test/path', 'Fake private title', 1, 1);" : "")
        XCTAssertEqual(sqlite3_exec(database, sql, nil, nil, nil), SQLITE_OK)
    }
}
#endif
