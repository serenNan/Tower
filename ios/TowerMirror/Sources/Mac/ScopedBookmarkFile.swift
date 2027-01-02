import Foundation

/// 保存用户授权而非文件副本；每次访问均成对释放 security scope。
// 仅含不可变 key 和线程安全 UserDefaults；每次调用在自己的栈内配对授权。
// Mac 壳已不开 App Sandbox（CEF 多进程需要 Mach 服务），此时 scope 无需也能访问；
// 仍保留成对 start/stop：授权成立即沿用，不成立就当作无沙盒直读。
final class ScopedBookmarkFile: @unchecked Sendable {
    /// 无沙盒后 scope 失败不再代表拒绝访问，`denied` 已无用武之地，只剩「书签缺失」。
    enum AccessError: Error { case missingBookmark }
    private let key: String
    private let defaults: UserDefaults

    init(key: String, defaults: UserDefaults = .standard) {
        self.key = key
        self.defaults = defaults
    }

    var hasBookmark: Bool { defaults.data(forKey: key) != nil }

    func save(_ url: URL) throws {
        // 沙盒里必须带 scope；无沙盒时带 scope 也能存，但老数据可能是不带的，解析端两样都收。
        let scoped = try? url.bookmarkData(options: [.withSecurityScope, .securityScopeAllowOnlyReadAccess],
                                           includingResourceValuesForKeys: nil, relativeTo: nil)
        let data = try scoped ?? url.bookmarkData(options: [.securityScopeAllowOnlyReadAccess],
                                                 includingResourceValuesForKeys: nil, relativeTo: nil)
        defaults.set(data, forKey: key)
    }

    func clear() { defaults.removeObject(forKey: key) }

    func withAccess<T>(_ body: (URL) throws -> T) throws -> T {
        let lease = try openAccess()
        defer { lease.release() }
        return try body(lease.url)
    }

    /// 跨异步传输用的受控 lease：只 start 一次，`release()` 幂等且只 stop 一次。
    /// 既有 `withAccess` 仍是同步语义，Chrome/租户 key 路径不受影响。
    func openAccess() throws -> Lease {
        guard let data = defaults.data(forKey: key) else { throw AccessError.missingBookmark }
        var stale = false
        // 沙盒时期存下的书签可能不带 scope，用 scope 解析会报格式错；退回普通解析。
        let url = try (try? URL(resolvingBookmarkData: data, options: .withSecurityScope,
                                relativeTo: nil, bookmarkDataIsStale: &stale))
            ?? URL(resolvingBookmarkData: data, options: [],
                   relativeTo: nil, bookmarkDataIsStale: &stale)
        // 无沙盒时 start 返回 false 但文件照样可读，不能据此判 denied。
        let scoped = url.startAccessingSecurityScopedResource()
        if stale { try? save(url) }
        return Lease(url: url, onStop: scoped ? url.stopAccessingSecurityScopedResource : {})
    }

    /// 只有 `release()` / `deinit` 之一会真正 stop，重复调用只生效一次。
    final class Lease: @unchecked Sendable {
        let url: URL
        private var stop: (() -> Void)?
        private let lock = NSLock()

        init(url: URL, onStop: @escaping () -> Void) {
            self.url = url
            self.stop = onStop
        }

        func release() {
            lock.lock()
            let pending = stop
            stop = nil
            lock.unlock()
            pending?()
        }

        deinit { release() }
    }
}
