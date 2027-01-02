#if os(macOS)
import XCTest
@testable import TowerMac

final class SandboxDataMigrationTests: XCTestCase {
    func test_plan_moves_login_state_but_not_caches() {
        let home = URL(fileURLWithPath: "/Users/example")
        let plan = SandboxDataMigration.plan(home: home)
        let sources = plan.directories.map(\.from.path)
        XCTAssertTrue(sources.contains("/Users/example/Library/Containers/com.serennan.towermirror/Data/Library/WebKit/com.serennan.towermirror"))
        XCTAssertTrue(sources.contains("/Users/example/Library/Containers/com.serennan.towermirror/Data/Library/HTTPStorages/com.serennan.towermirror"))
        XCTAssertTrue(sources.contains("/Users/example/Library/Containers/com.serennan.towermirror/Data/Library/Application Support/TowerProfileHistory"))
        XCTAssertFalse(sources.contains { $0.contains("/Caches/") }, "缓存可再生，不搬")
    }

    func test_plan_targets_are_outside_the_container() {
        let plan = SandboxDataMigration.plan(home: URL(fileURLWithPath: "/Users/example"))
        for pair in plan.directories {
            XCTAssertFalse(pair.to.path.contains("/Containers/"))
            XCTAssertTrue(pair.to.path.hasPrefix("/Users/example/Library/"))
        }
        XCTAssertFalse(plan.preferences.to.path.contains("/Containers/"))
    }

    /// 旧容器里的值不能盖掉新版本已经写好的值。
    func test_merge_preferences_does_not_overwrite_existing_keys() throws {
        let dir = try makeTemporaryDirectory()
        defer { try? FileManager.default.removeItem(at: dir) }
        let from = dir.appendingPathComponent("from.plist")
        try write(["tower.browser.width": 900.0, "tower.browser.tabs.default": "old",
                   "NSWindow Frame main": "0 0 100 100"], to: from)
        let defaults = try makeDefaults()
        defaults.set(1400.0, forKey: "tower.browser.width")

        XCTAssertTrue(SandboxDataMigration.mergePreferences(from: from, into: defaults))

        XCTAssertEqual(defaults.double(forKey: "tower.browser.width"), 1400.0, "已存在的新值保留")
        XCTAssertEqual(defaults.string(forKey: "tower.browser.tabs.default"), "old", "缺失的键才补")
        XCTAssertNil(defaults.object(forKey: "NSWindow Frame main"), "原生窗口键不搬")
    }

    func test_merge_preferences_ignores_missing_source() throws {
        let dir = try makeTemporaryDirectory()
        defer { try? FileManager.default.removeItem(at: dir) }
        let defaults = try makeDefaults()
        defaults.set(1400.0, forKey: "tower.browser.width")

        XCTAssertTrue(SandboxDataMigration.mergePreferences(
            from: dir.appendingPathComponent("absent.plist"), into: defaults),
            "全新安装没有旧 plist 不算失败")

        XCTAssertEqual(defaults.double(forKey: "tower.browser.width"), 1400.0, "没有旧数据时不动现有值")
    }

