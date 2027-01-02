#if TOWER_CHROMIUM
import Foundation

/// 给会话 AI 看的失败原因；不结束控制。
struct BrowserAgentFailure: Error {
    let reason: String
    /// 只是这条路走不通，什么都没输入，可以换别的办法继续。
    var soft = false
    init(_ reason: String, soft: Bool = false) { (self.reason, self.soft) = (reason, soft) }
}

/// 一次接管期间对一个网页标签的操作。读取在 +Read，输入在 +Input，下拉在 +Choose。
@MainActor
final class BrowserAgentPage {
    struct Ref {
        let node: Int
        let kind: BrowserAgentTree.Kind
        let role: String
        let name: String
        var print = ""
        var sensitive = false
        var readonly = false
        /// 声明了自己会弹出列表或菜单。
        var popup = false
        var password = false
    }

    private(set) weak var view: TowerChromiumView?
    let feedback: BrowserAgentFeedback
    private var context: Int?
    private var marked = BrowserAgentMask()
    var refs: [Ref] = []
    var stamp = ""
    /// 上次读到的文字，用来指出动作之后新出现了什么（保存成功、校验报错）。
    var known: Set<String> = []
    /// 真实输入已经发出：之后的加载是动作的结果，不算被打断。
    private(set) var dispatched = false
    private var earlier = false
    /// 这一步已经往网页里点过、按过、填过，和最近一次的时间；读取、等待、滚动、悬停不算，它们弹不出全屏。
    private(set) var pressed = false
    private(set) var touched: ContinuousClock.Instant?
    var interruption: String?
    /// upload 正等着网页来要的文件。
    var upload: BrowserAgentUpload?
    /// 绝不交给网页的文件。
    var withheld: (String) -> Bool = { _ in false }
    /// 会话 AI 的点击让网页要了文件、没弹框：下一次答复里说一声。
    var chooserBlocked = false
    /// 往网页里点过、按过一下，选文件框是不是它点出来的要靠这个认。
    var touching: () -> Void = {}
    var valid: () -> Bool = { false }
    var loading: () -> Bool = { false }
    var address: () -> URL? = { nil }
    var confirmIdentity: () async throws -> Bool = { false }

    init(view: TowerChromiumView, feedback: BrowserAgentFeedback) {
        self.view = view
        self.feedback = feedback
    }

    var departures: () -> Int = { 0 }
    var tabCount: () -> Int = { 0 }
    /// 这一页点出来、还没到网址的新标签：还在加载为 true，不转了为 false，没有这样的标签为 nil。
    var bud: () -> Bool? = { nil }
    /// 控制期间的下载；参数为真时只要这个标签引出来的。
    var downloads: (Bool) -> [BrowserDownload] = { _ in [] }
    /// 取用户存好的账号；参数为真表示要填密码。没存过、填得太勤都会抛错说明。
    var account: (Bool) throws -> BrowserLogin = { _ in throw CancellationError() }
    /// 这个登录空间里代填过的密码，和再记一个进去。
    var filled: () -> BrowserAgentMask = { .init() }
    var keep: (String) -> Void = { _ in }
    /// 代填时打到了哪；没打完的半截也要遮。
    var typed = ""
    var shownAddress: String { BrowserAgentNavigation.display(address(), filled: filled()) }
    /// 读到登录页时告诉会话 AI 怎么登录。
    var loginHint: () -> String = { "" }
    /// 已经告诉过会话 AI 的标签数；新窗口常常隔一会儿才弹，之后任何一次读取都补报。
    private var seenTabs: Int?
    /// 当前文档的加载编号；编号变了说明换页，旧引用和脚本环境全部作废，控制保留。
    private var loader = ""
    private var suspect = false
    private var moved = false
    /// 当前文档是什么时候到的。
    private(set) var arrived = ContinuousClock.now
    /// 动作期间锁定的文档；中途换页后这次动作的每一步都会被拒，免得把旧控件的操作落到新页面上。
    private var anchor: String?
    var strayed: Bool { anchor != nil && anchor != loader }
    /// 已经按下、还没松开的鼠标或按键；松开只发一次。
    private var held: (name: String, args: [String: Any])?
    /// 每次接管用自己的脚本环境，旧操作迟到的收尾动不到新操作的守卫。
    private let realm = "TowerBrowserAgent-" + UUID().uuidString.prefix(8)
    /// 页面里敏感字段的当前值，只用来遮掉别处的回显。
    var secrets: Set<String> = []

