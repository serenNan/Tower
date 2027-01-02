import AppKit
import Foundation
import WebKit
import os

/// 微信拖入导入：把已授权目录里「本次真实 drop 捕获的那一个文件」流式送进既有
/// `POST /s/<pane>/upload`，再把服务端返回的 path 回给页面。
/// 不消费 `MacDropAccessContext` 的一次性令牌，任一失败都回原有系统文件框。
@MainActor
final class MacDropImportBridge: NSObject, WKScriptMessageHandler {
    nonisolated static let enabledKey = "tower.dropdir.import.enabled"
    nonisolated static let bookmarkKey = "tower.dropdir.import.bookmark"
    /// 传输 deadline 的真源在 `MacDropImportRequest`；捕获 TTL 只管「捕获→发起」。
    nonisolated static var transferLimit: TimeInterval { MacDropImportRequest.transferLimit }

    private let logger = Logger(subsystem: "com.serennan.towermirror", category: "DropImport")
    /// 只读取当前捕获上下文；不持有 recovery、不消费它的令牌。
    private let snapshot: () -> MacDropAccessContext.Snapshot
    private let session = MacDropImportSession()
    weak var webView: WKWebView?
    var servers: () -> [URL] = { [] }
    /// 一次只跑一个导入；与 recovery 的令牌互不影响。
    private var job: Job?

    init(snapshot: @escaping () -> MacDropAccessContext.Snapshot) {
        self.snapshot = snapshot
        super.init()
    }

    /// 这个 body 是不是导入的消息（不把别人的消息抢过来）。
    static func owns(_ body: Any) -> Bool {
        guard let body = body as? [String: Any], let op = body["op"] as? String else { return false }
        return op == MacDropImportRequest.operation || op == MacDropImportRequest.cancelOperation
    }

    /// 开关与 bookmark 的判定只留一份真源（`MacDropImportConsent`），避免两处条件漂移。
    var enabled: Bool { MacDropImportConsent.isEnabled }

    // MARK: - 消息

    /// 从 recovery 的 handler 转进来（同一 `towerFileAccess` 名，按 op 分流）。
    func handle(_ message: WKScriptMessage) {
        guard let view = webView, message.webView === view,
              trusted(message.frameInfo, in: view), let body = message.body as? [String: Any] else { return }
        process(body, view: view)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        handle(message)
    }

    private func process(_ body: [String: Any], view: WKWebView) {
        let rawID = MacDropAccessContext.validID(body["id"])
        if body["op"] as? String == MacDropImportRequest.cancelOperation {
            // 取消按 id 归属判定，不看当前 pane：切走会话后前端仍要能停掉已起的传输。
            if let id = MacDropImportRequest.parseCancel(body: body, current: view.url, trusted: true) {
                cancel(id: id)
            }
            return
        }
        guard enabled, let request = MacDropImportRequest.parse(
            body: body, current: view.url, trusted: true,
            now: ProcessInfo.processInfo.systemUptime, snapshot: snapshot()) else {
            // 可信主帧的 importDrop 解析不过也要立刻回 ok:false：pane 取页面、页面不在会话页时
            // 退回 body 自己的 pane（只影响回包，不放宽任何校验）。无合法 id 的消息直接忽略。
            let pane = view.url.flatMap(MacDropImportRequest.paneOf) ?? (body["pane"] as? String)
            reply(id: rawID, pane: pane, ok: false)
            return
        }
        start(request)
    }

    // MARK: - 导入

