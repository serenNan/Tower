import Foundation

/// 仅匹配当前登录文档或配置入口；前台、登录检测与公司次数仍由调用者校验。
enum BrowserLoginConfirmation {
    static func matches(target: URL, current: URL, loginURL: URL) -> Bool {
        guard let target = Address(target), let current = Address(current), let entry = Address(loginURL),
              target.scheme == current.scheme, target.scheme == entry.scheme,
              target.host == current.host, target.host == entry.host else { return false }
        return target == current || target == entry
    }

    private struct Address: Equatable {
        let scheme: String
        let host: String
        let path: String
        let query: String?
        let fragment: String?

        init?(_ url: URL) {
            guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
                  let scheme = parts.scheme?.lowercased(), ["http", "https"].contains(scheme),
                  let host = parts.host?.lowercased(), !host.isEmpty, parts.port == 8090,
                  parts.user == nil, parts.password == nil else { return nil }
            self.scheme = scheme
            self.host = host
            path = parts.percentEncodedPath.isEmpty ? "/" : parts.percentEncodedPath
            query = parts.percentEncodedQuery
            fragment = parts.percentEncodedFragment
        }
    }
}
