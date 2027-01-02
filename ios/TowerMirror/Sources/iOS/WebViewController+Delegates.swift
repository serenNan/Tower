import UIKit
import WebKit

extension WebViewController: WKNavigationDelegate, WKUIDelegate {
    @available(macOS 12.0, iOS 15.0, *)
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        guard type == .microphone, let page = webView.url, trustedMirror(page),
              LinkPolicy.captureMatches(page, scheme: origin.protocol, host: origin.host, port: origin.port)
        else { return decisionHandler(.prompt) }
        decisionHandler(.grant)
    }

    /// 受信会话正文中的网页链接支持长按外开或复制。
    func webView(_ webView: WKWebView, contextMenuConfigurationFor elementInfo: WKContextMenuElementInfo) async -> UIContextMenuConfiguration? {
        let servers = model.settings.candidateURLs + [base].compactMap { $0 }
        guard let url = LinkMenu.externalURL(link: elementInfo.linkURL, current: webView.url, servers: servers)
        else { return nil }
        return UIContextMenuConfiguration(identifier: nil, previewProvider: nil) { _ in
            let open = UIAction(title: LinkMenu.externalTitle) { _ in UIApplication.shared.open(url) }
            let copy = UIAction(title: "复制链接", image: UIImage(systemName: "doc.on.doc")) { _ in
                UIPasteboard.general.string = url.absoluteString
            }
            return UIMenu(children: [open, copy])
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        // 附件点击可能是 iframe 内的导航：子帧被 `Content-Disposition: attachment` 静默丢弃，必须在这里先接。
        if url.path.hasPrefix("/session-file/") {
            decisionHandler(.cancel)
            let source = action.sourceFrame.request.url
            guard action.navigationType == .linkActivated,
                  SessionFilePresenter.allowsAttachment(url, main: action.sourceFrame.isMainFrame, source: source,
                                                       current: webView.url,
                                                       servers: model.settings.candidateURLs + [base].compactMap { $0 })
            else { return }
            Task { await sessionFiles.open(url, token: model.settings.tunnelToken) }
            return
        }
        guard action.targetFrame?.isMainFrame ?? true else { return decisionHandler(.allow) }
        switch LinkPolicy.classify(url, servers: model.settings.candidateURLs + [base].compactMap { $0 }) {
        case .inApp: decisionHandler(.allow)
        case .safari: decisionHandler(.cancel); openInBrowser(url)
        case .system: decisionHandler(.cancel); UIApplication.shared.open(url)
        }
    }

    func webView(_ webView: WKWebView, createWebViewWith cfg: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard let url = action.request.url else { return nil }
        switch LinkPolicy.classify(url, servers: model.settings.candidateURLs + [base].compactMap { $0 }) {
        case .inApp: webView.load(action.request)
        case .safari: openInBrowser(url)
        case .system: UIApplication.shared.open(url)
        }
        return nil
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        spinner.stopAnimating()
        refresh.endRefreshing()
        model.pageLoaded = true
        Extras.current.page(.loaded, on: self)
        pushAppInfo()
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { failed(error) }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        failed(error)
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) { voice.pageChanged() }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { voice.pageLost(); webView.reload() }

    private func failed(_ error: Error) {
        refresh.endRefreshing()
        let e = error as NSError
        // 被取消（点了别的链接）或帧加载被打断都不算断线
        if e.domain == NSURLErrorDomain && e.code == NSURLErrorCancelled { return }
        if e.domain == "WebKitErrorDomain" && e.code == 102 { return }
        spinner.stopAnimating()
        model.connectionLost()
    }
}
