import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserTabsTests: XCTestCase {
    func testAddSelectCycleAndCloseKeepSelectionValid() {
        var group = BrowserTabGroup()
        let first = group.current.id
        let second = group.add(url: URL(string: "https://second.test"))
        let third = group.add(url: URL(string: "https://third.test"), select: false)
        XCTAssertEqual(group.selectedID, second)
        group.cycle(1)
        XCTAssertEqual(group.selectedID, third)
        group.cycle(1)
        XCTAssertEqual(group.selectedID, first)
        group.cycle(-1)
        XCTAssertEqual(group.selectedID, third)
        group.select(second)
        group.close(first)
        XCTAssertEqual(group.selectedID, second)
        group.close(second)
        XCTAssertEqual(group.selectedID, third)
        group.close(third)
        XCTAssertEqual(group.tabs.count, 1)
        XCTAssertNil(group.current.url)
        XCTAssertFalse([first, second, third].contains(group.current.id))
    }

    func testInvalidSelectionDuplicateIDsUnsafeURLsAndZoomAreNormalized() {
        let id = UUID()
        let group = BrowserTabGroup(tabs: [
            BrowserTabState(id: id, url: URL(string: "https://safe.test"), zoom: .nan),
            BrowserTabState(id: id, url: URL(string: "https://duplicate.test")),
            BrowserTabState(url: URL(string: "javascript:alert(1)"))
        ], selectedID: UUID())
        XCTAssertEqual(group.tabs.count, 1)
        XCTAssertEqual(group.selectedID, id)
        XCTAssertEqual(group.current.zoom, 1)
        XCTAssertEqual(BrowserTabGroup(tabs: []).tabs.count, 1)
    }

    func testUpdatingTabPreservesOtherFieldsAndRejectsUnsafeNavigation() {
        var group = BrowserTabGroup()
        let id = group.current.id
        group.update(id, url: URL(string: "https://example.test/page"), title: "Example", zoom: 1.5)
        group.update(id, zoom: 2)
        XCTAssertEqual(group.current.title, "Example")
        XCTAssertEqual(group.current.zoom, 2)
        group.update(id, url: URL(string: "file:///private/a"))
        XCTAssertEqual(group.current.url?.host, "example.test")
        group.select(UUID())
        group.close(UUID())
        group.update(UUID(), title: "Ignored")
        XCTAssertEqual(group.selectedID, id)
        XCTAssertEqual(group.current.title, "Example")
    }

    func testExplicitBlankNavigationClearsURLWithoutReplacingTab() {
        var group = BrowserTabGroup()
        let id = group.current.id
        group.update(id, url: URL(string: "https://example.test/page"), title: "Example", zoom: 1.5)
        group.clearURL(id)
        XCTAssertNil(group.current.url)
        XCTAssertEqual(group.current.id, id)
        XCTAssertEqual(group.current.zoom, 1.5)
        group.clearURL(UUID())
        XCTAssertEqual(group.tabs.count, 1)
    }
}
