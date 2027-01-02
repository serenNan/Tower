import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserBookmarkLayoutTests: XCTestCase {
    func testAllFitDoesNotReserveOverflowWidth() {
        let result = BrowserBookmarkLayout.calculate(widths: [40, 50], available: 96, overflowWidth: 25, spacing: 6)
        XCTAssertEqual(result.visibleCount, 2)
        XCTAssertTrue(result.hiddenIndices.isEmpty)
    }

    func testOverflowReservesButtonAndReturnsContiguousPrefix() {
        let result = BrowserBookmarkLayout.calculate(widths: [40, 80, 10], available: 100, overflowWidth: 25, spacing: 6)
        XCTAssertEqual(result.visibleCount, 1)
        XCTAssertEqual(result.hiddenIndices, [1, 2])
        let narrow = BrowserBookmarkLayout.calculate(widths: [40, 50], available: 20, overflowWidth: 25)
        XCTAssertEqual(narrow.visibleCount, 0)
        XCTAssertEqual(narrow.hiddenIndices, [0, 1])
    }

    func testEmptyAndNonFiniteInputsNeverProduceInvalidIndices() {
        XCTAssertTrue(BrowserBookmarkLayout.calculate(widths: [], available: 0, overflowWidth: 25).hiddenIndices.isEmpty)
        XCTAssertEqual(BrowserBookmarkLayout.calculate(widths: [40], available: .nan, overflowWidth: 25).visibleCount, 0)
        XCTAssertEqual(BrowserBookmarkLayout.calculate(widths: [.infinity, 20], available: 100, overflowWidth: 25).hiddenIndices, [0, 1])
        XCTAssertEqual(BrowserBookmarkLayout.calculate(widths: [40, 50], available: 80, overflowWidth: .nan).visibleCount, 0)
        XCTAssertEqual(BrowserBookmarkLayout.calculate(widths: [40, 50], available: 90, overflowWidth: 20, spacing: -.infinity).visibleCount, 2)
    }
}
