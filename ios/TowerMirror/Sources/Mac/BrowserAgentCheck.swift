#if TOWER_CHROMIUM
import AppKit
import WebKit

extension TowerMacApp {
    @MainActor static func verifyBrowserAgent() -> Int32 {
        setbuf(stdout, nil)
        print("STAGE isolated controller startup")
        NSApp.setActivationPolicy(.prohibited)
        guard let sid = CommandLine.arguments.last, UUID(uuidString: sid) != nil else { return 1 }
        guard ActivityCheck.checkBinding() else { print("FAIL activity anchor validation"); return 1 }
        let html = """
        <!doctype html><meta charset="utf-8"><title>Browser agent check</title>
        <h1>待确认</h1><label>输入名称<input id="name" value="初始名称"></label>
        <label>密码<input type="password" value="private-test"></label>
        <p>备注<textarea>普通备注</textarea></p>
        <label>验证码<input aria-label="输入" value="private-test"></label>
        <form onsubmit="return false"><button formaction="before" style="position:fixed;bottom:24px;left:50%">确认</button></form>
        <script>
        const field = document.querySelector('#name'), submit = document.querySelector('button');
        field.oninput = () => {
          if (field.value === '改变提交目标') submit.formAction = 'after';
        };
        submit.onclick = () => {
          if (submit.dataset.clicked) document.title = 'unexpected second click';
          submit.dataset.clicked = '1';
          document.querySelector('h1').textContent = '已确认：' + field.value;
        };
        </script>
        """
        let chat = """
        <!doctype html><meta charset=utf-8><title>Isolated mirror</title>
        <div id="main"></div>
        <script>
        (() => {
          const main = document.querySelector('#main');
          const nextTurn = sessionStorage.getItem('nextTurn') === '1';
          function render() {
            const pane = decodeURIComponent(location.pathname.slice(3));
            main.dataset.pid = pane;
            main.innerHTML = '<div class="cw"><div class="chat" id="chat" data-identity-pending="0"></div></div>';
            const chat = main.querySelector('#chat');
            chat.dataset.sendPane = pane;
            chat.dataset.sendSid = pane === 'test:cx' ? '\(sid)' : 'other-session';
            if (pane !== 'test:cx') {
              chat.innerHTML = '<div class="b me" data-id="other">另一个会话</div>';
              return;
            }
            chat.innerHTML = `<div class="b me" data-id="question"><div class="in">帮我核对网页</div></div>
              <div class="b ai" data-id="answer"><div class="in">正在核对。</div></div>`;
            if (nextTurn) chat.insertAdjacentHTML('beforeend', `
              <div class="b me" data-id="nextQuestion"><div class="in">换个问题</div></div>
              <div class="b ai" data-id="nextAnswer"><div class="in">这是下一轮回复。</div></div>`);
          }
          addEventListener('popstate', render);
          render();
        })();
        </script>
        """
        guard let url = serveVerifyPage(html), let mirror = serveVerifyPage(chat)
        else { return 1 }
        setenv("TOWER_RUNTIME_BASE", mirror.absoluteString, 1)
        let defaults = UserDefaults(suiteName: UUID().uuidString)!
        let model = AppModel(settings: Settings(defaults: defaults, token: ""), startServices: false)
        let panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: TenantStore(defaults: defaults),
            tabs: BrowserTabStore(defaults: defaults), history: ChromeHistory(defaults: defaults, importDirectory: nil))
        let controller = MacWebController(model: model, browserPanel: panel)
        controller.prepareBrowserForOpen = { _ in print("STAGE restored browser preparation: isolated, no account picker") }
        controller.base = mirror
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 760, height: 480),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.alphaValue = 0
        window.contentViewController = controller
        window.setContentSize(NSSize(width: 760, height: 480))
        window.orderBack(nil)
        defer { panel.agentControl.revoke(); panel.currentRuntime.close(); window.close() }
        panel.switchPane("test:cx")
        panel.open(url)
        return exerciseAgent(panel, url, sid, controller, mirror)
    }

    @MainActor private static func exerciseAgent(_ panel: MacBrowserPanel, _ url: URL, _ sid: String,
                                                _ controller: MacWebController, _ mirror: URL) -> Int32 {
        func wait(_ seconds: Double, _ ready: () -> Bool) -> Bool {
            let end = Date().addingTimeInterval(seconds)
            while Date() < end {
                RunLoop.main.run(until: Date().addingTimeInterval(0.025))
                if ready() { return true }
            }
            return false
        }
        guard wait(25, { panel.page.url == url && !panel.page.isLoading && panel.page.title == "Browser agent check" })
        else { print("FAIL fixture load"); return 1 }
        let button = panel.controls.agentButton
        let original = panel.currentGroup
        let host = panel.currentRuntime.agentHost
        let chat = ActivityCheck(controller: controller)
        defer { chat.trace("exercise exit") }
        var revealed = false
        var identity = sid
        func overlay() -> NSView? {
            host.subviews.first { $0.identifier?.rawValue == "TowerAgentFeedback" }
        }
        var holdPreview: String?
        panel.agentControl.resolve = { pane in
            guard pane == "test:cx" else { return nil }
            if let preview = overlay(), let held = holdPreview {
                while holdPreview == held && preview.superview != nil && preview.accessibilityValue() as? String == held {
                    try await Task.sleep(for: .milliseconds(10))
                }
            }
            return identity
        }
        defer { holdPreview = nil; panel.agentControl.resolve = { _ in nil } }
        let reveal = panel.agentControl.reveal
        panel.agentControl.reveal = { [weak panel] pane, anyway in
            reveal(pane, anyway)
            if let panel, panel.pane == pane { revealed = true; panel.view.isHidden = false }
        }
        panel.view.isHidden = true
        controller.load(path: MenuBarWaitItem.routePath("test:cx"), on: mirror)
        guard wait(10, { BrowserURL.pane(controller.webView.url) == "test:cx" && !controller.webView.isLoading })
        else { print("FAIL isolated mirror load"); return 1 }
        panel.agentControl.observe("test:cx")
        guard wait(10, { panel.agentControl.active }), revealed, !panel.view.isHidden,
              button.title == "收回控制" else { print("FAIL auto grant"); return 1 }
        guard let feedback = overlay(),
              feedback.hitTest(NSPoint(x: 50, y: 50)) == nil,
              let stop = feedback.subviews.compactMap({ $0 as? NSButton }).first,
              feedback.hitTest(feedback.convert(NSPoint(x: stop.frame.midX, y: stop.frame.midY), to: host)) === stop
        else { print("FAIL persistent feedback or hit testing"); return 1 }
        var geometry = [host.frame, panel.page.pageView.frame, controller.view.window?.frame ?? .zero]
        var unchangedSince = Date()
        guard wait(5, {
            controller.view.layoutSubtreeIfNeeded()
            let current = [host.frame, panel.page.pageView.frame, controller.view.window?.frame ?? .zero]
            if current != geometry { geometry = current; unchangedSince = Date() }
            return host.bounds.width > 100 && host.bounds.height > 100
                && Date().timeIntervalSince(unchangedSince) >= 0.35
        }) else { print("FAIL initial layout stability"); return 1 }
        holdPreview = "正在填写"
        guard let first = panel.agentControl.activity(for: "test:cx"), first.host == url.host,
              chat.checkIdentity(sid), chat.checkAnchor(first.id), chat.preview(), agentPhase("fill-ready") else {
            print("FAIL inline identity or preview"); return 1
        }
        guard wait(10, { feedback.accessibilityValue() as? String == "正在填写" }) else { return 1 }
        chat.trace("switch away during fill")
        panel.switchPane("test:other")
        holdPreview = nil
        controller.load(path: MenuBarWaitItem.routePath("test:other"), on: mirror)
        guard wait(5, { BrowserURL.pane(controller.webView.url) == "test:other" && !controller.browserVisible
            && !controller.webView.isLoading }), chat.matches("chat.dataset.sendPane==='test:other'"),
              chat.matches("document.querySelector('#main').dataset.pid==='test:other'"), chat.matches("!card")
        else { print("FAIL controller background switch"); return 1 }
        chat.trace("background awaiting release")
        guard !panel.agentControl.active, panel.agentControl.isActive(original), overlay() === feedback,
              agentPhase("background-ready"), wait(20, { feedback.superview == nil }), panel.pane == "test:other" else {
            print("FAIL background action or release"); return 1
        }
        chat.trace("released in background")
        guard panel.agentControl.activity(for: "test:cx")?.finished == true, !controller.browserVisible,
              chat.matches("!card"), chat.post(first.id, "dismiss") else { print("FAIL background result state"); return 1 }
        chat.trace("restore original route")
        controller.load(path: MenuBarWaitItem.routePath("test:cx"), on: mirror)
        guard wait(5, { !controller.webView.isLoading && BrowserURL.pane(controller.webView.url) == "test:cx"
            && controller.browserVisible && panel.currentGroup === original }),
              panel.currentTabID == first.tab,
              chat.matches("cards.length===1 && button('dismiss') && button('view').textContent.includes('查看结果')")
        else { print("FAIL restore result"); return 1 }
        print("PASS inline activity isolation, rebinding and restore")
        guard agentPhase("restored") else { return 1 }
        chat.trace("before chat reload")
        guard chat.reloadWithNextTurn(), panel.currentGroup === original, panel.currentTabID == first.tab,
              panel.page.url == url, !panel.page.isLoading, panel.agentControl.activity(for: "test:cx")?.id == first.id
        else { print("FAIL full reload result position or changed target"); return 1 }
        print("PASS full reload keeps result on original reply")
        guard agentPhase("reloaded") else { return 1 }
        controller.setBrowserVisible(false)
        chat.trace("hidden before result visit")
        guard !controller.browserVisible, chat.post(first.id, "stop"), chat.post(first.id, "view"),
              wait(5, { controller.browserVisible && panel.pane == "test:cx" }), panel.currentTabID == first.tab,
              panel.currentGroup === original else { print("FAIL inline result visit"); return 1 }
        chat.trace("result visible before dismiss")
        guard chat.post(first.id, "dismiss"), chat.matches("!card"), panel.agentControl.activity(for: "test:cx") == nil,
              !panel.store.agentPaused("test:cx") else { print("FAIL inline result dismiss"); return 1 }
        print("PASS automatic reveal, mid-fill switch, background click and release")
        holdPreview = "正在点击"
        guard agentPhase("released") else { return 1 }
        guard wait(10, { overlay()?.accessibilityValue() as? String == "正在点击" }),
              let takeover = overlay()?.subviews.compactMap({ $0 as? NSButton }).first,
              takeover.frame.maxY < feedback.bounds.midY
        else { print("FAIL regrant preview"); return 1 }
        guard let second = panel.agentControl.activity(for: "test:cx"), second.id != first.id,
              chat.post(first.id, "stop"), chat.post(second.id, "dismiss"),
              chat.matches("button('stop') && card.textContent.includes('正在点击')"), panel.agentControl.active,
              chat.post(second.id, "stop"), chat.matches("!card"), panel.store.agentPaused("test:cx")
        else { print("FAIL inline revoke"); return 1 }
        print("PASS inline result, stale action and revoke")
        guard overlay() == nil, !wait(1, { panel.page.title == "unexpected second click" }) else {
            print("FAIL action after revoke"); return 1
        }
        button.performClick(nil)
        guard agentPhase("overlay-ready"),
              wait(6, { overlay()?.accessibilityValue() as? String == "正在点击" }),
              let overlayStop = overlay()?.subviews.compactMap({ $0 as? NSButton }).first else { return 1 }
        overlayStop.performClick(nil)
        guard overlay() == nil, panel.store.agentPaused("test:cx"),
              !wait(1, { panel.page.title == "unexpected second click" }) else {
            print("FAIL original overlay takeover"); return 1
        }
        print("PASS persistent feedback, page pass-through, mid-flight takeover and cleanup")
        panel.switchPane("test:other")
        guard !panel.store.agentPaused("test:other") else { return 1 }
        panel.switchPane("test:cx")
        guard !panel.agentControl.active, button.title == "允许 AI", panel.store.agentPaused("test:cx") else { return 1 }
        holdPreview = "正在填写"
        button.performClick(nil)
        guard !panel.store.agentPaused("test:cx"), !panel.agentControl.active else { return 1 }
        print("PASS manual pause persists across switches until explicit resume")
        guard wait(5, { panel.agentControl.active && overlay()?.accessibilityValue() as? String == "正在填写" }) else { return 1 }
        _ = panel.newTab()
        guard !panel.agentControl.active, overlay() == nil else { print("FAIL tab change"); return 1 }
        panel.selectTab(index: 0)
        guard agentPhase("tab-ready") else { return 1 }
        guard wait(5, { panel.agentControl.active && overlay()?.accessibilityValue() as? String == "正在填写" }) else { return 1 }
        let serial = (panel.page as? ChromiumPage)?.loadSerial
        panel.page.reload()
        guard wait(5, { (panel.page as? ChromiumPage)?.loadSerial != serial && !panel.page.isLoading }), panel.agentControl.active
        else { print("FAIL reload ended control"); return 1 }
        holdPreview = nil
        guard agentPhase("reload-ready"), agentPhase("combined-revoke"), panel.page.title == "Browser agent check" else {
            print("FAIL combined readback or changed destination"); return 1
        }
        print("PASS tab change ends control; reload keeps it but stops the in-flight action")
        holdPreview = "正在点击"
        guard wait(6, { overlay()?.accessibilityValue() as? String == "正在点击" }),
              let combinedStop = overlay()?.subviews.compactMap({ $0 as? NSButton }).first else { return 1 }
        combinedStop.performClick(nil)
        guard overlay() == nil, panel.store.agentPaused("test:cx"),
              !wait(1, { panel.page.title == "unexpected second click" }) else {
            print("FAIL combined click after takeover"); return 1
        }
        print("PASS combined takeover before click")
        guard let second = serveVerifyPage("<meta charset=utf-8><title>Second</title><h1>导航第二页</h1>"),
              let changed = serveVerifyPage("<script>history.replaceState(null,'','/unrelated')</script><title>Changed</title>"),
              let slow = serveVerifyPage("<title>Slow</title><script>const end=performance.now()+600;while(performance.now()<end){}</script>"),
              let directory = ProcessInfo.processInfo.environment["TOWER_AGENT_PHASES"] else { return 1 }
        let targets = [url, second, mirror, changed, slow].map(\.absoluteString).joined(separator: "\n")
        do { try targets.write(to: URL(fileURLWithPath: directory).appendingPathComponent("targets"), atomically: true, encoding: .utf8) }
        catch { print("FAIL navigation fixture publication"); return 1 }
        panel.agentControl.navigationTarget = { [url, second, mirror, changed, slow].contains($0) }
        guard agentPhase("paused-ready"), agentPhase("paused-checked"), panel.store.agentPaused("test:cx") else { return 1 }
        button.performClick(nil)
        holdPreview = nil
        let previous = panel.currentTabID
        let count = panel.tabStates.count
        panel.controls.address.stringValue = second.absoluteString
        guard panel.page.url == url, agentPhase("navigation-ready"), agentPhase("navigation-done"),
              panel.currentTabID != previous, panel.tabStates.count == count + 1, panel.page.url == url,
              original.tabs[previous]?.page.url == second else { print("FAIL new tab isolation"); return 1 }
        panel.newTab()
        guard panel.page.url == nil, agentPhase("blank-ready"), agentPhase("blank-done"),
              panel.page.url == url else { print("FAIL empty page navigation"); return 1 }
        guard agentPhase("changed-ready"), agentPhase("changed-done"), panel.page.url == changed.appendingPathComponent("unrelated"),
              !panel.agentControl.active else { print("FAIL unrelated page claimed"); return 1 }
        guard agentPhase("slow-ready"), wait(5, { panel.agentControl.active && panel.page.isLoading }) else { return 1 }
        button.performClick(nil)
        guard agentPhase("slow-done"), wait(5, { panel.page.url == slow && !panel.page.isLoading }),
              panel.store.agentPaused("test:cx"), !panel.agentControl.active else { print("FAIL navigation revoke"); return 1 }
        print("PASS unrelated destination rejected and loading takeover cancelled")
        button.performClick(nil)
        panel.switchPane("test:other")
        controller.load(path: MenuBarWaitItem.routePath("test:other"), on: mirror)
        guard wait(5, { BrowserURL.pane(controller.webView.url) == "test:other" && !controller.browserVisible }) else { return 1 }
        let foreground = panel.currentTabID
        guard agentPhase("background-nav-ready"), agentPhase("background-nav-done"),
              panel.pane == "test:other", panel.currentTabID == foreground, !controller.browserVisible,
              original.tabs[original.state.selectedID]?.page.url == second else { print("FAIL background navigation"); return 1 }
        controller.load(path: MenuBarWaitItem.routePath("test:cx"), on: mirror)
        guard wait(5, { panel.currentGroup === original && controller.browserVisible }) else { return 1 }
        print("PASS background navigation preserves foreground pane and tab")
        panel.selectTab(previous)
        panel.open(url)
        guard wait(5, { panel.page.url == url && !panel.page.isLoading && panel.page.title == "Browser agent check" }),
              agentPhase("original-ready") else { print("FAIL navigation restore"); return 1 }
        print("PASS original tab preserved and address text alone cannot navigate")
        holdPreview = "正在点击"
        guard agentPhase("identity-ready") else { return 1 }
        guard wait(6, { overlay()?.accessibilityValue() as? String == "正在点击" }) else { return 1 }
        identity = sid + "-replacement"
        holdPreview = nil
        guard wait(3, { !panel.agentControl.active }), panel.page.title == "Browser agent check" else {
            print("FAIL identity change during preview"); return 1
        }
        panel.agentControl.observe("test:cx")
        guard wait(2, { panel.store.agentPaused("test:cx") }), !wait(1, { panel.agentControl.active }) else {
            print("FAIL replacement inherited old page"); return 1
        }
        print("PASS replacement identity cancels preview and cannot inherit prior page")
        return 0
    }

    @MainActor private static func agentPhase(_ name: String) -> Bool {
        print("STAGE publish \(name)")
        guard let directory = ProcessInfo.processInfo.environment["TOWER_AGENT_PHASES"] else { return false }
        let root = URL(fileURLWithPath: directory)
        do { try Data(name.utf8).write(to: root.appendingPathComponent("native"), options: .atomic) }
        catch { print("FAIL phase publish: \(name)"); return false }
        let deadline = Date().addingTimeInterval(15)
        while Date() < deadline {
            if (try? String(contentsOf: root.appendingPathComponent("python"), encoding: .utf8)) == name { return true }
            RunLoop.main.run(until: Date().addingTimeInterval(0.025))
        }
        print("FAIL phase acknowledgement: \(name)")
        return false
    }
}

