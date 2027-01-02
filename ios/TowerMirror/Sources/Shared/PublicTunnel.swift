import Foundation
import Security
import WebKit

/// 公网隧道（trycloudflare / Tailscale Funnel / 本机配置的自定义公网域名）访问：判定公网地址、构造令牌 cookie、加载前注入。
enum PublicTunnel {
    static let cookieName = "tower_t"
    private static let cfPattern = #"^[a-z0-9-]+\.trycloudflare\.com$"#
    private static let tsFunnelPattern = #"^[a-z0-9-]+\.[a-z0-9-]+\.ts\.net$"#

    /// 从 Info.plist（Local.xcconfig 的 TOWER_PUBLIC_HOSTS）注入的自定义公网域名（小写、不含端口）。
    static let defaultCustomHosts: Set<String> = configuredPublicHosts(Bundle.main.object(forInfoDictionaryKey: "TowerPublicHosts"))

    static func configuredPublicHosts(_ raw: Any?) -> Set<String> {
        guard let raw = raw as? String else { return [] }
        let items = raw.split(whereSeparator: { $0 == " " || $0 == "," || $0.isNewline })
            .map { String($0).trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
            .filter { !$0.isEmpty && !$0.contains("$(") && !$0.contains("://") && !$0.contains("/") }
            .map { $0.split(separator: ":", maxSplits: 1).first.map(String.init) ?? $0 }
        return Set(items)
    }

    static func isPublic(host: String?, customHosts: Set<String> = defaultCustomHosts) -> Bool {
        guard let h = host?.lowercased() else { return false }
        return h.range(of: cfPattern, options: .regularExpression) != nil
            || h.range(of: tsFunnelPattern, options: .regularExpression) != nil
            || customHosts.contains(h)
    }

    static func isPublic(_ url: URL, customHosts: Set<String> = defaultCustomHosts) -> Bool {
        guard let h = url.host?.lowercased() else { return false }
        if h.range(of: cfPattern, options: .regularExpression) != nil { return true }
        if h.range(of: tsFunnelPattern, options: .regularExpression) != nil || customHosts.contains(h) {
            return url.scheme?.lowercased() == "https" && (url.port == nil || url.port == 443)
        }
        return false
    }

    /// 无 scheme 输入时是否自动补 https://：trycloudflare 一律补；*.ts.net 与自定义公网域名仅无端口或 :443 补。
    static func prefersHTTPS(rawHostPort: String, customHosts: Set<String> = defaultCustomHosts) -> Bool {
        let parts = rawHostPort.lowercased().split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
        let host = String(parts[0])
        let port = parts.count > 1 ? String(parts[1]) : ""
        if host.range(of: cfPattern, options: .regularExpression) != nil { return true }
        if host.range(of: tsFunnelPattern, options: .regularExpression) != nil || customHosts.contains(host) {
            return port.isEmpty || port == "443"
        }
        return false
    }

    /// 非公网地址或空令牌返回 nil；Secure + HttpOnly + 30 天持久化（避免 iOS 回收 WebContent 时丢 Session Cookie）。
    static let cookieTTL: TimeInterval = 2_592_000

    static func cookie(token: String, for url: URL, now: Date = Date()) -> HTTPCookie? {
        guard isPublic(url), !token.isEmpty, let host = url.host else { return nil }
        return HTTPCookie(properties: [
            .name: cookieName, .value: token, .domain: host, .path: "/",
            .expires: now.addingTimeInterval(cookieTTL),
            .secure: "TRUE", HTTPCookiePropertyKey("HttpOnly"): "TRUE",
        ])
    }

    /// 先注入 cookie 再回调（调用方在回调里才加载页面）；非公网/空令牌不注入，但照样回调。
    static func inject(token: String, for url: URL, into sink: CookieSink, then done: @escaping () -> Void) {
        guard let c = cookie(token: token, for: url) else { return done() }
        sink.setCookie(c, completion: done)
    }
}

protocol CookieSink { func setCookie(_ cookie: HTTPCookie, completion: @escaping () -> Void) }

extension WKHTTPCookieStore: CookieSink {
    func setCookie(_ cookie: HTTPCookie, completion: @escaping () -> Void) { setCookie(cookie, completionHandler: completion) }
}

/// 令牌只存 Keychain（首次解锁后可读），不进 UserDefaults/日志。
struct TunnelTokenKeychain {
    static let shared = TunnelTokenKeychain()
    let service: String
    private let account = "tunnel-token"

    private let accessGroup: String?
    init(service: String = "com.serennan.towermirror.tunnel", accessGroup: String? = nil) {
        self.service = service
        self.accessGroup = accessGroup
    }

    private var key: [CFString: Any] {
        var attributes: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: service, kSecAttrAccount: account]
        attributes[kSecAttrAccessGroup] = accessGroup
        return attributes
    }

    func read() -> String {
        var out: CFTypeRef?
        let q = key.merging([kSecReturnData: true, kSecMatchLimit: kSecMatchLimitOne]) { $1 }
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return "" }
        return String(data: d, encoding: .utf8) ?? ""
    }

    /// 空串等于删除。
    @discardableResult func save(_ token: String) -> Bool {
        delete()
        guard !token.isEmpty else { return true }
        let attrs = key.merging([kSecValueData: Data(token.utf8), kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlock]) { $1 }
        return SecItemAdd(attrs as CFDictionary, nil) == errSecSuccess
    }

    func delete() { SecItemDelete(key as CFDictionary) }
}
