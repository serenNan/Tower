import SwiftUI

@main
struct TowerMacApp: App {
    @NSApplicationDelegateAdaptor(MacReminderDelegate.self) private var notificationDelegate
    @StateObject private var model = AppModel()
    @StateObject private var menuBar = MacMenuBarStore()
    @Environment(\.scenePhase) private var phase
    @Environment(\.openWindow) private var openWindow

    init() {
        // 内核自检：构建脚本据此确认产物真是 Chromium 内核，而不是挂着 WebKit 壳。
        if CommandLine.arguments.contains("--print-browser-kernel") {
            print(BrowserKernel.active)
            exit(BrowserKernel.active == "tower-browser-kernel:chromium" ? 0 : 1)
        }
        TestHostDefaultsGuard.install()
        #if TOWER_CHROMIUM
        TowerPrepareChromiumApplication()
        TowerSetBrowserLock { BrowserLock.start($0) }
        if CommandLine.arguments.contains("--verify-chromium-agent-input") {
            exit(Self.verifyBrowserAgentInput())
        }
        if CommandLine.arguments.contains("--verify-chromium-agent") {
            exit(Self.verifyBrowserAgent())
        }
        if CommandLine.arguments.contains("--verify-chromium-panel") {
            exit(Self.verifyChromiumPanel())
        }
        if CommandLine.arguments.contains("--verify-chromium-bridge") {
            exit(Self.verifyChromiumBridge())
        }
        // 前两项只看标题与求值：网页加载成功但内容区整片黑时它们照样退 0，故另有像素自检。
        if CommandLine.arguments.contains("--verify-chromium-pixels") {
            exit(Self.verifyChromiumPixels())
        }
        #endif
        // 去掉 App Sandbox 后数据目录换成非容器路径，老用户首次启动搬一次。
        // 必须排在最前：后面每一步都可能读 defaults 或数据目录，晚搬会被「已有键不覆盖」挡住。
        // 也可单独触发（不建窗口），用于验证与故障排查。
        if CommandLine.arguments.contains("--migrate-sandbox-data") {
            let ok = SandboxDataMigration.run(fileManager: .default,
                                              home: FileManager.default.homeDirectoryForCurrentUser,
                                              defaults: .standard)
            exit(ok ? 0 : 1)
        }
        if CommandLine.arguments.dropFirst().first == "--session-notify" {
            exit(MacReminderCommand.run(arguments: CommandLine.arguments))
        }
        SandboxDataMigration.runIfNeeded()
        if CommandLine.arguments.contains("--reminder-notify") {
            exit(MacReminderCommand.run(arguments: CommandLine.arguments))
        }
        // 只在本次明确批准的启动参数下把已验证的 bookmark 原样迁到导入 key；否则无副作用。
        MacDropImportConsent.migrateIfRequested(arguments: CommandLine.arguments)
    }

    #if TOWER_CHROMIUM
    /// 自检用的本地页面：构建机断网、外网站点不可达时也能验证内核。
    private static let verifyHTML = """
    <!doctype html><html><head><title>Tower Chromium Self Check</title></head>
    <body><h1>self check</h1><p>repeat me</p><p>repeat me</p></body></html>
    """

    /// 纯色自检页：整页洋红。黑屏时中心像素必然不是这个色，标题却照样会变成自检页的标题。
    private static let solidVerifyHTML = """
    <!doctype html><html><head><title>Tower Pixel Self Check</title></head><body style="margin:0"><canvas id="c" width="32" height="32" style="position:fixed;inset:0;width:100%;height:100%"></canvas><script>const c=document.getElementById('c').getContext('2d');c.fillStyle='#ff00ff';c.fillRect(0,0,32,32);</script></body></html>
    """