@MainActor private struct ActivityCheck {
    let controller: MacWebController
    private var web: WKWebView { controller.webView }

    func trace(_ step: String) {
        let panel = controller.browser
        let activity = panel.agentControl.activity(for: "test:cx")
        print("STAGE \(step) route=\(BrowserURL.pane(web.url) ?? "none") chatLoading=\(web.isLoading) "
              + "visible=\(controller.browserVisible) panel=\(panel.pane ?? "none") pageLoading=\(panel.page.isLoading) "
              + "originalTab=\(panel.currentTabID == activity?.tab) finished=\(activity?.finished == true)")
    }

    static func checkBinding() -> Bool {
        var activity = BrowserActivity(pane: "test:cx", tab: UUID(), host: "example.test")
        activity.finished = true
        activity.bindAnchor(user: "wrong", reply: "wrong", send: "")
        activity.finished = false
        activity.bindAnchor(user: String(repeating: "x", count: 257), reply: "wrong", send: "")
        activity.bindAnchor(user: "wrong", reply: "wrong\n", send: "")
        activity.bindAnchor(user: "wrong", reply: "", send: "send-123456!")
        let pending = "send-123456789"
        activity.bindAnchor(user: "", reply: "", send: pending)
        activity.bindAnchor(user: "wrong", reply: "", send: "send-987654321")
        activity.bindAnchor(user: "question", reply: "", send: pending)
        activity.bindAnchor(user: "other", reply: "wrong", send: "")
        activity.bindAnchor(user: "", reply: "answer", send: "")
        return activity.userId == "question" && activity.replyId == "answer" && activity.sendId == pending
    }

