#if os(macOS)
import WebKit
import XCTest
@testable import TowerMac

@MainActor
final class MacSessionAttachmentTests: XCTestCase {
    func testWebKitClicksUseProductionCardsAndHandlers() async throws {
        // CI may supply a loopback fixture for the full HTTP path. Production's client-only
        // sandbox can also exercise the same page and trusted inputs offline.
        let port = ProcessInfo.processInfo.environment["TOWER_ATTACHMENT_FIXTURE_PORT"].flatMap(UInt16.init)
        let base = URL(string: "http://127.0.0.1:\(port ?? 1)")!
        let page = base.appendingPathComponent("s/test")
        let controller = MacWebController(model: AppModel())
        controller.base = base
        _ = controller.view
        let web = controller.webView
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 800, height: 650),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentViewController = controller
        window.setContentSize(NSSize(width: 800, height: 650))
        window.contentView?.layoutSubtreeIfNeeded()
        window.orderBack(nil)
        defer { window.orderOut(nil) }
        if port != nil { web.load(URLRequest(url: page)) }
        else {
            web.loadHTMLString(try renderedHTML(), baseURL: page)
            controller.attachments.fetch = { url, _ in
                if url.lastPathComponent == "expired.bin" { throw URLError(.badServerResponse) }
                let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
                try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
                let file = dir.appendingPathComponent(url.lastPathComponent)
                try Data([0, 255, 1, 2]).write(to: file)
                return file
            }
        }
        await fulfillment(of: [XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
            controller.model.pageLoaded
        }, object: nil)], timeout: 10)

        let synthetic = expectation(description: "synthetic clicks never hand off files")
        synthetic.isInverted = true
        let fetch = controller.attachments.fetch
        controller.attachments.fetch = { _, _ in synthetic.fulfill(); throw CancellationError() }
        _ = try await web.evaluateJavaScript("document.querySelector('.sf-file b').click(); true")
        await fulfillment(of: [synthetic], timeout: 0.3)
        controller.attachments.fetch = fetch
        let hiddenBridge = try await web.evaluateJavaScript("!window.webkit?.messageHandlers?.towerAttachment")
        XCTAssertEqual(hiddenBridge as? Bool, true)
        try await click(".shot img", in: web, window: window)
        let lit = try await web.evaluateJavaScript("!document.querySelector('.lb').hidden && document.querySelector('.lb img').src.endsWith('?preview=1')")
        XCTAssertEqual(lit as? Bool, true)
        try await click(".lb img", in: web, window: window)
        try await click(".sf-file[data-path] b", in: web, window: window)
        let office = try await web.evaluateJavaScript("window.openedFile")
        XCTAssertEqual((office as? String).map { URL(fileURLWithPath: $0).lastPathComponent }, "office.xlsx")

        for (selector, name, action) in [
            (".sf-file[href$='.zip'] b", "archive.zip", MacAttachmentAction.finder),
            (".sf-file[href$='.m4a'] b", "voice.m4a", .audio),
            (".sf-file[href$='.command'] b", "脚本.command", .finder),
            (".sf-share svg", "photo.png", .share)
        ] {
            let delivered = expectation(description: name)
            controller.attachments.present = { file, selected, _ in
                defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
                XCTAssertEqual(selected, action)
                XCTAssertEqual(file.lastPathComponent, name)
                let data = try Data(contentsOf: file)
                if name == "photo.png", port != nil {
                    XCTAssertTrue(data.starts(with: Data([137, 80, 78, 71])))
                } else { XCTAssertEqual(data, Data([0, 255, 1, 2])) }
                XCTAssertFalse(FileManager.default.isExecutableFile(atPath: file.path))
                delivered.fulfill()
            }
            try await click(selector, in: web, window: window)
            await fulfillment(of: [delivered], timeout: 5)
            XCTAssertEqual(web.url, page)
        }

        try await click(".sf-file[href$='expired.bin']", in: web, window: window)
        let errorSheet = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in window.attachedSheet != nil }, object: nil)
        await fulfillment(of: [errorSheet], timeout: 5)
        if let sheet = window.attachedSheet { window.endSheet(sheet) }
        guard port != nil else { return }
        do {
            let url = base.appendingPathComponent("session-file/" + String(repeating: "a", count: 64) + "/uploads/redirect")
            _ = try await MacSessionAttachments.download(url, token: "")
            XCTFail("Redirect must never deliver a file")
        } catch { XCTAssertEqual((error as? URLError)?.code, .badServerResponse) }
        let (count, _) = try await URLSession.shared.data(from: base.appendingPathComponent("redirect-count"))
        XCTAssertEqual(String(decoding: count, as: UTF8.self), "0")
    }

    private func renderedHTML(host: Bool = false) throws -> String {
        var root = URL(fileURLWithPath: #filePath).resolvingSymlinksInPath()
        for _ in 0..<5 { root.deleteLastPathComponent() }
        let process = Process()
        let developer = ProcessInfo.processInfo.environment["DEVELOPER_DIR"] ?? "/Applications/Xcode.app/Contents/Developer"
        process.executableURL = URL(fileURLWithPath: developer).appendingPathComponent("usr/bin/python3")
        process.arguments = ["-B", root.appendingPathComponent("tests/fixtures/mac_session_attachment_server.py").path,
                             host ? "--host-html" : "--html"]
        let output = Pipe()
        process.standardOutput = output
        try process.run()
        let data = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        XCTAssertEqual(process.terminationStatus, 0)
        return String(decoding: data, as: UTF8.self)
    }

    /// 监听脚本必须逐帧注入，否则 `/steward` 里 iframe 的附件点击根本到不了原生壳。
    func testAttachmentScriptRunsInSubframes() {
        let userScript = MacSessionAttachments.userScript
        XCTAssertFalse(userScript.isForMainFrameOnly)
        XCTAssertEqual(userScript.injectionTime, .atDocumentEnd)
    }

    /// 有回环 fixture 时跑真实点击：`/steward` 里嵌 `/s/<pane>?embed=1`，子帧内点附件交原生下载。
    /// 同源子帧与父帧同 content world，父帧 view 能直接读数子帧页面。
    func testAttachmentClicksInsideStewardEmbeddedFrameAreHandled() async throws {
        guard let port = ProcessInfo.processInfo.environment["TOWER_ATTACHMENT_FIXTURE_PORT"].flatMap(UInt16.init)
        else { throw XCTSkip("缺 TOWER_ATTACHMENT_FIXTURE_PORT，跳过真实 HTTP 子帧点击") }
        let base = URL(string: "http://127.0.0.1:\(port)")!
        let steward = base.appendingPathComponent("steward")
        let controller = MacWebController(model: AppModel())
        controller.base = base
        _ = controller.view
        let web = controller.webView
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 800, height: 650),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentViewController = controller
        window.setContentSize(NSSize(width: 800, height: 650))
        window.contentView?.layoutSubtreeIfNeeded()
        window.orderBack(nil)
        defer { window.orderOut(nil) }
        web.load(URLRequest(url: steward))
        await fulfillment(of: [XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
            controller.model.pageLoaded
        }, object: nil)], timeout: 20)
        let installed = try await web.callAsyncJavaScript("""
            const f = document.getElementById('st-chat-frame');
            return !!f && f.contentWindow.attachmentClicksInstalled === true;
            """, arguments: [:], in: nil, contentWorld: MacSessionAttachments.world) as? Bool
        XCTAssertEqual(installed, true, "子帧没有装上附件监听")
        guard installed == true else { return }
        let delivered = expectation(description: "iframe attachment")
        controller.attachments.present = { file, _, _ in
            defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
            XCTAssertEqual(file.lastPathComponent, "archive.zip")
            delivered.fulfill()
        }
        // 子帧内坐标 + iframe 在主文档的位置 = 主文档坐标。
        let rect = try await web.callAsyncJavaScript("""
            const f = document.getElementById('st-chat-frame');
            const b = f.contentWindow.document.querySelector(".sf-file[href$='.zip'] b");
            const r = b.getBoundingClientRect(), o = f.getBoundingClientRect();
            return [o.x + r.x + r.width / 2, o.y + r.y + r.height / 2];
            """, arguments: [:], in: nil, contentWorld: MacSessionAttachments.world)
        let xy = try XCTUnwrap((rect as? [NSNumber])?.map { CGFloat(truncating: $0) })
        let point = web.convert(NSPoint(x: xy[0], y: xy[1]), to: nil)
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            let event = try XCTUnwrap(NSEvent.mouseEvent(with: type, location: point, modifierFlags: [],
                timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
                context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
            window.sendEvent(event)
        }
        await fulfillment(of: [delivered], timeout: 10)
        XCTAssertEqual(web.url, steward)
    }

    private func click(_ selector: String, in web: WKWebView, window: NSWindow) async throws {
        let rect = try await web.evaluateJavaScript("""
            (()=>{const r=document.querySelector(\(WebScripts.jsString(selector))).getBoundingClientRect();
              return [r.x+r.width/2,r.y+r.height/2]})()
            """)
        let xy = try XCTUnwrap(rect as? [CGFloat])
        let point = web.convert(NSPoint(x: xy[0], y: web.isFlipped ? xy[1] : web.bounds.height - xy[1]), to: nil)
        _ = try await web.evaluateJavaScript("window.lastFixtureClick='none'; document.addEventListener('click',e=>window.lastFixtureClick=[e.isTrusted,e.target.tagName,e.clientX,e.clientY].join(','),{once:true,capture:true}); true")
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            let event = try XCTUnwrap(NSEvent.mouseEvent(with: type, location: point, modifierFlags: [],
                timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
                context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
            window.sendEvent(event)
        }
        // A WebKit round trip orders the assertions after native input delivery.
        _ = try await web.callAsyncJavaScript("await new Promise(r=>setTimeout(r,30)); return true",
                                            arguments: [:], in: nil, contentWorld: .page)
        let last = try await web.evaluateJavaScript("window.lastFixtureClick") as? String
        XCTAssertTrue(last?.hasPrefix("true,") == true, "\(selector) at \(xy), view \(web.bounds), window \(point), event \(last ?? "missing")")
    }

    func testUntrustedRequestsAndUnsafeResponseNames() {
        let page = URL(string: "https://tower.example/s/p")!
        let path = "/session-file/" + String(repeating: "a", count: 64) + "/uploads/file"
        let url = URL(string: path, relativeTo: page)!.absoluteURL
        func allows(_ target: URL, _ source: URL, _ current: URL, main: Bool = true) -> Bool {
            MacSessionAttachments.allows(target, main: main, source: source, current: current, servers: [page])
        }
        for ext in ["flac", "ogg", "opus"] {
            XCTAssertEqual(MacAttachmentAction(file: URL(fileURLWithPath: "/voice." + ext), share: false), .audio)
        }
        XCTAssertTrue(allows(url, page, page))
        // 会话页里再嵌同源会话子帧：同样只认同源会话路径。
        XCTAssertTrue(allows(url, page, page, main: false))
        let steward = URL(string: "https://tower.example/steward")!
        XCTAssertTrue(allows(url, page, steward, main: false))
        XCTAssertTrue(allows(url, URL(string: "https://tower.example/s/p?embed=1")!, steward, main: false))
        XCTAssertFalse(allows(url, steward, steward, main: false))
        XCTAssertFalse(allows(url, page, steward))
        for child in ["https://other.example/s/p", "https://tower.example/docs/r",
                      "https://tower.example/s", "https://tower.example/"] {
            XCTAssertFalse(allows(url, URL(string: child)!, steward, main: false), child)
        }
        XCTAssertFalse(MacSessionAttachments.allows(url, main: false, source: page,
                                                    current: URL(string: "https://other.example/steward")!,
                                                    servers: [page]))
        XCTAssertFalse(MacSessionAttachments.allows(url, main: false, source: page, current: steward, servers: []))
        let foreign = URL(string: "https://other.example/s/p")!
        XCTAssertFalse(allows(url, foreign, page))
        XCTAssertFalse(allows(URL(string: path, relativeTo: foreign)!.absoluteURL, page, page))
        let home = URL(string: "https://tower.example/")!
        XCTAssertFalse(allows(url, home, home))
        for suffix in ["?preview=1", "?share=1&extra=2", "/%2E%2E/other"] {
            XCTAssertFalse(allows(URL(string: url.absoluteString + suffix)!, page, page))
        }
        for name in ["", ".", "..", ".hidden", "a%2Fb", "a%5Cb", "%00x", "%0A"] {
            let response = HTTPURLResponse(url: url, statusCode: 200, httpVersion: nil, headerFields: [
                "Content-Type": "application/octet-stream", "Content-Disposition": "attachment; filename*=UTF-8''" + name
            ])!
            XCTAssertNil(MacSessionAttachments.filename(response, for: url))
        }
    }
}

#endif
