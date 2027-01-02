import Foundation

/// 每标签的临时授权；不持久化、不保存凭据，也不拥有或重置公司尝试锁。
struct BrowserLoginIntent: Equatable, Sendable {
    struct Context: Equatable, Sendable {
        let company: String
        let accountIndex: Int
        let tabID: UUID
        let navigationGeneration: UInt64
    }

    struct Ticket: Equatable, Sendable {
        let context: Context
        let nonce: UUID
    }

    enum Cause: Sendable {
        case explicitOpen, loginButton, retry
        case restoration, backgroundNavigation, automaticNavigation
    }

    private enum Phase: Equatable, Sendable {
        case armed(Ticket), taken(Ticket)

        var ticket: Ticket {
            switch self {
            case .armed(let ticket), .taken(let ticket): return ticket
            }
        }
    }

    private var phase: Phase?

    /// 是否持有（已武装或已取走）一张票；测试与状态展示用它，不靠反射拼字符串。
    var isArmed: Bool { phase != nil }

    @discardableResult
    mutating func issue(for context: Context, cause: Cause, isForeground: Bool) -> Bool {
        guard isForeground else { return false }
        switch cause {
        case .explicitOpen, .loginButton, .retry:
            phase = .armed(Ticket(context: context, nonce: UUID()))
            return true
        case .restoration, .backgroundNavigation, .automaticNavigation: return false
        }
    }

    mutating func take(for context: Context, isForeground: Bool, isLoginPage: Bool, hasAttempted: Bool) -> Ticket? {
        guard case .armed(let ticket)? = phase else { return nil }
        guard ticket.context == context, isForeground, !hasAttempted else { revoke(); return nil }
        // 同一导航还未到登录页时可以继续等待；非登录完成由 finish 明确结束。
        guard isLoginPage else { return nil }
        phase = .taken(ticket)
        return ticket
    }

    func isCurrent(_ ticket: Ticket, for context: Context, isForeground: Bool) -> Bool {
        guard case .taken(let current)? = phase else { return false }
        return current == ticket && ticket.context == context && isForeground
    }

    mutating func finish(for context: Context, isLoginPage: Bool) {
        guard phase?.ticket.context == context, !isLoginPage else { return }
        revoke()
    }

    mutating func revoke() { phase = nil }
}
