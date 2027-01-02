import Foundation

/// 网页设置「App」分类的只读数据：拼装 + 缓存大小统计。
/// 只给网页展示用，不含令牌、不含地址以外的任何配置值。
enum AppInfoPayload {
    static func state(server: String?, connecting: Bool, online: Bool, version: String, cacheBytes: Int64?) -> [String: String] {
        ["server": server ?? "",
         "state": connecting ? "连接中" : (online ? "已连接" : "离线"),
         "version": version,
         "cache": cache(cacheBytes)]
    }

    /// 缓存大小展示：nil = 还没算完（占位），负数 = 统计失败（不假装 0）。
    static func cache(_ bytes: Int64?) -> String {
        guard let bytes else { return "统计中…" }
        guard bytes >= 0 else { return "统计失败" }
        let f = ByteCountFormatter()
        f.countStyle = .file
        return f.string(fromByteCount: bytes)
    }

    static func appVersion(_ bundle: Bundle = .main) -> String {
        let short = bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "—"
        let build = bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String
        guard let build, !build.isEmpty, build != short else { return short }
        return "\(short) (\(build))"
    }

    /// 网页缓存大小：统计本 App 容器里的 Caches 目录（WKWebView 的磁盘缓存就在其中）。
    /// 只读自己容器，不跟随符号链接；出错按没测到返回 nil。
    static func cacheBytes(caches: URL? = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first) -> Int64? {
        guard let caches, let en = FileManager.default.enumerator(
            at: caches, includingPropertiesForKeys: [.isRegularFileKey, .fileSizeKey],
            options: [.skipsHiddenFiles], errorHandler: { _, _ in true }) else { return nil }
        var total: Int64 = 0
        for case let url as URL in en {
            guard let v = try? url.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey]),
                  v.isRegularFile == true, let size = v.fileSize else { continue }
            total += Int64(size)
        }
        return total
    }
}
