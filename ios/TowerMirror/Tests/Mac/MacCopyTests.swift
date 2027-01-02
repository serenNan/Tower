#if os(macOS)
import AppKit
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacCopyTests: XCTestCase {
    func testTrustedCopyWritesTextAcknowledgesAndRejectsOversizeWithoutChangingPasteboard() async throws {
        let model = AppModel()
        let controller = MacWebController(model: model)
        controller.base = URL(string: "http://127.0.0.1:8792")!
        let pasteboard = NSPasteboard.withUniqueName()
        defer { pasteboard.releaseGlobally() }
        controller.pasteboard = pasteboard  // 不碰用户的系统剪贴板。
        _ = controller.view
        controller.webView.loadHTMLString("<html><body>复制桥测试</body></html>", baseURL: controller.base)
        let loaded = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in model.pageLoaded }, object: nil)
        await fulfillment(of: [loaded], timeout: 10)
        let request = """
        return await new Promise(resolve => {
            window.tnCopyResult = (id, ok) => resolve({id, ok});
            window.webkit.messageHandlers.tower.postMessage(body);
            setTimeout(() => resolve({error: '未收到复制回执'}), 3000);
        });
        """
        let text = "中文、emoji 🗼\n第二行"
        let result = try await controller.webView.callAsyncJavaScript(request,
            arguments: ["body": ["type": "copy", "id": "valid", "text": text]],
            contentWorld: .page) as? [String: Any]
        XCTAssertEqual(result?["id"] as? String, "valid")
        XCTAssertEqual(result?["ok"] as? Bool, true)
        XCTAssertEqual(pasteboard.string(forType: .string), text)
        let rejected = try await controller.webView.callAsyncJavaScript(request,
            arguments: ["body": ["type": "copy", "id": "oversize", "text": String(repeating: "a", count: 200 * 1024 + 1)]],
            contentWorld: .page) as? [String: Any]
        XCTAssertEqual(rejected?["ok"] as? Bool, false)
        XCTAssertEqual(pasteboard.string(forType: .string), text)
    }
}
#endif
