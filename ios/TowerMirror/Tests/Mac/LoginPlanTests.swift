#if os(macOS)
import XCTest
@testable import TowerMac

final class LoginPlanTests: XCTestCase {
    /// 「名字@网站」，名字前带 * 的是网页脚本读不到的那种（多半是登录凭证）。
    private func cookies(_ words: String) -> [SiteCookie] {
        words.split(separator: " ").map { word in
            let parts = word.split(separator: "@"), secret = parts[0].hasPrefix("*")
            return SiteCookie(name: String(parts[0].drop { $0 == "*" }), value: "v", host: String(parts[1]), httpOnly: secret)
        }
    }

    private func check(chrome: String, tower: String, write: String, clear: String = "", sites: Set<String>, line: UInt = #line) {
        let plan = LoginPlan(chrome: cookies(chrome), tower: cookies(tower))
        func said(_ list: [SiteCookie]) -> Set<String> { Set(list.map { ($0.httpOnly ? "*" : "") + "\($0.name)@\($0.host)" }) }
        XCTAssertEqual(said(plan.write), Set(write.split(separator: " ").map(String.init)), "带过来的", line: line)
        XCTAssertEqual(said(plan.clear()), Set(clear.split(separator: " ").map(String.init)), "清掉的", line: line)
        XCTAssertEqual(Set(plan.sites.keys), sites, line: line)
    }

    func testBringsWhatTowerLacksAndLeavesOtherSitesAlone() {
        check(chrome: "*sid@.a.com tip@www.a.com", tower: "*sid@.b.com", write: "*sid@.a.com tip@www.a.com", sites: ["a.com"])
    }

    /// 用户在 Tower 里登过、Chrome 里没登的：Chrome 那份只是逛过，不能把登录冲掉。
    func testKeepsLoginMadeInTower() {
        check(chrome: "lang@.cma-cgm.com", tower: "*.AspnetCookie@www.cma-cgm.com lang@.cma-cgm.com", write: "", sites: [])
    }

    /// GitHub 真实的样子：Tower 只是打开过，也会留下一条凭证样的；Chrome 里才是登录好的。
    func testChromeWinsWhenItIsTheOneSignedIn() {
        check(chrome: "*user_session@github.com *_octo@.github.com", tower: "*_gh_sess@github.com ai@github.com *_octo@.github.com",
              write: "*user_session@github.com *_octo@.github.com", clear: "*_gh_sess@github.com ai@github.com", sites: ["github.com"])
    }

    /// 两边凭证名字一样是两次登录，整份换成 Chrome 的，不能各留一半。
    func testSameNamesAreReplacedWhole() {
        check(chrome: "*sid@.a.com", tower: "*sid@.a.com left@in.a.com", write: "*sid@.a.com", clear: "left@in.a.com", sites: ["a.com"])
    }

    /// 防爬虫的通行记录绑着浏览器：不带、不清，也不算登录凭证。
    func testBrowserBoundOnesStayWhereTheyAre() {
        check(chrome: "*cf_clearance@.a.com *bm_sz@.a.com *sid@.a.com *SIDCC@.google.com", tower: "*datadome@.a.com *_abck@.a.com",
              write: "*sid@.a.com", sites: ["a.com"])
    }

    func testHostsWithoutSharedLoginAreSeparateSites() {
        check(chrome: "*sid@one.b.com *sid@two.b.com *sid@127.0.0.1", tower: "*other@one.b.com *sid@one.b.com",
              write: "*sid@two.b.com *sid@127.0.0.1", sites: ["two.b.com", "127.0.0.1"])
    }

    /// 嵌在别的网站里另存的那条，和平时那条不是同一条。
    func testPartitionedLeftoverIsCleared() {
        var inside = cookies("sid@.a.com")[0]
        inside.partition = .init(site: "https://b.com", crossSite: true)
        let plan = LoginPlan(chrome: cookies("sid@.a.com"), tower: [inside] + cookies("sid@.a.com"))
        XCTAssertEqual(plan.clear(), [inside])
    }

    /// 新的没写进去，旧的就不清：清了就两头都没有了。
    func testOldOnesStayWhereNewOnesDidNotLand() {
        let plan = LoginPlan(chrome: cookies("*sid@.a.com *sid@.b.com"), tower: cookies("left@.a.com left@.b.com"))
        let missed = plan.missed(in: cookies("*sid@.a.com left@.a.com left@.b.com"))
        XCTAssertEqual(missed, ["b.com"])
        XCTAssertEqual(plan.clear(except: missed), cookies("left@.a.com"))
    }

    func testReadBackTellsWhichSitesFellShort() {
        let plan = LoginPlan(chrome: cookies("*sid@.a.com *sid@.b.com *sid@.c.com"), tower: cookies("left@.b.com"))
        var wrong = cookies("*sid@.c.com")[0]
        wrong.value = "别的"
        XCTAssertEqual(plan.short(of: cookies("*sid@.a.com *sid@.b.com *sid@.c.com other@.d.com")), [])
        XCTAssertEqual(plan.short(of: cookies("*sid@.a.com *sid@.b.com left@.b.com") + [wrong]), ["b.com", "c.com"])
        XCTAssertEqual(plan.short(of: []), ["a.com", "b.com", "c.com"])
    }
}
#endif
