#if TOWER_CHROMIUM
import AppKit
import WebKit

/// 真内核试验台：隔离启动，多个会话各开一个浏览器，由 verify_agent_input.py 通过文件下指令。
/// 左边会话区放一个聚焦的输入框，用来证明网页操作不会打进会话里。
extension TowerMacApp {
    @MainActor static func verifyBrowserAgentInput() -> Int32 {
        setbuf(stdout, nil)
        NSApp.setActivationPolicy(.prohibited)
        NSApp.finishLaunching()
        guard let folder = ProcessInfo.processInfo.environment["TOWER_AGENT_PHASES"],
              let mirror = serveVerifyPage("<!doctype html><meta charset=utf-8><textarea id=composer autofocus></textarea>")
        else { return 1 }
        if getenv("TOWER_CHROMIUM_REAL_KEYCHAIN") != nil {
            // 用户真正在用的那把钥匙不拿来试；要弹框问用户的一律当拿不到。
            guard Bench.lock.hasPrefix("TowerChk ") else { print("FAIL 要用换过钥匙名的测试包"); return 1 }
            SecKeychainSetUserInteractionAllowed(false)
        }
        setenv("TOWER_RUNTIME_BASE", mirror.absoluteString, 1)
        let suite = UUID().uuidString, defaults = UserDefaults(suiteName: suite)!
        // 重启后接着看同一份登录时，公司要对上原来的空间。
        if let data = try? Data(contentsOf: URL(fileURLWithPath: folder).appendingPathComponent("spaces.json")),
           let spaces = try? JSONSerialization.jsonObject(with: data) { defaults.set(spaces, forKey: "tower.browser.tenants.identifiers") }
        let model = AppModel(settings: Settings(defaults: defaults, token: ""), startServices: false)
        let tower = Tower()
        // 账号文件和钥匙串都换成内存里的，不碰用户真实的账号。
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
            tabs: BrowserTabStore(defaults: defaults), history: ChromeHistory(defaults: defaults, importDirectory: URL(fileURLWithPath: folder).appendingPathComponent("history")),
            accounts: TenantAccounts(defaults: defaults) { tower.accounts })
        panel.siteLogins = SiteLogins(vault: tower)
        // 用户自己的 Chrome 一概不碰：登录、书签都从自检目录里的假 Chrome 来。
        let chrome = URL(fileURLWithPath: folder).appendingPathComponent("chrome")
        panel.chromeLogins.folder = chrome
        panel.chromeLogins.key = { nil }
        panel.chromeLogins.openSettings = { try? Data().write(to: URL(fileURLWithPath: folder).appendingPathComponent("settings")) }
        panel.controls.syncedBookmarks.file = chrome.appendingPathComponent("Default/Bookmarks")
        let controller = MacWebController(model: model, browserPanel: panel)
        // 真的会去读账号文件，这里只留「打开时问一次要不要带登录」。
        controller.prepareBrowserForOpen = { _ in panel.chromeLogins.offer() }
        controller.base = mirror
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1240, height: 760), styleMask: [.titled, .closable, .resizable],
                              backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        ChromiumPage.downloadDirectory = URL(fileURLWithPath: folder)
        let keeper = Keeper()
        window.delegate = keeper
        window.alphaValue = 0
        window.ignoresMouseEvents = true
        window.contentViewController = controller
        window.setContentSize(NSSize(width: 1240, height: 760))
        panel.agentControl.hidesDialogs = true
        panel.agentControl.resolve = { model.locked ? nil : try tower.resolve($0) }
        panel.agentControl.navigationTarget = { $0.host == "127.0.0.1" || $0.host?.hasSuffix(".localhost") == true || BrowserAgentNavigation.external($0) }
        panel.tenants.apply(tenants: ["甲公司", "乙公司"].map { Tenant(company: $0, tenant: "", sites: []) })
        defer {
            panel.agentControl.revoke(); window.close()
            // 这份设置只给这一次用；光清空还会在用户的设置目录里剩一个空文件。
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(atPath: NSHomeDirectory() + "/Library/Preferences/\(suite).plist")
        }
        return Bench(controller: controller, panel: panel, window: window, keeper: keeper, tower: tower, mirror: mirror,
                     folder: URL(fileURLWithPath: folder)).run()
    }
}

