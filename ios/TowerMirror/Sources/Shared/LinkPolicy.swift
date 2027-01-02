import Foundation

enum LinkAction: Equatable { case inApp, safari, system }

/// 外链分类（纯函数）：同源在 App 内开，其他 http(s) 走独立浏览器面板，其余 scheme 交系统。
enum LinkPolicy {
    static func classify(_ url: URL, servers: [URL]) -> LinkAction {
        guard let scheme = url.scheme?.lowercased() else { return .system }
        if ["about", "blob", "data"].contains(scheme) { return .inApp }
        guard scheme == "http" || scheme == "https" else { return .system }
        return servers.contains { sameOrigin($0, url) } ? .inApp : .safari
    }

    static func sameOrigin(_ a: URL, _ b: URL) -> Bool {
        guard let ha = a.host?.lowercased(), let hb = b.host?.lowercased(), ha == hb else { return false }
        return port(a) == port(b)
    }

    static func captureMatches(_ page: URL, scheme: String, host: String, port requested: Int) -> Bool {
        guard ["https", "http"].contains(scheme), page.scheme?.lowercased() == scheme,
              !host.isEmpty, page.host?.lowercased() == host.lowercased() else { return false }
        return port(page) == (requested == 0 ? (scheme == "https" ? 443 : 80) : requested)
    }

    private static func port(_ u: URL) -> Int { u.port ?? (u.scheme?.lowercased() == "https" ? 443 : 80) }

    /// 路径加 query，用于「记住位置」。
    static func pathAndQuery(_ u: URL) -> String {
        var c = URLComponents(); c.path = u.path.isEmpty ? "/" : u.path; c.query = u.query
        return c.string ?? "/"
    }
}
