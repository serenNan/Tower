import WebKit

extension MacWebController {
    /// 主 frame、同源和 200 KiB 限制沿用共享校验，回执只送回发起 frame。
    func handleCopy(_ body: [String: Any], frame: WKFrameInfo) {
        guard CopyMessage.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                                 current: webView.url, servers: servers),
              let id = body["id"] as? String, !id.isEmpty, id.utf8.count <= 64 else { return }
        let message = CopyMessage.parse(body)
        let copied: Bool
        if let message {
            pasteboard.clearContents()
            copied = pasteboard.setString(message.text, forType: .string)
        } else { copied = false }
        webView.callAsyncJavaScript("window.tnCopyResult && window.tnCopyResult(id, ok)",
                                   arguments: ["id": id, "ok": copied],
                                   in: frame, in: .page, completionHandler: nil)
    }
}
