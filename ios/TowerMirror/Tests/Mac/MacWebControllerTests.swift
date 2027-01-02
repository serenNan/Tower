#if os(macOS)
import XCTest
import WebKit
@testable import TowerMac

@MainActor
final class MacWebControllerTests: XCTestCase {
    private let preferenceKeys = ["tower.browser.width", "tower.browser.urls"]
    private var preferences: [String: Any] = [:]
    private var controllers: [MacWebController] = []

    override func setUp() async throws {
        try await super.setUp()
        for key in preferenceKeys { preferences[key] = UserDefaults.standard.object(forKey: key) }
    }

    override func tearDown() async throws {
        for controller in controllers {
            controller.webView.stopLoading()
            controller.webView.navigationDelegate = nil
            controller.webView.uiDelegate = nil
            controller.browser.webView.stopLoading()
            controller.browser.webView.navigationDelegate = nil
        }
        controllers.removeAll()
        // 先释放控制器，再排空 URL KVO 已排入主队列的弱引用回调。
        await withCheckedContinuation { continuation in
            DispatchQueue.main.async { continuation.resume() }
        }
        for key in preferenceKeys {
            if let value = preferences[key] { UserDefaults.standard.set(value, forKey: key) }
            else { UserDefaults.standard.removeObject(forKey: key) }
        }
        preferences.removeAll()
        try await super.tearDown()
    }

    func testDifferentSchemeAtSameHostAndPortDoesNotReplaceBoard() async throws {
        let controller = await controllerWithDocument()
        let action = try await action("https://127.0.0.1:8792/s/A", in: controller)
        controller.webView(controller.webView, decidePolicyFor: action) { policy in
            XCTAssertEqual(policy, .cancel)
        }
    }

    func testClickedDataAndAboutLinksAreIgnored() async throws {
        let controller = await controllerWithDocument()
        for url in ["data:text/html,hello", "about:blank", "blob:"] {
            let action = try await action(url, in: controller)
            controller.webView(controller.webView, decidePolicyFor: action) { policy in
                XCTAssertEqual(policy, .cancel, url)
            }
        }
    }

    func testSameOriginLinksStayInMainWindowIncludingBlankTarget() async throws {
        let controller = await controllerWithDocument()
        let target = "http://127.0.0.1:8792/s/A"
        for newWindow in [false, true] {
            let action = try await action(target, in: controller, newWindow: newWindow)
            XCTAssertEqual(action.targetFrame == nil, newWindow)
            controller.webView(controller.webView, decidePolicyFor: action) { XCTAssertEqual($0, .allow) }
            if newWindow {
                let main = MacNavigationWebView()
                XCTAssertNil(controller.webView(main, createWebViewWith: main.configuration,
                                                for: action, windowFeatures: WKWindowFeatures()))
                XCTAssertEqual(main.requests, [URL(string: target)!])
            }
            XCTAssertFalse(controller.browserVisible)
        }
        for (origin, target) in [("http://127.0.0.1", "http://127.0.0.1:80/s/A"),
                                 ("https://127.0.0.1", "https://127.0.0.1:443/s/A")] {
            let action = try await action(target, in: controller)
            controller.base = URL(string: origin)!
            controller.webView(controller.webView, decidePolicyFor: action) { XCTAssertEqual($0, .allow) }
        }
    }

