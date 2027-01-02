#if os(macOS)
import Foundation
#if !NATIVE_DROP_STANDALONE
import XCTest
@testable import TowerMac
#endif

private enum ProbeCheckError: Error { case assertion(String) }

private enum ProbeChecks {
    static func expect(_ value: Bool, _ description: String) throws {
        if !value { throw ProbeCheckError.assertion(description) }
    }

    static func url(_ path: String) -> URL { URL(fileURLWithPath: path) }

    static func wechat(_ tail: String) -> URL {
        url("/Users/someone/Library/Containers/com.tencent.xinWeChat/Data/tmp/RWTemp/1a2b3c/\(tail)")
    }

    /// 微信临时区但尾段形似普通目录名：用于验证前面已有 RWTemp 时不因后来名字被判黑名单。
    static func wechatRoot() -> URL {
        url("/Users/someone/Library/Containers/com.tencent.xinWeChat/Data/tmp/RWTemp")
    }

    // MARK: - 捕获与时效

    static func captureKeepsSingleURL() throws {
        var target = MacDropProbeTarget()
        target.capture([wechat("a.jpg"), wechat("b.jpg")], now: 100)
        try expect(target.url == wechat("a.jpg"), "cap is one exact URL")
        target.capture([], now: 200)
        try expect(target.url == nil, "empty drop clears")
    }

    static func captureTTLBoundary() throws {
        var target = MacDropProbeTarget()
        target.capture([wechat("a.jpg")], now: 100)
        try expect(target.valid(now: 129.9) != nil, "valid just inside ttl")
        try expect(target.valid(now: 130.1) == nil, "expired just outside ttl")
        try expect(target.valid(now: 99) == nil, "clock going backwards rejected")
    }

    static func skipsNonFileURLs() throws {
        var target = MacDropProbeTarget()
        let web = URL(string: "https://example.com/x.jpg")!
        target.capture([web, wechat("a.jpg"), wechat("b.jpg")], now: 100)
        try expect(target.url == wechat("a.jpg"), "first file url wins, still capped at one")
        try expect(target.valid(now: 100) == wechat("a.jpg"), "captured stays the single file url")
    }

    static func nonFileURLClears() throws {
        var target = MacDropProbeTarget()
        target.capture([URL(string: "https://example.com/x.jpg")!], now: 100)
        try expect(target.url == nil, "non-file URL not captured")
        try expect(target.valid(now: 100) == nil, "nothing valid")
    }

    static func clearResets() throws {
        var target = MacDropProbeTarget()
        target.capture([wechat("a.jpg")], now: 100)
        target.clear()
        try expect(target.url == nil && target.valid(now: 100) == nil, "clear drops capture")
    }

    // MARK: - 微信临时区域

    static func areaRequiresBothMarkers() throws {
        try expect(MacDropProbeTarget.inWechatTempArea(wechat("a.jpg")), "container + RWTemp accepted")
        try expect(!MacDropProbeTarget.inWechatTempArea(url("/Users/someone/Downloads/app/tmp/a.jpg")),
                   "plain downloads rejected")
        try expect(!MacDropProbeTarget.inWechatTempArea(
            url("/Users/someone/Library/Containers/com.tencent.xinWeChat/Data/Documents/a.jpg")),
                   "container without RWTemp rejected")
        try expect(MacDropProbeTarget.inWechatTempArea(wechat("a.jpg")), "nested path still in area")
        try expect(MacDropProbeTarget.inWechatTempArea(wechatRoot().appendingPathComponent("a.jpg")),
                   "directly under RWTemp accepted")
    }

    /// 微信容器内但无 RWTemp：按规格退到直接父目录。
    static func candidateFallsBackInsideContainer() throws {
        let file = url("/Users/someone/Library/Containers/com.tencent.xinWeChat/Data/tmp/x/a.jpg")
        try expect(!MacDropProbeTarget.inWechatTempArea(file), "no RWTemp means not temp area")
        try expect(MacDropProbeTarget.candidateDirectory(for: file) == nil, "fallback needs temp area")
    }

    // MARK: - 候选目录

    static func candidateUsesTempComponent() throws {
        let candidate = MacDropProbeTarget.candidateDirectory(for: wechat("a.jpg"))
        try expect(candidate?.path.hasSuffix("RWTemp") == true, "RWTemp component directory chosen")
    }

    static func candidatePrefersTempOverDirectParent() throws {
        let deep = wechat("nested/dir/a.jpg")
        let candidate = MacDropProbeTarget.candidateDirectory(for: deep)
        try expect(candidate?.path.hasSuffix("RWTemp") == true, "temp root beats direct parent")
        try expect(candidate?.path.hasSuffix("nested/dir") == false, "not the deepest parent")
    }

