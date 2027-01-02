import Foundation

/// 一个窗口是什么时候、怎么停掉会话 AI 控制的；给会话 AI 和用户说清原因。
struct AgentStop: Codable, Equatable {
    enum How: String, Codable { case overlay, button, chat, session }
    let at: Date
    let how: How

    /// 给会话 AI 的说法。
    func reason(now: Date = .now) -> String {
        let time = clock(now)
        switch how {
        case .overlay: return "用户 \(time) 点了网页上的「收回控制」"
        case .button: return "用户 \(time) 点了右上角按钮停用"
        case .chat: return "用户 \(time) 在聊天里点了「收回」"
        case .session: return "\(time) 这个窗口换了会话"
        }
    }

    /// 给用户看的说法。
    func hint(now: Date = .now) -> String {
        how == .session ? "\(clock(now)) 这个窗口换了会话" : "你 \(clock(now)) 收回了控制"
    }

    private func clock(_ now: Date) -> String {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.dateFormat = Calendar.current.isDate(at, inSameDayAs: now) ? "HH:mm" : "M月d日 HH:mm"
        return format.string(from: at)
    }
}