    func testExternalHTTPLinksOpenInsideBrowserForBothTargets() async throws {
        let controller = await controllerWithDocument()
        controller.setBrowserVisible(true)
        let blocker = MacNavigationCapture()
        controller.browser.webView.navigationDelegate = blocker
        let original = controller.webView.url
        var expected: [URL] = []
        for target in ["https://example.com/", "http://127.0.0.1:8097/", "https://127.0.0.1:8792/"] {
            for newWindow in [false, true] {
                let action = try await action(target, in: controller, newWindow: newWindow)
                controller.webView(controller.webView, decidePolicyFor: action) { XCTAssertEqual($0, .cancel) }
                expected.append(URL(string: target)!)
                let opened = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
                    blocker.requests.count == expected.count
                }, object: nil)
                await fulfillment(of: [opened], timeout: 5)
                XCTAssertEqual(blocker.requests, expected)
                XCTAssertEqual(controller.webView.url, original)
                XCTAssertTrue(controller.browserVisible)
            }
        }
    }

    func testPopupDelegateOpensExternalHTTPInsideBrowser() async throws {
        let controller = await controllerWithDocument()
        controller.setBrowserVisible(true)
        let blocker = MacNavigationCapture()
        controller.browser.webView.navigationDelegate = blocker
        let action = try await action("http://127.0.0.1:8097/", in: controller, newWindow: true)
        let main = MacNavigationWebView()
        XCTAssertNil(controller.webView(main, createWebViewWith: main.configuration,
                                        for: action, windowFeatures: WKWindowFeatures()))
        await fulfillment(of: [blocker.captured], timeout: 5)
        XCTAssertEqual(blocker.requests, [URL(string: "http://127.0.0.1:8097/")!])
        XCTAssertTrue(main.requests.isEmpty)
    }

    func testNonHTTPLinksNeverLoadMainOrPopupWindows() async throws {
        let controller = await controllerWithDocument()
        for target in ["about:blank", "data:text/html,test", "blob:"] {
            for newWindow in [false, true] {
                let action = try await action(target, in: controller, newWindow: newWindow)
                controller.webView(controller.webView, decidePolicyFor: action) { XCTAssertEqual($0, .cancel, target) }
                let main = MacNavigationWebView()
                XCTAssertNil(controller.webView(main, createWebViewWith: main.configuration,
                                                for: action, windowFeatures: WKWindowFeatures()))
                XCTAssertTrue(main.requests.isEmpty, target)
                XCTAssertFalse(controller.browserVisible, target)
            }
        }
    }

    func testNonWebSchemesAreIgnoredEvenDuringInitialization() {
        let controller = MacWebController(model: AppModel())
        for target in ["mailto:a@example.com", "tel:123", "file:///private/tmp/link-test",
                       "towermirror://s/A", "data:text/html,test", "blob:https://example.com/id", "about:config"] {
            let url = URL(string: target)!
            XCTAssertFalse(controller.allowsNavigation(to: url), target)
            XCTAssertFalse(controller.allowsNavigation(to: url, initializingDocument: true), target)
        }
        let blank = URL(string: "about:blank")!
        XCTAssertFalse(controller.allowsNavigation(to: blank))
        XCTAssertTrue(controller.allowsNavigation(to: blank, initializingDocument: true))
    }

    func testRealBlankTargetClickOpensBrowserOnce() async throws {
        let controller = await controllerWithDocument()
        controller.setBrowserVisible(true)
        let blocker = MacNavigationCapture()
        controller.browser.webView.navigationDelegate = blocker
        let original = controller.webView.url
        _ = try await controller.webView.evaluateJavaScript("""
            (() => { const a = document.getElementById('link'); a.href = 'http://127.0.0.1:8097/';
            a.target = '_blank'; a.click(); return true; })();
            """)
        await fulfillment(of: [blocker.captured], timeout: 5)
        XCTAssertEqual(blocker.requests, [URL(string: "http://127.0.0.1:8097/")!])
        XCTAssertEqual(controller.webView.url, original)
    }

    private func controllerWithDocument() async -> MacWebController {
        let controller = MacWebController(model: AppModel())
        controllers.append(controller)
        controller.base = URL(string: "http://127.0.0.1:8792")!
        _ = controller.view
        let session = controller.base!.appendingPathComponent("s/LinkTest-\(UUID())")
        controller.webView.loadHTMLString("<a id='link'>test link</a>", baseURL: session)
        let loaded = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in controller.model.pageLoaded }, object: nil)
        await fulfillment(of: [loaded], timeout: 10)
        return controller
    }

    private func action(_ url: String, in controller: MacWebController,
                        newWindow: Bool = false) async throws -> WKNavigationAction {
        let capture = MacNavigationCapture()
        controller.webView.navigationDelegate = capture
        defer { controller.webView.navigationDelegate = controller }
        let href = String(data: try JSONSerialization.data(withJSONObject: url, options: .fragmentsAllowed), encoding: .utf8)!
        let destination = url == "blob:" ? "URL.createObjectURL(new Blob(['test'], {type:'text/html'}))" : href
        _ = try await controller.webView.evaluateJavaScript("""
            (() => { const a = document.getElementById('link'); a.href = \(destination);
            a.target = '\(newWindow ? "_blank" : "_self")'; a.click(); return true; })();
            """)
        await fulfillment(of: [capture.captured], timeout: 5)
        return try XCTUnwrap(capture.action)
    }

    func testBrowserBridgeIsConnected() {
        let controller = MacWebController(model: AppModel())
        XCTAssertNotNil(controller.bridge.onBrowser)
    }

    func testCopyBridgeAndDeepLinkRegistrationAreConnected() {
        let controller = MacWebController(model: AppModel())
        XCTAssertNotNil(controller.bridge.onCopy)
        let types = Bundle.main.object(forInfoDictionaryKey: "CFBundleURLTypes") as? [[String: Any]] ?? []
        XCTAssertTrue(types.contains { ($0["CFBundleURLSchemes"] as? [String])?.contains("towermirror") == true })
    }

    func testFileInputsHaveNativeOpenPanelDelegates() {
        let selector = NSSelectorFromString("webView:runOpenPanelWithParameters:initiatedByFrame:completionHandler:")
        XCTAssertTrue(MacWebController(model: AppModel()).responds(to: selector))
        XCTAssertTrue(MacBrowserPanel(store: BrowserStore()).responds(to: selector))
    }

    func testExternalSessionFilePathStillOpensInBrowser() async throws {
        let controller = await controllerWithDocument()
        controller.setBrowserVisible(true)
        let blocker = MacNavigationCapture()
        controller.browser.webView.navigationDelegate = blocker
        let target = "http://127.0.0.1:8097/session-file/external"
        _ = try await controller.webView.evaluateJavaScript("""
            const external = document.getElementById('link'); external.href = '\(target)'; external.click(); true
            """)
        await fulfillment(of: [blocker.captured], timeout: 5)
        XCTAssertEqual(blocker.requests, [URL(string: target)!])
    }

    func testSignedAttachmentClickCancelsPageNavigation() async throws {
        let controller = await controllerWithDocument()
        let signature = String(repeating: "a", count: 64)
        for suffix in ["archive.zip", "voice.m4a", "unknown", "report.xlsx?share=1"] {
            let target = "/session-file/\(signature)/uploads/\(suffix)"
            let click = try await action(target, in: controller)
            controller.webView(controller.webView, decidePolicyFor: click) { policy in
                XCTAssertEqual(policy, .cancel, suffix)
            }
        }
    }

    func testTrustedSettingsBridgeOpensSettings() async throws {
        let model = AppModel()
        let controller = MacWebController(model: model)
        controller.base = URL(string: "http://127.0.0.1:8792")!
        _ = controller.view
        controller.webView.loadHTMLString("<html><body>设置桥测试</body></html>", baseURL: controller.base)
        let loaded = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in model.pageLoaded }, object: nil)
        await fulfillment(of: [loaded], timeout: 10)
        let registered = try await controller.webView.evaluateJavaScript("!!window.webkit?.messageHandlers?.tower") as? Bool
        XCTAssertEqual(registered, true)
        guard registered == true else { return }
        _ = try await controller.webView.evaluateJavaScript("window.webkit.messageHandlers.tower.postMessage({type:'settings'}); true")
        let opened = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in model.showSettings }, object: nil)
        await fulfillment(of: [opened], timeout: 3)
    }

    func testLoadedDocumentStopsInitialSpinnerAndMarksPageLoaded() async {
        let model = AppModel()
        let controller = MacWebController(model: model)
        _ = controller.view
        XCTAssertFalse(model.pageLoaded)
        controller.webView.loadHTMLString("<html><body><textarea>AX fixture</textarea></body></html>", baseURL: nil)
        let loaded = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in model.pageLoaded }, object: nil)
        await fulfillment(of: [loaded], timeout: 10)
        XCTAssertTrue(controller.spinner.isHidden)
        XCTAssertTrue(controller.progressBar.isHidden)
    }

    func testCancelledOrInterruptedNavigationDoesNotDisconnect() {
        let model = AppModel()
        let controller = MacWebController(model: model)
        _ = controller.view
        model.state = .online
        for error in [NSError(domain: NSURLErrorDomain, code: NSURLErrorCancelled),
                      NSError(domain: "WebKitErrorDomain", code: 102)] {
            controller.webView(controller.webView, didFailProvisionalNavigation: nil, withError: error)
            XCTAssertEqual(model.state, .online)
        }
    }

    func testInitialLoadFailureDisconnectsAndHidesLoadingOverlays() {
        let model = AppModel()
        let controller = MacWebController(model: model)
        _ = controller.view
        model.state = .online
        controller.webView(controller.webView, didFailProvisionalNavigation: nil,
                           withError: NSError(domain: NSURLErrorDomain, code: NSURLErrorCannotConnectToHost))
        XCTAssertEqual(model.state, .offline)
        XCTAssertTrue(controller.spinner.isHidden)
        XCTAssertTrue(controller.progressBar.isHidden)
    }
}

@MainActor
private final class MacNavigationCapture: NSObject, WKNavigationDelegate {
    let captured = XCTestExpectation(description: "captured real link action")
    var action: WKNavigationAction?
    var requests: [URL] = []

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        self.action = action
        if let url = action.request.url { requests.append(url) }
        decisionHandler(.cancel)
        if requests.count == 1 { captured.fulfill() }
    }
}

@MainActor
private final class MacNavigationWebView: WKWebView {
    var requests: [URL] = []
    override func load(_ request: URLRequest) -> WKNavigation? {
        if let url = request.url { requests.append(url) }
        return nil
    }
}
#endif
