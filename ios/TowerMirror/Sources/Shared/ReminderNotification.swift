import Foundation

struct SessionNotification: Decodable {
    let pane: String
    let title: String
    let body: String

    static func path(_ pane: String) -> String? {
        let safe = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:_-")
        guard !pane.isEmpty, pane.count <= 128, pane.unicodeScalars.allSatisfy(safe.contains) else { return nil }
        return "/s/" + pane.replacingOccurrences(of: ":", with: "%3A")
    }

    init?(json: String) {
        guard let payload = try? JSONDecoder().decode(Self.self, from: Data(json.utf8)),
              Self.path(payload.pane) != nil, payload.title.count <= 256, payload.body.count <= 2000,
              !payload.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              !payload.body.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        self = payload
    }
}

/// 通知辅助进程输入。只允许跳到本机镜像的会话或待办页。
struct ReminderNotification {
    let id: String
    let text: String
    let path: String
    let name: String
    let at: TimeInterval
    let created: TimeInterval?

    static func clickPath(path: String, id: String, at: TimeInterval) -> String? {
        let safe = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
        guard !id.isEmpty, id.count <= 128, id.unicodeScalars.allSatisfy(safe.contains),
              at.isFinite, at > 0,
              DeepLink.allowed(path), !path.contains("?"), !path.contains("#"),
              path == "/todo" || path.hasPrefix("/s/") else { return nil }
        var link = URLComponents()
        link.path = path
        link.queryItems = [URLQueryItem(name: "reminder", value: id),
                          URLQueryItem(name: "reminder_at", value: String(at))]
        return link.string
    }

    init?(json: String) {
        guard let data = json.data(using: .utf8),
              let item = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let id = item["id"] as? String, !id.isEmpty, id.count <= 128,
              let text = item["text"] as? String, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              text.count <= 2000, let at = (item["at"] as? NSNumber)?.doubleValue,
              at.isFinite, at > 0 else { return nil }
        let pane = item["pane"] as? String ?? ""
        guard pane.count <= 128, pane.unicodeScalars.allSatisfy({
            CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:_-").contains($0)
        }) else { return nil }
        self.id = id
        self.text = text
        self.at = at
        path = pane.isEmpty ? "/todo" : "/s/" + pane
        name = item["name"] as? String ?? ""
        created = (item["created"] as? NSNumber)?.doubleValue
    }

    func subtitle(now: TimeInterval = Date().timeIntervalSince1970) -> String {
        let title = name.isEmpty ? "待办事项" : name
        guard let created, created.isFinite else { return title }
        let minutes = min(52_560_000, max(0, (now - created) / 60))
        let age = minutes < 1 ? "刚刚设的" : minutes < 60 ? "\(Int(minutes)) 分钟前设的"
            : minutes < 1440 ? "\(Int(minutes / 60)) 小时前设的" : "\(Int(minutes / 1440)) 天前设的"
        return "\(title) · \(age)"
    }
}