    func pin(_ on: Bool) { anchor = on ? loader : nil }

    /// 网页开始加载（可能只是里面的框架在加载），下一条命令前先核对是不是换页了。
    func mayChange() { suspect = true }

    @discardableResult
    func sync() async throws -> Bool {
        let current = try await frame().loader
        suspect = false
        guard current != loader else { return false }
        (loader, context, refs, stamp, known, moved) = (current, nil, [], "", [], true)
        arrived = .now
        return true
    }

    /// 归还控制：撤掉守卫和焦点模拟，网页回到没人操作的状态。
    func detach() {
        letGo()
        clean()
        finish("Emulation.setFocusEmulationEnabled", ["enabled": false])
    }

    func command(_ name: String, _ args: [String: Any] = [:]) async throws -> [String: Any] {
        // 换了文档，脚本环境跟着作废，脚本类命令自己会失败；鼠标、键盘、读取不认文档，加载途中发之前都要核对。
        let bound = name.hasPrefix("Runtime.") || name.hasPrefix("DOM.")
        if anchor != nil, !strayed, suspect || (loading() && !bound) { try await sync() }
        guard !strayed else { throw Self.gone }
        do { return try await send(name, args) } catch let failure as BrowserAgentFailure {
            if anchor != nil, (try? await sync()) == true { throw Self.gone }
            throw failure
        }
    }

    private static let gone = BrowserAgentFailure("页面已经跳转，请重新读取")

    private func send(_ name: String, _ args: [String: Any] = [:]) async throws -> [String: Any] {
        guard let view, valid() else { throw CancellationError() }
        return try await withCheckedThrowingContinuation { continuation in
            // 桥保证每条命令恰好回一次：正常回包、20 秒没回、页面关闭三者取其一。
            view.agentCommand(name, arguments: args) { value, error in
                if error == nil, let result = value as? [String: Any] { continuation.resume(returning: result) }
                else { continuation.resume(throwing: BrowserAgentFailure("页面没有响应这一步，请重新读取页面")) }
            }
        }
    }

    /// 必须送达的收尾（松开鼠标、撤守卫）：控制被收回也要发，不等结果。
    func finish(_ name: String, _ args: [String: Any]) {
        view?.agentCommand(name, arguments: args) { _, _ in }
    }

    /// 按下并记住怎么松开；换页、出错、控制被收回都会松开，而且只松一次。
    func hold(_ name: String, down: [String: Any], up: [String: Any]) async throws {
        held = (name, up)
        do { _ = try await command(name, down) } catch { letGo(); throw error }
    }

    func release() async throws {
        guard let up = held else { return }
        guard valid() else { letGo(); throw CancellationError() }
        held = nil
        _ = try? await send(up.name, up.args)
    }

    private func letGo() {
        guard let up = held else { return }
        held = nil
        finish(up.name, up.args)
    }

    private func clean() {
        if let context { finish("Runtime.evaluate", ["expression": BrowserAgentScript.clean, "contextId": context]) }
    }

    func world() async throws -> Int {
        let identifier: Int
        if let context { identifier = context } else {
            let result = try await command("Page.createIsolatedWorld", ["frameId": try await frame().id, "worldName": realm])
            guard let made = result["executionContextId"] as? Int else { throw BrowserAgentFailure("页面还没准备好，请稍后读取") }
            (identifier, marked) = (made, .init())
        }
        // 让本脚本环境认得代填过的密码，别的会话刚填的也算；网页自己的脚本看不到这份名单。
        let mask = filled()
        if mask != marked {
            let list = String(decoding: try JSONSerialization.data(withJSONObject: ["words": Array(mask.words), "pattern": mask.pattern] as [String: Any]), as: UTF8.self)
            _ = try await command("Runtime.evaluate", ["expression": "void (globalThis.towerFilled = \(list))", "contextId": identifier])
            marked = mask
        }
        context = identifier
        return identifier
    }

