#if TOWER_CHROMIUM
import AppKit

/// 网页里的视频点了全屏：把这一页搬进占满屏幕的窗口，退出时原样搬回去，Tower 自己的布局不动。
/// 不用系统的全屏：那会把整个 Tower 挪到另一个桌面，左边的会话也跟着不见。
@MainActor
final class BrowserTheater: NSWindow {
    private static var current: BrowserTheater?
    private let page: TowerChromiumView
    private let home: NSView, desk: NSWindow
    private let typing: Bool

    static func holds(_ page: NSView) -> Bool { current?.page === page }

    static func follow(_ page: TowerChromiumView, full: Bool) {
        if full, current == nil, let home = page.superview, let desk = page.window, let screen = desk.screen {
            current = BrowserTheater(page, home: home, desk: desk, screen: screen)
        } else if !full, current?.page === page {
            current?.leave()
        }
    }

    private init(_ page: TowerChromiumView, home: NSView, desk: NSWindow, screen: NSScreen) {
        (self.page, self.home, self.desk) = (page, home, desk)
        typing = (desk.firstResponder as? NSView)?.isDescendant(of: page) == true
        super.init(contentRect: screen.frame, styleMask: .borderless, backing: .buffered, defer: false)
        isReleasedWhenClosed = false
        backgroundColor = .black
        // 自检的主窗口全透明、不接鼠标，跟着它，不会盖住用户的屏幕。
        alphaValue = desk.alphaValue
        ignoresMouseEvents = desk.ignoresMouseEvents
        collectionBehavior = .fullScreenAuxiliary  // Tower 自己正全屏时，也开在同一个桌面上
        let stage = Stage(frame: NSRect(origin: .zero, size: screen.frame.size))
        contentView = stage
        // 刘海那一条留黑，免得挡住网页顶上的按钮。
        page.frame = NSRect(x: 0, y: 0, width: stage.bounds.width, height: stage.bounds.height - screen.safeAreaInsets.top)
        stage.addSubview(page)
        makeKeyAndOrderFront(nil)
        makeFirstResponder(page)
        NSApp.presentationOptions = [.autoHideDock, .autoHideMenuBar]
        NotificationCenter.default.addObserver(self, selector: #selector(deskTaken), name: NSWindow.didBecomeKeyNotification, object: desk)
        NotificationCenter.default.addObserver(self, selector: #selector(screenChanged), name: NSApplication.didChangeScreenParametersNotification, object: nil)
    }

    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { true }

    /// 按 Esc 一定能退出，和 Chrome 一样；不先问网页，免得它不放人。输入法正在选字时，Esc 是给输入法的。
    override func sendEvent(_ event: NSEvent) {
        let typing = (firstResponder as? NSTextInputClient)?.hasMarkedText() == true
        if event.type == .keyDown, event.keyCode == 53, !typing { page.leaveFullscreen() } else { super.sendEvent(event) }
    }

    /// 用户切回 Tower 主窗口（点通知、菜单栏）时，网页回到右侧原处。
    @objc private func deskTaken() { page.leaveFullscreen() }

    /// 拔了显示器、改了分辨率：大小已经不对，退回原处，要看再点一次。
    @objc private func screenChanged() { if screen?.frame != frame { page.leaveFullscreen() } }

    private func leave() {
        Self.current = nil
        let front = isKeyWindow
        home.addSubview(page)
        page.frame = home.bounds
        if typing, desk.firstResponder === desk { desk.makeFirstResponder(page) }
        if front { desk.makeKeyAndOrderFront(nil) }
    }

    override func close() {
        if Self.current === self { Self.current = nil }
        if Self.current == nil { NSApp.presentationOptions = [] }
        super.close()
    }

    /// 网页一离开（退出全屏、标签被关）窗口就收掉，不会留一块黑屏。
    private final class Stage: NSView {
        override func willRemoveSubview(_ subview: NSView) {
            super.willRemoveSubview(subview)
            if subview is TowerChromiumView { DispatchQueue.main.async { [window] in window?.close() } }
        }
    }
}
#endif
