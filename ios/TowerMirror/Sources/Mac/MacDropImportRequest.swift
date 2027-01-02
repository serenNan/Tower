import Foundation

/// 微信拖入导入的纯逻辑：请求体白名单、与当前页面/pane 的绑定、上传 URL 派生、回包脚本。
/// 不碰 AppKit / WebKit / 文件系统，便于单测与审查。
struct MacDropImportRequest {
    static let operation = "importDrop"
    static let cancelOperation = "importCancel"
    /// 捕获后允许发起导入的时限；与传输超时无关，传输不会被重新判授权。
    static let captureLifetime: TimeInterval = 30
    /// 传输 deadline（秒）：与前端兜底 310 秒对齐。捕获 TTL 只约束「捕获→发起」。
    static let transferLimit: TimeInterval = 300
    static let maximumNameBytes = 1024
    /// CSRF token 是 sha256 hexdigest；只接受这个形状，不猜别的。
    static let tokenLength = 64

    static let keys: Set<String> = ["op", "id", "pane", "name", "index", "count", "tok"]
    static let cancelKeys: Set<String> = ["op", "id"]

    let id: String
    let pane: String
    let name: String
    let index: Int
    let count: Int
    let token: String
    /// 本次 parse 时冻结的页面地址与源文件（唯一事实来源，之后不再取）。
    let document: URL
    let source: URL

    /// 严格白名单解析：除绑定校验外不改任何外部状态。
    static func parse(body: [String: Any], current: URL?, trusted: Bool, now: TimeInterval,
                      snapshot: MacDropAccessContext.Snapshot) -> MacDropImportRequest? {
        guard trusted, Set(body.keys) == keys, body["op"] as? String == operation,
              let id = MacDropAccessContext.validID(body["id"]), let current,
              current == snapshot.document, now >= snapshot.capturedAt,
              now - snapshot.capturedAt <= captureLifetime,
              let pane = body["pane"] as? String, pane == paneOf(current),
              let name = body["name"] as? String, !name.isEmpty,
              name.utf8.count <= maximumNameBytes,
              let index = integer(body["index"]), let count = integer(body["count"]),
              count == snapshot.urls.count, index < count,
              snapshot.urls[index].lastPathComponent == name,
              let token = body["tok"] as? String, validToken(token) else { return nil }
        // 绑定一旦确定就冻结：源文件与 document 都从**这次 parse 的**那份 snapshot 拷出来，
        // 后续异步调度不再回头读上下文（否则拖入会话切走后会用到后来的 drop）。
        // `snapshot.document` 是 `URL?`，上面已判定它与非可选的 `current` 相等，用 `current` 冻结。
        return Self(id: id, pane: pane, name: name, index: index, count: count, token: token,
                    document: current, source: snapshot.urls[index])
    }

    /// 取消消息只带 op + id；作用域仍由当前页面限定。
    static func parseCancel(body: [String: Any], current: URL?, trusted: Bool) -> String? {
        guard trusted, Set(body.keys) == cancelKeys, body["op"] as? String == cancelOperation,
              let id = MacDropAccessContext.validID(body["id"]), current != nil else { return nil }
        return id
    }

    /// 会话页 URL 里的 pane 段（已 percent 解码）；不是会话页返回 nil。
    static func paneOf(_ url: URL) -> String? {
        let parts = url.pathComponents.filter { $0 != "/" }
        guard parts.count >= 2, parts[0] == "s", !parts[1].isEmpty else { return nil }
        return parts[1]
    }

    /// 上传 URL 与 `Origin` 共用同一份 URLComponents 派生：scheme/host/port 只从页面 URL 取，
    /// IPv6 的方括号由 URLComponents 补；补不上就整条拒绝，绝不用裸 host 拼串。
    static func uploadURL(origin: URL?, pane: String) -> URL? {
        guard var components = originComponents(origin), let host = components.host,
              let encoded = percentEncode(pane) else { return nil }
        components.percentEncodedPath = "/s/\(encoded)/upload"
        guard let url = components.url else { return nil }
        if host.contains(":") && !url.absoluteString.contains("[") { return nil }
        return url
    }

    /// 请求头 `Origin`：只由已校验的当前页面派生（scheme://host[:非默认 port]），
    /// 与服务端 `Origin` 白名单（`http://<host>:<port>`）逐字对齐，不拼伪值。
    static func originHeader(_ origin: URL?) -> String? {
        guard var components = originComponents(origin), let scheme = components.scheme,
              let host = components.host else { return nil }
        components.path = ""
        components.query = nil
        components.fragment = nil
        components.user = nil
        components.password = nil
        if components.port == (scheme == "https" ? 443 : 80) { components.port = nil }
        guard let text = components.string, !text.isEmpty else { return nil }
        let trimmed = text.hasSuffix("/") ? String(text.dropLast()) : text
        let prefix = "\(scheme)://"
        guard trimmed.hasPrefix(prefix) else { return nil }
        let authority = trimmed.dropFirst(prefix.count)
        guard !authority.isEmpty, !authority.contains("/"),
              !authority.contains("?"), !authority.contains("#") else { return nil }
        if host.contains(":") && !authority.hasPrefix("[") { return nil }
        return trimmed
    }

    /// 唯一派生入口：只接受 http(s) 且 host 非空，端口原样带上（默认端口的省略交给上层判断）。
    private static func originComponents(_ origin: URL?) -> URLComponents? {
        guard let origin, let scheme = origin.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              let host = origin.host, !host.isEmpty else { return nil }
        var components = URLComponents()
        components.scheme = scheme
        components.host = host
        components.port = origin.port
        return components
    }

    /// `X-Filename` 用同一套严格 percent 编码（服务端再走 `safe_name` 截断）。
    static func headerFilename(_ name: String) -> String? { percentEncode(name) }

    /// 成功回包：id/pane/ok/path/size；size 供页面卡片显示真实字节数（页面 File 是 0 字节）。
    static func resultScript(id: String, pane: String, path: String, size: Int64) -> String? {
        guard !pane.isEmpty else { return nil }
        return script(["id": id, "pane": pane, "ok": true, "path": path, "size": size])
    }

    /// 失败回包：只带 id/pane/ok=false，不带任何内部原因或 token。
    static func failureScript(id: String, pane: String) -> String? {
        guard !pane.isEmpty else { return nil }
        return script(["id": id, "pane": pane, "ok": false])
    }

    static func validToken(_ value: String) -> Bool {
        value.utf8.count == tokenLength && value.utf8.allSatisfy {
            (48...57).contains($0) || (97...102).contains($0) || (65...70).contains($0)
        }
    }

    static func integer(_ value: Any?) -> Int? {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
              number.doubleValue.isFinite, number.doubleValue >= 0,
              number.doubleValue <= 128, number.doubleValue.rounded() == number.doubleValue
        else { return nil }
        return number.intValue
    }

    // MARK: - 编码

    /// 只保留 RFC 3986 unreserved；其余一律 percent 编码，杜绝注入路径分隔符或查询串。
    private static let unreserved: CharacterSet = {
        var set = CharacterSet.alphanumerics
        set.insert(charactersIn: "-._~")
        return set
    }()

    static func percentEncode(_ value: String) -> String? {
        value.addingPercentEncoding(withAllowedCharacters: unreserved)
    }

    private static func script(_ payload: [String: Any]) -> String? {
        guard let data = try? JSONSerialization.data(withJSONObject: payload, options: []),
              let json = String(data: data, encoding: .utf8) else { return nil }
        return "typeof window.towerDropImportResult==='function' && window.towerDropImportResult(\(json))"
    }
}
