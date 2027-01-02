#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserTabBarTests: XCTestCase {
    func testSelectCloseAndAddCallbacksUseStableIDs() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: NSRect(x: 0, y: 0, width: 600, height: 100))
        let states = (1...3).map { BrowserTabState(title: "标签\($0)") }
        var selected: [UUID] = [], closed: [UUID] = [], created = 0
        controls.selectTab = { selected.append($0) }
        controls.closeTab = { closed.append($0) }
        controls.newTab = { created += 1 }
        controls.showTabs(states, selectedID: states[0].id)
        let bar = controls.tabBar
        controls.layoutSubtreeIfNeeded()
        bar.layoutSubtreeIfNeeded()
        bar.tabs[1].title.performClick(nil)
        XCTAssertFalse(bar.tabs[1].closeButton.isHidden)
        bar.tabs[1].closeButton.performClick(nil)
        bar.add.performClick(nil)
        XCTAssertEqual(selected, [states[1].id])
        XCTAssertEqual(closed, [states[1].id])
        XCTAssertEqual(created, 1)
        let original = bar.tabs[1]
        var changed = states
        changed[1].title = "网页加载后的标题"
        controls.showTabs(changed, selectedID: changed[1].id)
        XCTAssertTrue(bar.tabs[1] === original)
        XCTAssertEqual(bar.tabs[1].title.title, "网页加载后的标题")
    }

    func testOrderTabTitlesFitWhenSpacePermits() {
        let bar = MacBrowserTabBar(frame: NSRect(x: 0, y: 0, width: 600, height: 28))
        let states = ["订单进度", "订单明细"].map { BrowserTabState(title: $0) }
        bar.show(states, selectedID: states[0].id)
        bar.layoutSubtreeIfNeeded()
        for tab in bar.tabs {
            XCTAssertGreaterThanOrEqual(tab.title.frame.width, tab.title.intrinsicContentSize.width)
        }
    }

    func testShortTitleFitsWhileLongTitlesShareRemainingWidth() {
        let bar = MacBrowserTabBar(frame: NSRect(x: 0, y: 0, width: 560, height: 28))
        let states = ["订单", String(repeating: "明细", count: 50), String(repeating: "记录", count: 80)]
            .map { BrowserTabState(title: $0) }
        bar.show(states, selectedID: states[0].id)
        bar.layoutSubtreeIfNeeded()
        XCTAssertEqual(bar.tabs[0].frame.width, bar.tabs[0].preferredWidth)
        XCTAssertEqual(bar.tabs[1].frame.width, bar.tabs[2].frame.width, accuracy: 0.01)
        XCTAssertGreaterThan(bar.tabs[1].frame.width, bar.tabs[0].frame.width)
        XCTAssertLessThanOrEqual(bar.add.frame.maxX, bar.bounds.maxX)
    }

    func testLongTitleStaysCompactWithFullTooltip() {
        let bar = MacBrowserTabBar(frame: NSRect(x: 0, y: 0, width: 1600, height: 28))
        let state = BrowserTabState(title: "asdfasdfas fsadf saf sadf_百度知道")
        bar.show([state], selectedID: state.id)
        bar.layoutSubtreeIfNeeded()
        let tab = bar.tabs[0]
        XCTAssertLessThan(tab.title.frame.width, tab.title.intrinsicContentSize.width)
        XCTAssertEqual(tab.title.toolTip, state.title)
    }

    func testFortyLongTabsShareWidthAndKeepCloseInContextMenu() throws {
        _ = NSApplication.shared
        let bar = MacBrowserTabBar(frame: NSRect(x: 0, y: 0, width: 250, height: 28))
        let states = (1...40).map { BrowserTabState(title: "标签\($0)" + String(repeating: "长标题", count: 20)) }
        bar.show(states, selectedID: states[0].id)
        bar.layoutSubtreeIfNeeded()
        XCTAssertEqual(bar.tabs.count, 40)
        for tab in bar.tabs {
            XCTAssertEqual(tab.frame.width, bar.tabs[0].frame.width, accuracy: 0.01)
            XCTAssertLessThanOrEqual(tab.frame.maxX, bar.bounds.maxX)
            XCTAssertLessThanOrEqual(tab.title.frame.maxX, tab.bounds.maxX)
            XCTAssertEqual(tab.title.cell?.lineBreakMode, .byTruncatingTail)
        }
        XCTAssertLessThanOrEqual(bar.add.frame.maxX, bar.bounds.maxX)
        var closed: UUID?
        bar.closeTab = { closed = $0 }
        try XCTUnwrap(bar.tabs[0].title.menu).performActionForItem(at: 0)
        XCTAssertEqual(closed, states[0].id)
    }
}
#endif
