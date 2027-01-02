#if TOWER_CHROMIUM
import AppKit
import CryptoKit

@MainActor
final class BrowserAgentControl: NSObject {
    private(set) weak var panel: MacBrowserPanel?
    private(set) var sessions: [String: BrowserAgentSession] = [:]
    private(set) var selections: [String: MacBrowserRuntimeGroup] = [:]
    var navigationTarget: (URL) -> Bool = BrowserAgentNavigation.external
    private var resolving: [String: UUID] = [:]
    var allowed: (String, URL) -> Bool = { _, _ in false }
    /// 某个窗口现在是哪个会话；连不上 Tower 服务时抛错，和「对不上」分开。
    var resolve: (String) async throws -> String? = { _ in nil }
    /// Tower 上锁后谁也不能操作网页。
    var locked: () -> Bool = { false }
    /// 没点开过的、刚换了会话号的会话，找不到自己的通信口就来敲这扇门。
    private var door: BrowserAgentSocket?
    /// 会话 AI 要用网页了，展开右侧让用户看见。后一个参数为真时用户收起过也展开：这一轮刚开始，或用户点了「查看」。
    var reveal: (String, Bool) -> Void = { _, _ in }
    /// 当前 Tower 服务地址；会话没打开过浏览器面板时用它拉公司清单。
    var base: () -> URL? = { nil }
    /// 每份存好的账号最近几次填密码的时间。
    var fills: [String: [ContinuousClock.Instant]] = [:]
    /// 每家公司的登录空间里代填过的密码。同一空间登录是通的，新标签、重新打开的页、别的会话都可能显示出来，一直遮到退出 Tower；只在内存里。
    var masks: [String: BrowserAgentMask] = [:]
    /// 仅自检用：弹窗不显示到屏幕上，按取消处理。
    var hidesDialogs = false
    /// 仅自检用：本该弹给用户的选文件框有几次。
    var panelsHeld = 0
    /// 网页最后是谁动的。
    let hands = BrowserAgentHands()
    /// 停用期间会话 AI 又想操作的窗口，等用户点「允许」或「不用」。
    var asks: [String: BrowserActivity] = [:]
    var activityChanged: () -> Void = {}
    func activity(for pane: String) -> BrowserActivity? { asks[pane] ?? sessions[pane]?.activity }

    func payload(for pane: String) -> [String: Any]? {
        if let asked = consentPayload(for: pane) { return asked }
        guard let session = sessions[pane], let activity = session.activity,
              !activity.finished || validTarget(pane, activity.id) else { return nil }
        return ["pane": pane, "sid": session.sid, "id": activity.id.uuidString, "host": activity.host,
                "message": activity.message, "finished": activity.finished,
                "userId": activity.userId, "replyId": activity.replyId, "sendId": activity.sendId]
    }

    func bindAnchor(_ pane: String, id: UUID, user: String, reply: String, send: String) {
        if asks[pane]?.id == id { asks[pane]?.bindAnchor(user: user, reply: reply, send: send); return }
        guard let session = sessions[pane], session.activity?.id == id else { return }
        session.activity?.bindAnchor(user: user, reply: reply, send: send)
    }

    func endActivity(_ pane: String, id: UUID) {
        guard let session = sessions[pane], let activity = session.activity, activity.id == id else { return }
        if !activity.finished { panel?.store.pauseAgent(true, for: pane, by: .chat) }
        session.stop()
    }

    private func validTarget(_ pane: String, _ id: UUID) -> Bool {
        guard let session = sessions[pane], let activity = session.activity, activity.id == id,
              let group = selections[pane], group.state.selectedID == activity.tab,
              let page = group.tabs[activity.tab]?.page as? ChromiumPage, page === session.targetPage, let url = page.url,
              !activity.finished || (!page.isLoading && url == session.targetURL) else { return false }
        return allowed(pane, page.site ?? url)
    }

    func visitActivity(_ pane: String, id: UUID, visit: @escaping () -> Void) {
        guard validTarget(pane, id), let session = sessions[pane] else { return }
        let stamp = session.generation
        Task { [weak self] in
            guard let self, (try? await self.confirm(pane, session, stamp)) == true, self.validTarget(pane, id) else { return }
            visit()
        }
    }
    var active: Bool { panel?.pane.flatMap { sessions[$0] }?.active == true }

    func attach(_ panel: MacBrowserPanel) {
        self.panel = panel
        panel.controls.agentButton.target = self
        panel.controls.agentButton.action = #selector(toggle)
        hands.watch()
        refresh()
    }