    private func start(_ request: MacDropImportRequest) {
        // 页面与源文件都用 parse 时冻结的那一份：异步调度后不再回头读上下文，
        // 否则拖入期间会话切走 / 又有新 drop 时会用到后来的状态。
        guard job == nil,
              let uploadURL = MacDropImportRequest.uploadURL(origin: request.document, pane: request.pane),
              let origin = MacDropImportRequest.originHeader(request.document),
              let filename = MacDropImportRequest.headerFilename(request.name) else {
            reply(id: request.id, pane: request.pane, ok: false)
            return
        }
        let task = Job(id: request.id, pane: request.pane, source: request.source)
        job = task
        // 留住 run 的 Task：取消要能真正打断它（并经由它取消 copy worker），
        // 不能只置一个标志等它自己跑完整个文件。
        task.runner = Task { await run(task, request: request, uploadURL: uploadURL,
                                       origin: origin, filename: filename) }
    }

    /// 复制 worker 的入口：`Task.detached` 才真正离开主 actor 的执行器；
    /// 调用方取消它（bridge 取消 / 超时 / 页面失效）会在每个分块边界生效。
    nonisolated private static func copyBody(_ source: MacDropImportBody.Source, from url: URL) async throws -> URL {
        // detached task 不继承取消，所以用 handler 把父任务的取消显式传下去；
        // 复制失败同样先 cancel，避免 worker 继续往后写。
        let work = Task.detached(priority: .utility) {
            try MacDropImportBody.copy(source, from: url)
        }
        return try await withTaskCancellationHandler {
            do {
                return try await work.value
            } catch {
                work.cancel()
                throw error
            }
        } onCancel: {
            work.cancel()
        }
    }

    private func run(_ task: Job, request: MacDropImportRequest, uploadURL: URL,
                     origin: String, filename: String) async {
        defer { finish(task) }
        let bookmark = ScopedBookmarkFile(key: Self.bookmarkKey)
        // 读取权限由 TowerMac.entitlements 的整盘只读例外提供；书签有就照常持有，
        // 范围判定只记日志、不再拒绝（微信文件常落在授权目录之外）。打不开仍走原回退。
        let lease = try? bookmark.openAccess()
        task.lease = lease
        let accepted = lease.map { MacDropImportScope.accepts(task.source, in: $0.url) } ?? false
        let depth = lease?.url.standardizedFileURL.pathComponents.count ?? 0
        let fileType = task.source.pathExtension.lowercased() == "pdf" ? "pdf" : "other"
        logger.notice("stage=scope accepts=\(accepted, privacy: .public) scope_depth=\(depth, privacy: .public) file_type=\(fileType, privacy: .public)")
        guard let opened = MacDropImportBody.open(task.source) else { return fail(task, "open") }
        defer { Darwin.close(opened.descriptor) }

        // 打开成功后先复制成私有临时 body：raw body 的字节数与长度都是确定的，
        // 也让 nsurlsessiond 不必直接去读授权目录里的文件。
        // 分块循环在 detached worker 里跑（不占主 actor / UI 线程），这里只 await 结果；
        // 父任务取消会传给它，scope 与 fd 一直持有到 worker 真正退出之后。
        let body: URL
        do {
            body = try await Self.copyBody(opened, from: task.source)
        } catch {
            return fail(task, "body")
        }
        // 先接管清理：即使紧接着被判取消也不会漏掉这份临时文件（remove 幂等）。
        defer { MacDropImportBody.remove(body) }
        task.body = body
        guard !task.cancelled, !Task.isCancelled else { return }

        var urlRequest = URLRequest(url: uploadURL)
        urlRequest.httpMethod = "POST"
        // 服务端 do_POST 要求同源 Origin（与浏览器一致，不由 URLSession 自动生成）。
        urlRequest.setValue(origin, forHTTPHeaderField: "Origin")
        urlRequest.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        urlRequest.setValue(request.token, forHTTPHeaderField: "X-Board-Token")
        urlRequest.setValue(filename, forHTTPHeaderField: "X-Filename")
        urlRequest.setValue(String(opened.size), forHTTPHeaderField: "Content-Length")

        let response: Data
        do {
            response = try await withTransferTimeout { [session] in
                try await session.upload(urlRequest, body: body) { [weak task] upload in
                    Task { @MainActor in task?.upload = upload }
                }
            }
        } catch {
            return fail(task, "upload")
        }
        guard !task.cancelled, !Task.isCancelled else { return }
        // 字节数由 copy 保证等于 fstat 大小；这里再核源文件在复制前后没被改写。
        guard let again = MacDropImportBody.open(task.source) else { return fail(task, "verify") }
        let same = again.size == opened.size && again.modified == opened.modified && again.inode == opened.inode
        Darwin.close(again.descriptor)
        guard same else { return fail(task, "verify") }
        guard let path = Self.path(from: response) else { return fail(task, "response") }
        logger.notice("stage=import result=ok bytes=\(opened.size, privacy: .public)")
        task.succeeded = true
        reply(id: task.id, pane: task.pane, ok: true, path: path, size: opened.size)
    }

