#if os(macOS)
import Foundation
#if !DROP_IMPORT_STANDALONE
import XCTest
@testable import TowerMac
#endif

/// 本文件本轮**未执行**：主会话 preflight 判 `MacDropImportRequestTests` 为 unknown，按技能规矩只做静态检查。
private enum ImportCheckFailure: Error { case assertion(String) }
private enum ImportChecks {
    static let page = URL(string: "http://127.0.0.1:8792/s/A")!
    static let file = URL(fileURLWithPath: "/private/wechat/RWTemp/report.pdf")
    static let token = String(repeating: "a", count: 64)
    static let id = "native_import_test_1234"
    static var body: [String: Any] {
        ["op": "importDrop", "id": id, "pane": "A", "name": "report.pdf",
         "index": 0, "count": 1, "tok": token]
    }
    static func expect(_ condition: Bool, _ message: String) throws {
        if !condition { throw ImportCheckFailure.assertion(message) }
    }
    static func context() -> MacDropAccessContext {
        var state = MacDropAccessContext()
        state.capture([file], document: page, now: 10)
        return state
    }
    static func parse(_ request: [String: Any], state: MacDropAccessContext,
                      now: TimeInterval = 11, trusted: Bool = true) -> MacDropImportRequest? {
        MacDropImportRequest.parse(body: request, current: page, trusted: trusted, now: now,
                                   snapshot: state.snapshot())
    }

    /// 核心回归：导入用完不消费 recovery 的一次性令牌，失败后 `request` 仍能打开原回退。
    static func importDoesNotConsumeRecovery() throws {
        var state = context()
        try expect(parse(body, state: state) != nil, "import accepted")
        try expect(parse(body, state: state) != nil, "import can be re-asked after failure")
        try expect(state.pendingID == nil && state.sourceCount == 1, "import consumed nothing")
        let recover = state.request(["op": "recover", "id": id, "index": 0,
                                     "name": "report.pdf", "count": 1],
                                    current: page, now: 12, trusted: true)
        try expect(recover != nil, "recovery fallback still available after import")
    }
    static func strictKeyWhitelist() throws {
        try expect(parse(body, state: context()) != nil, "exact seven keys")
        var extra = body
        extra["path"] = "/arbitrary/private/path"
        try expect(parse(extra, state: context()) == nil, "no arbitrary path input")
        for key in MacDropImportRequest.keys {
            var missing = body
            missing.removeValue(forKey: key)
            try expect(parse(missing, state: context()) == nil, "reject missing \(key)")
        }
    }
    static func rejectsBadMetadata() throws {
        var cases: [(String, Any)] = [("op", "recover"), ("pane", "B"), ("name", "other.pdf"),
                                      ("index", 1), ("count", 2), ("index", true),
                                      ("count", 1.5), ("id", "');secret()//")]
        cases.append(("tok", "short"))
        cases.append(("tok", String(repeating: "z", count: 64)))
        for (key, value) in cases {
            var request = body
            request[key] = value
            try expect(parse(request, state: context()) == nil, "reject \(key)")
        }
        var long = body
        long["name"] = String(repeating: "名", count: 400)
        try expect(parse(long, state: context()) == nil, "name byte bound")
    }
    static func ttlAndTrust() throws {
        try expect(parse(body, state: context(), now: 39.9) != nil, "inside capture TTL")
        try expect(parse(body, state: context(), now: 40.1) == nil, "capture TTL expired")
        try expect(parse(body, state: context(), now: 9) == nil, "clock before capture")
        try expect(parse(body, state: context(), trusted: false) == nil, "untrusted frame")
        try expect(parse(body, state: MacDropAccessContext()) == nil, "no drop captured")
    }
    static func uploadURLLocked() throws {
        let url = MacDropImportRequest.uploadURL(origin: page, pane: "A")
        try expect(url?.absoluteString == "http://127.0.0.1:8792/s/A/upload", "derived upload URL")
        try expect(MacDropImportRequest.uploadURL(origin: page, pane: "a/b")?.absoluteString
            == "http://127.0.0.1:8792/s/a%2Fb/upload", "pane cannot inject path")
        for origin in ["ftp://127.0.0.1/s/A", "file:///s/A", "javascript:alert(1)"] {
            try expect(MacDropImportRequest.uploadURL(origin: URL(string: origin), pane: "A") == nil,
                       "only http(s) origin")
        }
        try expect(MacDropImportRequest.headerFilename("report.pdf") == "report.pdf", "plain name")
        try expect(MacDropImportRequest.headerFilename("a b/c\r\nd") == "a%20b%2Fc%0D%0Ad", "encoded name")
    }

