import AppKit
import Combine
import WebKit

/// 电脑上只有这一颗语音小球：Tower 开着、切走、关了窗口都在同一个地方。球、框、收音、念都是网页那一份（/voice/ball），
/// 这里只管透明小窗：什么时候出来、放哪、多大、替它打开页面。
@MainActor
final class DesktopVoiceBall: NSObject {
    static let shared = DesktopVoiceBall()
    static let enabledKey = "desktopVoiceBall.enabled", placeKey = "desktopVoiceBall.place", dodgeEnabledKey = "desktopVoiceBall.smartDodge", musicRhythmKey = "desktopVoiceBall.musicRhythm"
    private let defaults: UserDefaults
    private weak var model: AppModel?
    private var watching: [AnyCancellable] = []
    private var panel: FloatingPanel?
    private var web: VoiceBallWebView?
    private var base: URL?
    private var ready = false
    private var shape = VoiceBallShape()
    /// 正拖着：小窗从哪开始动的。这期间网页报来的变化先记着，松手再摆。
    private var draggedFrom: CGPoint?
    private var spot: VoiceBallSpot?
    /// 用户放好的归位点；临时避让只动 spot，不改这里也不改持久化。
    private var homeSpot: VoiceBallSpot?
    private var dodgeEngine = VoiceBallDodgeEngine()
    private var dodgeGlobalMouse: Any?
    private var dodgeLocalMouse: Any?
    private var dodgeGlobalClick: Any?
    private var dodgeLocalClick: Any?
    private var dodgeAppObserver: NSObjectProtocol?
    private var dodgeTimer: Timer?
    private let musicTap = SystemAudioTap()
    private let musicNotes = VoiceBallMusicNotes()
    private var retry: Task<Void, Never>?
    private let flight = VoiceBallFlight()
    /// 正在换的这一趟，和给它拍的小球；飞完、没飞成都清掉，晚到的照片不认。
    private var trip: VoiceBallTrip?
    private var picture: NSImage?
    private var trips = 0
    private var overdue: Task<Void, Never>?
    /// 主窗口真正换上来的那一页。网址一开始加载就变了，那时画面还是旧的。
    private var shownPath: String?
    private var sliding = false
    private var slideToken = 0
    /// 滑行或无闪切坐标期间收到尺寸/状态变化：先记着，完事再排，不半路掐断或撞车。
    private var syncing = false
    private var pendingLayout = false
    /// 切换网页内球坐标（inPage）时临时盖在 web 上的 1:1 透明快照，防跨进程重绘闪一下。
    private weak var coverView: NSImageView?
    private var syncToken = 0
    /// 正收起：淡没了才真的撤。
    private var hiding = false
    /// 只在右键菜单开着时盯着：点到别的软件、点到 Tower 自己别的窗口或按 Esc 就收起菜单。
    private var outsideGlobal: Any?
    private var outsideLocal: Any?
    private(set) var isEnabled: Bool
    private(set) var isSmartDodgeEnabled: Bool
    private(set) var isMusicRhythmEnabled: Bool
    /// 没载成，等着重试。
    private var broken = false
    /// Tower 主窗口的网页。悬浮的这颗在时，里面那颗藏起来，也不听、不念；关掉悬浮、或悬浮的没载成，里面那颗顶上。
    weak var page: WKWebView? { didSet { shownPath = nil; endTrip(); hidePageBall() } }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        isEnabled = defaults.object(forKey: Self.enabledKey) as? Bool ?? true
        isSmartDodgeEnabled = defaults.object(forKey: Self.dodgeEnabledKey) as? Bool ?? false
        isMusicRhythmEnabled = defaults.object(forKey: Self.musicRhythmKey) as? Bool ?? true
        super.init()
        musicTap.onLevel = { [weak self] level in
            self?.sendMusicBeat(level)
        }
    }

    func start(model: AppModel) {
        guard self.model == nil, !ProcessInfo.processInfo.environment.keys.contains("XCTestConfigurationFilePath") else { return }
        self.model = model
        let center = NotificationCenter.default
        let names = [NSApplication.didBecomeActiveNotification, NSApplication.didResignActiveNotification, NSWindow.willCloseNotification,
                     NSWindow.didMiniaturizeNotification, NSWindow.didDeminiaturizeNotification, NSWindow.didBecomeMainNotification,
                     NSApplication.didChangeScreenParametersNotification]
        // 等这一拍过去再看：发通知的当口窗口还没真关、锁还没真上
        watching = names.map { name in
            center.publisher(for: name).receive(on: DispatchQueue.main).sink { [weak self] note in
                if note.name == NSApplication.didChangeScreenParametersNotification { self?.recenterForScreenChange() } else { self?.refresh() }
            }
        }
        watching.append(model.$locked.receive(on: DispatchQueue.main).sink { [weak self] _ in self?.refresh() })
        watching.append(model.$serverURL.receive(on: DispatchQueue.main).sink { [weak self] _ in self?.refresh() })
        refresh()
    }

    func toggle() { setEnabled(!isEnabled) }

    func setEnabled(_ on: Bool) {
        guard on != isEnabled else { return }
        isEnabled = on
        defaults.set(on, forKey: Self.enabledKey)
        refresh()
    }

    func setSmartDodgeEnabled(_ on: Bool) {
        guard on != isSmartDodgeEnabled else { return }
        isSmartDodgeEnabled = on
        defaults.set(on, forKey: Self.dodgeEnabledKey)
        if !on {
            stopDodgeWatchers()
            returnBallHomeIfDodged()
        } else {
            updateDodgeWatchers()
        }
    }

    func setMusicRhythmEnabled(_ on: Bool) {
        guard on != isMusicRhythmEnabled else { return }
        isMusicRhythmEnabled = on
        defaults.set(on, forKey: Self.musicRhythmKey)
        if on { musicTap.resetFailure() }
        updateMusicTap()
        layout()
    }

    /// 上了锁、没连上不出来；正用着语音页时也不出来，那一页中间就是大球。
    static func belongs(enabled: Bool, locked: Bool, online: Bool, onVoicePage: Bool) -> Bool {
        enabled && !locked && online && !onVoicePage
    }

    private var towerInFront: Bool {
        NSApp.isActive && NSApp.windows.contains { $0.identifier?.rawValue.hasPrefix("main") == true && $0.isVisible && !$0.isMiniaturized }
    }

    private var wanted: Bool {
        guard let model else { return false }
        return Self.belongs(enabled: isEnabled, locked: model.locked, online: model.serverURL != nil,
                            onVoicePage: towerInFront && (shownPath ?? page?.url?.path) == VoiceBallTrip.voice)
    }

    /// 主窗口换了页也要叫一次：里面那颗要重新藏，进出语音页还要换着出来。
    func refresh() {
        guard let model else { return }
        if trip != nil {
            if towerInFront, isEnabled, !model.locked, model.serverURL != nil, !broken { return }      // 飞完会再叫一次
            endTrip()
        }
        guard wanted, let url = model.serverURL else {
            if shape.menu { closeMenu() }
            hide()
            if !isEnabled { drop() }      // 关掉就不占内存
            hidePageBall()
            return
        }
        if web == nil || base != url { load(url) }
        layout()
        if ready { show() }
        hidePageBall()
    }

    // MARK: 进出语音页：和中间那颗大球连着缩放

    /// 主窗口要换页了：先把眼前那颗拍好、盖好再放行，不然页面换得快时来不及接，旧页面淡出还会留个影子。最多等 0.15 秒。
    func turning(to url: URL, then go: @escaping @MainActor () -> Void) {
        guard let ready = prepare(url) else { return go() }
        var gone = false
        let leave: @MainActor () -> Void = { if !gone { gone = true; go() } }
        Task { await ready.value; leave() }
        Task { try? await Task.sleep(for: .milliseconds(150)); leave() }
    }

    /// 离开语音页就拍下大球盖在原处，进语音页就先拍下小球。不用飞的返回 nil。
    private func prepare(_ url: URL) -> Task<Void, Never>? {
        endTrip()
        guard let page, let from = shownPath ?? page.url?.path, let next = VoiceBallTrip(id: trips + 1, from: from, to: url.path),
              ready, isEnabled, !broken, model?.locked == false, towerInFront, VoiceBallFlight.allowed else { return nil }
        trips = next.id
        if next.entering, panel?.isVisible != true || hiding { return nil }
        trip = next
        expire(next, after: 2)
        return Task { [weak self] in next.entering ? await self?.shootSmall(page, next) : await self?.coverBig(page, next) }
    }

    private func shootSmall(_ page: WKWebView, _ now: VoiceBallTrip) async {
        _ = try? await page.evaluateJavaScript(VoicePageBall.expect)
        guard trip == now else { return }
        guard let web, let at = spot?.inPage else { return }
        let size = shape.ball * Self.halo, shot = WKSnapshotConfiguration()
        shot.rect = CGRect(x: at[0] * web.frame.width - size / 2, y: at[1] * web.frame.height - size / 2, width: size, height: size)
        shot.snapshotWidth = NSNumber(value: size * 4)      // 要放大到语音页那么大，照大的画，路上才不糊
        let image = try? await web.takeSnapshot(configuration: shot)
        if trip == now { picture = image }
    }

    /// 新页面换上来了：该飞的这时飞。
    func arrived() {
        guard let page else { return }
        shownPath = page.url?.path
        guard var now = trip else { return refresh() }
        guard now.arrive(at: shownPath ?? "") else { endTrip(); return refresh() }
        trip = now
        if now.entering { return flyIn(page, now) }
        // didCommit 时 WebKit 仍可能显示上一页。等新文档画出首帧再移走盖在旧球上的快照。
        guard flight.busy else { return finish(now) }
        expire(now, after: 1.5)
        Task { [weak self] in
            let painted = try? await page.callAsyncJavaScript("""
            if (document.readyState === 'loading') await new Promise(done => document.addEventListener('DOMContentLoaded', done, {once:true}));
            await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done())));
            return location.pathname !== '/voice' && !!document.body
            """, arguments: [:], contentWorld: .page)
            guard let self, self.trip == now else { return }
            guard painted as? Bool == true, self.towerInFront else { return self.finish(now) }
            self.flyOut(now)
        }
    }

    /// 连影子一起拍，比球大一圈；画出来的那颗占球框的九成。
    private static let halo: CGFloat = 1.5, rest: CGFloat = 0.9

    /// 换页被拦下、没连上、页面迟迟没摆好：不等了，露出真的。
    private func expire(_ late: VoiceBallTrip, after seconds: Double) {
        overdue?.cancel()
        overdue = Task { [weak self] in
            try? await Task.sleep(for: .seconds(seconds))
            guard !Task.isCancelled, let self, self.trip == late else { return }
            self.endTrip()
            self.refresh()
        }
    }

    private func endTrip() {
        overdue?.cancel()
        guard trip != nil else { return }
        (trip, picture) = (nil, nil)
        panel?.ignoresMouseEvents = false
        flight.end()
        page?.evaluateJavaScript(VoicePageBall.cancel, completionHandler: nil)
    }

    private func finish(_ done: VoiceBallTrip) {
        guard trip == done else { return }
        endTrip()
        refresh()
    }

    private func coverBig(_ page: WKWebView, _ now: VoiceBallTrip) async {
        guard let value = try? await page.callAsyncJavaScript(VoicePageBall.measure, arguments: ["name": "ball", "wait": false], contentWorld: .page),
              let rect = VoicePageBall.rect(value) else { return }
        let shot = WKSnapshotConfiguration()
        shot.rect = rect
        // 拍的工夫已经换过去了（trip 会变）：那就算了，直接换
        guard let image = try? await page.takeSnapshot(configuration: shot), trip == now, let at = Self.onScreen(rect, page),
              flight.cover(image, at: at, round: true) else { return }
        try? await Task.sleep(for: .milliseconds(20))
        if trip == now { _ = try? await page.evaluateJavaScript(VoicePageBall.veil(true)) }
    }

    /// 离开语音页：盖着的那颗缩着飞到小球待的地方。
    private func flyOut(_ now: VoiceBallTrip) {
        layout()
        guard flight.busy, let spot else { return finish(now) }
        hidePageBall()
        // 先让被收起的 WebKit 恢复可见、接收状态，落地前保持透明，落地时在飞行图像上淡入。
        if wanted, let panel, !panel.isVisible {
            panel.ignoresMouseEvents = true
            panel.alphaValue = 0
            panel.orderFrontRegardless()
        }
        expire(now, after: 1.5)
        let size = spot.ball * Self.rest
        flight.fly(to: CGRect(x: spot.center.x - size / 2, y: spot.center.y - size / 2, width: size, height: size),
                   destinationFadesIn: true, landed: { [weak self] in if self?.trip == now, self?.wanted == true { self?.show() } },
                   ended: { [weak self] in self?.finish(now) })
    }

    /// 进语音页：小球放大着飞到中间，到了再露出页面里那颗。
    private func flyIn(_ page: WKWebView, _ now: VoiceBallTrip) {
        let size = shape.ball * Self.halo
        guard let image = picture, let spot, panel?.isVisible == true,
              flight.cover(image, at: CGRect(x: spot.center.x - size / 2, y: spot.center.y - size / 2, width: size, height: size), round: false)
        else { return finish(now) }
        musicTap.stop()
        musicNotes.stop()
        panel?.orderOut(nil)
        hidePageBall()
        expire(now, after: 1.5)
        Task { [weak self, page] in
            let value = try? await page.callAsyncJavaScript(VoicePageBall.measure, arguments: ["name": "orb", "wait": true], contentWorld: .page)
            guard let self, self.trip == now else { return }
            guard let rect = VoicePageBall.rect(value), let at = Self.onScreen(rect, page) else { return self.finish(now) }
            let room = at.width * (Self.halo - 1) / 2
            self.expire(now, after: 1)
            self.flight.fly(to: at.insetBy(dx: -room, dy: -room),
                            landed: { [weak page] in page?.evaluateJavaScript(VoicePageBall.veil(false), completionHandler: nil) },
                            ended: { [weak self] in self?.finish(now) })
        }
    }

    private static func onScreen(_ rect: CGRect, _ page: WKWebView) -> CGRect? {
        page.window.map { $0.convertToScreen(page.convert(rect, to: nil)) }
    }

    /// 出现、收起都淡一下；上了锁马上收。
    private func show() {
        guard let panel else { return }
        // 返程预热的窗口已在快照前面。连同气泡一起淡入，避免不同明暗的两颗球瞬间切换。
        panel.ignoresMouseEvents = false
        guard !panel.isVisible || hiding || panel.alphaValue == 0 else {
            panel.orderFrontRegardless()
            updateDodgeWatchers()
            updateMusicTap()
            return
        }
        hiding = false
        if !panel.isVisible { panel.alphaValue = VoiceBallFlight.allowed ? 0 : 1 }
        panel.orderFrontRegardless()
        fade(panel, to: 1)
        updateDodgeWatchers()
        updateMusicTap()
    }

    private func hide() {
        watchOutside(false)
        stopDodgeWatchers()
        musicTap.stop()
        musicNotes.stop()
        guard let panel, panel.isVisible, !hiding else { return }
        guard model?.locked == false, isEnabled, VoiceBallFlight.allowed else { return panel.orderOut(nil) }
        hiding = true
        fade(panel, to: 0) { [weak self, weak panel] in
            guard let self, self.hiding else { return }
            self.hiding = false
            panel?.orderOut(nil)
        }
    }

    private func fade(_ panel: NSPanel, to alpha: CGFloat, then: @escaping @MainActor () -> Void = {}) {
        NSAnimationContext.runAnimationGroup({ $0.duration = VoiceBallFlight.fading; panel.animator().alphaValue = alpha }, completionHandler: { MainActor.assumeIsolated(then) })
    }

    static func hidingScript(_ on: Bool) -> String {
        """
        (function(on){var one=document.getElementById('tnBallOut');if(!on){if(one)one.remove()}else if(!one){
        one=document.createElement('style');one.id='tnBallOut';one.textContent='tower-voice{visibility:hidden!important}';document.documentElement.append(one)}
        try{localStorage.setItem('tower.voice.out',on?'1':'')}catch(e){}dispatchEvent(new Event('tower-ball-out'))})(\(on))
        """
    }

    /// 悬浮的还在载入也先藏着，免得开机时里面那颗闪一下、抢着听。
    private func hidePageBall() {
        page?.evaluateJavaScript(Self.hidingScript(wanted && !broken), completionHandler: nil)
    }

    private func drop() {
        retry?.cancel()
        watchOutside(false)
        stopDodgeWatchers()
        musicTap.stop()
        musicNotes.stop()
        web?.configuration.userContentController.removeAllScriptMessageHandlers()
        panel?.orderOut(nil)
        endTrip()
        clearCover()
        slideToken += 1
        (panel, web, base, ready, broken, draggedFrom, hiding, sliding, syncing, pendingLayout) = (nil, nil, nil, false, false, nil, false, false, false, false)
        (spot, homeSpot) = (nil, nil)
        dodgeEngine.reset()
        shape = VoiceBallShape()
    }

    private func load(_ url: URL) {
        drop()
        let configuration = WKWebViewConfiguration()
        configuration.applicationNameForUserAgent = "TowerApp/1.0"
        configuration.mediaTypesRequiringUserActionForPlayback = []      // 回答是过几秒才念的，等不到点击
        configuration.userContentController.add(self, name: "towerBall")
        let view = VoiceBallWebView(frame: CGRect(origin: .zero, size: VoiceBallSpot.page), configuration: configuration)
        view.setValue(false, forKey: "drawsBackground")
        view.underPageBackgroundColor = .clear
        view.navigationDelegate = self
        view.uiDelegate = self
        view.onBall = { [weak self] point in
            guard let spot = self?.spot else { return false }
            return hypot(point.x - spot.center.x, point.y - spot.center.y) <= spot.ball / 2 + 2
        }
        view.lifted = { [weak self] in
            guard let self, let panel = self.panel else { return }
            self.musicNotes.stop()
            self.clearCover()
            self.move(panel, to: panel.frame)
            self.draggedFrom = panel.frame.origin
        }
        view.dropped = { [weak self] in self?.settle() }
        let window = FloatingPanel(size: VoiceBallSpot.page)
        window.title = "Tower Voice Ball"
        let holder = NSView(frame: CGRect(origin: .zero, size: VoiceBallSpot.page))
        holder.autoresizesSubviews = false
        holder.addSubview(view)
        window.contentView = holder
        (panel, web, base) = (window, view, url)
        open()
    }

    private func open() {
        guard let base, let model else { return }
        web?.load(MacMenuBarStore.request(base: base, path: "voice/ball", token: model.settings.tunnelToken))
    }

    private func again(_ why: String) {
        NSLog("Tower voice ball reload in 10s: %@", why)
        ready = false
        broken = true
        shape.box = nil
        watchOutside(false)
        stopDodgeWatchers()
        musicTap.stop()
        musicNotes.stop()
        panel?.orderOut(nil)
        hidePageBall()
        retry?.cancel()
        retry = Task { [weak self] in
            try? await Task.sleep(for: .seconds(10))
            if !Task.isCancelled { self?.open() }
        }
    }

    // MARK: 放哪、多大

    private var saved: VoiceBallPlace? {
        defaults.data(forKey: Self.placeKey).flatMap { try? JSONDecoder().decode(VoiceBallPlace.self, from: $0) }
    }

    private func webFrame(for spot: VoiceBallSpot, in frame: CGRect) -> CGRect {
        CGRect(x: spot.page.minX - frame.minX, y: spot.page.minY - frame.minY, width: spot.page.width, height: spot.page.height)
    }

    private func layout(slideFrom: CGPoint? = nil, oldSpot: VoiceBallSpot? = nil) {
        guard let panel, let web, draggedFrom == nil else { return }
        if slideFrom == nil, sliding || syncing { pendingLayout = true; return }      // 正滑着或正无闪切坐标：不掐断，完事再补排
        var pageDirty = false
        if let oldHome = homeSpot, oldHome.ball != shape.ball {
            homeSpot = VoiceBallSpot(center: oldHome.center, in: screen(at: oldHome.center), ball: shape.ball)
        }
        if let old = spot, old.ball != shape.ball {
            spot = VoiceBallSpot(center: old.center, in: screen(at: old.center), ball: shape.ball)
            pageDirty = true
        }
        if spot == nil {
            let place = saved
            // 原来那块屏幕拔掉了：先在主屏上按同样的比例放，插回来又回去
            guard let screen = NSScreen.screens.first(where: { $0.localizedName == place?.screen }) ?? NSScreen.screens.first else { return }
            let initial = VoiceBallSpot(place: place, in: screen.visibleFrame, ball: shape.ball)
            homeSpot = initial
            spot = initial
            pageDirty = true
        } else if homeSpot == nil {
            homeSpot = spot
        }
        guard let spot else { return }
        let frame = spot.window(box: shape.box, resizing: shape.menu)
        musicNotes.recenter(to: spot.center)
        panel.typing = shape.typing

        if let from = slideFrom, from != spot.center, panel.isVisible, VoiceBallFlight.allowed {
            clearCover()
            let pageChanged = oldSpot != nil && oldSpot?.inPage != spot.inPage
            if let oldSpot, pageChanged {
                // 滑行全程保持旧 web 偏移（球按相同相对位置稳钉小窗），滑完落地再盖快照无闪切换新 inPage
                let oldFrame = CGRect(x: oldSpot.center.x - (spot.center.x - frame.minX), y: oldSpot.center.y - (spot.center.y - frame.minY), width: frame.width, height: frame.height)
                web.frame = webFrame(for: oldSpot, in: oldFrame)
            } else {
                if pageDirty { tellPage() }
                web.frame = webFrame(for: spot, in: frame)
            }
            slide(panel: panel, from: from, to: spot.center, end: frame) { [weak self] in
                guard let self else { return }
                if pageChanged {
                    self.syncPageSmoothly(to: spot, in: frame)
                } else if self.pendingLayout {
                    self.pendingLayout = false
                    self.layout()
                }
            }
            return
        }

        if pageDirty { tellPage() }
        web.frame = webFrame(for: spot, in: frame)
        move(panel, to: frame)
    }

    private func clearCover() {
        syncToken += 1
        syncing = false
        coverView?.removeFromSuperview()
        coverView = nil
    }

    /// 网页内球坐标（inPage）改变时：先拍 1:1 快照盖住小窗，后台重画网页并挪 web.frame，等两帧提交后再撤快照，彻底消除跨进程闪烁。
    private func syncPageSmoothly(to spot: VoiceBallSpot, in frame: CGRect) {
        guard let panel, let web, let holder = panel.contentView else { return }
        clearCover()
        syncing = true
        let token = syncToken
        let shot = WKSnapshotConfiguration()
        shot.rect = CGRect(x: -web.frame.minX, y: web.frame.height - frame.height + web.frame.minY, width: frame.width, height: frame.height)
        web.takeSnapshot(with: shot) { [weak self] image, _ in
            MainActor.assumeIsolated {
                guard let self, self.syncToken == token, let panel = self.panel, let web = self.web else { return }
                if let image {
                    let cover = NSImageView(frame: CGRect(origin: .zero, size: frame.size))
                    cover.image = image
                    cover.imageScaling = .scaleAxesIndependently
                    holder.addSubview(cover)
                    self.coverView = cover
                }
                self.tellPage()
                web.frame = self.webFrame(for: spot, in: frame)
                self.move(panel, to: frame)
                let finish: @MainActor () -> Void = { [weak self] in
                    guard let self, self.syncToken == token else { return }
                    self.clearCover()
                    if self.pendingLayout {
                        self.pendingLayout = false
                        self.layout()
                    }
                }
                Task { @MainActor in
                    _ = try? await web.callAsyncJavaScript("return await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(1))))", contentWorld: .page)
                    finish()
                }
                Task { @MainActor in
                    try? await Task.sleep(for: .milliseconds(90))
                    finish()
                }
            }
        }
    }

    /// 正滑着时直接改，滑完又会被放回旧的：叫它马上滑到新的。
    private func move(_ panel: NSPanel, to frame: CGRect) {
        guard sliding else { return panel.setFrame(frame, display: true) }
        slideToken += 1
        sliding = false
        NSAnimationContext.runAnimationGroup { $0.duration = 0; panel.animator().setFrame(frame, display: true) }
    }

    private func tellPage() {
        guard ready, let at = spot?.inPage else { return }
        web?.evaluateJavaScript("window.__tnFloat&&__tnFloat.move([\(at[0]),\(at[1])])", completionHandler: nil)
    }

    /// 松手：按球停下的地方重新摆，拖出屏幕的拉回来。
    private func settle() {
        guard let panel, let from = draggedFrom else { return }
        draggedFrom = nil
        guard let old = spot else { return layout() }      // 拖到一半屏幕变了：重新按记着的放
        let center = CGPoint(x: old.center.x + panel.frame.minX - from.x, y: old.center.y + panel.frame.minY - from.y)
        guard let screen = NSScreen.screens.first(where: { $0.frame.contains(center) }) ?? NSScreen.main else { return }
        let new = VoiceBallSpot(center: center, in: screen.visibleFrame, ball: shape.ball)
        homeSpot = new
        spot = new
        dodgeEngine.reset(cooldownUntil: ProcessInfo.processInfo.systemUptime)
        if let data = try? JSONEncoder().encode(new.place(in: screen.visibleFrame, named: screen.localizedName)) {
            defaults.set(data, forKey: Self.placeKey)
        }
        if center != new.center {
            layout(slideFrom: center, oldSpot: old)
        } else if old.inPage != new.inPage, panel.isVisible {
            let frame = new.window(box: shape.box, resizing: shape.menu)
            musicNotes.recenter(to: new.center)
            panel.typing = shape.typing
            syncPageSmoothly(to: new, in: frame)
        } else {
            tellPage()
            layout()
        }
    }

    /// 点到 Tower 自己其它窗口（非悬浮球小窗）或按 Esc 时，都应立刻关闭右键快捷菜单。
    static func shouldCloseMenuForLocalEvent(isMenuWindow: Bool, type: NSEvent.EventType, keyCode: UInt16) -> Bool {
        if type == .keyDown { return keyCode == 53 }
        if type == .leftMouseDown || type == .rightMouseDown { return !isMenuWindow }
        return false
    }

    private func watchOutside(_ on: Bool) {
        let active = outsideGlobal != nil || outsideLocal != nil
        guard on != active else { return }
        if let m = outsideGlobal { NSEvent.removeMonitor(m); outsideGlobal = nil }
        if let m = outsideLocal { NSEvent.removeMonitor(m); outsideLocal = nil }
        guard on else { return }
        outsideGlobal = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in
            Task { @MainActor in self?.closeMenu() }
        }
        outsideLocal = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .keyDown]) { [weak self] event in
            guard let self else { return event }
            let isMenuWindow = (event.window != nil && event.window === self.panel)
            let keyCode: UInt16 = (event.type == .keyDown) ? event.keyCode : 0
            if Self.shouldCloseMenuForLocalEvent(isMenuWindow: isMenuWindow, type: event.type, keyCode: keyCode) {
                self.closeMenu()
                if event.type == .keyDown && keyCode == 53 { return nil }
            }
            return event
        }
    }

    private func closeMenu() {
        web?.evaluateJavaScript("window.__tnFloat&&__tnFloat.leave()", completionHandler: nil)
    }

    private func screen(at point: CGPoint) -> CGRect {
        (NSScreen.screens.first { $0.frame.contains(point) } ?? NSScreen.screens.first)?.visibleFrame ?? .zero
    }

    private func recenterForScreenChange() {
        let old = spot
        homeSpot = nil
        spot = nil
        dodgeEngine.reset()
        refresh()
        if let old, let new = spot, old.inPage != new.inPage, let box = shape.box {
            let dx = new.inPage[0] * new.page.width - old.inPage[0] * old.page.width
            let dy = new.inPage[1] * new.page.height - old.inPage[1] * old.page.height
            shape.box = box.offsetBy(dx: dx, dy: dy)
            layout()
        }
    }

    private func reset() {
        defaults.removeObject(forKey: Self.placeKey)
        let old = spot
        homeSpot = nil
        spot = nil
        dodgeEngine.reset(cooldownUntil: ProcessInfo.processInfo.systemUptime)
        layout(slideFrom: old?.center, oldSpot: old)
    }

    // MARK: 智能避让

    private var dodgeLocked: Bool {
        draggedFrom != nil || trip != nil || hiding || sliding || syncing || !ready || panel?.isVisible != true
            || shape.box != nil || shape.menu || shape.typing
            || NSEvent.pressedMouseButtons != 0
            || NSEvent.modifierFlags.contains(.option) || NSEvent.modifierFlags.contains(.command)
    }

    private func updateDodgeWatchers() {
        guard isEnabled, isSmartDodgeEnabled, ready, panel?.isVisible == true, !hiding,
              !ProcessInfo.processInfo.environment.keys.contains("XCTestConfigurationFilePath") else {
            stopDodgeWatchers()
            return
        }
        if dodgeGlobalMouse == nil {
            dodgeGlobalMouse = NSEvent.addGlobalMonitorForEvents(matching: [.mouseMoved]) { [weak self] _ in
                Task { @MainActor in self?.handlePointerMoved() }
            }
        }
        if dodgeLocalMouse == nil {
            dodgeLocalMouse = NSEvent.addLocalMonitorForEvents(matching: [.mouseMoved]) { [weak self] event in
                Task { @MainActor in self?.handlePointerMoved() }
                return event
            }
        }
        if dodgeGlobalClick == nil {
            dodgeGlobalClick = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseUp]) { [weak self] _ in
                Task { @MainActor in self?.evaluateDodge(forceCheckFocus: true) }
            }
        }
        if dodgeLocalClick == nil {
            dodgeLocalClick = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseUp]) { [weak self] event in
                Task { @MainActor in self?.evaluateDodge(forceCheckFocus: true) }
                return event
            }
        }
        if dodgeAppObserver == nil {
            dodgeAppObserver = NSWorkspace.shared.notificationCenter.addObserver(
                forName: NSWorkspace.didActivateApplicationNotification,
                object: nil,
                queue: .main
            ) { [weak self] _ in
                Task { @MainActor in self?.evaluateDodge(forceCheckFocus: true) }
            }
        }
        if dodgeEngine.isDodged {
            ensureDodgeTimer()
        }
    }

    private func stopDodgeWatchers() {
        dodgeTimer?.invalidate()
        dodgeTimer = nil
        if let m = dodgeGlobalMouse { NSEvent.removeMonitor(m); dodgeGlobalMouse = nil }
        if let m = dodgeLocalMouse { NSEvent.removeMonitor(m); dodgeLocalMouse = nil }
        if let m = dodgeGlobalClick { NSEvent.removeMonitor(m); dodgeGlobalClick = nil }
        if let m = dodgeLocalClick { NSEvent.removeMonitor(m); dodgeLocalClick = nil }
        if let o = dodgeAppObserver { NSWorkspace.shared.notificationCenter.removeObserver(o); dodgeAppObserver = nil }
    }

    private func handlePointerMoved() {
        guard isSmartDodgeEnabled, let home = homeSpot else { return }
        let pointer = NSEvent.mouseLocation
        let active = spot?.center ?? home.center
        if VoiceBallDodgeEngine.shouldKeepPolling(
            isDodged: dodgeEngine.isDodged,
            pointer: pointer,
            home: home.center,
            active: active,
            ball: shape.ball,
            hasFocusedInput: false
        ) {
            ensureDodgeTimer()
        }
    }

    private func ensureDodgeTimer() {
        guard dodgeTimer == nil else { return }
        dodgeTimer = Timer.scheduledTimer(withTimeInterval: 0.08, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.evaluateDodge(forceCheckFocus: false) }
        }
    }

    private func evaluateDodge(forceCheckFocus: Bool) {
        guard isSmartDodgeEnabled, let home = homeSpot, let current = spot else { return }
        let pointer = NSEvent.mouseLocation
        let nearHome = VoiceBallDodgeEngine.isNearWatchZone(pointer: pointer, center: home.center, ball: shape.ball)

        if !forceCheckFocus && !nearHome && !dodgeEngine.isDodged {
            dodgeTimer?.invalidate()
            dodgeTimer = nil
            return
        }

        let probe = dodgeLocked
            ? VoiceBallProbeResult(hasAccessibility: true)
            : VoiceBallObstructionProbe.probe(home: home.center, pointer: pointer, checkUnderBall: nearHome && !dodgeEngine.isDodged)

        let ctx = VoiceBallDodgeContext(
            now: ProcessInfo.processInfo.systemUptime,
            pointer: pointer,
            screen: screen(at: home.center),
            home: home.center,
            ball: shape.ball,
            locked: dodgeLocked,
            hasAccessibility: probe.hasAccessibility,
            focusedInputRect: probe.focusedInputRect,
            underBallControlRect: probe.underBallControlRect,
            windowChromeRect: probe.windowChromeRect
        )

        switch dodgeEngine.evaluate(ctx) {
        case .stay:
            if !VoiceBallDodgeEngine.shouldKeepPolling(
                isDodged: dodgeEngine.isDodged,
                pointer: pointer,
                home: home.center,
                active: current.center,
                ball: shape.ball,
                hasFocusedInput: probe.focusedInputRect != nil
            ) {
                dodgeTimer?.invalidate()
                dodgeTimer = nil
            }
        case .dodge(let target, _):
            let old = current
            let next = VoiceBallSpot(center: target, in: screen(at: target), ball: shape.ball)
            spot = next
            ensureDodgeTimer()
            layout(slideFrom: old.center, oldSpot: old)
        case .returnHome:
            returnBallHome(from: current)
            if !VoiceBallDodgeEngine.isNearWatchZone(pointer: pointer, center: home.center, ball: shape.ball) {
                dodgeTimer?.invalidate()
                dodgeTimer = nil
            }
        }
    }

    private func returnBallHomeIfDodged() {
        dodgeEngine.reset()
        guard let current = spot, let home = homeSpot, current.center != home.center else { return }
        returnBallHome(from: current)
    }

    private func returnBallHome(from old: VoiceBallSpot) {
        guard let home = homeSpot else { return }
        let target = VoiceBallSpot(center: home.center, in: screen(at: home.center), ball: shape.ball)
        homeSpot = target
        spot = target
        layout(slideFrom: old.center, oldSpot: old)
    }

    // MARK: 音乐律动

    private func updateMusicTap() {
        let shouldRun = isEnabled && isMusicRhythmEnabled && ready && panel?.isVisible == true && !hiding && trip == nil
            && !ProcessInfo.processInfo.environment.keys.contains("XCTestConfigurationFilePath")
        if shouldRun {
            musicTap.start()
        } else {
            musicTap.stop()
            musicNotes.stop()
        }
    }

    private func sendMusicBeat(_ level: Float) {
        guard ready, panel?.isVisible == true, !hiding else { return }
        let clamped = min(1, max(0, level))
        if let spot {
            if clamped > 0.01 {
                musicNotes.pulse(level: clamped, center: spot.center, ball: shape.ball, screen: screen(at: spot.center))
            } else {
                musicNotes.quiet()
            }
        }
        let formatted = String(format: "%.3f", clamped)
        web?.evaluateJavaScript("window.__tnFloat&&__tnFloat.beat&&__tnFloat.beat(\(formatted))", completionHandler: nil)
    }

    /// 直接从起点平滑滑到终点，不先瞬移到终点再拉回。
    private func slide(panel: NSPanel, from: CGPoint, to: CGPoint, end: CGRect, done: @escaping @MainActor () -> Void) {
        let start = CGRect(x: end.minX + from.x - to.x, y: end.minY + from.y - to.y, width: end.width, height: end.height)
        slideToken += 1
        let token = slideToken
        panel.setFrame(start, display: false)
        sliding = true
        pendingLayout = false
        NSAnimationContext.runAnimationGroup {
            $0.duration = 0.28
            $0.timingFunction = CAMediaTimingFunction(controlPoints: 0.32, 0.72, 0, 1)
            panel.animator().setFrame(end, display: true)
        } completionHandler: { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.sliding, self.slideToken == token else { return }
                self.sliding = false
                done()
            }
        }
    }
}