/// 数有没有人要关整个窗口：关标签、网页自己关窗口都不该碰到它。
@MainActor private final class Keeper: NSObject, NSWindowDelegate {
    private(set) var asked = 0
    func windowShouldClose(_: NSWindow) -> Bool { asked += 1; return false }
}

/// 假的 Tower 服务：哪个窗口是哪个会话，现在连不连得上；顺带当账号文件和钥匙串。
@MainActor private final class Tower: @preconcurrency SiteVault {
    var known: [String: String] = [:]
    var back = Date.distantPast
    var accounts = Data("[]".utf8)
    private var vault: [String: Data] = [:]
    func names() -> [String] { Array(vault.keys) }
    func read(_ name: String) -> Data? { vault[name] }
    func write(_ data: Data?, to name: String) -> Bool { vault[name] = data; return true }
    func resolve(_ pane: String) throws -> String? {
        if Date() < back { throw URLError(.cannotConnectToHost) }
        return known[pane]
    }
}

@MainActor private struct Bench {
    let controller: MacWebController
    let panel: MacBrowserPanel
    let window: NSWindow
    let keeper: Keeper
    let tower: Tower
    let mirror: URL
    let folder: URL
    static var lock: String { Bundle.main.object(forInfoDictionaryKey: "TowerBrowserLock") as? String ?? "" }

    func run() -> Int32 {
        // 系统登记完这个程序的那一刻，会把先摆好的窗口收走：等登记完再摆，电脑忙时也一样。
        // 垫在最底下会算作被挡住、网页停画；放最前但全透明、不接鼠标，用户看不见也碰不到。
        for _ in 0..<500 where !NSRunningApplication.current.isFinishedLaunching { spin(0.02) }
        spin(0.3)
        window.orderFrontRegardless()
        let input = folder.appendingPathComponent("command"), output = folder.appendingPathComponent("answer")
        // 十分钟没人发话才自己退出：电脑忙时整套会跑过十分钟；检查脚本没了，它也不会一直留着。
        var end = Date().addingTimeInterval(600)
        while Date() < end {
            spin(0.02)
            guard let data = try? Data(contentsOf: input) else { continue }
            try? FileManager.default.removeItem(at: input)
            guard let command = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
            if command["op"] as? String == "quit" { return 0 }
            let answer = handle(command)
            end = Date().addingTimeInterval(600)
            do { try JSONSerialization.data(withJSONObject: answer).write(to: output, options: .atomic) }
            catch { print("FAIL answer: \(error)"); return 1 }
        }
        return 1
    }

