import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserTabLifecycleTests: XCTestCase {
    func testRestoredTabsOnlyMaterializeTheUnloadedSelection() {
        XCTAssertTrue(BrowserTabLifecycle.shouldMaterialize(isSelected: true, isLoaded: false, explicitlyOpened: false))
        XCTAssertFalse(BrowserTabLifecycle.shouldMaterialize(isSelected: false, isLoaded: false, explicitlyOpened: false))
        XCTAssertFalse(BrowserTabLifecycle.shouldMaterialize(isSelected: true, isLoaded: true, explicitlyOpened: false))
    }

    func testExplicitBackgroundOpeningMaterializesOnceWithoutRebuildingLoadedViews() {
        XCTAssertTrue(BrowserTabLifecycle.shouldMaterialize(isSelected: false, isLoaded: false, explicitlyOpened: true))
        for selected in [false, true] {
            XCTAssertFalse(BrowserTabLifecycle.shouldMaterialize(isSelected: selected, isLoaded: true, explicitlyOpened: true))
        }
    }

    func testInactiveEvictionIsStrictlyAfterFifteenMinutes() {
        XCTAssertFalse(BrowserTabLifecycle.shouldEvict(lastUsedAt: 10, now: 910, isCurrent: false))
        XCTAssertTrue(BrowserTabLifecycle.shouldEvict(lastUsedAt: 10, now: 910.001, isCurrent: false))
        XCTAssertFalse(BrowserTabLifecycle.shouldEvict(lastUsedAt: 10, now: 10_000, isCurrent: true))
    }

    func testFutureOrInvalidClockDoesNotEvict() {
        XCTAssertFalse(BrowserTabLifecycle.shouldEvict(lastUsedAt: 10, now: 9, isCurrent: false))
        XCTAssertFalse(BrowserTabLifecycle.shouldEvict(lastUsedAt: .nan, now: 1000, isCurrent: false))
        XCTAssertFalse(BrowserTabLifecycle.shouldEvict(lastUsedAt: 0, now: .infinity, isCurrent: false))
    }

    func testProcessRecoveryRequiresAllThreeVisibilityConditions() {
        for current in [false, true] {
            for selected in [false, true] {
                for visible in [false, true] {
                    XCTAssertEqual(BrowserTabLifecycle.shouldReload(isCurrentCompany: current, isSelected: selected,
                                                                    isVisible: visible), current && selected && visible)
                }
            }
        }
    }
}