extension DesktopVoiceBall: WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate {
    private func ours(_ url: URL?) -> Bool {
        guard let base, let url else { return false }
        return base.scheme == url.scheme && LinkPolicy.sameOrigin(base, url)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, ours(message.frameInfo.request.url), let said = VoiceBallMessage.parse(message.body) else { return }
        switch said {
        case .ready(let ball):
            ready = true
            broken = false
            shape = VoiceBallShape(ball: ball)
            tellPage()
            refresh()
        case .shape(let new):
            let wasOpen = shape.box != nil || shape.menu || shape.typing
            let isOpen = new.box != nil || new.menu || new.typing
            shape = new
            if wasOpen && !isOpen {
                dodgeEngine.enterCooldown(at: ProcessInfo.processInfo.systemUptime)
            }
            layout()
            watchOutside(new.menu)
        case .reset: reset()
        case .hide: setEnabled(false)
        case .open(let path):
            MacReminderDelegate.show(path: path)
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, ours(url) else { return decisionHandler(.cancel) }
        if url.path == "/voice/ball" { return decisionHandler(.allow) }
        decisionHandler(.cancel)
        // 小球自己不翻页；要去别的页（比如语音开在电话上时点它），交给主窗口
        if ready, action.targetFrame?.isMainFrame != false { MacReminderDelegate.show(path: LinkPolicy.pathAndQuery(url)) }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let code = (response.response as? HTTPURLResponse)?.statusCode ?? 200
        decisionHandler(code == 200 ? .allow : .cancel)
        if code != 200 { again("HTTP \(code)") }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { again(error.localizedDescription) }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { again(error.localizedDescription) }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { again("page process gone") }

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame frame: WKFrameInfo,
                 type: WKMediaCaptureType, decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        guard type == .microphone, frame.isMainFrame, let page = webView.url, ours(page),
              LinkPolicy.captureMatches(page, scheme: origin.protocol, host: origin.host, port: origin.port)
        else { return decisionHandler(.deny) }
        decisionHandler(.grant)
    }
}

/// 按住球能拖着走，没动就是点一下；别处照网页原来的来。
final class VoiceBallWebView: WKWebView {
    var onBall: ((CGPoint) -> Bool)?
    /// 刚拿起来，小窗还没动。
    var lifted: (() -> Void)?
    var dropped: (() -> Void)?
    var pointer: () -> CGPoint = { NSEvent.mouseLocation }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    /// 右键菜单用网页里小球自己的那份，系统的「重新载入」这些不出。
    override func willOpenMenu(_ menu: NSMenu, with event: NSEvent) { menu.removeAllItems() }

