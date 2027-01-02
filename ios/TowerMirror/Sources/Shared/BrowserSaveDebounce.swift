import Foundation

/// 单调时间与世代号均按 context 独立；旧任务即使取消后被调度也不能抢先落盘。
struct BrowserSaveDebounce {
    static let interval: TimeInterval = 0.3
    struct Ticket: Equatable, Sendable {
        let generation: UInt64
        let deadline: TimeInterval
    }
    private var generations: [String: UInt64] = [:]

    mutating func schedule(for context: String, now: TimeInterval) -> Ticket {
        let generation = (generations[context] ?? 0) &+ 1
        generations[context] = generation
        return Ticket(generation: generation, deadline: now + Self.interval)
    }

    func isCurrent(_ ticket: Ticket, for context: String) -> Bool {
        generations[context] == ticket.generation
    }
}
