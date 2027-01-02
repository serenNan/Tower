import AppKit
import Foundation
import os

/// 导入开关、专用 bookmark key 与一次性迁移。能力默认关闭；只有用户显式开启
/// （或本次明确批准的 `-TOWER_DROP_IMPORT_CONSENT migrate` 启动参数）才生效。
enum MacDropImportConsent {
    static let enabledKey = MacDropImportBridge.enabledKey
    static let bookmarkKey = MacDropImportBridge.bookmarkKey
    static let probeBookmarkKey = "tower.dropdir.probe.bookmark"
    static let migrateFlag = "-TOWER_DROP_IMPORT_CONSENT"
    static let migrateValue = "migrate"

    private static let logger = Logger(subsystem: "com.serennan.towermirror", category: "DropImport")

    /// 抽成属性便于测试注入临时 suite，避免测试读到或改到真实授权；默认仍读标准域。
    nonisolated(unsafe) static var store = UserDefaults.standard

    /// 「已启用」= 开关打开且导入 key 有 bookmark；撤销后立刻为 false。
    static var isEnabled: Bool {
        store.bool(forKey: enabledKey) && store.data(forKey: bookmarkKey) != nil
    }

    static func enable() { store.set(true, forKey: enabledKey) }
    static func disable() { store.set(false, forKey: enabledKey) }

    /// 撤销：只清导入 key + 关开关。probe key 由原 probe 菜单独立撤销。
    /// 这是「停止 App 后续导入 + 删除持久记录」，不是即时收回 OS 已授予本进程的权限。
    @discardableResult
    static func revoke() -> Bool {
        let had = isEnabled
        store.removeObject(forKey: bookmarkKey)
        disable()
        logger.notice("stage=import action=revoke had=\(had, privacy: .public)")
        return had
    }

    /// 用户选定的导入目录成为新的 import 范围：只有 bookmark 写入成功才启用。
    /// `nil`（面板取消）与写入失败都保持旧授权与旧开关，不谎报已启用。
    /// 复用同一个 import key，因此 Bridge 的 lease 读取点与解析/过期重存路径都不变。
    @discardableResult
    static func adopt(directory: URL?) -> Bool {
        guard let directory, directory.isFileURL else { return false }
        let selectedDepth = directory.standardizedFileURL.pathComponents.count
        do {
            try ScopedBookmarkFile(key: bookmarkKey, defaults: store).save(directory)
        } catch {
            let failure = error as NSError
            logger.notice("stage=import action=adopt result=savefail selected_depth=\(selectedDepth, privacy: .public) saved=false domain=\(failure.domain, privacy: .public) code=\(failure.code, privacy: .public)")
            return false
        }
        enable()
        logger.notice("stage=import action=adopt result=ok selected_depth=\(selectedDepth, privacy: .public) saved=true")
        return true
    }

    /// 只由显式启动参数触发的一次性迁移：把已验证的 bookmark **原样**写入导入 key，
    /// 不重存、不改变 canonical 范围；参数不匹配即完全无副作用。
    @discardableResult
    static func migrateIfRequested(arguments: [String]) -> Bool {
        guard let index = arguments.firstIndex(of: migrateFlag),
              arguments.count > index + 1, arguments[index + 1] == migrateValue else { return false }
        guard let data = store.data(forKey: probeBookmarkKey) else {
            logger.notice("stage=import consent=missing")
            return false
        }
        guard store.data(forKey: bookmarkKey) == nil else {
            logger.notice("stage=import consent=present")
            return false
        }
        store.set(data, forKey: bookmarkKey)
        enable()
        logger.notice("stage=import consent=migrated")
        return true
    }
}

/// 菜单状态：正式构建也保留「撤销」，所以启用状态要能被 SwiftUI 观察到。
@MainActor
final class MacDropImportConsentState: ObservableObject {
    static let shared = MacDropImportConsentState()
    @Published private(set) var enabled = MacDropImportConsent.isEnabled

    func enable() {
        MacDropImportConsent.enable()
        refresh()
    }

    func revoke() {
        MacDropImportConsent.revoke()
        refresh()
    }

    /// 只由试验菜单（`TOWER_DROP_IMPORT`）调用：把已验证的 probe bookmark 原样搬过来。
    func enableFromProbe() {
        let defaults = MacDropImportConsent.store
        if let data = defaults.data(forKey: MacDropImportConsent.probeBookmarkKey),
           defaults.data(forKey: MacDropImportConsent.bookmarkKey) == nil {
            defaults.set(data, forKey: MacDropImportConsent.bookmarkKey)
            MacDropImportConsent.enable()
        }
        refresh()
    }

    /// 范围变化后能力标记要刷新页面才生效；只提示，不自动 reload，避免丢现场。
    @Published private(set) var refreshHint = false

    /// 让用户选任意实际目录（含 HOME 与 /）：能否授权由 OS 决定，这里不设黑名单。
    func chooseDirectory() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.canCreateDirectories = false
        panel.prompt = "授权这个目录"
        let picked = panel.runModal() == .OK ? panel.url : nil
        guard MacDropImportConsent.adopt(directory: picked) else { return refresh() }
        refresh()
        refreshHint = true
    }

    func acknowledgeRefreshHint() { refreshHint = false }

    func refresh() { enabled = MacDropImportConsent.isEnabled }
}
