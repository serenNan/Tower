#if os(macOS)
import UserNotifications
import XCTest
@testable import TowerMac

@MainActor
final class MacNotificationPermissionTests: XCTestCase {
    func testUndeterminedRequestsOnceAndReadsActualResult() async {
        var status = UNAuthorizationStatus.notDetermined
        var requests = 0
        let permission = MacNotificationPermission(getStatus: { status }, requestAuthorization: {
            requests += 1
            status = .authorized
            return true
        })
        await permission.request()
        await permission.request()
        XCTAssertEqual(requests, 1)
        XCTAssertEqual(permission.status, .authorized)
        XCTAssertNil(permission.errorMessage)
    }

    func testDeniedAndAuthorizedNeverRequestAgain() async {
        for status in [UNAuthorizationStatus.denied, .authorized, .provisional] {
            var requests = 0
            let permission = MacNotificationPermission(getStatus: { status }, requestAuthorization: {
                requests += 1
                return true
            })
            await permission.request()
            XCTAssertEqual(requests, 0)
            XCTAssertEqual(permission.status, status)
        }
    }

    func testRequestErrorIsVisibleAndActualStatusIsRefreshed() async {
        var status = UNAuthorizationStatus.notDetermined
        let permission = MacNotificationPermission(getStatus: { status }, requestAuthorization: {
            status = .denied
            throw NSError(domain: "PermissionTest", code: 1,
                          userInfo: [NSLocalizedDescriptionKey: "测试授权错误"])
        })
        await permission.request()
        XCTAssertEqual(permission.status, .denied)
        XCTAssertTrue(permission.errorMessage?.contains("测试授权错误") == true)
        XCTAssertFalse(permission.isRequesting)
    }

    func testRefreshReadsChangesFromSystemSettings() async {
        var status = UNAuthorizationStatus.denied
        let permission = MacNotificationPermission(getStatus: { status }, requestAuthorization: { false })
        await permission.refresh()
        XCTAssertEqual(permission.status, .denied)
        status = .authorized
        await permission.refresh()
        XCTAssertEqual(permission.status, .authorized)
    }

    func testFalseResultShowsMessageAndReadsActualStatus() async {
        var status = UNAuthorizationStatus.notDetermined
        let permission = MacNotificationPermission(getStatus: { status }, requestAuthorization: {
            status = .denied
            return false
        })
        await permission.request()
        XCTAssertEqual(permission.status, .denied)
        XCTAssertNotNil(permission.errorMessage)
        XCTAssertFalse(permission.isRequesting)
    }

    func testOlderRefreshCannotOverwriteNewerRefresh() async {
        var continuation: CheckedContinuation<UNAuthorizationStatus, Never>?
        var reads = 0
        let started = expectation(description: "first refresh started")
        let permission = MacNotificationPermission(getStatus: {
            reads += 1
            if reads == 1 {
                return await withCheckedContinuation { continuation = $0; started.fulfill() }
            }
            return .authorized
        }, requestAuthorization: { false })
        let older = Task { await permission.refresh() }
        await fulfillment(of: [started], timeout: 2)
        await permission.refresh()
        continuation?.resume(returning: .denied)
        await older.value
        XCTAssertEqual(permission.status, .authorized)
    }

    func testDuplicateClickDoesNotStartConcurrentRequest() async {
        var status = UNAuthorizationStatus.notDetermined
        var continuation: CheckedContinuation<Bool, Never>?
        let started = expectation(description: "request started")
        var requests = 0
        let permission = MacNotificationPermission(getStatus: { status }, requestAuthorization: {
            requests += 1
            return await withCheckedContinuation { continuation = $0; started.fulfill() }
        })
        let first = Task { await permission.request() }
        await fulfillment(of: [started], timeout: 2)
        await permission.request()
        await permission.refresh()
        XCTAssertTrue(permission.isRequesting)
        XCTAssertEqual(requests, 1)
        status = .authorized
        continuation?.resume(returning: true)
        await first.value
        XCTAssertEqual(permission.status, .authorized)
        XCTAssertFalse(permission.isRequesting)
    }

    func testStaleRefreshCannotOverwriteRequestResult() async {
        var continuation: CheckedContinuation<UNAuthorizationStatus, Never>?
        var reads = 0
        var status = UNAuthorizationStatus.notDetermined
        let started = expectation(description: "refresh started")
        let permission = MacNotificationPermission(getStatus: {
            reads += 1
            if reads == 1 {
                return await withCheckedContinuation { continuation = $0; started.fulfill() }
            }
            return status
        }, requestAuthorization: { status = .authorized; return true })
        let staleRefresh = Task { await permission.refresh() }
        await fulfillment(of: [started], timeout: 2)
        await permission.request()
        continuation?.resume(returning: .notDetermined)
        await staleRefresh.value
        XCTAssertEqual(permission.status, .authorized)
    }
}
#endif
