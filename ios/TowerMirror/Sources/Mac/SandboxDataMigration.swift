import Foundation
import os

/// 去掉 App Sandbox 后，系统不再把数据重定向到 `Library/Containers/<bundle>/Data`。
/// 老用户的标签页、登录态、书签和导入目录都还留在旧容器里，这里做一次性搬移，
/// 免得升级后像换了台机器。
///
/// 只在无沙盒运行时执行；搬完写标记，之后再启动直接跳过。任一步失败都不写标记，
/// 下次启动重试，避免「搬了一半 + 标记已写」让用户数据永久留在旧容器。
enum SandboxDataMigration {
    static let bundleIdentifier = "com.serennan.towermirror"
    static let markerName = "sandbox-migration.done"

    private static let logger = Logger(subsystem: bundleIdentifier, category: "SandboxMigration")

    /// 纯路径计算，不碰磁盘，方便单测覆盖取舍规则。
    struct Plan {
        let directories: [(from: URL, to: URL)]
        let preferences: (from: URL, to: URL)
        let marker: URL
    }

    static func plan(home: URL = FileManager.default.homeDirectoryForCurrentUser) -> Plan {
        let container = home.appendingPathComponent("Library/Containers/\(bundleIdentifier)/Data", isDirectory: true)
        let library = home.appendingPathComponent("Library", isDirectory: true)
        let support = library.appendingPathComponent("Application Support", isDirectory: true)
        // 只搬登录态和用户数据；Caches 是可再生的，几十上百 MB，不跟着走。
        let names = [
            "WebKit/\(bundleIdentifier)",
            "HTTPStorages/\(bundleIdentifier)",
            "Application Support/TowerProfileHistory",
        ]
        return Plan(
            directories: names.map {
                (container.appendingPathComponent("Library/\($0)", isDirectory: true),
                 library.appendingPathComponent($0, isDirectory: true))
            },
            preferences: (container.appendingPathComponent("Library/Preferences/\(bundleIdentifier).plist"),
                          library.appendingPathComponent("Preferences/\(bundleIdentifier).plist")),
            marker: support.appendingPathComponent("Tower/\(markerName)")
        )
    }

    /// 沙盒进程里 `APP_SANDBOX_CONTAINER_ID` 由系统注入，无沙盒时不存在。
    static var isSandboxed: Bool {
        ProcessInfo.processInfo.environment["APP_SANDBOX_CONTAINER_ID"] != nil
    }

    /// 单元测试会以 App 为宿主启动，不能让一次测试搬走或改写用户真实数据。
    static var isRunningTests: Bool {
        ProcessInfo.processInfo.environment["XCTestConfigurationFilePath"] != nil
            || ProcessInfo.processInfo.environment["XCTestBundlePath"] != nil
    }

    /// 启动路径用。必须同步：标签页、书签、历史这些 store 在 init 里就会读 defaults 和
    /// 数据目录，放后台会先读到空值，还会把空值写成新键，让「已有键不覆盖」把旧数据永久挡住。
    static func runIfNeeded(fileManager: FileManager = .default, defaults: UserDefaults = .standard) {
        guard !isSandboxed, !isRunningTests else { return }
        _ = run(fileManager: fileManager, home: FileManager.default.homeDirectoryForCurrentUser,
                defaults: defaults)
    }

    /// 抽出可注入 home/defaults/copy 的版本，方便单测在临时目录里走完整流程。
    /// 返回是否完成；失败时不写标记，下次启动会重来。
    @discardableResult
    static func run(fileManager: FileManager, home: URL, defaults: UserDefaults,
                    copy: ((URL, URL) throws -> Void)? = nil) -> Bool {
        let plan = plan(home: home)
        guard !fileManager.fileExists(atPath: plan.marker.path) else { return true }
        let markerDirectory = plan.marker.deletingLastPathComponent()
        do {
            try fileManager.createDirectory(at: markerDirectory, withIntermediateDirectories: true)
        } catch {
            logger.error("建迁移标记目录失败：\(error.localizedDescription, privacy: .public)")
            return false
        }

        // 先合 prefs：书签、租户、宽度这些键被 store 依赖，且体积小，放最前面最稳。
        guard mergePreferences(from: plan.preferences.from, into: defaults) else {
            logger.error("旧 preferences 解析失败，保留标记以便下次重试：\(plan.preferences.from.path, privacy: .public)")
            return false
        }
        // 立刻退出时 cfprefsd 可能还没落盘，先同步再写标记，否则标记会挡住真正的搬移。
        defaults.synchronize()

        for pair in plan.directories where fileManager.fileExists(atPath: pair.from.path) {
            // 目标已存在说明新版本已经在写自己的数据，不能再拿旧容器覆盖回去。
            if fileManager.fileExists(atPath: pair.to.path) {
                logger.notice("跳过已存在的数据目录：\(pair.to.path, privacy: .public)")
                continue
            }
            do {
                try copy?(pair.from, pair.to) ?? copyTree(from: pair.from, to: pair.to)
            } catch {
                logger.error("搬数据失败 \(pair.from.path, privacy: .public) → \(pair.to.path, privacy: .public)：\(String(describing: error), privacy: .public)")
                return false
            }
        }

        guard fileManager.createFile(atPath: plan.marker.path, contents: Data()) else {
            logger.error("写迁移标记失败：\(plan.marker.path, privacy: .public)")
            return false
        }
        return true
    }

    /// `ditto` 是合并语义：目标已有的新数据不会被删，只补齐源里有的文件。
    /// 退出码非 0 直接抛出，由调用方决定不写标记。
    private static func copyTree(from: URL, to: URL) throws {
        try FileManager.default.createDirectory(at: to.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/ditto")
        process.arguments = [from.path, to.path]
        try process.run()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            throw NSError(domain: "SandboxDataMigration", code: Int(process.terminationStatus),
                          userInfo: [NSLocalizedDescriptionKey: "ditto 退出 \(process.terminationStatus)"])
        }
    }

    /// 只搬 `tower.*` 业务键（标签页、书签、租户、宽度），窗口位置等原生键留给当前进程。
    /// 走 UserDefaults 而不是直接改 plist：cfprefsd 才是这份数据的属主，直接写会被它的缓存覆盖。
    /// 当前进程已有的键不覆盖：那是新版本写的，比旧容器新。
    /// 返回 false 表示旧 prefs 存在却读不出来——这种情况不能写标记，否则旧数据永久搬不过来。
    /// 源文件本来就不存在（全新安装）算成功。
    @discardableResult
    static func mergePreferences(from: URL, into defaults: UserDefaults) -> Bool {
        let sourceData: Data
        do {
            sourceData = try Data(contentsOf: from)
        } catch {
            let missing = (error as NSError).domain == NSCocoaErrorDomain
                && (error as NSError).code == NSFileReadNoSuchFileError
            if !missing {
                logger.error("读旧 preferences 失败：\(String(describing: error), privacy: .public)")
            }
            return missing
        }
        guard let source = (try? PropertyListSerialization.propertyList(
            from: sourceData, format: nil)) as? [String: Any] else {
            logger.error("旧 preferences 不是合法 plist：\(from.path, privacy: .public)")
            return false
        }
        for (key, value) in source where key.hasPrefix("tower.") {
            guard defaults.object(forKey: key) == nil else { continue }
            defaults.set(value, forKey: key)
        }
        return true
    }
}
