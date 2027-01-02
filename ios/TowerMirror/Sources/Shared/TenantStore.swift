import Foundation

struct TenantSite: Decodable, Equatable {
    let title: String
    let url: URL
}

struct Tenant: Decodable, Equatable {
    let company: String
    let tenant: String
    let sites: [TenantSite]
}

/// 只解码展示和匹配所需的元数据；密码字段不会进入此类型。
struct TenantAccountMetadata: Decodable, Equatable {
    var index = 0
    let company: String
    let companyField: String
    let loginURL: URL
    let role: String?

    enum CodingKeys: String, CodingKey {
        case company, role
        case companyField = "company_field", loginURL = "login_url"
    }

    var displayName: String {
        let label = "账号 \(index + 1)"
        return role.flatMap { $0.isEmpty ? nil : "\($0)（\(label)）" } ?? label
    }

    static func parse(_ data: Data) throws -> [Self] {
        try JSONDecoder().decode([Self].self, from: data).enumerated().map { index, item in
            var value = item
            value.index = index
            return value
        }
    }
}

/// 仅持久化浏览偏好；公司 UUID 与最后网址不包含账号凭据。
final class TenantStore {
    private let defaults: UserDefaults
    private let prefix = "tower.browser.tenants."
    private(set) var tenants: [Tenant] = []

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        currentCompany = defaults.string(forKey: prefix + "current")
    }

    var currentCompany: String? {
        didSet { if oldValue != currentCompany { defaults.set(currentCompany, forKey: prefix + "current") } }
    }

    /// 每个会话记住自己最后选的公司；nil = 没记录，"" = 记录的是「无公司」。
    func companyRecord(forPane pane: String) -> String? {
        (defaults.dictionary(forKey: prefix + "paneCompanies") as? [String: String])?[pane]
    }

    func remember(company: String?, forPane pane: String) {
        var records = defaults.dictionary(forKey: prefix + "paneCompanies") as? [String: String] ?? [:]
        guard records[pane] != (company ?? "") else { return }
        records[pane] = company ?? ""
        defaults.set(records, forKey: prefix + "paneCompanies")
    }

    /// 旧会话保留原来的通用登录空间；新会话的未选客户标签只使用自己的临时存储。
    func restoreCompany(forPane pane: String) -> String? {
        if let record = companyRecord(forPane: pane) { return record.isEmpty ? nil : record }
        defaults.set(true, forKey: prefix + "isolatedGuest." + pane)
        remember(company: nil, forPane: pane)
        return nil
    }

    func usesIsolatedGuest(forPane pane: String) -> Bool {
        defaults.bool(forKey: prefix + "isolatedGuest." + pane)
    }

    func forgetPane(_ pane: String) {
        defaults.removeObject(forKey: prefix + "isolatedGuest." + pane)
        var records = defaults.dictionary(forKey: prefix + "paneCompanies") as? [String: String] ?? [:]
        guard records.removeValue(forKey: pane) != nil else { return }
        defaults.set(records, forKey: prefix + "paneCompanies")
    }

    /// 「把 Chrome 的登录带过来」主动问过了，不再问第二次。
    var askedChromeLogins: Bool {
        get { defaults.bool(forKey: prefix + "askedChromeLogins") }
        set { defaults.set(newValue, forKey: prefix + "askedChromeLogins") }
    }

    func identifier(for company: String) -> UUID {
        var identifiers = defaults.dictionary(forKey: prefix + "identifiers") as? [String: String] ?? [:]
        if let value = identifiers[company], let identifier = UUID(uuidString: value) { return identifier }
        let identifier = UUID()
        identifiers[company] = identifier.uuidString
        defaults.set(identifiers, forKey: prefix + "identifiers")
        return identifier
    }

    func url(for company: String) -> URL? {
        guard let value = defaults.dictionary(forKey: prefix + "urls")?[company] as? String else { return nil }
        return BrowserURL.webURL(value)
    }

    func remember(_ url: URL, for company: String) {
        guard BrowserURL.webURL(url.absoluteString) != nil else { return }
        var urls = defaults.dictionary(forKey: prefix + "urls") as? [String: String] ?? [:]
        guard urls[company] != url.absoluteString else { return }
        urls[company] = url.absoluteString
        defaults.set(urls, forKey: prefix + "urls")
    }

    func apply(data: Data) throws {
        apply(tenants: try Self.parse(data: data))
    }

    func apply(tenants values: [Tenant]) {
        if tenants != values { tenants = values }
    }

    static func parse(data: Data) throws -> [Tenant] {
        struct Response: Decodable { let tenants: [Tenant] }
        var seen = Set<String>()
        return try JSONDecoder().decode(Response.self, from: data).tenants.compactMap { value in
            guard !value.company.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                  seen.insert(value.company).inserted else { return nil }
            return Tenant(company: value.company, tenant: value.tenant, sites: value.sites.filter {
                BrowserURL.webURL($0.url.absoluteString) != nil
            })
        }
    }

    func useFallback(accounts: [TenantAccountMetadata]) {
        var seen = Set<String>()
        tenants = accounts.compactMap { value in
            guard !value.company.isEmpty, seen.insert(value.company).inserted,
                  BrowserURL.webURL(value.loginURL.absoluteString) != nil, value.loginURL.port == 8090 else { return nil }
            return Tenant(company: value.company, tenant: value.companyField,
                          sites: [TenantSite(title: "8090", url: value.loginURL)])
        }
    }
}
