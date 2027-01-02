#if TOWER_CHROMIUM
import Foundation

/// 一个会话对网页的控制状态：谁在控制、正在做什么、什么时候到期。
@MainActor
final class BrowserAgentSession {
    let sid: String
    var socket: BrowserAgentSocket?
    var generation = UUID()
    var activity: BrowserActivity?
    var targetURL: URL?
    weak var targetPage: ChromiumPage?
    var driver: BrowserAgentPage?
    var feedback: BrowserAgentFeedback?
    private(set) var deadline = ContinuousClock.now
    private var used: ContinuousClock.Instant?
    /// 最近一次动作完成的时间。
    private(set) var acted = ContinuousClock.now
    private var expiry: Task<Void, Never>?
    var checking = false
    var navigating = false
    /// 正在打开的新网页已经换上了，只是还没加载完。
    var landed = false
    var active: Bool { navigating || driver != nil }
    var busy: Bool { navigating || running != nil }
    /// 上次被打断的明确原因，导航途中被打断时用来答复。
    private(set) var halted: String?
    var changed: () -> Void = {}
    private var running: UUID?
    private var pendingReply: BrowserAgentSocket.Reply?

    private static let messages = ["snapshot": "正在读取", "screenshot": "正在截图", "click": "正在点击", "hover": "正在悬停",
                                   "fill": "正在填写", "fill_click": "正在填写", "clear": "正在清空", "select": "正在选择", "login": "正在登录",
                                   "press": "正在按键", "scroll": "正在滚动", "wait": "正在等待", "wait_gone": "正在等待", "upload": "正在传文件"]
    /// 各动作的总时限，都比命令行那头短，保证能把原因带回去。
    private static let limits = ["wait": 18, "wait_gone": 18, "select": 22, "fill": 16, "fill_click": 21, "login": 21, "upload": 21]

    init(sid: String) { self.sid = sid }

    /// 本次接管读到过的敏感字段值；只用来遮掉标题等处的回显，归还后清空。
    private var secrets: Set<String> = []
    func hide(_ text: String, filled: BrowserAgentMask) -> String {
        BrowserAgentTree.hide(filled.hide(text), secrets.union(driver?.secrets ?? []))
    }

    /// 用一次网页，返回是不是新的一轮：归还以后，或隔了十分钟。中间换标签、换公司、开新网址都算同一轮。
    func begin() -> Bool {
        defer { used = .now }
        return used.map { .now - $0 > .seconds(600) } ?? true
    }

    /// 十分钟没有新操作才自动归还；每次操作都重新计时。
    func extend() {
        deadline = .now.advanced(by: .seconds(600))
        guard expiry == nil else { return }
        expiry = Task { [weak self] in
            while let end = self?.deadline, end > .now {
                do { try await Task.sleep(until: end, clock: .continuous) } catch { return }
            }
            self?.stop()
        }
    }

    /// certain 表示原因已经明确，直接报原因；否则优先说明动作停在哪一步。
    func stop(released: Bool = false, reason: String = "控制已结束", certain: Bool = false) {
        let interruption = certain ? reason : driver?.interruption ?? reason
        halted = certain ? reason : nil
        generation = UUID()
        navigating = false
        secrets = released ? [] : secrets.union(driver?.secrets ?? [])
        if released { used = nil }
        driver?.detach()
        feedback?.removeFromSuperview()
        feedback = nil
        driver = nil
        if released && running == nil {
            targetURL = targetPage?.url
            activity?.finished = true
            activity?.message = "已归还控制"
        } else { activity = nil; targetURL = nil; targetPage = nil }
        running = nil
        pendingReply?(["ok": false, "error": "\(interruption)，请核对页面，不要自动重试"])
        pendingReply = nil
        expiry?.cancel()
        expiry = nil
        changed()
    }

    func execute(_ driver: BrowserAgentPage, _ request: BrowserAgentRequest, _ reply: @escaping BrowserAgentSocket.Reply) {
        guard running == nil else { reply(["ok": false, "error": "已有操作正在进行"]); return }
        let operation = UUID()
        running = operation
        pendingReply = reply
        extend()
        activity?.message = Self.messages[request.action] ?? "正在操作"
        changed()
        let watchdog = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(Self.limits[request.action] ?? 11)) } catch { return }
            guard let self, self.running == operation else { return }
            let hint = "页面没有响应，可能弹出了要你处理的窗口"
            if let done = driver.interruption { driver.interruption = "\(done)，\(hint)" }
            self.stop(reason: hint)
        }
        Task { [weak self] in
            defer { watchdog.cancel() }
            do {
                let result = try await driver.perform(request) { [weak self] message in
                    guard let self, self.running == operation else { return }
                    self.activity?.message = message
                    self.changed()
                }
                guard let self, self.running == operation, driver.valid() else { throw CancellationError() }
                self.running = nil
                self.acted = .now
                driver.interruption = nil
                self.pendingReply = nil
                self.activity?.message = result["ok"] as? Bool == true ? "等待下一步" : "未执行成功"
                self.changed()
                reply(result)
            } catch {
                if self?.running == operation { self?.stop() }
            }
        }
    }
}
#endif
