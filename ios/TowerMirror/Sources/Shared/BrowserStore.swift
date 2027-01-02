import Foundation

struct BrowserFavorite: Codable {
    let url: URL
    let title: String
}

/// 只存浏览器偏好；不读取镜像 token 或网页存储。
final class BrowserStore {
    private let defaults: UserDefaults
    private let urlsKey = "tower.browser.urls"
    private let favoritesKey = "tower.browser.favorites"
    private let widthKey = "tower.browser.width"

    init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    private static let agentPause = "tower.browser.agentPaused.", agentOwner = "tower.browser.agentOwner."
    private static let agentStopped = "tower.browser.agentStop."

    func agentPaused(_ pane: String) -> Bool { defaults.bool(forKey: Self.agentPause + pane) }

    /// 停用是什么时候、怎么来的；老记录没有。
    func agentStop(_ pane: String) -> AgentStop? {
        defaults.data(forKey: Self.agentStopped + pane).flatMap { try? JSONDecoder().decode(AgentStop.self, from: $0) }
    }

    /// 已经停着的再停一次不改原因：用户要知道的是当初怎么停的。
    func pauseAgent(_ paused: Bool, for pane: String, by how: AgentStop.How? = nil, at: Date = .now) {
        if !paused { defaults.removeObject(forKey: Self.agentStopped + pane) }
        else if let how, !agentPaused(pane), let data = try? JSONEncoder().encode(AgentStop(at: at, how: how)) {
            defaults.set(data, forKey: Self.agentStopped + pane)
        }
        defaults.set(paused, forKey: Self.agentPause + pane)
    }

    /// 会话接手一个窗口。窗口里留着上一个会话的网页就先停用，等用户点头；没有网页就没什么可接手的，不用问。
    func bindAgent(_ owner: String, for pane: String, keepsPages: @autoclosure () -> Bool) {
        let previous = defaults.string(forKey: Self.agentOwner + pane)
        guard previous != owner else { return }
        if previous != nil, keepsPages() { pauseAgent(true, for: pane, by: .session) }
        defaults.set(owner, forKey: Self.agentOwner + pane)
    }

    /// 窗口没了，会话号不再留；用户停用过的留着，免得名单一时不全就给放开。
    func forgetAgents(where gone: (String) -> Bool) {
        for (key, value) in defaults.dictionaryRepresentation() where value as? Bool != true {
            for prefix in [Self.agentPause, Self.agentOwner] where key.hasPrefix(prefix) && gone(String(key.dropFirst(prefix.count))) {
                defaults.removeObject(forKey: key)
            }
        }
    }

    func url(for pane: String) -> URL? {
        guard !pane.isEmpty, let text = defaults.dictionary(forKey: urlsKey)?[pane] as? String else { return nil }
        return BrowserURL.webURL(text)
    }

    func remember(_ url: URL, for pane: String) {
        guard !pane.isEmpty, BrowserURL.webURL(url.absoluteString) != nil else { return }
        var urls = defaults.dictionary(forKey: urlsKey) as? [String: String] ?? [:]
        urls[pane] = url.absoluteString
        defaults.set(urls, forKey: urlsKey)
    }

    var width: Double {
        get {
            let value = defaults.double(forKey: widthKey)
            return value.isFinite && value >= 160 ? value : 480
        }
        set { if newValue.isFinite { defaults.set(max(160, newValue), forKey: widthKey) } }
    }

    var favorites: [BrowserFavorite] { favorites(for: nil) }

    private func favoritesKey(for company: String?) -> String {
        company.map { favoritesKey + ".company." + $0 } ?? favoritesKey
    }

    func favorites(for company: String?) -> [BrowserFavorite] {
        guard let data = defaults.data(forKey: favoritesKey(for: company)),
              let items = try? JSONDecoder().decode([BrowserFavorite].self, from: data) else { return [] }
        return items.filter { BrowserURL.webURL($0.url.absoluteString) != nil }
    }

    func addFavorite(_ url: URL, title: String?, company: String? = nil) {
        guard BrowserURL.webURL(url.absoluteString) != nil else { return }
        var items = favorites(for: company)
        guard !items.contains(where: { $0.url == url }) else { return }
        items.append(BrowserFavorite(url: url, title: title.flatMap { $0.isEmpty ? nil : $0 } ?? url.host ?? url.absoluteString))
        save(items, company: company)
    }

    func removeFavorite(_ url: URL, company: String? = nil) {
        save(favorites(for: company).filter { $0.url != url }, company: company)
    }

    private func save(_ items: [BrowserFavorite], company: String?) {
        guard let data = try? JSONEncoder().encode(items) else { return }
        defaults.set(data, forKey: favoritesKey(for: company))
    }
}

struct ChromeBookmarkNode: Decodable {
    let id: String
    let title: String
    let url: String?
    let children: [ChromeBookmarkNode]?
}
