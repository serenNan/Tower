import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserShortcutTests: XCTestCase {
    func testCommandActionsAndTabNumbers() {
        let actions: [(String, BrowserShortcutAction)] = [
            ("t", .newTab), ("w", .closeTab), ("r", .reload), ("[", .back), ("]", .forward),
            ("l", .focusAddress), ("f", .find), ("-", .zoomOut), ("0", .resetZoom),
            ("=", .zoomIn), ("+", .zoomIn), ("1", .selectTab(0)), ("8", .selectTab(7)), ("9", .lastTab)
        ]
        for (key, action) in actions {
            XCTAssertEqual(BrowserShortcut.action(key: key, modifiers: .command), action, key)
        }
        XCTAssertEqual(BrowserShortcut.action(key: "=", modifiers: [.command, .shift]), .zoomIn)
        XCTAssertEqual(BrowserShortcut.action(key: "+", modifiers: [.command, .shift]), .zoomIn)
        // ⌘⇧D 打开「更多」popover，大小写都认
        XCTAssertEqual(BrowserShortcut.action(key: "d", modifiers: [.command, .shift]), .details)
        XCTAssertEqual(BrowserShortcut.action(key: "D", modifiers: [.command, .shift]), .details)
        for modifiers in [BrowserShortcutModifiers.command, [.command, .option],
                          [.command, .control], [.command, .shift, .option], .shift] as [BrowserShortcutModifiers] {
            XCTAssertNil(BrowserShortcut.action(key: "d", modifiers: modifiers), "\(modifiers.rawValue)")
        }
    }

    func testControlTabAndStrictModifierFiltering() {
        XCTAssertEqual(BrowserShortcut.action(key: "\t", modifiers: .control), .nextTab)
        XCTAssertEqual(BrowserShortcut.action(key: "\t", modifiers: [.control, .shift]), .previousTab)
        XCTAssertEqual(BrowserShortcut.action(key: "", keyCode: 48, modifiers: .control), .nextTab)
        for modifiers in [[], .shift, [.command, .shift], [.command, .option], [.command, .control]] as [BrowserShortcutModifiers] {
            XCTAssertNil(BrowserShortcut.action(key: "t", modifiers: modifiers))
        }
        XCTAssertNil(BrowserShortcut.action(key: "\t", modifiers: [.control, .option]))
        XCTAssertNil(BrowserShortcut.action(key: "x", modifiers: .command))
        XCTAssertNil(BrowserShortcut.action(key: "T", modifiers: [.command, .shift]))
    }
}