    func matches(_ expression: String, world: WKContentWorld = .page) -> Bool {
        let source = """
        (() => {
          const chat = document.querySelector('#chat'), cards = document.querySelectorAll('[data-tower-activity]');
          const card = cards[0], button = action => card?.querySelector('[data-action="'+action+'"]');
          return !!(\(expression));
        })()
        """
        let deadline = Date().addingTimeInterval(3)
        var diagnostic = "no response"
        repeat {
            var value: Bool?
            web.evaluateJavaScript(source, in: nil, in: world) { result in
                switch result {
                case .success(let result):
                    value = result as? Bool ?? false
                    diagnostic = "predicate false"
                case .failure(let error):
                    diagnostic = "evaluation error \((error as NSError).code)"
                    value = false
                }
            }
            while value == nil && Date() < deadline { RunLoop.main.run(until: Date().addingTimeInterval(0.01)) }
            if value == true { return true }
        } while Date() < deadline
        print("FAIL activity DOM: \(expression.prefix(32)), \(diagnostic), route=\(BrowserURL.pane(web.url) ?? "none"), loading=\(web.isLoading)")
        return false
    }

    func reloadWithNextTurn() -> Bool {
        guard matches("(sessionStorage.setItem('nextTurn','1'),true)"), web.reload() != nil else { return false }
        trace("chat reload requested")
        let deadline = Date().addingTimeInterval(5)
        while web.isLoading && Date() < deadline { RunLoop.main.run(until: Date().addingTimeInterval(0.025)) }
        trace("chat reload wait ended")
        guard !web.isLoading, BrowserURL.pane(web.url) == "test:cx" else { return false }
        return matches("chat.querySelector('[data-id=nextAnswer]') && document.readyState==='complete'")
            && matches("cards.length===1 && button('dismiss') && card.previousElementSibling?.dataset.id==='answer'")
            && matches("card.nextElementSibling?.dataset.id==='nextQuestion'")
    }

