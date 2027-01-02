import UIKit
import WebKit

extension WebViewController {
    /// 沿用浏览器桥的主 frame / 受信镜像校验，回执只送回发起的 frame。
    func handleCopy(_ body: [String: Any], frame: WKFrameInfo) {
        let servers = model.settings.candidateURLs + [base].compactMap { $0 }
        guard CopyMessage.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                                 current: webView.url, servers: servers),
              let id = body["id"] as? String, !id.isEmpty, id.utf8.count <= 64 else { return }
        let message = CopyMessage.parse(body)
        if let message { UIPasteboard.general.string = message.text }
        webView.callAsyncJavaScript("window.tnCopyResult && window.tnCopyResult(id, ok)",
                                   arguments: ["id": id, "ok": message != nil],
                                   in: frame, in: .page, completionHandler: nil)
    }
}
