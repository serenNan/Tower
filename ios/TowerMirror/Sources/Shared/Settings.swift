import Foundation
import Combine

/// 用户设置，全部存 UserDefaults。
final class Settings: ObservableObject {
    /// 默认地址：Mac 本机 + 构建时由 Local.xcconfig 的 TOWER_DEFAULT_SERVERS 注入的列表（仓库里无真值，没配则为空，去设置页填）。
    static let defaultCandidates = defaults(plistValue: Bundle.main.object(forInfoDictionaryKey: "TowerDefaultServers"))

    static func defaults(plistValue: Any?) -> [String] { macLocal + configuredServers(plistValue) }

    /// 解析 Info.plist 里空格或逗号分隔的地址；非字符串、空串、未展开的 `$(...)` 都按空处理。
    static func configuredServers(_ raw: Any?) -> [String] {
        guard let raw = raw as? String else { return [] }
        return raw.split(whereSeparator: { $0 == " " || $0 == "," || $0.isNewline })
            .map(String.init)
            .filter { !$0.contains("$(") }
            .compactMap { parse($0)?.absoluteString }
    }

    /// Mac 版跑在服务所在的机器上，本机地址优先。
    private static var macLocal: [String] {
        #if os(macOS) || targetEnvironment(macCatalyst)
        return ["http://127.0.0.1:8792"]
        #else
        return []
        #endif
    }
    private let d: UserDefaults

    /// macOS 顶部菜单栏图标显隐：直接存 UserDefaults，供 `@AppStorage` 实时驱动 `MenuBarExtra`；没写过默认显示。
    static let menuBarEnabledKey = "menuBarEnabled"

    static func menuBarEnabled(in defaults: UserDefaults = .standard) -> Bool {
        defaults.object(forKey: menuBarEnabledKey) as? Bool ?? true
    }

    /// 隔离预览（runtime 覆盖）下不落盘，不改用户真实的菜单栏偏好。
    static func setMenuBarEnabled(_ on: Bool, in defaults: UserDefaults = .standard,
                                  isolated: Bool = Settings.runtimeBase != nil) {
        guard !isolated else { return }
        defaults.set(on, forKey: menuBarEnabledKey)
    }

    @Published var candidates: [String] { didSet {
        // runtime 覆盖期间（隔离预览）任何写入都不落盘，不只是启动那次。
        guard Settings.runtimeBase == nil else { return }
        #if os(iOS)
        Extras.current.serversChanged(candidateURLs)
        #endif
        d.set(candidates, forKey: "candidates")
    } }
    @Published var faceIDEnabled: Bool { didSet { d.set(faceIDEnabled, forKey: "faceID") } }
    /// 公网隧道令牌：只存 Keychain，不进 UserDefaults；隔离预览（runtime 覆盖）下不写。
    @Published var tunnelToken: String { didSet {
        guard Settings.runtimeBase == nil, tunnelToken != oldValue else { return }
        let token = tunnelToken.trimmingCharacters(in: .whitespacesAndNewlines)
        #if os(iOS)
        Extras.current.tokenChanged()
        #endif
        TunnelTokenKeychain.shared.save(token)
    } }
    /// 外观：0 跟随系统 1 浅色 2 深色
    @Published var appearance: Int { didSet { d.set(appearance, forKey: "appearance") } }

    /// 旧版默认地址（构建时由 Local.xcconfig 的 TOWER_LEGACY_DEFAULT_SERVERS 注入，仓库里为空）；
    /// 装过旧版的人存的恰好是它，启动时换成新默认。没配则不做迁移，已存的地址一律原样保留。
    static let legacyDefaults = configuredServers(Bundle.main.object(forInfoDictionaryKey: "TowerLegacyDefaultServers"))

    static func initialCandidates(saved: [String]?, defaults: [String], legacy: [String]) -> [String] {
        guard let saved = saved else { return defaults }
        return (!legacy.isEmpty && saved == legacy) ? defaults : saved
    }