    private func handle(_ command: [String: Any]) -> [String: Any] {
        switch command["op"] as? String {
        case "show":  // 让左边会话区切到某个会话，等同用户点开它
            controller.load(path: MenuBarWaitItem.routePath(command["pane"] as? String ?? ""), on: mirror)
            _ = wait { BrowserURL.pane(controller.webView.url) == command["pane"] as? String && !controller.webView.isLoading }
            window.makeFirstResponder(controller.webView)
        case "known": tower.known = command["panes"] as? [String: String] ?? [:]
        case "lock": controller.model.locked = command["value"] as? Double == 1
        case "offline": tower.back = Date().addingTimeInterval(command["value"] as? Double ?? 0)  // Tower 服务重启这么久
        case "width": window.setContentSize(NSSize(width: command["value"] as? Double ?? 1240, height: 760))
        case "system": NSApp.appearance = NSAppearance(named: command["value"] as? Double == 1 ? .darkAqua : .aqua)  // 用户把系统换成深色或浅色
        case "theme":  // 用户在 Tower 里换主题：改左边页面的配色，由它自己报给右边
            controller.webView.evaluateJavaScript(command["text"] as? String ?? "")
            spin(0.3)
        case "zoom": panel.page.pageZoom = command["value"] as? Double ?? 1
        case "takeover": panel.controls.agentButton.performClick(nil)
        case "reload": panel.page.reload()
        case "tap": tap(command["x"] as? Double ?? 0, command["y"] as? Double ?? 0, apart: command["value"] as? Double == 1,
                        posted: command["posted"] as? Bool == true)
        case "allow": panel.controls.consent.loginButton.performClick(nil)
        case "deny": panel.controls.consent.dismissButton.performClick(nil)
        case "stop":  // 用户点网页上的「收回控制」
            panel.page.pageView.superview?.subviews.compactMap { $0 as? BrowserAgentFeedback }.last?.subviews.compactMap { $0 as? NSButton }.first?.performClick(nil)
        case "chat": return ["value": pressCard(command["text"] as? String ?? "")]
        case "forge": return ["value": script(command["text"] as? String ?? "", in: .page)]
        case "escape":  // 用户按 Esc：键盘事件只进最前面那个窗口；1 是输入法正在选字
            let front = theater ?? window
            if command["value"] as? Double == 1 {
                (front.firstResponder as? NSTextInputClient)?.setMarkedText("pin", selectedRange: NSRange(location: 3, length: 0), replacementRange: NSRange(location: NSNotFound, length: 0))
            }
            front.sendEvent(NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: front.windowNumber,
                                             context: nil, characters: "\u{1b}", charactersIgnoringModifiers: "\u{1b}", isARepeat: false, keyCode: 53)!)
            if command["value"] as? Double == 1 { (front.firstResponder as? NSTextInputClient)?.unmarkText() }
            spin(0.5)
        case "menu": return ["value": menu(command["x"] as? Double ?? 0, command["y"] as? Double ?? 0, pick: command["text"] as? String ?? "")]
        case "address": panel.controls.address.selectText(nil)
        case "focus": controller.focusActiveBrowserTab()  // 用户切标签、关掉查找框之后，键盘该回到网页
        case "window":  // 收起或重新打开窗口，等同用户最小化、切到别的桌面；2 是用户切回主窗口，自检不激活 App，这个通知要自己发
            command["value"] as? Double == 0 ? window.orderOut(nil) : window.orderFrontRegardless()
            if command["value"] as? Double == 2 { NotificationCenter.default.post(name: NSWindow.didBecomeKeyNotification, object: window) }
            spin(0.5)
        case "close": window.close(); spin(0.5)  // 用户关掉主窗口；再用 window 打开
        case "panel": controller.setBrowserVisible(command["value"] as? Double != 0)  // 收起或展开右侧浏览器
        case "dialogs": panel.agentControl.hidesDialogs = command["value"] as? Double != 1
        case "login": return ["value": sheet(command["user"] as? String ?? "", command["word"] as? String ?? "", press: "登录")]
        case "accounts":  // 账号文件里的内容；给了 path 就是用户选定了这个文件
            if let path = command["path"] as? String { try? panel.accounts.file.save(URL(fileURLWithPath: path)) }
            else { tower.accounts = Data((command["text"] as? String ?? "").utf8) }
        case "account":  // 用户存账号：value 为 1 点网页上方的提示，否则点「公司、账号与常用站…」里的钥匙
            let controls = panel.controls
            (command["value"] as? Double == 1 ? controls.loginStatus.loginButton : controls.siteLogin).performClick(nil)
            let shown = sheet(command["user"] as? String, command["word"] as? String ?? "", press: command["text"] as? String ?? "")
            return ["value": shown, "details": controls.isDetailsShown]
        case "eval":  // 直接问网页真实状态，和会话 AI 读到的对照
            var answer = "?", done = false
            Task {
                do { answer = "\(try await panel.page.evaluateJavaScript(command["text"] as? String ?? "") ?? "nil")" } catch { answer = "\(error)" }
                done = true
            }
            _ = wait { done }
            return ["value": answer]
        case "shot":  // 用户看到的网页，按屏幕像素；会话 AI 拿到的图会把别站框架留白，量不了
            let file = folder.appendingPathComponent("shot.png")
            var done = false
            try? FileManager.default.removeItem(at: file)
            (panel.page as? ChromiumPage)?.view.agentCommand("Page.captureScreenshot", arguments: ["format": "png"]) { value, _ in
                try? ((value as? [String: Any])?["data"] as? String).flatMap { Data(base64Encoded: $0) }?.write(to: file)
                done = true
            }
            _ = wait { done }
            return ["value": file.path]
        case "details":  // 打开或收起「公司、账号与常用站…」；弹层是另一个窗口，也要透明
            panel.controls.toggleDetails()
            panel.controls.detailsContent.window?.alphaValue = 0
            return ["details": panel.controls.isDetailsShown]
        case "evict": panel.evictInactiveGroups(at: panel.now() + 1000)  // 后台网页放久了会收掉，回来时重新加载
        case "stored": return ["value": panel.tabStore.group(for: panel.tenants.currentCompany, pane: panel.pane).tabs.map { "\($0.url?.absoluteString ?? "") \($0.title)" }.joined(separator: "|")]
        case "key":  // 用户在系统弹框里点了允许，给的是假 Chrome 的口令；空的当作点了拒绝
            let password = command["text"] as? String ?? ""
            panel.chromeLogins.key = { password.isEmpty ? nil : Data(password.utf8) }
        case "forget":  // 删掉自检专用的那把钥匙
            return ["value": Self.lock.hasPrefix("TowerChk ") && KeychainVault(service: Self.lock).write(nil, to: "Chromium")]
        case "press": return ["value": press(command["text"] as? String ?? "")]  // 用户点弹框、提示行或「更多」里的按钮
        case "logins": return ["value": logins(command["text"] as? String ?? "", add: command["cookies"] as? [[String: Any]] ?? [])]
        case "spy":  // 会话 AI 那条通道去要网站登录，得被挡回来
            var answer = "", done = false
            (panel.page as? ChromiumPage)?.view.agentCommand(command["text"] as? String ?? "", arguments: [:]) { value, error in
                answer = error ?? "给了：\(value ?? "")"; done = true
            }
            _ = wait { done }
            return ["value": answer]
        case "film": film(command["path"] as? String ?? "", seconds: command["seconds"] as? Double ?? 0)
        default: break
        }
        spin(0.1)
        return state()
    }

    /// 模拟用户自己点网页：走系统鼠标事件，不经会话 AI 的通道；apart 表示按着 Command 点。
    /// posted 表示排进系统事件队列，像真人一样经过 App 的事件监听。
    private func tap(_ x: Double, _ y: Double, apart: Bool = false, right: Bool = false, posted: Bool = false) {
        let web = panel.page.pageView
        let point = web.convert(NSPoint(x: x, y: web.isFlipped ? y : web.bounds.height - y), to: nil)
        for type in [NSEvent.EventType.mouseMoved, right ? .rightMouseDown : .leftMouseDown, right ? .rightMouseUp : .leftMouseUp] {
            guard let event = NSEvent.mouseEvent(with: type, location: point, modifierFlags: apart ? .command : [], timestamp: ProcessInfo.processInfo.systemUptime,
                                                 windowNumber: window.windowNumber, context: nil, eventNumber: 0, clickCount: type == .mouseMoved ? 0 : 1,
                                                 pressure: type == .leftMouseDown || type == .rightMouseDown ? 1 : 0) else { continue }
            if posted { NSApp.postEvent(event, atStart: false) } else { window.sendEvent(event) }
            spin(0.05)
        }
        spin(0.8)
    }

    /// 模拟用户点右键；菜单不真弹出，返回各项文字，其中有 pick 就选它。
    private func menu(_ x: Double, _ y: Double, pick: String) -> String {
        guard let view = (panel.page as? ChromiumPage)?.view else { return "" }
        var seen: [String] = []
        view.menuChoice = { titles in seen = titles; return titles.firstIndex(of: pick) ?? -1 }
        defer { view.menuChoice = nil }
        tap(x, y, right: true)
        _ = wait { !seen.isEmpty }
        spin(0.5)
        return seen.joined(separator: "|")
    }

    /// 替用户填弹出来的账号密码框并点按钮，返回框上原来的字；窗口此时完全透明、排在最后，不挡用户。
    private func sheet(_ user: String?, _ word: String, press: String) -> String {
        guard wait({ window.attachedSheet != nil }), let sheet = window.attachedSheet, let content = sheet.contentView else { return "没有登录框" }
        sheet.alphaValue = 0
        func all(_ view: NSView) -> [NSView] { view.subviews.flatMap { [$0] + all($0) } }
        let fields = all(content).compactMap { $0 as? NSTextField }.filter(\.isEditable)
        let title = all(content).compactMap { $0 as? NSTextField }.flatMap { [$0.stringValue, $0.placeholderString ?? ""] }.filter { !$0.isEmpty }.joined(separator: "|")
        guard fields.count == 2 else { return "登录框里有 \(fields.count) 个输入框" }
        if let user { fields.first { !($0 is NSSecureTextField) }?.stringValue = user }
        fields.first { $0 is NSSecureTextField }?.stringValue = word
        all(content).compactMap { $0 as? NSButton }.first { $0.title == press }?.performClick(nil)
        spin(1)
        return title
    }

    private func press(_ title: String) -> String {
        window.attachedSheet?.alphaValue = 0
        let place = window.attachedSheet?.contentView ?? (panel.controls.isDetailsShown ? panel.controls.detailsContent : panel.controls.notice)
        func all(_ view: NSView) -> [NSView] { view.subviews.flatMap { [$0] + all($0) } }
        let words = all(place).compactMap { $0 as? NSTextField }.map(\.stringValue).filter { !$0.isEmpty }.joined(separator: "|")
        all(place).compactMap { $0 as? NSButton }.first { $0.title == title && !$0.isHidden }?.performClick(nil)
        spin(0.3)
        return words
    }

    /// 某家公司的登录空间里现在有什么；给了 add 就先写进去并存盘。
    private func logins(_ company: String, add: [[String: Any]]) -> [[String: Any]] {
        let space = LoginSpace(panel.tenants.identifier(for: company).uuidString)
        var found: [[String: Any]] = [], done = false
        Task {
            found = ((try? await space.cookies()) ?? []).map { $0.parameters.merging(["domain": $0.host]) { $1 } }
            if !add.isEmpty {
                await space.write(add.compactMap(SiteCookie.init(reported:)))
                await space.save()
                found = ((try? await space.cookies()) ?? []).map { $0.parameters.merging(["domain": $0.host]) { $1 } }
            }
            await space.close()
            done = true
        }
        // 电脑忙时，上锁后头一次读要十几秒。
        for _ in 0..<6 where !done { _ = wait { done } }
        return found
    }

    /// 把窗口里用户看到的画面存下来；seconds 大于 0 时连拍，期间照常处理会话 AI 的操作。
    private func film(_ path: String, seconds: Double) {
        let shown = window.attachedSheet ?? (panel.controls.isDetailsShown ? panel.controls.detailsContent.window : nil) ?? window
        [window, shown].forEach { $0.alphaValue = 1 }
        defer { [window, shown].forEach { $0.alphaValue = 0 } }
        spin(0.2)
        let start = Date()
        repeat {
            let name = String(format: "%@-%05d.jpg", path, Int(Date().timeIntervalSince(start) * 1000))
            if let image = WindowPixelProbe.image(window: shown),
               let data = NSBitmapImageRep(cgImage: image).representation(using: .jpeg, properties: [.compressionFactor: 0.6]) {
                try? data.write(to: URL(fileURLWithPath: name))
            }
            spin(0.04)
        } while Date().timeIntervalSince(start) < seconds
    }

    private var theater: NSWindow? { NSApp.windows.first { $0 is BrowserTheater && $0.isVisible } }

    private func state() -> [String: Any] {
        var composer = "?"
        var answered = false
        controller.webView.evaluateJavaScript("(document.querySelector('#composer')||{}).value") { value, _ in
            composer = value as? String ?? "?"; answered = true
        }
        _ = wait { answered }
        let focus = (window.firstResponder as? NSView)?.isDescendant(of: controller.webView) == true
        let page = panel.currentRuntime.agentHost.frame, bar = panel.controls.loginStatus
        func words(_ row: MacBrowserLoginStatus) -> String {
            let buttons = [row.loginButton, row.retryButton, row.dismissButton].filter { !$0.isHidden }.map(\.title)
            return row.isHidden ? "" : ([row.messageLabel.stringValue] + buttons).joined(separator: "|")
        }
        return ["composer": composer, "chatFocused": focus, "responder": window.firstResponder.map { String(describing: type(of: $0)) } ?? "", "pane": panel.pane ?? "", "browserVisible": controller.browserVisible,
                "tabs": panel.tabStates.count, "url": panel.page.url?.absoluteString ?? "", "company": panel.tenants.currentCompany ?? "",
                "bar": bar.isHidden ? "" : "\(bar.messageLabel.stringValue)|\(bar.loginButton.title)",
                "notice": words(panel.controls.notice), "asked": panel.tenants.askedChromeLogins, "consent": words(panel.controls.consent), "panels": panel.agentControl.panelsHeld,
                "bookmarks": panel.controls.syncedBookmarks.isHidden ? "" : panel.controls.syncedBookmarks.subviews.compactMap { ($0 as? NSButton)?.title }.filter { !$0.isEmpty }.joined(separator: "|"),
                "button": panel.controls.agentButton.title, "closing": keeper.asked, "address": panel.controls.address.stringValue, "pageWidth": page.width, "theater": theater.map { [$0.frame.width, $0.frame.height, $0.alphaValue] } ?? [], "clipboard": NSPasteboard.general.changeCount]
    }

    private func wait(_ ready: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(8)
        while Date() < end { spin(0.02); if ready() { return true } }
        return false
    }

    /// 要像真 App 一样取事件：窗口有没有显示出来是随事件送到的，只转 RunLoop 网页会一直当自己被挡着。
    private func spin(_ seconds: Double) {
        let end = Date().addingTimeInterval(seconds)
        repeat {
            let next = min(end, Date().addingTimeInterval(0.02))
            if let event = NSApp.nextEvent(matching: .any, until: next, inMode: .default, dequeue: true) { NSApp.sendEvent(event) }
        } while Date() < end
    }
}

