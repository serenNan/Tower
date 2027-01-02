import Foundation

/// 地址探测：Mac 优先本机，其余候选先通先用。check 可注入，方便测试。
enum ServerProbe {
    static func firstReachable(_ urls: [URL], check: @escaping @Sendable (URL) async -> Bool) async -> URL? {
        #if os(macOS) || targetEnvironment(macCatalyst)
        // 探测直连，但 WKWebView 使用系统代理；远端抢答可能选中网页实际不可达的地址。
        let local = urls.filter(isLoopback)
        if let reachable = await race(local, check: check) { return reachable }
        return await race(urls.filter { !isLoopback($0) }, check: check)
        #else
        return await race(urls, check: check)
        #endif
    }

    private static func isLoopback(_ url: URL) -> Bool {
        ["127.0.0.1", "localhost", "::1", "[::1]"].contains(url.host?.lowercased() ?? "")
    }

    private static func race(_ urls: [URL], check: @escaping @Sendable (URL) async -> Bool) async -> URL? {
        await withTaskGroup(of: URL?.self) { group in
            for u in urls { group.addTask { await check(u) ? u : nil } }
            for await r in group {
                if let r { group.cancelAll(); return r }
            }
            return nil
        }
    }

    /// Tailscale 走中继（DERP）时冷启动一次请求可达 8 秒，超时太短会把能通的地址判成离线。
    /// race 先通先用，局域网 / 本机成功仍然很快，只有全不通才会等满。
    static let timeout: TimeInterval = 8
    /// 公网隧道：5G 下 DNS + TLS + 经 Cloudflare 回源往返更慢，给更长时间。
    static let publicTimeout: TimeInterval = 20

    /// 公网隧道地址无令牌一律 404，探测要带 Bearer；非公网或空令牌不带。
    static func request(for base: URL, token: String = "") -> URLRequest {
        let limit = PublicTunnel.isPublic(base) ? publicTimeout : timeout
        var req = URLRequest(url: base.appendingPathComponent("manifest.webmanifest"), timeoutInterval: limit)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        if PublicTunnel.isPublic(base), !token.isEmpty {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        return req
    }

    /// 真实探测：GET /manifest.webmanifest，超时见 `timeout`。
    static func check(_ base: URL) async -> Bool {
        let req = request(for: base, token: TunnelTokenKeychain.shared.read())
        guard let (_, resp) = try? await direct.data(for: req),
              let http = resp as? HTTPURLResponse else { return false }
        return (200..<300).contains(http.statusCode)
    }

    /// 不走系统代理：Mac 只在局域网 / Tailscale 上，代理反而连不到（模拟器会继承 Mac 的代理）。
    private static let direct: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.connectionProxyDictionary = [:]
        return URLSession(configuration: c)
    }()

    static let live: @Sendable (URL) async -> Bool = { await ServerProbe.check($0) }

    /// 速度优先：若当前已是私网直连且仍通则保留；若当前是公网隧道，则并发竞速所有候选（谁最快用谁，回家自动切回高速局域网）。
    static func pick(current: URL?, candidates: [URL],
                     check: @escaping @Sendable (URL) async -> Bool = ServerProbe.live) async -> URL? {
        if let current, !PublicTunnel.isPublic(current) {
            async let found = firstReachable(candidates, check: check)
            if await check(current) { return current }
            return await found
        }
        var pool = candidates
        if let current, !pool.contains(where: { LinkPolicy.sameOrigin($0, current) }) {
            pool.append(current)
        }
        return await firstReachable(pool, check: check)
    }
}
