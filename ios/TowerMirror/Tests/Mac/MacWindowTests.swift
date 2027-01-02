#if os(macOS)
import AppKit
import SwiftUI
import XCTest
@testable import TowerMac

@MainActor
final class MacWindowTests: XCTestCase {
    func testWindowMinimumIncludesTitleBar() {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 900),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.contentView = NSHostingView(rootView: MacWindow())
        window.contentView?.layoutSubtreeIfNeeded()
        let minimumContent = NSRect(origin: .zero, size: window.contentView!.fittingSize)
        XCTAssertEqual(window.frameRect(forContentRect: minimumContent).size, NSSize(width: 400, height: 600))
    }

    func testImmersiveTitleBarConfiguresTransparentFullSizeWindow() {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 900),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable],
                              backing: .buffered, defer: false)
        window.contentView = NSHostingView(rootView: MacWindow())
        window.contentView?.layoutSubtreeIfNeeded()
        XCTAssertTrue(window.styleMask.contains(.fullSizeContentView))
        XCTAssertEqual(window.titleVisibility, .hidden)
        XCTAssertTrue(window.titlebarAppearsTransparent)
        XCTAssertFalse(window.isMovableByWindowBackground)
    }

    func testTitleBarUserScriptDefinesMacClassAndDragBridge() {
        let source = MacWindowTitleBar.script.source
        XCTAssertTrue(source.contains("mac-titlebar"))
        XCTAssertTrue(source.contains("mac-fullscreen"))
        XCTAssertTrue(source.contains("windowDrag"))
        XCTAssertTrue(source.contains("windowZoom"))
        XCTAssertTrue(source.contains("@media (min-width:900px) and (orientation:landscape)"))
        XCTAssertTrue(source.contains(".tn{padding-top:38px!important}"))
    }

    func testBrowserControlsTrafficLightInsetAdjustsHeaderLeadingEdge() {
        let controls = MacBrowserControls()
        XCTAssertEqual(controls.trafficLightInset, 0)
        XCTAssertEqual(controls.headerRow?.edgeInsets.left, 0)

        controls.trafficLightInset = MacWindow.trafficLightLeadingInset
        XCTAssertEqual(controls.headerRow?.edgeInsets.left, MacWindow.trafficLightLeadingInset)

        controls.trafficLightInset = 0
        XCTAssertEqual(controls.headerRow?.edgeInsets.left, 0)
    }
}
#endif
