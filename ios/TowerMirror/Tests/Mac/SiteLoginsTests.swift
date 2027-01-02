#if os(macOS)
import XCTest
@testable import TowerMac

final class SiteLoginsTests: XCTestCase {
    private final class Memory: SiteVault {
        var items: [String: Data] = [:]
        func names() -> [String] { Array(items.keys) }
        func read(_ name: String) -> Data? { items[name] }
        func write(_ data: Data?, to name: String) -> Bool { items[name] = data; return true }
    }

    private func url(_ text: String) -> URL { URL(string: text)! }

    func testAnAccountServesItsOwnSiteAndTheSitesBelowIt() {
        for (saved, page, serves) in [
            ("https://accounts.example.com/login?x=1", "https://accounts.example.com/next", true),
            ("https://www.example.com/", "https://accounts.example.com/login", true),
            ("https://example.com/", "https://www.example.com/", true),
            ("https://accounts.example.com/", "https://www.example.com/", false),
            ("https://www.example.com/", "https://notexample.com/", false),
            ("https://www.example.com/", "https://example.com.evil.org/", false),
            ("https://www.example.com/", "http://www.example.com/", false),
            ("https://www.example.com/", "https://www.example.com:8443/", false),
            ("http://10.0.0.8:8090/login", "http://10.0.0.8:8090/home", true),
            ("http://10.0.0.8:8090/login", "http://10.0.0.8:8091/login", false),
        ] {
            let logins = SiteLogins(vault: Memory())
            XCTAssertTrue(logins.save(.init(user: "u", password: "p"), site: SiteLogins.site(url(saved))!, company: "甲公司"))
            XCTAssertEqual(logins.find(url(page), company: "甲公司") != nil, serves, "\(saved) → \(page)")
        }
        for page in ["about:blank", "file:///etc/hosts", "blob:https://example.com/1"] { XCTAssertNil(SiteLogins.site(url(page)), page) }
    }

    func testTheClosestSiteWins() {
        let logins = SiteLogins(vault: Memory())
        for (site, user) in [("https://www.example.com", "首页"), ("https://accounts.example.com", "登录页"), ("https://example.com", "裸域名")] {
            XCTAssertTrue(logins.save(.init(user: user, password: "p"), site: site, company: ""))
        }
        for (page, user) in [("https://accounts.example.com/", "登录页"), ("https://example.com/", "裸域名"), ("https://www.example.com/", "首页")] {
            let site = logins.find(url(page), company: "")
            XCTAssertEqual(site.flatMap { logins.login($0, company: "") }?.user, user, page)
        }
    }

    func testCompaniesDoNotShareAccounts() {
        let logins = SiteLogins(vault: Memory()), page = url("https://www.example.com/")
        XCTAssertTrue(logins.save(.init(user: "u", password: "p"), site: "https://www.example.com", company: "甲 公司"))
        XCTAssertNil(logins.find(page, company: "乙公司"))
        XCTAssertNil(logins.find(page, company: ""))
        XCTAssertEqual(logins.companies(page), ["甲 公司"])
        XCTAssertNotNil(logins.find(page, company: "甲 公司"))
    }

    func testKeychainSaveOverwriteListDelete() {
        let logins = SiteLogins(vault: KeychainVault(service: "test.tower.logins." + UUID().uuidString))
        let site = "https://www.example.com", page = url(site), first = SiteLogins.Login(user: "甲@example.com", password: "一 \"#1")
        addTeardownBlock { _ = logins.save(nil, site: site, company: "甲公司") }
        XCTAssertNil(logins.find(page, company: "甲公司"))
        XCTAssertTrue(logins.save(first, site: site, company: "甲公司"))
        XCTAssertEqual(logins.login(site, company: "甲公司"), first)
        let second = SiteLogins.Login(user: "乙@example.com", password: "二")
        XCTAssertTrue(logins.save(second, site: site, company: "甲公司"))
        XCTAssertEqual(logins.login(site, company: "甲公司"), second)
        XCTAssertEqual(logins.companies(page), ["甲公司"])
        XCTAssertTrue(logins.save(nil, site: site, company: "甲公司"))
        XCTAssertNil(logins.find(page, company: "甲公司"))
        XCTAssertTrue(logins.save(nil, site: site, company: "甲公司"), "本来就没有，删除也算成功")
    }
}
#endif
