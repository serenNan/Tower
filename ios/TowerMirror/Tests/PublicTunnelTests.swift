import XCTest
import WebKit
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

private final class FakeSink: CookieSink {
    var cookies: [HTTPCookie] = []
    func setCookie(_ cookie: HTTPCookie, completion: @escaping () -> Void) { cookies.append(cookie); completion() }
}

final class PublicTunnelTests: XCTestCase {
    func testPublicHostMatchesOnlyTrycloudflareSubdomain() {
        for h in ["abc-def.trycloudflare.com", "ABC.trycloudflare.com", "mac.example.ts.net", "Mac.Tail1.ts.net"] {
            XCTAssertTrue(PublicTunnel.isPublic(host: h), h)
        }
        for h in ["x.trycloudflare.com.evil.com", "evil.com", "trycloudflare.com", "a.b.trycloudflare.com",
                  "x.ts.net", "a.b.c.ts.net", "mac.tail1.ts.net.evil.com", "100.64.0.1", "", nil] as [String?] {
            XCTAssertFalse(PublicTunnel.isPublic(host: h), String(describing: h))
        }
        // *.ts.net 仅 https 且无端口/:443 算公网 Funnel；http://*:8792 保持内网 tailnet 免令牌
        XCTAssertTrue(PublicTunnel.isPublic(URL(string: "https://mac.example.ts.net")!))
        XCTAssertTrue(PublicTunnel.isPublic(URL(string: "https://mac.example.ts.net:443/s")!))
        XCTAssertFalse(PublicTunnel.isPublic(URL(string: "http://mac.example.ts.net:8792")!))
        XCTAssertFalse(PublicTunnel.isPublic(URL(string: "https://mac.example.ts.net:8792")!))
    }

    func testBareAddressSchemeParsing() {
        XCTAssertEqual(Settings.parse("abc.trycloudflare.com")?.absoluteString, "https://abc.trycloudflare.com")
        XCTAssertEqual(Settings.parse("abc.trycloudflare.com:443/s")?.absoluteString, "https://abc.trycloudflare.com:443/s")
        XCTAssertEqual(Settings.parse("mac.example.ts.net")?.absoluteString, "https://mac.example.ts.net")
        XCTAssertEqual(Settings.parse("mac.example.ts.net:8792")?.absoluteString, "http://mac.example.ts.net:8792")
        XCTAssertEqual(Settings.parse("100.64.0.1:8792")?.absoluteString, "http://100.64.0.1:8792")
        XCTAssertEqual(Settings.parse("mac.local:8792")?.absoluteString, "http://mac.local:8792")
        XCTAssertEqual(Settings.parse("x.trycloudflare.com.evil.com")?.scheme, "http")
        XCTAssertEqual(Settings.parse("evil.com/abc.trycloudflare.com")?.scheme, "http")
        XCTAssertEqual(Settings.parse("http://abc.trycloudflare.com")?.scheme, "http")  // 显式写了就尊重
    }

    func testCustomPublicHostsSupport() {
        let custom = PublicTunnel.configuredPublicHosts("tower.example.xyz, $(UNEXPANDED) alt.example.org:443")
        XCTAssertEqual(custom, ["tower.example.xyz", "alt.example.org"])
        XCTAssertTrue(PublicTunnel.isPublic(host: "TOWER.example.xyz", customHosts: custom))
        XCTAssertTrue(PublicTunnel.isPublic(URL(string: "https://tower.example.xyz/s")!, customHosts: custom))
        XCTAssertFalse(PublicTunnel.isPublic(URL(string: "http://tower.example.xyz/s")!, customHosts: custom))
        XCTAssertFalse(PublicTunnel.isPublic(URL(string: "https://tower.example.xyz:8792/s")!, customHosts: custom))
        XCTAssertTrue(PublicTunnel.prefersHTTPS(rawHostPort: "tower.example.xyz", customHosts: custom))
        XCTAssertFalse(PublicTunnel.prefersHTTPS(rawHostPort: "tower.example.xyz:8792", customHosts: custom))
    }

    func testCookieAttributes() throws {
        let url = URL(string: "https://abc.trycloudflare.com/s")!
        let now = Date(timeIntervalSince1970: 1_700_000_000)
        let c = try XCTUnwrap(PublicTunnel.cookie(token: "TOK", for: url, now: now))
        XCTAssertEqual(c.name, "tower_t")
        XCTAssertEqual(c.value, "TOK")
        XCTAssertEqual(c.domain, "abc.trycloudflare.com")
        XCTAssertEqual(c.path, "/")
        XCTAssertTrue(c.isSecure)
        XCTAssertTrue(c.isHTTPOnly)
        XCTAssertFalse(c.isSessionOnly)
        XCTAssertEqual(c.expiresDate?.timeIntervalSince1970 ?? 0, now.addingTimeInterval(PublicTunnel.cookieTTL).timeIntervalSince1970, accuracy: 1)
    }

    func testNoCookieForNonPublicOrEmptyToken() {
        XCTAssertNil(PublicTunnel.cookie(token: "TOK", for: URL(string: "http://100.64.0.1:8792")!))
        XCTAssertNil(PublicTunnel.cookie(token: "", for: URL(string: "https://abc.trycloudflare.com")!))
    }

    func testInjectSetsCookieBeforeCompletionForPublic() {
        let sink = FakeSink()
        var done = false
        PublicTunnel.inject(token: "TOK", for: URL(string: "https://abc.trycloudflare.com/s")!, into: sink) {
            XCTAssertEqual(sink.cookies.count, 1)  // 先注入再回调（回调里才加载页面）
            done = true
        }
        XCTAssertTrue(done)
    }

    func testInjectSkipsNonPublicButStillCompletes() {
        let sink = FakeSink()
        var done = false
        PublicTunnel.inject(token: "TOK", for: URL(string: "http://100.64.0.1:8792/s")!, into: sink) { done = true }
        XCTAssertTrue(done)
        XCTAssertTrue(sink.cookies.isEmpty)
    }
}

final class TunnelTokenKeychainTests: XCTestCase {
    private func store() -> TunnelTokenKeychain {
        let s = TunnelTokenKeychain(service: "test.tower.tunnel." + UUID().uuidString)
        addTeardownBlock { s.delete() }
        return s
    }

    func testSaveReadOverwriteDelete() {
        let s = store()
        XCTAssertEqual(s.read(), "")
        XCTAssertTrue(s.save("abc"))
        XCTAssertEqual(s.read(), "abc")
        XCTAssertTrue(s.save("def"))
        XCTAssertEqual(s.read(), "def")
        s.delete()
        XCTAssertEqual(s.read(), "")
    }

    func testTokenNotInUserDefaults() {
        let s = store()
        let secret = "SECRET-" + UUID().uuidString
        XCTAssertTrue(s.save(secret))
        let dump = UserDefaults.standard.dictionaryRepresentation().description
        XCTAssertFalse(dump.contains(secret))
    }

    func testEmptySaveDeletes() {
        let s = store()
        _ = s.save("abc")
        XCTAssertTrue(s.save(""))
        XCTAssertEqual(s.read(), "")
    }
}
