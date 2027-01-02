import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class DeepLinkTests: XCTestCase {
    private func path(_ s: String) -> String? { DeepLink.path(from: URL(string: s)!) }

    func testSessionPathDecoded() {
        XCTAssertEqual(path("towermirror://open?path=/s/w2M%3ApBH"), "/s/w2M:pBH")
    }
    func testWhitelistedPrefixes() {
        for p in ["/", "/s", "/docs", "/f/a.png", "/docs/x?y=1", "/docs/a"] {
            XCTAssertEqual(path("towermirror://open?path=\(p)"), p, p)
        }
    }
    func testRejectsOtherPaths() {
        for p in ["/admin", "/b", "/sx", "/api/x", "s/1", "", "//evil.com/s/1", "/s/../x", "/f"] {
            XCTAssertNil(path("towermirror://open?path=\(p)"), p)
        }
    }
    func testRejectsWrongSchemeHostOrMissingPath() {
        XCTAssertNil(path("http://open?path=/s"))
        XCTAssertNil(path("towermirror://close?path=/s"))
        XCTAssertNil(path("towermirror://open"))
    }
}