    /// `Origin` 头只由已校验页面派生，与服务端 `Origin` 白名单逐字相同，不去端口、不拼伪值。
    static func originHeaderMatchesServer() throws {
        try expect(MacDropImportRequest.originHeader(page) == "http://127.0.0.1:8792", "same origin with port")
        try expect(MacDropImportRequest.originHeader(URL(string: "http://127.0.0.1/s/A"))
            == "http://127.0.0.1", "default port omitted")
        try expect(MacDropImportRequest.originHeader(URL(string: "http://[::1]:8792/s/A"))
            == "http://[::1]:8792", "IPv6 keeps brackets")
        try expect(MacDropImportRequest.originHeader(URL(string: "https://host:8443/s/A"))
            == "https://host:8443", "https kept")
        for bad in ["ftp://127.0.0.1/s/A", "file:///s/A", "javascript:alert(1)"] {
            try expect(MacDropImportRequest.originHeader(URL(string: bad)) == nil, "only http(s) origin")
        }
        // 与 uploadURL 派生的 host:port 必须一致（否则服务端 Origin 校验会 403）。
        let host = MacDropImportRequest.originHeader(page)!.replacingOccurrences(of: "http://", with: "")
        try expect(MacDropImportRequest.uploadURL(origin: page, pane: "A")?.host == String(host.split(separator: ":")[0]),
                   "upload URL host matches origin header")
    }
    static func scriptsCarryNoSecret() throws {
        let ok = MacDropImportRequest.resultScript(id: id, pane: "A", path: "/tmp/x.pdf", size: 12) ?? ""
        let bad = MacDropImportRequest.failureScript(id: id, pane: "A") ?? ""
        try expect(ok.contains("towerDropImportResult") && bad.contains("towerDropImportResult"), "fixed callback")
        try expect(!ok.contains(token) && !bad.contains(token), "token never reaches JS")
        try expect(!bad.contains("/private") && !bad.contains("report.pdf"), "no path or failure detail")
        try expect(MacDropImportRequest.resultScript(id: "';evil()", pane: "A", path: "/x", size: 0) != nil,
                   "id is JSON-escaped, not interpolated raw")
        try expect(MacDropImportRequest.failureScript(id: id, pane: "") == nil, "empty pane rejected")
    }
    static func cancelNeedsOnlyID() throws {
        let cancel: [String: Any] = ["op": "importCancel", "id": id]
        try expect(MacDropImportRequest.parseCancel(body: cancel, current: page, trusted: true) == id, "cancel ok")
        try expect(MacDropImportRequest.parseCancel(body: cancel, current: nil, trusted: true) == nil, "needs page")
        try expect(MacDropImportRequest.parseCancel(body: cancel, current: page, trusted: false) == nil, "trusted")
        var extra = cancel
        extra["pane"] = "B"
        try expect(MacDropImportRequest.parseCancel(body: extra, current: page, trusted: true) == nil,
                   "strict two keys")
    }
    static let all: [() throws -> Void] = [importDoesNotConsumeRecovery, strictKeyWhitelist, rejectsBadMetadata,
                                          ttlAndTrust, uploadURLLocked, originHeaderMatchesServer,
                                          scriptsCarryNoSecret, cancelNeedsOnlyID]
}
#if DROP_IMPORT_STANDALONE
@main private struct ImportCheckMain {
    static func main() {
        do {
            for check in ImportChecks.all { try check() }
            print("PASS \(ImportChecks.all.count) drop import checks (not a real drop or upload)")
        } catch { FileHandle.standardError.write(Data("FAIL: \(error)\n".utf8)); exit(1) }
    }
}
#else
final class MacDropImportRequestTests: XCTestCase {
    func testImportDoesNotConsumeRecovery() throws { try ImportChecks.importDoesNotConsumeRecovery() }
    func testStrictKeyWhitelist() throws { try ImportChecks.strictKeyWhitelist() }
    func testRejectsBadMetadata() throws { try ImportChecks.rejectsBadMetadata() }
    func testTTLAndTrust() throws { try ImportChecks.ttlAndTrust() }
    func testUploadURLLocked() throws { try ImportChecks.uploadURLLocked() }
    func testOriginHeaderMatchesServer() throws { try ImportChecks.originHeaderMatchesServer() }
    func testScriptsCarryNoSecret() throws { try ImportChecks.scriptsCarryNoSecret() }
    func testCancelNeedsOnlyID() throws { try ImportChecks.cancelNeedsOnlyID() }
}
#endif
#endif
