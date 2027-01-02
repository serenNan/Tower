import CommonCrypto
import CryptoKit
import Foundation
import SQLite3

/// Chromium 系浏览器在 Mac 上锁网站登录的办法：钥匙由口令算出，密文以 v10 开头，明文最前面是网站名的指纹。
struct BrowserCipher {
    private static let mark = Data("v10".utf8)
    private let key: [UInt8]

    init(password: Data) {
        var key = [UInt8](repeating: 0, count: kCCKeySizeAES128)
        let salt = Array("saltysalt".utf8)
        password.withUnsafeBytes {
            _ = CCKeyDerivationPBKDF(CCPBKDFAlgorithm(kCCPBKDF2), $0.baseAddress?.assumingMemoryBound(to: CChar.self), password.count,
                                     salt, salt.count, CCPseudoRandomAlgorithm(kCCPRFHmacAlgSHA1), 1003, &key, key.count)
        }
        self.key = key
    }

    /// 解不开、或者里面写的不是这个网站，都算不是这把钥匙锁的。
    func open(_ sealed: Data, host: String) -> Data? {
        guard sealed.starts(with: Self.mark), let plain = crypt(kCCDecrypt, Data(sealed.dropFirst(Self.mark.count))),
              plain.starts(with: Self.print(host)) else { return nil }
        return Data(plain.dropFirst(SHA256.byteCount))
    }

    func seal(_ plain: Data, host: String) -> Data? {
        crypt(kCCEncrypt, Self.print(host) + plain).map { Self.mark + $0 }
    }

    private static func print(_ host: String) -> Data { Data(SHA256.hash(data: Data(host.utf8))) }

    private func crypt(_ operation: Int, _ data: Data) -> Data? {
        let start = [UInt8](repeating: 0x20, count: kCCBlockSizeAES128)
        var result = [UInt8](repeating: 0, count: data.count + kCCBlockSizeAES128), size = 0
        let status = data.withUnsafeBytes {
            CCCrypt(CCOperation(operation), CCAlgorithm(kCCAlgorithmAES), CCOptions(kCCOptionPKCS7Padding), key, key.count, start,
                    $0.baseAddress, data.count, &result, result.count, &size)
        }
        return status == kCCSuccess ? Data(result.prefix(size)) : nil
    }
}

/// 浏览器存网站登录的那个库。只够读写 cookies 这一张表。
final class CookieFile {
    /// 一行里的各列；只在回调里有效。
    struct Row {
        fileprivate let line: OpaquePointer
        func number(_ column: Int32) -> Int64 { sqlite3_column_int64(line, column) }
        func text(_ column: Int32) -> String { sqlite3_column_text(line, column).map { String(cString: $0) } ?? "" }
        func data(_ column: Int32) -> Data {
            sqlite3_column_blob(line, column).map { Data(bytes: $0, count: Int(sqlite3_column_bytes(line, column))) } ?? Data()
        }
    }

    private var base: OpaquePointer?

    init?(_ file: URL, writing: Bool = false) {
        guard sqlite3_open_v2(file.path, &base, writing ? SQLITE_OPEN_READWRITE : SQLITE_OPEN_READONLY, nil) == SQLITE_OK else {
            sqlite3_close(base)
            return nil
        }
        // 正好碰上内核在写就等一下，它一次只占几毫秒。
        sqlite3_busy_timeout(base, 1000)
    }

    deinit { sqlite3_close(base) }

    @discardableResult
    func run(_ sql: String, _ blob: Data? = nil, _ number: Int64 = 0) -> Int32 {
        var line: OpaquePointer?
        guard sqlite3_prepare_v2(base, sql, -1, &line, nil) == SQLITE_OK else { return sqlite3_errcode(base) }
        defer { sqlite3_finalize(line) }
        if let blob {
            blob.withUnsafeBytes { _ = sqlite3_bind_blob(line, 1, $0.baseAddress, Int32(blob.count), unsafeBitCast(-1, to: sqlite3_destructor_type.self)) }
            sqlite3_bind_int64(line, 2, number)
        }
        let result = sqlite3_step(line)
        return result == SQLITE_DONE || result == SQLITE_ROW ? SQLITE_OK : result
    }

    /// 读到底才算数：中途坏了返回 nil，不拿半份当全部。
    func rows<T>(_ sql: String, _ read: (Row) -> T) -> [T]? {
        var line: OpaquePointer?
        guard sqlite3_prepare_v2(base, sql, -1, &line, nil) == SQLITE_OK, let line else { return nil }
        defer { sqlite3_finalize(line) }
        var found: [T] = [], result = sqlite3_step(line)
        while result == SQLITE_ROW { found.append(read(Row(line: line))); result = sqlite3_step(line) }
        return result == SQLITE_DONE ? found : nil
    }
}
