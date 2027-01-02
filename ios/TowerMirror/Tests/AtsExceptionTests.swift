import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

/// 构建后由 Scripts/inject-ats-hosts.sh 按 Local.xcconfig 的 TOWER_ATS_HOSTS 写进产物 Info.plist 的 ATS 例外；
/// 没配则没有例外，本测试对空列表自然通过。已配的主机请求不能被 ATS 拦（-1022），连不连得上无所谓。
final class AtsExceptionTests: XCTestCase {
    func testInjectedExceptionHostsAreNotBlockedByATS() {
        let ats = Bundle.main.object(forInfoDictionaryKey: "NSAppTransportSecurity") as? [String: Any]
        let hosts = Array((ats?["NSExceptionDomains"] as? [String: Any] ?? [:]).keys)
        for host in hosts {
            let done = expectation(description: "request")
            let cfg = URLSessionConfiguration.ephemeral
            cfg.timeoutIntervalForRequest = 2
            cfg.connectionProxyDictionary = [:]
            URLSession(configuration: cfg).dataTask(with: URL(string: "http://\(host):9/")!) { _, _, error in
                XCTAssertNotEqual((error as NSError?)?.code, NSURLErrorAppTransportSecurityRequiresSecureConnection,
                                  "ATS 拦了已配置的例外主机")
                done.fulfill()
            }.resume()
            wait(for: [done], timeout: 15)
        }
    }
}
