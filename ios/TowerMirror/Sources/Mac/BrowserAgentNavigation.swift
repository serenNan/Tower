#if TOWER_CHROMIUM
import AppKit

struct BrowserAgentNavigation {
    static let actions = ["navigate", "new_tab", "back", "forward", "reload"]
    enum Step { case open, entry(Int), reload }
    let url: URL
    let step: Step

    static func external(_ url: URL) -> Bool {
        guard let host = url.host?.lowercased(),
              host.range(of: #"^(?:[a-z0-9-]+\.)+[a-z][a-z-]*$"#, options: .regularExpression) != nil,
              ![".local", ".localhost", ".internal", ".lan"].contains(where: host.hasSuffix) else { return false }
        return true
    }

    static func parse(_ text: String) -> URL? {
        guard text.utf8.count <= 4096, !text.contains("\\"),
              text.rangeOfCharacter(from: .whitespacesAndNewlines.union(.controlCharacters)) == nil,
              let url = BrowserURL.webURL(text), url.user == nil, url.password == nil,
              (1...65535).contains(url.port ?? 443), !url.absoluteString.contains("%00") else { return nil }
        guard var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return nil }
        parts.scheme = parts.scheme?.lowercased()
        parts.host = parts.host?.lowercased()
        if parts.path.isEmpty { parts.path = "/" }
        if parts.port == (parts.scheme == "https" ? 443 : 80) { parts.port = nil }
        return parts.url
    }

    /// 给会话 AI 看的网址：登录令牌一类参数只留名字，代填过的密码出现在哪都遮。
    static func display(_ url: URL?, filled: BrowserAgentMask = .init()) -> String {
        let text = filled.hide(address: url?.absoluteString ?? "")
        let secret = #"(?i)([?&#;](?:[^=&#;]*(?:token|secret|pass|pwd|cc[-_]|csc|session|signature|credential|auth|ticket|otp|verif|captcha|card|cvv|cvc|code|pin|api_?key|access_?key)[^=&#;]*|sid|sig|jwt|key))=[^&#;]*"#
        return String(text.replacingOccurrences(of: secret, with: "$1=…", options: .regularExpression).prefix(1000))
    }

    @MainActor static func target(_ request: BrowserAgentRequest, _ page: ChromiumPage) async throws -> Self {
        switch request.action {
        case "navigate", "new_tab":
            guard let text = request.url, let url = parse(text) else { throw BrowserAgentFailure("网址无效") }
            return Self(url: url, step: .open)
        case "reload":
            guard let url = page.url.flatMap({ parse($0.absoluteString) }) else { throw BrowserAgentFailure("当前标签是空白页") }
            return Self(url: url, step: .reload)
        default:
            let (current, entries) = await history(page)
            let index = current + (request.action == "back" ? -1 : 1)
            guard entries.indices.contains(index), let text = entries[index]["url"] as? String,
                  let url = parse(text), let entry = entries[index]["id"] as? Int
            else { throw BrowserAgentFailure(request.action == "back" ? "已经是最早的一页" : "没有可以前进的页面") }
            return Self(url: url, step: .entry(entry))
        }
    }

    @MainActor private static func history(_ page: ChromiumPage) async -> (Int, [[String: Any]]) {
        let result = await command(page, "Page.getNavigationHistory")
        return (result?["currentIndex"] as? Int ?? 0, result?["entries"] as? [[String: Any]] ?? [])
    }

    @MainActor private static func document(_ page: ChromiumPage) async -> [String: Any]? {
        (await command(page, "Page.getFrameTree")?["frameTree"] as? [String: Any])?["frame"] as? [String: Any]
    }

    @MainActor static func command(_ page: ChromiumPage, _ method: String,
                                   _ arguments: [String: Any] = [:]) async -> [String: Any]? {
        await withCheckedContinuation { continuation in
            var pending: CheckedContinuation<[String: Any]?, Never>? = continuation
            page.view.agentCommand(method, arguments: arguments) { value, error in
                pending?.resume(returning: error == nil ? value as? [String: Any] : nil)
                pending = nil
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) {
                pending?.resume(returning: nil)
                pending = nil
            }
        }
    }

