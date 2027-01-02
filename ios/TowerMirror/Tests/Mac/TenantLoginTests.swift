#if os(macOS)
import XCTest
import JavaScriptCore
import WebKit
@testable import TowerMac

final class TenantLoginTests: XCTestCase {
    let login = URL(string: "https://example.test:8090/")!

    func testURLMatchingRequiresSchemeHostAnd8090Port() {
        XCTAssertTrue(TenantLoginPolicy.matches(URL(string: "https://example.test:8090/login")!, loginURL: login))
        for value in ["https://other.test:8090/login", "https://example.test/login", "http://example.test:8090/login", "file:///login", "https://example.test:8091/login"] {
            XCTAssertFalse(TenantLoginPolicy.matches(URL(string: value)!, loginURL: login), value)
        }
        XCTAssertFalse(TenantLoginPolicy.matches(URL(string: "https://example.test/login")!, loginURL: URL(string: "https://example.test/")!))
    }

    func testLoginRequiresExplicitPathOrCompleteForm() {
        XCTAssertTrue(TenantLoginPolicy.isLoginPage(URL(string: "https://example.test:8090/login")!, hasForm: false))
        XCTAssertTrue(TenantLoginPolicy.isLoginPage(login, hasForm: true))
        XCTAssertFalse(TenantLoginPolicy.isLoginPage(login, hasForm: false))
        XCTAssertFalse(TenantLoginPolicy.isLoginPage(URL(string: "https://example.test:8090/login-help")!, hasForm: false))
    }

    func testSuccessAndFailureClassification() {
        XCTAssertEqual(TenantLoginPolicy.failure(url: URL(string: "https://example.test:8090/login")!, hasForm: false, error: ""), "仍在登录页")
        XCTAssertEqual(TenantLoginPolicy.failure(url: login, hasForm: true, error: ""), "仍在登录页")
        XCTAssertEqual(TenantLoginPolicy.failure(url: login, hasForm: false, error: "账号无效"), "账号无效")
        XCTAssertNil(TenantLoginPolicy.failure(url: login, hasForm: false, error: ""))
    }

    func testSelectorsAndSubmissionUseReactSetterAndArgumentValues() {
        XCTAssertTrue(TenantLoginScripts.probe.contains("autocomplete=organization"))
        XCTAssertTrue(TenantLoginScripts.submit.contains("Object.getOwnPropertyDescriptor"))
        XCTAssertTrue(TenantLoginScripts.submit.contains("dispatchEvent(new Event('input'"))
        XCTAssertTrue(TenantLoginScripts.submit.contains("button[type=submit]"))
        XCTAssertFalse(TenantLoginScripts.submit.contains("fake-secret"))
    }

    func testSubmissionRunsNativeSettersInputEventsAndOneClickWithEmptyCompany() {
        let context = fakeLoginContext()
        context.evaluateScript("function fill(expectedURL, expectedOrigin, companyField, account, secret) {\(TenantLoginScripts.submit)}")
        let result = context.objectForKeyedSubscript("fill")?.call(withArguments: [
            "https://example.test:8090/login", "https://example.test:8090", "", "fake-user", "fake-secret",
        ])
        XCTAssertNil(context.exception)
        XCTAssertEqual(result?.toBool(), true)
        XCTAssertEqual(context.evaluateScript("organization.nativeValue")?.toString(), "")
        XCTAssertEqual(context.evaluateScript("username.nativeValue")?.toString(), "fake-user")
        XCTAssertEqual(context.evaluateScript("password.nativeValue")?.toString(), "fake-secret")
        XCTAssertEqual(context.evaluateScript("events.length")?.toInt32(), 3)
        XCTAssertEqual(context.evaluateScript("events.every(e => e.type === 'input' && e.bubbles)")?.toBool(), true)
        XCTAssertEqual(context.evaluateScript("clicks")?.toInt32(), 1)
    }

    func testSubmissionRefusesURLOrOriginChangesBeforeTouchingInputs() {
        for (url, origin) in [("https://example.test:8090/other", "https://example.test:8090"),
                              ("https://example.test:8090/login", "https://other.test:8090")] {
            let context = fakeLoginContext()
            context.evaluateScript("function fill(expectedURL, expectedOrigin, companyField, account, secret) {\(TenantLoginScripts.submit)}")
            let result = context.objectForKeyedSubscript("fill")?.call(withArguments: [url, origin, "fake-company", "fake-user", "fake-secret"])
            XCTAssertNil(context.exception)
            XCTAssertEqual(result?.toBool(), false)
            XCTAssertEqual(context.evaluateScript("events.length")?.toInt32(), 0)
            XCTAssertEqual(context.evaluateScript("clicks")?.toInt32(), 0)
            XCTAssertEqual(context.evaluateScript("password.nativeValue === undefined")?.toBool(), true)
        }
    }

    func testHiddenDocumentCannotFillOrClick() {
        let context = fakeLoginContext()
        context.evaluateScript("document.visibilityState = 'hidden';function fill(expectedURL, expectedOrigin, companyField, account, secret) {\(TenantLoginScripts.submit)}")
        let result = context.objectForKeyedSubscript("fill")?.call(withArguments: [
            "https://example.test:8090/login", "https://example.test:8090", "fake", "fake-user", "fake-secret",
        ])
        XCTAssertEqual(result?.toBool(), false)
        XCTAssertEqual(context.evaluateScript("events.length")?.toInt32(), 0)
        XCTAssertEqual(context.evaluateScript("clicks")?.toInt32(), 0)
    }

