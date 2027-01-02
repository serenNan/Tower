import AppKit
import UserNotifications

/// 同一已签名 bundle 的短命辅助模式：不创建 SwiftUI 场景、不激活窗口。
/// 通知排入系统后进程退出，通知仍由系统保管；点击由主 App 的 delegate 接管。
@MainActor
enum MacReminderCommand {
    static func run(arguments: [String]) -> Int32 {
        guard arguments.count == 3 else { return 2 }
        let content = UNMutableNotificationContent()
        let identifier: String
        let receipt: String
        if arguments[1] == "--session-notify", let session = SessionNotification(json: arguments[2]) {
            content.title = session.title
            content.body = session.body
            content.threadIdentifier = session.pane
            content.userInfo = ["towerSessionPane": session.pane]
            identifier = "tower-session-" + session.pane
            receipt = "tower-session-posted:" + session.pane
        } else if arguments[1] == "--reminder-notify", let reminder = ReminderNotification(json: arguments[2]) {
            content.title = reminder.text
            content.subtitle = reminder.subtitle()
            content.userInfo = ["towerReminderID": reminder.id, "path": reminder.path, "at": reminder.at]
            identifier = "tower-reminder-" + reminder.id
            receipt = "tower-reminder-posted:" + reminder.id
        } else { return 2 }
        content.sound = .default
        let request = UNNotificationRequest(identifier: identifier, content: content,
            trigger: UNTimeIntervalNotificationTrigger(timeInterval: 1, repeats: false))
        let application = NSApplication.shared
        application.setActivationPolicy(.prohibited)
        let center = UNUserNotificationCenter.current()
        var result: Int32?
        Task { @MainActor in
            let settings = await center.notificationSettings()
            // 只在用户正常启动主 App 时请求权限；后台任务不弹授权框或阻塞等待人。
            guard [.authorized, .provisional].contains(settings.authorizationStatus) else {
                result = 3
                return
            }
            do {
                try await center.add(request)
                result = 0
            } catch {
                result = 4
            }
        }
        let deadline = Date().addingTimeInterval(7)
        while result == nil && Date() < deadline {
            RunLoop.current.run(until: Date().addingTimeInterval(0.02))
        }
        if result == 0 { print(receipt) }
        return result ?? 5
    }
}