    func frame() async throws -> (id: String, loader: String) {
        let tree = try await send("Page.getFrameTree")
        guard let frame = (tree["frameTree"] as? [String: Any])?["frame"] as? [String: Any], let id = frame["id"] as? String
        else { throw BrowserAgentFailure("页面还没准备好，请稍后读取") }
        return (id, frame["loaderId"] as? String ?? "")
    }

    func evaluate(_ expression: String) async throws -> Any? {
        let result = try await command("Runtime.evaluate", ["expression": expression, "contextId": try await world(),
                                                            "returnByValue": true, "timeout": 2000])
        return (result["result"] as? [String: Any])?["value"]
    }

    func handle(_ node: Int) async throws -> String {
        let world = try await world()
        guard !strayed else { throw Self.gone }
        // 一次读取要问几百个控件：这里只是取编号，不逐个核对换没换页，真正动手的那条命令会核对。
        let result = try? await send("DOM.resolveNode", ["backendNodeId": node, "executionContextId": world, "objectGroup": "tower"])
        guard let id = (result?["object"] as? [String: Any])?["objectId"] as? String
        else { throw BrowserAgentFailure("控件已不在页面上，请重新读取页面") }
        return id
    }

    @discardableResult
    func call(_ node: Int, _ function: String, _ values: [Any] = []) async throws -> Any? {
        let result = try await command("Runtime.callFunctionOn", [
            "objectId": try await handle(node), "functionDeclaration": function, "returnByValue": true, "awaitPromise": true,
            "arguments": values.map { ["value": $0] },
        ])
        return (result["result"] as? [String: Any])?["value"]
    }

    func pause(_ milliseconds: Int) async throws {
        try await Task.sleep(for: .milliseconds(milliseconds))
        guard valid() else { throw CancellationError() }
    }

    // MARK: 动作入口

    func perform(_ request: BrowserAgentRequest, activity: (String) -> Void) async throws -> [String: Any] {
        (dispatched, earlier, pressed) = (false, false, false)
        if seenTabs == nil { seenTabs = tabCount() }
        interruption = nil
        // 不在前台的网页默认不处理鼠标、动画也停着；控制期间让它按「有焦点」工作。
        _ = try? await command("Emulation.setFocusEmulationEnabled", ["enabled": true])
        defer {
            pin(false)
            letGo()
            clean()
            feedback.rest()
            if valid() { finish("Runtime.releaseObjectGroup", ["objectGroup": "tower"]) }
        }
        do {
            try await sync()
            moved = false
            let result = try await run(request, activity)
            return noted(result)
        } catch let failure as BrowserAgentFailure {
            return noted(["ok": false, "error": dispatched ? "\(failure.reason)（动作可能已生效，先核对，不要自动重试）" : failure.reason])
        }
    }

    private func run(_ request: BrowserAgentRequest, _ activity: (String) -> Void) async throws -> [String: Any] {
        switch request.action {
        case "snapshot": return try await snapshot(filter: request.text)
        case "screenshot": return try await screenshot()
        case "wait", "wait_gone": return try await wait(request.text, gone: request.action == "wait_gone")
        case "fill_click": return try await fillThenClick(request, activity)
        default: return try await act(request)
        }
    }

    private func act(_ request: BrowserAgentRequest) async throws -> [String: Any] {
        let before = Before(self)
        pin(true)
        var result: [String: Any]
        switch request.action {
        case "click", "hover":
            if request.ref.isEmpty { result = try await point(request, press: request.action == "click") }
            else { result = try await click(entry(request.ref), hover: request.action == "hover") }
        case "fill": result = try await fill(entry(request.ref), request.text)
        case "clear": result = try await fill(entry(request.ref), "")
        case "login": result = try await login([entry(request.ref)] + (request.nextRef.map { [try entry($0)] } ?? []))
        case "select": result = try await choose(entry(request.ref), request.text)
        case "upload": result = try await deliver(files: request.files ?? [], to: entry(request.ref))
        case "press": result = try await press(request.text, on: request.ref.isEmpty ? nil : entry(request.ref))
        case "scroll": result = try await scroll(request)
        default: throw BrowserAgentFailure("不支持该操作")
        }
        // 动作已经生效，收尾读取失败不能反过来说它没成功。
        result.merge(try await outcome(before)) { own, _ in own }
        return result
    }

