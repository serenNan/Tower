#if os(macOS)
import Foundation
#if !NATIVE_DROP_STANDALONE
import XCTest
@testable import TowerMac
#endif

private enum DropCheckError: Error { case assertion(String) }

private enum DropReaderChecks {
    static func expect(_ value: Bool, _ description: String) throws {
        if !value { throw DropCheckError.assertion(description) }
    }

    static func source(_ data: Data, limit: Int = 8) -> MacFileDropResult {
        var offset = 0
        return MacFileDropReader.read(limit: limit, deadline: 1, now: { 0 }, chunk: { count in
            let end = min(offset + count, data.count)
            defer { offset = end }
            return data.subdata(in: offset..<end)
        }, cleanup: {})
    }

    static func complete() throws {
        try expect(source(Data("abc".utf8)) == MacFileDropResult(status: .complete, bytes: 3), "complete")
    }

    static func empty() throws {
        try expect(source(Data()) == MacFileDropResult(status: .complete, bytes: 0), "empty EOF")
    }

    static func prefixAndBoundary() throws {
        try expect(source(Data(repeating: 1, count: 8)).status == .complete, "exact limit EOF")
        try expect(source(Data(repeating: 1, count: 20)) == MacFileDropResult(status: .prefix, bytes: 9),
                   "bounded prefix plus one-byte EOF check")
    }

    static func errorAndCleanup() throws {
        var cleaned = 0
        let error = NSError(domain: NSPOSIXErrorDomain, code: 13,
                            userInfo: [NSFilePathErrorKey: "/private/customer.har"])
        let result = MacFileDropReader.read(deadline: 1, now: { 0 }, chunk: { _ in throw error },
                                            cleanup: { cleaned += 1 })
        try expect(result == .failure(error), "error domain/code")
        try expect(cleaned == 1, "error cleanup once")
        try expect(!String(describing: result).contains("customer"), "private error path excluded")
    }

    static func timeoutAndCleanup() throws {
        var cleaned = 0
        var reads = 0
        let result = MacFileDropReader.read(deadline: 1, now: { 2 }, chunk: { _ in
            reads += 1
            return Data()
        }, cleanup: { cleaned += 1 })
        try expect(result.status == .timeout && reads == 0 && cleaned == 1, "timeout cleanup")
    }

    static func privacy() throws {
        let result = MacFileDropResult.failure(NSError(domain: "/private/customer.har", code: 7,
                                                       userInfo: [NSLocalizedDescriptionKey: "secret"]))
        try expect(result.domain == "other", "unrecognized domains redacted")
        try expect(!String(describing: result).contains("secret"), "error description excluded")
    }

    static func cleanupAfterPrefix() throws {
        var cleaned = 0
        let result = MacFileDropReader.read(limit: 1, deadline: 1, now: { 0 },
                                            chunk: { count in Data(repeating: 1, count: count) },
                                            cleanup: { cleaned += 1 })
        try expect(result.status == .prefix && cleaned == 1, "prefix cleanup")
    }

