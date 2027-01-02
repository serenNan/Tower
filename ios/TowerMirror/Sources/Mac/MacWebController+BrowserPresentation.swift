import AppKit
import QuartzCore

extension MacWebController {
    /// 展开/收起的过渡时长；跟随系统「减弱动态效果」，为 0 时同步到位。
    static func transitionDuration(reduceMotion: Bool) -> TimeInterval { reduceMotion ? 0 : 0.2 }

    #if DEBUG
    /// 测试注入口：只在 Debug 构建存在，Release 无此符号、始终跟随系统。
    static var reduceMotionOverride: Bool?
    #endif

    private var reduceMotion: Bool {
        #if DEBUG
        if let override = Self.reduceMotionOverride { return override }
        #endif
        return NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
    }

    private var browserTransitionDuration: TimeInterval {
        Self.transitionDuration(reduceMotion: reduceMotion)
    }

    /// 全幅模式隐藏左侧内容，而不是把两个面板一起压窄；不写回已保存的分栏宽度。
    /// 取值顺序：显式切换（override）优先于宽度阈值。
    /// - Parameter animated: 只在用户开/关浏览器与切换全屏时为 true；窗口 resize 与布局走无动画，避免抖动。
    func updateBrowserPresentation(animated: Bool = false) {
        guard !splitController.splitViewItems.isEmpty else { return }
        // 过渡进行中不重入：动画收尾后会按当时最新的状态重算一次，最后意图不会丢。
        guard !restoringBrowserWidth else { return }
        let contentWidth = view.bounds.width
        let fullWindow = browserVisible
            && BrowserLayout.usesFullWindow(override: browserFullWindowOverride, contentWidth: contentWidth)
        let changed = fullWindow != browserFullWindow || mainItem.isCollapsed != fullWindow
            || browserItem.isCollapsed == browserVisible
        if changed {
            if animated, view.window != nil, browserTransitionDuration > 0 {
                applyBrowserPresentationAnimated(fullWindow: fullWindow)
            } else {
                applyBrowserPresentation(fullWindow: fullWindow)
            }
        }
        // 状态已定，再按最新全屏态刷按钮：否则点击后按钮仍显示旧图标直到 resize。
        syncFullscreenControl(contentWidth: contentWidth, fullWindow: fullWindow)
        let isWindowFullScreen = viewIfLoaded?.window?.styleMask.contains(.fullScreen) == true
        browser.controls.trafficLightInset = (fullWindow && !isWindowFullScreen) ? MacWindow.trafficLightLeadingInset : 0
        sessionFloat.refresh()
    }

    /// 无动画路径：resize、首帧布局、减弱动态效果时使用，一步到终态。
    private func applyBrowserPresentation(fullWindow: Bool) {
        restoringBrowserWidth = true
        defer { restoringBrowserWidth = false }
        browserFullWindow = fullWindow
        mainItem.isCollapsed = fullWindow
        browserItem.isCollapsed = !browserVisible
        splitController.view.layoutSubtreeIfNeeded()
        if browserVisible && !fullWindow { restoreBrowserSplitWidth() }
        if fullWindow && !browserHasKeyboardFocus { focusActiveBrowserTab() }
    }

