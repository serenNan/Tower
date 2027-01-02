import CoreImage
import CoreVideo
import Foundation
import ImageIO
import Security

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

/// 把手机画面一张张送到 Tower：同一时刻只送一张，太密的只留最新那张；画面没变只报个平安。服务端回「不用看了」就停。
/// App 里直接录和录屏扩展共用。扩展内存上限 50 MB，所以每张边压边放。
final class PhoneScreenUploader: @unchecked Sendable {
    private let lock = NSLock()
    private let origin: String, token: String
    private let run = UUID().uuidString
    private var lastSentAt = Date.distantPast
    private var inFlight = false, over = false, paused = false
    private var sent = 0
    private var csrf: String?
    private var waiting: CVPixelBuffer?         // 还没送的最新一张
    private var last: Data?, again = false      // 上一张没送到，或断过一阵服务端删了，要重发
    /// 服务端说停：附上原因。只叫一次。
    private let ended: @Sendable (String) -> Void

    private let ciContext = CIContext(options: [.cacheIntermediates: false])
    private let colorSpace = CGColorSpaceCreateDeviceRGB()
    private let noRedirect = NoRedirect()
    private let direct: URLSession

    /// 还没连过 Tower 就返回 nil。
    init?(server: URL?, config cfg: URLSessionConfiguration = .ephemeral, ended: @escaping @Sendable (String) -> Void) {
        guard let server, let origin = PhoneScreenBroadcastShared.originString(for: server) else { return nil }
        self.origin = origin
        self.token = Self.tunnelToken(for: server, origin: origin)
        self.ended = ended
        cfg.connectionProxyDictionary = [:]
        cfg.timeoutIntervalForRequest = 8
        self.direct = URLSession(configuration: cfg)
        PhoneScreenBroadcastShared.updateStatus(active: true, framesSent: 0, error: nil)
        // 画面停住时系统不一定再来叫，自己按时看一眼
        Task.detached(priority: .utility) { [weak self] in
            while self?.tick() == true { try? await Task.sleep(nanoseconds: 500_000_000) }
        }
    }

    private func locked<T>(_ body: () -> T) -> T {
        lock.lock()
        defer { lock.unlock() }
        return body()
    }

    var count: Int { locked { sent } }

    /// 来了一帧。先留着（只留最新一张），轮到了就送；画面停住以后也还会送出去。暂停期间不自动恢复。
    func offer(_ pixels: CVPixelBuffer) {
        locked { if !over { waiting = pixels } }
        pump()
    }

    /// 系统暂停出画面：连平安也不报，服务端过一会儿就当断了，免得拿旧画面答。不清待送画面，恢复后先送最新一张。
    func pause(_ on: Bool) {
        let resumed = locked { () -> Bool in
            guard !over, paused != on else { return false }
            paused = on
            PhoneScreenBroadcastShared.updateStatus(active: !on, framesSent: sent, error: nil)
            return !on
        }
        if resumed { pump() }
    }

    /// 返回还用不用接着看。
    private func tick() -> Bool {
        pump()
        return locked { !over }
    }

    /// 该送就送一次：有新画面送新的，上一张没送到或服务端要就重送，都没有就隔一会儿报个平安。
    private func pump() {
        let now = Date()
        enum Load { case fresh(CVPixelBuffer), old(Data), still }
        let load = locked { () -> Load? in
            let changed = waiting != nil || (again && last != nil)
            guard !over, !paused, PhoneScreenBroadcastShared.due(changed: changed, sent: sent, busy: inFlight, since: now.timeIntervalSince(lastSentAt)) else { return nil }
            (inFlight, lastSentAt) = (true, now)
            if let pixels = waiting {
                waiting = nil
                return .fresh(pixels)
            }
            return changed ? last.map(Load.old) : .still
        }
        guard let load else { return }
        var payload: [String: Any] = ["device": "iPhone", "run": run]
        var freshPixels: CVPixelBuffer?
        switch load {
        case .old(let body): return send(body, still: false)
        case .still: payload["same"] = true
        case .fresh(let pixels):
            freshPixels = pixels
            guard let frame = autoreleasepool(invoking: { compress(pixels) }) else { return locked { inFlight = false } }
            payload["width"] = frame.width
            payload["height"] = frame.height
            payload["jpeg_base64"] = frame.data.base64EncodedString()
        }
        guard let body = try? JSONSerialization.data(withJSONObject: payload) else { return locked { inFlight = false } }
        let go = locked { () -> Bool in
            if over {                                // 压图的工夫里叫停了
                inFlight = false
                return false
            }
            if paused {                              // 压图的工夫里暂停了：留着恢复后再送，不覆盖更新的
                if let freshPixels, waiting == nil { waiting = freshPixels }
                inFlight = false
                return false
            }
            if payload["same"] == nil { last = body }
            return true
        }
        guard go else { return }
        send(body, still: payload["same"] != nil)
    }