    private func fakeLoginContext() -> JSContext {
        let context = JSContext()!
        context.evaluateScript("""
        var events = [], clicks = 0;
        function HTMLInputElement() {}
        Object.defineProperty(HTMLInputElement.prototype, 'value', {set: function(v) {this.nativeValue = v;}});
        HTMLInputElement.prototype.dispatchEvent = function(e) {events.push(e);};
        function Event(type, options) {this.type = type; this.bubbles = options.bubbles;}
        var organization = new HTMLInputElement(), username = new HTMLInputElement(), password = new HTMLInputElement();
        var button = {disabled: false, click: function() {clicks++;}};
        var elements = {'input[autocomplete=organization]': organization, 'input[autocomplete=username]': username,
                        'input[autocomplete=current-password]': password, 'button[type=submit]': button};
        var document = {visibilityState: 'visible', querySelector: function(s) {return elements[s];}};
        var location = {href: 'https://example.test:8090/login', origin: 'https://example.test:8090'};
        """)
        return context
    }

    func testMetadataNeverDecodesPasswordAndPreservesIndexOrder() throws {
        let data = Data(#"[{"account":"fake-first","company":"Example","company_field":"","login_url":"https://example.test:8090/","password":{"ignored":true}},{"account":"fake-second","company":"Example","company_field":"b","login_url":"https://example.test:8090/","role":"Admin","password":"fake-secret"}]"#.utf8)
        let values = try TenantAccountMetadata.parse(data)
        XCTAssertEqual(values.map(\.index), [0, 1])
        XCTAssertEqual(values[0].companyField, "")
        XCTAssertEqual(values[1].displayName, "Admin（账号 2）")
        let selected = try TenantAccounts.decodeCredential(from: data, for: values[1])
        XCTAssertEqual(selected.account, "fake-second")
        XCTAssertEqual(selected.password, "fake-secret")
        XCTAssertEqual(selected.companyField, "b")
    }

    /// 会话 AI 不许把用户选定的账号文件传给网页：换个名字、换个写法，都是同一个文件。
    func testRecognizesTheChosenAccountFileUnderAnyName() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let files = ["账号.json", "别的.json", "换了名字.txt", "没有.json"].map(folder.appendingPathComponent)
        for file in files.prefix(2) { try Data("[]".utf8).write(to: file) }
        try FileManager.default.linkItem(at: files[0], to: files[2])
        let suite = "TenantLoginTests.\(UUID())", defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let accounts = TenantAccounts(defaults: defaults)
        XCTAssertEqual(files.map { accounts.owns($0.path) }, [false, false, false, false], "还没选过账号文件")
        try accounts.file.save(files[0])
        XCTAssertEqual(files.map { accounts.owns($0.path) }, [true, false, true, false])
    }

    @MainActor
    func testAppSessionClaimsCompanyOnceAcrossLoginControllersUntilRetry() {
        let session = TenantLoginSession()
        XCTAssertTrue(session.claim("Example A"))
        XCTAssertFalse(session.claim("Example A"))
        XCTAssertTrue(session.claim("Example B"))
        session.set(.failed("Fake failure"), for: "Example A")
        let accounts = TenantAccounts()
        XCTAssertEqual(TenantLogin(accounts: accounts, session: session).state(for: "Example A"), .failed("Fake failure"))
        let version = session.version(for: "Example A")
        session.reset("Example A")
        XCTAssertNotEqual(session.version(for: "Example A"), version)
        XCTAssertTrue(session.claim("Example A"))
        XCTAssertEqual(session.state(for: "Example A"), .idle)
    }

    @MainActor
    func testOnlyClaimOwnerCanFailOrCancelTheSharedAttempt() {
        let session = TenantLoginSession()
        let a = UUID(), b = UUID()
        XCTAssertTrue(session.claim("Example", owner: a))
        session.set(.submitting, for: "Example")
        XCTAssertFalse(session.claim("Example", owner: b))
        XCTAssertTrue(session.owns("Example", owner: a))
        XCTAssertFalse(session.owns("Example", owner: b))
        session.reset("Example")
        XCTAssertFalse(session.owns("Example", owner: a))
        XCTAssertTrue(session.claim("Example", owner: b))
        XCTAssertTrue(session.owns("Example", owner: b))
    }

    @MainActor
    func testRejectedSubmissionRetainsAttemptAndBlocksFurtherAutomaticLogin() {
        let session = TenantLoginSession(), owner = UUID()
        let defaults = UserDefaults(suiteName: "RejectedTenantLoginTests.\(UUID())")!
        let controller = TenantLogin(accounts: TenantAccounts(defaults: defaults), session: session, owner: owner)
        XCTAssertTrue(session.claim("Example", owner: owner))
        session.set(.submitting, for: "Example")
        XCTAssertFalse(controller.handleSubmissionResult(false, company: "Example"))
        XCTAssertTrue(session.hasAttempted("Example"))
        XCTAssertEqual(controller.state(for: "Example"), .failed("Example 8090 登录失败：登录表单不可提交，已停止自动登录"))
        let webView = WKWebView()
        controller.attempt(in: webView, company: "Example", accountIndex: 0)
        XCTAssertTrue(session.hasAttempted("Example"))
        XCTAssertFalse(session.claim("Example", owner: UUID()))
        XCTAssertEqual(controller.state(for: "Example"), .failed("Example 8090 登录失败：登录表单不可提交，已停止自动登录"))
    }
}
#endif
