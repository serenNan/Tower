#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserBookmarksTests: XCTestCase {
    /// Chrome 存书签的样子；真文件还有别的字段，这里照样夹几个。
    private func chrome(_ children: String, to file: URL, at time: TimeInterval) throws {
        try Data(#"{"checksum":"x","version":1,"roots":{"bookmark_bar":{"id":"1","name":"书签栏","type":"folder","date_added":"0","children":[\#(children)]},"other":{"id":"2","name":"其他书签","type":"folder","children":[{"id":"9","name":"不在栏上","type":"url","url":"https://other.test/"}]}}}"#.utf8).write(to: file)
        try FileManager.default.setAttributes([.modificationDate: Date(timeIntervalSince1970: time)], ofItemAtPath: file.path)
    }

    private func titles(_ bar: MacSyncedBookmarks) -> [String] {
        bar.layoutSubtreeIfNeeded()
        return bar.subviews.compactMap { $0 as? NSButton }.filter { !$0.isHidden && !($0 is NSPopUpButton) }.map(\.title)
    }

    func testChromeBookmarksOpenLeafDirectlyAndOverflowInOrder() throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: file) }
        try chrome(#"{"id":"3","name":"客户","type":"folder","children":[{"id":"4","name":"订单","type":"url","url":"https://example.test/order"},{"id":"5","name":"脚本","type":"url","url":"javascript:alert(1)"}]},{"id":"6","name":"","type":"url","url":"https://example.test/rate"}"#, to: file, at: 1)
        let bar = MacSyncedBookmarks(frame: NSRect(x: 0, y: 0, width: 550, height: 28))
        XCTAssertTrue(bar.isHidden, "没设文件就不占地方")
        bar.file = file
        XCTAssertEqual(titles(bar), ["客户", "https://example.test/rate"], "没起名的显示网址")
        XCTAssertFalse(bar.isHidden)
        var visited: URL?
        bar.visit = { visited = $0 }
        try XCTUnwrap(bar.subviews.compactMap { $0 as? NSButton }.last { !$0.isHidden }).performClick(nil)
        XCTAssertEqual(visited?.path, "/rate")
        bar.frame.size.width = 30
        bar.needsLayout = true
        bar.layoutSubtreeIfNeeded()
        let menu = try XCTUnwrap(bar.subviews.compactMap { $0 as? NSPopUpButton }.first { !$0.isHidden }?.menu)
        XCTAssertEqual(menu.items.dropFirst().map(\.title), ["客户", "https://example.test/rate"])
        let folder = try XCTUnwrap(menu.items[1].submenu)
        folder.performActionForItem(at: 0)
        XCTAssertEqual(visited?.path, "/order")
        XCTAssertEqual(folder.items.map(\.isEnabled), [true, false], "不是网址的不能点")
    }

    /// 在 Chrome 里改了，这里跟着变；Chrome 写到一半时留着原来的；Chrome 卸了就收起。
    func testFollowsChrome() throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: file) }
        let one = #"{"id":"3","name":"一","type":"url","url":"https://example.test/1"}"#, two = #"{"id":"4","name":"二","type":"url","url":"https://example.test/2"}"#
        try chrome(one, to: file, at: 1)
        let bar = MacSyncedBookmarks(frame: NSRect(x: 0, y: 0, width: 550, height: 28))
        bar.file = file
        XCTAssertEqual(titles(bar), ["一"])
        try chrome(two + "," + one, to: file, at: 2)
        bar.refresh()
        XCTAssertEqual(titles(bar), ["二", "一"])
        try Data("{\"roots\":".utf8).write(to: file)
        try FileManager.default.setAttributes([.modificationDate: Date(timeIntervalSince1970: 3)], ofItemAtPath: file.path)
        bar.refresh()
        XCTAssertEqual(titles(bar), ["二", "一"])
        try chrome(two, to: file, at: 3)
        bar.refresh()
        XCTAssertEqual(titles(bar), ["二"], "写完了要跟上，哪怕时间没再变")
        try FileManager.default.removeItem(at: file)
        bar.refresh()
        XCTAssertEqual(titles(bar), [])
        XCTAssertTrue(bar.isHidden)
    }

    func testAllSitesAndFavoritesRemainReachableAtNarrowWidths() throws {
        _ = NSApplication.shared
        let bar = MacBrowserBookmarks(frame: NSRect(x: 0, y: 0, width: 240, height: 28))
        let sites = (1...5).map { TenantSite(title: "公司站点\($0)", url: URL(string: "https://company.test/\($0)")!) }
        let favorites = (1...30).map {
            BrowserFavorite(url: URL(string: "https://favorites.test/\($0)")!, title: String(repeating: "很长的收藏标题", count: 4))
        }
        bar.showSites(sites)
        bar.showFavorites(favorites)
        bar.layoutSubtreeIfNeeded()
        let visible = bar.subviews.compactMap { $0 as? NSButton }.filter { $0 !== bar.overflow && !$0.isHidden }
        let menu = try XCTUnwrap(bar.overflow.menu)
        XCTAssertFalse(bar.overflow.isHidden)
        XCTAssertEqual(visible.count + menu.items.count - 1, 35)
        XCTAssertLessThanOrEqual(bar.overflow.frame.maxX, bar.bounds.maxX)
        for button in visible { XCTAssertLessThanOrEqual(button.frame.maxX, bar.overflow.frame.minX) }
        var visited: URL?, removed: URL?
        bar.visit = { visited = $0 }
        bar.remove = { removed = $0 }
        let companyIndex = try XCTUnwrap(menu.items.firstIndex { ($0.representedObject as? URL)?.host == "company.test" })
        menu.performActionForItem(at: companyIndex)
        XCTAssertEqual(visited, menu.items[companyIndex].representedObject as? URL)
        let favorite = try XCTUnwrap(menu.items.first { ($0.representedObject as? URL)?.host == "favorites.test" })
        let commands = try XCTUnwrap(favorite.submenu)
        commands.performActionForItem(at: 0)
        XCTAssertEqual(visited, favorite.representedObject as? URL)
        commands.performActionForItem(at: 1)
        XCTAssertEqual(removed, favorite.representedObject as? URL)
    }

    func testVisibleFavoriteKeepsOpenAndRemoveActionsAndHidesUnusedOverflow() throws {
        _ = NSApplication.shared
        let bar = MacBrowserBookmarks(frame: NSRect(x: 0, y: 0, width: 600, height: 28))
        let url = URL(string: "https://example.test/")!
        bar.showFavorites([BrowserFavorite(url: url, title: "收藏")])
        bar.layoutSubtreeIfNeeded()
        XCTAssertTrue(bar.overflow.isHidden)
        let button = try XCTUnwrap(bar.subviews.compactMap { $0 as? NSButton }.first { $0 !== bar.overflow })
        var visited: URL?, removed: URL?
        bar.visit = { visited = $0 }
        bar.remove = { removed = $0 }
        button.performClick(nil)
        XCTAssertEqual(visited, url)
        try XCTUnwrap(button.menu).performActionForItem(at: 1)
        XCTAssertEqual(removed, url)
    }
}
#endif