    override func mouseDown(with event: NSEvent) {
        let start = pointer()
        guard !event.modifierFlags.contains(.control), onBall?(start) == true, let window else { return super.mouseDown(with: event) }
        var origin: CGPoint?      // 拿起来那一刻小窗在哪
        while var next = window.nextEvent(matching: [.leftMouseDragged, .leftMouseUp]) {
            if next.type == .leftMouseUp {
                if origin != nil { dropped?() } else { super.mouseDown(with: event); super.mouseUp(with: next) }
                return
            }
            // 高回报率鼠标/触控板常在单帧内积压多条拖拽事件：排空队列只追最新一条，避免同步 IPC 积压卡顿
            if next.timestamp > 0 {
                while let newer = window.nextEvent(matching: .leftMouseDragged, until: .distantPast, inMode: .eventTracking, dequeue: true) {
                    next = newer
                }
            }
            let now = pointer()
            if origin == nil, hypot(now.x - start.x, now.y - start.y) < 4 { continue }      // 手抖一下还是点
            let from = origin ?? window.frame.origin
            if origin == nil { origin = from; lifted?() }
            // 从按下那一刻算总共走了多远：取整后再比对，坐标没变就不发 WindowServer 同步绘制
            let target = CGPoint(x: (from.x + now.x - start.x).rounded(), y: (from.y + now.y - start.y).rounded())
            if target != window.frame.origin { window.setFrameOrigin(target) }
        }
    }
}
