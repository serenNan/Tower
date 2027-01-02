#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

/// 唯一假资料、非持久 WebKit 与只绑定回环的临时 HTTP；不会读实际账号或发真实登录 POST。
@MainActor
final class BrowserBookmarkLoginFixture {
    let company = "Fake bookmark company"
    let panel: MacBrowserPanel
    let group: MacBrowserRuntimeGroup
    let runtime: MacBrowserTabRuntime
    let session = TenantLoginSession()
    let navigation: BrowserBookmarkNavigation
    let window: NSWindow
    var foreground = true
    var reads = 0, submits = 0
    var web: WKWebView { runtime.webView }
    var rootRequests: Int { server.rootRequests }
    private let server: BrowserBookmarkHTTPServer
    private let defaults: UserDefaults
    private let suite = "BrowserBookmarkLoginFixture.\(UUID())"
    private var closed = false

    init(mode: String, target: String) throws {
        _ = NSApplication.shared
        server = try BrowserBookmarkHTTPServer(mode: mode)
        defaults = UserDefaults(suiteName: suite)!
        let base = URL(string: "http://127.0.0.1:8090/")!
        let data = try JSONSerialization.data(withJSONObject: [["company": company, "company_field": "fake",
            "login_url": base.absoluteString, "account": "fake-user", "password": "fixture-only"]])
        // 计数器稍后通过闭包转发；所有 readData 均来自本地假 JSON。
        let counters = BrowserBookmarkLoginCounters()
        let accounts = TenantAccounts(defaults: defaults, readData: { counters.reads += 1; return data })
        let login = TenantLogin(accounts: accounts, session: session, evaluate: { web, script, arguments in
            if script == TenantLoginScripts.submit { counters.submits += 1; return false }
            return try await web.callAsyncJavaScript(script, arguments: arguments, in: nil, contentWorld: .page)
        })
        let tenants = TenantStore(defaults: defaults)
        tenants.currentCompany = company
        let bookmark = target.isEmpty ? base : base.appendingPathComponent(target)
        tenants.apply(tenants: [Tenant(company: company, tenant: "fake", sites: [TenantSite(title: "Fixture 8090", url: bookmark)])])
        panel = MacBrowserPanel(store: BrowserStore(defaults: defaults), tenants: tenants,
            tabs: BrowserTabStore(defaults: defaults), history: ChromeHistory(defaults: defaults, readHistory: { [] }))
        panel.accountMetadata = [TenantAccountMetadata(company: company, companyField: "fake", loginURL: base, role: nil)]
        let state = BrowserTabGroup()
        group = MacBrowserRuntimeGroup(company: company, dataStore: .nonPersistent(), state: state)
        runtime = MacBrowserTabRuntime(id: state.selectedID, webView: MacBrowserPanel.makeWebView(dataStore: group.dataStore),
                                      accounts: accounts, login: login)
        group.tabs[state.selectedID] = runtime
        panel.groups[company] = group
        navigation = BrowserBookmarkNavigation(panel: panel)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 700, height: 500),
                          styleMask: .borderless, backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentViewController = panel
        panel.loginForegroundOverride = { [weak self] in self?.foreground == true }
        web.navigationDelegate = navigation
        // 重用生产的 URL KVO 入口；runtime 的 login 注入让提交只记计数，不接触真实账号。
        runtime.observations = [web.observe(\.url) { [weak self] _, _ in
            DispatchQueue.main.async {
                guard let self else { return }
                self.panel.loginURLDidChange(in: self.runtime, group: self.group)
                _ = self.panel.record(self.runtime, in: self.group)
            }
        }]
        counterSnapshot = { (counters.reads, counters.submits) }
        panel.view.layoutSubtreeIfNeeded()
    }

    private var counterSnapshot: () -> (Int, Int) = { (0, 0) }
    private func updateCounters() { (reads, submits) = counterSnapshot() }

    func restoreLogin() async throws {
        runtime.currentNavigation = web.load(URLRequest(url: URL(string: "http://127.0.0.1:8090/login")!))
        try await waitUntil { self.navigation.finishes == 1 && self.runtime.detectedLoginURL == self.web.url }
        updateCounters()
        XCTAssertEqual(runtime.loginIntent, BrowserLoginIntent())
        XCTAssertFalse(session.hasAttempted(company))
    }

    func clickBookmark() throws {
        let button = try XCTUnwrap(panel.controls.bookmarks.subviews.compactMap { $0 as? NSButton }
            .first { $0 !== panel.controls.bookmarks.overflow && $0.title == "Fixture 8090" })
        XCTAssertFalse(button.isHidden)
        button.performClick(nil)
    }

    func settle() async throws {
        try await Task.sleep(nanoseconds: 350_000_000)
        updateCounters()
    }

    func waitUntil(_ condition: () -> Bool) async throws {
        for _ in 0..<200 {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        throw NSError(domain: "FakeBookmarkFixture", code: 1, userInfo: [NSLocalizedDescriptionKey: "Local fake navigation did not settle"])
    }

    func close() {
        guard !closed else { return }
        closed = true
        panel.revokePendingLoginIntents()
        panel.cancelCompanyLogins()
        runtime.close()
        window.close()
        panel.tabStore.flush()
        defaults.removePersistentDomain(forName: suite)
        server.close()
    }
}

