import AppKit
import WebKit

extension MacWebController {
    /// 网页设置「App」分类推来的只读查询：只认镜像主页面，只放行 query。
    /// 回填地址、连接状态、版本、缓存大小；缓存统计放到后台算，算完再补推一次。
    func handleAppInfo(_ body: [String: Any], frame: WKFrameInfo) {
        guard AppInfoMessage.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                                    current: webView.url, servers: servers),
              AppInfoMessage.parse(body) != nil else { return }
        pushAppInfo()
    }

    /// 先推「统计中…」不让面板空白，后台算完再用真实值补推一次。
    /// 统计失败（nil）直接回「统计失败」，不无限重算。
    func pushAppInfo() {
        let state = appInfoState(cacheBytes: nil)
        push(state)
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