    /// 受控 runtime 覆盖：只在启动时显式给了地址/路径（`-TOWER_RUNTIME_BASE <url>`、`-TOWER_RUNTIME_PATH <path>`
    /// 或同名环境变量）才生效。用隔离预览测新前端时不持久改用户已存的服务器地址与上次会话。
    static let runtimeBase = value(for: "TOWER_RUNTIME_BASE", overrides: false)
    static let runtimePath = value(for: "TOWER_RUNTIME_PATH", overrides: true)

    /// 启动参数 `-KEY value` 优先，其次同名环境变量；原样返回，不 trim。
    private static func rawValue(for key: String) -> String? {
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "-" + key), args.count > i + 1 { return args[i + 1] }
        return ProcessInfo.processInfo.environment[key]
    }

    private static func value(for key: String, overrides: Bool) -> String? {
        let raw = rawValue(for: key)?.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let raw, !raw.isEmpty, !raw.contains("$(") else { return nil }
        return overrides ? (raw.hasPrefix("/") ? raw : "/" + raw) : parse(raw)?.absoluteString
    }

    init(defaults: UserDefaults = .standard, token: String? = nil) {
        d = defaults
        candidates = Settings.runtimeBase.map { [$0] }
            ?? Settings.initialCandidates(saved: d.stringArray(forKey: "candidates"),
                                          defaults: Settings.defaultCandidates, legacy: Settings.legacyDefaults)
        faceIDEnabled = d.bool(forKey: "faceID")
        tunnelToken = token ?? TunnelTokenKeychain.shared.read()
        appearance = d.integer(forKey: "appearance")
        seedFromLaunch()
    }

    /// 启动参数播种：`-TOWER_SEED_SERVER <地址>` / `-TOWER_SEED_TOKEN <令牌>`（或同名环境变量），
    /// 让 Mac 侧装机后一次性填好公网地址和令牌。空值不改任何已存设置；隔离预览下不播种；令牌不写日志。
    private func seedFromLaunch() {
        guard Settings.runtimeBase == nil else { return }
        if let t = Settings.seedToken(Settings.rawValue(for: "TOWER_SEED_TOKEN")) { tunnelToken = t }
        let seeded = Settings.seedCandidates(current: candidates, seedServer: Settings.rawValue(for: "TOWER_SEED_SERVER"))
        if seeded != candidates { candidates = seeded }
    }

    /// 播种令牌：去首尾空白，空串当没给。
    static func seedToken(_ raw: String?) -> String? {
        let t = raw?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return t.isEmpty ? nil : t
    }

    /// 播种地址：规范化后放到最前（已存在则移前，当前使用的就是第一个）；空/非法原样返回。
    static func seedCandidates(current: [String], seedServer: String?) -> [String] {
        guard let raw = seedServer, !raw.contains("$("), let url = parse(raw) else { return current }
        let s = url.absoluteString
        return [s] + current.filter { $0 != s }
    }

    /// 启动落点：一律会话列表。不记上次停在哪个会话——重开窗口、App 冷启动、换服务器都回列表。
    /// 需要指定启动页时用 `-TOWER_RUNTIME_PATH` / 深链（`AppModel.open(path:)`），吃 runtime 里的值。
    var lastPath: String { Settings.runtimePath ?? "/s" }

    var candidateURLs: [URL] { candidates.compactMap(Settings.parse) }

    static func parse(_ raw: String) -> URL? {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty else { return nil }
        if !s.contains("://") { s = (PublicTunnel.prefersHTTPS(rawHostPort: bareHostPort(s)) ? "https://" : "http://") + s }
        guard let u = URL(string: s), u.host != nil else { return nil }
        return u
    }

    /// 无 scheme 的原始输入里的 host[:port]（去掉路径），用来判断要不要补 https。
    private static func bareHostPort(_ s: String) -> String {
        s.split(separator: "/", maxSplits: 1, omittingEmptySubsequences: false).first.map(String.init) ?? s
    }

    func resetCandidates() { candidates = Settings.defaultCandidates }
}
