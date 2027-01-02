import Foundation
import Network
import SwiftUI
import WebKit

/// 全局状态：当前地址、连接状态、断线重连、Face ID 锁。
@MainActor
final class AppModel: ObservableObject {
    enum State { case connecting, online, offline }

    let settings: Settings
    @Published var state: State = .connecting {
        didSet { state == .offline ? startOfflineRetry() : stopOfflineRetry() }
    }
    @Published var serverURL: URL?
    @Published var reconnecting = false
    @Published var reloadTick = 0
    @Published var showSettings = false
    #if os(macOS)
    @Published var shortcutKeys: [String: [String]] = [:]
    @Published var recordingShortcut = false
    #endif
    @Published var locked = false
    var pageLoaded = false
    /// 从后台回来、还没安顿好：该不该上锁、要不要重载都还没定。这时网页还是旧的，别替用户在上面开麦克风。
    @Published var arriving = false
    private var pendingPath: String?

    private var backgroundedAt: Date?
    private var probing = 0
    private var reloading = false           // 回来时叫了重载，新页面还没出来
    private var reconnectTask: Task<Void, Never>?
    private var offlineRetryTask: Task<Void, Never>?
    static let offlineRetryInterval: Duration = .seconds(10)
    private var unlocking = false
    private let monitor = NWPathMonitor()

    /// 当前 App 实例（系统在后台叫醒 App 时没有界面，靠它拿地址列表与选中服务器）。
    static weak var current: AppModel?

    init(settings: Settings = Settings(), startServices: Bool = true) {
        self.settings = settings
        guard startServices else { return }
        Self.current = self
        locked = settings.faceIDEnabled
        monitor.pathUpdateHandler = { [weak self] path in
            guard path.status != .satisfied else { return }
            Task { @MainActor in self?.connectionLost() }
        }
        monitor.start(queue: .main)
        Task { await connect(); if locked { await unlock() } }
    }

    // MARK: 地址

    private func probe() async -> URL? {
        let candidates = settings.candidateURLs
        let current = serverURL.flatMap { candidates.contains($0) ? $0 : nil }
        return await ServerProbe.pick(current: current, candidates: candidates)
    }

    func connect() async {
        if serverURL == nil { state = .connecting }
        if let u = await probe() {
            if serverURL != u { serverURL = u }
            state = .online
        } else {
            serverURL = nil
            state = .offline
        }
    }

    /// 离线后每 10 秒静默重探一次（不闪「连接中」）；后台时停，回前台由 foreground() 重新触发。
    private func startOfflineRetry() {
        guard offlineRetryTask == nil else { return }
        offlineRetryTask = Task {
            while !Task.isCancelled {
                try? await Task.sleep(for: Self.offlineRetryInterval)
                if Task.isCancelled { return }
                if let u = await probe(), !Task.isCancelled {
                    serverURL = u
                    state = .online
                    return
                }
            }
        }
    }

    private func stopOfflineRetry() {
        offlineRetryTask?.cancel()
        offlineRetryTask = nil
    }

    // MARK: 深链

    /// 通知点开的 towermirror:// 路径。先存着，网页控制器在 sync 里取走加载；冷启动时等地址探测完才会创建网页，
    /// 地址还没就绪（`serverURL == nil`）也照样存，不丢跳转。
    func open(path: String) {
        pendingPath = path
        reloadTick += 1
    }

    func takePendingPath() -> String? { defer { pendingPath = nil }; return pendingPath }

    // MARK: 断线

    /// 网页请求失败或系统网络断开时调用。
    func connectionLost() {
        guard state == .online else { return }
        guard pageLoaded else { state = .offline; serverURL = nil; return }
        guard reconnectTask == nil else { return }
        reconnecting = true
        reconnectTask = Task {
            while !Task.isCancelled {
                if let u = await ServerProbe.firstReachable(settings.candidateURLs, check: ServerProbe.live) {
                    serverURL = u
                    reloadTick += 1
                    reconnecting = false
                    reconnectTask = nil
                    return
                }
                try? await Task.sleep(for: .seconds(3))
            }
        }
    }

    /// 新页面出来了。还在后台时换的页不算：回来后要不要上锁还没定。
    func pageArrived() {
        reloading = false
        if backgroundedAt == nil { arriving = false }
    }

    // MARK: 前后台

    func scenePhaseChanged(_ phase: ScenePhase, at now: Date = Date()) {
        switch phase {
        case .background:
            backgroundedAt = now
            arriving = true
            stopOfflineRetry()
            #if os(iOS)
            Extras.current.enteredBackground()
            #endif
        case .active:
            let away = backgroundedAt.map { Date().timeIntervalSince($0) } ?? 0
            backgroundedAt = nil
            if settings.faceIDEnabled && away > 300 { locked = true }
            if locked { Task { await unlock() } }
            Task { await foreground(away: away) }
        default: break
        }
    }

    private func foreground(away: TimeInterval) async {
        switch state {
        case .connecting: return
        case .offline: await connect()
        case .online:
            guard reconnectTask == nil else { return }
            let before = serverURL
            probing += 1
            let found = await probe()
            probing -= 1
            guard let u = found else { connectionLost(); return }
            if u != before { reloading = true; serverURL = u } else if away > 30 {
                #if os(iOS)
                if (try? ShareInbox.shared().pending().isEmpty) == false { settle(); return }
                #endif
                reloading = true
                reloadTick += 1
            } else { settle() }       // 其余几条路都会换一页，新页面出来才算安顿好
        }
    }

    /// 不用换页：没有别的一趟还在查、要重载，才算安顿好。
    private func settle() { if !reloading, probing == 0 { arriving = false } }

    func unlock() async {
        guard locked, !unlocking else { return }
        unlocking = true
        if await BiometricLock.authenticate() { locked = false }
        unlocking = false
    }

    func clearCache() async {
        let types: Set<String> = [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache]
        await WKWebsiteDataStore.default().removeData(ofTypes: types, modifiedSince: .distantPast)
        reloadTick += 1
    }
}
