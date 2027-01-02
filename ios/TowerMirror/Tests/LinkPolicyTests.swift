import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class LinkPolicyTests: XCTestCase {
    func testMicrophoneOrigin() {
        let page = URL(string: "https://tower.example/voice")!
        XCTAssertTrue(LinkPolicy.captureMatches(page, scheme: "https", host: "tower.example", port: 0))
        XCTAssertFalse(LinkPolicy.captureMatches(page, scheme: "https", host: "other.example", port: 443))
        XCTAssertFalse(LinkPolicy.captureMatches(page, scheme: "http", host: "tower.example", port: 443))
        XCTAssertFalse(LinkPolicy.captureMatches(page, scheme: "https", host: "tower.example", port: 8792))
        XCTAssertFalse(LinkPolicy.captureMatches(servers[0], scheme: "http", host: "192.0.2.84", port: 0))
    }
    let servers = [URL(string: "http://192.0.2.84:8792")!, URL(string: "http://100.64.0.1:8792")!]

    func testSameOriginInApp() {
        XCTAssertEqual(LinkPolicy.classify(URL(string: "http://100.64.0.1:8792/s/1")!, servers: servers), .inApp)
    }
    func testOtherPortOrHostGoesSafari() {
        XCTAssertEqual(LinkPolicy.classify(URL(string: "http://192.0.2.84:9000/")!, servers: servers), .safari)
        XCTAssertEqual(LinkPolicy.classify(URL(string: "https://example.com")!, servers: servers), .safari)
    }
    func testOtherSchemeGoesSystem() {
        XCTAssertEqual(LinkPolicy.classify(URL(string: "tel:123")!, servers: servers), .system)
        XCTAssertEqual(LinkPolicy.classify(URL(string: "mailto:a@b.c")!, servers: servers), .system)
    }
    func testAboutBlankInApp() {
        XCTAssertEqual(LinkPolicy.classify(URL(string: "about:blank")!, servers: servers), .inApp)
    }
    func testPathAndQuery() {
        XCTAssertEqual(LinkPolicy.pathAndQuery(URL(string: "http://h:1/s/a?x=1")!), "/s/a?x=1")
        XCTAssertEqual(LinkPolicy.pathAndQuery(URL(string: "http://h:1")!), "/")
    }
}
