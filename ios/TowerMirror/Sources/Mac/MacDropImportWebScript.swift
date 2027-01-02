import Foundation

/// 可信主帧注入的能力标记：只有新 App 且导入开关打开才为 true。
/// 旧 App 没有这个标记，页面据此立即走原有文件选择回退，不会发它不认识的消息。
enum MacDropImportWebScript {
    static let marker = "towerDropImportSupported"

    static func script(enabled: Bool) -> String {
        // 只在可信主帧注入（调用方负责主帧判定），值只有 true/false，不带任何路径或凭证。
        "window.\(marker)=\(enabled ? "true" : "false");"
    }
}