    func observe(_ pane: String) {
        guard resolving[pane] == nil else { return }
        let stamp = UUID()
        resolving[pane] = stamp
        Task { [weak self] in
            guard let self else { return }
            defer { if self.resolving[pane] == stamp { self.resolving[pane] = nil } }
            do {
                let identity = try await self.resolve(pane)
                guard self.resolving[pane] == stamp else { return }
                guard let sid = identity, !sid.isEmpty else {
                    self.sessions[pane]?.stop(); return
                }
                guard self.sessions[pane]?.sid != sid else { return }
                try self.register(pane, sid)
                self.refresh()
            } catch { NSLog("BrowserAgent: registration failed (%ld)", (error as NSError).code) }
        }
    }

    private func register(_ pane: String, _ sid: String) throws {
        guard let panel else { return }
        asks[pane] = nil  // 上一个会话问的，不能算到新会话头上
        sessions.removeValue(forKey: pane)?.stop()
        let owner = Data(SHA256.hash(data: Data(sid.utf8))).base64EncodedString()
        panel.store.bindAgent(owner, for: pane, keepsPages: panel.tabStore.keepsPages(pane))
        let session = BrowserAgentSession(sid: sid)
        session.changed = { [weak self] in self?.refresh() }
        session.socket = try BrowserAgentSocket(BrowserAgentSocket.key(pane, sid)) { [weak self, weak session] request, reply in
            guard let self, let session, self.sessions[pane] === session,
                  request.pane == pane, request.sid == sid else {
                reply(["ok":false, "error":"会话不匹配"]); return
            }
            self.receive(request, session, reply)
        }
        sessions[pane] = session
    }

    /// 连着 Tower 时门一直开着。
    func open() {
        guard door == nil else { return }
        do { door = try BrowserAgentSocket("door") { [weak self] in self?.admit($0, $1) } }
        catch { NSLog("BrowserAgent: door failed (%ld)", (error as NSError).code) }
    }

    /// 有会话敲门：核对在线名单，对得上就当场接上，不用用户先去点开它。
    private func admit(_ request: BrowserAgentRequest, _ reply: @escaping BrowserAgentSocket.Reply) {
        let pane = request.pane, sid = request.sid
        Task { [weak self] in
            do {
                guard let self else { throw BrowserAgentFailure("Tower 正在关闭") }
                guard try await self.identity(pane) == sid, self.door != nil else {
                    throw BrowserAgentFailure(self.locked() ? self.refusal(pane) : "")
                }
                if self.sessions[pane]?.sid != sid { try self.register(pane, sid); self.refresh() }
                reply(["ok": true])
            } catch { reply(["ok": false, "error": (error as? BrowserAgentFailure)?.reason ?? ""]) }
        }
    }

    func select(_ group: MacBrowserRuntimeGroup) {
        guard let pane = group.pane else { return }
        if selections[pane] !== group || sessions[pane]?.activity?.tab != group.state.selectedID {
            sessions[pane]?.stop()
        }
        selections[pane] = group
        if sessions[pane] == nil { observe(pane) }
        refresh()
    }

    func isActive(_ group: MacBrowserRuntimeGroup) -> Bool {
        guard let pane = group.pane else { return false }
        return selections[pane] === group && sessions[pane]?.active == true
    }

    /// 这时开始的下载算不算会话 AI 引起的：正在控制，或它的动作弹出了网页弹窗、停下来等用户点。
    func causes(_ group: MacBrowserRuntimeGroup) -> Bool {
        isActive(group) || group.prompted.map { .now - $0 < .seconds(300) } == true
    }

    /// 会话 AI 正在操作或刚操作完：这时弹出的新窗口算它点出来的，不切走它的页面。
    func isActing(_ group: MacBrowserRuntimeGroup) -> Bool {
        guard isActive(group), let session = group.pane.flatMap({ sessions[$0] }) else { return false }
        return session.busy || ContinuousClock.now - session.acted < .seconds(5)
    }

    /// 网页这时进全屏，是不是会话 AI 点出来的：它刚往网页里点过、按过才算；光在读、在等、在滚动，就是用户点的。
    func isTouching(_ group: MacBrowserRuntimeGroup) -> Bool {
        guard isActive(group), let session = group.pane.flatMap({ sessions[$0] }), let driver = session.driver, let touched = driver.touched else { return false }
        return session.busy && driver.pressed || ContinuousClock.now - touched < .seconds(5)
    }

    private static let watching = "用户正在全屏看这个标签"
    private static let leaving = watching + "，先别动它；要接着做就用 new_tab 另开一个标签，或等用户退出全屏"

