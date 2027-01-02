import Foundation

/// 复制桥的纯校验：只收镜像主页面，限 200 KiB UTF-8，不截断原文。
struct CopyMessage {
    let id: String
    let text: String

    static func parse(_ body: [String: Any]) -> CopyMessage? {
        guard body["type"] as? String == "copy",
              let id = body["id"] as? String, !id.isEmpty, id.utf8.count <= 64,
              let text = body["text"] as? String, text.utf8.count <= 200 * 1024 else { return nil }
        return CopyMessage(id: id, text: text)
    }

    static func allows(isMainFrame: Bool, source: URL?, current: URL?, servers: [URL]) -> Bool {
        guard isMainFrame, let source, let current,
              ["http", "https"].contains(source.scheme?.lowercased() ?? ""),
              source.scheme?.lowercased() == current.scheme?.lowercased(),
              LinkPolicy.sameOrigin(source, current) else { return false }
        return servers.contains {
            $0.scheme?.lowercased() == source.scheme?.lowercased() && LinkPolicy.sameOrigin($0, source)
        }
    }
}
