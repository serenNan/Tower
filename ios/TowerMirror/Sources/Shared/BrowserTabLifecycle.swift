import Foundation

/// 生命周期判据不读系统时钟，调用者传入同一次单调时间，方便边界测试。
enum BrowserTabLifecycle {
    static let inactiveInterval: TimeInterval = 900
    /// 同时保留网页现场的会话数（含当前）。
    static let maxLivePanes = 4

    static func shouldMaterialize(isSelected: Bool, isLoaded: Bool, explicitlyOpened: Bool) -> Bool {
        !isLoaded && (isSelected || explicitlyOpened)
    }

    static func shouldEvict(lastUsedAt: TimeInterval, now: TimeInterval, isCurrent: Bool) -> Bool {
        !isCurrent && lastUsedAt.isFinite && now.isFinite && now - lastUsedAt > inactiveInterval
    }

    static func shouldReload(isCurrentCompany: Bool, isSelected: Bool, isVisible: Bool) -> Bool {
        isCurrentCompany && isSelected && isVisible
    }
}
