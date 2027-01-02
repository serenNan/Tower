import CoreGraphics
import Foundation

/// 触发智能避让的原因，用于决策优先级与诊断。
enum VoiceBallDodgeReason: Equatable {
    case focusedInput
    case underlyingControl
    case windowChrome
    case pointerHover
}

/// 单次评估所需的光标、归位点与底层障碍上下文（全部使用 AppKit 屏幕坐标，原点在左下）。
struct VoiceBallDodgeContext: Equatable {
    var now: TimeInterval
    var pointer: CGPoint
    var screen: CGRect
    var home: CGPoint
    var ball: CGFloat
    /// 正拖着、气泡/菜单展开、飞行中、按着鼠标键或按住抓球修饰键时锁住，不避让。
    var locked: Bool
    var hasAccessibility: Bool
    var focusedInputRect: CGRect?
    var underBallControlRect: CGRect?
    var windowChromeRect: CGRect?
}

/// 引擎输出动作：维持现状、平滑滑到新空位、或平滑归位。
enum VoiceBallDodgeAction: Equatable {
    case stay
    case dodge(to: CGPoint, reason: VoiceBallDodgeReason)
    case returnHome
}

/// 悬浮语音球智能避让状态机与候选空位选择（纯逻辑，不直接依赖 AppKit 窗口）。
struct VoiceBallDodgeEngine {
    static let fastSpeed: CGFloat = 460
    static let hoverDelay: TimeInterval = 0.14
    static let fallbackHoverDelay: TimeInterval = 0.22
    static let returnDelay: TimeInterval = 1.0
    static let cooldownDuration: TimeInterval = 1.5
    static let focusMargin: CGFloat = 14
    static let controlMargin: CGFloat = 10
    static let alertBand: CGFloat = 34
    static let watchPadding: CGFloat = 16
    static let returnClearance: CGFloat = 44
    static let minMoveDistance: CGFloat = 16

    static func isNearWatchZone(pointer: CGPoint, center: CGPoint, ball: CGFloat) -> Bool {
        hypot(pointer.x - center.x, pointer.y - center.y) <= ball / 2 + alertBand + watchPadding
    }

    /// 统一 Timer 启停边界，避免鼠标停在警戒区外侧出现空转死区。
    static func shouldKeepPolling(
        isDodged: Bool,
        pointer: CGPoint,
        home: CGPoint,
        active: CGPoint,
        ball: CGFloat,
        hasFocusedInput: Bool
    ) -> Bool {
        if isDodged || hasFocusedInput { return true }
        return isNearWatchZone(pointer: pointer, center: home, ball: ball)
            || isNearWatchZone(pointer: pointer, center: active, ball: ball)
    }

    private(set) var dodgedCenter: CGPoint?
    private(set) var reason: VoiceBallDodgeReason?
    private var lastSample: (point: CGPoint, time: TimeInterval)?
    private var smoothedSpeed: CGFloat = 0
    private var hoverSince: TimeInterval?
    private var clearSince: TimeInterval?
    private var cooldownUntil: TimeInterval = 0

    var isDodged: Bool { dodgedCenter != nil }

    /// 用户手动拖动、重置或屏幕变化后调用：清除避让并进入短暂冷却，避免刚放好就被弹走。
    mutating func reset(cooldownUntil now: TimeInterval? = nil) {
        dodgedCenter = nil
        reason = nil
        hoverSince = nil
        clearSince = nil
        if let now {
            cooldownUntil = max(cooldownUntil, now + Self.cooldownDuration)
        }
    }

    /// 气泡或菜单刚收起时进入短暂冷却，但不丢失已避让状态，人离开后仍能正常归位。
    mutating func enterCooldown(at now: TimeInterval) {
        hoverSince = nil
        clearSince = nil
        cooldownUntil = max(cooldownUntil, now + Self.cooldownDuration)
    }

