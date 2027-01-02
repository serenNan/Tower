#if os(macOS)
import Foundation
#if !DROP_ACCESS_STANDALONE
import XCTest
@testable import TowerMac
#endif

private enum AccessCheckFailure: Error { case assertion(String) }
private enum AccessChecks {
    static let page = URL(string: "http://127.0.0.1:8792/s/A")!
    static let file = URL(fileURLWithPath: "/private/source/photo.png")
    static let id = "native_drop_test_1234"
    static var body: [String: Any] { ["op": "recover", "id": id, "index": 0, "name": "photo.png", "count": 1] }
    static func expect(_ condition: Bool, _ message: String) throws {
        if !condition { throw AccessCheckFailure.assertion(message) }
    }
    static func context() -> MacDropAccessContext {
        var state = MacDropAccessContext()
        state.capture([file], document: page, now: 10)
        return state
    }
    static func allowedOnce() throws {
        var state = context()
        let match = state.request(body, current: page, now: 11, trusted: true)
        try expect(match?.id == id && match?.url == file, "matching native URL")
        try expect(state.pendingID == id && state.sourceCount == 0, "pending identity and released source list")
        try expect(state.request(body, current: page, now: 12, trusted: true) == nil, "one request per drop")
    }
    static func rejectsMissingAndExpired() throws {
        var missing = MacDropAccessContext(), expired = context(), reversed = context()
        try expect(missing.request(body, current: page, now: 11, trusted: true) == nil, "no drop")
        try expect(expired.request(body, current: page, now: 41, trusted: true) == nil, "TTL")
        try expect(reversed.request(body, current: page, now: 9, trusted: true) == nil, "clock before capture")
    }
    static func rejectsOriginAndNavigation() throws {
        var state = context()
        try expect(state.request(body, current: page, now: 11, trusted: false) == nil, "untrusted frame")
        try expect(state.request(body, current: URL(string: "http://127.0.0.1:8792/s/B"),
                                 now: 11, trusted: true) == nil, "different pane")
        try expect(state.request(body, current: nil, now: 11, trusted: true) == nil, "no current page")
    }
    static func rejectsMetadata() throws {
        for (key, value) in [("name", "other.png" as Any), ("index", 1), ("count", 2),
                             ("id", "');secret()//"), ("index", true), ("count", 1.5)] {
            var state = context(), request = body
            request[key] = value
            try expect(state.request(request, current: page, now: 11, trusted: true) == nil, "reject \(key)")
        }
        var state = context(), request = body
        request["path"] = "/arbitrary/private/path"
        try expect(state.request(request, current: page, now: 11, trusted: true) == nil, "no JS path input")
    }
    static func cancellation() throws {
        var state = context()
        _ = state.request(body, current: page, now: 11, trusted: true)
        try expect(!state.finish("wrong_token_123456"), "wrong cancellation cannot consume pending")
        try expect(state.finish(id) && state.pendingID == nil && state.document == nil, "cancel releases context")
        try expect(state.request(body, current: page, now: 12, trusted: true) == nil, "cancel never loops")
    }
    static func newDropAndURLBounds() throws {
        var state = context()
        _ = state.request(body, current: page, now: 11, trusted: true)
        state.capture([file], document: page, now: 20)
        try expect(state.request(body, current: page, now: 21, trusted: true) != nil, "new drop gets one attempt")
        state.capture(Array(repeating: file, count: 129), document: page, now: 30)
        try expect(state.sourceCount == 0, "bounded URL list")
        state.capture([page], document: page, now: 30)
        try expect(state.sourceCount == 0, "only real file URLs")
    }
    static func scriptsContainNoPath() throws {
        let open = MacDropAccessContext.script(open: true, id: id) ?? ""
        let cancel = MacDropAccessContext.script(open: false, id: id) ?? ""
        try expect(open.contains("towerDropAccessOpen") && cancel.contains("towerDropAccessCancel"), "fixed callbacks")
        try expect(!open.contains("/private") && !open.contains("photo.png"), "no native path or file bytes in JS")
        try expect(MacDropAccessContext.script(open: true, id: "';evil()") == nil, "invalid token cannot make script")
    }
    static func trustedFramePolicy() throws {
        try expect(CopyMessage.allows(isMainFrame: true, source: page, current: page, servers: [page]), "trusted source")
        try expect(!CopyMessage.allows(isMainFrame: false, source: page, current: page, servers: [page]), "iframe")
        for other in ["https://127.0.0.1:8792/s/A", "http://127.0.0.1:8793/s/A", "https://example.com/s/A"] {
            try expect(!CopyMessage.allows(isMainFrame: true, source: URL(string: other), current: page,
                                           servers: [page]), "origin mismatch")
        }
        try expect(!CopyMessage.allows(isMainFrame: true, source: page, current: page, servers: []), "unconfigured host")
    }
    static func ordinaryPickerBlocksWithoutConsuming() throws {
        var picker = MacDropPickerState(), state = context()
        let ticket = UUID()
        picker.begin(ticket)
        try expect(!picker.canRecover(attachedSheet: false), "ordinary panel blocks recovery")
        let blocked = state.request(body, current: page, now: 11, trusted: true,
                                    pickerAvailable: picker.canRecover(attachedSheet: false))
        try expect(blocked == nil && state.sourceCount == 1 && state.pendingID == nil, "blocked request retains source")
        try expect(picker.finish(ticket), "finish known ordinary panel")
        try expect(state.request(body, current: page, now: 12, trusted: true,
                                 pickerAvailable: picker.canRecover(attachedSheet: false)) != nil, "later explicit recovery can match")
    }
    static func hintWaitsForOrdinaryAndSheet() throws {
        var state = context(), picker = MacDropPickerState()
        _ = state.request(body, current: page, now: 11, trusted: true)
        let ticket = UUID(); picker.begin(ticket)
        try expect(state.takePickerURL(current: page, available: picker.canRecover(attachedSheet: false)) == nil,
                   "ordinary does not consume prepared hint")
        _ = picker.finish(ticket)
        try expect(state.takePickerURL(current: page, available: picker.canRecover(attachedSheet: true)) == nil,
                   "any attached sheet blocks hint")
        try expect(state.takePickerURL(current: page, available: picker.canRecover(attachedSheet: false)) == file,
                   "hint retained until correct picker is available")
        try expect(state.takePickerURL(current: page, available: true) == nil, "hint only once")
    }
    static func staleOrdinaryFinishCannotUnlockNewPanel() throws {
        var picker = MacDropPickerState()
        let old = UUID(), current = UUID()
        picker.begin(old); picker.begin(current)
        try expect(picker.finish(old) && picker.ordinaryPanelPresent, "old finish leaves newer ordinary panel")
        try expect(!picker.finish(old) && !picker.canRecover(attachedSheet: false), "duplicate old finish does not unlock")
        try expect(picker.finish(current) && picker.canRecover(attachedSheet: false), "final matching finish unlocks")
    }
    static let all: [() throws -> Void] = [allowedOnce, rejectsMissingAndExpired, rejectsOriginAndNavigation,
                                          rejectsMetadata, cancellation, newDropAndURLBounds, scriptsContainNoPath,
                                          trustedFramePolicy, ordinaryPickerBlocksWithoutConsuming,
                                          hintWaitsForOrdinaryAndSheet, staleOrdinaryFinishCannotUnlockNewPanel]
}
#if DROP_ACCESS_STANDALONE
@main private struct AccessCheckMain {
    static func main() {
        do {
            for check in AccessChecks.all { try check() }
            print("PASS \(AccessChecks.all.count) native access checks (not Powerbox UI validation)")
        } catch { FileHandle.standardError.write(Data("FAIL: \(error)\n".utf8)); exit(1) }
    }
}
#else
final class MacDropAccessContextTests: XCTestCase {
    func testAllowedOnce() throws { try AccessChecks.allowedOnce() }
    func testMissingAndExpired() throws { try AccessChecks.rejectsMissingAndExpired() }
    func testOriginAndNavigation() throws { try AccessChecks.rejectsOriginAndNavigation() }
    func testMetadata() throws { try AccessChecks.rejectsMetadata() }
    func testCancellation() throws { try AccessChecks.cancellation() }
    func testNewDropAndBounds() throws { try AccessChecks.newDropAndURLBounds() }
    func testNoPathInScript() throws { try AccessChecks.scriptsContainNoPath() }
    func testTrustedFramePolicy() throws { try AccessChecks.trustedFramePolicy() }
    func testOrdinaryPickerBlocksWithoutConsuming() throws { try AccessChecks.ordinaryPickerBlocksWithoutConsuming() }
    func testHintWaitsForOrdinaryAndSheet() throws { try AccessChecks.hintWaitsForOrdinaryAndSheet() }
    func testStaleOrdinaryFinishCannotUnlockNewPanel() throws { try AccessChecks.staleOrdinaryFinishCannotUnlockNewPanel() }
}
#endif
#endif
