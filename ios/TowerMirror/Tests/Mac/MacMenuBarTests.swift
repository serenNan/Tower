#if os(macOS)
import XCTest
@testable import TowerMac

@MainActor
final class MacMenuBarTests: XCTestCase {
    /// 服务端新版的 `/waitlist/m` 回包（老字段照旧 + 新增 items/counts/running）。
    private let payload = """
    {
      "waitlist": "<div/>", "wlcount": "2", "wlhot": true, "wlidle": false,
      "running": 3,
      "counts": {"all": 3, "work": 2, "personal": 1},
      "items": [
        {"id": "11", "pane": "w2M:pSR", "target": "w2M:pSR", "title": "#11 庚方 · HMM 完善",
         "summary": "两票实跑结果都符合客户的说法", "age": "7 分钟", "min": 7, "urgency": "urgent", "hub": "work"},
        {"id": "", "pane": "w3M:pJ4", "target": "w3M:pJ4", "title": "个人复盘",
         "summary": "", "age": "刚停", "min": 0, "urgency": "normal", "hub": "personal"},
        {"id": "5", "pane": "w1:p5", "target": "w1:p5", "title": "#5 亥方 长荣适配",
         "summary": "只剩后台指令（已跑 11 分钟）", "age": "5 小时", "min": 300, "urgency": "later", "hub": "work"}
      ]
    }
    """

    private func snapshot(_ json: String) throws -> MenuBarSnapshot {
        let data = try JSONDecoder().decode(MenuBarWaitlistPayload.self, from: Data(json.utf8))
        return MenuBarSnapshot(items: data.items ?? [], counts: data.counts, running: data.running,
                               waitingFallback: Int(data.wlcount) ?? 0, structured: data.structured)
    }

    func testDecodesStructuredPayloadAndKeepsLegacyFields() throws {
        let data = try JSONDecoder().decode(MenuBarWaitlistPayload.self, from: Data(payload.utf8))
        XCTAssertTrue(data.structured)
        XCTAssertEqual(data.items?.count, 3)
        XCTAssertEqual(data.counts, MenuBarCounts(all: 3, work: 2, personal: 1))
        XCTAssertEqual(data.running, 3)
        XCTAssertEqual(data.wlcount, "2")  // 老字段还在（老前端照旧用）

        let snap = try snapshot(payload)
        XCTAssertEqual(snap.waiting, 3)
        XCTAssertTrue(snap.hasWaiting)
        XCTAssertEqual(snap.barText, "3")  // 菜单栏只显示在跑纯数字
    }

    func testItemsDecodeIdentityFieldsAndFallbacks() throws {
        let snap = try snapshot(payload)
        let first = snap.items[0]
        XCTAssertEqual(first.urgency, .urgent)
        XCTAssertEqual(first.hub, .work)
        XCTAssertEqual(first.age, "7 分钟")
        XCTAssertEqual(first.displayTitle, "#11 庚方 · HMM 完善")  // name 自带编号就不重复加
        XCTAssertEqual(first.routePath, "/s/w2M%3ApSR")
        XCTAssertTrue(DeepLink.allowed(first.routePath))

        XCTAssertEqual(snap.items[1].hub, .personal)  // 没台账编号也能解
        XCTAssertEqual(snap.items[1].displayTitle, "个人复盘")
        XCTAssertTrue(snap.items[1].summary.isEmpty)

        // 服务端 id/urgency/hub 缺失或给怪值时兜底：不加 #、普通、工作。
        let loose = try snapshot("""
        {"items": [{"pane": "w1:p1", "title": "#7 标题自带", "urgency": "weird"}], "counts": {"all": 1}}
        """)
        XCTAssertEqual(loose.items[0].urgency, .normal)
        XCTAssertEqual(loose.items[0].hub, .work)
        XCTAssertEqual(loose.items[0].displayTitle, "#7 标题自带")
        XCTAssertEqual(loose.items[0].target, "w1:p1")  // target 缺失退回 pane
        XCTAssertEqual(loose.counts, MenuBarCounts(all: 1, work: 0, personal: 0))
    }

