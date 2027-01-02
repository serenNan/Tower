#if os(iOS)
import UIKit
import XCTest
@testable import TowerMirror

@MainActor
final class WebViewControllerBrowserTests: XCTestCase {
    func testPhoneBookmarkStripKeepsFoldersAndLinksAcrossPresentations() throws {
        let (parent, controller) = makeController(sizeClass: .compact)
        controller.traitOverrides.userInterfaceIdiom = .phone
        controller.view.frame = CGRect(x: 0, y: 0, width: 320, height: 760)
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let file = dir.appendingPathComponent("bar.json")
        let data = #"{"id":"1","title":"","children":[{"id":"2","title":"工作","children":[{"id":"3","title":"客户","children":[{"id":"4","title":"订单","url":"https://example.test/1"}]}]},{"id":"5","title":"物流","url":"https://example.test/2"}]}"#
        try Data(data.utf8).write(to: file)
        controller.browser.bookmarkFile = file
        controller.setBrowserVisible(true)
        let controls = controller.browser.controls
        for expanded in [false, true] {
            if expanded { controls.sizeButton.sendActions(for: .touchUpInside) }
            controls.layoutIfNeeded()
            let buttons = controls.bookmarkItems.arrangedSubviews.compactMap { $0 as? UIButton }
            XCTAssertEqual(Array(buttons.prefix(2).compactMap(\.currentTitle)), ["工作", "物流"])
            let folder = try XCTUnwrap(buttons.first)
            XCTAssertTrue(folder.showsMenuAsPrimaryAction)
            let nested = try XCTUnwrap(folder.menu?.children.first as? UIMenu)
            XCTAssertEqual(nested.children.first?.title, "订单")
            var visited: URL?
            controls.visit = { visited = $0 }
            buttons[1].sendActions(for: .touchUpInside)
            XCTAssertEqual(visited?.absoluteString, "https://example.test/2")
            XCTAssertGreaterThan(controls.bookmarkItems.convert(folder.frame, to: controls).midY,
                                 controls.address.convert(controls.address.bounds, to: controls).midY)
        }
        withExtendedLifetime(parent) {}
    }

    func testPhoneOpensFromBottomAndReopensAsSheet() {
        let (parent, controller) = makeController(sizeClass: .compact)
        controller.traitOverrides.userInterfaceIdiom = .phone
        controller.view.frame = CGRect(x: 0, y: 0, width: 390, height: 844)
        controller.setBrowserVisible(true)
        let sheet = controller.browser.view.frame
        XCTAssertEqual(sheet.height, controller.view.bounds.height * 0.85, accuracy: 0.5)
        XCTAssertEqual(sheet.maxY, controller.view.bounds.maxY)
        XCTAssertFalse(controller.webView.isHidden)
        let page = controller.browser.webView
        XCTAssertTrue(controller.conversationTap.isEnabled)
        XCTAssertFalse(controller.conversationTap.cancelsTouchesInView)
        controller.tapPaneWebView = page
        controller.dockBrowser()
        XCTAssertFalse(controller.webView.isHidden)
        XCTAssertTrue(controller.browser.view.isHidden)
        XCTAssertFalse(controller.browserDockButton.isHidden)
        XCTAssertLessThan(controller.webView.frame.maxY, controller.view.bounds.maxY)
        controller.browserDockButton.sendActions(for: .touchUpInside)
        XCTAssertTrue(controller.browserDockButton.isHidden)
        XCTAssertTrue(controller.browser.webView === page)
        XCTAssertEqual(controller.browser.view.frame, sheet)
        let sizeButton = controller.browser.controls.sizeButton
        XCTAssertFalse(sizeButton.isHidden)
        sizeButton.sendActions(for: .touchUpInside)
        XCTAssertEqual(controller.browser.view.frame, controller.view.bounds)
        XCTAssertTrue(controller.webView.isHidden)
        XCTAssertEqual(sizeButton.currentTitle, "弹窗")
        let sessionButton = controller.browserDockButton
        XCTAssertFalse(sessionButton.isHidden)
        XCTAssertEqual(sessionButton.configuration?.title, "会话")
        sessionButton.sendActions(for: .touchUpInside)
        XCTAssertFalse(controller.webView.isHidden)
        XCTAssertLessThan(controller.webView.frame.height, controller.view.bounds.height)
        XCTAssertEqual(controller.browser.view.frame, controller.view.bounds)
        XCTAssertTrue(controller.browser.webView === page)
        let chatFrame = controller.webView.frame
        let inside = CGPoint(x: chatFrame.midX, y: chatFrame.midY)
        XCTAssertTrue(controller.view.hitTest(inside, with: nil)?.isDescendant(of: controller.webView) == true)
        XCTAssertEqual(sessionButton.configuration?.title, "收起会话")
        sessionButton.sendActions(for: .touchUpInside)
        XCTAssertTrue(controller.webView.isHidden)
        sizeButton.sendActions(for: .touchUpInside)
        XCTAssertEqual(controller.browser.view.frame, sheet)
        XCTAssertTrue(controller.browser.webView === page)
        sizeButton.sendActions(for: .touchUpInside)
        controller.setBrowserVisible(false)
        controller.setBrowserVisible(true)
        XCTAssertEqual(controller.browser.view.frame, sheet)
        controller.traitOverrides.horizontalSizeClass = .regular
        controller.view.frame = CGRect(x: 0, y: 0, width: 844, height: 390)
        controller.layoutBrowser()
        XCTAssertEqual(controller.browser.view.frame.height, 390 * 0.85, accuracy: 0.5)
        XCTAssertEqual(controller.browser.view.frame.maxY, 390)
        withExtendedLifetime(parent) {}
    }

