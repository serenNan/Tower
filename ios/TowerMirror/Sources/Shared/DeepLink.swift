import Foundation

/// `towermirror://open?path=/s/xxx` 解析（纯函数）：只放行白名单路径，其余返回 nil。
enum DeepLink {
    private static let exact: Set<String> = ["/", "/s", "/docs", "/todo"]
    /// 附加功能自己的页面，工程配置里写
    private static let extra = Bundle.main.object(forInfoDictionaryKey: "TowerExtraPaths") as? [String] ?? []
    private static let prefixes = ["/s/", "/f/", "/docs/"]

    static func path(from url: URL) -> String? {
        guard url.scheme?.lowercased() == "towermirror", url.host?.lowercased() == "open",
              let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems,
              let raw = items.first(where: { $0.name == "path" })?.value else { return nil }
        return allowed(raw) ? raw : nil
    }

    static func allowed(_ p: String) -> Bool {
        guard p.hasPrefix("/"), !p.hasPrefix("//"), !p.contains("\\"), !p.contains("..") else { return false }
        let base = p.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false).first.map(String.init) ?? p
        return exact.contains(base) || extra.contains(base) || prefixes.contains { base.hasPrefix($0) }
    }
}