    func testLegacyServiceWithoutStructuredFieldsDoesNotCrash() throws {
        // 8792 没重启：只有老字段，结构化字段全缺。
        let data = try JSONDecoder().decode(MenuBarWaitlistPayload.self, from: Data("""
        {"waitlist": "<div/>", "wlcount": "4", "wlhot": false, "wlidle": true}
        """.utf8))
        XCTAssertFalse(data.structured)
        let snap = MenuBarSnapshot(items: data.items ?? [], counts: data.counts, running: data.running,
                                   waitingFallback: Int(data.wlcount) ?? 0, structured: data.structured)
        XCTAssertTrue(snap.items.isEmpty)
        XCTAssertEqual(snap.waiting, 4)  // 老 wlcount 兜住待拍数（橙点还在）
        XCTAssertTrue(snap.hasWaiting)
        XCTAssertNil(snap.barText)  // 没有 running 就不编数字
        XCTAssertTrue(snap.groups(.all).isEmpty)
    }

    func testGroupsByUrgencySkipEmptyGroupsAndFilterByHub() throws {
        let snap = try snapshot(payload)
        XCTAssertEqual(snap.groups(.all).map(\.urgency), [.urgent, .normal, .later])
        XCTAssertEqual(snap.groups(.work).map(\.urgency), [.urgent, .later])  // 空组不显示
        XCTAssertEqual(snap.groups(.personal).map(\.urgency), [.normal])
        XCTAssertEqual(snap.groups(.work).first?.items.map(\.id), ["11"])
        XCTAssertEqual(snap.filtered(.personal).map(\.pane), ["w3M:pJ4"])
        XCTAssertEqual(snap.filtered(.all).count, 3)
    }

    func testHubFilterCounts() throws {
        let snap = try snapshot(payload)
        XCTAssertEqual(MenuBarHubFilter.all.count(snap.counts), 3)
        XCTAssertEqual(MenuBarHubFilter.work.count(snap.counts), 2)
        XCTAssertEqual(MenuBarHubFilter.personal.count(snap.counts), 1)
        XCTAssertEqual(MenuBarHubFilter.allCases.map(\.label), ["全部", "工作", "个人"])
        XCTAssertEqual(MenuBarHub.work.label, "工作")
    }

    func testMinimalBarTextHidesZeroAndShowsRunningOnly() {
        let running = MenuBarSnapshot(items: [], counts: MenuBarCounts(all: 2, work: 2, personal: 0), running: 2)
        XCTAssertEqual(running.barText, "2")
        XCTAssertTrue(running.hasWaiting)
        XCTAssertNil(MenuBarSnapshot(items: [], running: 0).barText)
        XCTAssertNil(MenuBarSnapshot(items: []).barText)  // 老服务没有 running
        XCTAssertFalse(MenuBarSnapshot(items: []).hasWaiting)
    }

    func testRoutePathEncodesColonAndPassesDeepLinkAllowlist() {
        let item = MenuBarWaitItem(id: "A", pane: "w3J:p178", target: "w3J:p178", title: "x", summary: "",
                                   age: "刚停", urgency: .urgent, hub: .work)
        XCTAssertEqual(item.routePath, "/s/w3J%3Ap178")
        XCTAssertTrue(DeepLink.allowed(item.routePath))
        XCTAssertEqual(item.displayTitle, "#A x")  // 服务端 title 没带编号时补上
    }

