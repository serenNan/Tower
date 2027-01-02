import UIKit

/// 震动，1 秒内不重复。
@MainActor
enum Haptics {
    private static var last = Date.distantPast

    static func fire(_ style: String) {
        let now = Date()
        #if targetEnvironment(macCatalyst)
        return  // Mac 没有触觉反馈
        #else
        guard now.timeIntervalSince(last) >= 1 else { return }
        last = now
        switch style {
        case "success": UINotificationFeedbackGenerator().notificationOccurred(.success)
        case "warning": UINotificationFeedbackGenerator().notificationOccurred(.warning)
        default: UIImpactFeedbackGenerator(style: .light).impactOccurred()
        }
        #endif
    }
}