@MainActor
private final class BrowserBookmarkLoginCounters { var reads = 0, submits = 0 }

@MainActor
final class BrowserBookmarkNavigation: NSObject, WKNavigationDelegate {
    private weak var panel: MacBrowserPanel?
    private(set) var finishes = 0
    init(panel: MacBrowserPanel) { self.panel = panel }
    func webView(_ web: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let panel else { decisionHandler(.cancel); return }
        panel.webView(web, decidePolicyFor: action, decisionHandler: decisionHandler)
    }
    func webView(_ web: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        guard let panel else { decisionHandler(.cancel); return }
        panel.webView(web, decidePolicyFor: response, decisionHandler: decisionHandler)
    }
    func webView(_ web: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) { panel?.webView(web, didStartProvisionalNavigation: navigation) }
    func webView(_ web: WKWebView, didFinish navigation: WKNavigation!) { panel?.webView(web, didFinish: navigation); finishes += 1 }
    func webView(_ web: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        panel?.webView(web, didFailProvisionalNavigation: navigation, withError: error)
    }
}

final class BrowserBookmarkHTTPServer {
    private let process = Process()
    private let directory = FileManager.default.temporaryDirectory.appendingPathComponent("tower-bookmark-http-\(UUID())")
    var port: Int { (try? String(contentsOf: directory.appendingPathComponent("port.txt"), encoding: .utf8)).flatMap(Int.init) ?? 0 }
    var rootRequests: Int { (try? String(contentsOf: directory.appendingPathComponent("root-count.txt"), encoding: .utf8)).flatMap(Int.init) ?? 0 }
    /// 每个 GET 的路径（按到达顺序），用于断言“有没有真的去服务端加载”。
    var paths: [String] {
        ((try? String(contentsOf: directory.appendingPathComponent("paths.txt"), encoding: .utf8)) ?? "")
            .split(separator: "\n").map(String.init)
    }

    init(mode: String) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let output = Pipe()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        process.arguments = ["python3", "-u", "-c", Self.script, mode]
        process.currentDirectoryURL = directory
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
            guard output.fileHandleForReading.readData(ofLength: 6) == Data("ready\n".utf8) else {
                throw XCTSkip("Local fixture port 8090 is unavailable")
            }
        } catch { close(); throw error }
    }

    deinit { close() }
    func close() {
        if process.isRunning { process.terminate(); process.waitUntilExit() }
        try? FileManager.default.removeItem(at: directory)
    }

    private static let script = #"""
    import sys
    from pathlib import Path
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    mode, roots = sys.argv[1], 0
    count = Path('root-count.txt')
    count.write_text('0')
    paths = Path('paths.txt')
    paths.write_text('')
    form = '<input autocomplete="organization"><input autocomplete="username"><input autocomplete="current-password"><button type="submit">fake</button>'
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            global roots
            if mode == 'path-log':
                with paths.open('a') as f:
                    f.write(self.path + '\n')
            if mode == 'customer-isolation':
                self.send_response(200)
                if self.path.startswith('/login/'):
                    self.send_header('Set-Cookie','account='+self.path.split('/')[-1]+'; Path=/; HttpOnly')
                elif self.path == '/logout':
                    self.send_header('Set-Cookie','account=; Path=/; Max-Age=0; HttpOnly')
                self.send_header('Content-Type','text/html')
                self.send_header('Cache-Control','no-store')
                self.end_headers()
                identity = self.headers.get('Cookie', 'guest')
                self.wfile.write(('<title>'+identity+'</title>').encode())
                return
            if self.path == '/':
                roots += 1
                count.write_text(str(roots))
                if mode == 'redirect':
                    self.send_response(302); self.send_header('Location','/login'); self.end_headers(); return
            body, script = form if self.path == '/login' else 'fake shell', ''
            if mode == 'path-log':
                script = ''
            elif self.path != '/login':
                script = "addEventListener('load',()=>setTimeout(()=>{history.replaceState(null,'','/login');document.body.innerHTML=" + repr(form) + "},80))"
            data = ('<html><head><title>fake demo-docs-tools</title></head><body>' + body + '<script>' + script + '</script></body></html>').encode()
            self.send_response(200); self.send_header('Content-Type','text/html'); self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
        def log_message(self,*args): pass
    server = ThreadingHTTPServer(('127.0.0.1',0 if mode in ('customer-isolation','path-log') else 8090),Handler)
    Path('port.txt').write_text(str(server.server_port))
    print('ready',flush=True)
    server.serve_forever()
    """#
}
#endif