    func test_run_if_needed_copies_data_and_writes_marker() throws {
        let home = try makeTemporaryDirectory()
        defer { try? FileManager.default.removeItem(at: home) }
        let plan = SandboxDataMigration.plan(home: home)
        let pair = try XCTUnwrap(plan.directories.first { $0.from.path.contains("TowerProfileHistory") })
        try FileManager.default.createDirectory(at: pair.from, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(
            at: plan.preferences.from.deletingLastPathComponent(), withIntermediateDirectories: true)
        try write(["tower.browser.width": 900.0], to: plan.preferences.from)
        let defaults = try makeDefaults()

        let finished = SandboxDataMigration.run(fileManager: .default, home: home, defaults: defaults) { from, to in
            try FileManager.default.copyItem(at: from, to: to)
        }

        XCTAssertTrue(finished)
        XCTAssertTrue(FileManager.default.fileExists(atPath: pair.to.path))
        XCTAssertEqual(defaults.double(forKey: "tower.browser.width"), 900.0)
        XCTAssertTrue(FileManager.default.fileExists(atPath: plan.marker.path))
    }

    func test_run_skips_when_marker_exists() throws {
        let home = try makeTemporaryDirectory()
        defer { try? FileManager.default.removeItem(at: home) }
        let plan = SandboxDataMigration.plan(home: home)
        try FileManager.default.createDirectory(at: plan.marker.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        try Data().write(to: plan.marker)
        let defaults = try makeDefaults()
        var copied = false

        let finished = SandboxDataMigration.run(fileManager: .default, home: home, defaults: defaults) { _, _ in
            copied = true
        }

        XCTAssertTrue(finished)
        XCTAssertFalse(copied, "已搬过就不再动")
        XCTAssertNil(defaults.object(forKey: "tower.browser.width"))
    }

    /// 搬失败必须不写标记，下次启动重试。
    func test_run_failure_keeps_marker_unwritten() throws {
        let home = try makeTemporaryDirectory()
        defer { try? FileManager.default.removeItem(at: home) }
        let plan = SandboxDataMigration.plan(home: home)
        let pair = try XCTUnwrap(plan.directories.first)
        try FileManager.default.createDirectory(at: pair.from, withIntermediateDirectories: true)
        let defaults = try makeDefaults()

        let finished = SandboxDataMigration.run(fileManager: .default, home: home, defaults: defaults) { _, _ in
            throw NSError(domain: "test", code: 2)
        }

        XCTAssertFalse(finished)
        XCTAssertFalse(FileManager.default.fileExists(atPath: plan.marker.path), "失败不留标记")
    }

    /// 目标已存在时不能拿旧容器盖回去。
    func test_run_skips_directory_already_present() throws {
        let home = try makeTemporaryDirectory()
        defer { try? FileManager.default.removeItem(at: home) }
        let plan = SandboxDataMigration.plan(home: home)
        let pair = try XCTUnwrap(plan.directories.first)
        try FileManager.default.createDirectory(at: pair.from, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: pair.to, withIntermediateDirectories: true)
        var copied: [String] = []

        let finished = SandboxDataMigration.run(fileManager: .default, home: home, defaults: try makeDefaults()) {
            from, _ in copied.append(from.path)
        }

        XCTAssertTrue(finished)
        XCTAssertTrue(copied.isEmpty, "新版本已有数据，不再搬")
    }

    /// 旧 plist 存在但读不出来时必须报失败，否则标记一写，旧数据永久搬不过来。
    func test_merge_preferences_reports_unreadable_source() throws {
        let dir = try makeTemporaryDirectory()
        defer { try? FileManager.default.removeItem(at: dir) }
        let from = dir.appendingPathComponent("broken.plist")
        try Data("not a plist".utf8).write(to: from)
        let defaults = try makeDefaults()

        XCTAssertFalse(SandboxDataMigration.mergePreferences(from: from, into: defaults))
        XCTAssertNil(defaults.object(forKey: "tower.browser.width"))
    }

    /// prefs 解析失败要整体判失败：不能写标记，也不能把目录搬一半就了事。
    func test_run_keeps_marker_unwritten_when_preferences_unreadable() throws {
        let home = try makeTemporaryDirectory()
        defer { try? FileManager.default.removeItem(at: home) }
        let plan = SandboxDataMigration.plan(home: home)
        try FileManager.default.createDirectory(at: plan.preferences.from.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        try Data("not a plist".utf8).write(to: plan.preferences.from)
        var copied = false

        let finished = SandboxDataMigration.run(fileManager: .default, home: home,
                                                defaults: try makeDefaults()) { _, _ in copied = true }

        XCTAssertFalse(finished)
        XCTAssertFalse(copied, "prefs 没搬成就不搬目录")
        XCTAssertFalse(FileManager.default.fileExists(atPath: plan.marker.path), "失败不留标记")
    }

    /// XCTest 以 App 为宿主启动，必须识别出来，否则测试会动真实用户目录。
    func test_running_tests_is_detected() {
        XCTAssertTrue(SandboxDataMigration.isRunningTests)
    }

    private func makeDefaults() throws -> UserDefaults {
        let suite = "SandboxDataMigrationTests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        return defaults
    }

    private func makeTemporaryDirectory() throws -> URL {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    private func write(_ values: [String: Any], to url: URL) throws {
        let data = try PropertyListSerialization.data(fromPropertyList: values, format: .binary, options: 0)
        try data.write(to: url)
    }
}
#endif
