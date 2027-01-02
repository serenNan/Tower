import XCTest
#if os(macOS)
import AppKit
@testable import TowerMac
#else
import UIKit
@testable import TowerMirror
#endif

final class BrowserSymbolTests: XCTestCase {
    func testSystemGlobeProducesPNGMaskUsingCurrentTextColor() throws {
        let css = BrowserSymbol.css
        XCTAssertFalse(css.isEmpty)
        // 服务端 .pill::before{position:absolute;inset:-5px -3px} 是点击热区；图标不能用 ::before，否则继承它而上飘。
        XCTAssertFalse(css.contains("::before"))
        XCTAssertTrue(css.contains(".browserbtn::after,.foldbtn::after{content:\"\";position:static;inset:auto"))
        XCTAssertTrue(css.contains("mask-image:"))
        XCTAssertTrue(css.contains("background-color:currentColor"))
        XCTAssertTrue(css.contains(".browserbtn>svg,.foldbtn>svg{display:none}"))
        let pattern = #"data:image/png;base64,([A-Za-z0-9+/=]+)"#
        let match = try XCTUnwrap(try NSRegularExpression(pattern: pattern)
            .firstMatch(in: css, range: NSRange(css.startIndex..., in: css)))
        let range = try XCTUnwrap(Range(match.range(at: 1), in: css))
        let png = try XCTUnwrap(Data(base64Encoded: String(css[range])))
        XCTAssertEqual(Array(png.prefix(8)), [137, 80, 78, 71, 13, 10, 26, 10])
        #if os(macOS)
        let image = try XCTUnwrap(NSBitmapImageRep(data: png))
        XCTAssertGreaterThan(image.pixelsWide, 0)
        XCTAssertGreaterThan(image.pixelsHigh, 0)
        let alpha = (0..<image.pixelsWide).flatMap { x in
            (0..<image.pixelsHigh).map { image.colorAt(x: x, y: $0)?.alphaComponent ?? 0 }
        }
        XCTAssertTrue(alpha.contains { $0 > 0 })
        XCTAssertTrue(alpha.contains { $0 == 0 })
        #else
        XCTAssertNotNil(UIImage(data: png))
        #endif
    }

    func testFoldButtonVisibilityIsControlledByThePageLayout() {
        let css = BrowserSymbol.css
        XCTAssertFalse(css.isEmpty)
        let override = #"(?:^|[},])\s*\.foldbtn\s*(?:,[^{}]*)?\{[^}]*\bdisplay\s*:"#
        XCTAssertNil(css.range(of: override, options: .regularExpression))
    }

    func testAppInjectedStylesIncludeTheSystemGlobe() {
        XCTAssertFalse(BrowserSymbol.css.isEmpty)
        XCTAssertTrue(WebScripts.css.hasSuffix(BrowserSymbol.css))
    }
}
