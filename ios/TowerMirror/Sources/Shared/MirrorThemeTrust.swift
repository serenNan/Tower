import Foundation

/// 主题消息的信任判定：只认镜像页本身（同源服务器 + 主框架 + 镜像路径）。
/// 与 `CopyMessage.allows` 同口径，额外要求首段路径属于镜像页集合。
enum MirrorThemeTrust {
    /// 镜像页首段路径（对齐 tower_app/features/web/core/mirror_route_table.py）。
    static let segments: Set<String> = [
        "", "b", "task", "s", "palette", "t", "docs", "annot", "c", "issues", "quota",
        "todo", "reminders", "parking", "sessions", "pins", "open", "open-worktree",
        "company-notes", "bark-panes", "git", "perf.json", "mirror", "tenant-sites", "f", "v",
    ]

    static func allows(isMainFrame: Bool, source: URL?, current: URL?, servers: [URL]) -> Bool {
        guard CopyMessage.allows(isMainFrame: isMainFrame, source: source, current: current, servers: servers),
              let source, source.path.hasPrefix("/") || source.path.isEmpty else { return false }
        return segments.contains(firstSegment(source.path))
    }

    private static func firstSegment(_ path: String) -> String {
        path.split(separator: "/", maxSplits: 1, omittingEmptySubsequences: true).first.map(String.init) ?? ""
    }
}