    mutating func evaluate(_ ctx: VoiceBallDodgeContext) -> VoiceBallDodgeAction {
        updateSpeed(point: ctx.pointer, time: ctx.now)
        if ctx.locked {
            hoverSince = nil
            clearSince = nil
            return .stay
        }

        let currentCenter = dodgedCenter ?? ctx.home
        let currentBallRect = Self.ballRect(center: currentCenter, diameter: ctx.ball)

        // 1. 输入焦点/光标重叠：最高置信度，无论在 home 还是已避让态，只要压到光标就立刻让开
        if let inputRect = ctx.focusedInputRect,
           currentBallRect.insetBy(dx: -Self.focusMargin, dy: -Self.focusMargin).intersects(inputRect) {
            hoverSince = nil
            clearSince = nil
            if let target = Self.chooseSpot(
                home: ctx.home,
                screen: ctx.screen,
                ball: ctx.ball,
                avoidRects: [inputRect],
                pointer: nil
            ), hypot(target.x - currentCenter.x, target.y - currentCenter.y) >= Self.minMoveDistance {
                dodgedCenter = target
                reason = .focusedInput
                return .dodge(to: target, reason: .focusedInput)
            }
            return .stay
        }

        // 2. 已避让态：绝不因鼠标靠近避让后的小球而二次逃跑；原位清空后平滑归位
        if let activeCenter = dodgedCenter {
            let homeBallRect = Self.ballRect(center: ctx.home, diameter: ctx.ball)
            let focusBlocksHome = ctx.focusedInputRect.map {
                homeBallRect.insetBy(dx: -Self.focusMargin, dy: -Self.focusMargin).intersects($0)
            } ?? false
            let pointerNearHome = hypot(ctx.pointer.x - ctx.home.x, ctx.pointer.y - ctx.home.y) <= ctx.ball / 2 + Self.returnClearance
            let pointerOnDodgedBall = hypot(ctx.pointer.x - activeCenter.x, ctx.pointer.y - activeCenter.y) <= ctx.ball / 2 + 18

            if focusBlocksHome || pointerNearHome || pointerOnDodgedBall {
                clearSince = nil
                return .stay
            }
            if clearSince == nil {
                clearSince = ctx.now
                return .stay
            }
            if let since = clearSince, ctx.now - since >= Self.returnDelay {
                dodgedCenter = nil
                reason = nil
                clearSince = nil
                hoverSince = nil
                return .returnHome
            }
            return .stay
        }

        // 3. 在归位点且处于用户操作冷却期：先稳住不动
        if ctx.now < cooldownUntil {
            hoverSince = nil
            return .stay
        }

        // 4. 鼠标靠近判断：快速掠过不动，低速接近并压住底层控件才让路
        let distToHome = hypot(ctx.pointer.x - ctx.home.x, ctx.pointer.y - ctx.home.y)
        let radius = ctx.ball / 2
        guard distToHome <= radius + Self.alertBand, smoothedSpeed <= Self.fastSpeed else {
            hoverSince = nil
            return .stay
        }

        let trigger = pointerTrigger(ctx: ctx, homeRect: currentBallRect, distToHome: distToHome, radius: radius)
        guard let (dodgeReason, delay, avoidRects) = trigger else {
            hoverSince = nil
            return .stay
        }

        if hoverSince == nil {
            hoverSince = ctx.now
            if delay > 0 { return .stay }
        }
        guard let since = hoverSince, ctx.now - since >= delay else { return .stay }

        hoverSince = nil
        clearSince = nil
        if let target = Self.chooseSpot(
            home: ctx.home,
            screen: ctx.screen,
            ball: ctx.ball,
            avoidRects: avoidRects,
            pointer: ctx.pointer
        ), hypot(target.x - ctx.home.x, target.y - ctx.home.y) >= Self.minMoveDistance {
            dodgedCenter = target
            reason = dodgeReason
            return .dodge(to: target, reason: dodgeReason)
        }
        return .stay
    }

    private func pointerTrigger(
        ctx: VoiceBallDodgeContext,
        homeRect: CGRect,
        distToHome: CGFloat,
        radius: CGFloat
    ) -> (VoiceBallDodgeReason, TimeInterval, [CGRect])? {
        if let control = ctx.underBallControlRect,
           homeRect.insetBy(dx: -Self.controlMargin, dy: -Self.controlMargin).intersects(control) {
            return (.underlyingControl, Self.hoverDelay, [control])
        }
        if let chrome = ctx.windowChromeRect,
           homeRect.insetBy(dx: -Self.controlMargin, dy: -Self.controlMargin).intersects(chrome) {
            return (.windowChrome, Self.hoverDelay, [chrome])
        }
        // 无辅助功能权限时的温和降级：仅当鼠标停在球边缘外侧（准备点后面）才让开，直接停在球心想点球时不逃跑
        if !ctx.hasAccessibility, distToHome > radius - 2, distToHome <= radius + Self.alertBand {
            let pointerBox = CGRect(x: ctx.pointer.x - 16, y: ctx.pointer.y - 16, width: 32, height: 32)
            return (.pointerHover, Self.fallbackHoverDelay, [pointerBox])
        }
        return nil
    }