    static func candidateRejectsOutsideWechat() throws {
        try expect(MacDropProbeTarget.candidateDirectory(for: url("/Users/someone/Downloads/x/a.jpg")) == nil,
                   "outside wechat temp rejected")
    }

    static func candidateRejectsContainerRoot() throws {
        let data = url("/Users/someone/Library/Containers/com.tencent.xinWeChat/Data")
        try expect(MacDropProbeTarget.rejected(data), "container Data rejected")
        let root = url("/Users/someone/Library/Containers/com.tencent.xinWeChat")
        try expect(MacDropProbeTarget.rejected(root), "container root rejected")
    }

    static func rejectedNamesCoverCommonWideDirs() throws {
        let names = ["Documents", "Downloads", "Desktop", "Library", "Pictures",
                     "Movies", "Music", "Public", "Applications", "Users"]
        for name in names {
            try expect(MacDropProbeTarget.rejected(url("/Users/someone/\(name)")),
                       "\(name) rejected")
            try expect(MacDropProbeTarget.rejected(url("/Users/someone/x/\(name)")),
                       "nested \(name) rejected")
        }
    }

    static func rejectedCoversRootAndHome() throws {
        try expect(MacDropProbeTarget.rejected(url("/")), "root rejected")
        try expect(MacDropProbeTarget.rejected(url(NSHomeDirectory())), "home rejected")
    }

    static func safeDirAccepted() throws {
        let candidate = MacDropProbeTarget.candidateDirectory(for: wechat("a.jpg"))
        try expect(candidate != nil, "wechat temp candidate accepted")
    }

    // MARK: - 包含判断

    static func containment() throws {
        let root = URL(fileURLWithPath: "/Users/someone/Library/Containers/com.tencent.xinWeChat/Data/tmp/RWTemp")
        try expect(MacDropProbeTarget.contained(wechat("a.jpg"), in: root), "same tree contained")
        try expect(MacDropProbeTarget.contained(root.appendingPathComponent("deep/a.jpg"), in: root),
                   "descendant contained")
        try expect(!MacDropProbeTarget.contained(url("/Users/someone/Downloads/a.jpg"), in: root),
                   "outside rejected")
        try expect(!MacDropProbeTarget.contained(root, in: root), "root itself is not contained")
    }

    // MARK: - 目录同一性

    static func sameDirectoryRejectsAncestors() throws {
        let candidate = MacDropProbeTarget.candidateDirectory(for: wechat("a.jpg"))!
        let temp = URL(fileURLWithPath: "/Users/someone/Library/Containers/com.tencent.xinWeChat/Data/tmp")
        try expect(MacDropProbeTarget.sameDirectory(candidate, candidate), "self matches")
        try expect(!MacDropProbeTarget.sameDirectory(temp, candidate), "RWTemp parent rejected")
        try expect(!MacDropProbeTarget.sameDirectory(url("/Users/someone"), candidate), "home rejected")
        try expect(!MacDropProbeTarget.sameDirectory(
            url("/Users/someone/Library/Containers/com.tencent.xinWeChat"), candidate),
                   "container rejected")
        try expect(!MacDropProbeTarget.sameDirectory(candidate.appendingPathComponent("deeper"), candidate),
                   "child rejected")
        try expect(MacDropProbeTarget.sameDirectory(URL(fileURLWithPath: candidate.path + "/"), candidate),
                   "trailing slash ignored")
        try expect(!MacDropProbeTarget.sameDirectory(url("/Users/someone/Library/Containers"), candidate),
                   "library root rejected")
    }

    /// 同一目录的不同写法（末段带 `/`、含 `..`、`/var`→`/private/var` 符号链接）必须判等价。
    static func sameDirectoryHandlesSymlinkForms() throws {
        let base = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("drop-probe", isDirectory: true)
        let viaVar = URL(fileURLWithPath: "/var/tmp/drop-probe", isDirectory: true)
        let viaPrivate = URL(fileURLWithPath: "/private/var/tmp/drop-probe", isDirectory: true)
        try expect(MacDropProbeTarget.sameDirectory(viaVar, viaPrivate), "var and private/var equivalent")
        try expect(MacDropProbeTarget.sameDirectory(base.appendingPathComponent("x/.."), base),
                   "dotdot normalized")
        try expect(!MacDropProbeTarget.sameDirectory(base, base.appendingPathComponent("nested")),
                   "nested is not the same directory")
        try expect(!MacDropProbeTarget.contained(url("/Users/someone/Downloads/tmp/x/a.jpg"),
                                               in: url("/Users/someone/Downloads/tmp/x")),
                   "contained still requires wechat temp area")
    }

