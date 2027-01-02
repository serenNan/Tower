import SwiftUI
import WebKit

/// 本机附加功能的接口。公开代码只认这份，不知道里面有什么；没带附加源码时全是空动作。
/// 附加源码里写一个 `@objc(TowerExtras)` 的类并遵循它就会被用上，工程怎么带上见 README「附加功能」。
protocol AppExtras {
    init()
    /// App 启动完成前：注册后台任务等。
    @MainActor func launched()
    /// 后台上传下载的回调，是自己的就接手并返回 true。
    @MainActor func finishBackgroundSession(_ identifier: String, _ completion: @escaping () -> Void) -> Bool
    /// 点开通知要去的站内路径；不是自己的返回 nil。
    func notificationPath(_ info: [AnyHashable: Any]) -> String?
    @MainActor func enteredBackground()
    /// 包在主界面外面，挂自己的定时任务。
    @MainActor func wrap(_ root: AnyView, model: AppModel) -> AnyView
    @MainActor func page(_ event: PageEvent, on page: WebViewController)
    /// 设置页里自己的几组。
    @MainActor func settingsSections(model: AppModel) -> AnyView
    /// 地址列表或令牌改了：据此停用已经交出去的凭据。
    func serversChanged(_ servers: [URL])
    func tokenChanged()
}

enum PageEvent {
    case loaded, foreground
    /// 网页发来、通用代码不认识的消息。
    case message(String, WKFrameInfo)
}

extension AppExtras {
    func launched() {}
    func finishBackgroundSession(_ identifier: String, _ completion: @escaping () -> Void) -> Bool { false }
    func notificationPath(_ info: [AnyHashable: Any]) -> String? { nil }
    func enteredBackground() {}
    func wrap(_ root: AnyView, model: AppModel) -> AnyView { root }
    func page(_ event: PageEvent, on page: WebViewController) {}
    func settingsSections(model: AppModel) -> AnyView { AnyView(EmptyView()) }
    func serversChanged(_ servers: [URL]) {}
    func tokenChanged() {}
}

struct NoExtras: AppExtras {}

enum Extras {
    static let current: AppExtras = (NSClassFromString("TowerExtras") as? AppExtras.Type)?.init() ?? NoExtras()
}