    /// 整页换成青色，免得把上一页的旧画面当成画出来了；左上角放一小段 HDR 视频（640×480 单色，够高才会走硬解），放出几帧后标题变成 HDR Shown。
    private static let hdrVerifyHTML = solidVerifyHTML.replacingOccurrences(of: "#ff00ff", with: "#00ffff").replacingOccurrences(of: "</body>", with: """
    <video muted autoplay loop style="position:fixed;left:0;top:0;width:120px;height:90px" src="data:video/webm;base64,GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAKxEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHYTbuMU6uEElTDZ1OsggEzTbuMU6uEHFO7a1OsggKb7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsirXsYMPQkBNgI1MYXZmNjIuMTIuMTAxV0GNTGF2ZjYyLjEyLjEwMUSJiECPQAAAAAAAFlSua9auAQAAAAAAAE3XgQFzxYhv7I7xRTVIHpyBACK1nIN1bmSIgQCGhVZfVlA5g4EBI+ODhAvrwgDgnrCCAoC6ggHgmoECVbCQVbqBElWxgQlVu4EJVbmBARJUw2dAgHNzoGPAgGfImkWjh0VOQ09ERVJEh41MYXZmNjIuMTIuMTAxc3PaY8CLY8WIb+yO8UU1SB5nyKVFo4dFTkNPREVSRIeYTGF2YzYyLjI4LjEwMSBsaWJ2cHgtdnA5Z8ihRaOIRFVSQVRJT05Eh5MwMDowMDowMS4wMDAwMDAwMDAAH0O2dUDc54EAo86BAACAkkmDQlAT+A77ABwSDgy4CAAwYfI7to3Cr6R2F+gAAAAAFBMvc103q8U8aPDjp40eHOQ8RTgAEy9zXTerxTxo8OOnjR4c5DxFOACjoYEAyACWAECSHABf4QACACasAAAAAAAFWED84H5YQPzgfqOggQGQAJYAQJIcAF8BAAGAIAAAAAAABVhA/OB+WED84H6joIECWACWAECSHABf4QABgCAAAAAAAAVYQPzgflhA/OB+o6CBAyAAlgBAkhwAXcEAAYAgAAAAAAAFWED84H5YQPzgfhxTu2uRu4+zgQC3iveBAfGCAbnwgQM="></video><script>const v=document.querySelector('video');let n=0;const f=()=>{if(++n===4)document.title='HDR Shown';v.requestVideoFrameCallback(f)};v.requestVideoFrameCallback(f);</script></body>
    """)

    private static func serveVerifyPage() -> URL? { serveVerifyPage(verifyHTML) }

