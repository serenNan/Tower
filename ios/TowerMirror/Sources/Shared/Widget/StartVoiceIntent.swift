#if os(iOS)
import AppIntents
import Foundation

/// 按了锁屏按钮、侧边按钮以后记着这件事：网页还没好、App 上着锁，就等好了再听；过了一分钟不算数。叫过一次就完，之后换页不再开麦克风。
struct VoiceWish {
    static let patience: TimeInterval = 60
    private var until: Date?

    mutating func make(at now: Date = Date()) { until = now.addingTimeInterval(Self.patience) }

    /// 该叫网页听了就返回这件事到什么时候为止，并且不再记着。
    mutating func take(at now: Date = Date()) -> Date? {
        defer { until = nil }
        return until.flatMap { now < $0 ? $0 : nil }
    }
}

/// 锁屏、控制中心、侧边按钮、快捷指令共用：打开 App 就开始听。锁着屏时系统先认出本人才会打开 App。
struct StartVoiceIntent: AppIntent {
    static let title: LocalizedStringResource = "跟语音助手说话"
    static let description = IntentDescription("打开 Tower，马上开始听你说话。")
    static let openAppWhenRun = true
    @MainActor static var wish = VoiceWish()
    /// 网页已经在眼前时由语音那边填上；冷启动时还没有，等页面出来再看 wish。
    @MainActor static var go: (() -> Void)?

    @MainActor func perform() async throws -> some IntentResult {
        Self.wish.make()
        Self.go?()
        return .result()
    }
}
#endif
