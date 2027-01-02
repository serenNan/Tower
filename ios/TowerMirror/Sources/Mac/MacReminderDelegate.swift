import AppKit
import Combine
import UserNotifications

@MainActor
final class MacReminderDelegate: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    private static weak var model: AppModel?
    static weak var mainController: MacWebController?
    private static var pendingPath: String?
    /// 由 App 层绑定的 `openWindow(id: "main")`，主窗口关着时用它重开。
    static var mainWindowOpener: (() -> Void)?

    override init() {
        super.init()
        // 尽早绑定，包含由通知触发的冷启动。
        UNUserNotificationCenter.current().delegate = self
    }

    // 关闭主窗口后保持常驻，继续处理通知、提醒和深链。
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        PhoneBookmarks.start()
        let center = UNUserNotificationCenter.current()
        center.getNotificationSettings { settings in
            NSLog("Tower notification authorization status=%ld", settings.authorizationStatus.rawValue)
            if settings.authorizationStatus == .notDetermined {
                UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { granted, error in
                    NSLog("Tower notification authorization granted=%d error=%@", granted,
                          error?.localizedDescription ?? "none")
                }
            }
        }
    }

    static func bind(_ model: AppModel) {
        self.model = model
        if let path = pendingPath {
            pendingPath = nil
            model.open(path: path)
        }
    }

    /// 深链统一入口：先确保主窗存在并前置，再把路径交给 model。
    static func route(path: String) {
        guard DeepLink.allowed(path) else { return }
        show(path: path)
    }

    /// 自家网页（语音小球）要打开的页面：路径由调用方核对过，不受外部深链那份白名单限制。
    static func show(path: String) {
        mainWindowOpener?()
        if let model { model.open(path: path) }
        else { pendingPath = path }
        NSApplication.shared.activate(ignoringOtherApps: true)
    }

    /// URL 由 app 层接收后转到主窗（`Window` 单例下由这里统一处理）。
    func application(_ application: NSApplication, open urls: [URL]) {
        for url in urls {
            if let path = DeepLink.path(from: url) { Self.route(path: path) }
        }
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse, withCompletionHandler completionHandler: @escaping () -> Void) {
        let info = response.notification.request.content.userInfo
        if response.actionIdentifier == UNNotificationDefaultActionIdentifier,
           let pane = info["towerSessionPane"] as? String, let path = SessionNotification.path(pane) {
            Task { @MainActor in
                Self.route(path: path)
                completionHandler()
            }
            return
        }
        guard response.actionIdentifier == UNNotificationDefaultActionIdentifier,
              let id = info["towerReminderID"] as? String, let path = info["path"] as? String,
              let at = (info["at"] as? NSNumber)?.doubleValue,
              let destination = ReminderNotification.clickPath(path: path, id: id, at: at) else {
            completionHandler()
            return
        }
        Task { @MainActor in
            Self.route(path: destination)
            completionHandler()
        }
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        let info = notification.request.content.userInfo
        let session = info["towerSessionPane"] is String && info["towerReminderID"] == nil
        Task { @MainActor in
            // 网页真有通知列表才静默；页面没加载好、旧版网页或无导航的页面照常弹横幅，避免两头都不提示。
            if session, NSApp.isActive, let webView = Self.mainController?.webView,
               webView.window?.isKeyWindow == true,
               (try? await webView.evaluateJavaScript("!!document.querySelector('.ni-bell')")) as? Bool == true {
                completionHandler([])
            } else {
                completionHandler([.banner, .sound, .list])
            }
        }
    }
}

/// 设置页读取系统真实状态；不重复申请已决定的权限，不让旧查询覆盖申请结果。
@MainActor
final class MacNotificationPermission: ObservableObject {
    @Published private(set) var status: UNAuthorizationStatus?
    @Published private(set) var isRequesting = false
    @Published private(set) var errorMessage: String?
    private var refreshID = 0
    private let getStatus: @MainActor () async -> UNAuthorizationStatus
    private let requestAuthorization: @MainActor () async throws -> Bool

    init(getStatus: @escaping @MainActor () async -> UNAuthorizationStatus = {
        await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
    }, requestAuthorization: @escaping @MainActor () async throws -> Bool = {
        try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
    }) {
        self.getStatus = getStatus
        self.requestAuthorization = requestAuthorization
    }

    func refresh() async {
        guard !isRequesting else { return }
        refreshID += 1
        let id = refreshID
        let current = await getStatus()
        guard id == refreshID, !isRequesting else { return }
        status = current
        if current == .authorized || current == .provisional { errorMessage = nil }
    }

    func request() async {
        guard !isRequesting else { return }
        isRequesting = true
        refreshID += 1
        errorMessage = nil
        defer { isRequesting = false }
        status = await getStatus()
        guard status == .notDetermined else { return }
        do {
            let granted = try await requestAuthorization()
            if !granted {
                errorMessage = "系统未授予通知权限，请在系统设置中查看。"
            }
        } catch {
            errorMessage = "申请通知权限失败：\(error.localizedDescription)"
            NSLog("Tower notification authorization error=%@", error.localizedDescription)
        }
        status = await getStatus()
    }

    var statusText: String {
        switch status {
        case nil: return "正在读取…"
        case .notDetermined: return "尚未申请"
        case .denied: return "已关闭"
        case .authorized, .provisional: return "已允许"
        default: return "请查看系统设置"
        }
    }

    func openSettings() {
        let url = URL(string: "x-apple.systempreferences:com.apple.Notifications-Settings.extension")!
        if !NSWorkspace.shared.open(url) {
            errorMessage = "无法打开系统设置，请手动进入「系统设置 → 通知 → Tower」。"
        }
    }
}
