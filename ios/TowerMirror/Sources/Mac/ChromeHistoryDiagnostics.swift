import Foundation

/// 只允许固定阶段与数量进入状态文案，不持有路径、历史内容或原始错误。
struct ChromeHistoryDiagnostics: Equatable, Sendable {
    enum Stage: String, Sendable {
        case idle, reading, bookmark, access, profiles, copy, database, ready

        var label: String {
            switch self {
            case .idle: return "尚未读取"
            case .reading: return "正在读取"
            case .bookmark: return "授权记录不可用"
            case .access: return "目录访问失败"
            case .profiles: return "未找到可读历史文件"
            case .copy: return "历史副本失败"
            case .database: return "数据库读取失败"
            case .ready: return "读取完成"
            }
        }
    }

    let stage: Stage
    let profileCount: Int
    let readCount: Int
    let failureCount: Int
    let entryCount: Int

    init(stage: Stage, profileCount: Int = 0, readCount: Int = 0, failureCount: Int = 0, entryCount: Int = 0) {
        self.stage = stage
        self.profileCount = max(0, profileCount)
        self.readCount = max(0, readCount)
        self.failureCount = max(0, failureCount)
        self.entryCount = max(0, entryCount)
    }

    var status: String {
        "Chrome 历史：\(stage.label)（配置 \(profileCount)，已读 \(readCount)，失败 \(failureCount)，条目 \(entryCount)）"
    }
}

struct ChromeHistorySnapshot: Sendable {
    let entries: [ChromeHistoryEntry]
    let diagnostics: ChromeHistoryDiagnostics
}

struct ChromeHistoryReadError: Error, LocalizedError, Sendable {
    let diagnostics: ChromeHistoryDiagnostics
    var errorDescription: String? { diagnostics.status }
}
