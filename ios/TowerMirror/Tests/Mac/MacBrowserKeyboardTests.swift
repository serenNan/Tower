#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserKeyboardTests: XCTestCase {
    func testLiveShortcutOverridesReplaceDefaultsAndRespectRecording() {
        let (window, controller) = makeController()
        defer { window.close() }
        controller.focusBrowserAddress()
        controller.model.shortcutKeys = ["newTab": ["M+y"], "closeTab": []]
        XCTAssertFalse(controller.handleBrowserKeyEvent(key("t", code: 17, window: window)))
        XCTAssertFalse(controller.handleBrowserKeyEvent(key("w", code: 13, window: window)))
        XCTAssertTrue(controller.handleBrowserKeyEvent(key("y", code: 16, window: window)))
        controller.model.recordingShortcut = true
        XCTAssertFalse(controller.handleBrowserKeyEvent(key("y", code: 16, window: window)))
    }

    func testShortcutsRequireBrowserFocusIncludingAddressFieldEditor() throws {
        let (window, controller) = makeController()
        defer { window.close() }
        let mirror = NSTextView(frame: NSRect(x: 0, y: 0, width: 100, height: 40))
        controller.mainContent.view.addSubview(mirror)
        XCTAssertTrue(window.makeFirstResponder(mirror))
        let create = key("t", code: 17, window: window)
        XCTAssertFalse(controller.browserHasKeyboardFocus)
        XCTAssertFalse(controller.handleBrowserKeyEvent(create))
        XCTAssertEqual(controller.browser.tabs.count, 1)

        controller.focusBrowserAddress()
        XCTAssertTrue(controller.browserHasKeyboardFocus)
        XCTAssertTrue(controller.handleBrowserKeyEvent(create))
        XCTAssertEqual(controller.browser.tabs.count, 2)
        XCTAssertTrue(controller.browserHasKeyboardFocus)
        XCTAssertTrue(controller.handleBrowserKeyEvent(key("w", code: 13, window: window)))
        XCTAssertEqual(controller.browser.tabs.count, 1)
        XCTAssertTrue(controller.handleBrowserKeyEvent(key("w", code: 13, window: window)))
        XCTAssertEqual(controller.browser.tabs.count, 1)
        XCTAssertNil(controller.browser.tabs[0].url)
        XCTAssertFalse(controller.handleBrowserKeyEvent(key("q", code: 12, window: window)))
        let other = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: false)
        other.isReleasedWhenClosed = false
        defer { other.close() }
        XCTAssertFalse(controller.handleBrowserKeyEvent(key("t", code: 17, window: other)))
    }

    /// 地址栏必须能输入：换成自绘 cell 后仍可编辑/可选中、能成为第一响应者、field editor 能写入文字。
    /// （真实鼠标点击依赖窗口几何，无头测试窗口会被压到最小，点击路径靠手动验证。）
    func testAddressIsEditableAndFieldEditorAcceptsText() throws {
        let (window, controller) = makeController()
        defer { window.close() }
        let address = controller.browser.controls.address
        XCTAssertTrue(address.isEditable && address.isSelectable && address.isEnabled, "地址栏必须可编辑/可选中")
        let inside = address.superview!.convert(NSPoint(x: address.frame.midX, y: address.frame.midY), from: address.superview)
        XCTAssertTrue(address.hitTest(inside) === address || address.hitTest(inside)?.isDescendant(of: address) == true)
        XCTAssertTrue(window.makeFirstResponder(address))
        let editor = try XCTUnwrap(address.currentEditor() as? NSTextView)
        XCTAssertTrue(window.firstResponder === editor)
        XCTAssertTrue(editor.isEditable, "field editor 必须可编辑")
        editor.insertText("abc", replacementRange: NSRange(location: NSNotFound, length: 0))
        XCTAssertEqual(editor.string, "abc")
        XCTAssertEqual(address.stringValue, "abc")
    }

    func testAddressSelectAllFindFocusAndPerTabZoom() throws {
        let (window, controller) = makeController()
        defer { window.close() }
        let first = controller.browser.currentTabID
        controller.focusBrowserAddress()
        controller.performBrowserShortcut(.zoomIn)
        XCTAssertEqual(controller.browser.webView.pageZoom, 1.1, accuracy: 0.0001)
        controller.performBrowserShortcut(.newTab)
        XCTAssertEqual(controller.browser.webView.pageZoom, 1)
        controller.performBrowserShortcut(.zoomOut)
        XCTAssertEqual(controller.browser.webView.pageZoom, 0.9, accuracy: 0.0001)
        controller.performBrowserShortcut(.resetZoom)
        XCTAssertEqual(controller.browser.webView.pageZoom, 1)
        controller.browser.selectTab(first)
        XCTAssertEqual(controller.browser.webView.pageZoom, 1.1, accuracy: 0.0001)
        let address = "https://example.test/path"
        controller.browser.controls.address.stringValue = address
        controller.performBrowserShortcut(.focusAddress)
        let editor = try XCTUnwrap(controller.browser.controls.address.currentEditor() as? NSTextView)
        XCTAssertEqual(editor.selectedRange(), NSRange(location: 0, length: address.utf16.count))
        controller.performBrowserShortcut(.find)
        XCTAssertFalse(controller.browserFindBar.isHidden)
        XCTAssertTrue(controller.browserHasKeyboardFocus)
        XCTAssertEqual(controller.browserFindBar.field.accessibilityLabel(), "页内查找")
    }

    func testExistingNavigationMenusRouteToTheFocusedPage() {
        let (window, controller) = makeController()
        defer { window.close() }
        controller.focusBrowserAddress()
        XCTAssertTrue(controller.browserHasKeyboardFocus)
        let mirror = NSTextView()
        controller.mainContent.view.addSubview(mirror)
        XCTAssertTrue(window.makeFirstResponder(mirror))
        XCTAssertFalse(controller.browserHasKeyboardFocus)
    }

    func testEscapeFromExplicitFullWindowKeepsSelectedTabInSplit() async throws {
        let (window, controller) = makeController()
        defer { window.close() }
        let mirror = NSTextView()
        controller.mainContent.view.addSubview(mirror)
        XCTAssertTrue(window.makeFirstResponder(mirror))
        controller.toggleBrowserFullWindow()
        controller.view.layoutSubtreeIfNeeded()
        XCTAssertTrue(controller.browserFullWindow)
        for _ in 0..<20 {
            if controller.browserHasKeyboardFocus { break }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertTrue(controller.browserHasKeyboardFocus)
        controller.focusBrowserAddress()
        let page = controller.browser.webView
        controller.showBrowserFind()
        XCTAssertTrue(controller.handleBrowserKeyEvent(key("\u{1b}", code: 53, window: window, flags: [])))
        XCTAssertTrue(controller.browserFindBar.isHidden)
        XCTAssertTrue(controller.browserFullWindow)
        XCTAssertTrue(controller.handleBrowserKeyEvent(key("\u{1b}", code: 53, window: window, flags: [])))
        XCTAssertTrue(controller.browserVisible)
        try await waitUntil { !controller.browserFullWindow }
        XCTAssertTrue(controller.browser.webView === page)
    }

    func testPageFindUsesOnlyTheSelectedTab() async throws {
        let (window, controller) = makeController()
        defer { window.close() }
        let first = controller.browser.currentTabID
        try await load("needle", in: controller.browser.webView)
        controller.showBrowserFind()
        let row = try XCTUnwrap(controller.browserFindBar.subviews.first as? NSStackView)
        let result = try XCTUnwrap(row.arrangedSubviews.compactMap { $0 as? NSTextField }
            .first { $0.accessibilityLabel() == "页内查找结果" })
        controller.browserFindBar.field.stringValue = "missing"
        controller.findInBrowser(backwards: false)
        try await waitUntil { result.stringValue == "未找到" }
        controller.browserFindBar.field.stringValue = "needle"
        controller.findInBrowser(backwards: false)
        try await waitUntil { result.stringValue.isEmpty }
        controller.browser.newTab()
        try await load("other page", in: controller.browser.webView)
        controller.findInBrowser(backwards: false)
        try await waitUntil { result.stringValue == "未找到" }
        controller.browser.selectTab(first)
        controller.findInBrowser(backwards: false)
        try await waitUntil { result.stringValue.isEmpty }
    }

    func testEscapeDismissesAddressSuggestionsBeforeLeavingFullWindow() async throws {
        let (window, controller) = makeController()
        defer { window.close() }
        controller.toggleBrowserFullWindow()
        controller.view.layoutSubtreeIfNeeded()
        controller.focusBrowserAddress()
        let controls = controller.browser.controls
        controls.suggestionFocusOverride = { true }
        controls.suggestionPresentation = { _ in }
        controls.suggestions = { _ in [ChromeHistoryEntry(url: URL(string: "https://fake.example.test/")!,
            title: "Fake", visitCount: 1, lastVisitTime: 1)] }
        controls.address.stringValue = "fake"
        controls.address.currentEditor()?.string = "fake"
        controls.refreshSuggestions()
        let escape = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0,
            windowNumber: window.windowNumber, context: nil, characters: "\u{1b}",
            charactersIgnoringModifiers: "\u{1b}", isARepeat: false, keyCode: 53)!
        XCTAssertTrue(controller.handleBrowserKeyEvent(escape))
        XCTAssertTrue(controller.browserVisible)
        XCTAssertFalse(controls.dismissSuggestions())
        XCTAssertTrue(controller.handleBrowserKeyEvent(escape))
        XCTAssertTrue(controller.browserVisible)
        try await waitUntil { !controller.browserFullWindow }
    }

    private func load(_ text: String, in web: WKWebView) async throws {
        web.loadHTMLString("<html><body>\(text)</body></html>", baseURL: nil)
        for _ in 0..<100 {
            if (try? await web.evaluateJavaScript("document.body.textContent")) as? String == text { return }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTFail("Local test page did not load")
    }

    private func waitUntil(_ condition: () -> Bool) async throws {
        for _ in 0..<100 {
            if condition() { return }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTFail("Timed out waiting for browser state")
    }

    private func makeController() -> (NSWindow, MacWebController) {
        _ = NSApplication.shared
        let suite = "BrowserKeyboardTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        let controller = MacWebController(model: AppModel())
        controller.browser = MacBrowserPanel(store: BrowserStore(defaults: defaults),
                                              tenants: TenantStore(defaults: defaults),
                                              tabs: BrowserTabStore(defaults: defaults),
                                    history: ChromeHistory(defaults: defaults, importDirectory: nil))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 900),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentViewController = controller
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/fake")!)
        controller.view.layoutSubtreeIfNeeded()
        return (window, controller)
    }

    /// ⌘⇧D 打开「更多」popover；⌘D 等其它修饰组合不吞键。
    func testCommandShiftDOpensDetailsPopover() throws {
        let (window, controller) = makeController()
        defer { window.close() }
        controller.focusBrowserAddress()
        XCTAssertFalse(controller.browser.controls.isDetailsShown)
        XCTAssertTrue(controller.handleBrowserKeyEvent(key("D", code: 2, window: window, flags: [.command, .shift])))
        XCTAssertTrue(controller.browser.controls.isDetailsShown)
        XCTAssertTrue(controller.handleBrowserKeyEvent(key("D", code: 2, window: window, flags: [.command, .shift])))
        XCTAssertFalse(controller.browser.controls.isDetailsShown, "再按一次收起")
        XCTAssertFalse(controller.handleBrowserKeyEvent(key("d", code: 2, window: window, flags: .command)))
        XCTAssertFalse(controller.browser.controls.isDetailsShown, "⌘D 不触发")
    }

    /// 编辑态（field editor）里 ⌘⇧D 仍可达，且 field editor 菜单带「更多」入口。
    func testDetailsShortcutReachableWhileEditingAddress() throws {
        let (window, controller) = makeController()
        defer { window.close() }
        controller.focusBrowserAddress()
        let editor = try XCTUnwrap(controller.browser.controls.address.currentEditor() as? NSTextView)
        XCTAssertTrue(controller.browserHasKeyboardFocus)
        XCTAssertTrue(editor.menu?.items.contains { $0.title == MacBrowserControls.detailsItemTitle } == true,
                      "编辑态菜单含「更多」入口 (\(editor.menu?.items.map(\.title) ?? []))")
        XCTAssertTrue(controller.handleBrowserKeyEvent(key("D", code: 2, window: window, flags: [.command, .shift])))
        XCTAssertTrue(controller.browser.controls.isDetailsShown, "编辑中 ⌘⇧D 打开 popover")
    }

    private func key(_ text: String, code: UInt16, window: NSWindow,
                     flags: NSEvent.ModifierFlags = .command) -> NSEvent {
        NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: flags, timestamp: 0,
                         windowNumber: window.windowNumber, context: nil, characters: text,
                         charactersIgnoringModifiers: text, isARepeat: false, keyCode: code)!
    }
}
#endif
