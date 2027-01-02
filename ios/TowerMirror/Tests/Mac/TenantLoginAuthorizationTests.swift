#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class TenantLoginAuthorizationTests: XCTestCase {
    func testMissingAuthorizationReadsNothingAndClaimsNothing() {
        var reads = 0, evaluations = 0
        let session = TenantLoginSession()
        let login = TenantLogin(accounts: TenantAccounts(readData: { reads += 1; return self.fakeData }), session: session,
            evaluate: { _, _, _ in evaluations += 1; return nil })
        login.attempt(in: fakeWeb(), company: "Example", accountIndex: 0)
        XCTAssertEqual(reads, 0)
        XCTAssertEqual(evaluations, 0)
        XCTAssertFalse(login.hasAttempted("Example"))
    }

    func testRevokingWhileProbeIsSuspendedDoesNotReadCredentialsOrSubmit() {
        var reads = 0, submissions = 0, authorized = true
        var pending: CheckedContinuation<Any?, Error>?
        let probed = expectation(description: "Probe suspended"), returned = expectation(description: "Probe returned")
        let session = TenantLoginSession(), web = fakeWeb()
        let login = TenantLogin(accounts: TenantAccounts(readData: { reads += 1; return self.fakeData }), session: session,
            evaluate: { _, script, _ in
                if script == TenantLoginScripts.submit { submissions += 1; return true }
                let value = try await withCheckedThrowingContinuation { pending = $0; probed.fulfill() }
                returned.fulfill()
                return value
            })
        defer { login.cancel() }
        login.attempt(in: web, company: "Example", accountIndex: 0, isAuthorized: { authorized })
        wait(for: [probed], timeout: 2)
        authorized = false
        login.cancelPendingAttempt()
        pending?.resume(returning: probe()); pending = nil
        wait(for: [returned], timeout: 2)
        XCTAssertEqual(reads, 1)
        XCTAssertEqual(submissions, 0)
        XCTAssertFalse(session.hasAttempted("Example"))
        XCTAssertEqual(session.state(for: "Example"), .idle)
    }

    func testCredentialReadCanInvalidateAuthorizationBeforeJavaScriptDispatch() {
        var reads = 0, submissions = 0, authorized = true
        let credentialRead = expectation(description: "Fake credential read")
        let session = TenantLoginSession(), web = fakeWeb()
        let accounts = TenantAccounts(readData: {
            reads += 1
            if reads == 2 { authorized = false; credentialRead.fulfill() }
            return self.fakeData
        })
        let login = TenantLogin(accounts: accounts, session: session, evaluate: { _, script, _ in
            if script == TenantLoginScripts.submit { submissions += 1; return true }
            return self.probe()
        })
        defer { login.cancel() }
        login.attempt(in: web, company: "Example", accountIndex: 0, isAuthorized: { authorized })
        wait(for: [credentialRead], timeout: 2)
        XCTAssertEqual(reads, 2)
        XCTAssertEqual(submissions, 0)
        XCTAssertFalse(session.hasAttempted("Example"))
        XCTAssertEqual(session.state(for: "Example"), .idle)
    }

    func testAnotherOwnerClaimingWhileProbingPreventsCredentialRead() {
        var reads = 0, submissions = 0
        let session = TenantLoginSession(), web = fakeWeb(), other = UUID()
        let probed = expectation(description: "Probe suspended"), returned = expectation(description: "Probe returned")
        let forbiddenRead = expectation(description: "No credential read after another owner claims")
        forbiddenRead.isInverted = true
        var pending: CheckedContinuation<Any?, Error>?
        let login = TenantLogin(accounts: TenantAccounts(readData: {
            reads += 1
            if reads > 1 { forbiddenRead.fulfill() }
            return self.fakeData
        }), session: session,
            evaluate: { _, script, _ in
                if script == TenantLoginScripts.submit { submissions += 1; return false }
                let value = try await withCheckedThrowingContinuation { pending = $0; probed.fulfill() }
                returned.fulfill()
                return value
            })
        defer { login.cancel() }
        login.attempt(in: web, company: "Example", accountIndex: 0, isAuthorized: { true })
        wait(for: [probed], timeout: 2)
        XCTAssertTrue(session.claim("Example", owner: other))
        pending?.resume(returning: probe()); pending = nil
        wait(for: [returned, forbiddenRead], timeout: 0.15)
        XCTAssertEqual(reads, 1)
        XCTAssertEqual(submissions, 0)
        XCTAssertTrue(session.owns("Example", owner: other))
    }

    func testMetadataReadInvalidationStopsBeforeProbing() {
        var reads = 0, evaluations = 0, authorized = true
        let session = TenantLoginSession()
        let login = TenantLogin(accounts: TenantAccounts(readData: {
            reads += 1; authorized = false; return self.fakeData
        }), session: session, evaluate: { _, _, _ in evaluations += 1; return self.probe() })
        login.attempt(in: fakeWeb(), company: "Example", accountIndex: 0, isAuthorized: { authorized })
        XCTAssertEqual(reads, 1)
        XCTAssertEqual(evaluations, 0)
        XCTAssertFalse(session.hasAttempted("Example"))
    }

    func testCancellationStopsTheFormRetrySleep() {
        var reads = 0, probes = 0, authorized = true
        let probed = expectation(description: "First empty form probe")
        let session = TenantLoginSession(), web = fakeWeb()
        let login = TenantLogin(accounts: TenantAccounts(readData: { reads += 1; return self.fakeData }), session: session,
            evaluate: { _, _, _ in probes += 1; probed.fulfill(); return self.probe(hasForm: false) })
        defer { login.cancel() }
        login.attempt(in: web, company: "Example", accountIndex: 0, isAuthorized: { authorized })
        wait(for: [probed], timeout: 2)
        authorized = false
        login.cancelPendingAttempt()
        let quiet = expectation(description: "Cancelled retry does not probe again")
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { quiet.fulfill() }
        wait(for: [quiet], timeout: 2)
        XCTAssertEqual(probes, 1)
        XCTAssertEqual(reads, 1)
        XCTAssertFalse(session.hasAttempted("Example"))
    }

    func testSubmittedJavaScriptSurvivesPendingCancellationAndItsOwnRedirect() {
        var pending: CheckedContinuation<Any?, Error>?
        var authorized = true
        let dispatched = expectation(description: "Submit dispatched"), returned = expectation(description: "Submit returned")
        let session = TenantLoginSession(), web = fakeWeb()
        let login = TenantLogin(accounts: TenantAccounts(readData: { self.fakeData }), session: session,
            evaluate: { _, script, _ in
                guard script == TenantLoginScripts.submit else { return self.probe() }
                let value = try await withCheckedThrowingContinuation { pending = $0; dispatched.fulfill() }
                returned.fulfill()
                return value
            })
        defer { login.cancel() }
        login.attempt(in: web, company: "Example", accountIndex: 0, isAuthorized: { authorized })
        wait(for: [dispatched], timeout: 2)
        authorized = false
        web.currentURL = URL(string: "https://example.test:8090/tasks")!
        login.cancelPendingAttempt()
        XCTAssertEqual(session.state(for: "Example"), .submitting)
        pending?.resume(returning: true); pending = nil
        wait(for: [returned], timeout: 2)
        XCTAssertEqual(session.state(for: "Example"), .submitting)
        XCTAssertTrue(login.hasAttempted("Example"))
    }

    func testNewAttemptCannotResetTheCompanyLimitButHumanRetryCan() {
        var reads = 0, evaluations = 0
        let session = TenantLoginSession(), web = fakeWeb()
        XCTAssertTrue(session.claim("Example"))
        let login = TenantLogin(accounts: TenantAccounts(readData: { reads += 1; return self.fakeData }), session: session,
            evaluate: { _, _, _ in evaluations += 1; return nil })
        login.attempt(in: web, company: "Example", accountIndex: 0, isAuthorized: { true })
        XCTAssertEqual(reads, 0)
        XCTAssertEqual(evaluations, 0)
        let version = session.version(for: "Example")
        XCTAssertNil(login.retry(in: web, company: "Example", accountIndex: 0))
        XCTAssertFalse(login.hasAttempted("Example"))
        XCTAssertEqual(session.version(for: "Example"), version + 1)
        XCTAssertEqual(web.requests.last?.path, "/login")
    }

    func testReadOnlyInspectionHasNoAccountIOOrCompanyClaim() async {
        var reads = 0, probes = 0
        let session = TenantLoginSession(), web = fakeWeb()
        let login = TenantLogin(accounts: TenantAccounts(readData: { reads += 1; return self.fakeData }), session: session,
            evaluate: { _, _, _ in probes += 1; return self.probe(href: web.currentURL.absoluteString) })
        let matching = URL(string: "https://example.test:8090/")!
        let loginPage = await login.inspectLoginPage(in: web, loginURL: matching)
        XCTAssertTrue(loginPage)
        XCTAssertEqual(probes, 0)
        web.currentURL = matching
        let formPage = await login.inspectLoginPage(in: web, loginURL: matching)
        XCTAssertTrue(formPage)
        XCTAssertEqual(probes, 1)
        let otherOrigin = await login.inspectLoginPage(in: web, loginURL: URL(string: "https://other.test:8090/")!)
        XCTAssertFalse(otherOrigin)
        XCTAssertEqual(reads, 0)
        XCTAssertFalse(session.hasAttempted("Example"))
    }

    private var fakeData: Data {
        Data(#"[{"account":"fake-user","company":"Example","company_field":"fake","login_url":"https://example.test:8090/","password":"fake-secret"}]"#.utf8)
    }
    private func probe(hasForm: Bool = true, href: String = "https://example.test:8090/login") -> [String: Any] {
        ["hasForm": hasForm, "error": "", "href": href]
    }
    private func fakeWeb() -> LoginAuthorizationWebView {
        _ = NSApplication.shared
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        return LoginAuthorizationWebView(frame: .zero, configuration: configuration)
    }
}

private final class LoginAuthorizationWebView: WKWebView {
    var currentURL = URL(string: "https://example.test:8090/login")!
    var requests: [URL] = []
    override var url: URL? { currentURL }
    override func load(_ request: URLRequest) -> WKNavigation? {
        if let url = request.url { requests.append(url) }
        return nil // 假导航只记录，不发网络请求。
    }
}
#endif
