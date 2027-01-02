#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

/// 主题通道的纯逻辑：信任判定（谁能改主题）与 CSS 颜色解析（token 怎么变 NSColor）。
/// 不建窗口、不启 webview；渲染效果在 browser-toolbar-check harness 里验。
final class MacBrowserThemeTests: XCTestCase {
    private let server = URL(string: "http://127.0.0.1:8792")!

    private func trust(_ source: String, current: String = "http://127.0.0.1:8792/s/p1", main: Bool = true) -> Bool {
        MirrorThemeTrust.allows(isMainFrame: main, source: URL(string: source),
                                current: URL(string: current), servers: [server])
    }

    // MARK: 信任判定

    func testTrustAcceptsMainFrameMirrorPages() {
        XCTAssertTrue(trust("http://127.0.0.1:8792/"))
        XCTAssertTrue(trust("http://127.0.0.1:8792/s/p1"))
        XCTAssertTrue(trust("http://127.0.0.1:8792/issues"))
        XCTAssertTrue(trust("http://127.0.0.1:8792/task/12"))
    }

    func testTrustRejectsSubframeAndForeignOrigins() {
        XCTAssertFalse(trust("http://127.0.0.1:8792/s/p1", main: false), "子框架")
        XCTAssertFalse(trust("https://127.0.0.1:8792/s/p1"), "scheme 不同")
        XCTAssertFalse(trust("http://evil.test:8792/s/p1"), "host 不同")
        XCTAssertFalse(trust("http://127.0.0.1:9999/s/p1"), "port 不同")
        XCTAssertFalse(trust("http://127.0.0.1:8792/s/p1", current: "http://127.0.0.1:9999/s/p1"), "与当前页不同源")
        XCTAssertFalse(trust("http://127.0.0.1:8792/s/p1", current: "https://127.0.0.1:8792/s/p1"), "当前页 scheme 不同")
    }

    func testTrustRejectsNonMirrorPath() {
        XCTAssertFalse(trust("http://127.0.0.1:8792/evil"), "未知首段")
        XCTAssertFalse(trust("http://127.0.0.1:8792/sx/p1"), "前缀相似但非镜像段")
    }

    // MARK: 颜色解析

    private func rgba(_ css: String) -> [CGFloat]? {
        guard let c = ThemeColor.parse(css)?.usingColorSpace(.sRGB) else { return nil }
        return [c.redComponent, c.greenComponent, c.blueComponent, c.alphaComponent]
    }

    private func assertColor(_ css: String, _ expected: [CGFloat], accuracy: CGFloat = 0.01,
                             file: StaticString = #filePath, line: UInt = #line) {
        guard let actual = rgba(css) else { return XCTFail("解析失败：\(css)", file: file, line: line) }
        for (a, e) in zip(actual, expected) {
            XCTAssertEqual(a, e, accuracy: accuracy, "\(css) 通道不符 \(actual)", file: file, line: line)
        }
    }

    func testParsesHexForms() {
        assertColor("#fff", [1, 1, 1, 1])
        assertColor("#a277ff", [162 / 255, 119 / 255, 1, 1])
        assertColor("#a277ff88", [162 / 255, 119 / 255, 1, 136 / 255])
        assertColor("#15141b00", [21 / 255, 20 / 255, 27 / 255, 0], accuracy: 0.002)
    }

    func testParsesRGBAndHSL() {
        assertColor("rgb(255,0,0)", [1, 0, 0, 1])
        assertColor("rgb(50%,0%,0%)", [0.5, 0, 0, 1])
        assertColor("rgba(162,119,255,0.18)", [162 / 255, 119 / 255, 1, 0.18], accuracy: 0.002)
        assertColor("hsl(0 100% 50%)", [1, 0, 0, 1])
        assertColor("hsla(262,100%,73%,0.5)", [0.659, 0.459, 1, 0.5], accuracy: 0.005)
        assertColor("hsl(120 50% 50%)", [0.25, 0.75, 0.25, 1], accuracy: 0.005)
        assertColor("rgb(162 119 255 / 18%)", [162 / 255, 119 / 255, 1, 0.18], accuracy: 0.002)
    }

    func testAlphaNeverDropped() {
        XCTAssertEqual(rgba("rgba(0,0,0,0)")?.last, 0)
        XCTAssertEqual(rgba("#00000000")?.last, 0)
        XCTAssertEqual(rgba("rgba(0,0,0,1.5)")?.last, 1, "超界收敛到 1")
        XCTAssertEqual(rgba("rgba(0,0,0,-1)")?.last, 0, "负值收敛到 0")
    }

    /// 旧实现走 HTML 渲染器，这几条都会「成功」返回黑色或透明，主题会被判为有效而铺错色。
    func testRejectsInvalidInsteadOfRenderingBlack() {
        for css in ["rgb(999,0,0)", "rgb(-5,0,0)", "hsl(120 0.5 0.5)", "1", "-webkit-link",
                    "bogus", "", "transparent", "initial", "inherit", "currentcolor",
                    "#ff", "#fffff", "#GGG", "rgb(1,2)", "rgb(1 2 3 / 4 / 5)", "color-mix(in srgb, #fff, #000)"] {
            XCTAssertNil(ThemeColor.parse(css), "应拒绝：\(css)")
        }
    }

    // MARK: payload 解码

    private func payload(tokens: [String: Any], scheme: String = "dark") -> [String: Any] {
        ["type": "theme", "scheme": scheme, "skin": "default", "palette": "aura", "tokens": tokens]
    }

    func testDecodeKeepsPayloadAlpha() {
        let decoded = ThemeTokens.decode(payload(tokens: ["bg": "#15141b", "acc": "rgba(162,119,255,0.18)"]),
                                         systemScheme: .light)
        XCTAssertEqual(decoded?.scheme, .dark)
        XCTAssertEqual(decoded?.bg.usingColorSpace(.sRGB).map { ($0.redComponent * 255).rounded() }, 21)
        XCTAssertEqual(decoded?.accent.usingColorSpace(.sRGB)?.alphaComponent ?? 0, 0.18, accuracy: 0.002)
    }

    func testDecodeFallsBackPerFieldToSameScheme() {
        let decoded = ThemeTokens.decode(payload(tokens: ["bg": "#15141b", "line": "bogus"]), systemScheme: .light)
        XCTAssertEqual(decoded?.line, ThemeColors.fallback(.dark).line, "不能沿用系统亮色基线")
    }

    func testDecodeRejectsWholeMessage() {
        XCTAssertNil(ThemeTokens.decode(payload(tokens: ["bg": "#fff"], scheme: "sepia"), systemScheme: .light))
        XCTAssertNil(ThemeTokens.decode(["type": "theme", "tokens": ["bg": "#fff"]], systemScheme: .light))
        XCTAssertNil(ThemeTokens.decode(["type": "theme", "scheme": "dark"], systemScheme: .light))
        XCTAssertNil(ThemeTokens.decode(payload(tokens: [:]), systemScheme: .light))
        XCTAssertNil(ThemeTokens.decode(payload(tokens: ["bg": "", "fg": "bogus"]), systemScheme: .light))
    }

    func testFallbackTablesAreDistinct() {
        let light = ThemeColors.fallback(.light)
        let dark = ThemeColors.fallback(.dark)
        XCTAssertNotEqual(light.bg, dark.bg)
        XCTAssertNotEqual(light.fg, light.bg)
        XCTAssertNotEqual(dark.fg, dark.bg)
    }
}
#endif
