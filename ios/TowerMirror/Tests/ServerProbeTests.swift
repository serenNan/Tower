import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class ServerProbeTests: XCTestCase {
    let a = URL(string: "http://a:1")!, b = URL(string: "http://b:1")!

    func testFirstToAnswerWins() async {
        let r = await ServerProbe.firstReachable([a, b]) { u in
            try? await Task.sleep(for: .milliseconds(u == self.a ? 300 : 10)); return true
        }
        XCTAssertEqual(r, b)
    }
    func testSkipsUnreachable() async {
        let r = await ServerProbe.firstReachable([a, b]) { $0 == self.b }
        XCTAssertEqual(r, b)
    }
    func testNoneReachable() async {
        let r = await ServerProbe.firstReachable([a, b]) { _ in false }
        XCTAssertNil(r)
    }
    func testKeepsCurrentWhenStillUp() async {
        let r = await ServerProbe.pick(current: b, candidates: [a, b]) { _ in true }
        XCTAssertEqual(r, b)
    }

    func testMacPrefersConfiguredLoopbackOverFasterRemote() async {
        let remote = URL(string: "http://100.64.0.1:8792")!
        for host in ["127.0.0.1", "localhost", "[::1]"] {
            let local = URL(string: "http://\(host):8792")!
            let result = await ServerProbe.firstReachable([remote, local]) { url in
                try? await Task.sleep(for: .milliseconds(url == local ? 40 : 1))
                return true
            }
            #if os(macOS) || targetEnvironment(macCatalyst)
            XCTAssertEqual(result, local, "Mac 必须先用可达的本机地址，不能让 Tailscale 抢答")
            #else
            XCTAssertEqual(result, remote, "iPhone/iPad 保持先通先用")
            #endif
        }
    }

    func testUnreachableLoopbackFallsBackToRemote() async {
        let local = URL(string: "http://127.0.0.1:8792")!
        let result = await ServerProbe.firstReachable([local, a]) { $0 == self.a }
        XCTAssertEqual(result, a)
    }

    func testDoesNotProbeUnconfiguredLoopback() async {
        let result = await ServerProbe.firstReachable([a]) { url in
            XCTAssertEqual(url, self.a)
            return true
        }
        XCTAssertEqual(result, a)
    }

    func testHealthyCurrentServerStillWinsOverLoopback() async {
        let local = URL(string: "http://127.0.0.1:8792")!
        let result = await ServerProbe.pick(current: a, candidates: [local, a]) { _ in true }
        XCTAssertEqual(result, a)
    }

    func testProbeRequestToleratesSlowRelay() {
        let req = ServerProbe.request(for: a)
        XCTAssertGreaterThanOrEqual(req.timeoutInterval, 8, "Tailscale 中继冷启动可达 8 秒")
        XCTAssertTrue(req.url?.path.hasSuffix("manifest.webmanifest") ?? false)
    }

    func testPublicTunnelProbeGetsLongerTimeout() {
        let pub = URL(string: "https://abc-def.trycloudflare.com")!
        XCTAssertGreaterThanOrEqual(ServerProbe.request(for: pub).timeoutInterval, 20, "5G 经 Cloudflare 往返慢")
        XCTAssertEqual(ServerProbe.request(for: a).timeoutInterval, ServerProbe.timeout)
    }

    func testProbeSendsBearerOnlyToPublicTunnel() {
        let pub = URL(string: "https://abc-def.trycloudflare.com")!
        XCTAssertEqual(ServerProbe.request(for: pub, token: "tok").value(forHTTPHeaderField: "Authorization"), "Bearer tok")
        XCTAssertNil(ServerProbe.request(for: a, token: "tok").value(forHTTPHeaderField: "Authorization"), "非公网地址不带令牌")
        XCTAssertNil(ServerProbe.request(for: pub, token: "").value(forHTTPHeaderField: "Authorization"), "空令牌不带头")
    }

    func testStaleCurrentDoesNotSerializeTimeouts() async {
        let start = ContinuousClock.now
        let r = await ServerProbe.pick(current: a, candidates: [b]) { u in
            try? await Task.sleep(for: .milliseconds(300)); return u == self.b
        }
        XCTAssertEqual(r, b)
        XCTAssertLessThan(ContinuousClock.now - start, .milliseconds(550), "current 失效与候选探测必须并发")
    }
}
