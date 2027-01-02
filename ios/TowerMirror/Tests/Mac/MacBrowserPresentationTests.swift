#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserPresentationTests: XCTestCase {
    func testNarrowBrowserFillsContentAndWideningRestoresSplitWidth() {
        let controller = MacWebController(model: AppModel())
        let saved = controller.browserStore.width
        defer { controller.browserStore.width = saved }
        controller.browserStore.width = 420
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.view.frame = NSRect(x: 0, y: 0, width: 600, height: 600)
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        controller.view.layoutSubtreeIfNeeded()
        XCTAssertTrue(controller.browserFullWindow)
        XCTAssertTrue(controller.mainItem.isCollapsed)
        XCTAssertFalse(controller.browserItem.isCollapsed)
        XCTAssertEqual(controller.browser.view.bounds.width, 600, accuracy: 1)
        XCTAssertEqual(controller.browserStore.width, 420)

        controller.view.frame.size.width = 1200
        controller.view.layoutSubtreeIfNeeded()
        XCTAssertFalse(controller.browserFullWindow)
        XCTAssertFalse(controller.mainItem.isCollapsed)
        XCTAssertEqual(controller.browser.view.bounds.width, 420, accuracy: 1)
        XCTAssertEqual(controller.webView.pageZoom, 1)

        for (width, fullWindow) in [(640.9, true), (800.0, false), (400.0, true), (900.0, false)] {
            controller.view.frame.size.width = width
            controller.view.layoutSubtreeIfNeeded()
            XCTAssertEqual(controller.browserFullWindow, fullWindow, "width=\(width)")
            XCTAssertEqual(controller.mainItem.isCollapsed, fullWindow)
            XCTAssertFalse(controller.browserItem.isCollapsed)
            XCTAssertEqual(controller.browser.view.bounds.width, fullWindow ? width : 420, accuracy: 1)
            XCTAssertEqual(controller.browserStore.width, 420)
        }
    }

    func testOpeningNarrowWindowLeavesRoomToDragBrowserDivider() {
        let (controller, window) = attachWindow(width: 550)
        defer { closeWindow(window, controller) }
        #if DEBUG
        MacWebController.reduceMotionOverride = true
        #endif
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        window.layoutIfNeeded()
        let split = controller.splitController.splitView
        XCTAssertFalse(controller.mainItem.isCollapsed)
        XCTAssertGreaterThan(split.bounds.width, 720)
        split.setPosition(350, ofDividerAt: 0)
        split.layoutSubtreeIfNeeded()
        let first = controller.mainContent.view.bounds.width
        split.setPosition(400, ofDividerAt: 0)
        split.layoutSubtreeIfNeeded()
        XCTAssertEqual(controller.mainContent.view.bounds.width - first, 50, accuracy: 1)

        window.setContentSize(NSSize(width: 700, height: 600))
        window.layoutIfNeeded()
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/second")!)
        controller.followBrowserPane(URL(string: "http://127.0.0.1:8792/s/test")!)
        window.layoutIfNeeded()
        XCTAssertEqual(controller.view.bounds.width, 700, accuracy: 1)
    }

    func testFullWindowSessionButtonAndPerPaneFloatMemory() {
        let (controller, window) = attachWindow(width: 1200)
        defer { closeWindow(window, controller) }
        #if DEBUG
        MacWebController.reduceMotionOverride = true
        #endif
        controller.base = URL(string: "http://127.0.0.1:8792")!
        let a = controller.base!.appendingPathComponent("s/a")
        let b = controller.base!.appendingPathComponent("s/b")
        controller.setBrowserVisible(true, at: a)
        controller.toggleBrowserFullWindow()
        let button = controller.sessionFloat.button
        XCTAssertNotNil(button.superview)
        let menu = controller.sessionFloat.sessionMenu(rows: [["a", "会话 A"], ["b", "会话 B"]], pane: "a")
        XCTAssertEqual(menu.items.prefix(2).map(\.title), ["会话 A", "会话 B"])
        XCTAssertEqual(menu.items.first?.state, .on)
        XCTAssertEqual(menu.items.count, 2)
        let picker = (button.superview as? NSStackView)?.arrangedSubviews
            .compactMap { $0 as? NSButton }.first { $0.toolTip == "切换会话" && $0 !== button }
        XCTAssertNotNil(picker?.image)
        XCTAssertNotEqual(picker?.action, button.action)
        guard button.toolTip != "切换会话" else { XCTFail("会话按钮仍会打开列表"); return }
        button.performClick(nil)
        XCTAssertTrue(controller.webView.window is NSPanel)
        button.performClick(nil)
        XCTAssertTrue(controller.webView.window === window)
        XCTAssertEqual(controller.browser.pane, "a")
        button.performClick(nil)
        XCTAssertTrue(controller.webView.window is NSPanel)
        controller.setBrowserVisible(true, at: b)
        XCTAssertFalse(controller.browserFullWindow)
        XCTAssertTrue(controller.webView.window === window)
        controller.toggleBrowserFullWindow()
        controller.followBrowserPane(a)
        XCTAssertTrue(controller.browserFullWindow)
        XCTAssertTrue(controller.webView.window is NSPanel)
        controller.followBrowserPane(b)
        XCTAssertTrue(controller.browserFullWindow)
        XCTAssertTrue(controller.webView.window === window)
        controller.followBrowserPane(a)
        controller.model.locked = true
        controller.sessionFloat.refresh()
        XCTAssertTrue(controller.webView.window === window)
        controller.model.locked = false
        controller.sessionFloat.refresh()
        XCTAssertTrue(controller.webView.window is NSPanel)
        controller.webView.window?.performClose(nil)
        XCTAssertTrue(controller.webView.window === window)
        XCTAssertTrue(controller.browserFullWindow)
        controller.followBrowserPane(b)
        controller.followBrowserPane(a)
        XCTAssertTrue(controller.webView.window === window)
    }

    func testEscapeReturnsToMirrorOnlyInFullWindowMode() {
        let controller = MacWebController(model: AppModel())
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.view.frame = NSRect(x: 0, y: 0, width: 1200, height: 600)
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        XCTAssertFalse(controller.exitFullWindowBrowser())
        XCTAssertTrue(controller.browserVisible)
        controller.view.frame.size.width = 600
        controller.view.layoutSubtreeIfNeeded()
        XCTAssertTrue(controller.exitFullWindowBrowser())
        XCTAssertFalse(controller.browserVisible)
        XCTAssertFalse(controller.mainItem.isCollapsed)
        XCTAssertTrue(controller.browserItem.isCollapsed)
        XCTAssertFalse(controller.exitFullWindowBrowser())
    }

    /// 显式全屏：宽度够分栏时点全屏→铺满，再点→回分栏；宽度阈值不再垄断。
    func testExplicitFullWindowOverridesWidthRule() {
        let controller = MacWebController(model: AppModel())
        let saved = controller.browserStore.width
        defer { controller.browserStore.width = saved }
        controller.browserStore.width = 420
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.view.frame = NSRect(x: 0, y: 0, width: 1200, height: 600)
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        controller.view.layoutSubtreeIfNeeded()
        XCTAssertFalse(controller.browserFullWindow)

        controller.toggleBrowserFullWindow()
        controller.view.layoutSubtreeIfNeeded()
        XCTAssertEqual(controller.browserFullWindowOverride, true)
        XCTAssertTrue(controller.browserFullWindow)
        XCTAssertTrue(controller.mainItem.isCollapsed)
        XCTAssertEqual(controller.browser.view.bounds.width, 1200, accuracy: 1)
        XCTAssertEqual(controller.browserStore.width, 420, "显式全屏不写回分栏宽度")
        // 不依赖 resize：点击后按钮立刻变成「恢复分栏」
        XCTAssertEqual(controller.browser.controls.fullscreen.toolTip, "恢复分栏")
        XCTAssertTrue(controller.browser.controls.fullscreen.isEnabled)

        controller.toggleBrowserFullWindow()
        controller.view.layoutSubtreeIfNeeded()
        XCTAssertNil(controller.browserFullWindowOverride)
        XCTAssertFalse(controller.browserFullWindow)
        XCTAssertEqual(controller.browser.view.bounds.width, 420, accuracy: 1)
        XCTAssertEqual(controller.browser.controls.fullscreen.toolTip, "全屏浏览", "退出后立刻回到全屏图标")
    }

    /// 窄窗下已强制铺满，按钮禁用且点击不改变状态。
    func testToggleIgnoredWhenTooNarrow() {
        let controller = MacWebController(model: AppModel())
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.view.frame = NSRect(x: 0, y: 0, width: 600, height: 600)
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        controller.view.layoutSubtreeIfNeeded()
        XCTAssertTrue(controller.browserFullWindow)
        XCTAssertFalse(controller.browser.controls.fullscreen.isEnabled)

        controller.toggleBrowserFullWindow()
        XCTAssertNil(controller.browserFullWindowOverride, "窄窗点击不写 override")
        XCTAssertTrue(controller.browserFullWindow)
        XCTAssertTrue(controller.browser.controls.fullscreen.toolTip?.contains("已铺满") == true)
    }

    /// 关闭浏览器清掉显式标记，下次打开回到宽度规则。
    func testClosingClearsOverride() {
        let controller = MacWebController(model: AppModel())
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.view.frame = NSRect(x: 0, y: 0, width: 1200, height: 600)
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        controller.toggleBrowserFullWindow()
        XCTAssertTrue(controller.browserFullWindow)
        controller.setBrowserVisible(false)
        XCTAssertNil(controller.browserFullWindowOverride)
        XCTAssertFalse(controller.browserVisible)
        XCTAssertFalse(controller.mainItem.isCollapsed)
    }

    // MARK: - 展开/收起过渡（#G 动效不同步）

    private var savedWidth: CGFloat?
    private var savedReduceMotion: Bool?

    override func setUp() {
        super.setUp()
        #if DEBUG
        // 固定为「不减弱动态」，动画用例才能走真实过渡；需要同步语义的用例显式置 true 并在结束后还原。
        savedReduceMotion = MacWebController.reduceMotionOverride
        MacWebController.reduceMotionOverride = false
        #endif
    }

    override func tearDown() {
        #if DEBUG
        MacWebController.reduceMotionOverride = savedReduceMotion
        #endif
        savedReduceMotion = nil
        super.tearDown()
    }

    /// 把 controller.view 挂进独立窗口，让 `view.window != nil` 走真实动画分支。
    /// 返回窗口，调用方负责在断言后关掉。
    private func attachWindow(width: CGFloat, height: CGFloat = 600) -> (MacWebController, NSWindow) {
        let controller = MacWebController(model: AppModel())
        savedWidth = controller.browserStore.width
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentViewController = controller
        window.layoutIfNeeded()
        controller.view.frame = NSRect(x: 0, y: 0, width: width, height: height)
        controller.view.layoutSubtreeIfNeeded()
        return (controller, window)
    }

    private func closeWindow(_ window: NSWindow, _ controller: MacWebController) {
        window.contentViewController = nil
        window.close()
        window.orderOut(nil)
        if let savedWidth { controller.browserStore.width = savedWidth }
        savedWidth = nil
    }

    /// 等过渡真正结束（真实 completion + runloop），不手工调用收尾。
    private func waitForTransition(_ controller: MacWebController, timeout: TimeInterval = 3) {
        let done = expectation(description: "transition finished")
        let deadline = Date().addingTimeInterval(timeout)
        DispatchQueue.main.async { [weak self] in
            self?.pollTransition(controller, deadline: deadline, done: done)
        }
        _ = self
        wait(for: [done], timeout: timeout + 1)
    }

    private func pollTransition(_ controller: MacWebController, deadline: Date, done: XCTestExpectation) {
        if !controller.restoringBrowserWidth || Date() > deadline {
            done.fulfill()
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self] in
            self?.pollTransition(controller, deadline: deadline, done: done)
        }
    }

    /// 时长策略：跟随系统减弱动态效果，减弱时为 0（同步到位）。
    func testTransitionDurationFollowsReduceMotion() {
        XCTAssertEqual(MacWebController.transitionDuration(reduceMotion: true), 0)
        XCTAssertEqual(MacWebController.transitionDuration(reduceMotion: false), 0.2, accuracy: 0.001)
    }

    /// 窗口 resize / 布局路径默认无动画：不传 animated 时立刻到终态。
    func testDefaultLayoutPathStaysSynchronous() {
        let (controller, window) = attachWindow(width: 1200)
        defer { closeWindow(window, controller) }
        controller.browserStore.width = 420
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.updateBrowserPresentation()
        XCTAssertFalse(controller.browserVisible)
        XCTAssertTrue(controller.browserItem.isCollapsed)

        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        XCTAssertFalse(controller.browserItem.isCollapsed, "无动画路径当帧就展开")
        XCTAssertEqual(controller.browserStore.width, 420)
    }

    /// 显式 animated + 有窗口：走真实动画分支，等 completion 后到终态，宽度不被中间值写回。
    func testAnimatedOpenRunsThroughRealCompletion() {
        let (controller, window) = attachWindow(width: 1200)
        defer { closeWindow(window, controller) }
        controller.browserStore.width = 420
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        XCTAssertTrue(controller.restoringBrowserWidth, "有窗口时应走动画分支并立起守卫")
        waitForTransition(controller)
        XCTAssertFalse(controller.restoringBrowserWidth, "completion 后放开守卫")
        XCTAssertFalse(controller.browserItem.isCollapsed)
        XCTAssertFalse(controller.mainItem.isCollapsed)
        XCTAssertEqual(controller.browserStore.width, 420, "动画不写回分栏宽度")
        XCTAssertEqual(controller.browser.view.bounds.width, 420, accuracy: 1)
        XCTAssertEqual(controller.browserItem.minimumThickness, 300, "被钉厚度收尾还原原值")
    }

    /// 全屏→分栏：只钉已折叠的主区，浏览器不被动画前限宽，收尾后回到保存宽度。
    func testFullWindowToSplitPinsCollapsedMainOnly() {
        let (controller, window) = attachWindow(width: 1200)
        defer { closeWindow(window, controller) }
        controller.browserStore.width = 420
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        waitForTransition(controller)
        controller.toggleBrowserFullWindow()
        waitForTransition(controller)
        XCTAssertTrue(controller.mainItem.isCollapsed)

        let browserMaxBefore = controller.browserItem.maximumThickness
        controller.toggleBrowserFullWindow()
        XCTAssertTrue(controller.restoringBrowserWidth, "全屏→分栏应走动画分支")
        XCTAssertEqual(controller.browserItem.maximumThickness, browserMaxBefore, "可见浏览器侧不被限宽")
        waitForTransition(controller)
        XCTAssertFalse(controller.mainItem.isCollapsed)
        XCTAssertEqual(controller.mainItem.minimumThickness, 340, "主区厚度收尾还原原值")
        XCTAssertEqual(controller.browserStore.width, 420)
        XCTAssertEqual(controller.browser.view.bounds.width, 420, accuracy: 1)
    }

    /// 减弱动态效果：显式 animated 也同步到位，不立守卫。
    func testAnimatedRequestRespectsReduceMotion() {
        #if DEBUG
        let original = MacWebController.reduceMotionOverride
        MacWebController.reduceMotionOverride = true
        defer { MacWebController.reduceMotionOverride = original }
        #endif
        let (controller, window) = attachWindow(width: 1200)
        defer { closeWindow(window, controller) }
        controller.browserStore.width = 420
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        XCTAssertFalse(controller.browserItem.isCollapsed)
        XCTAssertFalse(controller.restoringBrowserWidth, "减弱动态效果时不应立起过渡守卫")
        XCTAssertEqual(controller.browserStore.width, 420)
    }

    /// 快速开关：动画期再来的请求不硬改状态，最终按最新意图收敛，宽度仍是保存值。
    func testRapidToggleKeepsLastIntentAndWidth() {
        let (controller, window) = attachWindow(width: 1200)
        defer { closeWindow(window, controller) }
        controller.browserStore.width = 420
        controller.base = URL(string: "http://127.0.0.1:8792")!
        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        XCTAssertTrue(controller.restoringBrowserWidth, "首个展开应走动画分支")
        controller.setBrowserVisible(false)
        XCTAssertTrue(controller.browserItem.isCollapsed == false, "过渡中不改旧状态")
        waitForTransition(controller)
        XCTAssertFalse(controller.restoringBrowserWidth)
        XCTAssertTrue(controller.browserItem.isCollapsed, "按最新意图收起")
        XCTAssertEqual(controller.browserStore.width, 420)

        controller.setBrowserVisible(true, at: URL(string: "http://127.0.0.1:8792/s/test")!)
        waitForTransition(controller)
        XCTAssertFalse(controller.browserItem.isCollapsed)
        XCTAssertEqual(controller.browserStore.width, 420)
        XCTAssertEqual(controller.browser.view.bounds.width, 420, accuracy: 1)
    }

    func testLayoutPolicy() {
        XCTAssertEqual(BrowserLayout.usesFullWindow(override: nil, contentWidth: 1200), false)
        XCTAssertEqual(BrowserLayout.usesFullWindow(override: nil, contentWidth: 800), false)
        XCTAssertEqual(BrowserLayout.usesFullWindow(override: true, contentWidth: 1200), true)
        XCTAssertEqual(BrowserLayout.usesFullWindow(override: false, contentWidth: 800), false)
        XCTAssertFalse(BrowserLayout.allowsFullWindowToggle(contentWidth: 640.9))
        XCTAssertTrue(BrowserLayout.allowsFullWindowToggle(contentWidth: 900))
    }
}
#endif
