import Foundation

struct BrowserTabState: Codable, Equatable, Identifiable {
    let id: UUID
    var url: URL?
    var title: String
    var zoom: Double

    init(id: UUID = UUID(), url: URL? = nil, title: String = "", zoom: Double = 1) {
        self.id = id
        self.url = url
        self.title = title
        self.zoom = zoom.isFinite && zoom > 0 ? zoom : 1
    }
}

/// 组内始终至少一个标签，选中项始终属于该组；只持久化网页地址，不保存凭据。
struct BrowserTabGroup: Codable, Equatable {
    private(set) var tabs: [BrowserTabState]
    private(set) var selectedID: UUID
    var current: BrowserTabState { tabs.first { $0.id == selectedID }! }

    init(tabs: [BrowserTabState] = [BrowserTabState()], selectedID: UUID? = nil) {
        var seen = Set<UUID>()
        let valid = tabs.filter {
            ($0.url == nil || BrowserURL.webURL($0.url!.absoluteString) != nil) && seen.insert($0.id).inserted
        }.map { BrowserTabState(id: $0.id, url: $0.url, title: $0.title, zoom: $0.zoom) }
        let normalized = valid.isEmpty ? [BrowserTabState()] : valid
        self.tabs = normalized
        self.selectedID = selectedID.flatMap { id in normalized.contains { $0.id == id } ? id : nil } ?? normalized[0].id
    }

    @discardableResult
    mutating func add(url: URL? = nil, title: String = "", select: Bool = true) -> UUID {
        let tab = BrowserTabState(url: url.flatMap { BrowserURL.webURL($0.absoluteString) }, title: title)
        tabs.append(tab)
        if select { selectedID = tab.id }
        return tab.id
    }

    mutating func select(_ id: UUID) {
        if tabs.contains(where: { $0.id == id }) { selectedID = id }
    }

    mutating func close(_ id: UUID) {
        guard let index = tabs.firstIndex(where: { $0.id == id }) else { return }
        tabs.remove(at: index)
        if tabs.isEmpty { tabs = [BrowserTabState()]; selectedID = tabs[0].id }
        else if selectedID == id { selectedID = tabs[min(index, tabs.count - 1)].id }
    }

    mutating func cycle(_ offset: Int) {
        let index = tabs.firstIndex { $0.id == selectedID } ?? 0
        selectedID = tabs[(index + offset % tabs.count + tabs.count) % tabs.count].id
    }

    /// nil 表示保留原字段；关闭最后一页/新增标签负责建立空白页。
    mutating func update(_ id: UUID, url: URL? = nil, title: String? = nil, zoom: Double? = nil) {
        guard let index = tabs.firstIndex(where: { $0.id == id }) else { return }
        if let url, BrowserURL.webURL(url.absoluteString) != nil { tabs[index].url = url }
        if let title { tabs[index].title = title }
        if let zoom, zoom.isFinite, zoom > 0 { tabs[index].zoom = zoom }
    }

    mutating func clearURL(_ id: UUID) {
        guard let index = tabs.firstIndex(where: { $0.id == id }) else { return }
        tabs[index].url = nil
    }

    private enum CodingKeys: String, CodingKey { case tabs, selectedID }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        self.init(tabs: try values.decodeIfPresent([BrowserTabState].self, forKey: .tabs) ?? [],
                  selectedID: try values.decodeIfPresent(UUID.self, forKey: .selectedID))
    }
}
