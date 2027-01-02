#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class TenantLoginErrorProbeTests: XCTestCase {
    private let loginURL = URL(string: "https://example.test:8090/login")!

    func testVisibleAuthFormErrorUsesBusinessMessage() async throws {
        let web = try await page(error: "<p class='err'>用户名或密码错误</p>")
        let result = try await probe(web)
        XCTAssertEqual(result["error"] as? String, "用户名或密码错误")
        XCTAssertEqual(result["hasForm"] as? Bool, true)
    }

    func testHiddenAndOutsideAuthFormErrorsAreIgnored() async throws {
        let web = try await page(error: "<p class='err' hidden>隐藏错误</p>",
                                 outside: "<p class='err'>容器外错误</p>")
        let result = try await probe(web)
        XCTAssertEqual(result["error"] as? String, "")
    }

    func testProbeNeverReadsInputValuesOrFormControlTextContent() async throws {
        let web = try await page(error: """
        <p class='err'>用户名或密码错误</p>
        <input role='alert' class='err'><textarea data-login-error></textarea><select class='error-message'></select>
        """)
        _ = try await web.evaluateJavaScript("""
        window.valueReads = 0; window.textReads = 0;
        for (const el of document.querySelectorAll('input,textarea,select')) {
            Object.defineProperty(el, 'value', {get() {window.valueReads++; throw Error('Forbidden value read');}});
            Object.defineProperty(el, 'textContent', {get() {window.textReads++; throw Error('Forbidden control text read');}});
        }
        true;
        """)
        let result = try await probe(web)
        XCTAssertEqual(result["error"] as? String, "用户名或密码错误")
        let counts = try await web.evaluateJavaScript("[window.valueReads,window.textReads]") as? [Int]
        XCTAssertEqual(counts, [0, 0])
    }

    func testFailedLoginReportsRealProbeMessageAfterResultCheck() async throws {
        let web = try await page(error: "<p class='err'>用户名或密码错误</p>")
        let session = TenantLoginSession()
        var submits = 0, probes = 0
        let login = TenantLogin(accounts: TenantAccounts(readData: { self.fakeData }), session: session,
            evaluate: { web, script, arguments in
                if script == TenantLoginScripts.submit { submits += 1; return true }
                probes += 1
                return try await web.callAsyncJavaScript(script, arguments: arguments, in: nil, contentWorld: .page)
            })
        defer { login.cancel() }
        let failed = expectation(description: "Fake business failure after the normal four-second result check")
        login.onChange = { if case .failed = login.state(for: "测试公司") { failed.fulfill() } }
        XCTAssertEqual(web.url, loginURL)
        login.attempt(in: web, company: "测试公司", accountIndex: 0, isAuthorized: { true })
        await fulfillment(of: [failed], timeout: 8)
        XCTAssertEqual(submits, 1)
        XCTAssertEqual(probes, 2)
        XCTAssertTrue(login.hasAttempted("测试公司"))
        XCTAssertEqual(login.state(for: "测试公司"),
                       .failed("测试公司 8090 登录失败：用户名或密码错误，已停止自动登录"))
    }

    private func probe(_ web: WKWebView) async throws -> [String: Any] {
        let result = try await web.callAsyncJavaScript(TenantLoginScripts.probe, arguments: [:],
                                                     in: nil, contentWorld: .page)
        return try XCTUnwrap(result as? [String: Any])
    }

    private func page(error: String, outside: String = "") async throws -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 800, height: 600), configuration: configuration)
        web.loadHTMLString("""
        <!doctype html><meta charset='utf-8'>
        <div class='auth'><form onsubmit='return false'>
        <input autocomplete='organization'><input autocomplete='username'>
        <input autocomplete='current-password' type='password'><button type='submit'>登录</button>
        \(error)</form></div>\(outside)<div id='fixture-ready'></div>
        """, baseURL: loginURL)
        for _ in 0..<150 {
            if (try? await web.evaluateJavaScript("!!document.getElementById('fixture-ready')")) as? Bool == true {
                return web
            }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        throw NSError(domain: "LocalFakeLoginPage", code: 1)
    }

    private var fakeData: Data {
        Data(#"[{"company":"测试公司","company_field":"","login_url":"https://example.test:8090/login","account":"fake-user","password":"fake-secret"}]"#.utf8)
    }
}
#endif
