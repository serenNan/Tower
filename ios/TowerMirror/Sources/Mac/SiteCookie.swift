import Foundation

/// 浏览器存的一条网站登录（Cookie）。值只在内存里过手：不进日志、不给会话 AI。
struct SiteCookie: Equatable {
    /// 嵌在别的网站里时另存的那种，只在那个网站里有效。
    struct Partition: Hashable { let site: String; let crossSite: Bool }
    /// 这几样都一样就是同一条，再写就是替换。
    struct Key: Hashable { let name, host, path: String; let partition: Partition? }

    var name = "", value = ""
    /// 以点开头的整个网站都能用，不带点的只给这一个主机。
    var host = "", path = "/"
    /// 没有就是没写期限的。
    var expires: Date?
    var secure = false, httpOnly = false
    var sameSite: String?
    var partition: Partition?
    var scheme = "Unset", port = -1

    var key: Key { Key(name: name, host: host, path: path, partition: partition) }
    var bareHost: String { host.hasPrefix(".") ? String(host.dropFirst()) : host }
}

/// 内核命令里的写法。
extension SiteCookie {
    init?(reported fields: [String: Any]) {
        guard let name = fields["name"] as? String, let value = fields["value"] as? String,
              let host = fields["domain"] as? String, let path = fields["path"] as? String else { return nil }
        self.init(name: name, value: value, host: host, path: path)
        if fields["session"] as? Bool != true, let time = fields["expires"] as? Double { expires = Date(timeIntervalSince1970: time) }
        secure = fields["secure"] as? Bool ?? false
        httpOnly = fields["httpOnly"] as? Bool ?? false
        sameSite = fields["sameSite"] as? String
        scheme = fields["sourceScheme"] as? String ?? scheme
        port = fields["sourcePort"] as? Int ?? port
        if let key = fields["partitionKey"] as? [String: Any], let site = key["topLevelSite"] as? String {
            partition = Partition(site: site, crossSite: key["hasCrossSiteAncestor"] as? Bool ?? false)
        }
    }

    var parameters: [String: Any] {
        var fields: [String: Any] = ["name": name, "value": value, "path": path, "secure": secure, "httpOnly": httpOnly,
                                     "sourceScheme": scheme, "sourcePort": port]
        // 只给一个主机的要按网址写：写成 domain，内核会放宽成整个网站都能用。
        if host.hasPrefix(".") { fields["domain"] = host } else { fields["url"] = "\(secure ? "https" : "http")://\(host)/" }
        if let expires { fields["expires"] = expires.timeIntervalSince1970 }
        if let sameSite { fields["sameSite"] = sameSite }
        if let partition { fields["partitionKey"] = ["topLevelSite": partition.site, "hasCrossSiteAncestor": partition.crossSite] as [String: Any] }
        return fields
    }
}

/// 从 Chrome 的登录库里读。读的是临时副本：Chrome 开着也能读，它那份绝不改。
extension SiteCookie {
    enum ReadError: Error { case missing, locked, broken }

    static func chrome(_ profile: URL, password: Data, now: Date = Date()) throws -> [SiteCookie] {
        let source = profile.appendingPathComponent("Cookies"), manager = FileManager.default
        guard manager.fileExists(atPath: source.path) else { throw ReadError.missing }
        let folder = manager.temporaryDirectory.appendingPathComponent("tower-logins-\(UUID())")
        try manager.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        defer { try? manager.removeItem(at: folder) }
        let copy = folder.appendingPathComponent("Cookies")
        try ChromeHistoryReader.copySnapshot(from: source, to: copy)
        // 可写打开才接得上它没写完的那几笔。
        guard let base = CookieFile(copy, writing: true) else { throw ReadError.broken }
        let cipher = BrowserCipher(password: password)
        let rows = base.rows("""
            SELECT host_key, name, value, encrypted_value, path, expires_utc, has_expires, is_secure, is_httponly, samesite,
                   top_frame_site_key, has_cross_site_ancestor, source_scheme, source_port FROM cookies
            """) { SiteCookie($0, cipher: cipher) }
        guard let rows else { throw ReadError.broken }
        let found = rows.compactMap { $0 }
        // 一条都解不开是钥匙不对；个别解不开的是它自己也读不了的，跳过。
        guard !found.isEmpty || rows.isEmpty else { throw ReadError.locked }
        return found.filter { $0.expires.map { $0 > now } ?? true }
    }

    private init?(_ row: CookieFile.Row, cipher: BrowserCipher) {
        let sealed = row.data(3)
        let plain = sealed.isEmpty ? Data(row.text(2).utf8) : cipher.open(sealed, host: row.text(0))
        guard let plain, let value = String(data: plain, encoding: .utf8) ?? String(data: plain, encoding: .isoLatin1) else { return nil }
        self.init(name: row.text(1), value: value, host: row.text(0), path: row.text(4))
        // 它从 1601 年开始数，单位是百万分之一秒。
        if row.number(6) == 1 { expires = Date(timeIntervalSince1970: Double(row.number(5)) / 1e6 - 11_644_473_600) }
        secure = row.number(7) == 1
        httpOnly = row.number(8) == 1
        sameSite = [0: "None", 1: "Lax", 2: "Strict"][row.number(9)]
        if !row.text(10).isEmpty { partition = Partition(site: row.text(10), crossSite: row.number(11) == 1) }
        scheme = [1: "NonSecure", 2: "Secure"][row.number(12)] ?? scheme
        port = Int(row.number(13))
    }
}
