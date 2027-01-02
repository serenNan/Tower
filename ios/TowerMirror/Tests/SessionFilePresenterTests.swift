#if os(iOS)
import XCTest
import QuickLook
import Network
@testable import TowerMirror

@MainActor
private final class FileTestHost: UIViewController {
    var shown: UIViewController?
    override func present(_ controller: UIViewController, animated: Bool, completion: (() -> Void)? = nil) {
        shown = controller
        super.present(controller, animated: false, completion: completion)
    }
}

@MainActor
final class SessionFilePresenterTests: XCTestCase {
    func testConversationPaths() {
        for (path, allowed) in [("/s/p", true), ("/s/p/a/sub", true), ("/s/p/img/id/0", false), ("/docs/r", false)] {
            XCTAssertEqual(SessionFilePresenter.isConversation(URL(string: "https://tower.example" + path)!), allowed)
        }
    }

    /// `/steward` 页把三个会话嵌在同源 iframe 里，帧内点附件必须放行；跨源或非会话子帧一律拒。
    func testStewardEmbeddedConversationFramesAllowAttachments() {
        let server = URL(string: "https://tower.example")!
        let servers = [server]
        let target = URL(string: "/session-file/" + String(repeating: "a", count: 64) + "/uploads/report.pdf",
                         relativeTo: server)!.absoluteURL
        for page in ["/steward", "/steward?view=finance", "/steward/life"] {
            let current = URL(string: page, relativeTo: server)!.absoluteURL
            for frame in ["/s/p?embed=1", "/s/p", "/s/p/a/sub"] {
                let source = URL(string: frame, relativeTo: server)!.absoluteURL
                XCTAssertTrue(SessionFilePresenter.allowsAttachment(target, main: false, source: source,
                                                                   current: current, servers: servers),
                              page + " <- " + frame)
            }
        }
        let conversation = URL(string: "https://tower.example/s/p")!
        XCTAssertTrue(SessionFilePresenter.allowsAttachment(target, main: true, source: conversation,
                                                           current: conversation, servers: servers))
        let steward = URL(string: "https://tower.example/steward")!
        for frame in ["https://other.example/s/p", "https://tower.example/docs/r",
                      "https://tower.example/s", "https://tower.example/steward"] {
            XCTAssertFalse(SessionFilePresenter.allowsAttachment(target, main: false, source: URL(string: frame)!,
                                                                current: steward, servers: servers), frame)
        }
        XCTAssertFalse(SessionFilePresenter.allowsAttachment(target, main: true, source: steward,
                                                            current: steward, servers: servers))
        XCTAssertFalse(SessionFilePresenter.allowsAttachment(target, main: false, source: conversation,
                                                            current: steward, servers: []))
        XCTAssertFalse(SessionFilePresenter.allowsAttachment(target, main: false, source: conversation,
                                                            current: URL(string: "https://other.example/steward")!,
                                                            servers: servers))
        XCTAssertFalse(SessionFilePresenter.allowsAttachment(URL(string: "https://other.example" + target.path)!,
                                                            main: false, source: conversation, current: steward,
                                                            servers: servers))
        XCTAssertFalse(SessionFilePresenter.allowsAttachment(URL(string: "https://tower.example/f/a.png")!,
                                                            main: false, source: conversation, current: steward,
                                                            servers: servers))
    }

    // 使用回环 HTTP 服务器，覆盖系统真实下载、文件名和弹层，而非模拟 UIKit。
    func testPreviewAndShareFromFixture() async throws {
        let ready = expectation(description: "HTTP fixture listening")
        let listener = try NWListener(using: .tcp, on: .any)
        listener.stateUpdateHandler = { if case .ready = $0 { ready.fulfill() } }
        let pdf = UIGraphicsPDFRenderer(bounds: CGRect(x: 0, y: 0, width: 100, height: 100)).pdfData {
            $0.beginPage()
            ("Tower" as NSString).draw(at: .zero, withAttributes: nil)
        }
        listener.newConnectionHandler = { connection in
            connection.start(queue: .global())
            connection.receive(minimumIncompleteLength: 1, maximumLength: 8192) { data, _, _, _ in
                let unknown = String(decoding: data ?? Data(), as: UTF8.self).contains("/unknown.")
                let name = unknown ? "unknown.towerxyz" : "%E6%B5%8B%E8%AF%95%20%E6%96%87%E4%BB%B6.pdf"
                let body = unknown ? Data([0, 255]) : pdf
                let header = "HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nContent-Disposition: attachment; filename*=UTF-8''" + name + "\r\nContent-Length: " + String(body.count) + "\r\nConnection: close\r\n\r\n"
                connection.send(content: Data(header.utf8) + body, completion: .contentProcessed { _ in connection.cancel() })
            }
        }
        listener.start(queue: .global())
        defer { listener.cancel() }
        await fulfillment(of: [ready], timeout: 5)
        let port = try XCTUnwrap(listener.port)
        let url = try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)/"))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        let host = FileTestHost()
        window.rootViewController = host
        window.frame = scene.screen.bounds
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        host.loadViewIfNeeded()
        XCTAssertNotNil(host.view.window)
        let presenter = SessionFilePresenter(host: host)
        for (path, preview) in [("preview.pdf", true), ("preview.pdf?share=1", false), ("unknown.towerxyz", false)] {
            host.shown = nil
            await presenter.open(try XCTUnwrap(URL(string: path, relativeTo: url)?.absoluteURL), token: "")
            if preview {
                let controller = try XCTUnwrap(host.shown as? QLPreviewController, "presented: \(String(describing: host.shown))")
                let file = try XCTUnwrap(presenter.previewController(controller, previewItemAt: 0) as? URL)
                XCTAssertEqual(file.lastPathComponent, "测试 文件.pdf")
                XCTAssertTrue(try Data(contentsOf: file).starts(with: Data("%PDF".utf8)))
                await withCheckedContinuation { done in host.dismiss(animated: false) { done.resume() } }
                presenter.previewControllerDidDismiss(controller)
            } else {
                let sheet = try XCTUnwrap(host.shown as? UIActivityViewController, "shown: \(String(describing: host.shown))")
                await withCheckedContinuation { done in host.dismiss(animated: false) { done.resume() } }
                sheet.completionWithItemsHandler?(nil, false, nil, nil)
            }
        }
    }
}
#endif
