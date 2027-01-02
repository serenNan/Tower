#if os(macOS)
import SQLite3
import XCTest
@testable import TowerMac

final class SiteCookieTests: XCTestCase {
    private let key = Data("chrome-key".utf8), now = Date(timeIntervalSince1970: 1_800_000_000)
    private var profile: URL!
    private var base: CookieFile!

    override func setUpWithError() throws {
        profile = FileManager.default.temporaryDirectory.appendingPathComponent("chrome-\(UUID())/Default")
        try FileManager.default.createDirectory(at: profile, withIntermediateDirectories: true)
        FileManager.default.createFile(atPath: file.path, contents: nil)
        base = try XCTUnwrap(CookieFile(file, writing: true))
        // Chrome 159 建表的原话。
        XCTAssertEqual(base.run("""
            CREATE TABLE cookies(creation_utc INTEGER NOT NULL,host_key TEXT NOT NULL,top_frame_site_key TEXT NOT NULL,name TEXT NOT NULL,
            value TEXT NOT NULL,encrypted_value BLOB NOT NULL,path TEXT NOT NULL,expires_utc INTEGER NOT NULL,is_secure INTEGER NOT NULL,
            is_httponly INTEGER NOT NULL,last_access_utc INTEGER NOT NULL,has_expires INTEGER NOT NULL,is_persistent INTEGER NOT NULL,
            priority INTEGER NOT NULL,samesite INTEGER NOT NULL,source_scheme INTEGER NOT NULL,source_port INTEGER NOT NULL,
            last_update_utc INTEGER NOT NULL,source_type INTEGER NOT NULL,has_cross_site_ancestor INTEGER NOT NULL)
            """), SQLITE_OK)
    }

    override func tearDown() {
        base = nil
        try? FileManager.default.removeItem(at: profile.deletingLastPathComponent())
    }

    private var file: URL { profile.appendingPathComponent("Cookies") }

    private func add(_ host: String, _ name: String, sealed: Data?, plain: String = "", path: String = "/", expires: Double? = nil, secure: Int = 1,
                     httpOnly: Int = 0, sameSite: Int = -1, partition: String = "", crossSite: Int = 0, scheme: Int = 2, port: Int = 443) {
        let time = expires.map { Int64(($0 + 11_644_473_600) * 1e6) } ?? 0
        let hex = (sealed ?? Data()).map { String(format: "%02x", $0) }.joined()
        XCTAssertEqual(base.run("""
            INSERT INTO cookies VALUES (1,'\(host)','\(partition)','\(name)','\(plain)',x'\(hex)','\(path)',\(time),\(secure),\(httpOnly),1,
            \(expires == nil ? 0 : 1),\(expires == nil ? 0 : 1),1,\(sameSite),\(scheme),\(port),1,0,\(crossSite))
            """), SQLITE_OK)
    }

    private func seal(_ value: Data, _ host: String, key: Data? = nil) -> Data? { BrowserCipher(password: key ?? self.key).seal(value, host: host) }

    private func read(_ password: Data? = nil) throws -> [SiteCookie] {
        try SiteCookie.chrome(profile, password: password ?? key, now: now).sorted { $0.name < $1.name }
    }

    func testReadsEveryKind() throws {
        add(".a.com", "1", sealed: seal(Data("值=1;x".utf8), ".a.com"), path: "/in", expires: 1_800_000_500.25, httpOnly: 1, sameSite: 1)
        add("www.a.com", "2", sealed: seal(Data([0x63, 0xE9]), "www.a.com"), secure: 0, sameSite: 2, scheme: 1, port: 80)
        add(".b.com", "3", sealed: seal(Data(), ".b.com"), sameSite: 0, partition: "https://a.com", crossSite: 1, scheme: 0, port: -1)
        add("old.com", "4", sealed: nil, plain: "明着存的")
        XCTAssertEqual(try read(), [
            SiteCookie(name: "1", value: "值=1;x", host: ".a.com", path: "/in", expires: Date(timeIntervalSince1970: 1_800_000_500.25),
                       secure: true, httpOnly: true, sameSite: "Lax", scheme: "Secure", port: 443),
            SiteCookie(name: "2", value: "cé", host: "www.a.com", sameSite: "Strict", scheme: "NonSecure", port: 80),
            SiteCookie(name: "3", host: ".b.com", secure: true, sameSite: "None", partition: .init(site: "https://a.com", crossSite: true)),
            SiteCookie(name: "4", value: "明着存的", host: "old.com", secure: true, scheme: "Secure", port: 443),
        ])
    }

