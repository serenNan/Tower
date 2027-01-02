import Foundation

/// 容错取字段：服务端不同版本可能给字符串、数字或干脆没这个键，缺了都给空串，不让整份 JSON 解不出来。
extension KeyedDecodingContainer {
    func menuBarString(_ key: Key) -> String {
        if let s = try? decodeIfPresent(String.self, forKey: key) { return s ?? "" }
        if let n = try? decodeIfPresent(Int.self, forKey: key) { return String(n) }
        return ""
    }

    func menuBarInt(_ key: Key) -> Int? {
        if let n = try? decodeIfPresent(Int.self, forKey: key) { return n }
        if let s = try? decodeIfPresent(String.self, forKey: key) { return Int(s ?? "") }
        return nil
    }
}

/// 会话归属：工作 / 个人（跟网页版「工作 / 个人」胶囊同一口径）。
enum MenuBarHub: String, CaseIterable, Equatable {
    case work, personal

    var label: String { self == .work ? "工作" : "个人" }
}

/// 顶栏三个胶囊的筛选维度。
enum MenuBarHubFilter: String, CaseIterable {
    case all, work, personal

    var label: String {
        switch self {
        case .all: return "全部"
        case .work: return "工作"
        case .personal: return "个人"
        }
    }

    func count(_ counts: MenuBarCounts) -> Int {
        switch self {
        case .all: return counts.all
        case .work: return counts.work
        case .personal: return counts.personal
        }
    }
}

/// `/waitlist/m` 的一条「待你指示」（服务端 `items[]`）。
struct MenuBarWaitItem: Equatable, Identifiable {
    enum Urgency: String, CaseIterable, Equatable {
        case urgent, normal, later

        var label: String {
            switch self {
            case .urgent: return "急"
            case .normal: return "普通"
            case .later: return "稍后"
            }
        }
    }

    let id: String        // 台账编号，没登记台账的线是空串
    let pane: String      // 会话身份
    let target: String    // 点开跳到哪个会话（被弹框卡住时是弹框那个 pane）
    let title: String     // 服务端 name，一般自带「#11 标题」
    let summary: String   // 一行灰色摘要
    let age: String       // 「7 分钟 / 刚停 / 5 小时 / 弹框待点」
    let urgency: Urgency
    let hub: MenuBarHub

    var identity: String { pane.isEmpty ? target + "|" + title : pane }

    /// 上行标题：服务端 name 一般自带编号，没带就补上，避免跟单独画的编号重复。
    var displayTitle: String {
        if title.isEmpty { return id.isEmpty ? pane : "#\(id)" }
        if !id.isEmpty, !title.hasPrefix("#") { return "#\(id) \(title)" }
        return title
    }

    /// 跳到对应会话页的内部路径，兼容 `DeepLink.allowed`。
    var routePath: String { MenuBarWaitItem.routePath(target) }

    static func routePath(_ pane: String) -> String {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-._~"))
        let encoded = pane.addingPercentEncoding(withAllowedCharacters: allowed) ?? pane
        return "/s/\(encoded)"
    }
}

extension MenuBarWaitItem: Decodable {
    private enum CodingKeys: String, CodingKey {
        case id, pane, target, title, summary, age, urgency, hub
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.menuBarString(.id)
        pane = c.menuBarString(.pane)
        let target = c.menuBarString(.target)
        self.target = target.isEmpty ? pane : target
        title = c.menuBarString(.title)
        summary = c.menuBarString(.summary)
        age = c.menuBarString(.age)
        urgency = Urgency(rawValue: c.menuBarString(.urgency)) ?? .normal
        hub = MenuBarHub(rawValue: c.menuBarString(.hub)) ?? .work
    }
}

/// 顶栏胶囊条数（服务端 `counts`）。
struct MenuBarCounts: Equatable {
    let all: Int
    let work: Int
    let personal: Int

    static let zero = MenuBarCounts(all: 0, work: 0, personal: 0)

    init(all: Int, work: Int, personal: Int) {
        self.all = all
        self.work = work
        self.personal = personal
    }

    /// 老服务没给 counts 时按 items 现算。
    init(items: [MenuBarWaitItem]) {
        work = items.filter { $0.hub == .work }.count
        all = items.count
        personal = all - work
    }
}

extension MenuBarCounts: Decodable {
    private enum CodingKeys: String, CodingKey { case all, work, personal }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        all = c.menuBarInt(.all) ?? 0
        work = c.menuBarInt(.work) ?? 0
        personal = c.menuBarInt(.personal) ?? 0
    }
}

