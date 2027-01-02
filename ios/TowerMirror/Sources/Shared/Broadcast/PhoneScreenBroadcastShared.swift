import CoreGraphics
import Foundation

enum PhoneScreenBroadcastShared {
    static let appGroup = "group.com.serennan.towermirror"
    static let extensionBundleID = "com.serennan.towermirror.broadcast"
    static let framePath = "/steward/phone/screen/frame"
    static let stopPath = "/steward/phone/screen/stop"
    static let csrfPath = "/steward/life"

    static let serverKey = "broadcast.server"
    static let activeKey = "broadcast.active"
    static let framesSentKey = "broadcast.framesSent"
    static let lastErrorKey = "broadcast.lastError"
    static let updatedAtKey = "broadcast.updatedAt"

    static let throttleInterval: TimeInterval = 1.5
    /// 画面没变时隔这么久报一次平安，服务端凭它知道还在看。
    static let stillInterval: TimeInterval = 5
    static let maxWidth: CGFloat = 720
    static let jpegQuality: CGFloat = 0.65

    static var defaults: UserDefaults? { UserDefaults(suiteName: appGroup) }

    static func saveServer(_ url: URL?) {
        defaults?.set(url?.absoluteString, forKey: serverKey)
    }

    static func loadServer(from defs: UserDefaults? = defaults) -> URL? {
        if let raw = defs?.string(forKey: serverKey), let url = URL(string: raw) {
            return url
        }
        return defs?.url(forKey: "widget.server")
    }

    /// 这一帧送不送：上一张还在路上、离上次太近、一张都没送过却说没变，都不送。
    static func due(changed: Bool, sent: Int, busy: Bool, since gap: TimeInterval) -> Bool {
        !busy && gap >= (changed ? throttleInterval : stillInterval) && (changed || sent > 0)
    }

    static func originString(for url: URL) -> String? {
        guard let scheme = url.scheme?.lowercased(), let host = url.host?.lowercased(),
              scheme == "http" || scheme == "https" else { return nil }
        if let port = url.port {
            let isDefault = (scheme == "http" && port == 80) || (scheme == "https" && port == 443)
            return isDefault ? "\(scheme)://\(host)" : "\(scheme)://\(host):\(port)"
        }
        return "\(scheme)://\(host)"
    }

    static func scaledSize(width: CGFloat, height: CGFloat, maxWidth: CGFloat = maxWidth) -> (width: Int, height: Int, scale: CGFloat) {
        guard width > 0, height > 0 else { return (0, 0, 1) }
        if width <= maxWidth {
            return (Int(width.rounded()), Int(height.rounded()), 1)
        }
        let scale = maxWidth / width
        return (Int((width * scale).rounded()), Int((height * scale).rounded()), scale)
    }

    static func extractCSRF(_ html: String) -> String? {
        let pattern = #"data-csrf\s*=\s*["']([A-Za-z0-9_\-+/=.]{4,256})["']"#
        guard let regex = try? NSRegularExpression(pattern: pattern),
              let match = regex.firstMatch(in: html, range: NSRange(html.startIndex..., in: html)),
              let range = Range(match.range(at: 1), in: html) else { return nil }
        let tok = String(html[range]).trimmingCharacters(in: .whitespacesAndNewlines)
        return tok.isEmpty ? nil : tok
    }

    static func updateStatus(active: Bool, framesSent: Int, error: String? = nil, defs: UserDefaults? = defaults) {
        defs?.set(active, forKey: activeKey)
        defs?.set(framesSent, forKey: framesSentKey)
        defs?.set(error ?? "", forKey: lastErrorKey)
        defs?.set(Date().timeIntervalSince1970, forKey: updatedAtKey)
    }

    static func statusSummary(defs: UserDefaults? = defaults) -> String {
        let active = defs?.bool(forKey: activeKey) ?? false
        let count = defs?.integer(forKey: framesSentKey) ?? 0
        let err = defs?.string(forKey: lastErrorKey) ?? ""
        if active {
            if !err.isEmpty { return "广播中（异常：\(err)）" }
            return count > 0 ? "正在广播 · 已传 \(count) 帧" : "正在广播…"
        }
        if !err.isEmpty { return "上次异常：\(err)" }
        return "未开启"
    }
}
