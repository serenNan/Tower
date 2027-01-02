#if TOWER_CHROMIUM
import AppKit

/// 「从 Chrome 带登录过来」：提示、确认、进度和结果，都在工具栏下面那一行。
@MainActor final class ChromeLogins {
    /// 自检换成自建的假 Chrome 和假钥匙，不碰用户的。
    var folder = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Google/Chrome")
    /// 会卡住：系统弹框问开机密码，等用户点了才有结果。
    var key: @Sendable () -> Data? = { KeychainVault(service: "Chrome Safe Storage").read("Chrome") }
    /// 系统设置里「文件与文件夹」那一页。
    var openSettings: () -> Void = {
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_FilesAndFolders")!)
    }
    private weak var panel: MacBrowserPanel?
    /// 已经开始带了，中途不重来。
    private var running = false
    /// 正在等用户打开系统开关，或者正在带。谁取消它，谁负责清空。
    private var task: Task<Void, Never>?
    /// 点过「不用」，这次启动里打开浏览器就不再提。
    private var declined = false

    func attach(_ panel: MacBrowserPanel) {
        self.panel = panel
        let controls = panel.controls
        controls.onChromeLogins = { [weak self] in self?.confirm() }
        controls.notice.onRetry = { [weak self] in self?.start() }
        controls.notice.onDismiss = { [weak self] in
            guard let self else { return }
            // 还在等的话，说的是系统开关，「要不要带登录」还没问过。
            if task == nil { self.panel?.tenants.askedChromeLogins = true }
            task?.cancel()
            task = nil
            declined = true
            self.panel?.controls.notice.clear()
        }
    }

    /// 打开浏览器时主动问一次；点了「不用」就不再问，入口一直在「公司、账号与常用站…」里。
    func offer() {
        guard let panel else { return }
        panel.controls.chromeLogins.isHidden = profiles.isEmpty
        guard task == nil, !declined else { return }
        task = Task {
            defer { if !Task.isCancelled { task = nil } }
            guard await allowed(folder.appendingPathComponent("Default/Bookmarks")),
                  self.panel?.tenants.askedChromeLogins == false, !profiles.isEmpty else { return }
            say("可以把 Chrome 里的登录带过来", button: "带过来…", dismiss: "不用") { [weak self] in self?.confirm() }
        }
    }

    /// 新版 macOS 默认不让别的程序读 Chrome 存的东西，也不弹框问，只能用户自己去设置里打开。没打开就说清楚并等着，点了「不用」才算了。
    private func allowed(_ file: URL) async -> Bool {
        // 在不在、多大都看得到，真去读内容才知道让不让。
        func refused() async -> Bool {
            await Task.detached {
                let handle = open(file.path, O_RDONLY)
                guard handle < 0 else { close(handle); return false }
                return errno != ENOENT
            }.value
        }
        var told = false
        while await refused(), !Task.isCancelled {
            if !told {
                told = true
                say("请到设置里展开 Tower、打开「Google Chrome」，不然苹果系统不让读书签和登录",
                    button: "打开设置", dismiss: "不用") { [weak self] in self?.openSettings() }
            }
            try? await Task.sleep(nanoseconds: 1_000_000_000)
        }
        guard !Task.isCancelled else { return false }
        if told { panel?.controls.notice.clear() }
        return true
    }

    /// 哪家公司对应哪个 Chrome 身份；眼前这家排最前，先带好先能用。
    private var profiles: [(company: String, folder: URL)] {
        guard let panel, let known = panel.history.imported?.index.profiles else { return [] }
        let current = panel.tenants.currentCompany
        return known.map { ($0.key, folder.appendingPathComponent($0.value)) }
            .filter { FileManager.default.fileExists(atPath: $0.1.appendingPathComponent("Cookies").path) }
            .sorted { ($0.0 == current ? 0 : 1, $0.0) < ($1.0 == current ? 0 : 1, $1.0) }
    }

    private func confirm() {
        guard !running, let window = panel?.view.window, window.attachedSheet == nil else { return }
        let alert = NSAlert()
        alert.messageText = "把 Chrome 里的登录带进 Tower？"
        alert.informativeText = """
            \(profiles.count) 家公司各带各的，互不混用。点「带过来」后，系统会弹框要这台 Mac 的开机密码，输完点「允许」。

            带过来以后：
            · 会话 AI 操作这些网站，用的就是你的登录身份
            · 同一个网站两边都登过的，多数会换成 Chrome 里那份
            · 两边是同一次登录，一边退出，另一边也可能要重新登
            · Google 等少数网站认浏览器，可能要重新登一次
            """
        alert.addButton(withTitle: "带过来")
        alert.addButton(withTitle: "取消").keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: window) { [weak self] in if $0 == .alertFirstButtonReturn { self?.start() } }
    }

    private func start() {
        guard !running, let panel else { return }
        task?.cancel()
        let jobs = profiles.map { LoginImport.Job(company: $0.company, profile: $0.folder, space: panel.tenants.identifier(for: $0.company).uuidString) }
        let key = key
        task = Task {
            defer { if !Task.isCancelled { task = nil } }
            // 读不了、没锁上都带不成，先看这两样再要密码，别让用户白输一次。
            guard let first = jobs.first, await allowed(first.profile.appendingPathComponent("Cookies")) else { return }
            running = true
            defer { running = false }
            self.panel?.tenants.askedChromeLogins = true
            say("正在准备…")
            guard await LoginImport.ready(first.space) else {
                fail("没带：Tower 存登录的锁还没上好，重启 Tower 再试")
                return
            }
            say("等你在弹出的框里输开机密码…")
            guard let password = await Task.detached(operation: { key() }).value else {
                fail("没带成：系统没给 Chrome 的钥匙，可能点了拒绝")
                return
            }
            let outcome = await LoginImport.run(jobs, password: password) { step in
                say(step.map { "正在带登录… \($0)/\(jobs.count) 家" } ?? "正在存好，先别退出 Tower…")
            }
            finish(outcome, of: jobs.count)
        }
    }

    private func finish(_ outcome: LoginImport.Outcome, of count: Int) {
        var done = "带好 \(count - outcome.failed.count) 家公司、\(outcome.sites - outcome.short.count) 个网站"
        guard outcome.failed.isEmpty else { fail("\(done)；没带成：\(outcome.failed.joined(separator: "、"))"); return }
        if !outcome.short.isEmpty { done += "，\(outcome.short.count) 个没带全" }
        say(done, button: "刷新网页", dismiss: "知道了") { [weak self] in
            self?.panel?.controls.notice.clear()
            self?.panel?.page.reload()
        }
        guard !outcome.short.isEmpty else { return }
        panel?.controls.notice.messageLabel.toolTip = "这几个没带全，打不开就重新登一次：\(outcome.short.joined(separator: "、"))"
    }

    private func say(_ text: String, button: String? = nil, dismiss: String? = nil, action: @escaping () -> Void = {}) {
        panel?.controls.notice.onLogin = action
        panel?.controls.notice.showPrompt(text, enabled: true, button: button, dismiss: dismiss)
    }

    private func fail(_ text: String) { panel?.controls.notice.showFailure(text, dismiss: "关闭") }
}
#endif
