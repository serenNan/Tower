import AppKit
import UniformTypeIdentifiers

/// 密码只在提交时从授权文件解码；实例不持有密码或文件副本。
final class TenantAccounts {
    enum AccountError: Error { case unavailable, changed }
    let file: ScopedBookmarkFile
    private let readData: (() throws -> Data)?

    init(defaults: UserDefaults = .standard, readData: (() throws -> Data)? = nil) {
        file = ScopedBookmarkFile(key: "tower.browser.tenantAccounts.bookmark", defaults: defaults)
        self.readData = readData
    }

    @MainActor
    @discardableResult
    func chooseFile() -> Bool {
        let panel = NSOpenPanel()
        panel.title = "选择 tenant-accounts.json 以启用公司自动登录"
        panel.message = "只读取你选择的账号文件，不复制或保存密码。"
        panel.allowedContentTypes = [.json]
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return false }
        do { try file.save(url); return true } catch { return false }
    }

    @MainActor
    func loadMetadata(prompt: Bool = false) throws -> [TenantAccountMetadata] {
        if let readData { return try TenantAccountMetadata.parse(readData()) }
        if !file.hasBookmark, prompt, !chooseFile() { throw AccountError.unavailable }
        return try file.withAccess { try TenantAccountMetadata.parse(Data(contentsOf: $0)) }
    }

    /// 是不是用户选定的那个账号文件，改了名、换个写法都认得出。
    func owns(_ path: String) -> Bool {
        func identity(_ path: String) -> String? {
            var info = stat()
            return stat(path, &info) == 0 ? "\(info.st_dev) \(info.st_ino)" : nil
        }
        guard let given = identity(path), let mine = try? file.withAccess({ identity($0.path) }) else { return false }
        return given == mine
    }

    struct Credential: Decodable {
        let account: String
        let company: String
        let companyField: String
        let loginURL: URL
        let password: String

        enum CodingKeys: String, CodingKey {
            case account, company, password
            case companyField = "company_field", loginURL = "login_url"
        }
    }

    func credential(for metadata: TenantAccountMetadata) throws -> Credential {
        if let readData { return try Self.decodeCredential(from: readData(), for: metadata) }
        return try file.withAccess { try Self.decodeCredential(from: Data(contentsOf: $0), for: metadata) }
    }

    static func decodeCredential(from data: Data, for metadata: TenantAccountMetadata) throws -> Credential {
        // 解码时跳过其他记录的字段，不把其他公司的密码解码成字符串。
        struct Selection: Decodable {
            let credential: Credential
            init(from decoder: Decoder) throws {
                var values = try decoder.unkeyedContainer()
                let index = decoder.userInfo[.tenantAccountIndex] as? Int ?? -1
                for _ in 0..<max(0, index) { _ = try values.superDecoder() }
                credential = try values.decode(Credential.self)
            }
        }
        let decoder = JSONDecoder()
        decoder.userInfo[.tenantAccountIndex] = metadata.index
        let selected = try decoder.decode(Selection.self, from: data).credential
        guard selected.company == metadata.company, selected.companyField == metadata.companyField,
              selected.loginURL == metadata.loginURL else { throw AccountError.changed }
        return selected
    }
}

private extension CodingUserInfoKey {
    static let tenantAccountIndex = CodingUserInfoKey(rawValue: "tenantAccountIndex")!
}
