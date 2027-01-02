import Foundation
import Security

/// 用户存好、给会话 AI 登录用的网站账号：每个公司登录空间里，一个网站一份。
/// 只放系统钥匙串，不放文件：会话能读用户的文件；钥匙串里的，别的程序要读，系统会先问用户。
struct SiteLogins {
    struct Login: Codable, Equatable {
        let user: String
        let password: String
    }

    /// 自检换成内存里的，不碰用户的钥匙串。
    var vault: SiteVault = KeychainVault()

    /// 网址里认网站的那部分：协议、主机、端口。
    static func site(_ url: URL?) -> String? {
        guard let url = url.flatMap({ BrowserURL.webURL($0.absoluteString) }), let scheme = url.scheme, let host = url.host else { return nil }
        return "\(scheme)://\(host)".lowercased() + (url.port.map { ":\($0)" } ?? "")
    }

    /// 存的那个网站管不管得着这一页：协议和端口相同，主机相同或是它的下级。
    /// 在 www 开头的首页存的，登录页在 accounts 这类下级网址也能用。
    private static func covers(_ saved: String, _ site: String) -> Bool {
        guard let old = URL(string: saved), let new = URL(string: site), old.scheme == new.scheme, old.port == new.port,
              let from = old.host, let host = new.host else { return false }
        let base = from.hasPrefix("www.") ? String(from.dropFirst(4)) : from
        return host == base || host.hasSuffix("." + base)
    }

    private func entries(_ url: URL?) -> [(site: String, company: String)] {
        guard let site = Self.site(url) else { return [] }
        return vault.names().compactMap { name in
            let parts = name.split(separator: " ", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            return parts.count == 2 && Self.covers(parts[0], site) ? (parts[0], parts[1]) : nil
        // 有几份都管得着时，用网址最接近的。
        }.sorted { ($0.site == site ? 1 : 0, $0.site.count) > ($1.site == site ? 1 : 0, $1.site.count) }
    }

    /// 这家公司的登录空间里，管得着这一页的那份账号存在哪个网站名下。
    func find(_ url: URL?, company: String) -> String? { entries(url).first { $0.company == company }?.site }

    /// 哪些公司的登录空间里存过这个网站。
    func companies(_ url: URL?) -> [String] { Set(entries(url).map(\.company)).sorted() }

    func login(_ site: String, company: String) -> Login? {
        vault.read("\(site) \(company)").flatMap { try? JSONDecoder().decode(Login.self, from: $0) }
    }

    /// 传 nil 就是删除。
    func save(_ login: Login?, site: String, company: String) -> Bool {
        vault.write(login.flatMap { try? JSONEncoder().encode($0) }, to: "\(site) \(company)")
    }
}

protocol SiteVault {
    func names() -> [String]
    func read(_ name: String) -> Data?
    func write(_ data: Data?, to name: String) -> Bool
}

struct KeychainVault: SiteVault {
    var service = "com.serennan.towermirror.logins"
    /// 「钥匙串访问」里显示的名字，用户看得出是哪来的。
    var label = "Tower 网页账号"

    private func query(_ more: [CFString: Any]) -> CFDictionary {
        ([kSecClass: kSecClassGenericPassword, kSecAttrService: service] as [CFString: Any]).merging(more) { $1 } as CFDictionary
    }

    func names() -> [String] {
        var found: CFTypeRef?
        guard SecItemCopyMatching(query([kSecReturnAttributes: true, kSecMatchLimit: kSecMatchLimitAll]), &found) == errSecSuccess else { return [] }
        return (found as? [[CFString: Any]] ?? []).compactMap { $0[kSecAttrAccount] as? String }
    }

    func read(_ name: String) -> Data? {
        var found: CFTypeRef?
        guard SecItemCopyMatching(query([kSecAttrAccount: name, kSecReturnData: true]), &found) == errSecSuccess else { return nil }
        return found as? Data
    }

    func write(_ data: Data?, to name: String) -> Bool {
        guard let data else { return remove(name) }
        let update = SecItemUpdate(query([kSecAttrAccount: name]), [kSecValueData: data] as CFDictionary)
        guard update == errSecItemNotFound else { return worked(update, "update") }
        return worked(SecItemAdd(query([kSecAttrAccount: name, kSecValueData: data, kSecAttrLabel: "\(label) \(name)"]), nil), "add")
    }

    /// 没成就记下系统给的错误码；不记网站和账号。
    private func worked(_ status: OSStatus, _ step: String) -> Bool {
        if status != errSecSuccess { NSLog("SiteLogins: keychain %@ failed (%d)", step, status) }
        return status == errSecSuccess
    }

    /// 重装 Tower 之后，SecItemDelete 会说条目不是这一版建的，不让删（-25244），读和改却都行；按条目删的旧接口没有这个限制。
    private func remove(_ name: String) -> Bool {
        var found: CFTypeRef?
        let status = SecItemCopyMatching(query([kSecAttrAccount: name, kSecReturnRef: true]), &found)
        guard status != errSecItemNotFound else { return true }
        guard worked(status, "find"), let found else { return false }
        return worked(SecKeychainItemDelete(found as! SecKeychainItem), "delete")
    }
}