    private mutating func updateSpeed(point: CGPoint, time: TimeInterval) {
        defer { lastSample = (point, time) }
        guard let prev = lastSample else {
            smoothedSpeed = 0
            return
        }
        let dt = time - prev.time
        if dt <= 0.004 { return }
        if dt > 0.35 {
            smoothedSpeed = 0
            return
        }
        let instant = hypot(point.x - prev.point.x, point.y - prev.point.y) / CGFloat(dt)
        smoothedSpeed = smoothedSpeed * 0.45 + instant * 0.55
    }

    static func ballRect(center: CGPoint, diameter: CGFloat) -> CGRect {
        CGRect(x: center.x - diameter / 2, y: center.y - diameter / 2, width: diameter, height: diameter)
    }

    /// 在屏幕合法范围内选一个离 home 最近、不压住障碍框且与鼠标保持安全距离的空位。
    static func chooseSpot(
        home: CGPoint,
        screen: CGRect,
        ball: CGFloat,
        avoidRects: [CGRect],
        pointer: CGPoint?
    ) -> CGPoint? {
        guard screen.width >= ball + 40, screen.height >= ball + 40 else { return nil }
        let radius = ball / 2
        let margin: CGFloat = 14
        let paddedObstacles = avoidRects.map { $0.insetBy(dx: -margin, dy: -margin) }
        let pointerClearance = radius + 24
        let maxOffset = max(240, ball * 4.5)

        let directions: [(dx: CGFloat, dy: CGFloat, orthogonal: Bool)] = [
            (1, 0, true), (-1, 0, true), (0, -1, true), (0, 1, true),
            (0.707, -0.707, false), (-0.707, -0.707, false),
            (0.707, 0.707, false), (-0.707, 0.707, false),
        ]

        // 结合障碍框边界动态计算“刚好脱身”的最小距离，再辅以几档标准步长
        var extraSteps: [CGFloat] = []
        for rect in paddedObstacles {
            if rect.maxX > home.x { extraSteps.append(rect.maxX - home.x + radius + 4) }
            if rect.minX < home.x { extraSteps.append(home.x - rect.minX + radius + 4) }
            if rect.maxY > home.y { extraSteps.append(rect.maxY - home.y + radius + 4) }
            if rect.minY < home.y { extraSteps.append(home.y - rect.minY + radius + 4) }
        }
        let baseSteps: [CGFloat] = [ball + 24, ball * 1.6 + 28, ball * 2.4 + 32, ball * 3.4 + 36]
        let steps = (baseSteps + extraSteps).filter { $0 >= minMoveDistance && $0 <= maxOffset }.sorted()

        var best: (point: CGPoint, score: CGFloat)?
        for dir in directions {
            for step in steps {
                let raw = CGPoint(x: home.x + dir.dx * step, y: home.y + dir.dy * step)
                let clamped = VoiceBallSpot(center: raw, in: screen, ball: ball).center
                let distFromHome = hypot(clamped.x - home.x, clamped.y - home.y)
                if distFromHome < minMoveDistance || distFromHome > maxOffset { continue }

                let candidateRect = ballRect(center: clamped, diameter: ball)
                if paddedObstacles.contains(where: { $0.intersects(candidateRect) }) { continue }
                if let pointer, hypot(clamped.x - pointer.x, clamped.y - pointer.y) < pointerClearance { continue }

                // 距离越近越好，正交侧身方向轻微优先
                let score = distFromHome + (dir.orthogonal ? 0 : 14)
                if best == nil || score < best!.score {
                    best = (clamped, score)
                }
            }
        }
        return best?.point
    }
}
