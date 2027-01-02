import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserLoginConfirmationTests: XCTestCase {
    private let entry = URL(string: "https://example.test:8090/")!
    private let current = URL(string: "https://example.test:8090/login?next=tasks#form")!

    func testTheCurrentDetectedLoginAddressCanBeConfirmedExactly() {
        XCTAssertTrue(matches(current))
    }

    func testConfiguredEntryConfirmsCurrentLoginDocumentWithoutRequiringMatchingPagePath() {
        XCTAssertTrue(matches(entry))
        XCTAssertTrue(BrowserLoginConfirmation.matches(target: url("/?tenant=one#entry"), current: current,
                                                        loginURL: url("/?tenant=one#entry")))
    }

    func testSchemeHostCaseAndAnEmptyRootPathAreTheOnlyNormalizations() {
        for scheme in ["http", "https"] {
            let target = URL(string: "\(scheme.uppercased())://EXAMPLE.TEST:8090")!
            let current = URL(string: "\(scheme)://example.test:8090/login")!
            let entry = URL(string: "\(scheme)://Example.Test:8090/")!
            XCTAssertTrue(BrowserLoginConfirmation.matches(target: target, current: current, loginURL: entry))
            XCTAssertTrue(BrowserLoginConfirmation.matches(target: target, current: entry, loginURL: entry))
        }
    }

    func testOtherBusinessDestinationsMustNavigateNormally() {
        for path in ["/tasks", "/tasks/123", "/", "/login"] {
            let configured = url("/?tenant=one")
            let target = url(path)
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: target, current: current, loginURL: configured))
        }
    }

    func testCurrentQueryAndFragmentCannotBeChanged() {
        for path in ["/login?next=other#form", "/login?next=tasks#other", "/login?next=tasks", "/login#form"] {
            XCTAssertFalse(matches(url(path)))
        }
    }

    func testConfiguredEntryQueryAndFragmentCannotBeChanged() {
        let configured = url("/?tenant=one#entry")
        for path in ["/?tenant=two#entry", "/?tenant=one#other", "/?tenant=one", "/#entry"] {
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: url(path), current: current, loginURL: configured))
        }
    }

    func testAbsentAndEmptyQueryOrFragmentAreDifferent() {
        for pair in [("/login?", "/login"), ("/login#", "/login"), ("/login?#", "/login?")] {
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: url(pair.0), current: url(pair.1), loginURL: entry))
        }
    }

    func testEncodedPathQueryAndFragmentAreNotBroadlyDecodedForComparison() {
        for pair in [("/%6cogin", "/login"), ("/login?q=%41", "/login?q=A"), ("/login#%41", "/login#A")] {
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: url(pair.0), current: url(pair.1), loginURL: entry))
        }
        XCTAssertFalse(matches(url("/Login?next=tasks#form")))
        XCTAssertFalse(matches(url("/login/?next=tasks#form")))
    }

    func testUserInfoInAnyOfTheThreeAddressesIsRejected() {
        for text in ["https://fake-user@example.test:8090/", "https://:fake-password@example.test:8090/",
                     "https://@example.test:8090/"] {
            let invalid = URL(string: text)!
            XCTAssertFalse(matches(invalid))
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: entry, current: invalid, loginURL: entry))
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: current, current: current, loginURL: invalid))
        }
    }

    func testHostMismatchInAnyAddressIsRejected() {
        let other = URL(string: "https://other.test:8090/")!
        XCTAssertFalse(matches(other))
        XCTAssertFalse(BrowserLoginConfirmation.matches(target: entry, current: other, loginURL: entry))
        XCTAssertFalse(BrowserLoginConfirmation.matches(target: current, current: current, loginURL: other))
    }

    func testSchemeMismatchNeverConfirmsADowngradeOrAnotherOrigin() {
        let other = URL(string: "http://example.test:8090/")!
        XCTAssertFalse(matches(other))
        XCTAssertFalse(BrowserLoginConfirmation.matches(target: entry, current: other, loginURL: entry))
        XCTAssertFalse(BrowserLoginConfirmation.matches(target: current, current: current, loginURL: other))
    }

    func testEveryAddressMustUsePort8090() {
        for text in ["https://example.test/", "https://example.test:443/", "https://example.test:8091/"] {
            let invalid = URL(string: text)!
            XCTAssertFalse(matches(invalid))
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: entry, current: invalid, loginURL: entry))
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: current, current: current, loginURL: invalid))
        }
    }

    func testUnsupportedSchemesNeverConfirm() {
        for text in ["file:///tmp/fake", "about:blank", "ftp://example.test:8090/", "javascript:void(0)"] {
            let invalid = URL(string: text)!
            XCTAssertFalse(matches(invalid))
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: entry, current: invalid, loginURL: entry))
            XCTAssertFalse(BrowserLoginConfirmation.matches(target: current, current: current, loginURL: invalid))
        }
    }

    private func url(_ path: String) -> URL { URL(string: "https://example.test:8090" + path)! }
    private func matches(_ target: URL) -> Bool {
        BrowserLoginConfirmation.matches(target: target, current: current, loginURL: entry)
    }
}