    /// 用户正全屏看着的标签，会话 AI 不能动。
    func leaveAlone(_ page: NSView) throws {
        if BrowserTheater.holds(page) { throw BrowserAgentFailure(Self.leaving) }
    }

    /// 网页关掉了会话 AI 正停着的窗口：说清楚现在在哪，别让它当成出错。
    func closing(_ tab: UUID, in group: MacBrowserRuntimeGroup) {
        guard isActive(group), group.state.selectedID == tab, let session = group.pane.flatMap({ sessions[$0] }) else { return }
        session.stop(reason: "网页关掉了这个窗口，已回到打开它的那一页", certain: true)
    }

    /// 网页开始加载：控制保留；进行中的动作会核对是否换了页，换了就停手。
    func loading(_ group: MacBrowserRuntimeGroup) {
        guard let pane = group.pane, selections[pane] === group, let session = sessions[pane], !session.navigating else { return }
        if let driver = session.driver { driver.mayChange() } else { session.stop() }
    }

    /// 网页弹窗把页面停住了：立刻把弹窗文字交回会话 AI，由用户点选，不等到超时。
    func dialog(_ text: String, in group: MacBrowserRuntimeGroup, tab: UUID) -> Bool {
        if let pane = group.pane, selections[pane] === group, group.state.selectedID == tab, let session = sessions[pane], session.active {
            group.prompted = .now
            session.stop(reason: "网页弹窗「\(BrowserAgentTree.clean(session.hide(BrowserAgentTree.clean(text), filled: filled(group.company)), 200))」，要用户在 Mac 上点选", certain: true)
        }
        return hidesDialogs
    }

    func invalidate(_ group: MacBrowserRuntimeGroup) {
        if let pane = group.pane, selections[pane] === group { sessions[pane]?.stop() }
    }

    func validateTarget(_ group: MacBrowserRuntimeGroup) {
        if let pane = group.pane, selections[pane] === group, let activity = sessions[pane]?.activity,
           activity.finished, !validTarget(pane, activity.id) { invalidate(group) }
        guard let pane = group.pane, selections[pane] === group, let session = sessions[pane] else { return }
        // 正在打开网页时用户点了全屏。眼前还是旧的那页：不换了，免得看到一半没了；新的已经换上：让它接着加载。
        if session.navigating, let page = group.tabs[group.state.selectedID]?.page, BrowserTheater.holds(page.pageView) {
            if !session.landed { page.stopLoading() }
            session.stop(reason: (session.landed ? "网页已经打开，" : "") + Self.leaving, certain: true)
        }
        guard let driver = session.driver else { return }
        guard driver.valid() else {
            if let page = driver.view, BrowserTheater.holds(page) { session.stop(reason: Self.watching) } else { invalidate(group) }
            return
        }
        if let host = session.targetPage?.url?.host, session.activity?.host != host {
            session.activity?.host = host
            refresh()
        }
    }

    func prune(keeping alive: Set<String>) {
        for pane in Set(sessions.keys).union(resolving.keys).union(selections.keys).union(asks.keys).subtracting(alive) {
            asks[pane] = nil
            resolving[pane] = nil
            sessions.removeValue(forKey: pane)?.stop()
            selections[pane] = nil
        }
        refresh()
    }

    func revoke() {
        door = nil
        prune(keeping: [])
    }

    func refresh() {
        activityChanged()
        guard let panel, let pane = panel.pane else { return }
        let button = panel.controls.agentButton
        let paused = panel.store.agentPaused(pane)
        button.title = paused ? "允许 AI" : active ? "收回控制" : "AI 自动接管"
        button.toolTip = paused ? "已停用，点击恢复本会话自动接管" : "AI 可操作本会话选中网页，切走仍可继续。点击停用"
        button.setAccessibilityHelp(button.toolTip)
        button.bezelColor = active ? .systemOrange : nil
        showConsent(pane)
    }

    @objc private func toggle() {
        guard let panel, let pane = panel.pane else { return }
        guard !panel.store.agentPaused(pane) else { allow(pane); return }
        panel.store.pauseAgent(true, for: pane, by: .button)
        sessions[pane]?.stop()
        refresh()
    }

