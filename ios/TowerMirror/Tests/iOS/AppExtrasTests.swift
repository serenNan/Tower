#if os(iOS)
import SwiftUI
import XCTest
@testable import TowerMirror

/// 没带附加源码时：什么都不做，App 照常。
final class AppExtrasTests: XCTestCase {
    @MainActor func testEmptyExtrasDoNothing() {
        let none = NoExtras()
        XCTAssertNil(none.notificationPath(["any": "/s/w1:p2"]))
        XCTAssertFalse(none.finishBackgroundSession("x") { XCTFail("不该接手") })
    }

    @MainActor func testNotificationOnlyOpensAllowedPages() {
        let model = AppModel(settings: Settings(), startServices: false)
        model.openNotification(path: "https://evil.example")
        XCTAssertNil(model.takePendingPath())
        model.showSettings = true
        model.openNotification(path: "/s/w1:p2")
        XCTAssertEqual(model.takePendingPath(), "/s/w1:p2")
        XCTAssertFalse(model.showSettings)
    }
}
#endif