    // MARK: - 日志白名单

    static func logLinesAreSafe() throws {
        let line = MacDropProbeLog.measure(stage: .beforePicker, prefix: "file_index=0 ",
                                           opened: false, regular: false, errno: 1, size: -1)
        try expect(MacDropProbeLog.safe(line), "measure line safe")
        try expect(line.contains("errno=1"), "errno kept")
        try expect(MacDropProbeLog.safe(MacDropProbeLog.scope(stage: .afterPicker, started: true)),
                   "scope line safe")
        try expect(MacDropProbeLog.safe(MacDropProbeLog.choice("rejected")), "choice line safe")
        try expect(line.contains("regular=false"), "regular is reported separately from open")
    }

    static func logRejectsLeaks() throws {
        try expect(!MacDropProbeLog.safe("stage=x path=/Users/a/b.jpg"), "slash rejected")
        try expect(!MacDropProbeLog.safe("stage=x note=~/secret"), "tilde rejected")
        try expect(!MacDropProbeLog.safe("stage=x name=a.jpg"), "extension rejected")
        try expect(!MacDropProbeLog.safe("stage=x msg=The I/O read failed."), "dotted prose rejected")
    }

    static let all: [() throws -> Void] = [
        captureKeepsSingleURL, skipsNonFileURLs, captureTTLBoundary, nonFileURLClears, clearResets,
        areaRequiresBothMarkers, candidateFallsBackInsideContainer,
        candidateUsesTempComponent, candidatePrefersTempOverDirectParent,
        candidateRejectsOutsideWechat, candidateRejectsContainerRoot,
        rejectedNamesCoverCommonWideDirs, rejectedCoversRootAndHome, safeDirAccepted,
        containment, sameDirectoryRejectsAncestors, sameDirectoryHandlesSymlinkForms,
        logLinesAreSafe, logRejectsLeaks
    ]
}

#if NATIVE_DROP_STANDALONE
@main
private struct NativeProbeTargetCheckMain {
    static func main() {
        do {
            for check in ProbeChecks.all { try check() }
            print("PASS \(ProbeChecks.all.count) drop-probe target checks (pure logic only)")
        } catch {
            FileHandle.standardError.write(Data("FAIL: \(error)\n".utf8))
            exit(1)
        }
    }
}
#else
final class MacDropProbeTargetTests: XCTestCase {
    func testCaptureKeepsSingleURL() throws { try ProbeChecks.captureKeepsSingleURL() }
    func testSkipsNonFileURLs() throws { try ProbeChecks.skipsNonFileURLs() }
    func testCaptureTTLBoundary() throws { try ProbeChecks.captureTTLBoundary() }
    func testNonFileURLClears() throws { try ProbeChecks.nonFileURLClears() }
    func testClearResets() throws { try ProbeChecks.clearResets() }
    func testAreaRequiresBothMarkers() throws { try ProbeChecks.areaRequiresBothMarkers() }
    func testCandidateUsesTempComponent() throws { try ProbeChecks.candidateUsesTempComponent() }
    func testCandidatePrefersTempOverDirectParent() throws { try ProbeChecks.candidatePrefersTempOverDirectParent() }
    func testCandidateRejectsOutsideWechat() throws { try ProbeChecks.candidateRejectsOutsideWechat() }
    func testCandidateRejectsContainerRoot() throws { try ProbeChecks.candidateRejectsContainerRoot() }
    func testRejectedNamesCoverCommonWideDirs() throws { try ProbeChecks.rejectedNamesCoverCommonWideDirs() }
    func testRejectedCoversRootAndHome() throws { try ProbeChecks.rejectedCoversRootAndHome() }
    func testSafeDirAccepted() throws { try ProbeChecks.safeDirAccepted() }
    func testContainment() throws { try ProbeChecks.containment() }
    func testSameDirectoryRejectsAncestors() throws { try ProbeChecks.sameDirectoryRejectsAncestors() }
    func testSameDirectoryHandlesSymlinkForms() throws { try ProbeChecks.sameDirectoryHandlesSymlinkForms() }
    func testCandidateFallsBackInsideContainer() throws { try ProbeChecks.candidateFallsBackInsideContainer() }
    func testLogLinesAreSafe() throws { try ProbeChecks.logLinesAreSafe() }
    func testLogRejectsLeaks() throws { try ProbeChecks.logRejectsLeaks() }
}
#endif
#endif
