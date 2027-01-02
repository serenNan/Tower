#if os(macOS)
import XCTest
@testable import TowerMac

final class BrowserAgentMaskTests: XCTestCase {
    /// 纯数字、纯字母的密码会和单号、普通单词撞上，单独出现才遮；混着写的贴着别的字、换了大小写都遮。
    func testHidesThePasswordWithoutHurtingOrdinaryText() {
        for (word, text, shown) in [
            ("123456", "密码 123456 不对，箱号 MEDU1234567，数量 1234567", "密码 … 不对，箱号 MEDU1234567，数量 1234567"),
            ("a.b*c@1", "您输入的「a.b*c@1」有误", "您输入的「…」有误"),
            ("abc123", "Passwordabc123 PASSWORD:ABC123x", "Password… PASSWORD:…x"),
            ("hello", "the hello, hellos", "the …, hellos"),
            ("12", "件数 12", "件数 12"), ("", "件数 12", "件数 12"), ("   ", "a   b", "a   b"),
            ("a  b1", "读到 a b1 和 a  b1", "读到 … 和 …"),
            ("a+b c=1", "去 https://x.com/?x=a%2Bb+c%3D1 看看", "去 https://x.com/?x=… 看看"),
            ("  abc-123 ", "「abc-123」不对", "「…」不对"),
            (#"a"b\c/<1"#, #"{"pw":"a\"b\\c\/\u003c1"} a&quot;b\c/&lt;1 a&amp;#34;b\c/&#x3C;1"#, #"{"pw":"…"} … …"#),
            ("123456", #"{"错":"密码\n123456\u0022","号":"n123456"}"#, #"{"错":"密码\n…\u0022","号":"n123456"}"#),
        ] { XCTAssertEqual(BrowserAgentMask([word]).hide(text), shown) }
        // 一个是另一个的开头时，先认长的。
        XCTAssertEqual(BrowserAgentMask(["abc123", "abc123xy"]).hide("abc123xyz"), "…z")
        XCTAssertEqual(BrowserAgentMask().hide("abc"), "abc")
    }

    /// 网页截短、去掉符号剩下的还是密码；换上去的圆点、提示语不是，记下来会把别处的「请输入密码」也遮掉。
    func testTellsALeftoverFromAPlaceholder() {
        for rest in ["priva", "privateZx9", "PRIVATE-"] { XCTAssertTrue(BrowserAgentMask.remains(rest, of: "private-Zx9!")) }
        for other in ["请输入密码", "••••••", "privatee", "Zx9private"] { XCTAssertFalse(BrowserAgentMask.remains(other, of: "private-Zx9!")) }
    }

    /// 网址里的密码不管放在哪、转义几层都遮，网站名不动。
    func testHidesThePasswordInAddresses() {
        for (address, shown) in [
            ("https://x.com/in?user=someone&x=a%2Bb+c%3D1&n=", "https://x.com/in?user=someone&x=…&n="),
            ("https://x.com/in?cred=me%3Aa%2bB%20c%3d1", "https://x.com/in?cred=me%3A…"),
            ("https://x.com/go/a+b%20c=1/in#k", "https://x.com/go/…/in#k"),
            ("https://x.com/to?next=%2Fin%3Fpw%3Dadmin%26x%3Da%252Bb%2520c%253D1", "https://x.com/to?next=%2Fin%3Fpw%3D…%26x%3D…"),
            ("https://admin.x.com/admin/list?n=2", "https://admin.x.com/…/list?n=2"),
            ("https://x.com/a%zz?b=administrator", "https://x.com/a%zz?b=administrator"), ("", ""),
        ] { XCTAssertEqual(BrowserAgentMask(["a+b c=1", "admin"]).hide(address: address), shown) }
    }

    /// 返回内容哪一层的文字都遮；控件编号、文件位置、公司名、数字和开关原样给。
    func testHidesThePasswordAnywhereInAReply() {
        let reply: [String: Any] = ["ok": true, "error": "密码 123456 不对", "path": "/tmp/123456.png", "companies": ["123456"], "width": 123456, "appeared": ["123456", "件数"],
                                    "items": [["ref": "a:1", "name": "123456", "checked": false], ["ref": "123456:2", "name": "件数"]]]
        let shown: [String: Any] = ["ok": true, "error": "密码 … 不对", "path": "/tmp/123456.png", "companies": ["123456"], "width": 123456, "appeared": ["…", "件数"],
                                    "items": [["ref": "a:1", "name": "…", "checked": false], ["ref": "123456:2", "name": "件数"]]]
        XCTAssertEqual(BrowserAgentMask(["123456"]).hide(reply) as NSDictionary, shown as NSDictionary)
        XCTAssertEqual(BrowserAgentMask().hide(reply) as NSDictionary, reply as NSDictionary)
    }

    /// 存盘的网址下次打开还要能用：带密码的去掉参数，路径里也有就回到首页；没带的一个字不动。
    func testStoredAddressesDropThePassword() {
        for (address, kept) in [
            ("https://x.com/in?user=me&x=a%2Bb+c%3D1#k", "https://x.com/in"),
            ("https://x.com:81/go/a+b%20c=1/in?x=1", "https://x.com:81/"),
            ("https://x.com/in?q=%E6%8F%90%E5%8D%95&n=1#k", "https://x.com/in?q=%E6%8F%90%E5%8D%95&n=1#k"),
        ] { XCTAssertEqual(BrowserAgentMask(["a+b c=1"]).bare(URL(string: address)!).absoluteString, kept) }
    }
}
#endif
