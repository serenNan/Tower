import Foundation

/// 顶部菜单栏图标桥的纯校验：只认镜像主页面，只放行固定 op（网页设置「App」分类 -> 原生 Settings.menuBarEnabled）。
enum MenuBarMessage {
    enum Op: String {
        case show, hide, toggle, query
    }

    static func parse(_ body: [String: Any]) -> Op? {
        guard body["type"] as? String == "menuBar",
              let raw = body["op"] as? String else { return nil }
        return Op(rawValue: raw)
    }

    static func allows(isMainFrame: Bool, source: URL?, current: URL?, servers: [URL]) -> Bool {
        CopyMessage.allows(isMainFrame: isMainFrame, source: source, current: current, servers: servers)
    }
}
