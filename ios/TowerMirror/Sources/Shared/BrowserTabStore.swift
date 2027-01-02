import Foundation
#if os(macOS)
import AppKit
#endif

/// 读写由内部锁/串行队列保护；门面释放前排空后台保存，不延长窗口生命周期。
final class BrowserTabStore: @unchecked Sendable {
    private let persistence: BrowserTabPersistence
    #if os(macOS)
    private var terminationObserver: NSObjectProtocol?
    #endif

    init(defaults: UserDefaults = .standard) {
        persistence = BrowserTabPersistence(defaults: defaults)
        #if os(macOS)
        terminationObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.willTerminateNotification, object: nil, queue: nil
        ) { [weak self] _ in self?.flush() }
        #endif
    }

    deinit {
        #if os(macOS)
        if let terminationObserver { NotificationCenter.default.removeObserver(terminationObserver) }
        #endif
        persistence.flush()
    }

    func group(for company: String?, pane: String? = nil) -> BrowserTabGroup {
        persistence.group(for: key(for: company, pane: pane)) ?? BrowserTabGroup()
    }
    func hasGroup(for company: String?, pane: String? = nil) -> Bool {
        persistence.group(for: key(for: company, pane: pane)) != nil
    }
    func save(_ group: BrowserTabGroup, for company: String?, pane: String? = nil) {
        persistence.save(group, for: key(for: company, pane: pane))
    }
    func flush() { persistence.flush() }

    /// 有保存分组的会话（会话分组已不再沿用按公司存的旧数据）。
    func panes() -> [String] {
        let prefix = Self.panePrefix
        let found = persistence.keys(prefix: prefix).compactMap { $0.dropFirst(prefix.count).split(separator: "/", maxSplits: 1).first }
        return Array(Set(found.map(String.init)))
    }

    /// 这个会话留着打开过的网页没有；空白标签不算。
    func keepsPages(_ pane: String) -> Bool {
        persistence.keys(prefix: Self.panePrefix + pane + "/").contains { key in
            persistence.group(for: key)?.tabs.contains { $0.url != nil } == true
        }
    }

    func removePane(_ pane: String) { persistence.remove(prefix: Self.panePrefix + pane + "/") }

    private static let panePrefix = "tower.browser.tabs.pane/"

    private func key(for company: String?, pane: String? = nil) -> String {
        if let pane { return Self.panePrefix + pane + "/" + (company ?? "") }
        return company.map { "tower.browser.tabs.company." + $0 } ?? "tower.browser.tabs.default"
    }
}

private final class BrowserTabPersistence: @unchecked Sendable {
    private struct Pending {
        let group: BrowserTabGroup
        let ticket: BrowserSaveDebounce.Ticket
        let work: DispatchWorkItem
    }
    // cache/known/pending/debounce 由 lock 保护；磁盘缓存仅在 worker 中访问。
    private let defaults: UserDefaults
    private let worker = DispatchQueue(label: "tower.browser.tab-persistence", qos: .utility)
    private let reader = DispatchQueue(label: "tower.browser.tab-reader", qos: .userInitiated, attributes: .concurrent)
    private let workerKey = DispatchSpecificKey<Bool>()
    private let readerKey = DispatchSpecificKey<Bool>()
    private let lock = NSLock()
    private var cache: [String: BrowserTabGroup] = [:]
    private var known = Set<String>()
    private var pending: [String: Pending] = [:]
    private var debounce = BrowserSaveDebounce()
    private var persisted: [String: BrowserTabGroup] = [:]
    private var diskKnown = Set<String>()

    init(defaults: UserDefaults) {
        self.defaults = defaults
        worker.setSpecific(key: workerKey, value: true)
        reader.setSpecific(key: readerKey, value: true)
    }

    func group(for key: String) -> BrowserTabGroup? {
        lock.lock()
        if known.contains(key) { let value = cache[key]; lock.unlock(); return value }
        lock.unlock()
        return onQueue(reader, key: readerKey) { [self] in
            lock.lock()
            if known.contains(key) { let value = cache[key]; lock.unlock(); return value }
            lock.unlock()
            // 冷读不能等待其他 context 的后台写入，也不接触 writer 专有的磁盘缓存。
            let value = defaults.data(forKey: key).flatMap { try? JSONDecoder().decode(BrowserTabGroup.self, from: $0) }
            lock.lock()
            defer { lock.unlock() }
            // 解码期间可能已有 save；内存中的新版本优先。
            if !known.contains(key) { cache[key] = value; known.insert(key) }
            return cache[key]
        }
    }