    func testSkipsExpiredAndUnreadableOnes() throws {
        add("a.com", "过期", sealed: seal(Data("1".utf8), "a.com"), expires: 1_799_999_999)
        add("a.com", "别人锁的", sealed: seal(Data("1".utf8), "a.com", key: Data("别的".utf8)))
        add("a.com", "挪过来的", sealed: seal(Data("1".utf8), "b.com"))
        add("a.com", "好的", sealed: seal(Data("1".utf8), "a.com"), expires: 1_800_000_001)
        XCTAssertEqual(try read().map(\.name), ["好的"])
    }

    func testWrongKeyAndMissingProfileAreToldApart() throws {
        XCTAssertEqual(try read(), [], "空的登录库不是错")
        add("a.com", "1", sealed: seal(Data("1".utf8), "a.com"))
        XCTAssertThrowsError(try read(Data("错的".utf8))) { XCTAssertEqual($0 as? SiteCookie.ReadError, .locked) }
        XCTAssertThrowsError(try SiteCookie.chrome(profile.appendingPathComponent("没有"), password: key)) {
            XCTAssertEqual($0 as? SiteCookie.ReadError, .missing)
        }
    }

    /// Chrome 开着的时候，刚登录的还在旁边那个没并进来的文件里。
    func testReadsWhatChromeHasNotMergedYetAndLeavesItAlone() throws {
        XCTAssertEqual(base.rows("PRAGMA journal_mode=WAL") { $0.text(0) }, ["wal"])
        add("a.com", "刚登录", sealed: seal(Data("1".utf8), "a.com"))
        let side = URL(fileURLWithPath: file.path + "-wal"), before = try [Data(contentsOf: file), Data(contentsOf: side)]
        XCTAssertEqual(try read().map(\.name), ["刚登录"])
        XCTAssertEqual(try [Data(contentsOf: file), Data(contentsOf: side)], before, "Chrome 那份不能动")
        let left = try FileManager.default.contentsOfDirectory(atPath: FileManager.default.temporaryDirectory.path).filter { $0.hasPrefix("tower-logins-") }
        XCTAssertEqual(left, [], "临时副本要删干净")
    }

    /// 正写到一半时复制出来的，要先退掉那半笔才读得了。
    func testReadsAroundAHalfWrittenChange() throws {
        add("a.com", "写完的", sealed: seal(Data("1".utf8), "a.com"))
        for setting in ["cache_size", "cache_spill"] { base.run("PRAGMA \(setting) = 1") }  // 内存装不下，没写完的才会先落到盘上
        XCTAssertEqual(base.run("BEGIN"), SQLITE_OK)
        for number in 0..<200 { add("a.com", "写了一半\(number)", sealed: seal(Data(repeating: 97, count: 900), "a.com")) }
        let size = try FileManager.default.attributesOfItem(atPath: file.path)[.size] as? Int ?? 0
        XCTAssertGreaterThan(size, 50_000, "没落到盘上，等于没测")
        XCTAssertEqual(try read().map(\.name), ["写完的"])
    }

    /// 写给内核、再读回来，得是同一条。
    func testKernelWordingRoundTrips() throws {
        let cookies = [
            SiteCookie(name: "a", value: "1", host: ".a.com", path: "/in", expires: Date(timeIntervalSince1970: 1_800_000_500), secure: true,
                       httpOnly: true, sameSite: "None", partition: .init(site: "https://b.com", crossSite: true), scheme: "Secure", port: 443),
            SiteCookie(name: "b", value: "2", host: "www.a.com"),
        ]
        XCTAssertEqual(cookies[0].parameters["domain"] as? String, ".a.com")
        XCTAssertNil(cookies[1].parameters["domain"], "只给一个主机的写成 domain 会放宽到整个网站")
        XCTAssertEqual(cookies[1].parameters["url"] as? String, "http://www.a.com/")
        for cookie in cookies {
            var reported = cookie.parameters
            reported["domain"] = cookie.host
            reported["session"] = cookie.expires == nil
            reported["expires"] = cookie.expires?.timeIntervalSince1970 ?? -1
            XCTAssertEqual(SiteCookie(reported: reported), cookie)
        }
    }
}
#endif