    private func receive(_ request: BrowserAgentRequest, _ session: BrowserAgentSession,
                         _ reply: @escaping BrowserAgentSocket.Reply) {
        let pane = request.pane
        let stamp = session.generation
        // 不管哪条路出去的，出门前都再遮一遍代填过的密码。
        let reply: BrowserAgentSocket.Reply = { [weak self] in reply(self?.filled(self?.selections[pane]?.company).hide($0) ?? $0) }
        guard !session.checking else { reply(["ok":false, "error":"正在核对会话"]); return }
        session.checking = true
        Task { [weak self] in
            defer { session.checking = false }
            do {
                guard let self, let panel = self.panel else { throw BrowserAgentFailure("Tower 正在关闭") }
                guard try await self.confirm(pane, session, stamp) else {
                    if request.action != "release" { self.wants(pane) }
                    throw BrowserAgentFailure(self.refusal(pane))
                }
                if !["release", "tabs", "new_tab"].contains(request.action), let group = self.selections[pane],
                   let page = group.tabs[group.state.selectedID]?.page.pageView { try self.leaveAlone(page) }
                switch request.action {
                case "release":
                    session.stop(released: true)
                    self.selections[pane]?.prompted = nil
                    reply(["ok": true])
                case "tabs", "tab", "company":
                    reply(await self.manage(request, session, panel))
                case let action where BrowserAgentNavigation.actions.contains(action):
                    reply(await self.navigate(request, session, panel))
                default:
                    self.operate(request, session, panel, reply)
                }
            } catch { reply(["ok": false, "error": (error as? BrowserAgentFailure)?.reason ?? "操作已取消"]) }
        }
    }

    private func operate(_ request: BrowserAgentRequest, _ session: BrowserAgentSession, _ panel: MacBrowserPanel,
                         _ reply: @escaping BrowserAgentSocket.Reply) {
        let pane = request.pane
        let (group, runtime) = ready(pane, panel)
        guard let page = runtime.page as? ChromiumPage,
              let url = page.url == nil ? group.state.current.url : page.site else {
            reply(annotate(["ok": false, "error": "当前标签是空白页，先用 navigate 打开网址"], group, panel)); return
        }
        guard allowed(pane, url) else { reply(["ok": false, "error": "Tower 自己的页面不能操作，或 Mac 端已锁定"]); return }
        if session.driver == nil { start(session, pane, group, runtime, page, url) }
        guard let driver = session.driver, driver.valid() else {
            session.stop(); reply(["ok": false, "error": "网页刚被切换，请重新读取页面"]); return
        }
        session.execute(driver, request) { [weak self, weak group, weak panel] result in
            guard let self, let group, let panel, ["snapshot", "screenshot"].contains(request.action) || result["navigated"] != nil
            else { reply(result); return }
            reply(self.annotate(result, group, panel))
        }
    }

    /// 取本会话选中的网页；没在 Mac 上显示时直接在后台建好，不动用户正在看的内容。
    func ready(_ pane: String, _ panel: MacBrowserPanel) -> (MacBrowserRuntimeGroup, MacBrowserTabRuntime) {
        reveal(pane, sessions[pane]?.begin() ?? true)
        let group = selections[pane] ?? panel.group(for: panel.savedCompany(forPane: pane), pane: pane)
        return (group, mount(group, panel))
    }

    /// 让分组的当前标签可用：建页、给后台页一个正常窗口的尺寸，并登记为本会话的操作对象。
    func mount(_ group: MacBrowserRuntimeGroup, _ panel: MacBrowserPanel) -> MacBrowserTabRuntime {
        let runtime = panel.ensureRuntime(group.state.current, in: group)!
        if runtime.agentHost.superview == nil, runtime.agentHost.bounds.width < 300 {
            let size = panel.webHost.bounds.size
            runtime.agentHost.setFrameSize(size.width >= 300 && size.height >= 300 ? size : NSSize(width: 1280, height: 800))
        }
        select(group)
        return runtime
    }

    /// 附上当前用的公司登录空间；没选过公司就明说，免得拿错客户的登录去操作。
    func annotate(_ result: [String: Any], _ group: MacBrowserRuntimeGroup, _ panel: MacBrowserPanel) -> [String: Any] {
        var result = result
        result["company"] = group.company ?? "未选公司"
        if group.company == nil {
            result["notice"] = "没选公司，用的是临时空间，登录不保留；涉及客户账号先用 company 选"
        } else if let pane = group.pane, (panel.tenants.companyRecord(forPane: pane) ?? "").isEmpty {
            result["notice"] = "没选过公司，用的是默认登录空间；涉及客户账号先用 company 选"
        }
        return result
    }

    /// 没让操作的原因：前两种要用户处理，会话自己变了的重新读取就能接着做。
    func refusal(_ pane: String) -> String {
        locked() ? "Mac 上的 Tower 锁着，要用户解锁后才能继续"
            : panel?.store.agentPaused(pane) == true ? stoppedReason(pane)
            : "会话刚变化，请重新读取页面"
    }