    /// 起一个只回这一页的本机端口，返回访问 URL；端口已被占则顺延。
    static func serveVerifyPage(_ html: String) -> URL? {
        var fd: Int32 = -1
        var port: UInt16 = 0
        for candidate in UInt16(49_000)...UInt16(49_100) {
            let socketFD = socket(AF_INET, SOCK_STREAM, 0)
            guard socketFD >= 0 else { continue }
            var reuse: Int32 = 1
            setsockopt(socketFD, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))
            var address = sockaddr_in()
            address.sin_family = sa_family_t(AF_INET)
            address.sin_port = candidate.bigEndian
            address.sin_addr.s_addr = inet_addr("127.0.0.1")
            address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
            let bound = withUnsafePointer(to: &address) { pointer in
                pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(socketFD, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
            }
            if bound == 0, listen(socketFD, 8) == 0 { fd = socketFD; port = candidate; break }
            close(socketFD)
        }
        guard fd >= 0, let url = URL(string: "http://127.0.0.1:\(port)/") else { return nil }
        // 写失败（浏览器预连接或提前断开）不影响自检结论，但不能让它带走进程：
        // 未忽略 SIGPIPE 时写到已关闭的套接字会直接终止进程，自检就成了偶发失败。
        DispatchQueue.global().async {
            let body = Array(html.utf8)
            let head = Array("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: \(body.count)\r\nConnection: close\r\n\r\n".utf8)
            while true {
                let client = accept(fd, nil, nil)
                if client < 0 { return }
                var noSignal: Int32 = 1
                setsockopt(client, SOL_SOCKET, SO_NOSIGPIPE, &noSignal, socklen_t(MemoryLayout<Int32>.size))
                // 先把请求头读掉再回包：不回读就 close 会让浏览器侧看到 RST。
                var buffer = [UInt8](repeating: 0, count: 1024)
                var timeout = timeval(tv_sec: 1, tv_usec: 0)
                setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout.size(ofValue: timeout)))
                guard recv(client, &buffer, buffer.count, 0) > 0 else { close(client); continue }
                writeAll(client, head)
                writeAll(client, body)
                shutdown(client, Int32(SHUT_WR))
                close(client)
            }
        }
        return url
    }

    /// 写满整个 buffer；部分写是常态，一次 write 就 close 会截断响应体。
    private static func writeAll(_ fd: Int32, _ bytes: [UInt8]) {
        var offset = 0
        while offset < bytes.count {
            let written = bytes.withUnsafeBytes { raw in
                write(fd, raw.baseAddress!.advanced(by: offset), bytes.count - offset)
            }
            if written <= 0 { return }
            offset += written
        }
    }

    @MainActor private static func verifyChromiumPanel() -> Int32 {
        NSApp.setActivationPolicy(.prohibited)
        let defaults = UserDefaults(suiteName: UUID().uuidString)!
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
            tabs: BrowserTabStore(defaults: defaults), history: ChromeHistory(defaults: defaults, importDirectory: nil))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 700, height: 500),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.contentViewController = panel
        panel.switchPane("integration-test")
        guard let page = serveVerifyPage() else {
            print("Tower Chromium panel check failed: 无法起本地自检端口"); return 1
        }
        panel.controls.submit?(page.absoluteString)
        let deadline = Date().addingTimeInterval(35)
        while Date() < deadline {
            RunLoop.main.run(until: Date().addingTimeInterval(0.03))
            let state = panel.currentGroup.state.current
            if state.title.lowercased().contains("self check"), panel.currentRuntime.page.pageView.window === window {
                print("Tower address bar loaded the local self check page in the embedded Chromium view")
                panel.currentRuntime.close()
                return 0
            }
        }
        print("Tower Chromium panel check failed; application class:", type(of: NSApp!))
        return 1
    }

    /// 走真实面板路径验证「网页真的画出来了」：面板 + 窗口 + 内嵌 Chromium 视图从零尺寸起步，
    /// 加载纯色页后抓窗口像素。标题加载成功但内容整片黑时，前面两项自检都是绿的，只有这项能挡住。
    /// 窗口放在屏幕角落、不激活（activationPolicy 为 prohibited，不抢用户焦点），验完立刻关。
    @MainActor private static func verifyChromiumPixels() -> Int32 {
        NSApp.setActivationPolicy(.prohibited)
        NSApp.finishLaunching()
        // 退 2 专门表示「自己拿不到窗口像素」：锁屏、无图形会话、截图被拒都算环境限制，
        // 和「真抓到像素但内容区是黑的」要分开——后者才是要挡的黑屏回归。
        guard WindowPixelProbe.isAvailable else {
            print("Tower Chromium pixels check skipped: 当前系统没有窗口截图接口，无法验证内容区像素")
            return 2
        }
        let defaults = UserDefaults(suiteName: UUID().uuidString)!
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
            tabs: BrowserTabStore(defaults: defaults), history: ChromeHistory(defaults: defaults, importDirectory: nil))
        let window = NSWindow(contentRect: NSRect(x: 60, y: 60, width: 780, height: 560),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.contentViewController = panel
        panel.switchPane("integration-test")
        // 设了 contentViewController 后窗口会缩成面板的最小拟合尺寸，必须再按内容尺寸摆一次；
        // 位置也放屏幕内，否则合成器不给屏幕外的窗口出像素。
        window.setContentSize(NSSize(width: 780, height: 560))
        window.setFrameOrigin(NSPoint(x: 80, y: 120))
        // 要像真 App 一样取事件：窗口有没有露出来是随事件送到的，只转 RunLoop 网页会当自己一直被挡着，
        // 机器一忙第一笔来晚了就停画，再也不出像素。所以事件先转起来再摆窗口。
        func pump(_ seconds: TimeInterval, _ ready: () -> Bool) -> Bool {
            let deadline = Date().addingTimeInterval(seconds)
            while Date() < deadline {
                if let event = NSApp.nextEvent(matching: .any, until: Date().addingTimeInterval(0.03), inMode: .default, dequeue: true) { NSApp.sendEvent(event) }
                if ready() { return true }
            }
            return false
        }
        _ = pump(0.3) { false }
        window.orderFrontRegardless()
        guard let page = serveVerifyPage(solidVerifyHTML) else {
            print("Tower Chromium pixels check failed: 无法起本地自检端口"); window.close(); return 1
        }
        let started = Date()
        panel.controls.submit?(page.absoluteString)

        // 先等网页加载完：标题出现说明文档提交了，正文有没有画出来由下面的像素说了算。
        let loaded = pump(35) { (panel.currentGroup.state.current.title ?? "").contains("Pixel Self Check") }
        func bail(_ reason: String) -> Int32 {
            print("Tower Chromium pixels check failed: \(reason)")
            if let shot = WindowPixelProbe.snapshot(window: window) {
                let area = shot.centerPatch(for: panel.webHost, in: window)
                let color = shot.averageColor(in: area)
                let dominant = shot.dominantColor()
                print("  窗口 \(window.windowNumber) 抓图 \(shot.width)x\(shot.height)，内容区 \(area.integral)"
                      + "，平均色 \(color.map { "rgb(\($0.red),\($0.green),\($0.blue))" } ?? "无")"
                      + "，出现最多的颜色 rgb(\(dominant.red),\(dominant.green),\(dominant.blue))")
            } else {
                print("  窗口 \(window.windowNumber) 抓图失败")
            }
            panel.currentRuntime.close()
            window.close()
            return 1
        }
        guard loaded else { return bail("纯色自检页没加载出来") }
        // 加载完再等几帧合成，然后在时限内反复采样：目标是整页洋红 rgb(255,0,255)。
        var last = (red: -1, green: -1, blue: -1)
        var area = CGRect.zero
        var sawSnapshot = false
        let matched = pump(25) {
            guard let shot = WindowPixelProbe.snapshot(window: window) else { return false }
            sawSnapshot = true
            area = shot.centerPatch(for: panel.webHost, in: window)
            guard let color = shot.averageColor(in: area) else { return false }
            last = (color.red, color.green, color.blue)
            return abs(color.red - 255) <= 12 && color.green <= 12 && abs(color.blue - 255) <= 12
        }
        if !matched, !sawSnapshot {
            print("Tower Chromium pixels check skipped: 抓不到窗口截图（锁屏 / 无图形会话 / 截图被拒），无法验证内容区像素")
            panel.currentRuntime.close()
            window.close()
            return 2
        }
        if !matched {
            print("Tower Chromium pixels check failed: 内容区不是洋红（实测 rgb(\(last.red),\(last.green),\(last.blue))，"
                  + "采样区 \(area.integral)，加载标题 \(panel.currentGroup.state.current.title ?? "")")
            if let shot = WindowPixelProbe.snapshot(window: window) {
                let dominant = shot.dominantColor()
                print("  窗口 \(window.windowNumber) 抓图 \(shot.width)x\(shot.height)，出现最多的颜色 "
                      + "rgb(\(dominant.red),\(dominant.green),\(dominant.blue))，含子视图 \(panel.webHost.subviews.count) 个，"
                      + "窗口\(window.occlusionState.contains(.visible) ? "露着" : "被当成挡住了")")
            }
            panel.currentRuntime.close()
            window.close()
            return 1
        }
        let elapsed = Int(Date().timeIntervalSince(started) * 1000)
        // 窗口每帧只收得下一块画布：HDR 视频要是被内核单独拿去占一层，视频那块就是个空洞，整页也常跟着没；普通视频看不出来。
        guard let hdr = serveVerifyPage(hdrVerifyHTML) else { return bail("无法起本地自检端口") }
        panel.controls.submit?(hdr.absoluteString)
        guard pump(20, { panel.currentGroup.state.current.title == "HDR Shown" }) else { return bail("HDR 视频没放出来") }
        for _ in 0..<4 {
            _ = pump(0.4) { false }
            guard let shot = WindowPixelProbe.snapshot(window: window),
                  let color = shot.averageColor(in: shot.centerPatch(for: panel.webHost, in: window)),
                  let clip = shot.averageColor(in: shot.rect(for: panel.webHost, in: window).corner(CGRect(x: 30, y: 20, width: 60, height: 40), scale: CGFloat(shot.width) / window.frame.width)),
                  color.red <= 12, abs(color.green - 255) <= 12, abs(color.blue - 255) <= 12,
                  clip.green - max(clip.red, clip.blue) > 60  // 片子是绿的，空洞是灰的
            else { return bail("放着 HDR 视频时网页没画全") }
        }
        print("Tower Chromium pixels check: 内容区实测 rgb(\(last.red),\(last.green),\(last.blue))，放着 HDR 视频也一样，耗时 \(elapsed)ms")
        panel.currentRuntime.close()
        window.close()
        return 0
    }

    /// 验证与网页交互的可用能力：脚本求值（带参数）、加载态回调、页内查找。
    /// 新窗口接管由面板层 onPopupRequest → newTab 负责，这里不覆盖（见 Python 守卫）。
    @MainActor private static func verifyChromiumBridge() -> Int32 {
        NSApp.setActivationPolicy(.prohibited)
        // 走客户独立数据目录：真实使用时右侧浏览器按客户分 profile，面板自检只覆盖了默认目录。
        let page = ChromiumPage(view: TowerChromiumView(frame: NSRect(x: 0, y: 0, width: 640, height: 400)),
                                profile: "verify-tenant")
        var loadingSeen = false
        page.onStateChange = { if page.isLoading { loadingSeen = true } }
        guard let pageURL = serveVerifyPage() else {
            print("Chromium bridge check: 无法起本地自检端口"); return 1
        }
        page.load(pageURL)

        func pump(until ready: () -> Bool, seconds: TimeInterval) -> Bool {
            let deadline = Date().addingTimeInterval(seconds)
            while Date() < deadline {
                RunLoop.main.run(until: Date().addingTimeInterval(0.03))
                if ready() { return true }
            }
            return false
        }

        guard pump(until: { page.url != nil && page.title?.isEmpty == false }, seconds: 35) else {
            print("Chromium bridge check: page never became ready"); return 1
        }
        // 带参数求值：网页里算出值再传回来，登录脚本走的正是这条路径。
        var evaluated: Any?
        var failure: String?
        let task = Task { @MainActor in
            do {
                evaluated = try await page.evaluateJavaScript("""
                    return {marker: probe, doubled: probe.length * 2,
                            protected: window.isSecureContext && !('bluetooth' in navigator)};
                    """, arguments: ["probe": "tower"])
            }
            catch { failure = "\(error)" }
        }
        _ = task
        guard pump(until: { evaluated != nil || failure != nil }, seconds: 20) else {
            print("Chromium bridge check: script evaluation timed out"); return 1
        }
        if let failure { print("Chromium bridge check: evaluation failed: \(failure)"); return 1 }
        guard let value = evaluated as? [String: Any], value["marker"] as? String == "tower",
              value["doubled"] as? Int == 10 else {
            print("Chromium bridge check: unexpected value \(String(describing: evaluated))"); return 1
        }
        guard value["protected"] as? Bool == true else {
            print("Chromium bridge check: secure page must not expose Web Bluetooth"); return 1
        }
        print("PASS secure Chromium page without Web Bluetooth")
        guard loadingSeen else { print("Chromium bridge check: no loading state"); return 1 }
        // 页内查找：本地页面里埋了两处同文，正向连按两下必须都命中，第三下靠环绕回到第一处；
        // 反向再来一次也得命中，否则反向环绕是坏的（清完选区光标在文首，反向必 miss）。
        func findOnce(_ backwards: Bool) -> Bool? {
            var result: Bool?
            _ = Task { @MainActor in result = await page.find("repeat me", backwards: backwards) }
            guard pump(until: { result != nil }, seconds: 20) else { return nil }
            return result
        }
        guard findOnce(false) == true, findOnce(false) == true, findOnce(false) == true else {
            print("Chromium bridge check: forward find with wrap failed"); return 1
        }
        guard findOnce(true) == true else {
            print("Chromium bridge check: backwards find with wrap failed"); return 1
        }
        // 求值回填表是跨线程字典：并发发一批请求，必须每个都拿到「自己的」结果，
        // 只数个数测不出 id 串号或锁失效。
        var mismatched: String?
        var delivered = 0
        let batch = 12
        for index in 0..<batch {
            Task { @MainActor in
                let value = try? await page.evaluateJavaScript("return echo;", arguments: ["echo": index])
                if (value as? Int) != index, mismatched == nil {
                    mismatched = "index \(index) got \(String(describing: value))"
                }
                delivered += 1
            }
        }
        guard pump(until: { delivered == batch }, seconds: 25) else {
            print("Chromium bridge check: concurrent evaluations timed out at \(delivered)/\(batch)"); return 1
        }
        if let mismatched { print("Chromium bridge check: concurrent evaluation mismatch: \(mismatched)"); return 1 }
        print("Chromium bridge works: script evaluation with arguments, loading state, find, 12 concurrent evaluations matched")
        return 0
    }
    #endif

    var body: some Scene {
        // 主窗口是单例，深链和通知都在这一个窗口里跳转。openWindow 在这里绑定：冷启动只恢复出其它窗口、
        // URL 早于主窗口 onAppear 到达时，重开入口也已经可用。
        let _ = MacReminderDelegate.mainWindowOpener = { openWindow(id: "main") }
        let _ = menuBar.start(model: model)
        let _ = MacMenuBarController.shared.start(store: menuBar, model: model)
        let _ = DesktopVoiceBall.shared.start(model: model)
        Window("Tower", id: "main") {
            MacMainWindow()
                .environmentObject(model)
                .onAppear { MacReminderDelegate.bind(model) }
                .onChange(of: phase) { _, new in model.scenePhaseChanged(new) }
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1400, height: 900)
        .windowResizability(.automatic)
        .commands { MacCommands(model: model) }
        SwiftUI.Settings {
            SettingsView(settings: model.settings)
                .environmentObject(model)
                .frame(width: 560, height: 580)
                .onDisappear { Task { await model.connect() } }
        }
    }
}

private struct MacMainWindow: View {
    @StateObject private var actions = MacWebActions()

    var body: some View {
        RootView()
            .background(MacWindow())
            .environmentObject(actions)
            .focusedSceneObject(actions)
    }
}

/// 单元测试以本 App 为宿主（同 bundle id）；去掉沙盒后与正在用的 Tower 共用同一份设置。
/// 测试前拍下整份设置，进程退出时原样还原，测试写入的地址、标签、宽度不会留进真实应用。
/// 限制：测试期间用户在真实 Tower 里改的设置也会被一并还原；宿主被强杀（SIGKILL）时 atexit 不跑，仍会残留。
enum TestHostDefaultsGuard {
    nonisolated(unsafe) private static var snapshot: [String: Any]?

    static func install() {
        guard SandboxDataMigration.isRunningTests, let id = Bundle.main.bundleIdentifier else { return }
        snapshot = UserDefaults.standard.persistentDomain(forName: id) ?? [:]
        atexit { TestHostDefaultsGuard.restore() }
    }

    static func restore() {
        guard let saved = snapshot, let id = Bundle.main.bundleIdentifier else { return }
        UserDefaults.standard.setPersistentDomain(saved, forName: id)
        UserDefaults.standard.synchronize()
    }
}