    static func realHandle() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let file = directory.appendingPathComponent("fixture")
        try Data("native bytes".utf8).write(to: file)
        let handle = try FileHandle(forReadingFrom: file)
        var order: [String] = []
        let result = MacFileDropReader.read(deadline: .greatestFiniteMagnitude, chunk: {
            try handle.read(upToCount: $0) ?? Data()
        }, cleanup: {
            try? handle.close()
            order.append("close")
            order.append("scope")
        })
        try expect(result.status == .complete && result.bytes == 12, "actual file bytes")
        try expect(order == ["close", "scope"], "close before scope ends")
        do { _ = try handle.offset(); throw DropCheckError.assertion("handle still open") }
        catch is DropCheckError { throw DropCheckError.assertion("handle still open") }
        catch { }
    }

    static func typeLabels() throws {
        try expect(MacDropTypeSummary.label("public.file-url") == "public.file-url", "legal identifier kept verbatim")
        try expect(MacDropTypeSummary.label("com.tencent.wechat.file") == "com.tencent.wechat.file",
                   "unknown but legal identifier kept verbatim")
        try expect(MacDropTypeSummary.label("NSFilenamesPboardType") == "NSFilenamesPboardType", "token kept")
        try expect(MacDropTypeSummary.label("") == "invalid0", "empty identifier replaced")
        let illegal = "客户拖入的秘密"
        try expect(MacDropTypeSummary.label(illegal) == "invalid\(illegal.count)", "non-ASCII identifier replaced")
        try expect(!MacDropTypeSummary.label(illegal).contains("秘密"), "illegal identifier not printed")
        let spaced = "com.example.with space"
        try expect(MacDropTypeSummary.label(spaced) == "invalid\(spaced.count)", "space replaced")
        let long = String(repeating: "a", count: MacDropTypeSummary.maximumIdentifierLength + 1)
        try expect(MacDropTypeSummary.label(long) == "long\(long.count)", "overlong identifier replaced")
        try expect(!MacDropTypeSummary.label(long).contains("aaa"), "overlong identifier not printed")
    }

    static func typeLineBounds() throws {
        let board = (0..<20).map { "com.example.kind\($0)" }
        let items = (0..<6).map { _ in (0..<6).map { "com.example.item\($0)" } }
        let line = MacDropTypeSummary.line(boardTypes: board, itemTypes: items, itemCount: 6,
                                           availableImages: ["public.png", "public.tiff"])
        try expect(line.hasPrefix("board=20 types=com.example.kind0|com.example.kind1"),
                   "declared order preserved")
        try expect(line.contains("more=8"), "truncated board types counted")
        try expect(line.contains("items=6"), "declared item count kept")
        try expect(line.contains("item0=com.example.item0"), "first item listed")
        try expect(line.contains("+2"), "per-item overflow counted")
        try expect(line.contains("img_declared=public.png,public.tiff"), "declared image types listed")
        let ordered = MacDropTypeSummary.line(boardTypes: ["public.tiff", "public.png", "public.utf8-plain-text"],
                                             itemTypes: [], itemCount: 0, availableImages: [])
        try expect(ordered.contains("types=public.tiff|public.png|public.utf8-plain-text"),
                   "types follow pasteboard order without dedup")
        let empty = MacDropTypeSummary.line(boardTypes: [], itemTypes: [], itemCount: 0, availableImages: [])
        try expect(empty.contains("types=none") && empty.contains("item=none") && empty.contains("img_declared=none"),
                   "empty pasteboard summarized")
    }

    static let all: [() throws -> Void] = [complete, empty, prefixAndBoundary, errorAndCleanup,
                                          timeoutAndCleanup, privacy, cleanupAfterPrefix, realHandle,
                                          typeLabels, typeLineBounds]
}

#if NATIVE_DROP_STANDALONE
@main
private struct NativeDropCheckMain {
    static func main() {
        do {
            for check in DropReaderChecks.all { try check() }
            print("PASS \(DropReaderChecks.all.count) native reader checks (not a sandbox drag test)")
        } catch {
            FileHandle.standardError.write(Data("FAIL: \(error)\n".utf8))
            exit(1)
        }
    }
}
#else
final class MacFileDropReaderTests: XCTestCase {
    func testComplete() throws { try DropReaderChecks.complete() }
    func testEmpty() throws { try DropReaderChecks.empty() }
    func testPrefixAndBoundary() throws { try DropReaderChecks.prefixAndBoundary() }
    func testErrorAndCleanup() throws { try DropReaderChecks.errorAndCleanup() }
    func testTimeoutAndCleanup() throws { try DropReaderChecks.timeoutAndCleanup() }
    func testPrivacy() throws { try DropReaderChecks.privacy() }
    func testCleanupAfterPrefix() throws { try DropReaderChecks.cleanupAfterPrefix() }
    func testRealHandle() throws { try DropReaderChecks.realHandle() }
    func testTypeLabels() throws { try DropReaderChecks.typeLabels() }
    func testTypeLineBounds() throws { try DropReaderChecks.typeLineBounds() }
}
#endif
#endif
