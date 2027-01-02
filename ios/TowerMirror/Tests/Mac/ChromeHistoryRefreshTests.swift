#if os(macOS)
import XCTest
@testable import TowerMac

@MainActor
final class ChromeHistoryRefreshTests: XCTestCase {
    func testAuthorizationDuringAnActiveReadQueuesOneForcedReadAndWaitsForIt() {
        var reads = 0, authorizationCompleted = false
        let started = expectation(description: "old read is active")
        let release = DispatchSemaphore(value: 0)
        let history = ChromeHistory(readHistory: {
            reads += 1
            if reads == 1 { started.fulfill(); release.wait() }
            return []
        }, saveAuthorization: { _ in })
        let first = expectation(description: "old read completes")
        history.refresh { first.fulfill() }
        wait(for: [started], timeout: 2)
        let authorized = expectation(description: "new authorization read completes")
        history.authorizeDirectory(URL(fileURLWithPath: "/tmp/fake-Chrome")) {
            authorizationCompleted = true
            authorized.fulfill()
        }
        XCTAssertFalse(authorizationCompleted)
        let ordinary = expectation(description: "ordinary busy refresh is skipped")
        history.refresh { ordinary.fulfill() }
        wait(for: [ordinary], timeout: 2)
        release.signal()
        wait(for: [first, authorized], timeout: 2)
        XCTAssertEqual(reads, 2)
    }

    func testDirectoryAuthorizationImmediatelyReadsInsideTheOrdinaryThrottleWindow() {
        var clock = 0.0, reads = 0, authorizations = 0
        let history = ChromeHistory(now: { clock }, readHistory: { reads += 1; return [] },
                                    saveAuthorization: { _ in authorizations += 1 })
        let initial = expectation(description: "initial history")
        history.refresh { initial.fulfill() }
        wait(for: [initial], timeout: 2)
        clock = 1
        let authorized = expectation(description: "authorization reads immediately")
        history.authorizeDirectory(URL(fileURLWithPath: "/tmp/fake-Chrome")) { authorized.fulfill() }
        wait(for: [authorized], timeout: 2)
        XCTAssertEqual(authorizations, 1)
        XCTAssertEqual(reads, 2)
        let throttled = expectation(description: "ordinary refresh stays throttled")
        history.refresh { throttled.fulfill() }
        wait(for: [throttled], timeout: 2)
        XCTAssertEqual(reads, 2)
    }

    func testHistoryReaderRunsOffMainThreadAndRefreshIsThrottled() {
        var clock = 0.0
        var reads = 0
        let history = ChromeHistory(now: { clock }, readHistory: {
            XCTAssertFalse(Thread.isMainThread)
            reads += 1
            return []
        })
        func refresh(force: Bool = false) {
            let done = expectation(description: "History refresh completes")
            history.refresh(force: force) { done.fulfill() }
            wait(for: [done], timeout: 2)
        }
        refresh()
        clock = 599.999
        refresh()
        XCTAssertEqual(reads, 1)
        clock = 600
        refresh()
        XCTAssertEqual(reads, 2)
        refresh(force: true)
        XCTAssertEqual(reads, 3)
    }

    func testFailedHistoryReadIsNotRepeatedDuringTheInterval() {
        var clock = 10.0
        var reads = 0
        let history = ChromeHistory(now: { clock }, readHistory: {
            reads += 1
            throw CocoaError(.fileReadNoSuchFile)
        })
        let failed = expectation(description: "Fake read fails")
        history.refresh { failed.fulfill() }
        wait(for: [failed], timeout: 2)
        XCTAssertNotNil(history.status)
        clock = 20
        let skipped = expectation(description: "Failed attempt remains throttled")
        history.refresh { skipped.fulfill() }
        wait(for: [skipped], timeout: 2)
        XCTAssertEqual(reads, 1)
    }
}
#endif