/// `/waitlist/m` 的回包：新增的结构化字段全按可选解，老字段（waitlist/wlcount/wlhot/wlidle）照旧在，
/// 老服务不返回 items/counts/running 时这里也只是拿到 nil，不抛错。
struct MenuBarWaitlistPayload: Decodable {
    let items: [MenuBarWaitItem]?
    let counts: MenuBarCounts?
    let running: Int?
    let wlcount: String  // 老字段：件数（字符串，没有待拍为空）

    private enum CodingKeys: String, CodingKey { case items, counts, running, wlcount }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        items = (try? c.decodeIfPresent([MenuBarWaitItem].self, forKey: .items)) ?? nil
        counts = (try? c.decodeIfPresent(MenuBarCounts.self, forKey: .counts)) ?? nil
        running = c.menuBarInt(.running)
        wlcount = c.menuBarString(.wlcount)
    }

    /// 服务端是否已经在给结构化字段（判断要不要走旧服务兜底）。
    var structured: Bool { items != nil || counts != nil || running != nil }
}

/// 菜单栏一次刷新后的聚合快照（纯值类型，方便单元测试）。
struct MenuBarSnapshot: Equatable {
    struct Group: Equatable {
        let urgency: MenuBarWaitItem.Urgency
        let items: [MenuBarWaitItem]
    }

    let items: [MenuBarWaitItem]
    let counts: MenuBarCounts
    let running: Int?
    /// 旧服务只给 wlcount 时用它当待拍条数。
    let waitingFallback: Int
    /// 服务端是否已返回结构化字段；false 时列表为空、只有数字可用。
    let structured: Bool

    init(items: [MenuBarWaitItem] = [], counts: MenuBarCounts? = nil, running: Int? = nil,
         waitingFallback: Int = 0, structured: Bool = true) {
        self.items = items
        self.counts = counts ?? MenuBarCounts(items: items)
        self.running = running
        self.waitingFallback = waitingFallback
        self.structured = structured
    }

    var waiting: Int { structured ? counts.all : waitingFallback }
    var hasWaiting: Bool { waiting > 0 }

    /// 顶部菜单栏极简文字：只在有在跑会话时显示纯数字，0 在跑时留空（仅显图标）。
    var barText: String? {
        guard let running, running > 0 else { return nil }
        return "\(running)"
    }

    func filtered(_ hub: MenuBarHubFilter) -> [MenuBarWaitItem] {
        switch hub {
        case .all: return items
        case .work: return items.filter { $0.hub == .work }
        case .personal: return items.filter { $0.hub == .personal }
        }
    }

    /// 按紧急程度分组（急 / 普通 / 稍后），空组不出。
    func groups(_ hub: MenuBarHubFilter) -> [Group] {
        let rows = filtered(hub)
        return MenuBarWaitItem.Urgency.allCases.compactMap { urgency in
            let hit = rows.filter { $0.urgency == urgency }
            return hit.isEmpty ? nil : Group(urgency: urgency, items: hit)
        }
    }
}

/// 旧服务的 `/palette/m` 一行：`/waitlist/m` 还没给 running 时用它补一个在跑数。
private struct MenuBarLegacySession: Decodable {
    let status: String
    let color: String

    private enum CodingKeys: String, CodingKey { case status, color }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        status = c.menuBarString(.status)
        color = c.menuBarString(.color)
    }

    var isRunning: Bool { color == "var(--run)" || status == "在跑" || status == "后台运行中" }
}

/// Mac 右上角菜单栏实时状态存储：定时拉 `/waitlist/m`（结构化列表 + 在跑数），直连本机不走系统代理。
@MainActor
final class MacMenuBarStore: ObservableObject {
    typealias Fetcher = @Sendable (URLRequest) async throws -> Data

    @Published private(set) var snapshot: MenuBarSnapshot?
    @Published private(set) var isOnline = false

    static let defaultLocalURL = URL(string: "http://127.0.0.1:8792")!
    static let pollInterval: Duration = .seconds(5)
    /// 连续失败达到该次数才切离线图标，避免本机短暂卡顿或超时闪烁「无信号」。
    static let offlineFailureThreshold = 3

    private let fetcher: Fetcher
    private let pollGate: @MainActor () -> Bool
    private var pollTask: Task<Void, Never>?
    private weak var pollModel: AppModel?
    private var lastGate = true
    private var consecutiveFailures = 0
    private var defaultsObserver: NSObjectProtocol?

