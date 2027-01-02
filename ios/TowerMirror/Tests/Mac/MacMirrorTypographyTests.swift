#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacMirrorTypographyTests: XCTestCase {
    func testBodyFontStaysFixedAcrossBrowserWidthsAndAddressFocus() async throws {
        let configuration = WKWebViewConfiguration()
        configuration.userContentController.addUserScript(MacMirrorTypography.script)
        let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1400, height: 900), configuration: configuration)
        let container = NSView(frame: NSRect(x: 0, y: 0, width: 1881, height: 900))
        let address = NSComboBox(frame: NSRect(x: 1410, y: 860, width: 450, height: 24))
        container.addSubview(web)
        container.addSubview(address)
        let window = NSWindow(contentRect: container.frame, styleMask: .borderless, backing: .buffered, defer: false)
        window.contentView = container
        web.loadHTMLString(Self.page, baseURL: nil)
        try await waitUntilLoaded(web)
        for width in [1400.0, 919.0, 800.0, 1400.0] {
            web.setFrameSize(NSSize(width: width, height: 900))
            let font = try await bodyFont(web)
            XCTAssertEqual(font, "16px")
            XCTAssertTrue(window.makeFirstResponder(address))
            let focusedFont = try await bodyFont(web)
            XCTAssertEqual(focusedFont, "16px")
            XCTAssertEqual(web.pageZoom, 1)
            XCTAssertEqual(web.magnification, 1)
        }
        XCTAssertFalse(window.isVisible)
    }

    func testFontUsesExistingUserScaleWithoutResettingIt() async throws {
        let configuration = WKWebViewConfiguration()
        configuration.userContentController.addUserScript(MacMirrorTypography.script)
        let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1400, height: 900), configuration: configuration)
        web.loadHTMLString(Self.page, baseURL: nil)
        try await waitUntilLoaded(web)
        _ = try await evaluate("document.documentElement.style.setProperty('--ui','1.25')", in: web)
        for width in [1400.0, 919.0, 800.0] {
            web.setFrameSize(NSSize(width: width, height: 900))
            let font = try await bodyFont(web)
            XCTAssertEqual(font, "20px")
            let scale = try await evaluate("getComputedStyle(document.documentElement).getPropertyValue('--ui')", in: web) as? String
            XCTAssertEqual(scale, "1.25")
        }
    }

    private func waitUntilLoaded(_ web: WKWebView) async throws {
        for _ in 0..<100 {
            if try await evaluate("!!document.querySelector('.b')", in: web) as? Bool == true { return }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTFail("Local fake page failed to load")
    }

    private func bodyFont(_ web: WKWebView) async throws -> String? {
        // getComputedStyle 同步刷新样式；隐藏窗口不会产生 requestAnimationFrame。
        try await evaluate("getComputedStyle(document.querySelector('.b')).fontSize", in: web) as? String
    }

    private func evaluate(_ script: String, in web: WKWebView) async throws -> Any? {
        let completed = expectation(description: "Local typography script completed")
        var result: Result<Any?, Error>?
        web.evaluateJavaScript(script) { value, error in
            result = error.map { .failure($0) } ?? .success(value)
            completed.fulfill()
        }
        await fulfillment(of: [completed], timeout: 3)
        return try XCTUnwrap(result).get()
    }

    // 复现现有 ui_theme 与 mirror_ui_scale 的宽度响应，不包含真实会话内容。
    private static let page = """
    <!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
    <style>
    :root{--fz:calc(15px * var(--ui,1))}
    @media(min-width:901px){:root{--fz:calc(clamp(15px,calc(15px + (100vw - 901px) * .0021),17px) * var(--ui,1))}}
    .b{font-size:15px}
    @media(min-width:900px){.b{font-size:var(--fz);line-height:1.65}}
    </style><div class="b">Fake local message</div>
    """
}
#endif
