import AppKit
import WebKit

extension MacWebController {
    func setupBrowser() {
        #if TOWER_CHROMIUM
        browser.agentControl.attach(browser)
        browser.agentControl.base = { [weak self] in self?.base }
        browser.agentControl.allowed = { [weak self] pane, target in
            guard let self, !self.model.locked, let current = self.webView.url,
                  self.trustedMirror(current), self.view.window != nil else { return false }
            return !self.trustedMirror(target)
        }
        browser.agentControl.reveal = { [weak self] pane, anyway in
            // 会话 AI 做到一半用户把右侧收了，就在后面接着做，不再弹开。
            if anyway { self?.browserDismissed.remove(pane) }
            guard let self, !self.browserDismissed.contains(pane), !self.model.locked, let current = self.webView.url,
                  self.trustedMirror(current), BrowserURL.pane(current) == pane else { return }
            if !self.browserVisible || self.browser.pane != pane {
                self.browserPanes.insert(pane)
                self.browser.switchPane(pane)
                self.showBrowser(true, automatic: true)
            }
        }
        browser.agentControl.locked = { [weak self] in self?.model.locked != false }
        browser.agentControl.resolve = { [weak self] pane in
            guard let self, let current = self.webView.url, let base = URL(string: "/", relativeTo: current)?.absoluteURL,
                  self.trustedMirror(base), !self.model.locked else { return nil }
            var request = MacMenuBarStore.request(base: base, path: "sessions/directory", token: self.model.settings.tunnelToken)
            request.timeoutInterval = 2
            let data = try await MacMenuBarStore.liveFetch(request)
            guard let latest = self.webView.url, self.trustedMirror(latest), !self.model.locked,
                  LinkPolicy.sameOrigin(base, latest), base.scheme == latest.scheme else { return nil }
            let directory = try JSONDecoder().decode(SessionDirectory.Payload.self, from: data).view
            let rows = directory.candidates + [directory.session].compactMap { $0 }
            let matches = rows.filter { $0.pane == pane && !$0.sid.isEmpty }
            guard matches.count == 1, let sid = matches.first?.sid,
                  rows.filter({ $0.sid == sid }).count == 1 else { return nil }
            return sid
        }
        #endif
        mainContent.view = NSView()
        mainItem.minimumThickness = 340
        mainItem.canCollapse = true
        browserItem.minimumThickness = 300
        browserItem.canCollapse = true
        browserItem.isCollapsed = true
        splitController.splitView.isVertical = true
        splitController.splitView.dividerStyle = .thin
        splitController.addSplitViewItem(mainItem)
        splitController.addSplitViewItem(browserItem)
        addChild(splitController)
        let split = splitController.view
        split.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(split)
        NSLayoutConstraint.activate([
            split.topAnchor.constraint(equalTo: view.topAnchor),
            split.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            split.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            split.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ])
        browser.onClose = { [weak self] in self?.setBrowserVisible(false) }
        browser.controls.onToggleFullWindow = { [weak self] in self?.toggleBrowserFullWindow() }
        resizeObserver = NotificationCenter.default.addObserver(
            forName: NSSplitView.didResizeSubviewsNotification, object: splitController.splitView, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.updateBrowserPresentation()
                self?.rememberBrowserWidth()
            }
        }
        browserKeyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            self?.handleBrowserKeyEvent(event) == true ? nil : event
        }
    }

    private func rememberBrowserWidth() {
        guard browserVisible, !browserFullWindow, !restoringBrowserWidth, browser.view.bounds.width >= 300 else { return }
        browserStore.width = browser.view.bounds.width
    }

    func setBrowserVisible(_ visible: Bool, at url: URL? = nil) {
        if !visible {
            if let pane = browser.pane { browserPanes.remove(pane); browserDismissed.insert(pane); sessionFloat.fullPanes.remove(pane) }
            showBrowser(false)
            return
        }
        let current = url ?? webView.url
        guard let current, trustedMirror(current), let pane = BrowserURL.pane(current) else { return }
        if visible { browserPanes.insert(pane); browserDismissed.remove(pane); browser.switchPane(pane) }
        else { browserPanes.remove(pane) }
        showBrowser(visible)
    }

    /// URL 的 KVO 包括 pushState；切走隐藏，切回该会话再恢复。
    func followBrowserPane(_ url: URL?) {
        let pane = url.flatMap { trustedMirror($0) ? BrowserURL.pane($0) : nil }
        #if TOWER_CHROMIUM
        if let url, trustedMirror(url) {
            browser.agentControl.open()
            if let pane { browser.agentControl.observe(pane) }
        } else { browser.agentControl.revoke() }
        activityBridge.sync()
        #endif
        let visible = pane.map { browserPanes.contains($0) } ?? false
        if visible { browser.switchPane(pane) }
        showBrowser(visible)
    }

    private func showBrowser(_ visible: Bool, automatic: Bool = false) {
        let pane = visible ? browser.pane : nil
        guard visible != browserVisible || (visible && pane != browserPreparationPane) else { return }
        browserPreparationGeneration &+= 1
        let generation = browserPreparationGeneration
        browserPreparationPane = pane
        browserFullWindowOverride = pane.map { sessionFloat.fullPanes.contains($0) } == true ? true : nil
        let opening = visible && !browserVisible
        browserVisible = visible
        if let window = view.window {
            let minimum = BrowserLayout.macFullWidthThreshold
            // 初次展开留出拖动余量，之后仍可自行拖窄窗口。
            let openingWidth = minimum + 120
            if opening, view.bounds.width < openingWidth {
                var size = window.contentLayoutRect.size
                size.width += openingWidth - view.bounds.width
                window.setContentSize(size)
            }
            browserMinimumWidth.isActive = visible
        }
        syncBrowserPageLayout()
        if !visible { browser.revokePendingLoginIntents(); clearFullWindowOverride() }
        if !visible, browserOwnsResponder(view.window?.firstResponder) {
            view.window?.makeFirstResponder(webView)
            if browserOwnsResponder(view.window?.firstResponder) { view.window?.makeFirstResponder(nil) }
        }
        updateBrowserPresentation(animated: true)
        // 授权窗口会运行嵌套事件循环；先展开，再让首个点击完成后准备权限。
        guard visible, !automatic, let pane, let window = view.window, window.isVisible else { return }
        DispatchQueue.main.async { [weak self, weak window] in
            guard let self else { return }
            let isCurrent = { [weak self, weak window] in
                guard let self, let window else { return false }
                return window.isVisible && self.view.window === window && self.browserVisible
                    && self.browserPreparationGeneration == generation && self.browser.pane == pane
            }
            guard isCurrent() else { return }
            if let prepare = self.prepareBrowserForOpen { prepare(self.base) }
            else { self.browser.didOpenBrowser(base: self.base, isCurrent: isCurrent) }
        }
    }

    func syncBrowserPageLayout() {
        guard let url = webView.url, trustedMirror(url) else { return }
        webView.evaluateJavaScript("""
            document.documentElement.classList.toggle('mac-browser-open', \(browserVisible));
            document.documentElement.classList.toggle('mac-session-float', \(sessionFloat.isPresentingChat));
            """)
    }

    func toggleBrowser() { setBrowserVisible(!browserVisible) }

    func openInBrowser(_ url: URL) {
        guard BrowserURL.webURL(url.absoluteString) != nil,
              let current = webView.url, trustedMirror(current) else { return }
        // 非会话页（如 /issues）没有内置浏览器，交系统浏览器打开。
        guard BrowserURL.pane(current) != nil else { NSWorkspace.shared.open(url); return }
        setBrowserVisible(true)
        browser.open(url)
    }

    func trustedMirror(_ url: URL) -> Bool {
        guard ["http", "https"].contains(url.scheme?.lowercased() ?? "") else { return false }
        return servers.contains { $0.scheme?.lowercased() == url.scheme?.lowercased() && LinkPolicy.sameOrigin($0, url) }
    }

    func handlePanesMessage(_ body: [String: Any]) {
        guard let ids = body["panes"] as? [String], ids.count <= 2000 else { return }
        browser.prunePanes(keeping: Set(ids))
    }

    func handleBrowser(_ body: [String: Any], frame: WKFrameInfo) {
        guard CopyMessage.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                                 current: webView.url, servers: servers) else { return }
        // 活会话列表：不属于某个会话，整体校验类型后交给面板清理已消失会话的分组。
        if body["op"] as? String == "panes" { handlePanesMessage(body); return }
        guard let pane = BrowserURL.pane(webView.url), body["pane"] as? String == pane else { return }
        switch body["op"] as? String {
        case "toggle": toggleBrowser()
        case "open":
            if let text = body["url"] as? String, let url = BrowserURL.webURL(text) { openInBrowser(url) }
        default: break
        }
    }
}
