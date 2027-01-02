import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class MenuBarMessageTests: XCTestCase {
    let mirror = URL(string: "http://127.0.0.1:8792")!
    let page = URL(string: "http://127.0.0.1:8792/b")!

    func testMenuBarMessageParsesAndTrustsOnlyMirrorPage() {
        for (op, want) in [("show", MenuBarMessage.Op.show), ("hide", .hide),
                           ("toggle", .toggle), ("query", .query)] {
            XCTAssertEqual(MenuBarMessage.parse(["type": "menuBar", "op": op]), want)
        }
        for bad: [String: Any] in [[:], ["type": "menuBar"], ["type": "menuBar", "op": "reset"],
                                   ["type": "copy", "op": "show"]] {
            XCTAssertNil(MenuBarMessage.parse(bad))
        }
        XCTAssertTrue(MenuBarMessage.allows(isMainFrame: true, source: page, current: page, servers: [mirror]))
        XCTAssertFalse(MenuBarMessage.allows(isMainFrame: false, source: page, current: page, servers: [mirror]))
    }
}
