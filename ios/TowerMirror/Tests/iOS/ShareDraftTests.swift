#if os(iOS)
import XCTest
import WebKit
@testable import TowerMirror

final class ShareDraftTests: XCTestCase {
    func testPickerKeepsSameNamesDistinctAndRoutesPerFile() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let queue = ShareInbox(root: root.appendingPathComponent("queue"))
        let source = root.appendingPathComponent("方案.docx")
        try Data([1]).write(to: source)
        let rows = [1, 2, 3].map { number in
            ShareSession(pane: "w:p\(number)", name: "同名", key: "key\(number)", origin: "https://example.org", pinned: number == 1, recent: number)
        }
        XCTAssertEqual(ShareSession.filtered(rows, query: "同名").map(\.pane), ["w:p1", "w:p3", "w:p2"])
        XCTAssertEqual(ShareSession.filtered(rows, query: "p2"), [rows[1]])
        let first = try queue.stage(source, destination: rows[1])
        let second = try queue.stage(source)
        XCTAssertEqual(try queue.destination(first), rows[1])
        XCTAssertNil(try queue.destination(second))
        XCTAssertEqual(try queue.pending().count, 2)
        try queue.remove(first)
        XCTAssertEqual(try queue.pending(), [second])
    }

    @MainActor func testOnlyDirectSystemInboxCopiesAreAcceptedWithoutScope() throws {
        let manager = FileManager.default
        let documents = try XCTUnwrap(manager.urls(for: .documentDirectory, in: .userDomainMask).first)
        let bundle = try XCTUnwrap(Bundle.main.bundleIdentifier)
        let temporary = manager.temporaryDirectory.appendingPathComponent(bundle + "-Inbox")
        XCTAssertTrue(IncomingFiles.isInboxCopy(documents.appendingPathComponent("Inbox/示例.docx")))
        XCTAssertTrue(IncomingFiles.isInboxCopy(temporary.appendingPathComponent("示例.docx")))
        XCTAssertFalse(IncomingFiles.isInboxCopy(temporary.appendingPathComponent("../私有.docx")))
        XCTAssertFalse(IncomingFiles.isInboxCopy(documents.appendingPathComponent("其他/Inbox/示例.docx")))
    }

    func testLocalCopiesSurviveProviderAndCancelDoesNotRemoveOriginal() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let queue = ShareInbox(root: root.appendingPathComponent("queue"))
        let original = root.appendingPathComponent("方案.docx")
        let bytes = Data("test".utf8)
        try bytes.write(to: original)
        let first = try queue.stage(original)
        let second = try queue.stage(original)
        XCTAssertNotEqual(first, second)
        XCTAssertEqual(first.lastPathComponent, "方案.docx")
        try queue.remove(first)
        XCTAssertThrowsError(try queue.remove(original))
        XCTAssertEqual(try Data(contentsOf: original), bytes)
        try FileManager.default.removeItem(at: original)
        XCTAssertEqual(try queue.pending(), [second])
        XCTAssertEqual(try Data(contentsOf: second), bytes)
    }

    func testRejectsEmptyOversizeAndNonFiles() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let queue = ShareInbox(root: root.appendingPathComponent("queue"))
        let source = root.appendingPathComponent("demo.zip")
        try Data().write(to: source)
        XCTAssertThrowsError(try queue.stage(source))
        let handle = try FileHandle(forWritingTo: source)
        try handle.truncate(atOffset: 21 << 20)
        try handle.close()
        XCTAssertThrowsError(try queue.stage(source))
        XCTAssertThrowsError(try queue.stage(root))
        XCTAssertThrowsError(try queue.stage(URL(string: "https://example.org/demo.zip")!))
        XCTAssertTrue(try queue.pending().isEmpty)
    }

    @MainActor func testSessionChangeRefusesInsertionAndSuccessAppendsOnlyOnce() async throws {
        let web = WKWebView()
        web.loadHTMLString("""
        <div id="main" data-pid="abc"><div class="head"><span class="nm">示例</span></div>
        <form id="say"><button id="plus"></button><input id="fil" type="file"><textarea id="txt">原稿</textarea></form>
        <div id="chat" data-send-identity="one"></div><div id="atts"><div class="att"></div></div></div>
        <div id="sidelist"><div class="pr pinned" data-mt="12"><a data-pid="abc" data-share-key="one"><span class="nm">示例</span></a></div></div>
        <script>fil.onchange=()=>{const card=document.createElement('div');card.className='att';card.textContent=fil.files[0].name;card.dataset.size=fil.files[0].size;atts.append(card)}</script>
        """, baseURL: URL(string: "https://example.org/s/abc"))
        for _ in 0..<100 {
            if (try? await web.evaluateJavaScript("!!document.getElementById('fil')")) as? Bool == true { break }
            try await Task.sleep(for: .milliseconds(50))
        }
        let sessions = try await ShareDraft.sessions(web)
        let chosen = try XCTUnwrap(sessions.first)
        XCTAssertTrue(chosen.pinned)
        XCTAssertEqual(chosen.name, "示例")
        _ = try await web.evaluateJavaScript("chat.dataset.sendIdentity='two'")
        do { _ = try await ShareDraft.target(web, expected: chosen); XCTFail("不能把文件交给同名新会话") } catch {}
        _ = try await web.evaluateJavaScript("chat.dataset.sendIdentity='one'")
        let target = try await ShareDraft.target(web, expected: chosen)
        let file = URL(fileURLWithPath: "/tmp/样例.docx")
        let bytes = Data(repeating: 65, count: ShareInbox.limit)
        _ = try await web.evaluateJavaScript("main.dataset.pid='xyz'")
        let stale = try await ShareDraft.attach(bytes, file: file, target: target, web: web)
        XCTAssertFalse(stale)
        _ = try await web.evaluateJavaScript("main.dataset.pid='abc'")
        let fresh = try await ShareDraft.target(web)
        let added = try await ShareDraft.attach(bytes, file: file, target: fresh, web: web)
        XCTAssertTrue(added)
        let size = try await web.evaluateJavaScript("Number(atts.lastChild.dataset.size)")
        XCTAssertEqual(size as? Int, bytes.count)
        let duplicate = try await ShareDraft.attach(bytes, file: file, target: fresh, web: web)
        XCTAssertFalse(duplicate)
        let result = try await web.evaluateJavaScript("[atts.children.length,atts.lastChild.textContent,txt.value].join('|')")
        XCTAssertEqual(result as? String, "2|样例.docx|原稿")
    }
}
#endif