/// 和聊天卡片有关的几步。
private extension Bench {
    /// 在左边会话网页里执行一段脚本。
    func script(_ text: String, in world: WKContentWorld) -> String {
        var answer = "?", done = false
        controller.webView.evaluateJavaScript(text, in: nil, in: world) { result in
            if case .success(let value) = result { answer = "\(value)" }
            done = true
        }
        _ = wait { done }
        return answer
    }

    /// 像用户一样点聊天卡片上的按钮。自检页没有聊天区，先按会话摆一个出来。
    func pressCard(_ action: String) -> String {
        let pane = panel.pane ?? "", sid = tower.known[pane] ?? ""
        _ = script("""
            (() => { if (!document.getElementById('main')) document.body.insertAdjacentHTML('beforeend',
              '<div id="main"><div id="chat" data-identity-pending="0"></div></div>');
            const main = document.getElementById('main'), chat = document.getElementById('chat');
            main.dataset.pid = chat.dataset.sendPane = '\(pane)'; chat.dataset.sendSid = '\(sid)'; })()
            """, in: .page)
        controller.activityBridge.sync()
        let find = "(() => { const b = document.querySelector('[data-tower-activity] button[data-action=\(action)]');"
            + " if (!b) return ''; b.scrollIntoView({block:'center'}); const r = b.getBoundingClientRect();"
            + " return `${r.x + r.width / 2},${r.y + r.height / 2}` })()"
        var spot: [Double] = []
        guard wait({ spot = script(find, in: BrowserActivityBridge.world).split(separator: ",").compactMap { Double($0) }; return spot.count == 2 })
        else { return "卡片上没有这个按钮" }
        let web: NSView = controller.webView
        let point = web.convert(NSPoint(x: spot[0], y: web.isFlipped ? spot[1] : web.bounds.height - spot[1]), to: nil)
        // 自检的窗口从不到最前面，系统会把第一下点击当成「点亮窗口」吞掉，所以直接交给网页视图。
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            guard let event = NSEvent.mouseEvent(with: type, location: point, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                                                 windowNumber: window.windowNumber, context: nil, eventNumber: 0, clickCount: 1,
                                                 pressure: type == .leftMouseDown ? 1 : 0) else { continue }
            type == .leftMouseDown ? web.mouseDown(with: event) : web.mouseUp(with: event)
            spin(0.05)
        }
        spin(0.5)
        return "ok"
    }
}
#endif
