import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserSaveDebounceTests: XCTestCase {
    func testDeadlinesAndGenerationsAreIndependentForEveryContext() {
        var policy = BrowserSaveDebounce()
        let firstA = policy.schedule(for: "company-A", now: 10)
        let firstB = policy.schedule(for: "default", now: 10.1)
        let latestA = policy.schedule(for: "company-A", now: 10.2)
        XCTAssertEqual(firstA.deadline, 10.3, accuracy: 0.0001)
        XCTAssertEqual(firstB.deadline, 10.4, accuracy: 0.0001)
        XCTAssertEqual(latestA.deadline, 10.5, accuracy: 0.0001)
        XCTAssertFalse(policy.isCurrent(firstA, for: "company-A"))
        XCTAssertTrue(policy.isCurrent(firstB, for: "default"))
        XCTAssertTrue(policy.isCurrent(latestA, for: "company-A"))
        XCTAssertFalse(policy.isCurrent(latestA, for: "unknown"))
    }
}
