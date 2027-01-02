import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserLoginIntentTests: XCTestCase {
    private let tabID = UUID(uuidString: "00000000-0000-0000-0000-000000000001")!

    func testOnlyExplicitForegroundActionsIssueAnIntent() {
        for cause in [BrowserLoginIntent.Cause.explicitOpen, .loginButton, .retry] {
            var intent = BrowserLoginIntent()
            XCTAssertTrue(intent.issue(for: context(), cause: cause, isForeground: true))
            XCTAssertNotNil(take(&intent))
            var background = BrowserLoginIntent()
            XCTAssertFalse(background.issue(for: context(), cause: cause, isForeground: false))
            XCTAssertNil(take(&background))
        }
    }

    func testRestoreBackgroundAndAutomaticNavigationNeverIssueAnIntent() {
        for cause in [BrowserLoginIntent.Cause.restoration, .backgroundNavigation, .automaticNavigation] {
            var intent = BrowserLoginIntent()
            XCTAssertFalse(intent.issue(for: context(), cause: cause, isForeground: true))
            XCTAssertNil(take(&intent))
        }
    }

    func testCompanyAccountTabAndNavigationGenerationMustAllMatch() {
        let mismatches = [context(company: "Fake B"), context(account: 2), context(tab: UUID()), context(navigation: 8)]
        for mismatch in mismatches {
            var intent = issued()
            XCTAssertNil(take(&intent, context: mismatch))
        }
    }

    func testTakeIsSingleUseButItsTicketRemainsValidUntilRevoked() throws {
        var intent = issued()
        let ticket = try XCTUnwrap(take(&intent))
        XCTAssertNil(take(&intent))
        XCTAssertTrue(intent.isCurrent(ticket, for: context(), isForeground: true))
        for mismatch in [context(company: "Fake B"), context(account: 2), context(tab: UUID()), context(navigation: 8)] {
            XCTAssertFalse(intent.isCurrent(ticket, for: mismatch, isForeground: true))
        }
        XCTAssertFalse(intent.isCurrent(ticket, for: context(), isForeground: false))
        intent.revoke()
        XCTAssertFalse(intent.isCurrent(ticket, for: context(), isForeground: true))
        XCTAssertNil(take(&intent))
    }

    func testBackgroundTakeCannotConsumeOrKeepAUsableForegroundIntent() {
        var intent = issued()
        XCTAssertNil(take(&intent, foreground: false))
        XCTAssertNil(take(&intent))
    }

    func testSameNavigationRedirectCanReachLoginWithoutReceivingANewIntent() throws {
        var intent = issued()
        XCTAssertNil(take(&intent, loginPage: false))
        XCTAssertFalse(intent.issue(for: context(), cause: .automaticNavigation, isForeground: true))
        let ticket = try XCTUnwrap(take(&intent))
        XCTAssertEqual(ticket.context, context())
        XCTAssertTrue(intent.isCurrent(ticket, for: context(), isForeground: true))
    }

    func testNonLoginCompletionEndsTheIntentAndLaterSPALoginHasNoTicket() throws {
        var intent = issued()
        let ticket = try XCTUnwrap(take(&intent))
        intent.finish(for: context(), isLoginPage: false)
        XCTAssertFalse(intent.isCurrent(ticket, for: context(), isForeground: true))
        XCTAssertNil(take(&intent))
        XCTAssertFalse(intent.issue(for: context(navigation: 8), cause: .automaticNavigation, isForeground: true))
        XCTAssertNil(take(&intent, context: context(navigation: 8)))
    }

    func testLoginCompletionKeepsItsOwnTicketAndStaleCompletionCannotClearANewIntent() throws {
        var intent = issued()
        intent.finish(for: context(), isLoginPage: true)
        let oldTicket = try XCTUnwrap(take(&intent))
        XCTAssertTrue(intent.issue(for: context(navigation: 8), cause: .explicitOpen, isForeground: true))
        intent.finish(for: context(), isLoginPage: false)
        let current = try XCTUnwrap(take(&intent, context: context(navigation: 8)))
        XCTAssertFalse(intent.isCurrent(oldTicket, for: context(), isForeground: true))
        XCTAssertTrue(intent.isCurrent(current, for: context(navigation: 8), isForeground: true))
    }

    func testReissuingSameContextInvalidatesEarlierAsyncSubmissionTicket() throws {
        var intent = issued()
        let first = try XCTUnwrap(take(&intent))
        XCTAssertTrue(intent.issue(for: context(), cause: .loginButton, isForeground: true))
        let replacement = try XCTUnwrap(take(&intent))
        XCTAssertNotEqual(first, replacement)
        XCTAssertFalse(intent.isCurrent(first, for: context(), isForeground: true))
        XCTAssertTrue(intent.isCurrent(replacement, for: context(), isForeground: true))
    }

    func testLoginAndRetryCannotBypassTheCompanyAttemptLock() {
        for cause in [BrowserLoginIntent.Cause.loginButton, .retry] {
            var intent = BrowserLoginIntent()
            XCTAssertTrue(intent.issue(for: context(), cause: cause, isForeground: true))
            XCTAssertNil(take(&intent, hasAttempted: true))
            XCTAssertNil(take(&intent, hasAttempted: false)) // 别处清锁也不能复活这份旧票。
            XCTAssertTrue(intent.issue(for: context(), cause: .retry, isForeground: true))
            XCTAssertNotNil(take(&intent, hasAttempted: false)) // 外部人工 reset 后的新重试。
        }
    }

    private func context(company: String = "Fake A", account: Int = 1, tab: UUID? = nil,
                         navigation: UInt64 = 7) -> BrowserLoginIntent.Context {
        BrowserLoginIntent.Context(company: company, accountIndex: account, tabID: tab ?? tabID,
                                   navigationGeneration: navigation)
    }

    private func issued() -> BrowserLoginIntent {
        var intent = BrowserLoginIntent()
        XCTAssertTrue(intent.issue(for: context(), cause: .explicitOpen, isForeground: true))
        return intent
    }

    private func take(_ intent: inout BrowserLoginIntent, context value: BrowserLoginIntent.Context? = nil,
                      foreground: Bool = true, loginPage: Bool = true, hasAttempted: Bool = false) -> BrowserLoginIntent.Ticket? {
        intent.take(for: value ?? context(), isForeground: foreground, isLoginPage: loginPage, hasAttempted: hasAttempted)
    }
}
