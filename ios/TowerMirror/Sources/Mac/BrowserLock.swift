import Foundation
import Security
import SQLite3

/// 内置浏览器存网站登录用的锁：钥匙在系统钥匙串里，只授权给 Tower 自己，内核按同一个名字去取。
enum BrowserLock {
    /// 内核不用钥匙串时写死的口令，谁都知道，等于没锁。
    private static let known = BrowserCipher(password: Data("mock_password".utf8))

    /// 这次启动真锁上了没有；没锁上就不许往里带 Chrome 的登录。
    private(set) static var locked = false

    static func start(_ family: URL) -> Bool {
        locked = engage(family)
        return locked
    }

    /// 启动内核前调用：资料里还用老口令锁着的登录，全部换成自己的钥匙。
    /// 返回内核该不该用自己的钥匙；false 是这次照旧用老口令，什么都没动。
    static func engage(_ family: URL) -> Bool {
        // 名字是构建时改进内核的；没改过的包、没有开发者签名的包（每次构建都算新程序，次次弹框）照旧。
        guard let name = Bundle.main.object(forInfoDictionaryKey: "TowerBrowserLock") as? String, signed else { return false }
        return engage(family) { key(name) }
    }

    /// 不记「换过没有」，每次都看一遍：中途退出、从旧内核带来的资料，都会接着换完。
    /// commit 只给单测换：真磁盘满了没法在单测里造。
    static func engage(_ family: URL, commit: (CookieFile) -> Int32 = { $0.run("COMMIT") }, password: () -> Data?) -> Bool {
        // 先全占住再动手：有一个正被别的 Tower 用着，就一个都不动，免得一半换了一半没换。
        var busy = false, found: [(file: URL, base: CookieFile, rows: [Row]?)] = []
        for file in stores(in: family) {
            guard let base = CookieFile(file, writing: true) else { continue }
            let got = base.run("BEGIN EXCLUSIVE")
            if got == SQLITE_OK { found.append((file, base, rows(in: base))) }
            if [SQLITE_BUSY, SQLITE_LOCKED].contains(got) { busy = true }
        }
        // 只要有换过的，就再不能退回老口令，那样换过的一条都读不出；这次没换成的，下次启动接着换。
        let changed = found.contains { $0.rows?.contains { $0.plain == nil } == true }
        // 没有要换的了，上次换之前留的底就用不着了；读不出来的不算，底还得留着。
        for store in found where store.rows?.contains(where: { $0.plain != nil }) == false {
            try? FileManager.default.removeItem(at: spare(store.file))
        }
        guard !busy, let password = password() else { return changed }
        let own = BrowserCipher(password: password), loose = found.filter { $0.rows?.contains { $0.plain != nil } == true }
        for store in loose {
            // 留一份原样的：中途换不下去要靠它退回来，新版有毛病也退得回去。
            try? FileManager.default.removeItem(at: spare(store.file))
            guard (try? FileManager.default.copyItem(at: store.file, to: spare(store.file))) != nil else { return changed }
            for row in store.rows ?? [] {
                guard let plain = row.plain else { continue }
                guard let sealed = own.seal(plain, host: row.host),
                      store.base.run("UPDATE cookies SET encrypted_value = ? WHERE rowid = ?", sealed, row.id) == SQLITE_OK else { return changed }
            }
        }
        var done: [URL] = []
        for store in loose {
            guard commit(store.base) == SQLITE_OK else {
                // 多半是磁盘满了。前面几个已经换好的也退回去（只改名，不占地方），这次整个照旧。
                if !changed { for file in done { rename(spare(file).path, file.path) } }
                return changed
            }
            done.append(store.file)
        }
        // 老口令锁的内容还留在文件的空闲处，重写一遍才没有。
        for store in loose { store.base.run("VACUUM") }
        return true
    }

    /// 取钥匙，没有就建一把。要弹框问用户才拿得到的算拿不到：打开网页时不该冒出来一个框。
    private static func key(_ name: String) -> Data? {
        let vault = KeychainVault(service: name, label: "Tower 内置浏览器"), account = "Chromium"
        var asks: DarwinBoolean = true
        SecKeychainGetUserInteractionAllowed(&asks)
        SecKeychainSetUserInteractionAllowed(false)
        defer { SecKeychainSetUserInteractionAllowed(asks.boolValue) }
        if let key = vault.read(account) { return key }
        var random = [UInt8](repeating: 0, count: 16)
        guard !vault.names().contains(account), SecRandomCopyBytes(kSecRandomDefault, random.count, &random) == errSecSuccess else { return nil }
        let key = Data(random).base64EncodedData()
        return vault.write(key, to: account) ? key : nil
    }

    private static var signed: Bool {
        var code: SecCode?, file: SecStaticCode?, info: CFDictionary?
        guard SecCodeCopySelf([], &code) == errSecSuccess, let code, SecCodeCopyStaticCode(code, [], &file) == errSecSuccess, let file,
              SecCodeCopySigningInformation(file, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess else { return false }
        return (info as? [CFString: Any])?[kSecCodeInfoTeamIdentifier] != nil
    }

    private static func spare(_ file: URL) -> URL { file.appendingPathExtension("before-lock") }

    /// 每个内核版本、每个登录空间各有一个库；最早的版本没有分版本目录。
    private static func stores(in family: URL) -> [URL] {
        func folders(_ folder: URL) -> [URL] {
            (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        }
        let tops = folders(family)
        return (tops + tops.flatMap(folders)).map { $0.appendingPathComponent("Cookies") }
            .filter { FileManager.default.fileExists(atPath: $0.path) }
    }

    /// 一条锁着的登录；plain 是老口令解开的内容，解不开就是已经换过钥匙的。
    private typealias Row = (id: Int64, host: String, plain: Data?)

    /// 读不出这个库就是 nil，和「一条都没有」不是一回事。
    private static func rows(in base: CookieFile) -> [Row]? {
        base.rows("SELECT rowid, host_key, encrypted_value FROM cookies WHERE length(encrypted_value) > 0") { row in
            (row.number(0), row.text(1), known.open(row.data(2), host: row.text(1)))
        }
    }
}
