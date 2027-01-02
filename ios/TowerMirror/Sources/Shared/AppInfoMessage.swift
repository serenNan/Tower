import Foundation

/// App 信息桥的纯校验：只认镜像主页面，只放行 `query`（网页设置「App」分类只读拉取）。
/// 回填走 `window.tnApp({state:{server,state,version,cache},supported:true})`，不带令牌等敏感值。
enum AppInfoMessage {
    enum Op: String {
        case query
    }

    static func parse(_ body: [String: Any]) -> Op? {
        guard body["type"] as? String == "appInfo",
              let raw = body["op"] as? String else { return nil }
        return Op(rawValue: raw)
    }

    static func allows(isMainFrame: Bool, source: URL?, current: URL?, servers: [URL]) -> Bool {
        CopyMessage.allows(isMainFrame: isMainFrame, source: source, current: current, servers: servers)
    }
}
