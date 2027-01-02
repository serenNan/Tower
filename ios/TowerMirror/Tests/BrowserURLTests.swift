import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserURLTests: XCTestCase {
    func testAddressesGetHTTPS() {
        for (text, expected) in [("example.com", "https://example.com"),
                                 ("  example.com/a?q=1  ", "https://example.com/a?q=1"),
                                 ("localhost:8792/s", "https://localhost:8792/s"),
                                 ("127.0.0.1:8792", "https://127.0.0.1:8792"),
                                 ("[::1]:8792", "https://[::1]:8792"),
                                 ("//example.com/path", "https://example.com/path"),
                                 ("http://example.com", "http://example.com")] {
            XCTAssertEqual(BrowserURL.resolve(text)?.absoluteString, expected, text)
        }
    }

    func testSearchWordsAreEncodedAsOneQuery() {
        for text in ["Tower 开发", "hello", "a & b # c", "example.com hello"] {
            let url = BrowserURL.resolve(text)!
            XCTAssertEqual(url.host, "www.google.com")
            XCTAssertEqual(URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems,
                           [URLQueryItem(name: "q", value: text)])
        }
        XCTAssertNil(BrowserURL.resolve(" \n "))
    }

    func testWhitelistAndBridgeRejectUnsafeSchemes() {
        for text in ["file:///etc/passwd", "javascript:alert(1)", "towermirror://open?path=/s",
                     "tel:123", "data:text/html,hi", "ftp://example.com", "about:config", "https://"] {
            XCTAssertFalse(BrowserURL.allows(URL(string: text)!))
            XCTAssertNil(BrowserURL.webURL(text))
            XCTAssertNil(BrowserURL.resolve(text), text)
        }
        XCTAssertTrue(BrowserURL.allows(URL(string: "about:blank")!))
        XCTAssertNil(BrowserURL.webURL("about:blank"))
        XCTAssertNotNil(BrowserURL.webURL("https://example.com"))
        XCTAssertNil(BrowserURL.webURL("example.com"))
    }

    func testPaneRequiresSessionPath() {
        XCTAssertEqual(BrowserURL.pane(URL(string: "http://localhost:8792/s/w1%3Ap7?x=1")), "w1:p7")
        for path in ["/s", "/docs", "/s/a/b", "/s/a%2Fb"] {
            XCTAssertNil(BrowserURL.pane(URL(string: "http://localhost:8792" + path)), path)
        }
    }
}