    func testSPANavigationDetectionAndScript() {
        let base = URL(string: "http://127.0.0.1:8792")!
        let curSession = URL(string: "http://127.0.0.1:8792/s/w3J%3Ap176")!
        let curBoard = URL(string: "http://127.0.0.1:8792/b")!
        let otherHost = URL(string: "http://100.101.102.103:8792/s/w3J%3Ap176")!

        XCTAssertTrue(MacWebController.canUseSPANavigation(currentURL: curSession, targetPath: "/s/w3J%3Ap178", base: base))
        XCTAssertFalse(MacWebController.canUseSPANavigation(currentURL: curSession, targetPath: "/b", base: base))
        XCTAssertFalse(MacWebController.canUseSPANavigation(currentURL: curBoard, targetPath: "/s/w3J%3Ap178", base: base))
        XCTAssertFalse(MacWebController.canUseSPANavigation(currentURL: otherHost, targetPath: "/s/w3J%3Ap178", base: base))

        let script = MacWebController.spaNavigateScript(for: "/s/w3J%3Ap178")
        XCTAssertNotNil(script)
        XCTAssertTrue(script!.contains("PopStateEvent"))
        XCTAssertTrue(script!.contains("/s/w3J%3Ap178"))
    }

    func testStoreRefreshUsesWaitlistEndpointAndFallsBackToPaletteForRunning() async {
        let requested = RequestLog()
        let store = MacMenuBarStore { req in
            await requested.record(req.url?.path ?? "")
            if req.url?.path == "/waitlist/m" { return Data(self.payload.utf8) }
            return Data("""
            [{"id": "A", "pane": "w3J:p178", "title": "跑着", "status": "在跑", "color": "var(--run)"},
             {"id": null, "pane": "w3J:p1", "title": "管家", "status": "空闲", "color": "var(--idle)"}]
            """.utf8)
        }
        await store.refresh(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertTrue(store.isOnline)
        XCTAssertEqual(store.barNumber, "3")  // 新服务给了 running=3，直接照用
        XCTAssertTrue(store.hasWaitingDot)
        let paths = await requested.paths
        XCTAssertEqual(paths, ["/waitlist/m"])  // 有 running 就不再打 palette/m
    }

    func testStoreFallsBackToPaletteWhenServerIsOld() async {
        let requested = RequestLog()
        let store = MacMenuBarStore { req in
            await requested.record(req.url?.path ?? "")
            if req.url?.path == "/waitlist/m" {
                return Data("""
                {"waitlist": "<div/>", "wlcount": "2", "wlhot": true, "wlidle": false}
                """.utf8)
            }
            return Data("""
            [{"id": "A", "pane": "w3J:p178", "title": "跑着", "status": "在跑", "color": "var(--run)"},
             {"id": "B", "pane": "w3J:p179", "title": "也跑着", "status": "在跑", "color": "var(--run)"},
             {"id": null, "pane": "w3J:p1", "title": "管家", "status": "空闲", "color": "var(--idle)"}]
            """.utf8)
        }
        await store.refresh(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertTrue(store.isOnline)
        XCTAssertEqual(store.barNumber, "2")  // 旧服务没有 running：退回 /palette/m 数在跑
        XCTAssertTrue(store.hasWaitingDot)  // wlcount 兜住橙点
        XCTAssertEqual(store.snapshot?.items.count, 0)  // 没有 items 就空列表，不崩
        let paths = await requested.paths
        XCTAssertEqual(paths, ["/waitlist/m", "/palette/m"])

        // palette/m 也拿不到在跑：数字留空，但服务仍算在线。
        let lossy = MacMenuBarStore { req in
            if req.url?.path == "/waitlist/m" {
                return Data(#"{"waitlist": "", "wlcount": ""}"#.utf8)
            }
            throw URLError(.timedOut)
        }
        await lossy.refresh(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertTrue(lossy.isOnline)
        XCTAssertNil(lossy.barNumber)
        XCTAssertFalse(lossy.hasWaitingDot)
    }

    func testStoreOfflineOnFailure() async {
        let store = MacMenuBarStore { _ in throw URLError(.cannotConnectToHost) }
        await store.refresh(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertFalse(store.isOnline)
        XCTAssertNil(store.barNumber)
        XCTAssertFalse(store.hasWaitingDot)
    }

    func testTransientFailureKeepsOnlineUntilThreshold() async {
        let state = Flag()
        let store = MacMenuBarStore { _ in
            if state.shouldFail { throw URLError(.timedOut) }
            return Data(self.payload.utf8)
        }
        await store.refresh(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertTrue(store.isOnline)
        XCTAssertEqual(store.barNumber, "3")

        // 偶发卡顿/超时 1~2 次不闪无信号，保留上次有效状态
        state.shouldFail = true
        for _ in 1..<MacMenuBarStore.offlineFailureThreshold {
            await store.refresh(base: MacMenuBarStore.defaultLocalURL)
            XCTAssertTrue(store.isOnline)
            XCTAssertEqual(store.barNumber, "3")
        }
        // 连续失败达到阈值才判定离线
        await store.refresh(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertFalse(store.isOnline)
        XCTAssertNil(store.barNumber)

        // 恢复成功后失败计数清零，再偶发一次仍保持在线
        state.shouldFail = false
        await store.refresh(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertTrue(store.isOnline)
        state.shouldFail = true
        await store.refresh(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertTrue(store.isOnline)
    }

    func testRightClickEventDetection() {
        XCTAssertTrue(MacMenuBarController.isContextClick(eventType: .rightMouseUp, modifierFlags: []))
        XCTAssertTrue(MacMenuBarController.isContextClick(eventType: .rightMouseDown, modifierFlags: []))
        XCTAssertTrue(MacMenuBarController.isContextClick(eventType: .leftMouseUp, modifierFlags: [.control]))
        XCTAssertFalse(MacMenuBarController.isContextClick(eventType: .leftMouseUp, modifierFlags: []))
    }

    func testContextMenuHasHideActionAndRespectsIsolation() {
        var hidden = false
        let menu = MacMenuBarController.buildContextMenu(
            isolated: false,
            onHide: { hidden = true },
            onRefresh: {}, onOpenMain: {}, onQuit: {}
        )
        let hideItem = menu.items.first { $0.title.contains("隐藏") }
        XCTAssertNotNil(hideItem)
        XCTAssertTrue(hideItem?.isEnabled == true)
        if let item = hideItem, let target = item.target, let action = item.action {
            _ = target.perform(action, with: item)
        }
        XCTAssertTrue(hidden)

        let isoMenu = MacMenuBarController.buildContextMenu(
            isolated: true,
            onHide: {}, onRefresh: {}, onOpenMain: {}, onQuit: {}
        )
        XCTAssertEqual(isoMenu.items.first { $0.title.contains("隐藏") }?.isEnabled, false)
    }

    func testApplyVisibilityPreventsReentrantRecursion() {
        let controller = MacMenuBarController()
        var calls: [Bool] = []
        func sync(_ desired: Bool) {
            controller.applyVisibility(desired: desired) { next in
                calls.append(next)
                // 模拟 AppKit NSStatusItem.isVisible 内部同步写 UserDefaults 再次触发通知
                sync(desired)
            }
        }
        sync(false)
        XCTAssertEqual(calls, [false])
        sync(false)
        XCTAssertEqual(calls, [false])
        sync(true)
        XCTAssertEqual(calls, [false, true])
    }

    private final class Flag: @unchecked Sendable {
        private let lock = NSLock()
        private var flag = false
        var shouldFail: Bool {
            get { lock.lock(); defer { lock.unlock() }; return flag }
            set { lock.lock(); flag = newValue; lock.unlock() }
        }
    }

    private final class Counter: @unchecked Sendable {
        private let lock = NSLock()
        private var n = 0
        func bump() { lock.lock(); n += 1; lock.unlock() }
        var value: Int { lock.lock(); defer { lock.unlock() }; return n }
    }

    func testPollTickSkipsNetworkWhenMenuBarOff() async {
        let hits = Counter()
        var menuBar = false
        let store = MacMenuBarStore(fetcher: { _ in hits.bump(); return Data(self.payload.utf8) },
                                    pollGate: { menuBar })
        await store.pollTick(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertEqual(hits.value, 0)
        XCTAssertNil(store.snapshot)
        menuBar = true
        await store.pollTick(base: MacMenuBarStore.defaultLocalURL)
        XCTAssertEqual(hits.value, 1)
        XCTAssertTrue(store.isOnline)
    }

    func testReevaluateGateReportsResumeOnlyOnOffToOnTransition() async {
        var menuBar = true
        let store = MacMenuBarStore(fetcher: { _ in Data(self.payload.utf8) },
                                    pollGate: { menuBar })
        XCTAssertFalse(store.reevaluateGate())  // 一直开着：不算恢复
        menuBar = false
        XCTAssertFalse(store.reevaluateGate())
        menuBar = true
        XCTAssertTrue(store.reevaluateGate())   // 关 → 开：立刻刷一次
        XCTAssertFalse(store.reevaluateGate())
    }

    /// 主线程同步等后台写偏好时（清理已关会话的标签就是这样），监听方不能反过来等主线程。
    private func assertBackgroundWriteFinishesWhileMainWaits(file: StaticString = #filePath, line: UInt = #line) -> Bool {
        let suite = "MacMenuBarDeadlock.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let done = DispatchSemaphore(value: 0)
        DispatchQueue.global().async { defaults.set(1, forKey: "probe"); done.signal() }
        let finished = done.wait(timeout: .now() + 2) == .success
        XCTAssertTrue(finished, "后台写偏好被监听方卡住，主线程会死锁", file: file, line: line)
        return finished
    }

    func testStoreDefaultsObserverDoesNotDeadlockTabCleanup() async {
        let checked = expectation(description: "偏好变化后仍会重新判断轮询开关")
        checked.assertForOverFulfill = false
        let store = MacMenuBarStore(fetcher: { _ in Data() }, pollGate: { checked.fulfill(); return true })
        store.observeDefaults()
        guard assertBackgroundWriteFinishesWhileMainWaits() else { return }

        // 真实路径：主线程清掉已关会话的标签分组，旧写法会永远卡在这里。
        let suite = "MacMenuBarTabCleanup.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let tabs = BrowserTabStore(defaults: defaults)
        var group = BrowserTabGroup()
        _ = group.add(title: "已关会话")
        tabs.save(group, for: "Example", pane: "gone")
        tabs.flush()
        tabs.removePane("gone")
        XCTAssertEqual(tabs.panes(), [])
        await fulfillment(of: [checked], timeout: 2)
    }

    func testControllerDefaultsObserverDoesNotBlockBackgroundWrite() {
        let controller = MacMenuBarController()
        controller.observeDefaults()
        _ = assertBackgroundWriteFinishesWhileMainWaits()
        withExtendedLifetime(controller) {}
    }

    func testRequestUsesWaitlistPathAndBearerOnlyForPublicTunnel() {
        let local = MacMenuBarStore.request(base: MacMenuBarStore.defaultLocalURL, path: "waitlist/m", token: "t")
        XCTAssertEqual(local.url?.path, "/waitlist/m")
        XCTAssertNil(local.value(forHTTPHeaderField: "Authorization"))  // 本机不走 token

        let publicBase = URL(string: "https://tower-demo.trycloudflare.com")!  // 只有公网隧道才带 Bearer
        let publicReq = MacMenuBarStore.request(base: publicBase, path: "waitlist/m", token: "t")
        XCTAssertEqual(publicReq.value(forHTTPHeaderField: "Authorization"), "Bearer t")
    }

    func testEmptyTaskIDItemsHaveDistinctIdentities() {
        let a = MenuBarWaitItem(id: "", pane: "w3M:p1", target: "w3M:p1", title: "日报台", summary: "", age: "刚停", urgency: .normal, hub: .personal)
        let b = MenuBarWaitItem(id: "", pane: "w3M:p2", target: "w3M:p2", title: "总管", summary: "", age: "1 分钟", urgency: .normal, hub: .personal)
        XCTAssertEqual(a.id, b.id)
        XCTAssertNotEqual(a.identity, b.identity)
        XCTAssertEqual(Set([a.identity, b.identity]), ["w3M:p1", "w3M:p2"])
    }
}

/// 记录 store 打了哪些接口（Fetcher 是 @Sendable，跨线程写要上锁）。
private actor RequestLog {
    private(set) var paths: [String] = []

    func record(_ path: String) { paths.append(path) }
}
#endif
