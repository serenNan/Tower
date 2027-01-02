import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserRefreshGateTests: XCTestCase {
    func testFirstAttemptAndExactTenMinuteBoundary() {
        var gate = BrowserRefreshGate()
        XCTAssertEqual(BrowserRefreshGate.interval, 600)
        XCTAssertTrue(gate.begin(at: 10))
        XCTAssertFalse(gate.begin(at: 10))
        XCTAssertFalse(gate.begin(at: 609.999))
        XCTAssertTrue(gate.begin(at: 610))
        XCTAssertFalse(gate.begin(at: 611))
    }

    func testFailedAttemptsAlsoThrottleAndAuthorizationCanForce() {
        var gate = BrowserRefreshGate()
        XCTAssertTrue(gate.begin(at: 100)) // 调用方随后失败，不需要另报成功才记时。
        XCTAssertFalse(gate.begin(at: 200))
        XCTAssertTrue(gate.begin(at: 200, force: true))
        XCTAssertFalse(gate.begin(at: 700))
        XCTAssertTrue(gate.begin(at: 800))
    }

    func testHistoryAndSitesHaveIndependentBudgets() {
        var history = BrowserRefreshGate(), sites = BrowserRefreshGate()
        XCTAssertTrue(history.begin(at: 0))
        XCTAssertTrue(sites.begin(at: 50))
        XCTAssertTrue(history.begin(at: 600))
        XCTAssertFalse(sites.begin(at: 600))
        XCTAssertTrue(sites.begin(at: 650))
    }

    func testNonFiniteClockCannotCorruptTheGate() {
        var gate = BrowserRefreshGate()
        XCTAssertFalse(gate.begin(at: .nan))
        XCTAssertFalse(gate.begin(at: .infinity, force: true))
        XCTAssertTrue(gate.begin(at: 100))
        XCTAssertFalse(gate.begin(at: 99))
        XCTAssertTrue(gate.begin(at: 700))
    }
}
