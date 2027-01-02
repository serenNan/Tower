import WebKit

extension MacWebController: WKNavigationDelegate, WKUIDelegate {
    @available(macOS 12.0, iOS 15.0, *)
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        guard type == .microphone, let page = webView.url, trustedMirror(page),
              LinkPolicy.captureMatches(page, scheme: origin.protocol, host: origin.host, port: origin.port)
        else { return decisionHandler(.prompt) }
        decisionHandler(.grant)
    }

    func allowsNavigation(to url: URL, initializingDocument: Bool = false) -> Bool {
        BrowserURL.webURL(url.absoluteString) != nil
            || (initializingDocument && url.absoluteString == "about:blank")
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if isLocalAttachment(url, in: webView, frame: action.sourceFrame) { return decisionHandler(.cancel) }
        // loadHTMLString 的初始化文档仍需 about:blank；点击或新窗口不放行。
        let initializing = action.navigationType == .other && action.targetFrame?.isMainFrame == true
        guard allowsNavigation(to: url, initializingDocument: initializing) else { return decisionHandler(.cancel) }
        if url.absoluteString == "about:blank" { return decisionHandler(.allow) }
        guard action.targetFrame?.isMainFrame ?? true else { return decisionHandler(.allow) }
        if trustedMirror(url) {
            guard action.targetFrame != nil else { return decisionHandler(.allow) }
            DesktopVoiceBall.shared.turning(to: url) { decisionHandler(.allow) }
        } else { decisionHandler(.cancel); openInBrowser(url) }
    }

    private func isLocalAttachment(_ url: URL, in webView: WKWebView, frame: WKFrameInfo?) -> Bool {
        guard let frame else { return false }
        return MacSessionAttachments.allows(url, main: frame.isMainFrame, source: frame.request.url,
                                           current: webView.url, servers: servers)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard action.targetFrame == nil, let url = action.request.url,
              !isLocalAttachment(url, in: webView, frame: action.sourceFrame), allowsNavigation(to: url)
        else { return nil }
        if trustedMirror(url) { webView.load(action.request) }
        else { openInBrowser(url) }
        return nil
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        attachments.cancel()
        fileDropRecovery.invalidate()
        dropImport.invalidate()
        if !model.pageLoaded {
            spinner.isHidden = false
            spinner.startAnimation(nil)
        }
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) { DesktopVoiceBall.shared.arrived() }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        spinner.stopAnimation(nil)
        spinner.isHidden = true
        // 能力标记只注入可信主帧；旧 App 没有它，页面立即走原有回退。
        if let url = webView.url, trustedMirror(url) {
            #if TOWER_CHROMIUM
            activityBridge.sync()
            #endif
            syncBrowserPageLayout()
            syncWindowFullScreenState(viewIfLoaded?.window?.styleMask.contains(.fullScreen) == true)
            webView.evaluateJavaScript(
                MacDropImportWebScript.script(enabled: dropImport.enabled), completionHandler: nil)
            pushMenuBarState()
            pushAppInfo()
            DesktopVoiceBall.shared.refresh()
        }
        hideProgress()
        model.pageLoaded = true
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { failed(error) }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        failed(error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        attachments.cancel()
        fileDropRecovery.invalidate()
        dropImport.invalidate()
        webView.reload()
    }

    private func failed(_ error: Error) {
        let error = error as NSError
        if error.domain == NSURLErrorDomain && error.code == NSURLErrorCancelled { return }
        if error.domain == "WebKitErrorDomain" && error.code == 102 { return }
        spinner.stopAnimation(nil)
        spinner.isHidden = true
        hideProgress()
        model.connectionLost()
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let blocked = fileDropRecovery.ordinaryPanelPresent || webView.window?.attachedSheet != nil
        let hint = fileDropRecovery.pickerHint(for: webView, frame: frame)
        let ordinary = hint == nil ? fileDropRecovery.ordinaryPickerWillBegin(for: webView) : nil
        if blocked {
            completionHandler(nil)
            if let hint { fileDropRecovery.pickerFinished(hint.id, selected: false) }
            if let ordinary { fileDropRecovery.ordinaryPickerFinished(ordinary) }
            return
        }
        let panel = MacFilePicker.open(parameters, for: webView, hint: hint?.url) { [weak recovery = fileDropRecovery] urls in
            completionHandler(urls)
            if let hint { recovery?.pickerFinished(hint.id, selected: urls?.isEmpty == false) }
            if let ordinary { recovery?.ordinaryPickerFinished(ordinary) }
        }
        if let hint { fileDropRecovery.track(panel, id: hint.id) }
    }

}
