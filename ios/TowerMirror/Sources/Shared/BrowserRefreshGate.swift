import Foundation

/// 每次开始即占用预算；失败不会让重复显示面板绕过节流。
struct BrowserRefreshGate {
    static let interval: TimeInterval = 600
    private var lastStartedAt: TimeInterval?

    mutating func begin(at now: TimeInterval, force: Bool = false) -> Bool {
        guard now.isFinite else { return false }
        if !force, let lastStartedAt, now - lastStartedAt < Self.interval { return false }
        lastStartedAt = now
        return true
    }
}