    /// 菜单栏图标关着时没人看这份数据，后台轮询跳过网络请求。
    init(fetcher: @escaping Fetcher = MacMenuBarStore.liveFetch,
         pollGate: @escaping @MainActor () -> Bool = { Settings.menuBarEnabled() }) {
        self.fetcher = fetcher
        self.pollGate = pollGate
    }

    deinit {
        pollTask?.cancel()
        if let defaultsObserver { NotificationCenter.default.removeObserver(defaultsObserver) }
    }

    var barNumber: String? {
        guard isOnline else { return nil }
        return snapshot?.barText
    }

    var hasWaitingDot: Bool {
        isOnline && (snapshot?.hasWaiting ?? false)
    }

    /// 幂等启动后台轮询；不依赖窗口或 MenuBarExtra label 的 `.task` 生命周期。
    func start(model: AppModel) {
        guard pollTask == nil else { return }
        pollModel = model
        observeDefaults()
        pollTask = Task { [weak self, weak model] in
            while !Task.isCancelled {
                guard let self, let model else { return }
                let base = model.serverURL ?? Self.defaultLocalURL
                let token = model.settings.tunnelToken
                await self.pollTick(base: base, token: token)
                try? await Task.sleep(for: Self.pollInterval)
            }
        }
    }

    /// 菜单栏开关从任一入口（设置页、菜单、浮层）改动都落在 UserDefaults，统一在这里捕获。
    func observeDefaults() {
        guard defaultsObserver == nil else { return }
        // 不能用 queue: .main：后台写偏好时会同步等主线程，而主线程可能正等这次写入（清理标签），两边死锁。
        defaultsObserver = NotificationCenter.default.addObserver(
            forName: UserDefaults.didChangeNotification, object: nil, queue: nil
        ) { [weak self] _ in
            Task { @MainActor in _ = self?.reevaluateGate() }
        }
    }

    /// 一次轮询：没人看（菜单栏关着）就不发请求。
    func pollTick(base: URL, token: String = "") async {
        let on = pollGate()
        lastGate = on
        guard on else { return }
        await refresh(base: base, token: token)
    }

    /// 开关变化后调用：由「不轮询」变回「轮询」时立刻重启轮询（马上刷一次），返回是否发生了恢复。
    @discardableResult
    func reevaluateGate() -> Bool {
        let on = pollGate()
        defer { lastGate = on }
        guard on, !lastGate else { return false }
        kick()
        return true
    }

    /// 立刻刷新一次并重新计时：取消当前轮询等待，重启循环。
    func kick() {
        guard let model = pollModel else { return }
        pollTask?.cancel()
        pollTask = nil
        start(model: model)
    }

    func refresh(base: URL, token: String = "") async {
        do {
            let data = try await fetcher(Self.request(base: base, path: "waitlist/m", token: token))
            let payload = try JSONDecoder().decode(MenuBarWaitlistPayload.self, from: data)
            let items = payload.items ?? []
            // 旧服务（8792 没重启）还没有 running 字段：退回 /palette/m 只数在跑，列表空着不崩。
            var running = payload.running
            if running == nil { running = (try? await legacyRunning(base: base, token: token)) ?? nil }
            snapshot = MenuBarSnapshot(items: items, counts: payload.counts, running: running,
                                       waitingFallback: Int(payload.wlcount) ?? 0,
                                       structured: payload.structured)
            consecutiveFailures = 0
            isOnline = true
        } catch {
            consecutiveFailures += 1
            if consecutiveFailures >= Self.offlineFailureThreshold {
                isOnline = false
            }
        }
    }

    /// 旧服务兜底：`/palette/m` 里在跑会话的条数；拿不到给 nil，不影响主流程。
    private func legacyRunning(base: URL, token: String) async throws -> Int? {
        let data = try await fetcher(Self.request(base: base, path: "palette/m", token: token))
        let rows = try JSONDecoder().decode([MenuBarLegacySession].self, from: data)
        return rows.filter(\.isRunning).count
    }

    static func request(base: URL, path: String, token: String) -> URLRequest {
        var req = URLRequest(url: base.appendingPathComponent(path), timeoutInterval: 6)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        if PublicTunnel.isPublic(base), !token.isEmpty {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        return req
    }

    private static let directSession: URLSession = {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.connectionProxyDictionary = [:]
        cfg.timeoutIntervalForRequest = 6
        cfg.timeoutIntervalForResource = 8
        return URLSession(configuration: cfg)
    }()

    static func liveFetch(_ req: URLRequest) async throws -> Data {
        let (data, resp) = try await directSession.data(for: req)
        guard let http = resp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            throw URLError(.badServerResponse)
        }
        return data
    }
}
