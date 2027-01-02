import UIKit
import WebKit

extension WebViewController {
    func setupBrowser() {
        addChild(browser)
        view.addSubview(browser.view)
        browser.didMove(toParent: self)
        browser.view.isHidden = true
        browser.onClose = { [weak self] in self?.setBrowserVisible(false) }
        browser.controls.sizeButton.addAction(UIAction { [weak self] _ in
            guard let self, browserVisible else { return }
            phoneBrowserExpanded.toggle()
            if !phoneBrowserExpanded {
                if phoneChatFloating { webView.endEditing(true) }
                phoneChatFloating = false
            }
            rememberPhonePresentation()
            if UIAccessibility.isReduceMotionEnabled { layoutBrowser() }
            else { UIView.animate(withDuration: 0.22, animations: { self.layoutBrowser() }) }
        }, for: .touchUpInside)
        setupBrowserDock()
        divider.backgroundColor = .separator
        divider.isHidden = true
        divider.accessibilityLabel = "调整浏览器宽度"
        divider.addGestureRecognizer(UIPanGestureRecognizer(target: self, action: #selector(resizeBrowser(_:))))
        view.addSubview(divider)
    }

    func layoutBrowser() {
        let bounds = view.bounds
        let phone = traitCollection.userInterfaceIdiom == .phone
        let appearance: UIUserInterfaceStyle = phone ? .dark : .unspecified
        if browser.overrideUserInterfaceStyle != appearance { browser.overrideUserInterfaceStyle = appearance }
        browser.controls.showSizeButton(onPhone: phone, expanded: phoneBrowserExpanded)
        let docked = phone && browserDocked && browserVisible
        let canFloat = phone && browserVisible && phoneBrowserExpanded
        let floating = canFloat && phoneChatFloating
        browserDockButton.isHidden = !docked && !canFloat
        let title = canFloat ? (floating ? "收起会话" : "会话") : "浏览器"
        if browserDockButton.configuration?.title != title {
            browserDockButton.configuration?.title = title
            browserDockButton.configuration?.image = UIImage(systemName: canFloat ? "bubble.left" : "chevron.up")
            browserDockButton.accessibilityLabel = canFloat ? title : "恢复浏览器弹窗"
        }
        // 同一个会话视图在网页上方浮出，返回分栏时放回浏览器背后。
        if let chatIndex = view.subviews.firstIndex(of: webView),
           let browserIndex = view.subviews.firstIndex(of: browser.view),
           (chatIndex > browserIndex) != floating {
            if floating { view.insertSubview(webView, aboveSubview: browser.view) }
            else { view.insertSubview(webView, belowSubview: browser.view) }
        }
        webView.layer.cornerRadius = floating ? 14 : 0
        webView.layer.borderWidth = floating ? 1 : 0
        webView.layer.borderColor = UIColor.separator.cgColor
        webView.layer.masksToBounds = floating
        browser.view.isHidden = !browserVisible || docked
        let sheet = phone && !phoneBrowserExpanded
        conversationTap.isEnabled = browserVisible && sheet && !docked
        browser.view.layer.cornerRadius = sheet ? 16 : 0
        browser.view.layer.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]
        browser.view.clipsToBounds = sheet
        let fullWindow = phone ? phoneBrowserExpanded :
            BrowserLayout.usesFullWindow(isCompact: traitCollection.horizontalSizeClass == .compact)
        webView.isHidden = browserVisible && fullWindow && !floating
        divider.isHidden = !browserVisible || fullWindow || sheet
        if docked {
            let keyboardTop = view.keyboardLayoutGuide.layoutFrame.minY
            let bottom = keyboardTop > 0 ? min(bounds.maxY, keyboardTop) : bounds.maxY - view.safeAreaInsets.bottom
            let barHeight = browserDockButton.intrinsicContentSize.height + 8
            webView.frame = CGRect(x: bounds.minX, y: bounds.minY, width: bounds.width,
                                   height: max(0, bottom - bounds.minY - barHeight))
            return
        }
        guard browserVisible else { webView.frame = bounds; return }
        if phone {
            webView.frame = bounds
            if sheet {
                // 会话留在上层可见区域；键盘弹出时工具栏跟到键盘上方。
                let keyboardTop = view.keyboardLayoutGuide.layoutFrame.minY
                let bottom = keyboardTop > 0 && keyboardTop < bounds.maxY - view.safeAreaInsets.bottom - 1
                    ? keyboardTop : bounds.maxY
                let available = max(0, bottom - bounds.minY)
                let height = available * 0.85
                browser.view.frame = CGRect(x: bounds.minX, y: bottom - height, width: bounds.width, height: height)
            } else {
                browser.view.frame = bounds
                if floating {
                    let safe = bounds.inset(by: view.safeAreaInsets)
                    let keyboard = view.keyboardLayoutGuide.layoutFrame
                    let bottom = keyboard.isEmpty ? safe.maxY : min(safe.maxY, keyboard.minY)
                    let edge = max(safe.minY, bottom - browserDockButton.intrinsicContentSize.height - 12)
                    let height = min(safe.height * 0.52, edge - safe.minY)
                    webView.frame = CGRect(x: safe.minX + 8, y: edge - height,
                                           width: max(0, safe.width - 16), height: height)
                }
            }
            return
        }
        if fullWindow { browser.view.frame = bounds; return }
        let mainMin = min(340, bounds.width * 0.4)
        let browserMin = min(300, bounds.width * 0.45)
        let width = min(max(CGFloat(browserStore.width), browserMin), max(browserMin, bounds.width - mainMin - 8))
        let left = max(0, bounds.width - width - 8)
        webView.frame = CGRect(x: 0, y: 0, width: left, height: bounds.height)
        divider.frame = CGRect(x: left, y: 0, width: 8, height: bounds.height)
        browser.view.frame = CGRect(x: left + 8, y: 0, width: width, height: bounds.height)
    }

    @objc func resizeBrowser(_ gesture: UIPanGestureRecognizer) {
        guard !BrowserLayout.usesFullWindow(isCompact: traitCollection.horizontalSizeClass == .compact) else { return }
        guard gesture.state == .changed || gesture.state == .ended else { return }
        let desired = view.bounds.width - gesture.location(in: view).x - 4
        let maximum = view.bounds.width - min(340, view.bounds.width * 0.4) - 8
        browserStore.width = Double(min(max(min(300, view.bounds.width * 0.45), desired), maximum))
        layoutBrowser()
    }

    func setBrowserVisible(_ visible: Bool) {
        if !visible, let pane = browser.pane { expandedPhonePanes.removeValue(forKey: pane) }
        if let pane = BrowserURL.pane(webView.url) {
            if visible { browserPanes.insert(pane) } else { browserPanes.remove(pane) }
        }
        showBrowser(visible)
    }

    /// 主页面换了会话或页面：只在打开过浏览器的会话里显示。
    func followBrowserPane() {
        let pane = webView.url.flatMap { trustedMirror($0) ? BrowserURL.pane($0) : nil }
        let visible = pane.map { browserPanes.contains($0) } ?? false
        if visible { syncBrowserPane() }
        if visible != browserVisible { showBrowser(visible) }
    }

    private func showBrowser(_ visible: Bool) {
        let opening = visible && !browserVisible
        if opening { browser.reloadBookmarkBar() }
        browserDocked = false
        if !visible {
            phoneBrowserExpanded = false
            phoneChatFloating = false
        }
        browserVisible = visible
        if !visible { browser.view.endEditing(true) }
        browser.view.isHidden = !visible
        layoutBrowser()
        if opening, traitCollection.userInterfaceIdiom == .phone, view.window != nil,
           !UIAccessibility.isReduceMotionEnabled {
            let slide = CABasicAnimation(keyPath: "position.y")
            slide.isAdditive = true
            slide.fromValue = browser.view.bounds.height
            slide.toValue = 0
            slide.duration = 0.24
            slide.timingFunction = CAMediaTimingFunction(name: .easeOut)
            browser.view.layer.add(slide, forKey: "openSheet")
        }
    }

    func syncBrowserPane() {
        let pane = webView.url.flatMap { trustedMirror($0) ? BrowserURL.pane($0) : nil }
        if pane != browser.pane || !browserVisible {
            browserDocked = false
            let remembered = pane.flatMap { expandedPhonePanes[$0] }
            phoneBrowserExpanded = remembered != nil
            phoneChatFloating = remembered == true
        }
        browser.switchPane(pane)
        if browserVisible { layoutBrowser() }
    }

    private func rememberPhonePresentation() {
        guard let pane = browser.pane else { return }
        expandedPhonePanes[pane] = phoneBrowserExpanded ? phoneChatFloating : nil
    }

    @objc func toggleBrowser() {
        guard BrowserURL.pane(webView.url) != nil else { return }
        syncBrowserPane()
        setBrowserVisible(!browserVisible || browserDocked)
    }

    func openInBrowser(_ url: URL) {
        guard BrowserURL.webURL(url.absoluteString) != nil else { return }
        syncBrowserPane()
        setBrowserVisible(true)
        browser.open(url)
    }

    func trustedMirror(_ url: URL) -> Bool {
        let servers = model.settings.candidateURLs + [base].compactMap { $0 }
        return servers.contains {
            $0.scheme?.lowercased() == url.scheme?.lowercased() && LinkPolicy.sameOrigin($0, url)
        }
    }

    func handleBrowser(_ body: [String: Any], frame: WKFrameInfo) {
        guard frame.isMainFrame, let source = frame.request.url, trustedMirror(source),
              let current = webView.url, trustedMirror(current),
              let pane = BrowserURL.pane(current), body["pane"] as? String == pane else { return }
        switch body["op"] as? String {
        case "toggle": toggleBrowser()
        case "open":
            guard let text = body["url"] as? String, let url = BrowserURL.webURL(text) else { return }
            openInBrowser(url)
        default: break
        }
    }
}

extension WebViewController: UIGestureRecognizerDelegate {
    private func setupBrowserDock() {
        conversationTap.cancelsTouchesInView = false
        conversationTap.delaysTouchesEnded = false
        conversationTap.delegate = self
        webView.addGestureRecognizer(conversationTap)
        var configuration = UIButton.Configuration.filled()
        configuration.title = "浏览器"
        configuration.image = UIImage(systemName: "chevron.up")
        configuration.imagePadding = 4
        configuration.cornerStyle = .capsule
        browserDockButton.configuration = configuration
        browserDockButton.accessibilityLabel = "恢复浏览器弹窗"
        browserDockButton.isHidden = true
        browserDockButton.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(browserDockButton)
        NSLayoutConstraint.activate([
            browserDockButton.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor, constant: -8),
            browserDockButton.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor, constant: -4)
        ])
        browserDockButton.addAction(UIAction { [weak self] _ in
            guard let self else { return }
            if browserDocked { setBrowserVisible(true); return }
            guard browserVisible, phoneBrowserExpanded else { return }
            if phoneChatFloating { webView.endEditing(true) }
            phoneChatFloating.toggle()
            rememberPhonePresentation()
            layoutBrowser()
        }, for: .touchUpInside)
    }

    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
        guard gestureRecognizer === conversationTap else { return true }
        tapPaneWebView = browser.webView
        return !browser.view.frame.contains(touch.location(in: view))
    }

    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer,
                           shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
        gestureRecognizer === conversationTap
    }

    @objc func dockBrowser() {
        guard browserVisible, !phoneBrowserExpanded, traitCollection.userInterfaceIdiom == .phone,
              tapPaneWebView === browser.webView else { return }
        tapPaneWebView = nil
        browser.view.endEditing(true)
        browserDocked = true
        layoutBrowser()
    }
}