    private func fillThenClick(_ request: BrowserAgentRequest, _ activity: (String) -> Void) async throws -> [String: Any] {
        pin(true)
        let field = try entry(request.ref), button = try entry(request.nextRef ?? "")
        guard field.kind == .field, button.role == "button", field.node != button.node else {
            throw BrowserAgentFailure("需要输入框和独立的按钮")
        }
        try await inspect(button)
        interruption = "填写结果未确认，未点击"
        let filled = try await fill(field, request.text)
        guard filled["ok"] as? Bool == true else { return filled }
        guard filled["matched"] == nil, let kept = filled["value"] as? String else {
            return filled.merging(["ok": false, "error": "已填写，但页面改了内容，未点击"]) { $1 }
        }
        interruption = "已填写，未点击"
        activity("正在点击")
        let before = Before(self)
        do {
            let plan = try await aim(button, button: true, status: "正在点击")
            guard try await press(button.node, plan, submitting: (field.node, kept, button.print)) else {
                return ["ok": false, "value": kept, "error": "已填写，但按钮按下后就被换掉或停用，没有收到完整的点击，请核对页面，不要自动重试"]
            }
            try await feedback.confirm("已点击")
        }
        catch let failure as BrowserAgentFailure { return ["ok": false, "error": "已填写，点击未完成：\(failure.reason)，请核对页面，不要自动重试"] }
        interruption = "已填写并点击，回读未确认"
        activity("正在读取")
        let after = try await outcome(before)
        var value = try await snapshot(filter: "")
        for key in ["navigated", "opened", "downloaded", "downloading", "download_failed", "value", "matched", "note"] { if let kept = after[key] ?? filled[key] { value[key] = kept } }
        return value
    }

    /// 网页新开的窗口在第几个标签；报过一次就不再重复。
    func opened() -> String? {
        let count = tabCount()
        defer { seenTabs = count }
        guard let seen = seenTabs, count > seen else { return nil }
        return "网页打开了新窗口，在第 \(count) 个标签，要看就 tab \(count)"
    }

    /// 网页的下载存到了哪；每个文件只报一次。正在下的最多等几秒，没下完就先说还在下。
    /// since 给动作用：只认它引出来的、只等它们；更早开始的大文件不陪着等，留给之后的读取去报。
    func saved(within seconds: Double, since: ContinuousClock.Instant? = nil) async throws -> [String: Any] {
        func fresh() -> [BrowserDownload] {
            downloads(since != nil).filter { !$0.reported && .now - $0.started < .seconds(600) && $0.started >= since ?? $0.started }
        }
        let end = ContinuousClock.now.advanced(by: .seconds(seconds))
        while fresh().contains(where: { $0.state == .started }), .now < end { try await pause(100) }
        var result: [String: Any] = [:]
        for (key, state) in [("downloaded", TowerDownloadState.finished), ("download_failed", .failed), ("downloading", .started)] {
            let files = fresh().filter { $0.state == state }
            if !files.isEmpty { result[key] = files.map { state == .finished ? $0.file.path : $0.file.lastPathComponent } }
        }
        fresh().filter { $0.state != .started }.forEach { $0.reported = true }
        return result
    }

    func entry(_ ref: String) throws -> Ref {
        let parts = ref.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count == 2, !stamp.isEmpty, String(parts[0]) == stamp, let number = Int(parts[1]), String(number) == parts[1],
              refs.indices.contains(number - 1) else { throw BrowserAgentFailure("引用失效，请重新读取页面") }
        return refs[number - 1]
    }

