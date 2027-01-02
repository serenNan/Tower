#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserLoginStatusTests: XCTestCase {
    func testPromptOnlyRequestsLoginAfterAnEnabledUserClick() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        var logins = 0, retries = 0
        controls.loginRequested = { logins += 1 }
        controls.retryLogin = { retries += 1 }
        controls.showLoginPrompt("检测到登录页，点“登录”自动填写", enabled: false)
        XCTAssertFalse(controls.loginStatus.loginButton.isHidden)
        XCTAssertFalse(controls.loginStatus.loginButton.isEnabled)
        XCTAssertTrue(controls.loginStatus.retryButton.isHidden)
        controls.loginStatus.loginButton.performClick(nil)
        XCTAssertEqual(logins, 0)
        controls.showLoginPrompt("检测到登录页，点“登录”自动填写", enabled: true)
        XCTAssertEqual(logins, 0)
        controls.loginStatus.loginButton.performClick(nil)
        XCTAssertEqual(logins, 1)
        XCTAssertEqual(retries, 0)
    }

    /// 请用户点一下不是出错，用主题的字色；登录失败才用红字，换主题也不变。
    func testOnlyFailuresAreRedAndPromptsFollowTheTheme() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero), label = controls.loginStatus.messageLabel
        let dark = ThemeTokens(scheme: .dark, skin: "", palette: "", bg: .black, card: .black, sunk: .black, fg: .white,
                               mute: .gray, faint: .gray, line: .gray, accent: .blue, accentSoft: .blue, selection: .blue)
        controls.showLoginPrompt("等待用户登录", enabled: true)
        XCTAssertEqual(label.textColor, .labelColor)
        controls.applyTheme(dark)
        XCTAssertEqual(label.textColor, .white)
        controls.showLoginFailure("假登录失败，请重试")
        XCTAssertEqual(label.textColor, .systemRed)
        controls.applyTheme(dark)
        XCTAssertEqual(label.textColor, .systemRed)
        controls.showLoginFailure(nil)
        controls.showLoginPrompt("等待用户登录", enabled: true)
        XCTAssertEqual(label.textColor, .white)
        controls.applySystemFallback()
        XCTAssertEqual(label.textColor, .labelColor)
    }

    /// 进行中只有文字；要用户二选一时分清主次；收起只收起，不当作点了别的。
    func testNoticeCanGoWithoutAButtonOrOfferASecondOne() {
        _ = NSApplication.shared
        let row = MacBrowserLoginStatus()
        var taken = 0, dismissed = 0
        row.onLogin = { taken += 1 }
        row.onRetry = { taken += 1 }
        row.onDismiss = { dismissed += 1; row.clear() }
        func buttons() -> [String] { [row.loginButton, row.retryButton, row.dismissButton].filter { !$0.isHidden }.map(\.title) }
        row.showPrompt("可以带过来", enabled: true, button: "带过来…", dismiss: "不用")
        XCTAssertEqual(buttons(), ["带过来…", "不用"])
        XCTAssertEqual(row.loginButton.bezelColor, .controlAccentColor)
        row.dismissButton.performClick(nil)
        XCTAssertTrue(row.isHidden)
        XCTAssertEqual([taken, dismissed], [0, 1])
        row.showPrompt("正在带", enabled: true, button: nil)
        XCTAssertEqual(buttons(), [])
        XCTAssertFalse(row.isHidden)
        row.showFailure("没带成", dismiss: "关闭")
        XCTAssertEqual(buttons(), ["重试", "关闭"])
        row.showPrompt("检测到登录页", enabled: true)
        XCTAssertEqual(buttons(), ["登录"])
        XCTAssertNil(row.loginButton.bezelColor)
    }

    func testFailureAndPromptAreExclusiveAndKeepSeparateActions() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        var logins = 0, retries = 0
        controls.loginRequested = { logins += 1 }
        controls.retryLogin = { retries += 1 }
        controls.showLoginPrompt("等待用户登录", enabled: true)
        controls.showLoginFailure("假登录失败，请重试")
        XCTAssertTrue(controls.loginStatus.loginButton.isHidden)
        XCTAssertFalse(controls.loginStatus.retryButton.isHidden)
        controls.loginStatus.retryButton.performClick(nil)
        XCTAssertEqual(retries, 1)
        XCTAssertEqual(logins, 0)
        controls.showLoginPrompt(nil, enabled: false)
        XCTAssertFalse(controls.loginStatus.retryButton.isHidden)
        controls.showLoginPrompt("等待用户登录", enabled: true)
        controls.showLoginFailure(nil)
        XCTAssertFalse(controls.loginStatus.loginButton.isHidden)
        XCTAssertTrue(controls.loginStatus.retryButton.isHidden)
    }

    func testHiddenOrDisabledActionsCannotBypassThePromptMode() throws {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        var logins = 0
        controls.loginRequested = { logins += 1 }
        controls.showLoginPrompt("缺少账号或当前页面不在前台", enabled: false)
        let button = controls.loginStatus.loginButton
        NSApp.sendAction(try XCTUnwrap(button.action), to: button.target, from: button)
        controls.showLoginFailure("假登录失败")
        NSApp.sendAction(try XCTUnwrap(button.action), to: button.target, from: button)
        controls.showLoginPrompt("等待用户登录", enabled: true)
        controls.isHidden = true
        NSApp.sendAction(try XCTUnwrap(button.action), to: button.target, from: button)
        XCTAssertEqual(logins, 0)
    }

    /// 窗口开着时拉窄：放不下就折行，不能只剩半句；拉宽了收回一行。
    func testMessageRewrapsWhenTheWindowIsResized() {
        _ = NSApplication.shared
        let row = MacBrowserLoginStatus(), box = NSView(frame: NSRect(x: 0, y: 0, width: 600, height: 200))
        row.translatesAutoresizingMaskIntoConstraints = false
        box.addSubview(row)
        let width = row.widthAnchor.constraint(equalToConstant: 600)
        NSLayoutConstraint.activate([width, row.topAnchor.constraint(equalTo: box.topAnchor), row.leadingAnchor.constraint(equalTo: box.leadingAnchor)])
        row.showPrompt("可以把 Chrome 里的登录带过来", enabled: true, button: "带过来…", dismiss: "不用")
        var heights: [CGFloat] = []
        for size in [600, 290, 600] as [CGFloat] {
            width.constant = size
            box.layoutSubtreeIfNeeded()
            heights.append(row.messageLabel.frame.height)
        }
        XCTAssertLessThan(heights[0], 20)
        XCTAssertGreaterThan(heights[1], 28)
        XCTAssertLessThan(heights[1], 35)
        XCTAssertEqual(heights[2], heights[0])
    }

    func testLongPromptKeepsTheOriginalToolbarWidthWithDenseContent() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        let baseline = controls.fittingSize.width
        let sites = (1...5).map { TenantSite(title: "公司站点\($0)", url: URL(string: "https://sites.test/\($0)")!) }
        let tenants = (1...13).map { Tenant(company: "很长的公司名称\($0)", tenant: "fake", sites: sites) }
        let tabs = (1...40).map { _ in BrowserTabState(title: String(repeating: "标签标题", count: 10)) }
        controls.showTabs(tabs, selectedID: tabs[0].id)
        controls.showTenants(tenants, selected: tenants[0].company)
        controls.showAccounts(["很长的账号角色名称"], selected: 0)
        controls.showFavorites((1...30).map { BrowserFavorite(url: URL(string: "https://favorites.test/\($0)")!, title: "长收藏标题\($0)") })
        controls.showLoginPrompt(String(repeating: "检测到登录页，点“登录”自动填写。", count: 30), enabled: true)
        XCTAssertLessThanOrEqual(baseline, 300)
        XCTAssertLessThanOrEqual(controls.fittingSize.width, baseline)
        controls.frame = NSRect(x: 0, y: 0, width: 300, height: 400)
        controls.layoutSubtreeIfNeeded()
        XCTAssertLessThan(controls.loginStatus.messageLabel.frame.height, 50, "再长也不超过三行")
    }
}
#endif
