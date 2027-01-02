#if os(macOS)
import Foundation
#if !DROP_IMPORT_STANDALONE
import XCTest
@testable import TowerMac
#endif

/// 本文件本轮**未执行**：preflight 判 `MacDropImportScopeTests` 为 unknown，
/// 按技能规矩只做 typecheck/build，不跑测试。
private enum ScopeCheckFailure: Error { case assertion(String) }
private enum ScopeChecks {
    static func expect(_ condition: Bool, _ message: String) throws {
        if !condition { throw ScopeCheckFailure.assertion(message) }
    }

    static func url(_ path: String) -> URL { URL(fileURLWithPath: path) }

    static let home = "/Users/scope-fixture"

    /// 根、HOME、普通目录三种授权根的正例。
    static func positives() throws {
        try expect(MacDropImportScope.contains(url("/etc/hosts"), in: url("/")), "/ 根应通过")
        try expect(MacDropImportScope.contains(url(home + "/Drop/a.png"), in: url(home)), "HOME 应通过")
        try expect(MacDropImportScope.contains(url(home + "/Drop/x/y.png"), in: url(home + "/Drop")), "普通目录应通过")
    }

    /// 目标等于根本身、比根浅、假前缀：都必须拒绝。
    static func negatives() throws {
        try expect(!MacDropImportScope.contains(url(home + "/Drop"), in: url(home + "/Drop")), "等于根本身应拒绝")
        try expect(!MacDropImportScope.contains(url(home), in: url(home + "/Drop")), "比根浅应拒绝")
        try expect(!MacDropImportScope.contains(url(home + "/DropOther/x.png"), in: url(home + "/Drop")), "假前缀应拒绝")
        try expect(!MacDropImportScope.contains(url("/Users/scope-fixture2/x.png"), in: url(home)), "相邻目录应拒绝")
    }

    /// 非 file URL 不参与范围判定。
    static func nonFileURL() throws {
        try expect(!MacDropImportScope.contains(URL(string: "https://example.com/a.png")!, in: url("/")), "非 file URL 应拒绝")
    }

    /// 规范化：`..` 与重复分隔符不能绕过边界。
    static func normalization() throws {
        try expect(!MacDropImportScope.contains(url(home + "/Drop/../Other/x.png"), in: url(home + "/Drop")), ".. 越界应拒绝")
        try expect(MacDropImportScope.contains(url(home + "//Drop//a.png"), in: url(home + "/Drop")), "重复分隔符应通过")
    }

    /// 私有临时目录里造真实根与符号链接，不读用户文件：
    /// 根内 symlink → 根外文件必须拒绝；根内 symlink → 根内文件必须通过。
    static func symlinks() throws {
        let base = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent("tower-scope-check-\(UUID().uuidString)")
        let root = base.appendingPathComponent("Root")
        let outside = base.appendingPathComponent("Outside")
        let manager = FileManager.default
        try manager.createDirectory(at: root, withIntermediateDirectories: true)
        try manager.createDirectory(at: outside, withIntermediateDirectories: true)
        defer { try? manager.removeItem(at: base) }

        let insideFile = root.appendingPathComponent("inside.png")
        let outsideFile = outside.appendingPathComponent("outside.png")
        try Data([0]).write(to: insideFile)
        try Data([0]).write(to: outsideFile)

        let toOutside = root.appendingPathComponent("link-out.png")
        let toInside = root.appendingPathComponent("link-in.png")
        try manager.createSymbolicLink(at: toOutside, withDestinationURL: outsideFile)
        try manager.createSymbolicLink(at: toInside, withDestinationURL: insideFile)
        defer {
            try? manager.removeItem(at: toOutside)
            try? manager.removeItem(at: toInside)
        }

        try expect(!MacDropImportScope.contains(toOutside, in: root), "解析后指向根外的 symlink 必须拒绝")
        try expect(MacDropImportScope.contains(toInside, in: root), "解析后仍在根内的 symlink 必须通过")
    }

    /// 导出组件串，仅用于调试输出（不再用于断言）。
    static func componentsJoined(_ url: URL) -> String {
        NSString.path(withComponents: MacDropImportScope.components(url))
    }

    /// 授权根内最后一段恰好叫 Documents/Downloads/Library 的**普通文件**：范围判定通过；
    /// 目录自身（等于根或比根浅）仍被拒绝。这不是「~/Documents 下所有文件都拒」。
    static func rejectedNamesNoLongerApply() throws {
        let root = url("/Users/scope-fixture/Work")
        for name in ["Documents", "Downloads", "Library"] {
            try expect(MacDropImportScope.accepts(root.appendingPathComponent(name), in: root),
                       "\(name) 作为普通文件名应通过范围判定")
        }
        try expect(!MacDropImportScope.accepts(root, in: root), "授权根自身应拒绝")
        try expect(!MacDropImportScope.accepts(url("/Users/scope-fixture"), in: root), "比根浅应拒绝")
    }

    /// 与既有测试同形：standalone 下按数组跑，不依赖 XCTest。
    static let allChecks: [() throws -> Void] = [positives, negatives, nonFileURL, normalization,
                                                 symlinks, rejectedNamesNoLongerApply]
}

#if !DROP_IMPORT_STANDALONE
final class MacDropImportScopeTests: XCTestCase {
    func testPositives() throws { try ScopeChecks.positives() }
    func testNegatives() throws { try ScopeChecks.negatives() }
    func testNonFileURL() throws { try ScopeChecks.nonFileURL() }
    func testNormalization() throws { try ScopeChecks.normalization() }
    func testSymlinks() throws { try ScopeChecks.symlinks() }
    func testRejectedNamesNoLongerApply() throws { try ScopeChecks.rejectedNamesNoLongerApply() }
}
#else
@main private struct ScopeCheckMain {
    static func main() {
        do {
            for check in ScopeChecks.allChecks { try check() }
            print("PASS \(ScopeChecks.allChecks.count) drop import scope checks (no drop, no upload)")
        } catch { FileHandle.standardError.write(Data("FAIL: \(error)\n".utf8)); exit(1) }
    }
}
#endif
#endif
