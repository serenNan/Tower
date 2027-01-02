import Foundation

/// 验证探针的纯逻辑：只处理元数据（URL 路径、时刻、布尔），不碰 AppKit、不读文件。
/// 存在的意义是把「只测哪一个文件、能授权到哪个目录、日志能写什么」变成可测的判定。
enum MacDropProbeStage: String {
    case beforePicker, afterPicker, bookmarkReplay
}

struct MacDropProbeTarget {
    /// 只留最近一次真实 drop 的第一个文件 URL；TTL 与既有 drop 上下文一致。
    static let lifetime: TimeInterval = 30
    static let maximumComponents = 128

    private(set) var url: URL?
    private(set) var capturedAt: TimeInterval = 0

    /// 由真实 drop 回调调用；菜单点击时不得调用，避免把旧粘贴板数据记成新捕获。
    mutating func capture(_ urls: [URL], now: TimeInterval) {
        // 首个非 file URL 不算数：在整份 drop 里找第一个真正可用的 file URL，且只留一个。
        url = urls.first { $0.isFileURL }
        capturedAt = url == nil ? 0 : now
    }

    mutating func clear() {
        url = nil
        capturedAt = 0
    }

    func valid(now: TimeInterval) -> URL? {
        guard let url, now >= capturedAt, now - capturedAt <= Self.lifetime else { return nil }
        return url
    }

    /// 所有路径判定共用同一套解析：先解符号链接再标准化，避免 `/var` 与 `/private/var`、
    /// 末段带 `/` 等写法让「同一个目录」被判成两个。
    static func canonicalDirectory(_ url: URL) -> [String] {
        url.resolvingSymlinksInPath().standardizedFileURL.pathComponents
    }

    // MARK: - 微信临时区域判定

    static let containerMarker = "com.tencent.xinWeChat"
    static let tempMarker = "RWTemp"

    /// 微信容器特征与临时目录特征必须同时出现；缺一即不接受。
    static func inWechatTempArea(_ url: URL) -> Bool {
        let parts = canonicalDirectory(url)
        guard parts.count <= maximumComponents else { return false }
        return parts.contains(containerMarker) && parts.contains { $0.hasPrefix(tempMarker) }
    }

    // MARK: - 候选授权目录

    /// 逐名黑名单：只要目标目录的最后一段是这些名字就拒绝（避免 ~/x/Documents 漏判）。
    static let rejectedNames: Set<String> = [
        "Users", "Documents", "Downloads", "Desktop", "Library",
        "Pictures", "Movies", "Music", "Public", "Applications"
    ]

    /// 微信容器根本身（含其 Data）也不接受：授权它等于授权整个账号存档。
    static func isContainerRoot(_ url: URL) -> Bool {
        let names = canonicalDirectory(url).filter { $0 != "/" }
        guard let index = names.lastIndex(of: containerMarker) else { return false }
        let tail = Array(names[(index + 1)...])
        return tail.isEmpty || tail == ["Data"]
    }

    static func rejected(_ url: URL) -> Bool {
        let path = canonicalDirectory(url)
        let home = canonicalDirectory(URL(fileURLWithPath: homeDirectory))
        guard path.count > 1, path != home else { return true }
        let parts = path.filter { $0 != "/" }
        guard !parts.isEmpty, parts.count <= maximumComponents else { return true }
        if let last = parts.last, rejectedNames.contains(last) { return true }
        return isContainerRoot(url)
    }

    /// 抽成属性便于测试注入；默认取当前用户家目录。
    nonisolated(unsafe) static var homeDirectory = NSHomeDirectory()

    /// 先确认微信临时区域；成立后 RWTemp 组件优先，无 RWTemp 才退到直接父目录。
    static func candidateDirectory(for url: URL) -> URL? {
        guard inWechatTempArea(url) else { return nil }
        let parts = canonicalDirectory(url)
        if let index = parts.lastIndex(where: { $0.hasPrefix(tempMarker) }) {
            let directory = URL(fileURLWithPath: NSString.path(withComponents: Array(parts.prefix(index + 1))))
            return rejected(directory) ? nil : directory
        }
        let directory = URL(fileURLWithPath: NSString.path(withComponents: parts)).deletingLastPathComponent()
        return rejected(directory) ? nil : directory
    }

    /// 面板选中的目录必须就是本次推导出的候选目录（解析符号链接后逐段比对），
    /// 不能因为「包含该文件」就接受更宽的祖先目录（HOME、整个微信容器等）。
    static func sameDirectory(_ lhs: URL, _ rhs: URL) -> Bool {
        canonicalDirectory(lhs) == canonicalDirectory(rhs)
    }

    /// 重测时确认新目标仍在已授权目录内：先仍是微信临时区域，再判同目录或子目录，越界一律拒绝。
    static func contained(_ url: URL, in directory: URL) -> Bool {
        guard inWechatTempArea(url) else { return false }
        let target = canonicalDirectory(url)
        let root = canonicalDirectory(directory)
        guard target.count > root.count, Array(target.prefix(root.count)) == root else { return false }
        return !rejected(url)
    }
}

/// 日志行只允许白名单字段；不做字符串拼接的自由发挥。
enum MacDropProbeLog {
    /// opened 只表示 open(2) 成功；regular 单独表示 fstat 判定为普通文件，两者不得互相代表。
    static func measure(stage: MacDropProbeStage, prefix: String, opened: Bool, regular: Bool,
                        errno: Int32, size: Int64) -> String {
        "stage=\(stage.rawValue) \(prefix)open=\(opened ? 0 : -1) regular=\(regular) errno=\(errno) size=\(size)"
    }

    static func scope(stage: MacDropProbeStage, started: Bool) -> String {
        "stage=\(stage.rawValue) scope_start=\(started)"
    }

    static func choice(_ value: String) -> String { "stage=choice choice=\(value)" }

    /// 白名单自检：不得含路径分隔符、家目录符号；任何字段都不得含点（文件名与扩展名都带点）。
    static func safe(_ line: String) -> Bool {
        guard !line.contains("/"), !line.contains("~") else { return false }
        return !line.split(separator: " ").contains { $0.contains(".") }
    }
}