    /// 这个窗口现在是哪个会话。
    /// Tower 服务一天要重启很多次，那几秒问不到就等一等；一直问不到也只说连不上，不能当成用户收回。
    private func identity(_ pane: String) async throws -> String? {
        let end = ContinuousClock.now + .seconds(6)
        while true {
            do { return try await resolve(pane) } catch {
                guard ContinuousClock.now < end else { throw BrowserAgentFailure("暂时连不上 Tower 服务，多半正在重启；过几秒重新读取页面再继续") }
                try await Task.sleep(for: .milliseconds(400))
            }
        }
    }

    /// 还是不是原来那个会话、用户有没有收回。
    func confirm(_ pane: String, _ session: BrowserAgentSession, _ stamp: UUID) async throws -> Bool {
        let identity = try await self.identity(pane)
        guard sessions[pane] === session, session.generation == stamp else { return false }
        guard identity == session.sid, let panel, !panel.store.agentPaused(pane) else {
            session.stop()
            if let identity, identity != session.sid { observe(pane) }
            return false
        }
        return true
    }

    func start(_ session: BrowserAgentSession, _ pane: String, _ group: MacBrowserRuntimeGroup,
                       _ runtime: MacBrowserTabRuntime, _ page: ChromiumPage, _ url: URL) {
        let stamp = session.generation
        _ = runtime.agentHost
        let feedback = BrowserAgentFeedback(frame: .zero)
        let driver = BrowserAgentPage(view: page.view, feedback: feedback)
        driver.touching = { [weak self, weak page] in
            guard let self, let page else { return }
            self.hands.agentTouched(page.view)
        }
        driver.confirmIdentity = { [weak self, weak session] in
            guard let self, let session else { return false }
            return try await self.confirm(pane, session, stamp)
        }
        session.extend()
        driver.valid = { [weak self, weak session, weak group, weak runtime, weak page] in
            guard let self, let session, let group, let runtime, let page, let panel = self.panel,
                  self.sessions[pane] === session, session.generation == stamp, ContinuousClock.now < session.deadline,
                  !panel.store.agentPaused(pane), self.selections[pane] === group,
                  group.tabs[group.state.selectedID] === runtime, runtime.page === page,
                  page.view.superview === runtime.agentHost else { return false }
            guard let now = page.url else { return true }
            return now.scheme?.lowercased() == "about" || page.site.map { self.allowed(pane, $0) } == true
        }
        driver.withheld = { [weak self] in self?.panel?.accounts.owns($0) != false }
        driver.loading = { [weak page] in page?.isLoading == true }
        driver.address = { [weak page] in page?.url }
        driver.departures = { [weak page] in page?.departures ?? 0 }
        driver.tabCount = { [weak group] in group?.state.tabs.count ?? 0 }
        driver.bud = { [weak group, tab = runtime.id] in
            let blank = group?.tabs.values.filter { $0.opener == tab && ["", "about:blank"].contains($0.page.url?.absoluteString ?? "") } ?? []
            return blank.isEmpty ? nil : blank.contains { $0.page.isLoading }
        }
        let company = group.company
        driver.filled = { [weak self] in self?.filled(company) ?? .init() }
        driver.keep = { [weak self] in self?.keep($0, company) }
        driver.account = { [weak self, weak group, weak page] password in
            guard let self, let group, let page else { throw CancellationError() }
            return try self.account(page, group, password: password)
        }
        driver.loginHint = { [weak self, weak group, weak page] in
            guard let self, let group, let page else { return "" }
            return self.loginHint(page, group)
        }
        // own 只要这个标签和它弹出的窗口里下的。标签关掉后就收不到下载进展了，别一直报「正在下载」。
        driver.downloads = { [weak group, tab = runtime.id] own in
            group?.downloads.filter {
                $0.controlled && (!own || $0.tab == tab || $0.opener == tab) && ($0.state != .started || group?.tabs[$0.tab] != nil)
            } ?? []
        }
        session.targetURL = page.url ?? url
        session.targetPage = page
        session.activity = BrowserActivity(pane: pane, tab: runtime.id, host: url.host ?? "网页")
        session.feedback = feedback
        session.driver = driver
        feedback.mount(page.view) { [weak self, weak session] in
            guard let self, let session, self.sessions[pane] === session, session.generation == stamp else { return }
            self.panel?.store.pauseAgent(true, for: pane, by: .overlay)
            session.stop()
        }
        refresh()
    }
}
#endif