    /// 没显示的网页平时停着；打开期间让它照常工作，不然靠动画出内容的网页要等到第一次读取才动。
    @MainActor private static func rouse(_ page: ChromiumPage) async {
        _ = await command(page, "Emulation.setFocusEmulationEnabled", ["enabled": true])
    }

    /// 发起导航并等到新文档。以文档编号变化为准，不要求网址全等（会有跳转、补斜杠、登录页）。
    /// 返回 nil 表示控制已被收回。
    /// downloads 数本标签的下载；变多说明这是下载链接：不会有新页面，网页停在原处。
    @MainActor func arrive(_ page: ChromiumPage, downloads: () -> Int, landed: () -> Void, valid: () -> Bool) async throws -> (url: URL, loading: Bool)? {
        let before = page.url == nil ? nil : await Self.document(page)?["loaderId"] as? String
        let serial = page.loadSerial, errors = page.errorSerial, fresh = page.url == nil, origin = page.url, saved = downloads()
        if !fresh { await Self.rouse(page) }  // 刚开的标签头十秒本来就醒着
        guard valid() else { return nil }
        switch step {
        case .open: page.load(url)
        case .reload: page.reload()
        case .entry(let id): _ = await Self.command(page, "Page.navigateToHistoryEntry", ["entryId": id])
        }
        let start = ContinuousClock.now
        let limit = start.advanced(by: .seconds(fresh ? 20 : 15))
        var committed: ContinuousClock.Instant?, readable: ContinuousClock.Instant?
        while ContinuousClock.now < limit {
            do { try await Task.sleep(for: .milliseconds(60)) } catch { return nil }
            guard valid() else { return nil }
            if downloads() != saved { return (page.url ?? url, false) }
            if page.errorSerial != errors { throw BrowserAgentFailure("网页打不开：\(page.errorText)") }
            guard let frame = await Self.document(page), let loader = frame["loaderId"] as? String else { continue }
            if frame["unreachableUrl"] != nil { throw BrowserAgentFailure("网页打不开：\(page.errorText)") }
            // 只改锚点或站内路由时文档不换，看加载有没有走完、历史位置到没到。
            var arrived = loader != before && frame["url"] as? String != "about:blank"
            // 出发前没读到旧文档编号（旧页面卡住）时分不清新旧，要另有证据：网址变了，或原址加载完了一次。
            if before == nil, !fresh {
                arrived = arrived && (page.url != origin || (page.loadSerial != serial && !page.isLoading && (origin == url || page.url == url)))
            }
            if !arrived, page.loadSerial != serial, !page.isLoading { arrived = page.url == url }
            if !arrived, case .entry(let id) = step {
                let (current, entries) = await Self.history(page)
                arrived = entries.indices.contains(current) && entries[current]["id"] as? Int == id
            }
            guard arrived, let now = page.url else { continue }
            if committed == nil { committed = .now; landed() }
            if !page.isLoading { return (now, false) }
            // 统计脚本、长连接会让加载一直不结束；正文能读了就交回去，由 AI 决定读还是等。
            let state = await Self.command(page, "Runtime.evaluate", ["expression": "document.readyState", "returnByValue": true])
            if (state?["result"] as? [String: Any])?["value"] as? String ?? "loading" == "loading" { readable = nil }
            else if readable == nil { readable = .now }
            if ContinuousClock.now - committed! > .seconds(3) || readable.map({ .now - $0 > .milliseconds(600) }) == true { return (now, true) }
        }
        if committed != nil, let now = page.url { return (now, true) }
        throw BrowserAgentFailure("15 秒内没有打开新页面，可能是下载链接或网络太慢")
    }
}

