import UIKit
import WebKit

extension WebViewController {
    /// 网页设置「App」分类推来的只读查询（iOS 侧同样只认镜像主页面、只放行 query）。
    func handleAppInfo(_ body: [String: Any], frame: WKFrameInfo) {
        let servers = model.settings.candidateURLs + [base].compactMap { $0 }
        guard AppInfoMessage.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                                    current: webView.url, servers: servers),
              AppInfoMessage.parse(body) != nil else { return }
        pushAppInfo()
    }

    /// 先推「统计中…」，后台算完再补推一次，失败停在「统计失败」。
    func pushAppInfo() {
        push(appInfoState(cacheBytes: nil))
        Task { @MainActor [weak self] in
            guard let self else { return }
            let size = await Task.detached(priority: .utility) { AppInfoPayload.cacheBytes() }.value
            self.push(self.appInfoState(cacheBytes: size ?? -1))
        }
    }

    private func appInfoState(cacheBytes: Int64?) -> [String: String] {
        AppInfoPayload.state(server: model.serverURL?.absoluteString,
                             connecting: model.state == .connecting,
                             online: model.state == .online,
                             version: AppInfoPayload.appVersion(),
                             cacheBytes: cacheBytes)
    }

    private func push(_ state: [String: String]) {
        guard webView.url != nil, !webView.isLoading,
              let json = Self.jsObject(state) else { return }
        webView.evaluateJavaScript("window.tnApp&&window.tnApp({supported:true,state:\(json)})",
                                   completionHandler: nil)
    }

    /// 只用于拼一段安全的 JS 对象字面量：字符串走 JSON 编码，绝不手拼。
    static func jsObject(_ dict: [String: String]) -> String? {
        guard let data = try? JSONSerialization.data(withJSONObject: dict, options: [.sortedKeys]) else { return nil }
        return String(data: data, encoding: .utf8)
    }
}
