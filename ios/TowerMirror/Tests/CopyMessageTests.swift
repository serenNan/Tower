import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class CopyMessageTests: XCTestCase {
    let mirror = URL(string: "http://127.0.0.1:8792")!

    func testParsesExactTextAndRequestID() {
        let text = "中文\n`原文` <script> & emoji 🐈"
        let message = CopyMessage.parse(["type": "copy", "id": "c1", "text": text])
        XCTAssertEqual(message?.id, "c1")
        XCTAssertEqual(message?.text, text)
        XCTAssertEqual(CopyMessage.parse(["type": "copy", "id": "c2", "text": ""])?.text, "")
    }

    func testRejectsMalformedMessages() {
        for body: [String: Any] in [[:], ["type": "browser", "id": "c", "text": "x"],
                                   ["type": "copy", "text": "x"],
                                   ["type": "copy", "id": "", "text": "x"],
                                   ["type": "copy", "id": "c", "text": 123],
                                   ["type": "copy", "id": String(repeating: "x", count: 65), "text": "x"]] {
            XCTAssertNil(CopyMessage.parse(body))
        }
    }

    func testLimitCountsUTF8BytesWithoutTruncation() {
        let limit = 200 * 1024
        func parse(_ text: String) -> CopyMessage? {
            CopyMessage.parse(["type": "copy", "id": "c", "text": text])
        }
        XCTAssertNotNil(parse(String(repeating: "a", count: limit)))
        XCTAssertNil(parse(String(repeating: "a", count: limit + 1)))
        XCTAssertNotNil(parse(String(repeating: "中", count: limit / 3) + "aa"))
        XCTAssertNil(parse(String(repeating: "中", count: limit / 3 + 1)))
        XCTAssertNotNil(parse(String(repeating: "🐈", count: limit / 4)))
        XCTAssertNil(parse(String(repeating: "🐈", count: limit / 4 + 1)))
    }

    func testOnlyTrustedCurrentMainFrameIsAllowed() {
        let source = URL(string: "http://127.0.0.1:8792/s/w1:p7")!
        XCTAssertTrue(CopyMessage.allows(isMainFrame: true, source: source, current: source, servers: [mirror]))
        XCTAssertFalse(CopyMessage.allows(isMainFrame: false, source: source, current: source, servers: [mirror]))
        XCTAssertFalse(CopyMessage.allows(isMainFrame: true, source: nil, current: source, servers: [mirror]))
        XCTAssertFalse(CopyMessage.allows(isMainFrame: true, source: source, current: nil, servers: [mirror]))
        for text in ["https://example.com", "http://127.0.0.1:8793", "https://127.0.0.1:8792",
                     "file:///tmp/page.html", "about:blank", "data:text/html,x"] {
            let other = URL(string: text)!
            XCTAssertFalse(CopyMessage.allows(isMainFrame: true, source: other, current: source, servers: [mirror]))
            XCTAssertFalse(CopyMessage.allows(isMainFrame: true, source: source, current: other, servers: [mirror]))
        }
    }

    func testDifferentTrustedServersCannotSendForEachOther() {
        let other = URL(string: "http://localhost:8792/s")!
        XCTAssertFalse(CopyMessage.allows(isMainFrame: true, source: mirror, current: other, servers: [mirror, other]))
        XCTAssertFalse(CopyMessage.allows(isMainFrame: true, source: mirror, current: mirror, servers: []))
    }
}
