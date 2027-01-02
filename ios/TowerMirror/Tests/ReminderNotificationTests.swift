import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class ReminderNotificationTests: XCTestCase {
    func testSessionPayloadAndDestination() throws {
        let payload = try XCTUnwrap(SessionNotification(json: #"{"pane":"w1:p1","title":"标题","body":"消息"}"#))
        XCTAssertEqual(SessionNotification.path(payload.pane), "/s/w1%3Ap1")
        XCTAssertNil(SessionNotification.path("../x"))
        XCTAssertNil(SessionNotification.path(""))
        XCTAssertNil(SessionNotification(json: #"{"pane":"w1:p1","title":"","body":"消息"}"#))
        XCTAssertNil(SessionNotification(json: #"{"pane":"w1:p1","title":"标题","body":"\#(String(repeating: "a", count: 2001))"}"#))
    }

    func testSessionNotificationHasValidatedPathAndFullNote() throws {
        let item = try XCTUnwrap(ReminderNotification(json:
            ##"{"id":"r1","text":"检查会话","pane":"w3M:pAA","name":"#1 会话","created":100,"at":3700}"##))
        XCTAssertEqual(item.path, "/s/w3M:pAA")
        XCTAssertEqual(item.text, "检查会话")
        XCTAssertEqual(item.subtitle(now: 3700), "#1 会话 · 1 小时前设的")
    }

    func testUnattachedReminderOpensTodo() throws {
        let item = try XCTUnwrap(ReminderNotification(json: #"{"id":"r1","text":"喝水","pane":"","at":3700}"#))
        XCTAssertEqual(item.path, "/todo")
        XCTAssertTrue(DeepLink.allowed(item.path))
    }

    func testInvalidInputIsRejected() {
        for json in ["{}", "[]", #"{"id":"","text":"a"}"#,
                     #"{"id":"r1","text":""}"#,
                     #"{"id":"r1","text":"a","pane":"../../evil","at":3700}"#,
                     #"{"id":"r1","text":"a","pane":"x?redirect=evil","at":3700}"#] {
            XCTAssertNil(ReminderNotification(json: json), json)
        }
    }

    func testClickPathCarriesOnlyValidatedAcknowledgementID() {
        XCTAssertEqual(ReminderNotification.clickPath(path: "/s/w3M:pAA", id: "abc-123", at: 3700),
                       "/s/w3M:pAA?reminder=abc-123&reminder_at=3700.0")
        XCTAssertEqual(ReminderNotification.clickPath(path: "/todo", id: "r1", at: 3700),
                       "/todo?reminder=r1&reminder_at=3700.0")
        for path in ["//evil.com/s/x", "/admin", "/docs", "/s/x?redirect=bad", "/s/x#bad"] {
            XCTAssertNil(ReminderNotification.clickPath(path: path, id: "r1", at: 3700))
        }
        XCTAssertNil(ReminderNotification.clickPath(path: "/todo", id: "x&redirect=bad", at: 3700))
        XCTAssertNil(ReminderNotification.clickPath(path: "/todo", id: "r1", at: .infinity))
    }
}
