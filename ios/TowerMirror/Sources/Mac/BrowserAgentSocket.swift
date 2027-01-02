#if TOWER_CHROMIUM
import CryptoKit
import Darwin
import Foundation

struct BrowserAgentRequest: Decodable {
    let pane: String
    let sid: String
    let action: String
    let ref: String
    let text: String
    let nextRef: String?
    let url: String?
    let x: Double?
    let y: Double?
    let files: [String]?

    private enum CodingKeys: String, CodingKey {
        case pane, sid, action, ref, text, url, x, y, files
        case nextRef = "next_ref"
    }
}

final class BrowserAgentSocket {
    typealias Reply = ([String: Any]) -> Void
    typealias Handler = @MainActor (BrowserAgentRequest, @escaping Reply) -> Void
    private let source: DispatchSourceRead
    private let path: String
    private static let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".tower-browser")
    /// 上次异常退出留下的通信口没人收，启动后清一次。
    private static let swept: Void = {
        for name in (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? [] {
            let parts = name.split(separator: ".")
            guard parts.count == 3, let owner = pid_t(parts[1]), kill(owner, 0) != 0, errno == ESRCH else { continue }
            unlink(folder.appendingPathComponent(name).path)
        }
    }()

    /// 只有知道窗口和会话号的才找得到这个会话的通信口。
    static func key(_ pane: String, _ sid: String) -> String {
        SHA256.hash(data: Data("\(pane)\0\(sid)".utf8)).prefix(12).map { String(format: "%02x", $0) }.joined()
    }

    init(_ name: String, handler: @escaping Handler) throws {
        let folder = Self.folder
        if mkdir(folder.path, 0o700) != 0 && errno != EEXIST { throw POSIXError(.EACCES) }
        var info = stat()
        guard lstat(folder.path, &info) == 0, info.st_uid == getuid(), info.st_mode & S_IFMT == S_IFDIR,
              info.st_mode & 0o077 == 0 else { throw POSIXError(.EACCES) }
        _ = Self.swept
        path = folder.appendingPathComponent("\(name).\(getpid()).\(UUID().uuidString.prefix(10))").path
        let listener = try Self.listenAt(path)
        let queue = DispatchQueue(label: "tower.browser.accept")
        source = DispatchSource.makeReadSource(fileDescriptor: listener, queue: queue)
        source.setCancelHandler { close(listener) }
        source.setEventHandler {
            let client = accept(listener, nil, nil)
            guard client >= 0 else { return }
            Self.receive(client, handler: handler)
        }
        source.resume()
    }

    deinit {
        source.cancel()
        unlink(path)
    }

    private static func listenAt(_ path: String) throws -> Int32 {
        var address = sockaddr_un()
        address.sun_family = sa_family_t(AF_UNIX)
        address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
        guard path.utf8CString.count <= MemoryLayout.size(ofValue: address.sun_path) else { throw POSIXError(.ENAMETOOLONG) }
        withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: path.utf8CString.map { UInt8(bitPattern: $0) }) }
        let listener = socket(AF_UNIX, SOCK_STREAM, 0)
        guard listener >= 0 else { throw POSIXError(.EMFILE) }
        let bound = withUnsafePointer(to: &address) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(listener, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard bound == 0, listen(listener, 4) == 0, fcntl(listener, F_SETFL, O_NONBLOCK) == 0 else {
            close(listener)
            if bound == 0 { unlink(path) }
            throw POSIXError(.EADDRINUSE)
        }
        return listener
    }

    private static func receive(_ client: Int32, handler: @escaping Handler) {
        let file = FileHandle(fileDescriptor: client, closeOnDealloc: true)
        var uid: uid_t = 0
        var gid: gid_t = 0
        guard getpeereid(client, &uid, &gid) == 0, uid == getuid() else { return }
        var flag: Int32 = 1
        var timeout = timeval(tv_sec: 1, tv_usec: 0)
        setsockopt(client, SOL_SOCKET, SO_NOSIGPIPE, &flag, socklen_t(MemoryLayout.size(ofValue: flag)))
        setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, socklen_t(MemoryLayout.size(ofValue: timeout)))
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        let deadline = ProcessInfo.processInfo.systemUptime + 1
        while data.count < 16384, ProcessInfo.processInfo.systemUptime < deadline {
            var descriptor = pollfd(fd: client, events: Int16(POLLIN), revents: 0)
            guard poll(&descriptor, 1, 1000) > 0 else { return }
            let count = recv(client, &buffer, buffer.count, 0)
            guard count > 0 else { return }
            data.append(contentsOf: buffer.prefix(count))
            if data.last == 10 { break }
        }
        guard data.last == 10, data.count <= 16384,
              let request = try? JSONDecoder().decode(BrowserAgentRequest.self, from: data) else { return }
        DispatchQueue.main.async {
            guard ProcessInfo.processInfo.systemUptime < deadline + 1 else { return }
            handler(request) { result in
                DispatchQueue.global().async {
                    do {
                        var body = try JSONSerialization.data(withJSONObject: result)
                        // 与 agent.py 的 LIMIT 一致，多出的 1 字节是换行。
                        if body.count > 262143 {
                            let done = request.action == "fill_click" ? "已填写并点击，但" : ""
                            let message = done + "页面内容太多，用 snapshot 的 text 筛选"
                            body = try JSONSerialization.data(withJSONObject: ["ok":false, "error":message])
                        }
                        body.append(10)
                        try file.write(contentsOf: body)
                    } catch { NSLog("BrowserAgent: reply failed (%ld)", (error as NSError).code) }
                }
            }
        }
    }
}
#endif
