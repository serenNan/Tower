import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class LinkMenuTests: XCTestCase {
    let mirror = URL(string: "http://192.0.2.84:8792")!
    let page = URL(string: "http://192.0.2.84:8792/s/w3J:p1FG")!

    func testOnlyTrustedSessionPageOffersExternalMenu() {
        let link = URL(string: "https://example.com/a")!
        XCTAssertEqual(LinkMenu.externalURL(link: link, current: page, servers: [mirror]), link)
        XCTAssertNil(LinkMenu.externalURL(link: nil, current: page, servers: [mirror]))
        XCTAssertNil(LinkMenu.externalURL(link: link, current: nil, servers: [mirror]))
        XCTAssertNil(LinkMenu.externalURL(link: link, current: page, servers: []))
        // 非会话页（看板、讲解页）、其他主机/端口/协议、非网页文档都不给菜单。
        for text in ["http://192.0.2.84:8792/", "http://192.0.2.84:8792/b/1", "http://192.0.2.84:8792/s/",
                     "http://192.0.2.84:8792/docs/r?doc=x", "http://127.0.0.1:8792/s/w3J:p1FG",
                     "http://192.0.2.84:8793/s/w3J:p1FG", "https://192.0.2.84:8792/s/w3J:p1FG",
                     "about:blank", "file:///tmp/s/w3J:p1FG"] {
            XCTAssertNil(LinkMenu.externalURL(link: link, current: URL(string: text), servers: [mirror]), text)
        }
    }

    func testSameOriginAndCrossOriginHTTPLinksBothOfferExternal() {
        // 同源与跨源 http(s) 都可长按外开；轻点仍走原导航与右侧浏览器逻辑。
        for text in ["http://192.0.2.84:8792/b/1", "http://192.0.2.84:8792/docs/r?doc=x",
                     "https://example.com/a", "http://192.0.2.99:8792/x"] {
            let link = URL(string: text)!
            XCTAssertEqual(LinkMenu.externalURL(link: link, current: page, servers: [mirror]), link, text)
        }
    }

    func testOnlyHTTPLinksOfferExternal() {
        for text in ["mailto:a@b.c", "tel:123", "javascript:alert(1)", "towermirror://open?path=/s/a",
                     "about:blank", "blob:http://192.0.2.84:8792/x", "data:text/html,x"] {
            XCTAssertNil(LinkMenu.externalURL(link: URL(string: text), current: page, servers: [mirror]), text)
        }
    }

    func testCalloutScopedToMirrorChatLinksOnly() {
        XCTAssertEqual(LinkMenu.externalTitle, "在外部浏览器打开")
        XCTAssertEqual(LinkMenu.calloutCSS, ".chat .in a[href]{-webkit-touch-callout:default}")
        // 全局 a 仍关长按（去网页味与原行为不变），只有正文链接被更具体的选择器放开。
        XCTAssertTrue(WebScripts.css.contains("button,a,summary,.ab,[role=button]{-webkit-touch-callout:none"))
        XCTAssertTrue(LinkMenu.calloutScript.contains(#""# + LinkMenu.calloutCSS + #""#))
        XCTAssertTrue(LinkMenu.calloutScript.contains("document.head.appendChild"))
    }
}