@MainActor extension BrowserAgentControl {
    func navigate(_ request: BrowserAgentRequest, _ session: BrowserAgentSession,
                  _ panel: MacBrowserPanel) async -> [String: Any] {
        let pane = request.pane
        guard !session.busy else { return ["ok": false, "error": "已有操作正在进行"] }
        let stamp = session.generation
        var (group, runtime) = ready(pane, panel)
        do {
            guard let origin = runtime.page as? ChromiumPage else { throw BrowserAgentFailure("当前标签不可用") }
            let target = try await BrowserAgentNavigation.target(request, origin)
            // 重新加载的是用户已经打开的页面，不再按外站限制。
            let external: Bool
            if case .reload = target.step { external = true } else { external = navigationTarget(target.url) }
            guard external, allowed(pane, target.url) else { throw BrowserAgentFailure("仅支持外部网站") }
            guard try await confirm(pane, session, session.generation), sessions[pane] === session, !session.busy,
                  selections[pane] === group, group.tabs[group.state.selectedID] === runtime
            else { throw BrowserAgentFailure(session.generation == stamp ? "网页刚被切换，请重新读取页面" : refusal(pane)) }
            if request.action != "new_tab" { try leaveAlone(runtime.page.pageView) }  // 核对那几秒里用户可能刚点了全屏
            session.stop()
            if request.action == "new_tab" {
                panel.newTab(in: group)
                runtime = mount(group, panel)
            }
            guard let page = runtime.page as? ChromiumPage else { throw BrowserAgentFailure("当前标签不可用") }
            return try await annotate(load(target, session, pane, group, runtime, page, panel), group, panel)
        } catch {
            return ["ok": false, "error": (error as? BrowserAgentFailure)?.reason ?? "导航没有完成，请重新读取页面"]
        }
    }

    private func load(_ target: BrowserAgentNavigation, _ session: BrowserAgentSession, _ pane: String,
                      _ group: MacBrowserRuntimeGroup, _ runtime: MacBrowserTabRuntime, _ page: ChromiumPage,
                      _ panel: MacBrowserPanel) async throws -> [String: Any] {
        let stamp = session.generation
        func valid() -> Bool {
            sessions[pane] === session && session.generation == stamp && selections[pane] === group &&
            group.tabs[group.state.selectedID] === runtime && runtime.page === page && !panel.store.agentPaused(pane)
        }
        defer { if session.generation == stamp { session.stop() } }
        // 没打开成就没人归还，别让它在后台一直醒着。
        defer { if session.driver?.view !== page.view { page.view.agentCommand("Emulation.setFocusEmulationEnabled", arguments: ["enabled": false]) { _, _ in } } }
        (session.navigating, session.landed) = (true, false)
        session.activity = BrowserActivity(pane: pane, tab: runtime.id, host: target.url.host ?? "网页", message: "正在打开网页")
        let feedback = BrowserAgentFeedback(frame: .zero)
        _ = runtime.agentHost
        session.feedback = feedback
        feedback.mount(page.view) { [weak session, weak panel] in
            guard let session, session.generation == stamp else { return }
            panel?.store.pauseAgent(true, for: pane, by: .overlay)
            session.stop()
        }
        feedback.note("正在打开网页")
        session.changed()
        panel.beginLoginNavigation(in: runtime)
        if panel.isCurrent(group) { panel.controls.dismissSuggestions(); panel.hideHint() }
        let begun = ContinuousClock.now
        guard let (actual, loading) = try await target.arrive(page, downloads: { group.downloads.filter { $0.tab == runtime.id }.count },
                                                                      landed: { session.landed = true }, valid: valid), valid(),
              try await confirm(pane, session, stamp), valid()
        else { throw BrowserAgentFailure(session.halted ?? "控制已被收回或标签已切换，请核对页面") }
        var reloading = false
        if case .reload = target.step { reloading = true }
        guard allowed(pane, actual), reloading || navigationTarget(actual)
        else { throw BrowserAgentFailure("网页跳到了不允许操作的地址") }
        session.stop()
        start(session, pane, group, runtime, page, actual)
        session.activity?.message = "已打开网页"
        session.changed()
        var result: [String: Any] = ["ok": true, "url": BrowserAgentNavigation.display(actual, filled: filled(group.company))]
        // 标题也可能带着页面里的敏感值，先收齐再给；还在加载时不等，读取页面时自然会给。
        if !loading, let driver = session.driver, (try? await driver.learn()) != nil { result["title"] = session.hide(page.title ?? "", filled: filled(group.company)) }
        if BrowserAgentNavigation.parse(actual.absoluteString) != target.url { result["redirected"] = true }
        if loading { result["loading"] = true }
        if let driver = session.driver { result.merge((try? await driver.saved(within: 6, since: begun)) ?? [:]) { $1 } }
        return result
    }
}
#endif
