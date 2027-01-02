import Foundation

/// 上传会话：进程内一条 URLSession，禁跟随 3xx（避免把 token 带去别的 host），可取消。
/// 只负责「请求/响应」；读文件、copy body、scope 由 bridge 管。
///
/// 发送方式用 `uploadTask(with:fromFile:)`：body 是已校验大小的私有临时文件，
/// Foundation 按确定的 Content-Length 发 raw body，不靠猜测 declaredSent 判 payload 正确性。
final class MacDropImportSession: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    enum Failure: Error { case badStatus, redirected, transport, cancelled }

    private let lock = NSLock()
    private var session: URLSession?
    /// 显式强持有在跑的 collector，直到 `didCompleteWithError` 一定被调用；
    /// 不依赖 `task.delegate`（那是 unowned 语义，收不到就是 continuation 永挂）。
    private var collectors: [Int: Collector] = [:]

    func upload(_ request: URLRequest, body: URL,
                onTask: @escaping @Sendable (URLSessionUploadTask) -> Void) async throws -> Data {
        let task = current().uploadTask(with: request, fromFile: body)
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Data, Error>) in
                let collector = Collector(identifier: task.taskIdentifier, continuation: continuation) { [weak self] identifier in
                    self?.release(identifier)
                }
                lock.lock()
                collectors[task.taskIdentifier] = collector
                lock.unlock()
                task.delegate = collector
                onTask(task)
                task.resume()
            }
        } onCancel: {
            task.cancel()
        }
    }

    private func release(_ identifier: Int) {
        lock.lock()
        collectors[identifier] = nil
        lock.unlock()
    }

    func invalidate() {
        lock.lock()
        let session = self.session
        self.session = nil
        let collectors = Array(self.collectors.values)
        self.collectors = [:]
        lock.unlock()
        session?.invalidateAndCancel()
        collectors.forEach { $0.fail(Failure.cancelled) }
    }

    private func current() -> URLSession {
        lock.lock()
        defer { lock.unlock() }
        if let session { return session }
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        config.timeoutIntervalForRequest = 120
        config.timeoutIntervalForResource = MacDropImportRequest.transferLimit + 30
        let session = URLSession(configuration: config, delegate: self, delegateQueue: nil)
        self.session = session
        return session
    }

    // MARK: - 3xx 一律按失败处理

    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
        collector(for: task)?.fail(Failure.redirected)
    }

    private func collector(for task: URLSessionTask) -> Collector? {
        lock.lock()
        defer { lock.unlock() }
        return collectors[task.taskIdentifier]
    }

    /// 每个任务自己的委托；所有结局都走 `finish(_:)` 这一条终态路径（幂等）。
    final class Collector: NSObject, URLSessionTaskDelegate, URLSessionDataDelegate, @unchecked Sendable {
        private let lock = NSLock()
        private let identifier: Int
        private var continuation: CheckedContinuation<Data, Error>?
        private var data = Data()
        private let released: @Sendable (Int) -> Void

        init(identifier: Int, continuation: CheckedContinuation<Data, Error>,
             released: @escaping @Sendable (Int) -> Void) {
            self.identifier = identifier
            self.continuation = continuation
            self.released = released
        }

        func fail(_ error: Error) { finish(.failure(error)) }

        /// 唯一终态路径：拿掉 continuation 后再 resume；谁先到谁结算，之后全部是 no-op。
        private func finish(_ result: Result<Data, Error>) {
            lock.lock()
            let pending = continuation
            continuation = nil
            lock.unlock()
            guard let pending else { return }
            released(identifier)
            pending.resume(with: result)
        }

        func urlSession(_ session: URLSession, task: URLSessionTask,
                        didSendBodyData bytesSent: Int64, totalBytesSent: Int64,
                        totalBytesExpectedToSend: Int64) {}

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive chunk: Data) {
            lock.lock()
            // 响应体只有 {"path": ...}；上限 8 KiB，超了就不缓冲了。
            guard data.count + chunk.count <= 8 * 1024 else {
                lock.unlock()
                return fail(Failure.transport)
            }
            data.append(chunk)
            lock.unlock()
        }

        func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
            if let error {
                let cancelled = (error as NSError).domain == NSURLErrorDomain
                    && (error as NSError).code == NSURLErrorCancelled
                return finish(.failure(cancelled ? Failure.cancelled : Failure.transport))
            }
            let status = (task.response as? HTTPURLResponse)?.statusCode ?? 0
            guard (200..<300).contains(status) else {
                return finish(.failure(Failure.badStatus))
            }
            lock.lock()
            let body = data
            lock.unlock()
            guard !body.isEmpty else {
                return finish(.failure(Failure.transport))
            }
            finish(.success(body))
        }
    }
}