    /// 有动画路径：两个 item 在同一 0.2s 时间线上推进。
    /// 只钉「当前已折叠的那一侧」的厚度，让折叠侧从 0 长到目标宽度、另一侧同帧被挤到目标：
    /// 关闭→打开钉浏览器到保存宽度；全屏→分栏钉主区到剩余宽度；两侧都没折叠则不钉。
    /// 已可见的一侧绝不在动画前限宽，也不在动画后 setPosition 跳终态。
    private func applyBrowserPresentationAnimated(fullWindow: Bool) {
        // 先立守卫，再动厚度/布局：动画期的 didResize 布局与宽度记录都被挡下。
        restoringBrowserWidth = true
        browserFullWindow = fullWindow
        view.layoutSubtreeIfNeeded()
        let split = splitController.splitView
        var pinnedItem: NSSplitViewItem?
        var pinnedThickness: CGFloat = 0
        if browserVisible, !fullWindow {
            let target = clampedBrowserWidth(splitWidth: split.bounds.width)
            if browserItem.isCollapsed {
                pinnedItem = browserItem
                pinnedThickness = target
            } else if mainItem.isCollapsed {
                pinnedItem = mainItem
                pinnedThickness = max(340, split.bounds.width - target - split.dividerThickness)
            }
        }
        let originalMinimum = pinnedItem?.minimumThickness ?? 0
        let originalMaximum = pinnedItem?.maximumThickness ?? 0
        NSAnimationContext.runAnimationGroup { context in
            context.duration = browserTransitionDuration
            context.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            // pin 放进同一个闭包、两处 animator 之前：折叠侧先拿到目标界限，再一起动，
            // 可见侧不会先被挤一下。
            if let item = pinnedItem {
                item.minimumThickness = pinnedThickness
                item.maximumThickness = pinnedThickness
            }
            mainItem.animator().isCollapsed = fullWindow
            browserItem.animator().isCollapsed = !browserVisible
        } completionHandler: { [weak self, weak pinnedItem] in
            guard let self else { return }
            // 守卫还立着时把被钉 item 的厚度约束还原原值，不硬写 300/∞。
            if let item = pinnedItem, self.restoringBrowserWidth {
                item.minimumThickness = originalMinimum
                item.maximumThickness = originalMaximum
            }
            self.finishBrowserTransition()
        }
    }

    /// 收尾：放开守卫与厚度上限，按最新状态刷焦点和按钮，再重算一次补上过渡期间被挡下的请求。
    func finishBrowserTransition() {
        restoringBrowserWidth = false
        syncFullscreenControl(contentWidth: view.bounds.width, fullWindow: browserFullWindow)
        // 期间若有开关/宽度变化，这里按最新 browserVisible / override / 宽度重算；状态已一致则不做事。
        updateBrowserPresentation(animated: true)
        if browserFullWindow && !browserHasKeyboardFocus { focusActiveBrowserTab() }
    }

    /// 全屏按钮状态：窄窗铺满时禁用并给出原因，其余按当前是否全屏切换图标。
    private func syncFullscreenControl(contentWidth: CGFloat, fullWindow: Bool) {
        let enabled = browserVisible && BrowserLayout.allowsFullWindowToggle(contentWidth: contentWidth)
        browser.controls.showFullscreen(enabled: enabled, full: fullWindow)
    }

    /// 显式切换：宽度允许分栏时在全屏与分栏之间来回，窄窗不响应（按钮本身已禁用）。
    func toggleBrowserFullWindow() {
        guard browserVisible,
              BrowserLayout.allowsFullWindowToggle(contentWidth: view.bounds.width) else { return }
        browserFullWindowOverride = browserFullWindow ? nil : true
        if let pane = browser.pane {
            if browserFullWindowOverride == true { sessionFloat.fullPanes.insert(pane) }
            else { sessionFloat.fullPanes.remove(pane) }
        }
        updateBrowserPresentation(animated: true)
    }

    /// 隐藏浏览器或按 Esc 回到分栏时清掉显式标记，让宽度阈值重新接管。
    func clearFullWindowOverride() { browserFullWindowOverride = nil }

    /// 分栏宽度夹在最小值与「至少留给主区 340」之间。
    private func clampedBrowserWidth(splitWidth: CGFloat) -> CGFloat {
        min(max(browserStore.width, 300), max(300, splitWidth - 340 - splitController.splitView.dividerThickness))
    }

    private func restoreBrowserSplitWidth() {
        let split = splitController.splitView
        let width = clampedBrowserWidth(splitWidth: split.bounds.width)
        split.setPosition(max(340, split.bounds.width - width - split.dividerThickness), ofDividerAt: 0)
    }

    @discardableResult
    func exitFullWindowBrowser() -> Bool {
        guard browserVisible, browserFullWindow else { return false }
        if BrowserLayout.allowsFullWindowToggle(contentWidth: view.bounds.width) {
            toggleBrowserFullWindow()
        } else {
            setBrowserVisible(false)
        }
        return true
    }
}
