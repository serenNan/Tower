import Foundation

/// 会话附件点击的信任判定（纯函数）：只认已配置服务器上的会话页。
/// 主帧看主帧自身；子帧（`/steward` 里用 iframe 嵌的 `/s/<pane>?embed=1`）要求主帧是管家页或会话页、
/// 子帧是同源会话页，跨源或非会话子帧一律拒绝，不放宽成「任意子帧」。
enum SessionFileTrust {
    /// 会话正文页：`/s/<pane>`、`/s/<pane>/a/<id>`。
    static func isConversation(_ url: URL?) -> Bool {
        guard let url else { return false }
        if BrowserURL.pane(url) != nil { return true }
        let parts = url.pathComponents
        return parts.count == 5 && parts[1] == "s" && !parts[2].isEmpty &&
               parts[3] == "a" && !parts[4].isEmpty
    }

    /// 可以在页内嵌会话子帧的镜像页：管家页 `/steward` 及其子页。
    static func isEmbeddingPage(_ url: URL?) -> Bool {
        guard let url else { return false }
        let parts = url.pathComponents
        return parts.count >= 2 && parts[1] == "steward"
    }

    static func allows(main: Bool, source: URL?, current: URL?, servers: [URL]) -> Bool {
        guard let current, ["http", "https"].contains(current.scheme?.lowercased() ?? ""),
              servers.contains(where: {
                  $0.scheme?.lowercased() == current.scheme?.lowercased() && LinkPolicy.sameOrigin($0, current)
              }) else { return false }
        if main {
            return source.map({ $0.scheme?.lowercased() == current.scheme?.lowercased()
                    && LinkPolicy.sameOrigin($0, current) }) == true && isConversation(current)
        }
        guard isEmbeddingPage(current) || isConversation(current),
              let source, source.scheme?.lowercased() == current.scheme?.lowercased(),
              LinkPolicy.sameOrigin(source, current), isConversation(source) else { return false }
        return true
    }
}
