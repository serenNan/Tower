import Foundation

/// 一家公司的登录空间里，从 Chrome 带哪些、清掉哪些。按网站整份取舍，不把两次登录混在一起。
struct LoginPlan {
    struct Site { let write: [SiteCookie], clear: [SiteCookie] }
    private(set) var sites: [String: Site] = [:]
    var write: [SiteCookie] { sites.values.flatMap(\.write) }

    /// 要清掉的旧条目。没写全的网站不清：清了就两头都没有了。
    func clear(except missed: Set<String> = []) -> [SiteCookie] { sites.filter { !missed.contains($0.key) }.flatMap(\.value.clear) }

    init(chrome: [SiteCookie], tower: [SiteCookie]) {
        // 谁给整个网站发过登录，谁就是一个网站；同一网站的各个下级主机算在一起。
        let roots = Set((chrome + tower).filter { $0.host.hasPrefix(".") }.map(\.bareHost))
        func site(_ cookie: SiteCookie) -> String {
            let parts = cookie.bareHost.split(separator: ".")
            return (1...max(1, parts.count)).lazy.map { parts.suffix($0).joined(separator: ".") }.first(where: roots.contains) ?? cookie.bareHost
        }
        let mine = Dictionary(grouping: tower.filter { !Self.bound($0.name) }, by: site)
        for (name, cookies) in Dictionary(grouping: chrome.filter { !Self.bound($0.name) }, by: site) {
            let old = mine[name] ?? []
            // 网页脚本读不到的那种，多半就是登录凭证。只有 Tower 这边多出来，说明用户在 Tower 里登过而 Chrome 里没有，整份留着。
            let here = Set(old.filter(\.httpOnly).map(\.name)), there = Set(cookies.filter(\.httpOnly).map(\.name))
            if !here.isSubset(of: there), there.isSubset(of: here) { continue }
            let keys = Set(cookies.map(\.key))
            sites[name] = Site(write: cookies, clear: old.filter { !keys.contains($0.key) })
        }
    }

    /// 写完再读回来，哪些网站有没写进去的。
    func missed(in now: [SiteCookie]) -> Set<String> {
        let kept = Dictionary(now.map { ($0.key, $0.value) }) { $1 }
        return Set(sites.filter { $1.write.contains { kept[$0.key] != $0.value } }.keys)
    }

    /// 没写全、或者旧的没清掉，都算这个网站没带全。
    func short(of now: [SiteCookie]) -> [String] {
        let kept = Set(now.map(\.key))
        return missed(in: now).union(sites.filter { $1.clear.contains { kept.contains($0.key) } }.keys).sorted()
    }

    /// 绑着原来那个浏览器的，带过来反而坏事：防爬虫发的通行记录，换了浏览器会被当成偷来的；Google 这几条会让整份登录作废。
    private static func bound(_ name: String) -> Bool {
        boundNames.contains(name) || boundPrefixes.contains { name.hasPrefix($0) }
    }
    private static let boundNames: Set = ["cf_clearance", "__cf_bm", "_cfuvid", "_abck", "ak_bmsc", "datadome", "reese84", "aws-waf-token",
                                          "SIDCC", "__Secure-1PSIDCC", "__Secure-3PSIDCC", "__Secure-STRP", "AEC"]
    private static let boundPrefixes = ["bm_", "visid_incap_", "incap_ses_", "nlbi_", "_px"]
}
