import AppKit

/// 目录授权与同步生命周期；只保留 url/title 等浏览历史元数据。
@MainActor
final class ChromeHistory {
    private let bookmark: ScopedBookmarkFile
    private var entries: [ChromeHistoryEntry] = []
    let imported: ImportedChromeProfiles?
    private var importedSelection: String?
    private var didSelectImport = false
    private var importGeneration = 0
    private var prompted = false
    private var refreshing = false
    private var forcedRefreshPending = false
    private var forcedCompletions: [() -> Void] = []
    private var refreshGate = BrowserRefreshGate()
    private let now: () -> TimeInterval
    private let readHistory: (() throws -> [ChromeHistoryEntry])?
    private let saveAuthorization: ((URL) throws -> Void)?
    private(set) var status: String?
    var onChange: (() -> Void)?

    init(defaults: UserDefaults = .standard,
         importDirectory: URL? = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?.appendingPathComponent("TowerProfileHistory"),
         now: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
         readHistory: (() throws -> [ChromeHistoryEntry])? = nil,
         saveAuthorization: ((URL) throws -> Void)? = nil) {
        bookmark = ScopedBookmarkFile(key: "tower.browser.chrome-directory", defaults: defaults)
        imported = readHistory == nil ? importDirectory.flatMap { try? ImportedChromeProfiles(directory: $0) } : nil
        self.now = now
        self.readHistory = readHistory
        self.saveAuthorization = saveAuthorization
    }

    func selectProfile(_ name: String?) {
        guard let imported, !didSelectImport || importedSelection != name else { return }
        didSelectImport = true
        importedSelection = name
        importGeneration += 1
        let generation = importGeneration
        entries = []
        updateStatus(ChromeHistoryDiagnostics(stage: .reading))
        DispatchQueue.global(qos: .utility).async {
            let rows = try? imported.entries(for: name)
            DispatchQueue.main.async { [weak self] in
                guard let self, generation == self.importGeneration else { return }
                self.entries = rows ?? []
                self.updateStatus(ChromeHistoryDiagnostics(stage: rows == nil ? .database : .ready,
                    profileCount: name == nil ? 0 : 1, readCount: rows == nil || name == nil ? 0 : 1,
                    failureCount: rows == nil ? 1 : 0, entryCount: self.entries.count))
            }
        }
    }

    func refresh(force: Bool = false, completion: (() -> Void)? = nil) {
        if imported != nil { completion?(); return }
        if refreshing {
            if force {
                forcedRefreshPending = true
                if let completion { forcedCompletions.append(completion) }
            } else { completion?() }
            return
        }
        guard refreshGate.begin(at: now(), force: force) else { completion?(); return }
        guard readHistory != nil || bookmark.hasBookmark else {
            if !prompted { chooseDirectory(completion: completion) }
            else { completion?() }
            return
        }
        refreshing = true
        updateStatus(ChromeHistoryDiagnostics(stage: .reading))
        let bookmark = bookmark
        let reader = readHistory
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let result: Result<ChromeHistorySnapshot, Error> = Result {
                if let reader {
                    let entries = try reader()
                    return ChromeHistorySnapshot(entries: entries, diagnostics: ChromeHistoryDiagnostics(
                        stage: .ready, profileCount: 1, readCount: 1, entryCount: entries.count))
                }
                return try bookmark.withAccess { try ChromeHistoryReader.read(directory: $0) }
            }
            DispatchQueue.main.async {
                self?.finishRead(result, completion: completion)
            }
        }
    }

    private func finishRead(_ result: Result<ChromeHistorySnapshot, Error>, completion: (() -> Void)?) {
        switch result {
        case .success(let snapshot):
            entries = snapshot.entries
            updateStatus(snapshot.diagnostics)
        case .failure(let error):
            let diagnostic: ChromeHistoryDiagnostics
            if let error = error as? ChromeHistoryReadError { diagnostic = error.diagnostics }
            else if error is ScopedBookmarkFile.AccessError {
                diagnostic = ChromeHistoryDiagnostics(stage: .bookmark, failureCount: 1)
            } else { diagnostic = ChromeHistoryDiagnostics(stage: .bookmark, failureCount: 1) }
            updateStatus(diagnostic)
        }
        let force = forcedRefreshPending, waiting = forcedCompletions
        forcedRefreshPending = false
        forcedCompletions.removeAll()
        refreshing = false
        // 先开始至多一次合并后的强制读取，再调用可能重入的旧 completion。
        if force { refresh(force: true) { waiting.forEach { $0() } } }
        completion?()
    }

    func chooseDirectory(completion: (() -> Void)? = nil) {
        guard !refreshing else { return }
        prompted = true
        let panel = NSOpenPanel()
        panel.title = "授权读取 Chrome 浏览历史"
        panel.message = "请选择 Google/Chrome 文件夹，仅复制并读取各 Profile 的 History，不读取登录信息。"
        panel.prompt = "允许读取"
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.directoryURL = (FileManager.default.homeDirectory(forUser: NSUserName())
            ?? FileManager.default.homeDirectoryForCurrentUser)
            .appendingPathComponent("Library/Application Support/Google/Chrome", isDirectory: true)
        guard panel.runModal() == .OK, let url = panel.url else {
            updateStatus(ChromeHistoryDiagnostics(stage: .bookmark)); completion?(); return
        }
        authorizeDirectory(url, completion: completion)
    }

    /// NSOpenPanel 的确认入口与测试共用此方法；新授权始终绕过普通刷新预算。
    func authorizeDirectory(_ url: URL, completion: (() -> Void)? = nil) {
        do {
            if let saveAuthorization { try saveAuthorization(url) }
            else { try bookmark.save(url) }
            refresh(force: true, completion: completion)
        } catch {
            updateStatus(ChromeHistoryDiagnostics(stage: .bookmark, failureCount: 1))
            completion?()
        }
    }

    private func updateStatus(_ diagnostics: ChromeHistoryDiagnostics) {
        status = diagnostics.status
        onChange?()
    }

    func suggestions(for query: String, limit: Int = 12) -> [ChromeHistoryEntry] {
        ChromeHistoryReader.suggestions(in: entries, for: query, limit: limit)
    }
}
