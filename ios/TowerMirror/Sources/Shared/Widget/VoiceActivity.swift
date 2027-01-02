#if os(iOS)
import ActivityKit
import AppIntents
import Foundation

/// 语音在后台听着时，灵动岛和锁屏卡显示什么。
struct VoiceActivity: ActivityAttributes {
    enum Phase: String, Codable, CaseIterable {
        case listening, hearing, standby, thinking, speaking, muted, lost, over

        /// 网页的状态名；hearing 是用户正说着话，光球跟着声音胀缩；开麦算在听，听写算在想。
        init(web: String) {
            switch web {
            case "hearing": self = .hearing
            case "standby": self = .standby
            case "recognizing", "thinking": self = .thinking
            case "speaking": self = .speaking
            case "muted": self = .muted
            case "lost": self = .lost
            default: self = .listening
            }
        }
    }

    struct ContentState: Codable, Hashable {
        var phase = Phase.listening
        var muted = false
        var asked = "", said = ""
        /// 第几次更新，核对系统收没收下用；可空，旧版留下的卡片才读得出来。
        var stamp: Int?
        /// 用户说得多响，0–100，光球胀多大；可空同上，没有就当说满。
        var loud: Int?
        /// 这次更新只为收起灵动岛，内容故意写成过期的；可空同上。
        var folds: Bool?
        /// 光球胀多大，0–1：没人说话是 0。
        var height: Double { phase == .hearing ? Double(loud ?? 100) / 100 : 0 }
        /// 问的话已经有字、还没答。
        var asking: Bool { !asked.isEmpty && said.isEmpty }

        var label: String {
            switch phase {
            case .listening, .hearing: "在听"
            case .standby: "叫小克"
            case .thinking: "在想"
            case .speaking: "在说"
            case .muted: "已静音"
            case .lost: "连不上"
            case .over: "没在听了"
            }
        }

        /// 写在光球旁边的字：在听、在想、在说看球就够，要用户留意的才写。
        var note: String? { [.listening, .hearing, .thinking, .speaking].contains(phase) ? nil : label }

        /// 系统一次最多收 4 KB，卡片上也只放得下几行。
        static func trim(_ text: String, _ limit: Int) -> String {
            text.count > limit ? text.prefix(limit - 1) + "…" : text
        }
    }

    /// App 被系统收掉过、没来得及撤的卡片。
    @MainActor static func clear() async {
        for one in Activity<VoiceActivity>.activities { await one.end(nil, dismissalPolicy: .immediate) }
    }
}

/// 灵动岛和锁屏卡上的「静音」「结束」：系统在 App 的进程里跑它，不用打开 App。
struct VoiceIslandIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "语音助手"
    static let isDiscoverable = false
    /// App 开着语音时填上；没人接就说明卡片是上次剩下的。
    @MainActor static var press: ((_ ends: Bool) -> Bool)?
    @Parameter(title: "结束") var ends: Bool

    init() {}
    init(ends: Bool) { self.ends = ends }

    @MainActor func perform() async throws -> some IntentResult {
        if Self.press?(ends) != true { await VoiceActivity.clear() }
        return .result()
    }
}
#endif
