#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class VoiceBallDodgeTests: XCTestCase {
    private let screen = CGRect(x: 0, y: 0, width: 1440, height: 900)
    private let home = CGPoint(x: 720, y: 500)
    private let ball: CGFloat = 48

    private func context(
        now: TimeInterval,
        pointer: CGPoint,
        home: CGPoint? = nil,
        locked: Bool = false,
        hasAX: Bool = true,
        focus: CGRect? = nil,
        control: CGRect? = nil,
        chrome: CGRect? = nil
    ) -> VoiceBallDodgeContext {
        VoiceBallDodgeContext(
            now: now,
            pointer: pointer,
            screen: screen,
            home: home ?? self.home,
            ball: ball,
            locked: locked,
            hasAccessibility: hasAX,
            focusedInputRect: focus,
            underBallControlRect: control,
            windowChromeRect: chrome
        )
    }

    /// 鼠标快速从球上掠过，即使底下有按钮也不乱动。
    func testFastPassOverDoesNotDodge() {
        var engine = VoiceBallDodgeEngine()
        let button = CGRect(x: 690, y: 484, width: 80, height: 32)
        XCTAssertEqual(engine.evaluate(context(now: 1.00, pointer: CGPoint(x: 560, y: 500), control: button)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 1.08, pointer: CGPoint(x: 640, y: 500), control: button)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 1.16, pointer: CGPoint(x: 720, y: 500), control: button)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 1.24, pointer: CGPoint(x: 800, y: 500), control: button)), .stay)
        XCTAssertFalse(engine.isDodged)
    }

    /// 有辅助功能权限且球底下是空白：鼠标停在球上想点球时绝不逃跑。
    func testHoverOverBlankAreaDoesNotRunAway() {
        var engine = VoiceBallDodgeEngine()
        XCTAssertEqual(engine.evaluate(context(now: 1.00, pointer: home)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 1.20, pointer: home)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 2.00, pointer: home)), .stay)
        XCTAssertFalse(engine.isDodged)
    }

    /// 球压住底层按钮且鼠标低速靠近：短暂停留后让开；让开后去点球不二次逃跑；离开后平滑归位。
    func testDodgesControlThenStaysClickableAndReturnsHome() {
        var engine = VoiceBallDodgeEngine()
        let button = CGRect(x: 690, y: 484, width: 80, height: 32)
        let near = CGPoint(x: 725, y: 502)

        XCTAssertEqual(engine.evaluate(context(now: 1.00, pointer: near, control: button)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 1.08, pointer: near, control: button)), .stay)
        let action = engine.evaluate(context(now: 1.18, pointer: near, control: button))
        guard case .dodge(let target, let reason) = action else {
            return XCTFail("Expected dodge, got \(action)")
        }
        XCTAssertEqual(reason, .underlyingControl)
        XCTAssertFalse(VoiceBallDodgeEngine.ballRect(center: target, diameter: ball).intersects(button))
        XCTAssertTrue(screen.contains(VoiceBallDodgeEngine.ballRect(center: target, diameter: ball)))

        // 鼠标直接移到避让后的小球上：不二次逃跑，也不突然归位
        XCTAssertEqual(engine.evaluate(context(now: 1.50, pointer: target)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 3.00, pointer: target)), .stay)
        XCTAssertTrue(engine.isDodged)

        // 鼠标彻底离开归位区和避让球：满归位延迟后平滑回 home
        let far = CGPoint(x: 200, y: 200)
        XCTAssertEqual(engine.evaluate(context(now: 3.10, pointer: far)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 3.80, pointer: far)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 4.15, pointer: far)), .returnHome)
        XCTAssertFalse(engine.isDodged)
    }

    /// 输入焦点/光标被遮挡：无需鼠标靠近立刻让开；若光标追到避让球上可再次让开。
    func testFocusedInputDodgesImmediately() {
        var engine = VoiceBallDodgeEngine()
        let farPointer = CGPoint(x: 100, y: 100)
        let caret = CGRect(x: 710, y: 490, width: 24, height: 22)

        let first = engine.evaluate(context(now: 1.0, pointer: farPointer, focus: caret))
        guard case .dodge(let firstTarget, let reason) = first else {
            return XCTFail("Expected immediate focus dodge, got \(first)")
        }
        XCTAssertEqual(reason, .focusedInput)
        XCTAssertFalse(VoiceBallDodgeEngine.ballRect(center: firstTarget, diameter: ball).intersects(caret))

        // 光标还在原位附近时不归位
        XCTAssertEqual(engine.evaluate(context(now: 3.0, pointer: farPointer, focus: caret)), .stay)

        // 若输入光标正好移动到避让球位置，应再次让开
        let caretAtDodged = CGRect(x: firstTarget.x - 10, y: firstTarget.y - 10, width: 24, height: 22)
        let second = engine.evaluate(context(now: 3.1, pointer: farPointer, focus: caretAtDodged))
        guard case .dodge(let secondTarget, .focusedInput) = second else {
            return XCTFail("Expected second focus dodge, got \(second)")
        }
        XCTAssertNotEqual(secondTarget, firstTarget)
    }

    /// 无辅助功能权限降级：压住窗口顶部控制区让开；停在球心不逃跑，停在球外缘警戒环才温和让开。
    func testFallbackWithoutAccessibility() {
        var engine = VoiceBallDodgeEngine()
        // 停在球心想点球：不逃跑
        XCTAssertEqual(engine.evaluate(context(now: 1.0, pointer: home, hasAX: false)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 1.5, pointer: home, hasAX: false)), .stay)
        XCTAssertFalse(engine.isDodged)

        // 停在球外缘警戒环（半径 24，距离 36）
        let edge = CGPoint(x: home.x + 36, y: home.y)
        XCTAssertEqual(engine.evaluate(context(now: 2.0, pointer: edge, hasAX: false)), .stay)
        let action = engine.evaluate(context(now: 2.25, pointer: edge, hasAX: false))
        guard case .dodge(_, let reason) = action else {
            return XCTFail("Expected fallback pointerHover dodge, got \(action)")
        }
        XCTAssertEqual(reason, .pointerHover)

        // 压住窗口标题栏按钮区
        var chromeEngine = VoiceBallDodgeEngine()
        let chrome = CGRect(x: 600, y: 480, width: 400, height: 36)
        XCTAssertEqual(chromeEngine.evaluate(context(now: 1.0, pointer: home, hasAX: false, chrome: chrome)), .stay)
        let chromeAction = chromeEngine.evaluate(context(now: 1.16, pointer: home, hasAX: false, chrome: chrome))
        guard case .dodge(_, .windowChrome) = chromeAction else {
            return XCTFail("Expected windowChrome dodge, got \(chromeAction)")
        }
    }

    /// 锁定态和冷却期内不触发避让；菜单收起冷却保留已避让态以便后续归位。
    func testLockedAndCooldownBehavior() {
        var engine = VoiceBallDodgeEngine()
        let button = CGRect(x: 690, y: 484, width: 80, height: 32)

        // 锁定态不避让
        XCTAssertEqual(engine.evaluate(context(now: 1.0, pointer: home, locked: true, control: button)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 1.5, pointer: home, locked: true, control: button)), .stay)

        // 手动拖完进入冷却期（1.5s）
        engine.reset(cooldownUntil: 2.0)
        XCTAssertEqual(engine.evaluate(context(now: 2.5, pointer: home, control: button)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 3.0, pointer: home, control: button)), .stay)
        // 过冷却期后再正常触发
        XCTAssertEqual(engine.evaluate(context(now: 3.6, pointer: home, control: button)), .stay)
        guard case .dodge = engine.evaluate(context(now: 3.8, pointer: home, control: button)) else {
            return XCTFail("Expected dodge after cooldown")
        }

        // 菜单收起冷却不丢已避让状态，人离开后仍能归位
        engine.enterCooldown(at: 4.0)
        XCTAssertTrue(engine.isDodged)
        let far = CGPoint(x: 100, y: 100)
        XCTAssertEqual(engine.evaluate(context(now: 4.1, pointer: far)), .stay)
        XCTAssertEqual(engine.evaluate(context(now: 5.2, pointer: far)), .returnHome)
    }

    /// 贴屏幕角落时，候选空位算法仍能在合法屏内找到不重叠位置。
    func testChooseSpotNearCornerStaysOnScreen() {
        let cornerHome = CGPoint(x: 1400, y: 860)
        let button = CGRect(x: 1360, y: 840, width: 70, height: 36)
        let spot = VoiceBallDodgeEngine.chooseSpot(
            home: cornerHome,
            screen: screen,
            ball: ball,
            avoidRects: [button],
            pointer: cornerHome
        )
        guard let target = spot else { return XCTFail("Expected valid corner dodge spot") }
        let ballRect = VoiceBallDodgeEngine.ballRect(center: target, diameter: ball)
        XCTAssertTrue(screen.contains(ballRect))
        XCTAssertFalse(ballRect.intersects(button))
    }

    /// AX（左上原点）与 AppKit（左下原点）坐标转换及控件尺寸过滤。
    func testCoordinateConversionAndControlSizeFilter() {
        let primaryHeight: CGFloat = 900
        let axRect = CGRect(x: 100, y: 50, width: 120, height: 30)
        let appKit = VoiceBallObstructionProbe.appKitRect(fromAX: axRect, primaryScreenHeight: primaryHeight)
        XCTAssertEqual(appKit, CGRect(x: 100, y: 820, width: 120, height: 30))

        let pt = CGPoint(x: 300, y: 700)
        let axPt = VoiceBallObstructionProbe.axPoint(fromAppKit: pt, primaryScreenHeight: primaryHeight)
        XCTAssertEqual(axPt, CGPoint(x: 300, y: 200))

        XCTAssertTrue(VoiceBallObstructionProbe.isReasonableControlSize(CGRect(x: 0, y: 0, width: 120, height: 32)))
        XCTAssertFalse(VoiceBallObstructionProbe.isReasonableControlSize(CGRect(x: 0, y: 0, width: 1200, height: 700)))
        XCTAssertFalse(VoiceBallObstructionProbe.isReasonableControlSize(CGRect(x: 0, y: 0, width: 4, height: 4)))
    }

    /// Timer 启停边界统一：警戒区外无死区必停，已避让或有焦点时保持轮询。
    func testPollingBoundaryHasNoDeadZone() {
        let justOutside = CGPoint(x: home.x + ball / 2 + VoiceBallDodgeEngine.alertBand + VoiceBallDodgeEngine.watchPadding + 2, y: home.y)
        XCTAssertFalse(VoiceBallDodgeEngine.shouldKeepPolling(
            isDodged: false, pointer: justOutside, home: home, active: home, ball: ball, hasFocusedInput: false
        ))
        let inside = CGPoint(x: home.x + ball / 2 + VoiceBallDodgeEngine.alertBand, y: home.y)
        XCTAssertTrue(VoiceBallDodgeEngine.shouldKeepPolling(
            isDodged: false, pointer: inside, home: home, active: home, ball: ball, hasFocusedInput: false
        ))
        XCTAssertTrue(VoiceBallDodgeEngine.shouldKeepPolling(
            isDodged: true, pointer: justOutside, home: home, active: home, ball: ball, hasFocusedInput: false
        ))
        XCTAssertNil(VoiceBallObstructionProbe.asAXElement("not-an-ax-element" as CFTypeRef))
        XCTAssertNil(VoiceBallObstructionProbe.asAXElement(nil))
    }

    /// 智能避让开关默认关闭，打开后持久化。
    func testSmartDodgePreferencePersists() {
        let suite = "ball-dodge-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let ball = DesktopVoiceBall(defaults: defaults)
        XCTAssertFalse(ball.isSmartDodgeEnabled)
        ball.setSmartDodgeEnabled(true)
        XCTAssertTrue(DesktopVoiceBall(defaults: defaults).isSmartDodgeEnabled)
        ball.setSmartDodgeEnabled(false)
        XCTAssertFalse(DesktopVoiceBall(defaults: defaults).isSmartDodgeEnabled)
    }
}
#endif
