import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class BrowserStoreTests: XCTestCase {
    var defaults: UserDefaults!
    var suite: String!
    var store: BrowserStore!

    override func setUp() {
        suite = "TowerBrowserTests.\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suite)!
        store = BrowserStore(defaults: defaults)
    }

    override func tearDown() { defaults.removePersistentDomain(forName: suite) }

    func testPerPanePersistenceAndMissingPane() {
        XCTAssertNil(store.url(for: "w1:p7"))
        store.remember(URL(string: "https://example.com/one")!, for: "w1:p7")
        store.remember(URL(string: "https://example.org/two")!, for: "w1:p8")
        let restored = BrowserStore(defaults: defaults)
        XCTAssertEqual(restored.url(for: "w1:p7")?.path, "/one")
        XCTAssertEqual(restored.url(for: "w1:p8")?.host, "example.org")
        XCTAssertNil(restored.url(for: "w1:p9"))
        for bad in ["about:blank", "file:///tmp/a", "towermirror://open?path=/"] {
            store.remember(URL(string: bad)!, for: "w1:p7")
        }
        XCTAssertEqual(store.url(for: "w1:p7")?.path, "/one")
        store.remember(URL(string: "https://example.org")!, for: "")
        XCTAssertNil(store.url(for: ""))
    }

    func testFavoritesStartEmptyPersistDeduplicateAndDelete() {
        XCTAssertTrue(store.favorites.isEmpty)
        let url = URL(string: "https://example.com")!
        store.addFavorite(url, title: "Example")
        store.addFavorite(url, title: "Duplicate")
        store.addFavorite(URL(string: "file:///tmp/a")!, title: "Unsafe")
        let restored = BrowserStore(defaults: defaults)
        XCTAssertEqual(restored.favorites.count, 1)
        XCTAssertEqual(restored.favorites.first?.title, "Example")
        restored.removeFavorite(url)
        XCTAssertTrue(store.favorites.isEmpty)
    }

    func testCustomerFavoritesKeepLegacyAndSameURLSeparate() {
        let url = URL(string: "https://example.org/")!
        store.addFavorite(url, title: "legacy")
        store.addFavorite(url, title: "other", company: "公司 A")
        XCTAssertTrue(store.favorites(for: "dipity").isEmpty)
        store.addFavorite(url, title: "mine", company: "dipity")
        let restored = BrowserStore(defaults: defaults)
        XCTAssertEqual(restored.favorites(for: "dipity").map(\.title), ["mine"])
        restored.removeFavorite(url, company: "公司 A")
        XCTAssertEqual(restored.favorites.map(\.title), ["legacy"])
        XCTAssertEqual(restored.favorites(for: "dipity").count, 1)
    }

    func testNewSessionNeedsConsentOnlyWhenPagesAreLeft() {
        let pane = "w1:p1"
        store.bindAgent("甲", for: pane, keepsPages: true)
        XCTAssertFalse(store.agentPaused(pane), "头一个会话不用点头")
        store.bindAgent("乙", for: pane, keepsPages: false)
        XCTAssertFalse(store.agentPaused(pane), "没留网页，没什么可接手的")
        store.bindAgent("乙", for: pane, keepsPages: true)
        XCTAssertFalse(store.agentPaused(pane), "还是同一个会话")
        store.bindAgent("丙", for: pane, keepsPages: true)
        XCTAssertTrue(store.agentPaused(pane), "留着乙的网页，要用户点头")
        store.bindAgent("丁", for: pane, keepsPages: false)
        XCTAssertTrue(store.agentPaused(pane), "停用过的，换会话也不能自己放开")
    }

    func testClosedPanesLeaveNoAgentRecordsButKeepManualStop() {
        for pane in ["w1:p1", "w1:p10", "w1:p2"] { store.bindAgent("甲", for: pane, keepsPages: false) }
        store.pauseAgent(false, for: "w1:p1")
        store.pauseAgent(true, for: "w1:p2")
        store.forgetAgents { $0 != "w1:p10" }
        let left = defaults.dictionaryRepresentation().keys.filter { $0.hasPrefix("tower.browser.agent") }.sorted()
        XCTAssertEqual(left, ["tower.browser.agentOwner.w1:p10", "tower.browser.agentPaused.w1:p2"])
    }

    func testAgentStopRemembersWhenAndHow() {
        let pane = "w1:p1", first = Date(timeIntervalSince1970: 1_800_000_000)
        store.pauseAgent(true, for: pane)
        XCTAssertNil(store.agentStop(pane), "旧记录没有时间和方式")
        store.pauseAgent(false, for: pane)
        store.pauseAgent(true, for: pane, by: .overlay, at: first)
        store.pauseAgent(true, for: pane, by: .session, at: first.addingTimeInterval(60))
        let restored = BrowserStore(defaults: defaults).agentStop(pane)
        XCTAssertEqual(restored?.how, .overlay, "停着的时候再停一次，记最早那次")
        XCTAssertEqual(restored?.at, first)
        store.forgetAgents { _ in true }
        XCTAssertNotNil(store.agentStop(pane), "停用还在，原因也要留着")
        store.pauseAgent(false, for: pane)
        XCTAssertNil(store.agentStop(pane))
    }

    func testEveryWayOfStoppingIsNamed() {
        let now = Date(), pane = "w1:p1"
        let clock = DateFormatter()
        clock.dateFormat = "HH:mm"
        for (how, words) in [(AgentStop.How.overlay, "点了网页上的「收回控制」"), (.button, "点了右上角按钮停用"),
                             (.chat, "在聊天里点了「收回」")] {
            store.pauseAgent(false, for: pane)
            store.pauseAgent(true, for: pane, by: how, at: now)
            XCTAssertEqual(store.agentStop(pane)?.reason(now: now), "用户 \(clock.string(from: now)) \(words)")
            XCTAssertEqual(store.agentStop(pane)?.hint(now: now), "你 \(clock.string(from: now)) 收回了控制")
        }
        store.pauseAgent(false, for: pane)
        store.bindAgent("甲", for: pane, keepsPages: true)
        store.bindAgent("乙", for: pane, keepsPages: true)
        XCTAssertEqual(store.agentStop(pane)?.reason(now: now), "\(clock.string(from: now)) 这个窗口换了会话")
        let old = AgentStop(at: now.addingTimeInterval(-3 * 86400), how: .button)
        XCTAssertTrue(old.reason(now: now).contains("月"), "不是今天的要写日期")
    }

    func testWidthPersists() {
        XCTAssertEqual(store.width, 480)
        store.width = 620
        XCTAssertEqual(BrowserStore(defaults: defaults).width, 620)
        store.width = .nan
        XCTAssertTrue(store.width.isFinite)
    }
}
