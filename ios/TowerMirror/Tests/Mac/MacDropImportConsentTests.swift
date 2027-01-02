#if os(macOS)
import Foundation
#if !DROP_IMPORT_STANDALONE
import XCTest
@testable import TowerMac
#endif

/// 本文件本轮**未执行**：preflight 判 `MacDropImportConsentTests` 为 unknown，
/// 按技能规矩只做 typecheck/build。赋值 `MacDropImportConsent.store` 为独立 suite，
/// 不读写真实授权，也不碰正在运行的 App。
private enum ConsentCheckFailure: Error { case assertion(String) }
private enum ConsentChecks {
    static func expect(_ condition: Bool, _ message: String) throws {
        if !condition { throw ConsentCheckFailure.assertion(message) }
    }

    static let suiteName = "tower.dropimport.consent.tests"

    /// 每个检查用独立 suite + 干净起点，结束后清空。
    static func withStore(_ body: (UserDefaults) throws -> Void) throws {
        let previous = MacDropImportConsent.store
        let defaults = UserDefaults(suiteName: suiteName) ?? .standard
        defaults.removePersistentDomain(forName: suiteName)
        MacDropImportConsent.store = defaults
        defer {
            defaults.removePersistentDomain(forName: suiteName)
            MacDropImportConsent.store = previous
        }
        try body(defaults)
    }

    /// 造一个真实存在的临时目录，供 bookmark 生成成功。
    static func tempDirectory() throws -> URL {
        let url = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent("tower-consent-check-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    /// 面板取消（nil）：不写 key、不改开关、不报启用。
    static func cancelKeepsPrevious() throws {
        try withStore { defaults in
            try expect(!MacDropImportConsent.adopt(directory: nil), "取消不应报成功")
            try expect(defaults.data(forKey: MacDropImportConsent.bookmarkKey) == nil, "取消不应写 bookmark")
            try expect(!MacDropImportConsent.isEnabled, "取消不应变启用")
        }
    }

    /// 保存成功：bookmark 写入且开关打开。
    static func successEnables() throws {
        try withStore { defaults in
            let directory = try tempDirectory()
            defer { try? FileManager.default.removeItem(at: directory) }
            try expect(MacDropImportConsent.adopt(directory: directory), "保存成功应报成功")
            try expect(defaults.data(forKey: MacDropImportConsent.bookmarkKey) != nil, "应写入 bookmark")
            try expect(MacDropImportConsent.isEnabled, "保存成功应启用")
        }
    }

    /// 保存失败：旧 bookmark 与旧开关原样保留，不谎报启用。
    static func saveFailureKeepsPrevious() throws {
        try withStore { defaults in
            let good = try tempDirectory()
            defer { try? FileManager.default.removeItem(at: good) }
            try expect(MacDropImportConsent.adopt(directory: good), "先建立旧授权")
            let before = defaults.data(forKey: MacDropImportConsent.bookmarkKey)

            let missing = URL(fileURLWithPath: "/nonexistent/tower/consent/check")
            try expect(!MacDropImportConsent.adopt(directory: missing), "不存在的目录不应报成功")
            try expect(defaults.data(forKey: MacDropImportConsent.bookmarkKey) == before, "旧 bookmark 应保持")
            try expect(MacDropImportConsent.isEnabled, "旧开关应保持启用")
        }
    }

    /// 撤销只清 import key + 关开关，probe key 不动。
    static func revokeKeepsProbeKey() throws {
        try withStore { defaults in
            let directory = try tempDirectory()
            defer { try? FileManager.default.removeItem(at: directory) }
            try expect(MacDropImportConsent.adopt(directory: directory), "先建立授权")
            let probe = Data([1, 2, 3])
            defaults.set(probe, forKey: MacDropImportConsent.probeBookmarkKey)

            try expect(MacDropImportConsent.revoke(), "撤销应报曾启用")
            try expect(defaults.data(forKey: MacDropImportConsent.bookmarkKey) == nil, "import key 应被清")
            try expect(!MacDropImportConsent.isEnabled, "撤销后不应启用")
            try expect(defaults.data(forKey: MacDropImportConsent.probeBookmarkKey) == probe, "probe key 不应被动")
        }
    }

    /// 覆盖式 adopt：新目录替换旧目录，不是「有值就跳过」。
    static func adoptReplacesExisting() throws {
        try withStore { defaults in
            let first = try tempDirectory()
            let second = try tempDirectory()
            defer {
                try? FileManager.default.removeItem(at: first)
                try? FileManager.default.removeItem(at: second)
            }
            try expect(MacDropImportConsent.adopt(directory: first), "第一次应成功")
            let before = defaults.data(forKey: MacDropImportConsent.bookmarkKey)
            try expect(MacDropImportConsent.adopt(directory: second), "第二次应成功覆盖")
            try expect(defaults.data(forKey: MacDropImportConsent.bookmarkKey) != before, "bookmark 应被替换")
        }
    }

    /// 非 file URL 直接拒绝。
    static func rejectsNonFileURL() throws {
        try withStore { _ in
            let remote = URL(string: "https://example.com/dir")!
            try expect(!MacDropImportConsent.adopt(directory: remote), "非 file URL 应拒绝")
        }
    }

    static let allChecks: [() throws -> Void] = [cancelKeepsPrevious, successEnables, saveFailureKeepsPrevious,
                                                 revokeKeepsProbeKey, adoptReplacesExisting, rejectsNonFileURL]
}

#if !DROP_IMPORT_STANDALONE
final class MacDropImportConsentTests: XCTestCase {
    func testCancelKeepsPrevious() throws { try ConsentChecks.cancelKeepsPrevious() }
    func testSuccessEnables() throws { try ConsentChecks.successEnables() }
    func testSaveFailureKeepsPrevious() throws { try ConsentChecks.saveFailureKeepsPrevious() }
    func testRevokeKeepsProbeKey() throws { try ConsentChecks.revokeKeepsProbeKey() }
    func testAdoptReplacesExisting() throws { try ConsentChecks.adoptReplacesExisting() }
    func testRejectsNonFileURL() throws { try ConsentChecks.rejectsNonFileURL() }
}
#else
@main private struct ConsentCheckMain {
    static func main() {
        do {
            for check in ConsentChecks.allChecks { try check() }
            print("PASS \(ConsentChecks.allChecks.count) drop import consent checks (no panel, no drop)")
        } catch { FileHandle.standardError.write(Data("FAIL: \(error)\n".utf8)); exit(1) }
    }
}
#endif
#endif
