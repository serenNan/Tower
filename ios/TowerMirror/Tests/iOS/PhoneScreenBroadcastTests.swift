#if os(iOS)
import CoreVideo
import XCTest
@testable import TowerMirror

final class PhoneScreenBroadcastTests: XCTestCase {
    func testScaledSizePreservesAspectRatioAndCapsWidth() {
        let small = PhoneScreenBroadcastShared.scaledSize(width: 600, height: 1200, maxWidth: 720)
        XCTAssertEqual(small.width, 600)
        XCTAssertEqual(small.height, 1200)
        XCTAssertEqual(small.scale, 1)

        let large = PhoneScreenBroadcastShared.scaledSize(width: 1206, height: 2622, maxWidth: 720)
        XCTAssertEqual(large.width, 720)
        XCTAssertEqual(large.height, 1565)
        XCTAssertLessThan(large.scale, 1)
    }

    func testOriginAndCSRFExtraction() {
        XCTAssertEqual(
            PhoneScreenBroadcastShared.originString(for: URL(string: "http://192.168.1.10:8792/steward")!),
            "http://192.168.1.10:8792"
        )
        XCTAssertEqual(
            PhoneScreenBroadcastShared.originString(for: URL(string: "https://example.ts.net:443/")!),
            "https://example.ts.net"
        )
        XCTAssertEqual(
            PhoneScreenBroadcastShared.extractCSRF("<body data-csrf=\"Abc_123-xyz\"></body>"),
            "Abc_123-xyz"
        )
        XCTAssertNil(PhoneScreenBroadcastShared.extractCSRF("<html>no token</html>"))
    }

    func testWhichFramesAreSent() {
        typealias Shared = PhoneScreenBroadcastShared
        XCTAssertTrue(Shared.due(changed: true, sent: 0, busy: false, since: .infinity))
        XCTAssertFalse(Shared.due(changed: true, sent: 1, busy: false, since: 1))
        XCTAssertFalse(Shared.due(changed: true, sent: 1, busy: true, since: 9), "上一张还在路上")
        XCTAssertFalse(Shared.due(changed: false, sent: 1, busy: false, since: 2), "没变的少报")
        XCTAssertTrue(Shared.due(changed: false, sent: 1, busy: false, since: 5))
        XCTAssertFalse(Shared.due(changed: false, sent: 0, busy: false, since: 9), "一张都没送过")
    }

    func testStatusSummaryFormatting() {
        let suite = "PhoneScreenBroadcastTests.\(UUID().uuidString)"
        let defs = UserDefaults(suiteName: suite)!
        defer { defs.removePersistentDomain(forName: suite) }

        XCTAssertEqual(PhoneScreenBroadcastShared.statusSummary(defs: defs), "未开启")
        PhoneScreenBroadcastShared.updateStatus(active: true, framesSent: 8, error: nil, defs: defs)
        XCTAssertEqual(PhoneScreenBroadcastShared.statusSummary(defs: defs), "正在广播 · 已传 8 帧")
        PhoneScreenBroadcastShared.updateStatus(active: false, framesSent: 8, error: nil, defs: defs)
        XCTAssertEqual(PhoneScreenBroadcastShared.statusSummary(defs: defs), "未开启")
    }

    private func uploader(_ ended: @escaping @Sendable (String) -> Void = { _ in }) -> PhoneScreenUploader {
        FakeTower.reset()
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [FakeTower.self]
        return PhoneScreenUploader(server: URL(string: "http://tower.test"), config: config, ended: ended)!
    }

    private func picture() -> CVPixelBuffer {
        var made: CVPixelBuffer?
        CVPixelBufferCreate(nil, 100, 200, kCVPixelFormatType_32BGRA, nil, &made)
        return made!
    }

    func testLastPictureIsSentEvenWhenTheScreenGoesStill() async throws {
        let up = uploader()
        up.offer(picture())
        try await Task.sleep(for: .seconds(0.3))
        up.offer(picture())                       // 太密，先留着；之后再没有新帧来叫
        try await Task.sleep(for: .seconds(2.2))
        XCTAssertEqual(FakeTower.seen, ["frame", "frame"])
        await up.stop()
    }

    func testPausedSaysNothing() async throws {
        let up = uploader()
        up.offer(picture())
        try await Task.sleep(for: .seconds(0.3))
        up.pause(true)
        try await Task.sleep(for: .seconds(5.5))
        XCTAssertEqual(FakeTower.seen, ["frame"], "暂停时报平安，旧画面就会被当成最新")
        up.pause(false)
        try await Task.sleep(for: .seconds(0.8))
        XCTAssertEqual(FakeTower.seen, ["frame", "same"])
        await up.stop()
    }

    func testPausedKeepsThrottledFrameAndIgnoresLateFrameUntilResumed() async throws {
        let up = uploader()
        up.offer(picture())                       // A 立刻送出
        try await Task.sleep(for: .seconds(0.3))
        up.offer(picture())                       // B 被节流，先留在 waiting
        up.pause(true)
        try await Task.sleep(for: .seconds(0.3))
        up.offer(picture())                       // 暂停后晚到一帧，不应自动解除暂停
        try await Task.sleep(for: .seconds(1.8))
        XCTAssertEqual(FakeTower.seen, ["frame"], "暂停期间即使有晚到帧也不应送出或报平安")
        up.pause(false)
        try await Task.sleep(for: .seconds(0.8))
        XCTAssertEqual(FakeTower.seen, ["frame", "frame"], "恢复后应先送未发出的最新帧，而不是拿旧帧报平安")
        await up.stop()
    }

    func testStopsWhenToldAndStopNamesTheRun() async throws {
        let told = expectation(description: "叫停")
        let up = uploader { why in
            XCTAssertEqual(why, "你说别看了")
            told.fulfill()
        }
        FakeTower.reply = #"{"ok": true, "keep": false, "why": "你说别看了"}"#
        up.offer(picture())
        await fulfillment(of: [told], timeout: 3)
        up.offer(picture())
        try await Task.sleep(for: .seconds(2))
        await up.stop()
        XCTAssertEqual(FakeTower.seen, ["frame", "stop"])
    }
}

/// 假的 Tower：记下手机送来了什么，不连网。
private final class FakeTower: URLProtocol {
    nonisolated(unsafe) static var seen: [String] = []
    nonisolated(unsafe) static var reply = ""

    static func reset() { (seen, reply) = ([], #"{"ok": true, "keep": true}"#) }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        var data = Data(Self.reply.utf8)
        if request.httpMethod == "POST" {
            let body = Self.body(request)
            XCTAssertFalse((body["run"] as? String ?? "").isEmpty, "每次都要带这一趟的记号")
            Self.seen.append(body["same"] != nil ? "same" : request.url!.lastPathComponent)
        } else {
            data = Data("<body data-csrf=\"token-1\">".utf8)
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: data)
        client?.urlProtocolDidFinishLoading(self)
    }

    private static func body(_ request: URLRequest) -> [String: Any] {
        guard let stream = request.httpBodyStream else { return [:] }
        stream.open()
        defer { stream.close() }
        var data = Data(), piece = [UInt8](repeating: 0, count: 65_536)
        while case let n = stream.read(&piece, maxLength: piece.count), n > 0 { data.append(contentsOf: piece[..<n]) }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
    }
}
#endif
