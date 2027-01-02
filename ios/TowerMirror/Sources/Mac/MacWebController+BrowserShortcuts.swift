import AppKit
import WebKit

/// 浏览页三类导航动作，供菜单与快捷键共用。
enum BrowserNavigationAction { case reload, back, forward }

extension MacWebController {
    var browserHasKeyboardFocus: Bool {
        guard browserVisible, let responder = view.window?.firstResponder else { return false }
        return browserOwnsResponder(responder)
    }

    func browserOwnsResponder(_ responder: NSResponder?) -> Bool {
        guard let responder else { return false }
        if let node = responder as? NSView, node.isDescendant(of: browser.view) { return true }
        if browser.controls.address.currentEditor() === responder || browserFindBar.field.currentEditor() === responder {
            return true
        }
        if let editor = responder as? NSTextView, editor.isFieldEditor,
           let owner = editor.delegate as? NSView { return owner.isDescendant(of: browser.view) }
        return false
    }

    func handleBrowserKeyEvent(_ event: NSEvent) -> Bool {
        guard event.window === view.window else { return false }
        if event.keyCode == 53 {
            if browserHasKeyboardFocus, browser.controls.dismissSuggestions() { return true }
            if browserHasKeyboardFocus, !browserFindBar.isHidden {
                browserFindBar.onClose?()
                return true
            }
            #if TOWER_CHROMIUM
            // 网页正全屏、只铺满这一栏（会话 AI 点的）：这一下是退网页全屏的，别先把浏览器收了。
            if browserHasKeyboardFocus, (browser.page as? ChromiumPage)?.view.isFullscreen == true { return false }
            #endif
            if exitFullWindowBrowser() { return true }
        }
        guard browserHasKeyboardFocus, !model.recordingShortcut else { return false }
        if !model.shortcutKeys.isEmpty {
            guard let action = configuredBrowserAction(event) else { return false }
            performBrowserShortcut(action)
            return true
        }
        var flags: BrowserShortcutModifiers = []
        for (native, mapped) in [(NSEvent.ModifierFlags.command, BrowserShortcutModifiers.command),
                                  (.control, .control), (.shift, .shift), (.option, .option)] {
            if event.modifierFlags.contains(native) { flags.insert(mapped) }
        }
        guard let action = BrowserShortcut.action(key: event.charactersIgnoringModifiers ?? "",
                                                 keyCode: event.keyCode, modifiers: flags) else { return false }
        performBrowserShortcut(action)
        return true
    }

    private func configuredBrowserAction(_ event: NSEvent) -> BrowserShortcutAction? {
        let flags = event.modifierFlags
        var combo = ""
        if flags.contains(.control) { combo += "C" }
        if flags.contains(.option) { combo += "A" }
        if flags.contains(.command) { combo += "M" }
        if flags.contains(.shift) { combo += "S" }
        guard !combo.isEmpty else { return nil }
        let special: [UInt16: String] = [48: "Tab", 36: "Enter", 123: "ArrowLeft", 124: "ArrowRight",
                                        125: "ArrowDown", 126: "ArrowUp"]
        combo += "+" + (special[event.keyCode] ?? event.characters(byApplyingModifiers: [])?.lowercased()
                        ?? event.charactersIgnoringModifiers?.lowercased() ?? "")
        guard let id = model.shortcutKeys.first(where: { $0.value.contains(combo) })?.key else { return nil }
        if id.hasPrefix("tab"), let index = Int(id.dropFirst(3)), (1...9).contains(index) {
            return index == 9 ? .lastTab : .selectTab(index - 1)
        }
        let actions: [String: BrowserShortcutAction] = ["newTab": .newTab, "closeTab": .closeTab,
            "nextTab": .nextTab, "previousTab": .previousTab, "address": .focusAddress, "webFind": .find,
            "details": .details, "webUp": .zoomIn, "webDown": .zoomOut, "webReset": .resetZoom,
            "reload": .reload, "back": .back, "fwd": .forward]
        return actions[id]
    }

    func performBrowserShortcut(_ action: BrowserShortcutAction) {
        switch action {
        case .newTab: browser.newTab(); focusBrowserAddress()
        case .closeTab: browser.closeCurrentTab(); focusActiveBrowserTab()
        case .selectTab(let index): browser.selectTab(index: index); focusActiveBrowserTab()
        case .lastTab:
            if let id = browser.tabs.last?.id { browser.selectTab(id); focusActiveBrowserTab() }
        case .nextTab: browser.cycleTab(1); focusActiveBrowserTab()
        case .previousTab: browser.cycleTab(-1); focusActiveBrowserTab()
        case .reload: browser.navigateKernelNeutral { $0.reload() }
        case .back: browser.navigateKernelNeutral { $0.goBack() }
        case .forward: browser.navigateKernelNeutral { $0.goForward() }
        case .focusAddress: focusBrowserAddress()
        case .find: showBrowserFind()
        case .zoomIn: zoomBrowser(by: 0.1)
        case .zoomOut: zoomBrowser(by: -0.1)
        case .resetZoom: browser.page.pageZoom = 1; browser.persistCurrentTab()
        case .details: browser.controls.toggleDetails()
        }
    }

    func focusBrowserAddress() {
        view.window?.makeFirstResponder(browser.controls.address)
        browser.controls.address.selectText(nil)
    }

    func focusActiveBrowserTab() {
        if browser.tabs.first(where: { $0.id == browser.currentTabID })?.url == nil { focusBrowserAddress() }
        else { view.window?.makeFirstResponder(browser.page.pageView) }
    }

    func restoreBrowserFocusAfterLayout() {
        guard browserFullWindow, !browserHasKeyboardFocus, let window = view.window else { return }
        // 折叠 split item 时 AppKit 可能在布局收尾重置 firstResponder，等本次布局完成再恢复。
        DispatchQueue.main.async { [weak self, weak window] in
            guard let self, let window, self.view.window === window,
                  self.browserFullWindow, !self.browserHasKeyboardFocus else { return }
            self.focusActiveBrowserTab()
        }
    }

    private func zoomBrowser(by delta: Double) {
        browser.page.pageZoom = min(5, max(0.25, browser.page.pageZoom + delta))
        browser.persistCurrentTab()
    }

    /// 内核无关的浏览页导航（刷新/返回/前进）：Chromium 下 WKWebView 是空壳。
    func browserNavigate(_ action: BrowserNavigationAction) {
        guard browserHasKeyboardFocus else {
            switch action {
            case .reload: _ = webView.reload()
            case .back: _ = webView.goBack()
            case .forward: _ = webView.goForward()
            }
            return
        }
        browser.navigateKernelNeutral { page in
            switch action {
            case .reload: page.reload()
            case .back: page.goBack()
            case .forward: page.goForward()
            }
        }
    }
}
