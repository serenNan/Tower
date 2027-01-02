import Foundation

/// 导入范围的纯逻辑判定：与探针共用形状，但不含微信临时区域前置条件。
/// 只处理路径元数据（不读文件、不枚举目录），所以可以脱离 AppKit 单测。
///
/// 与 `MacDropProbeTarget.contained` 的关系：那边收紧到微信区域，这里由用户选定的
/// 目录决定范围；两边互不改写，探针语义保持原样。
enum MacDropImportScope {
    /// 与探针一致的组件上限，避免异常长路径绕过边界判断。
    static let maximumComponents = 128

    /// 所有路径判定共用同一套解析：先解符号链接再标准化。
    static func components(_ url: URL) -> [String] {
        guard url.isFileURL else { return [] }
        return url.resolvingSymlinksInPath().standardizedFileURL.pathComponents
    }

    /// 目标是否落在授权目录内（严格更深 = 不能是目录本身，也不能是更浅的祖先）。
    /// 用组件数组比较而非字符串前缀，`DropOther` 不会被当成 `Drop` 的子路径。
    /// 两边都受组件上限约束；目标是不是普通文件不在这里判（由 Bridge/Body 的 fstat 负责）。
    static func contains(_ target: URL, in directory: URL) -> Bool {
        let goal = components(target)
        let root = components(directory)
        guard !goal.isEmpty, !root.isEmpty else { return false }
        guard goal.count <= maximumComponents, root.count <= maximumComponents else { return false }
        guard goal.count > root.count else { return false }
        return Array(goal.prefix(root.count)) == root
    }

    /// 导入前的完整判据：只按 canonical 组件范围判。
    /// 不复用探针的目录/名称黑名单（探针那套是它的策略，不属于导入范围）。
    static func accepts(_ target: URL, in directory: URL) -> Bool {
        contains(target, in: directory)
    }
}
