import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserLayoutTests: XCTestCase {
    func testMacFullWindowThresholdUsesContentWidth() {
        XCTAssertEqual(BrowserLayout.macFullWidthThreshold, 641)
        XCTAssertTrue(BrowserLayout.usesFullWindow(contentWidth: 640.9))
        XCTAssertFalse(BrowserLayout.usesFullWindow(contentWidth: 641))
        XCTAssertFalse(BrowserLayout.usesFullWindow(contentWidth: 800))
    }

    func testIOSFullWindowFollowsHorizontalSizeClass() {
        XCTAssertTrue(BrowserLayout.usesFullWindow(isCompact: true))
        XCTAssertFalse(BrowserLayout.usesFullWindow(isCompact: false))
    }
}
