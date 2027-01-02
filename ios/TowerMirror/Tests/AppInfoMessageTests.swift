import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class AppInfoMessageTests: XCTestCase {
    let mirror = URL(string: "http://127.0.0.1:8792")!
    let page = URL(string: "http://127.0.0.1:8792/b")!

    func testParsesOnlyQuery() {
        XCTAssertEqual(AppInfoMessage.parse(["type": "appInfo", "op": "query"]), .query)
    }

    func testRejectsMalformedAndForeignMessages() {
        for body: [String: Any] in [[:], ["type": "appInfo"], ["type": "menuBar", "op": "query"],
                                   ["type": "appInfo", "op": "save"], ["type": "appInfo", "op": "clear"],
                                   ["type": "appInfo", "op": 1], ["type": "appInfo", "op": ""]] {
            XCTAssertNil(AppInfoMessage.parse(body), "\(body)")
        }
    }

    func testTrustsOnlyMirrorPage() {
        XCTAssertTrue(AppInfoMessage.allows(isMainFrame: true, source: page, current: page, servers: [mirror]))
        XCTAssertFalse(AppInfoMessage.allows(isMainFrame: false, source: page, current: page, servers: [mirror]))
        XCTAssertFalse(AppInfoMessage.allows(isMainFrame: true, source: page, current: page, servers: []))
        let cross = URL(string: "http://other.host/b")!
        XCTAssertFalse(AppInfoMessage.allows(isMainFrame: true, source: cross, current: page, servers: [mirror]))
    }
}

final class AppInfoPayloadTests: XCTestCase {
    func testStatesReadableNotRawEnums() {
        let online = AppInfoPayload.state(server: "http://127.0.0.1:8792", connecting: false, online: true,
                                          version: "1.0 (7)", cacheBytes: 0)
        XCTAssertEqual(online["state"], "已连接")
        XCTAssertEqual(online["server"], "http://127.0.0.1:8792")
        XCTAssertEqual(AppInfoPayload.state(server: nil, connecting: true, online: false,
                                            version: "1.0", cacheBytes: nil)["state"], "连接中")
        XCTAssertEqual(AppInfoPayload.state(server: nil, connecting: false, online: false,
                                            version: "1.0", cacheBytes: nil)["state"], "离线")
    }

    func testCachePlaceholderNeverFakesZero() {
        XCTAssertEqual(AppInfoPayload.cache(nil), "统计中…")
        XCTAssertEqual(AppInfoPayload.cache(-1), "统计失败")
        XCTAssertNotEqual(AppInfoPayload.cache(0), "统计中…")
        XCTAssertTrue(AppInfoPayload.cache(3 * 1024 * 1024).contains("MB"))
    }

    func testEmptyServerShowsBlankNotNil() {
        let s = AppInfoPayload.state(server: nil, connecting: false, online: false, version: "1.0", cacheBytes: 0)
        XCTAssertEqual(s["server"], "")
    }

    func testVersionFallsBackWhenBundleLacksKeys() {
        let bundle = Bundle(for: AppInfoPayloadTests.self)
        let v = AppInfoPayload.appVersion(bundle)
        XCTAssertFalse(v.isEmpty)
    }

    func testCacheBytesReadsOnlyOwnDirectory() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        try Data(repeating: 0, count: 1024).write(to: dir.appendingPathComponent("a.bin"))
        try Data(repeating: 0, count: 512).write(to: dir.appendingPathComponent("b.bin"))
        XCTAssertEqual(AppInfoPayload.cacheBytes(caches: dir), 1536)
        XCTAssertNil(AppInfoPayload.cacheBytes(caches: nil))
    }
}
