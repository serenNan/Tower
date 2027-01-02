#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserBookmarkLoginTests: XCTestCase {
    func testSameLoginBookmarkConfirmsWithoutReloadingTheCurrentDocument() async throws {
        try await assertConfirmation(mode: "redirect", target: "login")
    }

    func testRootRedirectBookmarkConfirmsWithoutRequestingTheRoot() async throws {
        try await assertConfirmation(mode: "redirect", target: "")
    }

    func testRootSPABookmarkConfirmsWithoutRequestingANewShell() async throws {
        try await assertConfirmation(mode: "spa", target: "")
    }

    func testRestoredLoginAndBackgroundBookmarkCannotSubmit() async throws {
        let fixture = try BrowserBookmarkLoginFixture(mode: "redirect", target: "")
        defer { fixture.close() }
        try await fixture.restoreLogin()
        XCTAssertEqual(fixture.reads, 0)
        XCTAssertEqual(fixture.submits, 0)
        fixture.foreground = false
        try fixture.clickBookmark()
        try await fixture.settle()
        XCTAssertEqual(fixture.reads, 0)
        XCTAssertEqual(fixture.submits, 0)
        XCTAssertFalse(fixture.session.hasAttempted(fixture.company))
    }

    func testDifferentTasksBookmarkNavigatesInsteadOfConfirmingTheLoginDocument() async throws {
        let fixture = try BrowserBookmarkLoginFixture(mode: "spa", target: "tasks")
        defer { fixture.close() }
        try await fixture.restoreLogin()
        try fixture.clickBookmark()
        try await fixture.waitUntil { fixture.navigation.finishes > 1 }
        try await fixture.settle()
        XCTAssertEqual(fixture.navigation.finishes, 2)
        XCTAssertEqual(fixture.reads, 0)
        XCTAssertEqual(fixture.submits, 0)
        XCTAssertEqual(fixture.rootRequests, 0)
        XCTAssertEqual(fixture.web.url?.path, "/login")
        XCTAssertFalse(fixture.session.hasAttempted(fixture.company))
    }

    private func assertConfirmation(mode: String, target: String) async throws {
        let fixture = try BrowserBookmarkLoginFixture(mode: mode, target: target)
        defer { fixture.close() }
        try await fixture.restoreLogin()
        XCTAssertEqual(fixture.reads, 0, "恢复只检测登录页，不读取账号文件")
        XCTAssertEqual(fixture.submits, 0)
        let finished = fixture.navigation.finishes, version = fixture.session.version(for: fixture.company)
        try fixture.clickBookmark() // 真实 NSButton → bookmarks.visit → controls.visit → open(userInitiated:true)。
        try await fixture.settle()
        XCTAssertEqual(fixture.submits, 1)
        XCTAssertEqual(fixture.reads, 2, "仅元数据和提交时的假凭据读取")
        XCTAssertEqual(fixture.navigation.finishes, finished, "当前登录文档应直接确认，不绕回站点壳")
        XCTAssertEqual(fixture.rootRequests, 0)
        XCTAssertEqual(fixture.session.version(for: fixture.company), version, "书签确认不能 reset 公司次数锁")
        if fixture.submits == 1 {
            try fixture.clickBookmark()
            try await fixture.settle()
            XCTAssertEqual(fixture.submits, 1)
            XCTAssertEqual(fixture.reads, 2)
            XCTAssertEqual(fixture.session.version(for: fixture.company), version)
        }
        XCTAssertFalse(fixture.window.isVisible)
    }
}
#endif
