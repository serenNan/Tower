#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class DesktopVoiceBallTests: XCTestCase {
    private let screen = CGRect(x: -1600, y: 50, width: 1600, height: 1000)

    func testStaysOutExceptOnTheVoicePage() {
        XCTAssertTrue(DesktopVoiceBall.belongs(enabled: true, locked: false, online: true, onVoicePage: false))
        XCTAssertFalse(DesktopVoiceBall.belongs(enabled: true, locked: false, online: true, onVoicePage: true))
        XCTAssertFalse(DesktopVoiceBall.belongs(enabled: false, locked: false, online: true, onVoicePage: false))
        XCTAssertFalse(DesktopVoiceBall.belongs(enabled: true, locked: true, online: true, onVoicePage: false))
        XCTAssertFalse(DesktopVoiceBall.belongs(enabled: true, locked: false, online: false, onVoicePage: false))
    }

    /// 进出语音页才飞；半路改去别处作废；换上来以后，换之前要的照片对不上号，不收。
    func testFliesOnlyWhenTheNewPageIsReallyThere() {
        XCTAssertNil(VoiceBallTrip(id: 1, from: "/s", to: "/quota"))
        XCTAssertNil(VoiceBallTrip(id: 1, from: "/voice", to: "/voice"))
        var entering = VoiceBallTrip(id: 2, from: "/s", to: "/voice")!
        let asked = entering
        XCTAssertTrue(entering.entering)
        XCTAssertTrue(entering.arrive(at: "/voice"))
        XCTAssertNotEqual(entering, asked)
        var leaving = VoiceBallTrip(id: 3, from: "/voice", to: "/s")!
        XCTAssertFalse(leaving.entering)
        XCTAssertFalse(leaving.arrive(at: "/voice"))
        XCTAssertTrue(leaving.arrive(at: "/quota"))
    }

    func testRemembersBeingTurnedOff() {
        let suite = "ball-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let ball = DesktopVoiceBall(defaults: defaults)
        XCTAssertTrue(ball.isEnabled)
        ball.toggle()
        XCTAssertFalse(DesktopVoiceBall(defaults: defaults).isEnabled)
    }

    /// 拖到哪都不出屏幕；存下来再读回来还在原处；网页知道球在它里面的哪儿。
    func testStaysWhereItIsPutAndInsideTheScreen() {
        for point in [CGPoint(x: -800, y: 500), CGPoint(x: -1600, y: 50), CGPoint(x: 0, y: 1050), CGPoint(x: 900, y: -900), CGPoint(x: -40, y: 300)] {
            let spot = VoiceBallSpot(center: point, in: screen)
            XCTAssertTrue(screen.contains(spot.window(box: nil)) || spot.center.y - screen.minY < 35 || screen.maxY - spot.center.y < 35, "\(point)")
            XCTAssertTrue(screen.contains(spot.page), "\(point)")
            XCTAssertEqual(spot.page.minX + spot.page.width * spot.inPage[0], spot.center.x, accuracy: 0.01)
            XCTAssertEqual(spot.page.maxY - spot.page.height * spot.inPage[1], spot.center.y, accuracy: 0.01)
            XCTAssertEqual(VoiceBallSpot(place: spot.place(in: screen, named: "左屏"), in: screen), spot, "\(point)")
        }
        let moved = VoiceBallSpot(center: CGPoint(x: -800, y: 500), in: screen).place(in: screen, named: "左屏")
        XCTAssertTrue(CGRect(x: 0, y: 0, width: 1280, height: 700).contains(VoiceBallSpot(place: moved, in: CGRect(x: 0, y: 0, width: 1280, height: 700)).center))
        let home = VoiceBallSpot(place: nil, in: screen)
        XCTAssertEqual(home.center.x, screen.midX)
        XCTAssertLessThan(screen.maxY - home.center.y, 60)
        XCTAssertTrue(screen.contains(home.window(box: nil)))
    }

    /// 没展开只占球那么大；展开了正好露出框，球在屏幕上一动不动。
    func testWindowGrowsAroundTheBall() {
        let spot = VoiceBallSpot(center: CGPoint(x: -800, y: 600), in: screen)
        XCTAssertEqual(spot.window(box: nil), CGRect(x: -835, y: 565, width: 70, height: 70))
        let box = CGRect(x: 250, y: 300, width: 420, height: 200)
        let open = spot.window(box: box)
        XCTAssertTrue(open.contains(spot.window(box: nil)))
        XCTAssertTrue(open.contains(CGRect(x: spot.page.minX + 250, y: spot.page.maxY - 500, width: 420, height: 200)))
        XCTAssertLessThan(open.width, 520)
        XCTAssertLessThan(open.height, 300)
        // 开启音乐律动时，小窗四周留足透明飘音符余白，且贴顶边时仍不越过菜单栏
        let padded = spot.window(box: nil, musicPadding: 34)
        XCTAssertEqual(padded.width, 138)
        XCTAssertEqual(padded.height, 138)
        let topSpot = VoiceBallSpot(place: nil, in: screen, ball: 64)
        let topPadded = topSpot.window(box: nil, musicPadding: 34)
        XCTAssertLessThanOrEqual(topPadded.maxY, screen.maxY)
        XCTAssertTrue(topPadded.contains(topSpot.center))
    }

    func testMenuAtTopDoesNotPushBallBelowItsAnchor() {
        let spot = VoiceBallSpot(place: nil, in: screen, ball: 64)
        let menu = CGRect(x: 510, y: 25, width: 220, height: 230)
        for box in [nil, menu] {
            let frame = spot.window(box: box, resizing: box != nil)
            XCTAssertLessThanOrEqual(frame.maxY, screen.maxY, "AppKit 会把越过菜单栏的整扇窗往下推")
            XCTAssertTrue(frame.contains(spot.center))
        }
    }

    /// 球调大了：小窗跟着大，说话胀起来和上浮也不切；挨着边也不出屏幕。
    func testBiggerBallGetsABiggerWindow() {
        for size: CGFloat in [28, 44, 61, 96] {
            let spot = VoiceBallSpot(center: CGPoint(x: 0, y: 1050), in: screen, ball: size)
            XCTAssertGreaterThanOrEqual(spot.window(box: nil).width, size * 1.22 + 14)
            XCTAssertLessThanOrEqual(spot.center.x + size / 2, screen.maxX)
            XCTAssertLessThanOrEqual(spot.center.y + size / 2, screen.maxY)
        }
        let big = VoiceBallSpot(place: nil, in: screen, ball: 96)
        XCTAssertGreaterThanOrEqual(screen.maxY - (big.center.y + 48), 30, "96px 大球默认顶边留足 30px 余白，光晕也不被截断")
        XCTAssertGreaterThanOrEqual(big.window(box: nil).width, 176, "96px 大球小窗留足光晕空间")
        let box = CGRect(x: 500, y: 300, width: 200, height: 190), middle = CGPoint(x: -800, y: 500)
        let windows = Set([28, 44, 61, 96].map { "\(VoiceBallSpot(center: middle, in: screen, ball: $0).window(box: box, resizing: true))" })
        XCTAssertEqual(windows.count, 1, "拖着调大小时小窗在跳")
    }

    func testOnlyKnownMessagesGetThrough() {
        XCTAssertEqual(VoiceBallMessage.parse(["op": "ready", "ball": 44]), .ready(44))
        XCTAssertEqual(VoiceBallMessage.parse(["op": "box", "ball": 44, "typing": false]), .shape(VoiceBallShape()))
        XCTAssertEqual(VoiceBallMessage.parse(["op": "box", "ball": 72, "typing": true, "menu": true, "box": [1, 2.5, 300, 40]]),
                       .shape(VoiceBallShape(box: CGRect(x: 1, y: 2.5, width: 300, height: 40), ball: 72, typing: true, menu: true)))
        XCTAssertEqual(VoiceBallMessage.parse(["op": "reset"]), .reset)
        XCTAssertEqual(VoiceBallMessage.parse(["op": "hide"]), .hide)
        XCTAssertEqual(VoiceBallMessage.parse(["op": "open", "path": "/quota"]), .open("/quota"))
        for bad: Any in [["op": "box", "ball": 32, "box": [1, 2, 3]], ["op": "box", "ball": 32, "box": [0, 0, Double.nan, 9]], ["op": "ready"], ["op": "box", "ball": 5000], ["op": "open", "path": "//evil.com"],
                         ["op": "open", "path": "https://evil.com"], ["op": "open", "path": "/../x"], ["op": "quit"], "ready"] {
            XCTAssertNil(VoiceBallMessage.parse(bad), "\(bad)")
        }
    }

    func testBallStaysUnderTheMouseHoweverLongTheDrag() throws {
        for step in [CGPoint(x: 0.6, y: 0.4), CGPoint(x: -0.6, y: -0.4), CGPoint(x: 1.7, y: -0.3)] {
            let panel = FloatingPanel(size: CGSize(width: 56, height: 56)), view = VoiceBallWebView(frame: CGRect(x: 0, y: 0, width: 56, height: 56))
            panel.contentView = view
            panel.setFrameOrigin(CGPoint(x: 600, y: 500))
            func event(_ type: NSEvent.EventType) throws -> NSEvent {
                try XCTUnwrap(NSEvent.mouseEvent(with: type, location: CGPoint(x: 28, y: 28), modifierFlags: [], timestamp: 0, windowNumber: panel.windowNumber,
                                                 context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
            }
            var asked = 0.0, picked: [CGPoint] = [], dropped = 0
            view.onBall = { _ in true }
            view.pointer = {
                defer { asked += 1 }
                if asked == 2 { panel.setFrame(CGRect(x: 400, y: 380, width: 456, height: 176), display: false) }      // 按下了还没拖起来，框正好展开
                return CGPoint(x: 628.25 + step.x * asked, y: 528.5 + step.y * asked)
            }
            view.lifted = { picked.append(panel.frame.origin) }
            view.dropped = { dropped += 1 }
            for _ in 0..<200 { NSApp.postEvent(try event(.leftMouseDragged), atStart: false) }
            NSApp.postEvent(try event(.leftMouseUp), atStart: false)
            view.mouseDown(with: try event(.leftMouseDown))
            XCTAssertEqual(asked, 201, "每动一下都要跟")
            XCTAssertEqual(panel.frame.minX, 400 + step.x * 200, accuracy: 1, "越拖离鼠标越远：每一步的零头都丢了")
            XCTAssertEqual(panel.frame.minY, 380 + step.y * 200, accuracy: 1)
            XCTAssertEqual(picked, [CGPoint(x: 400, y: 380)], "从哪拿起来的要在动之前记下")
            XCTAssertEqual(dropped, 1)
        }
    }

    func testDragCoalescesQueuedHardwareEvents() throws {
        let panel = FloatingPanel(size: CGSize(width: 56, height: 56)), view = VoiceBallWebView(frame: CGRect(x: 0, y: 0, width: 56, height: 56))
        panel.contentView = view
        panel.setFrameOrigin(CGPoint(x: 600, y: 500))
        func event(_ type: NSEvent.EventType, at ts: TimeInterval) throws -> NSEvent {
            try XCTUnwrap(NSEvent.mouseEvent(with: type, location: CGPoint(x: 28, y: 28), modifierFlags: [], timestamp: ts, windowNumber: panel.windowNumber,
                                             context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
        }
        var calls = 0, dropped = 0
        view.onBall = { _ in true }
        view.pointer = {
            defer { calls += 1 }
            return calls == 0 ? CGPoint(x: 628, y: 528) : CGPoint(x: 728, y: 588)
        }
        view.dropped = { dropped += 1 }
        for i in 1...40 { NSApp.postEvent(try event(.leftMouseDragged, at: Double(i)), atStart: false) }
        NSApp.postEvent(try event(.leftMouseUp, at: 41), atStart: false)
        view.mouseDown(with: try event(.leftMouseDown, at: 0.5))
        XCTAssertLessThan(calls, 5, "积压的硬件拖拽事件应合并，不应逐条同步移动窗口")
        XCTAssertEqual(panel.frame.origin, CGPoint(x: 700, y: 560))
        XCTAssertEqual(dropped, 1)
    }

    func testPanelStaysOutOfTheWay() {
        let panel = FloatingPanel(size: CGSize(width: 56, height: 56))
        XCTAssertFalse(panel.isOpaque)
        XCTAssertFalse(panel.hidesOnDeactivate)
        XCTAssertTrue(panel.styleMask.contains(.nonactivatingPanel))
        XCTAssertFalse(panel.canBecomeKey, "点一下就把别的软件的输入焦点抢走了")
        panel.typing = true
        XCTAssertTrue(panel.canBecomeKey && panel.becomesKeyOnlyIfNeeded)
    }

    /// 右键菜单开着时，点 Tower 主窗口任意位置或按 Esc 必须关掉菜单；点菜单小窗内不误关。
    func testRightClickMenuClosesOnLocalAppClickAndEscape() {
        XCTAssertTrue(DesktopVoiceBall.shouldCloseMenuForLocalEvent(isMenuWindow: false, type: .leftMouseDown, keyCode: 0))
        XCTAssertTrue(DesktopVoiceBall.shouldCloseMenuForLocalEvent(isMenuWindow: false, type: .rightMouseDown, keyCode: 0))
        XCTAssertFalse(DesktopVoiceBall.shouldCloseMenuForLocalEvent(isMenuWindow: true, type: .leftMouseDown, keyCode: 0))
        XCTAssertFalse(DesktopVoiceBall.shouldCloseMenuForLocalEvent(isMenuWindow: true, type: .rightMouseDown, keyCode: 0))
        XCTAssertTrue(DesktopVoiceBall.shouldCloseMenuForLocalEvent(isMenuWindow: false, type: .keyDown, keyCode: 53))
        XCTAssertTrue(DesktopVoiceBall.shouldCloseMenuForLocalEvent(isMenuWindow: true, type: .keyDown, keyCode: 53))
        XCTAssertFalse(DesktopVoiceBall.shouldCloseMenuForLocalEvent(isMenuWindow: false, type: .keyDown, keyCode: 36))
    }
}
#endif