    func save(_ group: BrowserTabGroup, for key: String) {
        lock.lock()
        guard cache[key] != group else { lock.unlock(); return }
        cache[key] = group
        known.insert(key)
        pending[key]?.work.cancel()
        let ticket = debounce.schedule(for: key, now: ProcessInfo.processInfo.systemUptime)
        let work = DispatchWorkItem { [weak self] in self?.persist(key, ticket: ticket) }
        pending[key] = Pending(group: group, ticket: ticket, work: work)
        lock.unlock()
        let delay = max(0, ticket.deadline - ProcessInfo.processInfo.systemUptime)
        worker.asyncAfter(deadline: .now() + delay, execute: work)
    }

    func keys(prefix: String) -> [String] {
        onQueue(worker, key: workerKey) { [self] in
            lock.lock()
            let memory = cache.keys.filter { $0.hasPrefix(prefix) }
            lock.unlock()
            return Array(Set(memory + defaults.dictionaryRepresentation().keys.filter { $0.hasPrefix(prefix) }))
        }
    }

    func remove(prefix: String) {
        onQueue(worker, key: workerKey) { [self] in
            lock.lock()
            for (key, item) in pending where key.hasPrefix(prefix) { item.work.cancel() }
            pending = pending.filter { !$0.key.hasPrefix(prefix) }
            cache = cache.filter { !$0.key.hasPrefix(prefix) }
            known = known.filter { !$0.hasPrefix(prefix) }
            lock.unlock()
            for key in defaults.dictionaryRepresentation().keys where key.hasPrefix(prefix) { defaults.removeObject(forKey: key) }
            persisted = persisted.filter { !$0.key.hasPrefix(prefix) }
            diskKnown = diskKnown.filter { !$0.hasPrefix(prefix) }
        }
    }

    func flush() {
        onQueue(worker, key: workerKey) { [self] in
            while true {
                lock.lock()
                let key = pending.keys.first
                lock.unlock()
                guard let key else { return }
                persist(key)
            }
        }
    }

    private func persist(_ key: String, ticket: BrowserSaveDebounce.Ticket? = nil) {
        lock.lock()
        guard let value = pending[key], ticket == nil || debounce.isCurrent(ticket!, for: key) else {
            lock.unlock(); return
        }
        pending.removeValue(forKey: key)
        value.work.cancel()
        lock.unlock()
        let normalized = BrowserTabGroup(tabs: value.group.tabs, selectedID: value.group.selectedID)
        guard readPersisted(key) != normalized, let data = try? JSONEncoder().encode(normalized) else { return }
        // 先更新磁盘缓存；通知若重入 save/flush，外层返回时不能覆盖内层的新版本。
        persisted[key] = normalized
        diskKnown.insert(key)
        defaults.set(data, forKey: key)
    }

    private func readPersisted(_ key: String) -> BrowserTabGroup? {
        if diskKnown.contains(key) { return persisted[key] }
        let value = defaults.data(forKey: key).flatMap { try? JSONDecoder().decode(BrowserTabGroup.self, from: $0) }
        persisted[key] = value
        diskKnown.insert(key)
        return value
    }

    private func onQueue<Value>(_ queue: DispatchQueue, key: DispatchSpecificKey<Bool>,
                                _ operation: @escaping @Sendable () -> Value) -> Value {
        if DispatchQueue.getSpecific(key: key) == true { return operation() }
        let result = BrowserPersistenceResult<Value>()
        let finished = DispatchSemaphore(value: 0)
        // sync 可能在调用线程内联执行；async 确保 JSON/偏好操作真正离开主线程。
        queue.async { result.value = operation(); finished.signal() }
        finished.wait()
        return result.value!
    }
}

/// 写入/读取由上面的完成信号建立顺序，不允许并发访问 value。
private final class BrowserPersistenceResult<Value>: @unchecked Sendable { var value: Value? }