    /// 真实输入发出前的最后一道核对：会话身份、控制权、覆盖层都还在。
    func authorize() async throws {
        guard valid(), try await confirmIdentity(), valid(), feedback.superview != nil else { throw CancellationError() }
    }

    func willDispatch(_ message: String, pressing: Bool = true) {
        earlier = dispatched
        dispatched = true
        if pressing { (pressed, touched) = (true, .now); touching() }
        interruption = interruption?.hasPrefix("已填写") == true ? "已填写，\(message)" : message
    }

    /// 这一步被整个拦下，网页什么都没收到；同一动作里更早的步骤仍算数。
    func nothingDispatched() { dispatched = earlier }

    /// 动作之前网页的样子，用来分清之后的变化是不是它引起的。
    private struct Before {
        let url: URL?, busy: Bool, departures: Int, tabs: Int, time = ContinuousClock.now
        @MainActor init(_ page: BrowserAgentPage) { (url, busy, departures, tabs) = (page.address(), page.loading(), page.departures(), page.tabCount()) }
    }

    /// 等动作引起的加载告一段落。换了页，正文能读就行，不等图片和统计脚本；
    /// 动作之前就一直在转圈、又没有去新网址的，不陪着等。
    private func settle(_ before: Before, within seconds: Double = 6) async throws {
        let start = ContinuousClock.now
        var ready: ContinuousClock.Instant?
        while loading(), .now - start < .seconds(seconds) {
            try await pause(60)
            try await sync()
            guard moved else {
                if before.busy, departures() == before.departures { return }
                continue
            }
            guard (try? await evaluate("document.readyState !== 'loading'")) as? Bool == true else { ready = nil; continue }
            if ready == nil { ready = .now }
            if .now - ready! > .milliseconds(600) { return }
        }
    }

    /// 动作之后等页面稳定：跳转就等它加载，没跳转就看新出现的文字。
    private func outcome(_ before: Before) async throws -> [String: Any] {
        let start = ContinuousClock.now
        pin(false)
        try await pause(120)
        try await settle(before)
        try await sync()
        // 这一步点出来的新标签还没到网址时等一下：只为下载开的下完会自己关掉，先报「开了新标签」会让人白跑一趟。
        // 新标签没到网址、或本标签没换页，就不转了：多半是变成了下载，登记还要晚一点，机器忙时能晚一两秒。
        func pending() -> Bool? {
            if tabCount() > before.tabs, let busy = bud() { return busy }
            return !moved && departures() != before.departures ? loading() : nil
        }
        var stirred = ContinuousClock.now
        while let busy = pending(), busy ? .now - start < .seconds(4) : .now - stirred < .seconds(2),
              !downloads(true).contains(where: { $0.started >= before.time }) {
            if busy { stirred = .now }
            try await pause(50)
        }
        // 等网页和等下载合用一份时间，加起来不能超过一个动作的时限。
        var result = try await saved(within: max(1, 7 - (.now - start) / .seconds(1)), since: before.time)
        try await sync()
        // 收尾的工夫里网页才出发去新网址（脚本晚一点才跳、等下载时跳走）、还没到：等它到了再报，别只说「还在加载」。
        if !moved, loading(), departures() != before.departures, .now - start < .seconds(6) {
            try await settle(before, within: max(1, 7 - (.now - start) / .seconds(1)))
            // 去的也可能是下载；先前说「还在下」的这会儿多半下完了，以后一次为准。
            let later = try await saved(within: 1, since: before.time)
            result["downloading"] = nil
            result.merge(later) { ($0 as? [String] ?? []) + ($1 as? [String] ?? []) }
            try await sync()
        }
        if moved { result["navigated"] = true }
        if address() != before.url || result["navigated"] != nil { result["url"] = shownAddress }
        if loading() { result["loading"] = true }
        result["opened"] = opened()
        if result["navigated"] == nil, !known.isEmpty, let names = try? await names() {
            // 同名的只报一次，免得一排「详情」把真正新出现的挤掉。
            let fresh = names.filter { known.insert($0).inserted }
            if !fresh.isEmpty { result["appeared"] = Array(fresh.prefix(15)) }
        }
        return result
    }
}
#endif
