#if os(macOS)
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacCommandsTests: XCTestCase {
    func testPaletteCommandInvokesPageSearch() async throws {
        let model = AppModel()
        let controller = MacWebController(model: model)
        _ = controller.view
        controller.webView.loadHTMLString("""
            <html><body><script>
            window.tnPalette = function() { document.body.dataset.palette = 'opened'; };
            </script></body></html>
            """, baseURL: nil)
        let loaded = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in model.pageLoaded }, object: nil)
        await fulfillment(of: [loaded], timeout: 10)
        let actions = MacWebActions()
        actions.controller = controller
        actions.openPalette()
        let opened = try await controller.webView.evaluateJavaScript("document.body.dataset.palette") as? String
        XCTAssertEqual(opened, "opened")
    }
}
#endif