    private func withTransferTimeout<T>(_ body: @escaping @Sendable () async throws -> T) async throws -> T {
        try await withThrowingTaskGroup(of: T.self) { group in
            group.addTask { try await body() }
            group.addTask {
                try await Task.sleep(nanoseconds: UInt64(Self.transferLimit * 1_000_000_000))
                throw MacDropImportSession.Failure.transport
            }
            defer { group.cancelAll() }
            guard let value = try await group.next() else { throw MacDropImportSession.Failure.transport }
            return value
        }
    }

    // MARK: - 响应

    private static func path(from data: Data) -> String? {
        guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let path = object["path"] as? String, path.hasPrefix("/") else { return nil }
        return path
    }

    // MARK: - 状态

    private func fail(_ task: Job, _ reason: String) {
        logger.notice("stage=import result=fail reason=\(reason, privacy: .public)")
        reply(id: task.id, pane: task.pane, ok: false)
    }

    /// 取消只提出请求：标 cancelled + 取消在跑的 HTTP 任务。真正的收口（释放 scope、删 body、
    /// 腾 job 槽）统一留在 `run` 的 `defer finish`，确保 copy worker 已退出、body 不再被写。
    private func cancel(id: String) {
        guard let task = job, task.id == id else { return }
        task.cancelled = true
        task.runner?.cancel()
        task.upload?.cancel()
        reply(id: id, pane: task.pane, ok: false)
    }

    /// 统一收尾：取消在跑的任务、删临时 body、释放 scope（幂等，只 stop 一次）、腾出 job 槽。
    private func finish(_ task: Job) {
        if job === task { job = nil }
        task.runner = nil
        task.upload?.cancel()
        task.upload = nil
        MacDropImportBody.remove(task.body)
        task.body = nil
        task.lease?.release()
        task.lease = nil
    }

    func invalidate() {
        guard let task = job else { return }
        task.cancelled = true
        task.runner?.cancel()
        task.upload?.cancel()
    }

    private func trusted(_ frame: WKFrameInfo, in view: WKWebView) -> Bool {
        CopyMessage.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                           current: view.url, servers: servers())
    }

    private func reply(id: String?, pane: String?, ok: Bool, path: String? = nil, size: Int64 = 0) {
        guard let id, let webView, let pane, !pane.isEmpty else { return }
        let script = ok ? MacDropImportRequest.resultScript(id: id, pane: pane, path: path ?? "", size: size)
                        : MacDropImportRequest.failureScript(id: id, pane: pane)
        guard let script else { return }
        webView.evaluateJavaScript(script, completionHandler: nil)
    }

    /// 单次导入的全部可变状态；`lease` 只在这里释放，临时 body 只在这里删。
    final class Job {
        let id: String
        let pane: String
        let source: URL
        var lease: ScopedBookmarkFile.Lease?
        var body: URL?
        var runner: Task<Void, Never>?
        var upload: URLSessionUploadTask?
        var cancelled = false
        var succeeded = false

        init(id: String, pane: String, source: URL) { self.id = id; self.pane = pane; self.source = source }
    }
}