    func checkAnchor(_ id: UUID) -> Bool {
        let control = controller.browser.agentControl
        guard let activity = control.activity(for: "test:cx"), activity.id == id,
              activity.userId == "question", activity.replyId == "answer" else {
            print("FAIL original activity anchor"); return false
        }
        guard matches("""
            (webkit.messageHandlers.towerActivity.postMessage({pane:'test:cx',id:'\(id.uuidString)',
              action:'anchor',userId:'nextQuestion',replyId:'nextAnswer',sendId:'send-123456789'}),true)
            """, world: BrowserActivityBridge.world), let saved = control.activity(for: "test:cx") else { return false }
        return saved.userId == activity.userId && saved.replyId == activity.replyId && saved.sendId.isEmpty
    }

    func post(_ id: UUID, _ action: String) -> Bool {
        matches("(webkit.messageHandlers.towerActivity.postMessage({pane:'test:cx',id:'\(id.uuidString)',action:'\(action)'}),true)",
                world: BrowserActivityBridge.world)
    }

    func checkIdentity(_ sid: String) -> Bool {
        let ready = "cards.length===1 && chat.contains(card) && button('stop') && !card.outerHTML.includes('\(sid)')"
        guard matches(ready) else { return false }
        controller.model.locked = true
        let hidden = matches("!card")
        controller.model.locked = false
        return hidden && matches(ready) && matches("!window.webkit?.messageHandlers?.towerActivity && !globalThis.towerActivityUpdate")
            && matches("(button('stop').click(),true)") && matches(ready)
            && matches("(chat.dataset.identityPending='1',true)") && matches("!card")
            && matches("(chat.dataset.identityPending='0',true)") && matches(ready)
            && matches("(chat.dataset.sendSid='replacement',true)") && matches("!card")
            && matches("(chat.dataset.sendSid='\(sid)',true)") && matches(ready)
    }

    func preview() -> Bool {
        guard let output = ProcessInfo.processInfo.environment["TOWER_ACTIVITY_PREVIEW"] else { return true }
        var saved: Bool?
        web.takeSnapshot(with: nil) { image, _ in
            guard let data = image?.tiffRepresentation,
                  let png = NSBitmapImageRep(data: data)?.representation(using: .png, properties: [:]) else {
                saved = false; return
            }
            do { try png.write(to: URL(fileURLWithPath: output)); saved = true }
            catch { saved = false }
        }
        let deadline = Date().addingTimeInterval(4)
        while saved == nil && Date() < deadline { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
        return saved == true
    }
}
#endif
