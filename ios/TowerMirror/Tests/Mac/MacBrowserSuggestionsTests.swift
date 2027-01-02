#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserSuggestionsTests: XCTestCase {
    func testTypingAndAsyncRefreshPresentCurrentMatchesWithoutChangingEditorOrNavigating() throws {
        let (controls, window) = makeControls()
        defer { window.close() }
        let editor = try XCTUnwrap(controls.address.currentEditor() as? NSTextView)
        let entry = fakeEntry()
        var loaded = false, presentations = 0, visits = 0
        controls.suggestions = { text in loaded && text == "freight" ? [entry] : [] }
        controls.suggestionFocusOverride = { true }
        controls.suggestionPresentation = { items in XCTAssertEqual(items, [entry]); presentations += 1 }
        controls.visit = { _ in visits += 1 }
        controls.address.stringValue = "freight"
        editor.string = "freight"
        editor.setSelectedRange(NSRange(location: 2, length: 3))
        let selection = editor.selectedRange()
        controls.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: controls.address))
        XCTAssertEqual(presentations, 0)
        XCTAssertEqual(editor.string, "freight")
        XCTAssertEqual(editor.selectedRange(), selection)
        loaded = true
        controls.refreshSuggestions()
        XCTAssertEqual(presentations, 1)
        XCTAssertTrue(window.firstResponder === editor)
        XCTAssertEqual(editor.string, "freight")
        XCTAssertEqual(editor.selectedRange(), selection)
        XCTAssertEqual(visits, 0)
        XCTAssertNil(controls.comboBox(controls.address, completedString: "freight"))
        XCTAssertTrue(controls.dismissSuggestions())
        controls.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: controls.address))
        XCTAssertEqual(presentations, 2)
        controls.suggestionFocusOverride = { false }
        controls.refreshSuggestions()
        XCTAssertEqual(presentations, 2)
        XCTAssertFalse(controls.dismissSuggestions())
    }

    func testNativeArrowAndEditingEndDismissTheCustomCandidates() {
        let (controls, window) = makeControls()
        defer { window.close() }
        controls.suggestions = { _ in [self.fakeEntry()] }
        controls.suggestionFocusOverride = { true }
        var presentations = 0
        controls.suggestionPresentation = { _ in presentations += 1 }
        controls.address.stringValue = "freight"
        controls.address.currentEditor()?.string = "freight"
        controls.refreshSuggestions()
        controls.comboBoxWillPopUp(Notification(name: NSComboBox.willPopUpNotification))
        controls.refreshSuggestions()
        XCTAssertEqual(presentations, 1)
        XCTAssertFalse(controls.dismissSuggestions())
        controls.comboBoxWillDismiss(Notification(name: NSComboBox.willDismissNotification))
        controls.refreshSuggestions()
        XCTAssertEqual(presentations, 2)
        controls.controlTextDidEndEditing(Notification(name: NSControl.textDidEndEditingNotification))
        XCTAssertFalse(controls.dismissSuggestions())
    }

    func testHistoryCompletionRefreshesTheEditorWithoutAnotherKeystroke() throws {
        let (controls, window) = makeControls()
        defer { window.close() }
        let entry = fakeEntry(), releaseRead = DispatchSemaphore(value: 0)
        let history = ChromeHistory(readHistory: { releaseRead.wait(); return [entry] })
        controls.suggestions = { history.suggestions(for: $0) }
        controls.suggestionFocusOverride = { true }
        var presentations = 0, visits = 0
        controls.suggestionPresentation = { _ in presentations += 1 }
        controls.visit = { _ in visits += 1 }
        history.onChange = { controls.showHistoryStatus(history.status); controls.refreshSuggestions() }
        controls.address.stringValue = "freight"
        let editor = try XCTUnwrap(controls.address.currentEditor() as? NSTextView)
        editor.string = "freight"
        let complete = expectation(description: "background history updates candidates")
        history.refresh { complete.fulfill() }
        XCTAssertEqual(presentations, 0)
        releaseRead.signal()
        wait(for: [complete], timeout: 2)
        XCTAssertEqual(presentations, 1)
        XCTAssertEqual(editor.string, "freight")
        XCTAssertTrue(window.firstResponder === editor)
        XCTAssertEqual(visits, 0)
        history.onChange = nil
    }

    func testArrowEnterAndEscapeKeepTextUntilExplicitSelection() throws {
        let (controls, window) = makeControls()
        defer { window.close() }
        let editor = try XCTUnwrap(controls.address.currentEditor() as? NSTextView)
        let entry = fakeEntry()
        controls.suggestions = { _ in [entry] }
        controls.suggestionFocusOverride = { true }
        controls.suggestionPresentation = { _ in }
        controls.address.stringValue = "freight"
        editor.string = "freight"
        var visited: URL?
        controls.visit = { visited = $0 }
        controls.refreshSuggestions()
        XCTAssertTrue(controls.control(controls.address, textView: editor, doCommandBy: NSSelectorFromString("moveDown:")))
        XCTAssertNil(visited)
        XCTAssertEqual(editor.string, "freight")
        XCTAssertTrue(controls.control(controls.address, textView: editor, doCommandBy: NSSelectorFromString("insertNewline:")))
        XCTAssertEqual(visited, entry.url)
        visited = nil
        controls.refreshSuggestions()
        XCTAssertTrue(controls.control(controls.address, textView: editor, doCommandBy: NSSelectorFromString("cancelOperation:")))
        XCTAssertNil(visited)
        XCTAssertFalse(controls.dismissSuggestions())
    }

    func testRealPanelCanPrepareAsNonKeyChildWithoutShowingOrTakingEditor() throws {
        let (controls, window) = makeControls()
        defer { window.close() }
        let editor = window.firstResponder
        let suggestions = MacBrowserSuggestions()
        suggestions.update([fakeEntry()])
        XCTAssertTrue(suggestions.prepare(relativeTo: controls.address))
        XCTAssertFalse(suggestions.window.canBecomeKey)
        XCTAssertFalse(suggestions.window.canBecomeMain)
        XCTAssertFalse(suggestions.window.isVisible)
        XCTAssertTrue(suggestions.window.parent === window)
        XCTAssertTrue(window.firstResponder === editor)
        XCTAssertGreaterThan(suggestions.window.frame.width, 0)
        NotificationCenter.default.post(name: NSWindow.didResignKeyNotification, object: window)
        XCTAssertNil(suggestions.window.parent)
    }

    private func makeControls() -> (MacBrowserControls, NSWindow) {
        _ = NSApplication.shared
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 500, height: 350),
                              styleMask: .titled, backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        let controls = MacBrowserControls(frame: NSRect(x: 0, y: 0, width: 500, height: 300))
        window.contentView = controls
        window.makeFirstResponder(controls.address)
        return (controls, window)
    }

    private func fakeEntry() -> ChromeHistoryEntry {
        ChromeHistoryEntry(url: URL(string: "https://freight.example.test/")!, title: "Fake history", visitCount: 1, lastVisitTime: 1)
    }
}
#endif