    func testPhoneBlankSheetUsesDarkPanelBehindReadableHint() async throws {
        let (parent, controller) = makeController(sizeClass: .compact)
        controller.traitOverrides.userInterfaceIdiom = .phone
        controller.overrideUserInterfaceStyle = .light
        controller.setBrowserVisible(true)
        let panel = controller.browser
        for pane in [nil, UUID().uuidString] {
            panel.switchPane(pane)
            let hint = try XCTUnwrap(panel.view.subviews.compactMap { $0 as? UILabel }.first)
            XCTAssertFalse(hint.isHidden)
            XCTAssertTrue(panel.webView.isHidden)
            XCTAssertEqual(panel.view.traitCollection.userInterfaceStyle, .dark)
            XCTAssertTrue(hint.text?.contains("输入网址") == true)
            panel.webView.loadHTMLString("<html><title>已打开</title><a href='about:blank'>空白页</a></html>", baseURL: URL(string: "https://example.test/order")!)
            for _ in 0..<100 {
                if !panel.webView.isHidden && hint.isHidden { break }
                try await Task.sleep(nanoseconds: 25_000_000)
            }
            XCTAssertFalse(panel.webView.isHidden)
            XCTAssertTrue(hint.isHidden)
            _ = try await panel.webView.evaluateJavaScript("document.querySelector('a').click(); true")
            for _ in 0..<100 {
                if panel.webView.isHidden && !hint.isHidden { break }
                try await Task.sleep(nanoseconds: 25_000_000)
            }
            XCTAssertTrue(panel.webView.isHidden)
            XCTAssertFalse(hint.isHidden)
        }
        withExtendedLifetime(parent) {}
    }

    func testCompactBrowserUsesWholeViewAndClosingRestoresMirror() {
        let (parent, controller) = makeController(sizeClass: .compact)
        controller.setBrowserVisible(true)
        XCTAssertEqual(controller.browser.view.frame, controller.view.bounds)
        XCTAssertTrue(controller.webView.isHidden)
        XCTAssertTrue(controller.divider.isHidden)
        controller.setBrowserVisible(false)
        XCTAssertFalse(controller.webView.isHidden)
        XCTAssertEqual(controller.webView.frame, controller.view.bounds)
        XCTAssertTrue(controller.browser.view.isHidden)
        XCTAssertTrue(controller.divider.isHidden)
        withExtendedLifetime(parent) {}
    }

    func testChangingToRegularRestoresSplitWithoutClosingBrowser() {
        let (parent, controller) = makeController(sizeClass: .compact)
        controller.setBrowserVisible(true)
        controller.traitOverrides.horizontalSizeClass = .regular
        controller.layoutBrowser()
        XCTAssertTrue(controller.browserVisible)
        XCTAssertFalse(controller.webView.isHidden)
        XCTAssertFalse(controller.divider.isHidden)
        XCTAssertGreaterThan(controller.webView.frame.width, 0)
        XCTAssertGreaterThan(controller.browser.view.frame.width, 0)
        XCTAssertLessThan(controller.browser.view.frame.width, controller.view.bounds.width)
        XCTAssertEqual(controller.browser.view.frame.maxX, controller.view.bounds.maxX)
        controller.traitOverrides.horizontalSizeClass = .compact
        controller.layoutBrowser()
        XCTAssertEqual(controller.browser.view.frame, controller.view.bounds)
        XCTAssertTrue(controller.webView.isHidden)
        XCTAssertTrue(controller.divider.isHidden)
        withExtendedLifetime(parent) {}
    }

    private func makeController(sizeClass: UIUserInterfaceSizeClass) -> (UIViewController, WebViewController) {
        let parent = UIViewController()
        let controller = WebViewController(model: AppModel())
        parent.addChild(controller)
        parent.view.addSubview(controller.view)
        controller.didMove(toParent: parent)
        controller.view.frame = CGRect(x: 0, y: 0, width: 1024, height: 768)
        controller.traitOverrides.userInterfaceIdiom = .pad
        controller.traitOverrides.horizontalSizeClass = sizeClass
        return (parent, controller)
    }
}
#endif