    private func send(_ body: Data, still: Bool) {
        Task {
            await upload(body, still: still)
            locked { inFlight = false }
        }
    }

    /// 立刻不再送。停录要等一会儿，先把这道门关上。
    func halt() {
        locked {
            (over, waiting, last) = (true, nil, nil)
            PhoneScreenBroadcastShared.updateStatus(active: false, framesSent: sent, error: nil)
        }
    }

    /// 不录了：告诉服务端把最后一张删掉。
    func stop() async {
        halt()
        guard let body = try? JSONSerialization.data(withJSONObject: ["run": run]) else { return }
        _ = await post(PhoneScreenBroadcastShared.stopPath, body, timeout: 3)
    }

    private func compress(_ pixels: CVPixelBuffer) -> (data: Data, width: Int, height: Int)? {
        let scaled = PhoneScreenBroadcastShared.scaledSize(width: CGFloat(CVPixelBufferGetWidth(pixels)), height: CGFloat(CVPixelBufferGetHeight(pixels)))
        guard scaled.width > 0, scaled.height > 0 else { return nil }
        var image = CIImage(cvPixelBuffer: pixels)
        if scaled.scale < 1 { image = image.transformed(by: CGAffineTransform(scaleX: scaled.scale, y: scaled.scale)) }
        let quality = CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String)
        guard let jpeg = ciContext.jpegRepresentation(of: image, colorSpace: colorSpace, options: [quality: PhoneScreenBroadcastShared.jpegQuality]) else { return nil }
        return (jpeg, scaled.width, scaled.height)
    }

    private func upload(_ body: Data, still: Bool) async {
        let (code, reply) = await post(PhoneScreenBroadcastShared.framePath, body, timeout: 8)
        let fine = (200..<300).contains(code)
        let told = locked { () -> Bool in
            guard !over else { return false }
            if !still { again = !fine }
            if fine {
                if !still { sent += 1 }
                if reply?["again"] as? Bool == true { again = true }
                over = reply?["keep"] as? Bool == false
            }
            PhoneScreenBroadcastShared.updateStatus(active: !over && !paused, framesSent: sent, error: fine ? nil : code == 0 ? "连不上 Tower" : "HTTP \(code)")
            return over
        }
        if told { ended(reply?["why"] as? String ?? "看屏已停止") }
    }

    /// 返回状态码（0 是没连上）和回的内容。凭据过期就换一次再试。
    private func post(_ path: String, _ body: Data, timeout: TimeInterval) async -> (Int, [String: Any]?) {
        for attempt in 0..<2 {
            var pass = locked { csrf }
            if pass == nil {
                pass = await fetchCSRF()
                locked { csrf = pass }
            }
            guard let pass, let url = URL(string: origin + path) else { return (0, nil) }
            var request = authorized(url, timeout: timeout)
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.setValue(origin, forHTTPHeaderField: "Origin")
            request.setValue(pass, forHTTPHeaderField: "X-Board-Token")
            request.httpBody = body
            guard let (data, response) = try? await session(for: url).data(for: request, delegate: noRedirect) else { return (0, nil) }
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            if code == 403, attempt == 0 {
                locked { csrf = nil }
                continue
            }
            return (code, (try? JSONSerialization.jsonObject(with: data)) as? [String: Any])
        }
        return (0, nil)
    }

    private func authorized(_ url: URL, timeout: TimeInterval) -> URLRequest {
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: timeout)
        if !token.isEmpty, url.scheme?.lowercased() == "https" { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        return request
    }

    private func session(for url: URL) -> URLSession { url.scheme?.lowercased() == "https" ? .shared : direct }

    private func fetchCSRF() async -> String? {
        guard let url = URL(string: origin + PhoneScreenBroadcastShared.csrfPath),
              let (data, response) = try? await session(for: url).data(for: authorized(url, timeout: 8), delegate: noRedirect),
              let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode),
              let html = String(data: data, encoding: .utf8) else { return nil }
        return PhoneScreenBroadcastShared.extractCSRF(html)
    }

    private static func tunnelToken(for server: URL, origin: String) -> String {
        guard server.scheme?.lowercased() == "https" else { return "" }
        let query: [CFString: Any] = [
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: "com.serennan.towermirror.widget-token",
            kSecAttrAccount: "tunnel-token",
            kSecAttrAccessGroup: PhoneScreenBroadcastShared.appGroup,
            kSecReturnData: true,
            kSecMatchLimit: kSecMatchLimitOne,
        ]
        var out: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &out) == errSecSuccess, let data = out as? Data,
              let saved = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let owner = (saved["server"] as? String).flatMap(URL.init(string:)),
              PhoneScreenBroadcastShared.originString(for: owner) == origin else { return "" }
        return saved["token"] as? String ?? ""
    }
}
